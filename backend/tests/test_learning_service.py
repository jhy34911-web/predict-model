"""Isolated orchestration fixtures; invented observations never enter user data."""
from copy import deepcopy
import threading
import time

import pytest

import backend.learning_service as module
from backend.learning_model import _holdout_group, current_fingerprints
from backend.learning_service import LearningService
from backend.naphtha_model import DEFAULT_COMPOSITION, DEFAULTS, SimulationBudgetExceeded


def measured_rows():
    training = [f"service-test-only-group-{i}" for i in range(100)
                if not _holdout_group(f"service-test-only-group-{i}")][:5]
    heldout = next(f"service-test-only-group-{i}" for i in range(100)
                   if _holdout_group(f"service-test-only-group-{i}"))
    names = [*training[:2], heldout, *training[2:]]
    rows = []
    for group_index, name in enumerate(names):
        for point in range(6):
            p = {**DEFAULTS, "cot_c": 800 + 20 * point,
                 "steam_ratio": .4 + .02 * group_index, "residence_time_s": .1 + .02 * point}
            ethylene = 30 + point + p["steam_ratio"]
            propylene = 9 + .2 * point
            rows.append({"parameters": p, "composition": deepcopy(DEFAULT_COMPOSITION),
                         "observed_yields": {"ethylene_yield_pct": ethylene + 2,
                                             "propylene_yield_pct": propylene + 1},
                         "yield_basis": "dryfeed_wt_pct", "group_id": name,
                         "source": "generated service test fixture, not an observation",
                         "observed_date": "2026-01-01", "rights_confirmed": True,
                         "use_for_training": True, "citation": "test only", "uncertainty": None})
    return rows


def reference(p, composition):
    fp = current_fingerprints()
    point = int(round((p["cot_c"] - 800) / 20))
    group_index = int(round((p["steam_ratio"] - .4) / .02))
    return {"status": "completed", "parameters": deepcopy(p), "composition": deepcopy(composition),
            "mechanism": {"sha256": fp["mechanism_sha256"], "pfr_code_sha256": fp["pfr_code_sha256"]},
            "metrics": {"ethylene_yield_pct": 30 + point + p["steam_ratio"],
                        "propylene_yield_pct": 9 + .2 * point,
                        "actual_residence_time_s": p["residence_time_s"],
                        "coil_length_m": 40 + 2 * point + group_index},
            "solver": {"completed": True}, "balance": {"passed": True}}


def finished(service, timeout=12):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        status = service.status()
        if not status["job"]["running"]:
            return status
        time.sleep(.01)
    raise AssertionError(service.status())


def train(service):
    service.library.import_measurements(measured_rows())
    service.request_training(reason="measurement_import")
    return finished(service)


def test_library_only_values_do_not_start_physics_or_invent_real_targets(tmp_path):
    def never(*args):
        raise AssertionError("No actual compatible observations")
    service = LearningService(tmp_path, simulator=never)
    try:
        status = service.request_training()
        assert status["state"] == "insufficient_real_data"
        assert status["eligible_measurements"] == 0
        assert status["settings"]["auto_train"] is True
        assert status["active_model"] is None
        assert service.library.summary()["counts"] == {"simulation": 3, "verification": 1,
                                                      "external_observation": 57, "measured": 0}
    finally:
        service.shutdown(wait=True)


def test_autonomous_pairing_promotion_cache_and_restart_preserve_values(tmp_path):
    calls = []
    def simulator(p, composition):
        calls.append(deepcopy(p))
        return reference(p, composition)
    service = LearningService(tmp_path, simulator=simulator)
    try:
        status = train(service)
        assert status["state"] == "candidate_approved", status
        assert len(calls) == 36
        assert status["latest_result"]["decision"] == "promote"
        first_model = status["active_model"]["id"]
        sample = measured_rows()[12]
        raw = reference(sample["parameters"], sample["composition"])
        untouched = deepcopy(raw)
        learned = service.learned_estimate(raw)
        assert learned["status"] == "applied"
        assert learned["estimated_yields"]["ethylene_yield_pct"] == pytest.approx(raw["metrics"]["ethylene_yield_pct"] + 2)
        assert raw == untouched
        assert service.library.summary()["counts"]["simulation"] == 39
        for _ in range(2):
            service.request_training()
            assert finished(service)["state"] == "candidate_approved"
        assert len(calls) == 36, "Current raw baselines must be reused"
        assert service.library.get_model(first_model)["status"] == "approved"
        assert len(service.library.list_models()) <= 2
        before_restart = service.library.summary()
    finally:
        service.shutdown(wait=True)
    restored = LearningService(tmp_path, simulator=simulator)
    try:
        assert not restored.status()["job"]["running"]
        assert restored.status()["active_model"] is not None
        assert restored.library.summary() == before_restart
        assert len(calls) == 36
    finally:
        restored.shutdown(wait=True)


def test_failed_or_rejected_training_retains_approved_model(tmp_path, monkeypatch):
    service = LearningService(tmp_path, simulator=reference)
    try:
        assert train(service)["state"] == "candidate_approved"
        original = service.library.active_model()
        def reject(records, current_model=None):
            assert current_model["id"] == original["id"]
            candidate = {**deepcopy(original), "id": "test-only-rejected-version", "status": "rejected"}
            return {"state": "candidate_rejected", "decision": "reject", "candidate": candidate,
                    "counts": {"eligible_rows": len(records)}, "message": "test-only rejection"}
        monkeypatch.setattr(module, "train_residual_model", reject)
        service.request_training()
        assert finished(service)["state"] == "candidate_rejected"
        assert service.library.active_model()["id"] == original["id"]
        assert service.library.get_model("test-only-rejected-version")["status"] == "rejected"
        def fail(*args):
            raise ValueError("test-only interrupted fitting")
        monkeypatch.setattr(module, "train_residual_model", fail)
        service.request_training()
        assert finished(service)["state"] == "failed"
        assert service.library.active_model()["id"] == original["id"]
    finally:
        service.shutdown(wait=True)


def test_missing_loaded_code_marker_and_timeouts_never_become_zero_targets(tmp_path):
    calls = []
    def invalid(p, composition):
        calls.append(1)
        if len(calls) % 2:
            raise SimulationBudgetExceeded(20, 20.1)
        result = reference(p, composition)
        result["mechanism"].pop("pfr_code_sha256")
        return result
    service = LearningService(tmp_path, simulator=invalid)
    try:
        status = train(service)
        assert status["active_model"] is None
        assert status["state"] == "insufficient_real_data"
        assert len(status["latest_result"]["baseline_failures"]) == 36
        assert service.library.summary()["counts"]["simulation"] == 3
        assert service.library.export_library()["baselines"] == []
    finally:
        service.shutdown(wait=True)


def test_removed_training_permission_disables_application_without_erasing_history(tmp_path):
    service = LearningService(tmp_path, simulator=reference)
    try:
        assert train(service)["active_model"] is not None
        model = service.library.active_model()
        revoked = measured_rows()[0]
        revoked["use_for_training"] = False
        service.library.import_measurements([revoked])
        sample = measured_rows()[12]
        result = service.learned_estimate(reference(sample["parameters"], sample["composition"]))
        assert result["status"] == "not_applicable"
        assert result["reason"] == "model_measurements_no_longer_admitted"
        assert service.status()["active_model"] is None
        assert service.library.get_model(model["id"])["status"] == "approved"
    finally:
        service.shutdown(wait=True)


def test_cancellation_while_waiting_for_physics_lock_runs_no_prediction(tmp_path):
    gate = threading.Lock()
    gate.acquire()
    calls = []
    def simulator(*args):
        calls.append(1)
        return reference(*args)
    service = LearningService(tmp_path, calculation_lock=gate, simulator=simulator)
    try:
        service.library.import_measurements(measured_rows())
        service.request_training()
        assert service.status()["job"]["running"]
        service.set_auto_train(False)
        assert finished(service)["job"]["state"] == "cancelled"
        assert calls == []
        assert service.library.active_model() is None
    finally:
        gate.release()
        service.shutdown(wait=True)


def test_cancelled_cached_work_resumes_on_restart_without_recomputing(tmp_path):
    calls = []
    def simulator(*args):
        calls.append(1)
        return reference(*args)
    service = LearningService(tmp_path, simulator=simulator)
    service.MAX_BASELINES_PER_CYCLE = 2
    service.library.import_measurements(measured_rows())
    service.request_training()
    deadline = time.monotonic() + 5
    while len(calls) < 2 and time.monotonic() < deadline:
        time.sleep(.01)
    service.shutdown(wait=True)
    partial = len(service.library.export_library()["baselines"])
    assert 0 < partial < 36
    restored = LearningService(tmp_path, simulator=simulator)
    try:
        assert finished(restored)["state"] == "candidate_approved"
        assert len(calls) == 36
        assert len(restored.library.export_library()["baselines"]) == 36
    finally:
        restored.shutdown(wait=True)


def test_request_during_running_job_is_coalesced_without_losing_pending_work(tmp_path):
    entered, release = threading.Event(), threading.Event()
    calls = []
    def simulator(*args):
        calls.append(1)
        if len(calls) == 1:
            entered.set()
            assert release.wait(5)
        return reference(*args)
    service = LearningService(tmp_path, simulator=simulator)
    try:
        service.library.import_measurements(measured_rows())
        service.request_training()
        assert entered.wait(5)
        service.request_training()
        release.set()
        assert finished(service)["state"] == "candidate_approved"
        completed = [event for event in service.library.list_events() if event["kind"] == "learning_completed"]
        assert len(completed) == 2
        assert len(calls) == 36, "The coalesced pass reuses completed references"
    finally:
        release.set()
        service.shutdown(wait=True)
