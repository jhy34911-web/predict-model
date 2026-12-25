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


def test_cstr_and_equilibrium_skip_profile_for_aspen_tools():
    import numpy as np
    from backend.aspen_tools import run_case_study_2d, solve_design_spec, solve_recycle_loop
    from backend.process_models import get_model

    smr = get_model("smr_cstr")
    full = smr.predict(product_id="hydrogen", include_profile=True)
    fast = smr.predict(product_id="hydrogen", include_profile=False)
    assert abs(full["primary_metric"]["value"] - fast["primary_metric"]["value"]) < 1e-9
    assert len(full["chart_profile"]["points"]) > 15
    assert len(fast["chart_profile"]["points"]) == 1

    meoh_eq = get_model("methanol_synthesis_equilibrium")
    eq_full = meoh_eq.predict(product_id="methanol", include_profile=True)
    eq_fast = meoh_eq.predict(product_id="methanol", include_profile=False)
    assert abs(eq_full["primary_metric"]["value"] - eq_fast["primary_metric"]["value"]) < 1e-9
    assert len(eq_full["chart_profile"]["points"]) == 23
    assert len(eq_fast["chart_profile"]["points"]) == 0

    svc = learning_service()
    sch = smr.schema(product_id="hydrogen")
    bx = sch["bounds"]["temperature_c"]
    by = sch["bounds"]["steam_to_carbon_ratio"]
    vals_x = [round(float(v), 3) for v in np.linspace(bx["min"], bx["max"], 5)]
    vals_y = [round(float(v), 3) for v in np.linspace(by["min"], by["max"], 5)]
    cs = run_case_study_2d(
        service=svc,
        product_id="hydrogen",
        model_id="smr_cstr",
        var_x="temperature_c",
        values_x=vals_x,
        var_y="steam_to_carbon_ratio",
        values_y=vals_y,
    )
    assert cs["stats"]["completed_cells"] == 25
    assert all(c["status"] == "completed" for c in cs["flat_rows"])

    target = round(full["primary_metric"]["value"] + 2.0, 2)
    ds = solve_design_spec(
        service=svc,
        product_id="hydrogen",
        model_id="smr_cstr",
        target_value=target,
        manipulated_variable="temperature_c",
    )
    assert ds["status"] == "converged"
    assert abs(ds["residual_error"]) <= 0.05
    assert len(ds["prediction"]["chart_profile"]["points"]) > 15

    rc = solve_recycle_loop(service=svc, product_id="hydrogen", model_id="smr_cstr")
    assert rc["status"] == "converged"
    assert rc["recycle_to_fresh_ratio"] > 0


def test_cli_launcher_errors_and_interactive_eof_never_traceback(tmp_path):
    import subprocess
    import sys
    from pathlib import Path

    root = Path(__file__).resolve().parents[2]
    cli = str(root / "scripts/cli_launcher.py")
    lib_dir = str(tmp_path / "cli-qa")

    error_invocations = [
        ["--prompt", "", "--json"],
        ["--prompt", "   ", "--json"],
        ["--prompt", "언옵테늄 예측해줘", "--json"],
        ["--product", "", "--json"],
        ["--product", "unobtainium", "--json"],
        ["--product", "meg", "--param", "badformat", "--json"],
        ["--product", "meg", "--param", "temperature_c=nan", "--json"],
    ]
    for extra in error_invocations:
        proc = subprocess.run(
            [sys.executable, cli, *extra, "--data-dir", lib_dir],
            capture_output=True,
            text=True,
            timeout=30,
        )
        assert proc.returncode != 0, f"Expected non-zero for {extra}, got 0: {proc.stdout}"
        assert "Traceback" not in proc.stdout and "Traceback" not in proc.stderr, (
            f"Raw traceback leaked for {extra}: {proc.stderr}"
        )
        payload = json.loads(proc.stdout)
        assert payload.get("error") and payload.get("error_type")

    # Interactive EOF inside _prompt_parameters exits cleanly without traceback
    eof_proc = subprocess.run(
        [sys.executable, cli, "--data-dir", lib_dir],
        input="10\n\n",
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert eof_proc.returncode == 0, eof_proc.stderr
    assert "Traceback" not in eof_proc.stderr and "EOFError" not in eof_proc.stderr

    # Interactive non-numeric composition entry prompts retry and exits cleanly on EOF
    comp_proc = subprocess.run(
        [sys.executable, cli, "--data-dir", lib_dir],
        input="1\n1\n2\n\n\n\n\n\ny\nabc\n",
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert comp_proc.returncode == 0, comp_proc.stderr
    assert "Traceback" not in comp_proc.stderr and "ValueError" not in comp_proc.stderr
    assert "올바른 숫자를 입력해 주세요" in comp_proc.stdout


def test_compute_settings_rejects_bad_ports_and_blocks_redirects_and_proxies(monkeypatch):
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
    import threading
    from urllib import request as urllib_request
    from backend.compute_device import _LOCAL_LLM_OPENER, query_local_llm_for_prompt_hints

    bad_urls = [
        "http://127.0.0.1:abc",
        "http://127.0.0.1:99999",
        "http://localhost:0",
        "http://user:pass@127.0.0.1:11434",
        "http://127.0.0.1:11434/?foo=bar",
        "http://127.0.0.1:11434/#frag",
        "http://example.com:11434",
    ]
    for bad in bad_urls:
        resp = client.patch("/api/platform/compute/settings", json={"local_llm_url": bad})
        assert resp.status_code == 422, f"Expected 422 for {bad}, got {resp.status_code}: {resp.text}"

    ok = client.patch("/api/platform/compute/settings", json={"local_llm_url": "http://127.0.0.1:11434"})
    assert ok.status_code == 200

    # Verify opener contains no active ProxyHandler with proxies
    assert not any(isinstance(h, urllib_request.ProxyHandler) and getattr(h, "proxies", None) for h in _LOCAL_LLM_OPENER.handlers)

    # Verify HTTP 302 redirects are blocked and system HTTP_PROXY is ignored
    target_hits: list[str] = []

    class TargetHandler(BaseHTTPRequestHandler):
        def do_POST(self):
            length = int(self.headers.get("Content-Length", "0"))
            if length > 0:
                self.rfile.read(length)
            target_hits.append(self.path)
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(b'{"message":{"content":"{\\"product_id\\":\\"meg\\"}"}}')

        def log_message(self, format, *args):
            pass

    target_srv = ThreadingHTTPServer(("127.0.0.1", 0), TargetHandler)
    target_port = target_srv.server_address[1]

    class RedirectHandler(BaseHTTPRequestHandler):
        def do_POST(self):
            length = int(self.headers.get("Content-Length", "0"))
            if length > 0:
                self.rfile.read(length)
            self.send_response(302)
            self.send_header("Location", f"http://127.0.0.1:{target_port}/api/chat")
            self.end_headers()

        def log_message(self, format, *args):
            pass

    redir_srv = ThreadingHTTPServer(("127.0.0.1", 0), RedirectHandler)
    redir_port = redir_srv.server_address[1]
    t1 = threading.Thread(target=target_srv.serve_forever, daemon=True)
    t2 = threading.Thread(target=redir_srv.serve_forever, daemon=True)
    t1.start()
    t2.start()
    try:
        # Even with a broken HTTP_PROXY env var, direct localhost call succeeds and ignores proxy
        monkeypatch.setenv("HTTP_PROXY", "http://127.0.0.1:1")
        monkeypatch.setenv("http_proxy", "http://127.0.0.1:1")

        res_redir = query_local_llm_for_prompt_hints(
            "MEG 예측",
            {
                "local_llm_enabled": True,
                "local_llm_url": f"http://127.0.0.1:{redir_port}",
                "local_llm_model": "qwen2.5:7b",
            },
        )
        assert res_redir is None
        assert target_hits == [], f"Redirect was followed to target server: {target_hits}"

        res_direct = query_local_llm_for_prompt_hints(
            "MEG 예측",
            {
                "local_llm_enabled": True,
                "local_llm_url": f"http://127.0.0.1:{target_port}",
                "local_llm_model": "qwen2.5:7b",
            },
        )
        assert res_direct == {"product_id": "meg"}
        assert target_hits == ["/api/chat"]
    finally:
        redir_srv.shutdown()
        target_srv.shutdown()
        redir_srv.server_close()
        target_srv.server_close()


def test_design_spec_finds_interior_peak_ethylene_73_57_wt_pct():
    resp = client.post(
        "/api/platform/design-spec",
        json={
            "product_id": "ethylene",
            "model_id": "ethane_steam_cracking_pfr",
            "target_value": 73.57,
            "manipulated_variable": "cot_c",
        },
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["status"] == "converged", body
    assert abs(body["achieved_value"] - 73.57) <= 0.05
    assert 930.0 <= body["solution_value"] <= 945.0


def test_withdrawn_consent_immediately_revokes_active_continual_calibration(tmp_path):
    from backend.continual_learning import (
        apply_continual_calibration,
        continual_learning_status,
        train_continual_model,
    )
    from backend.data_library import DataLibrary
    from backend.measurement_targets import measurement_target
    from backend.process_models import get_model

    lib = DataLibrary(tmp_path / "revoke-test")
    model = get_model("meg_hydration_pfr")
    sch = model.schema(product_id="meg")
    tgt = measurement_target("meg", "meg_hydration_pfr")

    rows = []
    for temp, grp in [(155, "g1"), (180, "g1"), (160, "g2"), (175, "g2"), (165, "g3"), (170, "g3")]:
        params = {**sch["defaults"], "temperature_c": float(temp)}
        base_y = model.predict(params, product_id="meg")["primary_metric"]["value"]
        rows.append({
            "product_id": "meg",
            "model_id": "meg_hydration_pfr",
            "parameters": params,
            "composition": {},
            "observed_yields": {tgt.key: round(base_y + 4.0, 3)},
            "group_id": grp,
            "source": f"plant_{grp}",
            "observed_date": "2026-01-01",
            "yield_basis": tgt.basis,
            "rights_confirmed": True,
            "use_for_training": True,
        })
    lib.import_process_measurements(rows)
    rep = train_continual_model(lib, "meg", "meg_hydration_pfr")
    assert rep["decision"] == "promote", rep

    probe = model.predict({**sch["defaults"], "temperature_c": 168.0}, product_id="meg")
    assert apply_continual_calibration(lib, probe)["status"] == "applied"
    assert continual_learning_status(lib, product_id="meg")["active_calibrated_models_count"] == 1

    # Withdraw training consent for all rows
    lib.import_process_measurements([{**r, "use_for_training": False} for r in rows])
    assert apply_continual_calibration(lib, probe)["status"] == "not_applicable"
    assert continual_learning_status(lib, product_id="meg")["active_calibrated_models_count"] == 0
    assert lib.model_evidence("meg_hydration_pfr", "meg")["training_eligible_count"] == 0


def test_prompt_pass3_safety_units_context_fixed_conditions_and_parsing():
    # Bug #5: Korean prohibition "저장해서는 안 돼" must not register a measurement
    before = client.get("/api/library/summary").json()["counts"]["measured"]
    r_no_save = client.post(
        "/api/platform/prompt",
        json={"prompt": "초산에틸 BR 75도 60분 실측 수율 52.9 wt% 저장해서는 안 돼"},
    )
    assert r_no_save.status_code == 200, r_no_save.text
    assert r_no_save.json()["intent"] == "compare_measurement"
    assert client.get("/api/library/summary").json()["counts"]["measured"] == before

    # Bug #6: Mismatched yield unit (wt% on mol% MEG model) rejected in Design Spec prompt
    r_unit = client.post("/api/platform/prompt", json={"prompt": "MEG 목표 80 wt% 역산해줘"})
    assert r_unit.status_code == 422, r_unit.text
    assert "wt%" in r_unit.json()["detail"] and "mol%" in r_unit.json()["detail"]

    # Bug #8: Editing only temperature preserves active workbench context parameters
    r_ctx = client.post(
        "/api/platform/prompt",
        json={
            "prompt": "온도만 180도로 바꿔줘",
            "context": {
                "product_id": "meg",
                "reactor_type": "PFR",
                "model_id": "meg_hydration_pfr",
                "parameters": {
                    "temperature_c": 160.0,
                    "water_to_eo_ratio": 12.0,
                    "residence_time_min": 45.0,
                    "eo_feed_kg_h": 2200.0,
                },
            },
        },
    )
    assert r_ctx.status_code == 200, r_ctx.text
    p_ctx = r_ctx.json()["data"]["prediction"]["parameters"]
    assert p_ctx["temperature_c"] == 180.0
    assert p_ctx["residence_time_min"] == 45.0
    assert p_ctx["eo_feed_kg_h"] == 2200.0
    assert p_ctx["water_to_eo_ratio"] == 12.0

    # Bug #9: Fixed temperature (75°C) must stay fixed while solving batch_time_min
    r_fix = client.post(
        "/api/platform/prompt",
        json={"prompt": "초산에틸 75°C 고정 후 목표 수율 50% 반응시간 역산해줘"},
    )
    assert r_fix.status_code == 200, r_fix.text
    d_fix = r_fix.json()
    assert d_fix["intent"] == "design_spec"
    assert d_fix["understood"]["manipulated_variable"] == "batch_time_min"
    assert d_fix["data"]["design_spec"]["status"] == "converged"
    assert d_fix["data"]["design_spec"]["prediction"]["parameters"]["temperature_c"] == 75.0

    # Bug #10: Ammonia inert_mole_pct 10% vs 2% produces distinct required pressure (~210.9 vs ~127.5 bar)
    r_i2 = client.post(
        "/api/platform/prompt",
        json={"prompt": "암모니아 불활성 2% 조건에서 목표 수율 20% 만들려면 압력 몇 bar여야 해?"},
    )
    r_i10 = client.post(
        "/api/platform/prompt",
        json={"prompt": "암모니아 불활성 10% 조건에서 목표 수율 20% 만들려면 압력 몇 bar여야 해?"},
    )
    assert r_i2.status_code == 200 and r_i10.status_code == 200
    assert abs(r_i2.json()["data"]["design_spec"]["solution_value"] - 127.46) < 0.6
    assert abs(r_i10.json()["data"]["design_spec"]["solution_value"] - 210.93) < 0.6

    # Bug #11: Negative temperature sign (−75°C / -75°C) must be preserved and rejected
    assert client.post("/api/platform/prompt", json={"prompt": "초산에틸 BR −75°C 60분 예측해줘"}).status_code == 422
    assert client.post(
        "/api/platform/prompt",
        json={"prompt": "초산에틸 BR −75°C 60분 실측 수율 52.9 wt% 그룹 neg_t로 등록해줘"},
    ).status_code == 422

    # Bug #12: Inlet temperature alone must not overwrite outlet temperature
    r_in = client.post("/api/platform/prompt", json={"prompt": "암모니아 입구 온도 420도 예측해줘"})
    assert r_in.status_code == 200, r_in.text
    p_in = r_in.json()["data"]["prediction"]["parameters"]
    assert p_in["inlet_temperature_c"] == 420.0
    assert p_in["outlet_temperature_c"] != 420.0

    # Bug #13: Tight comma-separated temperatures "150,170,190도 비교" trigger 3-point sweep
    r_sw = client.post("/api/platform/prompt", json={"prompt": "MEG 150,170,190도 비교해줘"})
    assert r_sw.status_code == 200, r_sw.text
    assert r_sw.json()["intent"] == "sweep"
    assert r_sw.json()["understood"]["values"] == [150.0, 170.0, 190.0]

    # Bug #14: Negated GPU command "GPU 켜지 마" must not enable GPU
    client.patch("/api/platform/compute/settings", json={"mode": "cpu", "gpu_enabled": False})
    r_gpu = client.post("/api/platform/prompt", json={"prompt": "GPU 켜지 마"})
    assert r_gpu.status_code == 200, r_gpu.text
    assert r_gpu.json()["intent"] == "compute_status"
    assert client.get("/api/platform/compute/status").json()["settings"]["gpu_enabled"] is False

    # Bug #18: Disabling auto_train skips continual retraining during natural-language registration
    client.patch("/api/learning/settings", json={"auto_train": False})
    r_at = client.post(
        "/api/platform/prompt",
        json={"prompt": "초산에틸 BR 75도 60분 실측 수율 52.8 wt% 그룹 auto_off_qa로 등록하고 재학습해줘"},
    )
    assert r_at.status_code == 200, r_at.text
    d_at = r_at.json()
    assert d_at["intent"] == "record_measurement"
    assert d_at["data"]["learning_report"] is None
    assert not any("train_continual_model" in a for a in d_at["actions_taken"])


def test_composition_duplicates_measurement_parity_and_legacy_backup_restore(tmp_path):
    from backend.data_library import DataLibrary, _record
    from backend.measurement_targets import measurement_target
    from backend.process_models import get_model

    # Bug #15: Duplicate feed composition species rejected in ethane cracking predict
    r_dup = client.post(
        "/api/platform/predict",
        json={
            "product_id": "ethylene",
            "model_id": "ethane_steam_cracking_pfr",
            "composition": [
                {"species": "C2H6", "weight_pct": 80},
                {"species": "C2H6", "weight_pct": 40},
                {"species": "C3H8", "weight_pct": 20},
            ],
        },
    )
    assert r_dup.status_code == 422, r_dup.text

    # Bug #16: Feed species rejected by predict are also rejected by measurement import
    eth_tgt = measurement_target("ethylene", "ethane_steam_cracking_pfr")
    eth_defaults = get_model("ethane_steam_cracking_pfr").schema(product_id="ethylene")["defaults"]
    r_bad_sp = client.post(
        "/api/platform/library/import",
        json={
            "records": [{
                "product_id": "ethylene",
                "model_id": "ethane_steam_cracking_pfr",
                "parameters": eth_defaults,
                "composition": {"C2H6": 90.0, "FAKE_SPECIES": 10.0},
                "observed_yields": {eth_tgt.key: 52.0},
                "group_id": "g_bad_sp",
                "source": "qa",
                "observed_date": "2026-01-01",
                "yield_basis": eth_tgt.basis,
                "rights_confirmed": True,
                "use_for_training": True,
            }]
        },
    )
    assert r_bad_sp.status_code == 422, r_bad_sp.text

    # Bug #17: A single legacy incompatible measurement in a valid backup must not block restoring valid records
    meg_tgt = measurement_target("meg", "meg_hydration_pfr")
    meg_defaults = get_model("meg_hydration_pfr").schema(product_id="meg")["defaults"]
    orig = DataLibrary(tmp_path / "orig_backup")
    orig.import_process_measurements([{
        "product_id": "meg",
        "model_id": "meg_hydration_pfr",
        "parameters": meg_defaults,
        "composition": {},
        "observed_yields": {meg_tgt.key: 88.0},
        "group_id": "g_good",
        "source": "plant",
        "observed_date": "2026-01-01",
        "yield_basis": meg_tgt.basis,
        "rights_confirmed": True,
        "use_for_training": True,
    }])
    legacy_rec = _record(
        "measured",
        {
            "product_id": "ethylene",
            "model_id": "ethane_steam_cracking_pfr",
            "parameters": eth_defaults,
            "composition": {"C2H6": 90.0, "LEGACY_X": 10.0},
            "observed_yields": {eth_tgt.key: 52.0},
            "observed_date": "2025-01-01",
            "yield_basis": eth_tgt.basis,
        },
        label="legacy row",
        group_id="legacy_g",
        source="legacy",
        provenance={
            "origin": "chemical_process_measurement",
            "measurement_identity": "legacy_id_1",
            "rights_confirmed": True,
            "use_for_training": True,
            "citation": "",
            "uncertainty": None,
        },
        training_eligible=True,
        compatible=True,
    )
    with orig._connection() as conn:
        orig._insert(conn, legacy_rec)
    backup = orig.export_library()

    restored = DataLibrary(tmp_path / "restored_backup")
    info = restored.restore_records(backup)
    assert len(info["incompatible_legacy_records"]) == 1
    assert "LEGACY_X" in info["incompatible_legacy_records"][0]["reason"]
    assert restored.model_evidence("meg_hydration_pfr", "meg")["training_eligible_count"] == 1
    assert restored.model_evidence("ethane_steam_cracking_pfr", "ethylene")["training_eligible_count"] == 0


