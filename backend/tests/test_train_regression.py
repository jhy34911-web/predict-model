"""Regression checks for plant yield bases, stages and parallel aggregation."""
import pytest
from fastapi.testclient import TestClient

from backend.main import app
from backend.process_models import get_model

client = TestClient(app)
MEG = {"product_id": "meg", "model_id": "meg_hydration_pfr"}


def train(case, units, topology="series", **options):
    response = client.post("/api/platform/plant-train", json={
        **case, "topology": topology, "units": units, **options,
    })
    assert response.status_code == 200, response.text
    return response.json()


@pytest.mark.parametrize("reactor", ["pfr", "cstr", "br"])
def test_parallel_meg_counts_product_mass_not_molar_yield_times_wet_mass(reactor):
    model_id = "meg_hydration_" + reactor
    ref = get_model(model_id).predict(product_id="meg")
    actual = next(r["mass_flow_kg_h"] for r in ref["products"] if r["species"] == "C2H6O2")
    result = train({**MEG, "model_id": model_id}, [{}, {}], "parallel")
    assert result["summary"]["total_primary_product_kg_h"] == pytest.approx(2 * actual, abs=.005)
    assert result["summary"]["unique_physics_solves"] == 1
    assert result["primary_metric"]["unit"] == "mol%"
    if reactor == "br":
        assert result["summary"]["annual_capacity_kt_yr"] is None
    else:
        assert result["summary"]["annual_capacity_kt_yr"] == pytest.approx(2 * actual * .008, abs=.005)


def test_parallel_split_total_uses_fresh_feed_weights_and_excludes_standby():
    result = train(MEG, [
        {"load_pct": 25}, {"status": "standby"}, {"load_pct": 75, "temp_delta_c": -20}
    ], "parallel", feed_scaling_mode="split_total")
    first, off, second = result["units"]
    expected_y = .25 * first["primary_yield"] + .75 * second["primary_yield"]
    assert result["summary"]["blended_primary_yield"] == pytest.approx(expected_y, abs=.001)
    assert result["summary"]["total_primary_product_kg_h"] == pytest.approx(
        1000 * expected_y / 100 * 62.068 / 44.053, abs=.02
    )
    assert off["product_mass_kg_h"] == 0
    assert off["unit"] == "mol%"


@pytest.mark.parametrize("delta,yield_pct", [(-30, 76.619), (30, 87.672)])
def test_meg_first_stage_temperature_changes_final_yield(delta, yield_pct):
    # Two 15-minute segments, independent RK4 reference using the published model
    # equations and the first segment's full composition to start the second.
    result = train(MEG, [{"temp_delta_c": delta}, {"status": "standby"}, {}])
    first, _, last = result["units"]
    assert first["stage_fraction_pct"] == 50.0
    assert last["feed_rate_kg_h"] == first["outlet_mass_kg_h"]
    assert last["primary_yield"] == pytest.approx(yield_pct, abs=.001)
    assert result["summary"]["total_primary_product_kg_h"] == pytest.approx(
        1000 * yield_pct / 100 * 62.068 / 44.053, abs=.02
    )


@pytest.mark.parametrize("model_id,product", [
    ("haber_bosch_kinetics_pfr", "ammonia"),
    ("smr_kinetics_pfr", "hydrogen"),
    ("ethylbenzene_dehydrogenation_pfr", "styrene"),
    ("methanol_synthesis_pfr", "methanol"),
    ("propane_dehydrogenation_pfr", "propylene"),
    ("ethyl_acetate_br", "ethyl_acetate"),
    ("meg_hydration_br", "meg"),
])
def test_slicing_unchanged_trajectory_preserves_yield_and_dry_feed_basis(model_id, product):
    model = get_model(model_id)
    ref = model.predict(product_id=product)
    result = train({"product_id": product, "model_id": model_id}, [{"load_pct": 2}, {"load_pct": 98}])
    assert result["units"][0]["cumulative_fraction_pct"] == 2.0
    assert result["primary_metric"]["value"] == pytest.approx(ref["primary_metric"]["value"], abs=.002)
    if ref["primary_metric"]["unit"] == "wt%":
        # Default fresh feed or charge is 1000 kg in these models. Total wet
        # inlet can be much larger for steam reforming or dehydrogenation.
        expected = 1000 * ref["primary_metric"]["value"] / 100
        assert result["summary"]["total_primary_product_kg_h"] == pytest.approx(expected, abs=.01)


def test_cstr_cascade_does_not_behave_as_one_larger_tank():
    case = {**MEG, "model_id": "meg_hydration_cstr"}
    single = get_model(case["model_id"]).predict(product_id="meg")
    result = train(case, [{}, {}])
    assert result["primary_metric"]["value"] > single["primary_metric"]["value"]
    assert result["summary"]["unique_physics_solves"] == 2


@pytest.mark.parametrize("unit", [{"load_pct": 0}, {"status": "offline"}, {"temp_delta_c": 60}])
def test_invalid_controls_are_not_replaced_with_silent_defaults(unit):
    response = client.post("/api/platform/plant-train", json={**MEG, "units": [unit, {}]})
    assert response.status_code == 422


@pytest.mark.parametrize("product,model_id", [
    ("hydrogen", "smr_kinetics_pfr"),
    ("hydrogen", "smr_cstr"),
    ("btx", "ethylbenzene_dehydrogenation_pfr"),
    ("btx", "ethylbenzene_dehydrogenation_cstr"),
])
def test_hmb_uses_same_net_product_as_train(product, model_id):
    case = {"product_id": product, "model_id": model_id}
    single = client.post("/api/platform/predict", json=case).json()
    hmb = single["hmb_analysis"]
    streams = {row["species"]: row for row in hmb["stream_table"]}
    if product == "hydrogen":
        expected = streams["H2"]["delta_kg_h"]
    else:
        expected = sum(streams[sp]["outlet_kg_h"] for sp in ("C6H6", "C7H8"))
        assert hmb["product_species"] == "C6H6+C7H8"
    assert hmb["product_rate_kg_h"] == pytest.approx(expected)
    assert train(case, [{}])["summary"]["total_primary_product_kg_h"] == pytest.approx(expected, abs=.005)
