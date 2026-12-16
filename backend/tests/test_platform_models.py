"""Comprehensive tests for multi-chemical PFR/CSTR/BR models, 3-step selector, public benchmarks, library, and CLI."""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

from fastapi.testclient import TestClient
import pytest

from backend.main import app

ROOT = Path(__file__).resolve().parents[2]
client = TestClient(app)


def test_platform_products_catalog_lists_all_ten_products():
    resp = client.get("/api/platform/products")
    assert resp.status_code == 200
    products = resp.json()["products"]
    ids = {p["id"] for p in products}
    assert ids == {
        "ethylene", "propylene", "ammonia", "methanol", "hydrogen",
        "styrene", "butadiene", "btx", "ethyl_acetate", "meg",
    }
    for p in products:
        assert p["recommended_model_id"]
        assert p["recommended_reactor"] in {"PFR", "CSTR", "BR", "EQUILIBRIUM"}
        assert p["reactor_types"][0] == p["recommended_reactor"]
        assert p["benchmark_count"] >= 1
        assert p["recommended_score"] > 50


@pytest.mark.parametrize("product_id,expected_recommended_reactor,expected_min_envs", [
    ("ethylene", "PFR", 1),
    ("propylene", "PFR", 3),
    ("ammonia", "PFR", 3),
    ("methanol", "PFR", 4),
    ("hydrogen", "PFR", 3),
    ("styrene", "PFR", 3),
    ("butadiene", "PFR", 1),
    ("btx", "PFR", 2),
    ("ethyl_acetate", "BR", 3),
    ("meg", "PFR", 3),
])
def test_step2_production_environments_recommend_optimal_reactor_first(
    product_id, expected_recommended_reactor, expected_min_envs
):
    resp = client.get(f"/api/platform/products/{product_id}/environments")
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert data["product"]["id"] == product_id
    assert data["recommended_reactor"] == expected_recommended_reactor
    envs = data["environments"]
    assert len(envs) >= expected_min_envs
    # Recommended environment MUST always be first
    assert envs[0]["is_recommended"] is True
    assert envs[0]["reactor_type"] == expected_recommended_reactor
    assert all(e["is_recommended"] is False for e in envs[1:])
    assert data["total_benchmarks"] >= 1
    assert data["recommendation_summary"]
    for env in envs:
        assert env["equation_form"]
        assert env["why_choose"]
        assert env["best_model_id"]


def test_public_benchmarks_endpoint_and_filters():
    all_resp = client.get("/api/platform/benchmarks")
    assert all_resp.status_code == 200
    all_data = all_resp.json()
    assert all_data["count"] >= 17

    cstr_resp = client.get("/api/platform/benchmarks?reactor_type=CSTR").json()
    assert cstr_resp["count"] >= 4
    assert all(b["reactor_type"] == "CSTR" for b in cstr_resp["benchmarks"])

    br_resp = client.get("/api/platform/benchmarks?product_id=ethyl_acetate&reactor_type=BR").json()
    assert br_resp["count"] == 1
    assert br_resp["benchmarks"][0]["model_id"] == "ethyl_acetate_br"


@pytest.mark.parametrize("query,expected_product,expected_model,expected_reactor", [
    ("암모니아", "ammonia", "haber_bosch_kinetics_pfr", "PFR"),
    ("NH3", "ammonia", "haber_bosch_kinetics_pfr", "PFR"),
    ("메탄올", "methanol", "methanol_synthesis_pfr", "PFR"),
    ("CH3OH", "methanol", "methanol_synthesis_pfr", "PFR"),
    ("수소", "hydrogen", "smr_kinetics_pfr", "PFR"),
    ("합성가스", "hydrogen", "smr_kinetics_pfr", "PFR"),
    ("스티렌", "styrene", "ethylbenzene_dehydrogenation_pfr", "PFR"),
    ("프로필렌", "propylene", "propane_dehydrogenation_pfr", "PFR"),
    ("에틸렌", "ethylene", "naphtha_steam_cracking_pfr", "PFR"),
    ("1,3-부타디엔", "butadiene", "naphtha_steam_cracking_pfr", "PFR"),
    ("BTX 방향족", "btx", "naphtha_steam_cracking_pfr", "PFR"),
    ("초산에틸", "ethyl_acetate", "ethyl_acetate_br", "BR"),
    ("에틸아세테이트", "ethyl_acetate", "ethyl_acetate_br", "BR"),
    ("MEG", "meg", "meg_hydration_pfr", "PFR"),
    ("모노에틸렌글리콜", "meg", "meg_hydration_pfr", "PFR"),
])
def test_natural_language_product_resolution_and_default_recommendation(
    query, expected_product, expected_model, expected_reactor
):
    resp = client.post("/api/platform/recommend", json={"query": query, "preference": "auto"})
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert data["product"]["id"] == expected_product
    assert data["recommended"]["model_id"] == expected_model
    assert data["recommended"]["reactor_type"] == expected_reactor
    assert "public_benchmark_evidence" in data["recommended"]["score_breakdown"]
    assert len(data["candidates"]) >= 1
    assert data["selection_summary"]


def test_reactor_type_and_preference_selection():
    kin = client.post("/api/platform/recommend", json={"query": "암모니아", "preference": "kinetics"}).json()
    eq = client.post("/api/platform/recommend", json={"query": "암모니아", "preference": "equilibrium"}).json()
    cstr = client.post("/api/platform/recommend", json={"query": "암모니아", "reactor_type": "CSTR"}).json()
    assert kin["recommended"]["model_id"] == "haber_bosch_kinetics_pfr"
    assert eq["recommended"]["model_id"] == "haber_bosch_equilibrium"
    assert cstr["recommended"]["model_id"] == "haber_bosch_cstr"
    assert cstr["recommended"]["reactor_type"] == "CSTR"

    lpmeoh = client.post("/api/platform/recommend", json={"query": "메탄올", "reactor_type": "CSTR"}).json()
    assert lpmeoh["recommended"]["model_id"] == "methanol_synthesis_cstr"

    etoac_cstr = client.post("/api/platform/recommend", json={"query": "초산에틸", "reactor_type": "CSTR"}).json()
    assert etoac_cstr["recommended"]["model_id"] == "ethyl_acetate_cstr"

    gas = client.post("/api/platform/recommend", json={"query": "에틸렌", "preference": "gas_feed"}).json()
    assert gas["recommended"]["model_id"] == "ethane_steam_cracking_pfr"

    # Unsupported reactor type for ethylene returns 422
    bad_rt = client.post("/api/platform/recommend", json={"query": "에틸렌", "reactor_type": "BR"})
    assert bad_rt.status_code == 422


@pytest.mark.parametrize("product_id,model_id,expected_rt,min_yield,max_yield", [
    ("ethylene", "ethane_steam_cracking_pfr", "PFR", 20.0, 65.0),
    ("propylene", "propane_dehydrogenation_pfr", "PFR", 15.0, 50.0),
    ("propylene", "propane_dehydrogenation_cstr", "CSTR", 10.0, 48.0),
    ("propylene", "propane_dehydrogenation_br", "BR", 10.0, 50.0),
    ("ammonia", "haber_bosch_kinetics_pfr", "PFR", 10.0, 40.0),
    ("ammonia", "haber_bosch_cstr", "CSTR", 5.0, 35.0),
    ("ammonia", "haber_bosch_equilibrium", "EQUILIBRIUM", 20.0, 50.0),
    ("methanol", "methanol_synthesis_pfr", "PFR", 10.0, 45.0),
    ("methanol", "methanol_synthesis_cstr", "CSTR", 8.0, 40.0),
    ("methanol", "methanol_synthesis_br", "BR", 5.0, 45.0),
    ("methanol", "methanol_synthesis_equilibrium", "EQUILIBRIUM", 15.0, 50.0),
    ("hydrogen", "smr_kinetics_pfr", "PFR", 20.0, 50.0),
    ("hydrogen", "smr_cstr", "CSTR", 10.0, 48.0),
    ("hydrogen", "smr_equilibrium", "EQUILIBRIUM", 20.0, 50.0),
    ("styrene", "ethylbenzene_dehydrogenation_pfr", "PFR", 10.0, 75.0),
    ("styrene", "ethylbenzene_dehydrogenation_cstr", "CSTR", 5.0, 65.0),
    ("styrene", "ethylbenzene_dehydrogenation_equilibrium", "EQUILIBRIUM", 40.0, 95.0),
    ("ethyl_acetate", "ethyl_acetate_br", "BR", 35.0, 65.0),
    ("ethyl_acetate", "ethyl_acetate_cstr", "CSTR", 25.0, 60.0),
    ("ethyl_acetate", "ethyl_acetate_pfr", "PFR", 35.0, 65.0),
    ("meg", "meg_hydration_pfr", "PFR", 70.0, 95.0),
    ("meg", "meg_hydration_cstr", "CSTR", 45.0, 80.0),
    ("meg", "meg_hydration_br", "BR", 70.0, 95.0),
])
def test_all_pfr_cstr_br_equilibrium_models_conserve_mass_and_return_benchmarks(
    product_id, model_id, expected_rt, min_yield, max_yield
):
    resp = client.post("/api/platform/predict", json={"product_id": product_id, "model_id": model_id, "parameters": {}})
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert data["status"] == "completed"
    assert data["reactor_type"] == expected_rt
    assert data["balance"]["passed"] is True
    assert abs(data["balance"]["mass_balance_error_pct"]) < 1e-4
    for el_err in data["balance"]["element_errors_pct"].values():
        assert abs(el_err) < 1e-4
    val = data["primary_metric"]["value"]
    assert min_yield <= val <= max_yield
    assert len(data["kpis"]) == 4
    assert len(data["chart_profile"]["points"]) >= 10
    assert data["benchmark_comparison"]["available"] is True
    assert data["benchmark_comparison"]["nearest"] is not None
    assert data["benchmark_comparison"]["guidance"]
    json.dumps(data, allow_nan=False)

    # Saved automatically into internal DataLibrary and retrievable + filterable
    rec_id = data["library_record_id"]
    stored = client.get(f"/api/library/records/{rec_id}")
    assert stored.status_code == 200
    assert stored.json()["kind"] == "simulation"
    assert stored.json()["provenance"]["model_id"] == model_id
    assert stored.json()["provenance"]["product_id"] == product_id

    filtered = client.get(f"/api/library/records?product_id={product_id}&model_id={model_id}").json()
    assert any(r["id"] == rec_id for r in filtered)


def test_physical_reactor_ordering_pfr_vs_cstr_vs_br():
    # 1. MEG EO Hydration: consecutive side reaction (EO + MEG -> DEG) lowers selectivity in CSTR vs PFR
    meg_pfr = client.post("/api/platform/predict", json={
        "product_id": "meg", "model_id": "meg_hydration_pfr",
        "parameters": {"temperature_c": 170, "water_to_eo_ratio": 15, "residence_time_min": 30},
    }).json()
    meg_cstr = client.post("/api/platform/predict", json={
        "product_id": "meg", "model_id": "meg_hydration_cstr",
        "parameters": {"temperature_c": 170, "water_to_eo_ratio": 15, "residence_time_min": 30},
    }).json()
    assert meg_pfr["metrics"]["meg_selectivity_pct"] > meg_cstr["metrics"]["meg_selectivity_pct"] + 3.0
    assert meg_cstr["metrics"]["deg_molar_yield_pct"] > meg_pfr["metrics"]["deg_molar_yield_pct"]

    # 2. Ethyl Acetate: positive-order reversible kinetics -> PFR & BR conversion > CSTR conversion at same tau
    ea_pfr = client.post("/api/platform/predict", json={
        "product_id": "ethyl_acetate", "model_id": "ethyl_acetate_pfr",
        "parameters": {"temperature_c": 75, "ethanol_to_acid_ratio": 1.5, "residence_time_min": 60},
    }).json()
    ea_br = client.post("/api/platform/predict", json={
        "product_id": "ethyl_acetate", "model_id": "ethyl_acetate_br",
        "parameters": {"temperature_c": 75, "ethanol_to_acid_ratio": 1.5, "batch_time_min": 60},
    }).json()
    ea_cstr = client.post("/api/platform/predict", json={
        "product_id": "ethyl_acetate", "model_id": "ethyl_acetate_cstr",
        "parameters": {"temperature_c": 75, "ethanol_to_acid_ratio": 1.5, "residence_time_min": 60},
    }).json()
    assert ea_pfr["metrics"]["acid_conversion_pct"] > ea_cstr["metrics"]["acid_conversion_pct"]
    assert ea_br["metrics"]["acid_conversion_pct"] > ea_cstr["metrics"]["acid_conversion_pct"]
    # Isothermal liquid-phase constant-density PFR at tau == BR at t_batch
    assert abs(ea_pfr["metrics"]["acid_conversion_pct"] - ea_br["metrics"]["acid_conversion_pct"]) < 0.2

    # 3. Haber-Bosch Ammonia: NH3 product inhibition makes CSTR yield lower than PFR at identical GHSV & T
    nh3_pfr = client.post("/api/platform/predict", json={
        "product_id": "ammonia", "model_id": "haber_bosch_kinetics_pfr",
        "parameters": {"inlet_temperature_c": 440, "outlet_temperature_c": 440, "pressure_bar": 150, "ghsv_per_h": 12000},
    }).json()
    nh3_cstr = client.post("/api/platform/predict", json={
        "product_id": "ammonia", "model_id": "haber_bosch_cstr",
        "parameters": {"temperature_c": 440, "pressure_bar": 150, "ghsv_per_h": 12000},
    }).json()
    assert nh3_pfr["metrics"]["ammonia_yield_pct"] > nh3_cstr["metrics"]["ammonia_yield_pct"]


def test_platform_auto_selects_best_model_with_reactor_type():
    resp = client.post("/api/platform/predict", json={
        "product_id": "메탄올",
        "reactor_type": "CSTR",
        "parameters": {"temperature_c": 250},
    })
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert data["model_id"] == "methanol_synthesis_cstr"
    assert data["reactor_type"] == "CSTR"
    assert data["model_selection"]["recommended_model_id"] == "methanol_synthesis_cstr"
    assert data["model_selection"]["reactor_type"] == "CSTR"


def test_platform_sweep_and_library_persistence():
    resp = client.post("/api/platform/sweep", json={
        "product_id": "ammonia",
        "model_id": "haber_bosch_kinetics_pfr",
        "parameters": {},
        "variable": "pressure_bar",
        "values": [100.0, 150.0, 200.0],
    })
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert data["complete"] is True
    assert data["reactor_type"] == "PFR"
    yields = [row["primary_metric"]["value"] for row in data["results"]]
    # Higher pressure increases Haber-Bosch ammonia yield monotonically
    assert yields[0] < yields[1] < yields[2]
    assert all(row["library_record_id"] for row in data["results"])


def test_multi_chemical_measurement_import_boosts_library_evidence_and_restores_cleanly():
    before = client.post("/api/platform/recommend", json={"query": "ammonia"}).json()
    before_ev = before["recommended"]["score_breakdown"]["library_evidence"]

    measured_row = {
        "product_id": "ammonia",
        "model_id": "haber_bosch_kinetics_pfr",
        "parameters": {
            "inlet_temperature_c": 400.0,
            "outlet_temperature_c": 465.0,
            "pressure_bar": 150.0,
            "h2_to_n2_ratio": 3.0,
            "inert_mole_pct": 2.0,
            "ghsv_per_h": 12000.0,
            "feed_rate_kg_h": 1000.0,
        },
        "composition": {},
        "observed_yields": {"ammonia_yield_pct": 21.8},
        "group_id": "ammonia-pilot-test-campaign",
        "source": "unit-test pilot fixture",
        "observed_date": "2026-12-10",
        "yield_basis": "feed_wt_pct",
        "rights_confirmed": True,
        "use_for_training": True,
        "label": "암모니아 파일럿 실측 테스트",
    }
    imp = client.post("/api/platform/library/import", json={"records": [measured_row, measured_row]})
    assert imp.status_code == 200, imp.text
    assert imp.json()["inserted"] == 1
    assert imp.json()["duplicates"] == 1

    # Naphtha residual learning must NOT pick up ammonia measurements
    assert client.get("/api/library/summary").json()["training_eligible"] == 0

    after = client.post("/api/platform/recommend", json={"query": "ammonia"}).json()
    assert after["recommended"]["score_breakdown"]["library_evidence"] > before_ev
    assert after["recommended"]["library_stats"]["measured_count"] == 1

    # Export and restore full backup must succeed cleanly
    backup = client.get("/api/library/export").json()
    restored = client.post("/api/library/restore", json={"backup": backup})
    assert restored.status_code == 200, restored.text
    assert restored.json()["inserted"] == 0


@pytest.mark.parametrize("endpoint,body", [
    ("/api/platform/recommend", {"query": "존재하지않는물질XYZ"}),
    ("/api/platform/recommend", {"query": "암모니아", "reactor_type": "UNKNOWN_REACTOR"}),
    ("/api/platform/predict", {"product_id": "ammonia", "model_id": "smr_kinetics_pfr", "parameters": {}}),
    ("/api/platform/predict", {"product_id": "ammonia", "model_id": "haber_bosch_kinetics_pfr", "parameters": {"pressure_bar": 9999}}),
    ("/api/platform/predict", {"product_id": "ammonia", "model_id": "haber_bosch_kinetics_pfr", "parameters": {"pressure_bar": True}}),
    ("/api/platform/predict", {"product_id": "ethylene", "model_id": "ethane_steam_cracking_pfr", "composition": {"C2H6": 50}}),
    ("/api/platform/predict", {"product_id": "ethyl_acetate", "model_id": "ethyl_acetate_br", "parameters": {"temperature_c": 200}}),
])
def test_platform_rejects_invalid_inputs_strictly(endpoint, body):
    assert client.post(endpoint, json=body).status_code == 422


def test_cli_launcher_scriptable_and_3step_interactive_modes(tmp_path):
    lib_dir = str(tmp_path / "cli-lib")
    # 1. --list --json
    out_list = subprocess.run(
        [sys.executable, str(ROOT / "scripts/cli_launcher.py"), "--list", "--json", "--data-dir", lib_dir],
        capture_output=True, text=True, check=True,
    )
    items = json.loads(out_list.stdout)
    assert len(items) == 10

    # 2. --product "메탄올" --reactor CSTR --json
    out_pred = subprocess.run(
        [
            sys.executable, str(ROOT / "scripts/cli_launcher.py"),
            "--product", "메탄올", "--reactor", "CSTR", "--param", "pressure_bar=60",
            "--json", "--data-dir", lib_dir,
        ],
        capture_output=True, text=True, check=True,
    )
    result = json.loads(out_pred.stdout)
    assert result["model_id"] == "methanol_synthesis_cstr"
    assert result["reactor_type"] == "CSTR"
    assert result["balance"]["passed"] is True
    assert result["benchmark_comparison"]["available"] is True
    assert result["library_record_id"]

    # 3. Interactive 3-step mode via stdin: select "초산에틸" -> Step 2 choose CSTR -> default params -> exit
    stdin_text = "초산에틸\nCSTR\n\n\n\n\n\nn\n"
    out_int = subprocess.run(
        [sys.executable, str(ROOT / "scripts/cli_launcher.py"), "--data-dir", lib_dir],
        input=stdin_text, capture_output=True, text=True, check=True,
    )
    assert "2단계" in out_int.stdout
    assert "초산에틸" in out_int.stdout
    assert "CSTR" in out_int.stdout
    assert "공개 문헌 벤치마크 대조" in out_int.stdout
    assert "내부 라이브러리 저장" in out_int.stdout
