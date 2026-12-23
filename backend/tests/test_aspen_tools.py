"""Tests for the modern Aspen Plus / HYSYS engineering analysis suite."""
from __future__ import annotations

import math

from fastapi.testclient import TestClient

from backend.main import app


def _client() -> TestClient:
    return TestClient(app)


def test_hmb_analysis_endothermic_and_exothermic_signs():
    client = _client()
    cases = [
        ("ethylene", "naphtha_steam_cracking_pfr", "exact_cantera_enthalpy", "endothermic", False),
        ("hydrogen", "smr_kinetics_pfr", "nist_delta_hf_298_estimate", "endothermic", False),
        ("propylene", "propane_dehydrogenation_pfr", "nist_delta_hf_298_estimate", "endothermic", False),
        ("ammonia", "haber_bosch_kinetics_pfr", "nist_delta_hf_298_estimate", "exothermic", False),
        ("methanol", "methanol_synthesis_pfr", "nist_delta_hf_298_estimate", "exothermic", False),
        ("ethyl_acetate", "ethyl_acetate_br", "nist_delta_hf_298_estimate", "exothermic", True),
        ("meg", "meg_hydration_pfr", "nist_delta_hf_298_estimate", "exothermic", False),
    ]
    for product_id, model_id, expected_method, expected_regime, is_batch in cases:
        resp = client.post("/api/platform/predict", json={"product_id": product_id, "model_id": model_id})
        assert resp.status_code == 200, f"{model_id} failed: {resp.text}"
        data = resp.json()
        hmb = data["hmb_analysis"]
        assert hmb["heat_duty_method"] == expected_method
        assert hmb["heat_duty_regime"] == expected_regime
        assert hmb["is_batch"] is is_batch
        assert len(hmb["stream_table"]) >= 2
        if is_batch:
            assert math.isfinite(hmb["heat_duty_mj_batch"])
            assert hmb["heat_duty_kw"] is None
        else:
            assert math.isfinite(hmb["heat_duty_kw"])
            assert hmb["product_capacity_kt_yr"] > 0
        # Mass balance between reconstructed inlet and outlet must be tightly closed.
        rel_err = abs(hmb["total_outlet_kg_h"] - hmb["total_inlet_kg_h"]) / hmb["total_inlet_kg_h"] * 100.0
        assert rel_err < 1e-3, f"{model_id} HMB mismatch: {rel_err}%"


def test_smr_hmb_reports_direct_co2_intensity():
    client = _client()
    resp = client.post("/api/platform/predict", json={"product_id": "hydrogen", "model_id": "smr_kinetics_pfr"})
    assert resp.status_code == 200
    hmb = resp.json()["hmb_analysis"]
    assert hmb["direct_co2_kg_per_t_product"] is not None
    assert hmb["direct_co2_kg_per_t_product"] > 0


def test_design_spec_converges_and_diagnoses_unattainable_target():
    client = _client()
    # Convergent case: Ethyl Acetate BR hitting 50 wt% by adjusting temperature
    resp = client.post(
        "/api/platform/design-spec",
        json={
            "product_id": "ethyl_acetate",
            "model_id": "ethyl_acetate_br",
            "target_value": 50.0,
            "manipulated_variable": "temperature_c",
            "tolerance": 0.1,
        },
    )
    assert resp.status_code == 200, resp.text
    ds = resp.json()
    assert ds["status"] == "converged"
    assert abs(ds["achieved_value"] - 50.0) <= 0.15
    assert ds["achievable_range"]["min_value"] <= 50.0 <= ds["achievable_range"]["max_value"]
    assert len(ds["trace"]) >= 3
    assert ds["prediction"]["hmb_analysis"]["heat_duty_method"] == "nist_delta_hf_298_estimate"

    # Unattainable equilibrium ceiling diagnostic: NH3 yield 90% at 450 C
    resp_bad = client.post(
        "/api/platform/design-spec",
        json={
            "product_id": "ammonia",
            "model_id": "haber_bosch_kinetics_pfr",
            "target_value": 90.0,
            "manipulated_variable": "pressure_bar",
        },
    )
    assert resp_bad.status_code == 200, resp_bad.text
    bad = resp_bad.json()
    assert bad["status"] == "unattainable_target"
    assert bad["suggested_target"] < 90.0
    assert "상한" in bad["summary_ko"] or "한계" in bad["summary_ko"]


def test_case_study_2d_optimal_cell_and_constraint_safety():
    client = _client()
    resp = client.post(
        "/api/platform/case-study",
        json={
            "product_id": "ammonia",
            "model_id": "haber_bosch_kinetics_pfr",
            "var_x": "outlet_temperature_c",
            "values_x": [400.0, 450.0, 500.0],
            "var_y": "pressure_bar",
            "values_y": [100.0, 150.0, 200.0],
            "objective": "maximize",
        },
    )
    assert resp.status_code == 200, resp.text
    cs = resp.json()
    assert cs["stats"]["completed_cells"] == 9
    assert cs["stats"]["total_cells"] == 9
    assert cs["optimal_cell"] is not None
    assert math.isclose(cs["optimal_cell"]["value"], cs["stats"]["max"], rel_tol=1e-9)

    # Constraint violation cells (T_in > T_out on SMR) must not crash the grid
    resp_c = client.post(
        "/api/platform/case-study",
        json={
            "product_id": "hydrogen",
            "model_id": "smr_kinetics_pfr",
            "var_x": "inlet_temperature_c",
            "values_x": [500.0, 700.0],
            "var_y": "outlet_temperature_c",
            "values_y": [650.0, 850.0],
            "objective": "maximize",
        },
    )
    assert resp_c.status_code == 200, resp_c.text
    cs_c = resp_c.json()
    assert cs_c["stats"]["invalid_cells"] == 1  # (700, 650) violates T_in <= T_out
    assert cs_c["stats"]["completed_cells"] == 3


def test_recycle_loop_mass_balance_inert_buildup_and_full_purge_limit():
    client = _client()
    resp = client.post(
        "/api/platform/recycle-loop",
        json={
            "product_id": "ammonia",
            "model_id": "haber_bosch_kinetics_pfr",
            "separation_efficiency_pct": 98.0,
            "purge_fraction_pct": 5.0,
        },
    )
    assert resp.status_code == 200, resp.text
    rc = resp.json()
    assert rc["status"] == "converged"
    assert rc["overall_conversion_pct"] > rc["single_pass_conversion_pct"]
    assert rc["recycle_to_fresh_ratio"] > 0
    assert abs(rc["loop_mass_balance_error_pct"]) < 1e-6
    assert rc["inert_species"] == "Ar"
    assert rc["inert_buildup_factor"] > 1.0
    assert len(rc["streams"]) == 7
    assert len(rc["purge_curve"]) >= 7

    # 100% purge must collapse identically to single-pass conversion (zero recycle)
    resp_full = client.post(
        "/api/platform/recycle-loop",
        json={
            "product_id": "ammonia",
            "model_id": "haber_bosch_kinetics_pfr",
            "separation_efficiency_pct": 98.0,
            "purge_fraction_pct": 100.0,
        },
    )
    assert resp_full.status_code == 200, resp_full.text
    full = resp_full.json()
    assert full["recycle_to_fresh_ratio"] == 0.0
    assert math.isclose(full["overall_conversion_pct"], full["single_pass_conversion_pct"], abs_tol=1e-6)


def test_prompt_executes_design_spec_and_recycle_loop():
    client = _client()
    r_ds = client.post(
        "/api/platform/prompt",
        json={"prompt": "초산에틸 BR 수율 50% 만들려면 온도 몇 도여야 해?"},
    )
    assert r_ds.status_code == 200, r_ds.text
    assert r_ds.json()["intent"] == "design_spec"
    assert r_ds.json()["data"]["design_spec"]["status"] == "converged"

    r_rc = client.post(
        "/api/platform/prompt",
        json={"prompt": "암모니아 퍼지 5% 재순환 루프 총괄 전환율 계산해줘"},
    )
    assert r_rc.status_code == 200, r_rc.text
    assert r_rc.json()["intent"] == "recycle_loop"
    assert r_rc.json()["data"]["recycle_loop"]["status"] == "converged"


def test_library_stays_clean_after_engineering_tools():
    client = _client()
    st = client.get("/api/library/summary")
    assert st.status_code == 200
    assert st.json()["counts"]["measured"] == 0


def test_design_spec_never_moves_fixed_smr_inlet():
    client = _client()
    request = {
        "product_id": "hydrogen",
        "model_id": "smr_kinetics_pfr",
        "parameters": {"inlet_temperature_c": 800.0},
        "manipulated_variable": "outlet_temperature_c",
        "target_value": 20.0,
    }
    res = client.post("/api/platform/design-spec", json=request)
    assert res.status_code == 200, res.text
    data = res.json()
    assert data["status"] == "unattainable_target"
    assert data["bounds_searched"]["min"] == 800.0
    assert all(step["x_value"] >= 800.0 for step in data["trace"])
    assert data["prediction"]["parameters"]["inlet_temperature_c"] == 800.0
    assert data["achievable_range"]["min_value"] > request["target_value"]
    replay = client.post("/api/platform/predict", json={
        "product_id": "hydrogen",
        "model_id": "smr_kinetics_pfr",
        "parameters": {**request["parameters"], "outlet_temperature_c": data["solution_value"]},
    })
    assert replay.status_code == 200, replay.text
    assert math.isclose(replay.json()["primary_metric"]["value"], data["achieved_value"])
    invalid = client.post("/api/platform/design-spec", json={**request, "max_bound": 750.0})
    assert invalid.status_code == 422


def test_design_spec_honors_requested_tolerance():
    response = _client().post("/api/platform/design-spec", json={
        "product_id": "ethyl_acetate",
        "model_id": "ethyl_acetate_br",
        "target_value": 50.12345,
        "manipulated_variable": "temperature_c",
        "tolerance": 1e-6,
    })
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "converged"
    assert abs(data["residual_error"]) <= data["tolerance"]


def test_recycle_hydrogen_starved_ammonia_respects_stoichiometry_and_balances():
    # N2 + 3H2 -> 2NH3. Even with perfect H2 utilization, H2:N2=1.5 caps N2 conversion at 50%.
    for purge in (5.0, 0.1):
        response = _client().post("/api/platform/recycle-loop", json={
            "product_id": "ammonia",
            "model_id": "haber_bosch_kinetics_pfr",
            "parameters": {"h2_to_n2_ratio": 1.5},
            "purge_fraction_pct": purge,
        })
        assert response.status_code == 200, response.text
        data = response.json()
        assert data["status"] == "converged"
        assert data["limiting_reactant"] == "N2"
        assert data["constraining_reactant"] == "H2"
        assert any("H2" in warning for warning in data["warnings"])
        assert math.isclose(data["overall_conversion_pct"], 50.0, abs_tol=1e-6)
        assert all(row["overall_conversion_pct"] <= 50.0 + 1e-6 for row in data["purge_curve"])
        assert abs(data["loop_mass_balance_error_pct"]) < 1e-6
        assert max(map(abs, data["loop_element_errors_pct"].values())) < 1e-6
        streams = {row["stream_id"]: row["total_mass_kg_h"] for row in data["streams"]}
        assert math.isclose(streams["S-101"], streams["S-104"] + streams["S-106"])
        assert math.isclose(streams["S-102"], streams["S-103"])
        assert math.isclose(streams["S-102"], streams["S-101"] + streams["S-107"])


def test_recycle_eb_btx_recovers_benzene_and_toluene_separately():
    client = _client()
    for kind in ("pfr", "cstr"):
        case = {"product_id": "btx", "model_id": f"ethylbenzene_dehydrogenation_{kind}"}
        single = client.post("/api/platform/predict", json=case).json()
        component_mass = {r["species"]: r["mass_flow_kg_h"] for r in single["products"]}
        single_mass = component_mass["C6H6"] + component_mass["C7H8"]
        for purge in (100.0, 5.0):
            response = client.post("/api/platform/recycle-loop", json={
                **case, "separation_efficiency_pct": 80.0, "purge_fraction_pct": purge,
            })
            assert response.status_code == 200, response.text
            loop = response.json()
            assert loop["product_species"] == "C6H6+C7H8"
            assert loop["product_label"] == "벤젠 + 톨루엔"
            streams = {row["stream_id"]: row for row in loop["streams"]}
            recovered = {c["species"]: c["mass_kg_h"] for c in streams["S-104"]["components"]}
            effluent = {c["species"]: c["mass_kg_h"] for c in streams["S-103"]["components"]}
            assert set(recovered) == {"C6H6", "C7H8"}
            for sp, mass in recovered.items():
                assert math.isclose(mass, effluent[sp] * 0.8)
            assert math.isclose(loop["product_recovery_kg_h"], sum(recovered.values()))
            assert math.isclose(streams["S-104"]["product_kg_h"], sum(recovered.values()))
            fresh = streams["S-101"]["total_mass_kg_h"]
            assert math.isclose(loop["single_pass_yield_pct"], 100 * single_mass / fresh)
            assert math.isclose(loop["overall_yield_pct"], 100 * sum(recovered.values()) / fresh)
            if purge == 100.0:
                assert math.isclose(loop["product_recovery_kg_h"], single_mass * 0.8)
            assert abs(loop["loop_mass_balance_error_pct"]) < 1e-6
            assert max(map(abs, loop["loop_element_errors_pct"].values())) < 1e-6


def test_naphtha_btx_target_is_benzene_only():
    from backend.aspen_tools import _target_species
    assert _target_species({"product_id": "btx", "primary_metric": {"key": "benzene_yield_pct"}}) == ("C6H6",)


def test_ethane_recycle_bounds_absent_element_traces_and_rejects_excess(monkeypatch):
    from backend.process_models import get_model
    client = _client()
    case = {"product_id": "ethylene", "model_id": "ethane_steam_cracking_pfr"}
    response = client.post("/api/platform/recycle-loop", json=case)
    assert response.status_code == 200, response.text
    data = response.json()
    fresh = data["streams"][0]["total_mass_kg_h"]
    nitrogen = data["loop_element_residuals_kg_h"]["N"]
    assert abs(nitrogen) <= min(1e-8, fresh * 1e-12)
    assert math.isclose(data["loop_element_errors_pct"]["N"], 100 * nitrogen / fresh)

    # Inject a numerical balance fault at constant total mass. No measurements
    # are added. Just below the absolute ceiling, the relative limit still applies.
    model = get_model(case["model_id"])
    original = model.predict

    def unbalanced(*args, **kwargs):
        result = original(*args, **kwargs)
        water = next(row for row in result["species"] if row["species"] == "H2O")
        water["mass_flow_kg_h"] -= 5e-9
        result["species"].append({"species": "N2", "mass_flow_kg_h": 5e-9})
        return result

    monkeypatch.setattr(model, "predict", unbalanced)
    rejected = client.post("/api/platform/recycle-loop", json=case)
    assert rejected.status_code == 422
    assert "N 원소수지" in rejected.json()["detail"]
