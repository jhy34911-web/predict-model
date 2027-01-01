"""Thermodynamics, design specifications and platform API regression tests."""
import pytest
from fastapi.testclient import TestClient

from backend.literature_training import _to_measurement_row, load_literature_dataset
from backend.main import app
from backend.process_models import _meoh_equilibrium_outlet, _meoh_inlet, _meoh_keq, get_model

client = TestClient(app)


@pytest.mark.parametrize("temp, pressure, h2, co, co2", [
    (250, 20, 59, 40, 1), (180, 120, 95, 0, 5), (320, 20, 30, 30, 40),
])
def test_methanol_outlet_satisfies_both_equilibria(temp, pressure, h2, co, co2):
    params = dict(h2_mole_pct=h2, co_mole_pct=co, co2_mole_pct=co2, feed_rate_kg_h=1000,
                  temperature_c=temp, pressure_bar=pressure)
    inlet = _meoh_inlet(params)
    out = _meoh_equilibrium_outlet(inlet, temp + 273.15, pressure)
    a, b, c, d, e, _ = pressure * out / out.sum()
    k1, k2 = _meoh_keq(temp + 273.15)
    assert d * e / (a * c**3) == pytest.approx(k1, rel=1e-8, abs=0)
    assert b * e / (a * c) == pytest.approx(k2, rel=1e-8, abs=0)
    assert a > 0 and b > 0 and c > 0
    assert out[0] + out[1] + out[3] == pytest.approx(inlet[0] + inlet[1])
    assert out[2] + 2 * out[3] + out[4] == pytest.approx(inlet[2])
    if temp == 250:
        result = get_model("methanol_synthesis_pfr").predict({**params, "whsv_per_h": 0.1})
        metrics = result["metrics"]
        assert metrics["equilibrium_methanol_yield_pct"] == pytest.approx(15.29247586, abs=1e-6)
        assert metrics["methanol_yield_pct"] == pytest.approx(metrics["equilibrium_methanol_yield_pct"], abs=1e-5)


@pytest.mark.parametrize("first, last, expected_kw, expected_mw", [
    (0, 60, 83.2413, 1.3600), (40, -40, -109.5089, 0.4646),
])
def test_series_duty_includes_interstage_heating_and_cooling(first, last, expected_kw, expected_mw):
    # Independently computed from Cantera stream enthalpies at each end of the coil.
    response = client.post("/api/platform/plant-train", json={
        "model_id": "ethane_steam_cracking_pfr", "product_id": "ethylene", "topology": "series",
        "units": [{"temp_delta_c": first}, {"status": "standby"}, {"temp_delta_c": last}],
    })
    assert response.status_code == 200, response.text
    summary = response.json()["summary"]
    assert summary["interstage_heat_duty_kw"] == pytest.approx(expected_kw, abs=0.02)
    assert summary["heat_duty_mw"] == pytest.approx(expected_mw, abs=0.0002)
    assert summary["specific_heat_duty_gj_per_t"] == pytest.approx(
        abs(expected_mw) * 3600 / summary["total_primary_product_kg_h"], rel=0.001
    )


def test_naphtha_stage_gap_uses_actual_outlet_flow_and_temperature():
    from backend.process_models import _TrainStage
    from backend.tests.test_model import toy_model

    model = toy_model()
    feed = {"NC7H16": 100.0}
    first = _TrainStage(fraction=0.5)
    model.predict({"inlet_temperature_c": 700, "cot_c": 850}, feed, _stage=first)
    second = _TrainStage(start=0.5, fraction=0.5, inlet=first.outlet)
    model.predict({"inlet_temperature_c": 730, "cot_c": 880}, feed, _stage=second)
    # The analytical fixture has Cp = 100 kJ/(kmol K) for every species.
    # The first stage expands the gas before the 775 -> 805 °C reheating.
    expected_kw = first.outlet.sum() * 100 * 30
    assert second.inlet_enthalpy_kw - first.outlet_enthalpy_kw == pytest.approx(expected_kw)


@pytest.mark.parametrize("target, expected", [(53, "converged"), (50, "partial")])
def test_design_spec_classifies_best_output_on_iteration_limit(target, expected):
    response = client.post("/api/platform/design-spec", json={
        "product_id": "ethyl_acetate", "model_id": "ethyl_acetate_br", "target_value": target,
        "manipulated_variable": "batch_time_min", "max_iter": 5, "tolerance": 0.05,
    })
    assert response.status_code == 200, response.text
    result = response.json()
    assert result["status"] == expected
    assert (abs(result["residual_error"]) <= result["tolerance"]) == (expected == "converged")


def pdh_row():
    return next(_to_measurement_row(e) for e in load_literature_dataset()["datasets"]
                if e["model_id"] == "propane_dehydrogenation_pfr")


@pytest.mark.parametrize("reactor", ["pfr", "br", "cstr"])
def test_quick_measurement_does_not_treat_fixed_feed_as_user_input(reactor):
    row = pdh_row()
    request = {
        "product_id": "propylene", "model_id": f"propane_dehydrogenation_{reactor}",
        "observed_yield": row["observed_yields"]["propylene_yield_pct"], "group_id": row["group_id"],
        "use_for_training": False,
    }
    resp = client.post("/api/platform/measurements", json=request)
    assert resp.status_code == 200, resp.text
    rid = resp.json()["import_result"]["record_ids"][0]
    assert client.get(f"/api/library/records/{rid}").json()["payload"]["composition"] == {}
    bad = client.post("/api/platform/measurements", json={**request, "composition": {"C2H6": 100}})
    assert bad.status_code == 422


def test_learning_scopes_are_normalized_before_import_and_never_widened_by_blanks():
    row = pdh_row()
    record = {**row, "product_id": " propylene ", "model_id": row["model_id"] + " "}
    response = client.post("/api/platform/library/import", json={"records": [record]})
    assert response.status_code == 200, response.text
    assert response.json()["continual_learning"]["results"][0]["model_id"] == row["model_id"]
    status = client.get("/api/platform/learning/status", params={"product_id": "프로필렌"})
    assert status.json()["total_process_measurements"] == 1
    for field in ("model_id", "product_id"):
        for route in ("train", "import-literature"):
            assert client.post("/api/platform/learning/" + route, json={field: " "}).status_code == 422
    assert client.get("/api/library/summary").json()["counts"]["measured"] == 1


def test_invalid_later_sweep_point_does_not_write_earlier_predictions():
    before = client.get("/api/library/summary").json()["counts"]
    response = client.post("/api/platform/sweep", json={
        "model_id": "methanol_synthesis_pfr", "product_id": "methanol",
        "variable": "co_mole_pct", "values": [12, 40],
    })
    assert response.status_code == 422
    assert client.get("/api/library/summary").json()["counts"] == before
