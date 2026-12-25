"""Regression tests for QA chaos fuzzing & blind-audit hardening fixes."""
from __future__ import annotations

import json

from fastapi.testclient import TestClient

from backend.main import app, learning_service


client = TestClient(app, raise_server_exceptions=False)


def test_raw_nan_and_infinity_json_return_422_never_500():
    cases = [
        ("/api/platform/predict", '{"product_id":"meg","model_id":"meg_hydration_pfr","parameters":{"temperature_c":NaN}}'),
        ("/api/platform/predict", '{"product_id":"meg","model_id":"meg_hydration_pfr","parameters":{"temperature_c":Infinity}}'),
        ("/api/platform/design-spec", '{"product_id":"meg","target_value":NaN,"manipulated_variable":"temperature_c"}'),
        ("/api/platform/recycle-loop", '{"product_id":"ammonia","separation_efficiency_pct":NaN,"purge_fraction_pct":5}'),
        ("/api/platform/plant-train", '{"product_id":"meg","units":[{"tag":"R1","load_pct":NaN,"temp_delta_c":Infinity}]}'),
        ("/api/platform/measurements", '{"product_id":"meg","observed_yield":NaN,"group_id":"g1","source":"s1"}'),
        ("/api/platform/case-study", '{"product_id":"meg","var_x":"temperature_c","values_x":[150,NaN],"var_y":"water_to_eo_ratio","values_y":[10,15]}'),
        ("/api/cracking/predict", '{"cot_c":NaN}'),
    ]
    for path, raw_body in cases:
        resp = client.post(path, content=raw_body, headers={"Content-Type": "application/json"})
        assert resp.status_code == 422, f"{path} returned {resp.status_code}: {resp.text[:200]}"
        assert "NaN" not in resp.text and "Infinity" not in resp.text
        assert resp.json().get("detail")


def test_platform_library_import_rejects_invalid_and_oob_parameters():
    base_row = {
        "product_id": "meg",
        "model_id": "meg_hydration_pfr",
        "observed_yields": {"meg_molar_yield_pct": 80.0},
        "group_id": "g_invalid",
        "source": "qa_test",
        "observed_date": "2026-01-01",
        "yield_basis": "molar_yield_pct",
        "rights_confirmed": True,
        "use_for_training": True,
    }
    bad_rows = [
        # Out-of-bounds temperature
        {**base_row, "parameters": {"temperature_c": 9999, "water_to_eo_ratio": 15, "residence_time_min": 25, "eo_feed_kg_h": 2500}},
        # Unknown parameter key for MEG model
        {**base_row, "parameters": {"temperature_c": 170, "pressure_bar": 20}},
        # Non-numeric string value
        {**base_row, "parameters": {"temperature_c": "NOT_A_NUMBER"}},
        # Boolean parameter value
        {**base_row, "parameters": {"temperature_c": True}},
        # Unsupported composition on non-composition model
        {**base_row, "parameters": {"temperature_c": 170}, "composition": {"C2H6": 100.0}},
        # Inverted inlet > outlet temperature on Haber-Bosch PFR
        {
            "product_id": "ammonia",
            "model_id": "haber_bosch_kinetics_pfr",
            "parameters": {"inlet_temperature_c": 480, "outlet_temperature_c": 420, "pressure_bar": 150},
            "observed_yields": {"ammonia_yield_pct": 20.0},
            "group_id": "g_inv_t",
            "source": "qa_test",
            "observed_date": "2026-01-01",
            "yield_basis": "feed_wt_pct",
            "rights_confirmed": True,
            "use_for_training": True,
        },
    ]
    for row in bad_rows:
        resp = client.post("/api/platform/library/import", json={"records": [row]})
        assert resp.status_code == 422, f"Expected 422 for {row['parameters']}, got {resp.status_code}: {resp.text}"

    # Append-only library must remain completely unpolluted
    summary = client.get("/api/library/summary").json()
    assert summary["counts"]["measured"] == 0

    # Valid MEG measurement still succeeds cleanly
    good_row = {
        **base_row,
        "group_id": "g_valid",
        "parameters": {"temperature_c": 170, "water_to_eo_ratio": 15, "residence_time_min": 25, "eo_feed_kg_h": 2500},
    }
    ok = client.post("/api/platform/library/import", json={"records": [good_row]})
    assert ok.status_code == 200, ok.text
    assert ok.json()["inserted"] == 1


def test_model_schema_validates_product_compatibility():
    bad = client.get("/api/platform/models/meg_hydration_pfr/schema?product_id=ethylene")
    assert bad.status_code == 422

    bad_prod = client.get("/api/platform/models/meg_hydration_pfr/schema?product_id=unobtainium")
    assert bad_prod.status_code == 422

    # Omitting product_id defaults to the model's first supported product cleanly
    ok_default = client.get("/api/platform/models/meg_hydration_pfr/schema")
    assert ok_default.status_code == 200
    assert ok_default.json()["model_id"] == "meg_hydration_pfr"

    ok_alias = client.get("/api/platform/models/meg_hydration_pfr/schema?product_id=MEG")
    assert ok_alias.status_code == 200


def test_library_records_emits_exact_filtered_x_total_count_header():
    all_resp = client.get("/api/library/records?limit=10&offset=0")
    assert all_resp.status_code == 200
    summary_total = client.get("/api/library/summary").json()["total"]
    assert int(all_resp.headers["x-total-count"]) == summary_total

    empty_prod = client.get("/api/library/records?product_id=ammonia&limit=100&offset=0")
    assert empty_prod.status_code == 200
    assert empty_prod.json() == []
    assert int(empty_prod.headers["x-total-count"]) == 0


def test_compute_settings_rejects_oversized_llm_model():
    resp = client.patch("/api/platform/compute/settings", json={"local_llm_model": "A" * 500})
    assert resp.status_code == 422


def test_prompt_gpu_status_queries_never_mutate_settings():
    off = client.patch("/api/platform/compute/settings", json={"mode": "cpu", "gpu_enabled": False})
    assert off.status_code == 200

    for query in ("GPU 사용 현황 알려줘", "GPU 사용 가능?", "GPU 상태 확인해줘", "GPU 켜지 말고 상태만 보여줘"):
        resp = client.post("/api/platform/prompt", json={"prompt": query})
        assert resp.status_code == 200, resp.text
        data = resp.json()
        assert data["intent"] == "compute_status", f"{query} -> {data['intent']}"
        st = client.get("/api/platform/compute/status").json()
        assert st["settings"]["gpu_enabled"] is False, f"{query} mutated gpu_enabled!"

    # Explicit enable command still works
    en = client.post("/api/platform/prompt", json={"prompt": "GPU 자동 가속 켜줘"})
    assert en.status_code == 200
    assert en.json()["intent"] == "compute_settings"
    assert client.get("/api/platform/compute/status").json()["settings"]["gpu_enabled"] is True


def test_prompt_styrene_steam_ratio_predict_and_sweep():
    r_pred = client.post("/api/platform/prompt", json={"prompt": "스티렌 스팀비 12 온도 620도 예측해줘"})
    assert r_pred.status_code == 200, r_pred.text
    extracted = r_pred.json()["understood"]["extracted_parameters"]
    assert extracted["steam_to_eb_molar_ratio"] == 12.0
    assert extracted["temperature_c"] == 620.0

    r_sweep = client.post("/api/platform/prompt", json={"prompt": "스티렌 스팀비 6, 9, 12 민감도 비교해줘"})
    assert r_sweep.status_code == 200, r_sweep.text
    body = r_sweep.json()
    assert body["intent"] == "sweep"
    assert body["understood"]["variable"] == "steam_to_eb_molar_ratio"
    assert body["understood"]["values"] == [6.0, 9.0, 12.0]


def test_prompt_inlet_outlet_kelvin_conversion():
    resp = client.post("/api/platform/prompt", json={"prompt": "암모니아 입구 673K 출구 738K 예측해줘"})
    assert resp.status_code == 200, resp.text
    extracted = resp.json()["understood"]["extracted_parameters"]
    assert abs(extracted["inlet_temperature_c"] - 399.85) < 0.05
    assert abs(extracted["outlet_temperature_c"] - 464.85) < 0.05


def test_prompt_1_3_butadiene_does_not_trigger_bogus_sweep():
    # Use a fast check via _extract_sweep_spec directly AND via prompt route with ethylene/butadiene schema
    from backend.process_models import get_model
    from backend.prompt_executor import _extract_sweep_spec

    sch = get_model("naphtha_steam_cracking_pfr").schema(product_id="butadiene")
    assert _extract_sweep_spec("1,3-부타디엔 온도 820도 비교해줘", sch) is None
    assert _extract_sweep_spec("1,3-butadiene temperature 820, 840, 860 compare", sch) == ("cot_c", [820.0, 840.0, 860.0])


def test_prompt_design_spec_picks_target_yield_over_earlier_inert_pct():
    resp = client.post(
        "/api/platform/prompt",
        json={"prompt": "암모니아 불활성 2% 조건에서 수율 20% 만들려면 압력 몇 bar여야 해?"},
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["intent"] == "design_spec"
    assert body["understood"]["target_value"] == 20.0
    assert body["understood"]["manipulated_variable"] == "pressure_bar"
