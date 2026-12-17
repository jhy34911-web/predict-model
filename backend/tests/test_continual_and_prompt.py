"""Tests for multi-model continual self-learning (existing + new data) and natural-language prompt execution."""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

from fastapi.testclient import TestClient
import pytest

from backend.main import app
from backend.process_models import get_model

ROOT = Path(__file__).resolve().parents[2]
client = TestClient(app)


def _synth_ea_br_obs(temp_c: float, batch_min: float, offset: float = -2.4) -> float:
    model = get_model("ethyl_acetate_br")
    base = model.predict({"temperature_c": temp_c, "batch_time_min": batch_min}, product_id="ethyl_acetate")
    return round(base["primary_metric"]["value"] + offset + 0.03 * (temp_c - 70.0), 3)


def test_continual_self_learning_v1_promotion_existing_plus_new_v2_and_rollback_guard():
    # Step 1: Register 5 points (below minimum 6) -> stays in collecting_data
    # Three independent campaigns with overlapping (temperature_c, batch_time_min) operating domain
    initial_batch = [
        (65.0, 60.0, "camp_A"),
        (80.0, 90.0, "camp_A"),
        (68.0, 65.0, "camp_B"),
        (78.0, 85.0, "camp_B"),
        (70.0, 70.0, "camp_C"),
    ]
    for t, bmin, grp in initial_batch:
        resp = client.post("/api/platform/measurements", json={
            "product_id": "ethyl_acetate",
            "model_id": "ethyl_acetate_br",
            "parameters": {"temperature_c": t, "batch_time_min": bmin},
            "observed_yield": _synth_ea_br_obs(t, bmin),
            "group_id": grp,
            "source": "pilot_lab_batch_1",
        })
        assert resp.status_code == 200, resp.text
        cl = resp.json()["continual_learning"]
        assert cl["state"] == "collecting_data"
        assert cl["active_version"] is None

    # Step 2: 6th distinct condition across 3rd independent group -> automatically promotes v1!
    sixth = client.post("/api/platform/measurements", json={
        "product_id": "ethyl_acetate",
        "model_id": "ethyl_acetate_br",
        "parameters": {"temperature_c": 75.0, "batch_time_min": 80.0},
        "observed_yield": _synth_ea_br_obs(75.0, 80.0),
        "group_id": "camp_C",
        "source": "pilot_lab_batch_1",
    })
    assert sixth.status_code == 200, sixth.text
    cl1 = sixth.json()["continual_learning"]
    assert cl1["decision"] == "promote"
    assert cl1["active_version"] == 1
    assert cl1["validation"]["domain_guard_applied_in_cv"] is True
    assert cl1["validation"]["cv_in_domain_samples"] >= 4
    assert cl1["validation"]["cv_in_domain_groups"] >= 2
    assert cl1["validation"]["candidate_mae"] < cl1["validation"]["baseline_mae"] * 0.50

    # Step 3: Predictions inside domain automatically carry calibrated estimate alongside raw physics
    pred_in = client.post("/api/platform/predict", json={
        "product_id": "ethyl_acetate",
        "model_id": "ethyl_acetate_br",
        "parameters": {"temperature_c": 74.0, "batch_time_min": 75.0},
    }).json()
    le_in = pred_in["learned_estimate"]
    assert le_in["status"] == "applied"
    assert le_in["version"] == 1
    assert le_in["calibrated_value"] < le_in["physics_value"] - 1.5
    # Raw physics prediction itself is untouched
    assert abs(pred_in["primary_metric"]["value"] - le_in["physics_value"]) < 1e-3

    # Step 4: Prediction outside training domain reports out_of_domain safely
    pred_out = client.post("/api/platform/predict", json={
        "product_id": "ethyl_acetate",
        "model_id": "ethyl_acetate_br",
        "parameters": {"temperature_c": 95.0, "batch_time_min": 200.0},
    }).json()
    assert pred_out["learned_estimate"]["status"] == "out_of_domain"

    # Step 5: Model selector evidence recognizes approved continual calibration
    rec = client.post("/api/platform/recommend", json={"query": "초산에틸", "reactor_type": "BR"}).json()
    assert rec["recommended"]["library_stats"]["has_approved_calibration"] is True
    assert rec["recommended"]["score_breakdown"]["library_evidence"] >= 8.0

    # Step 6: Continual learning on EXISTING (6) + NEW (2 from camp_D) via batch import -> promotes new version!
    new_rows = []
    for t, bmin in [(68.0, 75.0), (76.0, 75.0)]:
        new_rows.append({
            "product_id": "ethyl_acetate",
            "model_id": "ethyl_acetate_br",
            "parameters": {"temperature_c": t, "batch_time_min": bmin, "ethanol_to_acid_ratio": 1.0, "catalyst_wt_pct": 5.0, "initial_charge_kg": 1000.0},
            "composition": {},
            "observed_yields": {"ethyl_acetate_yield_pct": _synth_ea_br_obs(t, bmin)},
            "group_id": "camp_D",
            "source": "pilot_lab_batch_2",
            "observed_date": "2026-12-16",
            "yield_basis": "feed_wt_pct",
            "rights_confirmed": True,
            "use_for_training": True,
        })
    imp = client.post("/api/platform/library/import", json={"records": new_rows})
    assert imp.status_code == 200, imp.text
    cl_batch = imp.json()["continual_learning"]
    assert cl_batch["promoted_count"] == 1
    rep2 = cl_batch["results"][0]
    assert rep2["active_version"] == 2
    assert rep2["counts"]["distinct_conditions"] == 8
    assert rep2["counts"]["independent_groups"] == 4

    # Step 7: Rollback protection against corrupted outlier from camp_BAD -> rejects and keeps v2!
    bad = client.post("/api/platform/measurements", json={
        "product_id": "ethyl_acetate",
        "model_id": "ethyl_acetate_br",
        "parameters": {"temperature_c": 73.0, "batch_time_min": 70.0},
        "observed_yield": 11.5,
        "group_id": "camp_BAD",
        "source": "faulty_sensor",
    })
    assert bad.status_code == 200, bad.text
    cl_bad = bad.json()["continual_learning"]
    assert cl_bad["decision"] == "keep_incumbent"
    assert cl_bad["active_version"] == 2

    # Step 8: Status endpoint reports active v2 and full audit history
    st = client.get("/api/platform/learning/status?product_id=ethyl_acetate").json()
    assert st["active_calibrated_models_count"] == 1
    assert st["active_models"][0]["version"] == 2
    assert len(st["history"]) >= 3


def test_prompt_executor_handles_all_natural_language_intents():
    # 1. Examples endpoint
    ex_resp = client.get("/api/platform/prompt/examples")
    assert ex_resp.status_code == 200
    assert len(ex_resp.json()["examples"]) >= 6

    # 2. Single prediction with extracted parameters
    p1 = client.post("/api/platform/prompt", json={"prompt": "암모니아 200bar 450도에서 수율 예측해줘"})
    assert p1.status_code == 200, p1.text
    d1 = p1.json()
    assert d1["intent"] == "predict"
    assert d1["understood"]["product_id"] == "ammonia"
    assert d1["data"]["prediction"]["parameters"]["pressure_bar"] == 200.0
    assert d1["data"]["prediction"]["balance"]["passed"] is True

    # 3. CSTR prediction with context-free natural language
    p2 = client.post("/api/platform/prompt", json={"prompt": "메탄올 슬러리 CSTR로 60bar 250도 수율 계산해줘"})
    assert p2.status_code == 200, p2.text
    d2 = p2.json()
    assert d2["intent"] == "predict"
    assert d2["data"]["prediction"]["model_id"] == "methanol_synthesis_cstr"
    assert d2["data"]["prediction"]["reactor_type"] == "CSTR"

    # 4. Multi-reactor comparison (PFR vs CSTR)
    p3 = client.post("/api/platform/prompt", json={"prompt": "MEG PFR이랑 CSTR 비교해줘"})
    assert p3.status_code == 200, p3.text
    d3 = p3.json()
    assert d3["intent"] == "compare_reactors"
    rts = [c["reactor_type"] for c in d3["data"]["comparisons"]]
    assert rts == ["PFR", "CSTR"]
    assert d3["data"]["comparisons"][0]["primary_metric"]["value"] > d3["data"]["comparisons"][1]["primary_metric"]["value"]

    # 5. Sensitivity sweep via natural language
    p4 = client.post("/api/platform/prompt", json={"prompt": "암모니아 압력 100, 150, 200 bar로 민감도 비교해줘"})
    assert p4.status_code == 200, p4.text
    d4 = p4.json()
    assert d4["intent"] == "sweep"
    assert d4["understood"]["variable"] == "pressure_bar"
    assert d4["understood"]["values"] == [100.0, 150.0, 200.0]
    ys = [r["primary_metric"]["value"] for r in d4["data"]["results"]]
    assert ys[0] < ys[1] < ys[2]

    # 6. Production environment recommendation question
    p5 = client.post("/api/platform/prompt", json={"prompt": "초산에틸은 어떤 반응기 환경에서 생산하는게 좋아?"})
    assert p5.status_code == 200, p5.text
    d5 = p5.json()
    assert d5["intent"] == "recommend_environment"
    assert d5["data"]["environments"]["recommended_reactor"] == "BR"

    # 7. Measurement registration + continual retrain via prompt
    p6 = client.post("/api/platform/prompt", json={
        "prompt": "초산에틸 BR 75도 60분 실측 수율 52.8% 그룹 exp_prompt_1로 등록하고 재학습해줘",
    })
    assert p6.status_code == 200, p6.text
    d6 = p6.json()
    assert d6["intent"] == "record_measurement_and_train"
    assert d6["understood"]["group_id"] == "exp_prompt_1"
    assert d6["data"]["import_result"]["inserted"] == 1

    # 8. Learning status, benchmarks, library query, help
    assert client.post("/api/platform/prompt", json={"prompt": "지속 학습 상태 알려줘"}).json()["intent"] == "learning_status"
    assert client.post("/api/platform/prompt", json={"prompt": "메탄올 공개 문헌 데이터 보여줘"}).json()["intent"] == "benchmarks"
    assert client.post("/api/platform/prompt", json={"prompt": "라이브러리 저장 현황 알려줘"}).json()["intent"] == "library_query"
    assert client.post("/api/platform/prompt", json={"prompt": "무슨 물질 지원해?"}).json()["intent"] == "help"

    # 9. Context carry-over when product omitted in follow-up prompt
    p_ctx = client.post("/api/platform/prompt", json={
        "prompt": "180bar로 다시 계산해줘",
        "context": {"product_id": "ammonia", "reactor_type": "PFR"},
    })
    assert p_ctx.status_code == 200, p_ctx.text
    assert p_ctx.json()["understood"]["product_id"] == "ammonia"
    assert p_ctx.json()["data"]["prediction"]["parameters"]["pressure_bar"] == 180.0


def test_cli_prompt_flag_and_direct_natural_language_mode(tmp_path):
    lib_dir = str(tmp_path / "cli-prompt-lib")
    # 1. Scriptable --prompt --json
    out = subprocess.run(
        [sys.executable, str(ROOT / "scripts/cli_launcher.py"), "--prompt", "MEG PFR이랑 CSTR 비교해줘", "--json", "--data-dir", lib_dir],
        capture_output=True, text=True, check=True,
    )
    payload = json.loads(out.stdout)
    assert payload["intent"] == "compare_reactors"
    assert len(payload["data"]["comparisons"]) == 2

    # 2. Direct natural-language sentence typed right into the interactive CLI menu
    out_int = subprocess.run(
        [sys.executable, str(ROOT / "scripts/cli_launcher.py"), "--data-dir", lib_dir],
        input="암모니아 200bar 450도에서 수율 예측해줘\nq\n",
        capture_output=True, text=True, check=True,
    )
    assert "프롬프트 실행 완료" in out_int.stdout
    assert "암모니아" in out_int.stdout

    # 3. --compute --json flag
    out_comp = subprocess.run(
        [sys.executable, str(ROOT / "scripts/cli_launcher.py"), "--compute", "--json", "--data-dir", lib_dir],
        capture_output=True, text=True, check=True,
    )
    comp_data = json.loads(out_comp.stdout)
    assert comp_data["hardware"]["cpu"]["logical_cores"] >= 1
    assert "gpu_detected" in comp_data["hardware"]


def test_compute_accelerator_detection_rtx5070_simulation_toggle_and_benchmark(monkeypatch):
    import backend.compute_device as cd

    # 1. Real detection on current machine (CPU-only VM -> safe CPU fallback)
    st0 = client.get("/api/platform/compute/status")
    assert st0.status_code == 200, st0.text
    d0 = st0.json()
    assert d0["hardware"]["cpu"]["logical_cores"] >= 1
    assert d0["active_device"] in ("cpu", "cuda:0", "mps")

    # 2. Toggle GPU OFF -> CPU mode persists cleanly
    patch_cpu = client.patch("/api/platform/compute/settings", json={"gpu_enabled": False})
    assert patch_cpu.status_code == 200
    assert patch_cpu.json()["settings"]["gpu_enabled"] is False
    assert patch_cpu.json()["settings"]["mode"] == "cpu"
    assert patch_cpu.json()["using_gpu"] is False

    # 3. Security guard: reject non-localhost LLM URL
    bad_url = client.patch("/api/platform/compute/settings", json={"local_llm_url": "https://evil.example.com"})
    assert bad_url.status_code == 422

    # 4. Simulate an NVIDIA GeForce RTX 5070 PC (driver detected, runtime not installed yet -> clear cu128 install hint)
    monkeypatch.setattr(cd, "_probe_nvidia_smi", lambda: [{
        "id": "cuda:0",
        "index": 0,
        "type": "gpu",
        "vendor": "NVIDIA",
        "name": "NVIDIA GeForce RTX 5070",
        "vram_total_mb": 12288,
        "vram_free_mb": 11900,
        "driver_version": "570.86",
        "compute_capability": "12.0",
        "detected_via": "nvidia-smi",
    }])
    monkeypatch.setattr(cd, "_probe_python_gpu_runtimes", lambda: {
        "torch_installed": False, "torch_version": None, "torch_cuda_available": False,
        "torch_cuda_version": None, "torch_cuda_devices": [], "torch_mps_available": False,
        "cupy_installed": False, "cupy_cuda_available": False,
    })
    det1 = client.post("/api/platform/compute/detect").json()
    assert det1["hardware"]["gpu_detected"] is True
    assert det1["hardware"]["gpu_compute_ready"] is False
    assert det1["hardware"]["primary_gpu"]["name"] == "NVIDIA GeForce RTX 5070"
    assert "cu128" in (det1["hardware"]["install_hint"] or "")

    # 5. Simulate RTX 5070 WITH PyTorch CUDA ready -> enabling GPU activates cuda:0 immediately!
    monkeypatch.setattr(cd, "_probe_python_gpu_runtimes", lambda: {
        "torch_installed": True, "torch_version": "2.7.0+cu128", "torch_cuda_available": True,
        "torch_cuda_version": "12.8",
        "torch_cuda_devices": [{"id": "cuda:0", "index": 0, "name": "NVIDIA GeForce RTX 5070", "vram_total_mb": 12288, "compute_capability": "12.0"}],
        "torch_mps_available": False, "cupy_installed": False, "cupy_cuda_available": False,
    })
    det2 = client.post("/api/platform/compute/detect").json()
    assert det2["hardware"]["gpu_compute_ready"] is True
    # Still CPU because user turned gpu_enabled=False earlier
    assert det2["using_gpu"] is False

    # Turn GPU ON -> immediately switches active_device to cuda:0 (RTX 5070)!
    on_resp = client.patch("/api/platform/compute/settings", json={"gpu_enabled": True}).json()
    assert on_resp["using_gpu"] is True
    assert on_resp["active_device"] == "cuda:0"
    assert "RTX 5070" in on_resp["active_label"]

    # 6. Natural-language compute commands
    p_st = client.post("/api/platform/prompt", json={"prompt": "GPU 상태 감지해줘"}).json()
    assert p_st["intent"] == "compute_status"
    assert "RTX 5070" in p_st["reply_ko"]

    p_off = client.post("/api/platform/prompt", json={"prompt": "CPU 모드로 바꿔줘"}).json()
    assert p_off["intent"] == "compute_settings"
    assert p_off["data"]["compute"]["using_gpu"] is False

    # 7. Real micro-benchmark runs cleanly and returns finite ms
    bench = client.post("/api/platform/compute/benchmark")
    assert bench.status_code == 200, bench.text
    bdata = bench.json()
    assert bdata["active_backend_ms"] > 0
    assert bdata["cpu_reference_ms"] > 0

    # Clear cached mocked hardware state after test
    cd._DETECTION_CACHE = None


def test_verified_literature_accuracy_report_and_opt_in_training(tmp_path):
    # 1. Default fresh library must still have zero measured records (opt-in policy preserved!)
    st0 = client.get("/api/library/summary").json()
    assert st0["counts"]["measured"] == 0

    # 2. Literature accuracy report endpoint returns all 8 evaluated models (89 rows) with domain-guarded LOGO-CV metrics
    rep_resp = client.get("/api/platform/learning/literature-report")
    assert rep_resp.status_code == 200, rep_resp.text
    rep = rep_resp.json()
    assert rep["summary"]["total_experimental_rows"] == 89
    assert rep["summary"]["evaluated_model_pairs"] == 8
    assert rep["summary"]["promoted_model_pairs"] == 5
    assert rep["summary"]["import_rejected_rows"] == 0
    by_pair = {(e["product_id"], e["model_id"]): e for e in rep["evaluations"]}
    for ev in rep["evaluations"]:
        assert ev["domain_guard_applied_in_cv"] is True
        assert ev["cv_total_samples"] == ev["distinct_conditions"]

    # Ethylene, propylene, 1,3-butadiene, and BTX (naphtha PFR) all pass multi-group domain-guarded LOGO-CV
    eth = by_pair[("ethylene", "naphtha_steam_cracking_pfr")]
    prop_n = by_pair[("propylene", "naphtha_steam_cracking_pfr")]
    bd_n = by_pair[("butadiene", "naphtha_steam_cracking_pfr")]
    btx_n = by_pair[("btx", "naphtha_steam_cracking_pfr")]
    assert eth["promoted"] is True
    assert eth["cv_in_domain_samples"] == 11
    assert eth["cv_in_domain_groups"] == 4
    assert eth["relative_improvement_pct"] > 45.0
    assert prop_n["promoted"] is True
    assert prop_n["cv_in_domain_samples"] == 11
    assert prop_n["cv_in_domain_groups"] == 4
    assert bd_n["promoted"] is True
    assert bd_n["cv_in_domain_samples"] == 11
    assert bd_n["cv_in_domain_groups"] == 4
    assert bd_n["relative_improvement_pct"] > 60.0
    assert btx_n["promoted"] is True
    assert btx_n["cv_in_domain_samples"] == 9
    assert btx_n["cv_in_domain_groups"] == 3

    # PDH: expanded multi-group coverage (2/8 in-domain across 2/6 independent groups) passes promotion gate cleanly
    pdh = by_pair[("propylene", "propane_dehydrogenation_pfr")]
    assert pdh["promoted"] is True
    assert pdh["cv_in_domain_samples"] >= 2
    assert pdh["cv_in_domain_groups"] >= 2
    assert pdh["relative_improvement_pct"] >= 15.0

    # Styrene: all 7 validation points sit in disjoint operating corners -> 0.0% improvement, NOT promoted
    sm = by_pair[("styrene", "ethylbenzene_dehydrogenation_pfr")]
    assert sm["promoted"] is False
    assert sm["cv_in_domain_samples"] == 0
    assert sm["relative_improvement_pct"] == 0.0

    # Methanol & SMR: multi-group in-domain validation protects unbiased physics baseline against catalyst heterogeneity
    meoh = by_pair[("methanol", "methanol_synthesis_pfr")]
    assert meoh["baseline_mae"] < 2.5
    assert meoh["cv_in_domain_samples"] >= 6
    assert meoh["promoted"] is False
    smr = by_pair[("hydrogen", "smr_kinetics_pfr")]
    assert smr["cv_in_domain_samples"] >= 3
    assert smr["promoted"] is False

    # 3. Opt-in import & train via API is fast, promotes all 5 verified models, and is idempotent on repeat
    imp1 = client.post("/api/platform/learning/import-literature", json={})
    assert imp1.status_code == 200, imp1.text
    d1 = imp1.json()
    assert d1["imported_count"] == 89
    assert d1["promoted_or_active_pairs"] == rep["summary"]["promoted_model_pairs"]

    imp2 = client.post("/api/platform/learning/import-literature", json={})
    assert imp2.status_code == 200, imp2.text
    assert imp2.json()["imported_count"] == 0
    assert imp2.json()["duplicate_count"] == 89

    # 4. Continual learning status reflects the newly promoted literature-calibrated models
    learn_st = client.get("/api/platform/learning/status").json()
    assert learn_st["active_calibrated_models_count"] == rep["summary"]["promoted_model_pairs"]

    # 5. Live prediction on ethylene works across arbitrary plant throughput scale (e.g. 8500 kg/h vs 1000 kg/h)
    #    while still blocking fixed_geometry reactor_basis mismatch
    pred_eth = client.post("/api/platform/predict", json={
        "product_id": "ethylene",
        "model_id": "naphtha_steam_cracking_pfr",
        "parameters": {
            "reactor_basis": "residence_time",
            "cot_c": 850.0,
            "inlet_temperature_c": 650.0,
            "pressure_bar": 1.7,
            "pressure_drop_bar": 0.0,
            "steam_ratio": 0.5,
            "residence_time_s": 0.25,
            "feed_rate_kg_h": 8500.0,
        },
    }).json()
    assert pred_eth["learned_estimate"]["status"] == "applied"
    assert pred_eth["learned_estimate"]["calibrated_value"] < pred_eth["learned_estimate"]["physics_value"]

    pred_eth_geom = client.post("/api/platform/predict", json={
        "product_id": "ethylene",
        "model_id": "naphtha_steam_cracking_pfr",
        "parameters": {
            "reactor_basis": "fixed_geometry",
            "cot_c": 850.0,
            "inlet_temperature_c": 650.0,
            "pressure_bar": 1.7,
            "steam_ratio": 0.5,
            "coil_length_m": 65.2441,
            "feed_rate_kg_h": 1000.0,
        },
    }).json()
    assert pred_eth_geom["learned_estimate"]["status"] == "out_of_domain"
    assert "reactor_basis" in pred_eth_geom["learned_estimate"]["reason"]

    # 6. Natural-language prompt intents for literature accuracy report, opt-in training, and naphtha calibrated prediction
    p_rep = client.post("/api/platform/prompt", json={"prompt": "공개 논문 정확도 테스트 결과 보여줘"}).json()
    assert p_rep["intent"] == "literature_accuracy_report"
    assert "LOGO-CV" in p_rep["reply_ko"]
    assert "도메인 내" in p_rep["reply_ko"]

    p_imp = client.post("/api/platform/prompt", json={"prompt": "공개 논문 데이터 불러와서 학습해줘"}).json()
    assert p_imp["intent"] == "import_literature_and_train"
    assert p_imp["data"]["promoted_or_active_pairs"] == rep["summary"]["promoted_model_pairs"]

    p_bd = client.post("/api/platform/prompt", json={"prompt": "1,3-부타디엔 COT 850도 1.7bar 수율 예측해줘"}).json()
    assert p_bd["intent"] == "predict"
    assert p_bd["data"]["prediction"]["learned_estimate"]["status"] == "applied"

    # 7. CLI --eval-literature --json works cleanly
    cli_out = subprocess.run(
        [sys.executable, str(ROOT / "scripts/cli_launcher.py"), "--eval-literature", "--json", "--data-dir", str(tmp_path / "cli-lit")],
        capture_output=True, text=True, check=True,
    )
    cli_rep = json.loads(cli_out.stdout)
    assert cli_rep["summary"]["total_experimental_rows"] == 89
    assert cli_rep["summary"]["promoted_model_pairs"] == 5


def test_continual_cv_enforces_inference_domain_guard_and_coverage_gate():
    """Ensure LOGO-CV never inflates improvement on out-of-domain extrapolations or single-point coverage."""
    # Case 1: 3 triangular-corner campaigns where EVERY held-out group sits outside the other 2 groups' bounding box
    disjoint_rows = [
        (60.0, 30.0, "disj_A"),   # T < 70 when disj_A held out
        (62.0, 32.0, "disj_A"),
        (84.0, 30.0, "disj_B"),   # T > 72 when disj_B held out
        (86.0, 32.0, "disj_B"),
        (70.0, 120.0, "disj_C"),  # batch_time > 32 when disj_C held out
        (72.0, 125.0, "disj_C"),
    ]
    last_rep = None
    for t, bmin, grp in disjoint_rows:
        resp = client.post("/api/platform/measurements", json={
            "product_id": "ethyl_acetate",
            "model_id": "ethyl_acetate_br",
            "parameters": {"temperature_c": t, "batch_time_min": bmin},
            "observed_yield": _synth_ea_br_obs(t, bmin, offset=-6.0),
            "group_id": grp,
            "source": "disjoint_campaign_test",
        })
        assert resp.status_code == 200, resp.text
        last_rep = resp.json()["continual_learning"]

    assert last_rep is not None
    assert last_rep["decision"] == "keep_incumbent"
    assert last_rep["active_version"] is None
    assert last_rep["validation"]["domain_guard_applied_in_cv"] is True
    assert last_rep["validation"]["cv_in_domain_samples"] == 0
    assert last_rep["validation"]["relative_improvement_pct"] == 0.0

    # Case 2: Only 1 single point (1 group) falls inside the training fold's domain -> coverage gate blocks promotion!
    meg_model = get_model("meg_hydration_br")

    def _meg_obs(t: float, bmin: float) -> float:
        base = meg_model.predict({"temperature_c": t, "batch_time_min": bmin}, product_id="ethylene_glycol")
        return round(max(1.0, min(99.0, base["primary_metric"]["value"] - 5.0)), 3)

    single_in_dom = [
        (150.0, 20.0, "meg_A"),
        (155.0, 25.0, "meg_A"),
        (170.0, 40.0, "meg_B"),   # IN-domain when meg_B is held out (T in 150..195, batch_time in 20..65)
        (172.0, 85.0, "meg_B"),   # OOD (batch_time > 65)
        (190.0, 60.0, "meg_C"),   # OOD (T > 172)
        (195.0, 65.0, "meg_C"),   # OOD (T > 172)
    ]
    meg_rep = None
    for t, bmin, grp in single_in_dom:
        resp = client.post("/api/platform/measurements", json={
            "product_id": "ethylene_glycol",
            "model_id": "meg_hydration_br",
            "parameters": {"temperature_c": t, "batch_time_min": bmin},
            "observed_yield": _meg_obs(t, bmin),
            "group_id": grp,
            "source": "single_in_domain_test",
        })
        assert resp.status_code == 200, resp.text
        meg_rep = resp.json()["continual_learning"]

    assert meg_rep is not None
    assert meg_rep["validation"]["cv_in_domain_samples"] == 1
    assert meg_rep["validation"]["cv_in_domain_groups"] == 1
    assert meg_rep["validation"]["relative_improvement_pct"] >= 5.0
    assert meg_rep["decision"] == "keep_incumbent"
    assert meg_rep["active_version"] is None


def test_prompt_examples_prevent_accidental_mutation_and_reject_placeholders():
    """Example prompts that mutate library data must be fill-only templates and must never write fictional data."""
    ex_resp = client.get("/api/platform/prompt/examples")
    assert ex_resp.status_code == 200
    examples = ex_resp.json()["examples"]

    meas_examples = [e for e in examples if "실측" in e["label"] or "실측" in e["prompt"]]
    assert len(meas_examples) >= 1
    for ex in meas_examples:
        assert ex["fill_only"] is True
        assert ex["mutates_library"] is True
        assert "52.8" not in ex["prompt"]
        assert "<" in ex["prompt"] and ">" in ex["prompt"]

    # Even if someone submits the template prompt directly without editing placeholders, backend rejects it
    bad = client.post("/api/platform/prompt", json={"prompt": meas_examples[0]["prompt"]})
    assert bad.status_code == 422

    # Verify library still has zero measured rows
    summary = client.get("/api/library/summary").json()
    assert summary["counts"]["measured"] == 0


def test_multi_reactor_plant_train_parallel_and_series():
    """Verify real first-principles parallel (6-unit with standby & ΔT) and series (3-stage) plant train API."""
    # 1. Parallel 6-unit plant (5 online + 1 standby, two with custom ΔT, identical units cached cleanly)
    units_6 = [
        {"tag": "R-101A", "status": "online", "temp_delta_c": 0.0, "load_pct": 100.0},
        {"tag": "R-101B", "status": "online", "temp_delta_c": 5.0, "load_pct": 100.0},
        {"tag": "R-101C", "status": "online", "temp_delta_c": -5.0, "load_pct": 100.0},
        {"tag": "R-101D", "status": "online", "temp_delta_c": 0.0, "load_pct": 100.0},
        {"tag": "R-101E", "status": "online", "temp_delta_c": 0.0, "load_pct": 100.0},
        {"tag": "R-101F", "status": "standby", "temp_delta_c": 0.0, "load_pct": 100.0},
    ]
    r_par = client.post("/api/platform/plant-train", json={
        "product_id": "ethyl_acetate",
        "model_id": "ethyl_acetate_br",
        "parameters": {"temperature_c": 75.0, "batch_time_min": 60.0},
        "topology": "parallel",
        "feed_scaling_mode": "per_unit_base",
        "units": units_6,
    })
    assert r_par.status_code == 200, r_par.text
    d_par = r_par.json()
    assert d_par["summary"]["total_units"] == 6
    assert d_par["summary"]["online_units"] == 5
    assert d_par["summary"]["standby_units"] == 1
    # 3 distinct operating temperatures (75, 80, 70) -> cached to 3 real physics solves!
    assert d_par["summary"]["unique_physics_solves"] == 3
    assert abs(d_par["summary"]["plant_mass_balance_error_pct"]) < 1e-4
    assert d_par["units"][5]["status"] == "standby"
    assert d_par["units"][5]["primary_yield"] is None
    assert d_par["units"][1]["primary_yield"] > d_par["units"][2]["primary_yield"]

    # 2. Series 3-stage cascade (ammonia PFR) -> monotonically increasing cumulative yield across stages
    r_ser = client.post("/api/platform/plant-train", json={
        "product_id": "ammonia",
        "model_id": "haber_bosch_kinetics_pfr",
        "topology": "series",
        "units": [
            {"tag": "R-101", "status": "online", "temp_delta_c": 0.0, "load_pct": 100.0},
            {"tag": "R-102", "status": "online", "temp_delta_c": 0.0, "load_pct": 100.0},
            {"tag": "R-103", "status": "online", "temp_delta_c": 0.0, "load_pct": 100.0},
        ],
    })
    assert r_ser.status_code == 200, r_ser.text
    d_ser = r_ser.json()
    ys = [u["primary_yield"] for u in d_ser["units"]]
    assert ys[0] < ys[1] < ys[2]
    assert abs(d_ser["summary"]["plant_mass_balance_error_pct"]) < 1e-4




