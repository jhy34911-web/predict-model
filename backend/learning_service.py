"""Persistent, source-bound orchestration of measured-data residual learning.

The worker calculates only missing physics references.  Targets always remain
explicitly admitted measurements; simulation history is never relabelled.
"""
from __future__ import annotations

from copy import deepcopy
from datetime import datetime, timezone
import hashlib
import json
import threading

from .data_library import DataLibrary
from .learning_model import (MINIMUM_DATA, apply_residual_model,
    condition_signature, current_fingerprints, train_residual_model)
from .naphtha_model import NaphthaCrackingModel, validate_inputs


def _now():
    return datetime.now(timezone.utc).isoformat()


def _digest(value):
    payload = json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(payload.encode()).hexdigest()


def platform_estimate(service, result):
    """Legacy joint estimates only cover the ethylene and propylene targets."""
    from .continual_learning import apply_continual_calibration

    if (result["model_id"] == "naphtha_steam_cracking_pfr"
            and result["primary_metric"]["key"] in ("ethylene_yield_pct", "propylene_yield_pct")):
        legacy = service.learned_estimate(result)
        if legacy.get("status") == "applied":
            return legacy
        estimate = apply_continual_calibration(service.library, result)
        return estimate if estimate.get("status") in ("applied", "out_of_domain") else legacy
    return apply_continual_calibration(service.library, result)


class LearningService:
    """One restartable worker per application data directory/process.

    ``simulator`` is an injectable ``(parameters, composition) -> raw PFR``
    callable for isolated tests.  Production always uses the real Cantera PFR.
    Only one application process should own a particular library directory.
    """

    MAX_BASELINES_PER_CYCLE = 64

    def __init__(self, data_dir=None, calculation_lock=None, simulator=None):
        self.library = DataLibrary(data_dir)
        self._calculation_lock = calculation_lock or threading.Lock()
        self._simulator = simulator or self._real_simulation
        self._mutex = threading.RLock()
        self._stop = threading.Event()
        self._cancel = threading.Event()
        self._thread = None
        self._rerun = False
        self._closed = False
        self._failed = {}
        if self.library.get_setting("auto_train") is None:
            self.library.set_setting("auto_train", True)
        self._job = self.library.get_setting("learning_job", {
            "state": "idle", "running": False, "completed": 0, "total": 0})
        interrupted = self._job.get("running") is True
        if interrupted:
            self._set_job(state="interrupted", running=False,
                          message="이전 프로세스가 종료됐습니다. 저장한 기준 계산부터 이어갑니다.")
            self.library.record_event("learning_interrupted", {"previous_job": self._job})
        if self.library.get_setting("latest_learning_result") is None:
            self.library.set_setting("latest_learning_result", self._insufficient(self.library.eligible_measurements()))
        if self.library.get_setting("auto_train", True):
            self.request_training(reason="startup", force=interrupted)

    @staticmethod
    def _real_simulation(parameters, composition):
        return NaphthaCrackingModel().predict(parameters, composition)

    @staticmethod
    def _ids(records):
        return {record["id"] for record in records}

    @staticmethod
    def _insufficient(records):
        return {"state": "insufficient_real_data", "decision": "deferred", "candidate": None,
                "counts": {"eligible_rows": len(records),
                           "independent_groups": len({r["group_id"] for r in records})},
                "minimum_data": MINIMUM_DATA,
                "reasons": ["minimum_measured_rows_or_independent_groups_not_met"],
                "message": "독립 실측자료가 충분해질 때까지 기존 PFR을 유지합니다.",
                "plant_validated": False}

    def _set_job(self, **changes):
        with self._mutex:
            self._job = {**self._job, **changes, "updated_at": _now()}
            self.library.set_setting("learning_job", self._job)

    def _usable_model(self, records, fingerprints):
        model = self.library.active_model()
        if model is None:
            return None, "no_approved_measured_data_model"
        if model.get("status") != "approved" or model.get("fingerprints") != fingerprints:
            return None, "registered_model_not_current"
        evidence = set(model.get("train_record_ids", [])) | set(model.get("test_record_ids", []))
        if not evidence or not evidence.issubset(self._ids(records)):
            return None, "model_measurements_no_longer_admitted"
        return model, None

    def status(self):
        records = self.library.eligible_measurements()
        reason = None
        try:
            active, reason = self._usable_model(records, current_fingerprints())
        except ValueError as exc:
            active, reason = None, str(exc)
        with self._mutex:
            job = deepcopy(self._job)
            job["running"] = bool(self._thread and self._thread.is_alive())
        latest = self.library.get_setting("latest_learning_result", self._insufficient(records))
        return {"state": "running" if job["running"] else latest.get("state", "idle"),
                "job": job, "settings": {"auto_train": self.library.get_setting("auto_train", True)},
                "active_model": active, "active_model_reason": reason,
                "retained_model_id": self.library.get_setting("active_model_id"),
                "latest_result": latest, "eligible_measurements": len(records),
                "minimum_data": MINIMUM_DATA, "plant_validated": False}

    def request_training(self, reason="manual", *, force=False):
        with self._mutex:
            if self._closed:
                raise ValueError("학습 서비스가 종료됐습니다.")
            if reason != "manual" and not self.library.get_setting("auto_train", True):
                return self.status()
            if self._thread and self._thread.is_alive():
                self._rerun = True
                return self.status()
            records = self.library.eligible_measurements()
            if len(records) < MINIMUM_DATA["distinct_conditions"] or len({r["group_id"] for r in records}) < MINIMUM_DATA["independent_groups"]:
                report = self._insufficient(records)
                self.library.set_setting("latest_learning_result", report)
                self._set_job(state="insufficient_real_data", running=False, completed=0,
                              total=len(records), reason=reason, message=report["message"])
                return self.status()
            try:
                fingerprints = current_fingerprints()
            except ValueError as exc:
                self._record_failure(exc)
                return self.status()
            signature = _digest({"records": sorted(self._ids(records)), "fingerprints": fingerprints})
            if reason != "manual" and not force and signature == self.library.get_setting("last_learning_attempt_signature"):
                return self.status()
            self._failed = {}
            self._rerun = False
            self._cancel.clear()
            self._set_job(state="queued", running=True, completed=0, total=len(records),
                          reason=reason, started_at=_now(), message="실측 자료의 현재 PFR 기준값을 확인합니다.")
            self._thread = threading.Thread(target=self._worker, name="naphtha-measured-learning", daemon=True)
            self._thread.start()
            return self.status()

    def set_auto_train(self, enabled):
        if not isinstance(enabled, bool):
            raise ValueError("auto_train은 true 또는 false여야 합니다.")
        self.library.set_setting("auto_train", enabled)
        self.library.record_event("auto_train_setting", {"enabled": enabled})
        if enabled:
            return self.request_training(reason="automatic_setting")
        self._cancel.set()
        return self.status()

    def _record_failure(self, exc):
        message = str(exc)[:2000]
        report = {"state": "failed", "decision": "deferred", "candidate": None,
                  "reasons": [message], "message": "학습 작업이 완료되지 않아 기존 모델을 유지합니다.",
                  "plant_validated": False}
        self.library.set_setting("latest_learning_result", report)
        self._set_job(state="failed", running=False, message=message)
        self.library.record_event("learning_failed", {"message": message})

    def _worker(self):
        try:
            while not self._stop.is_set() and not self._cancel.is_set():
                with self._mutex:
                    self._rerun = False
                continuation = self._run_cycle()
                with self._mutex:
                    if not (continuation or self._rerun) or self._stop.is_set() or self._cancel.is_set():
                        # Deregister under the same lock as the rerun check.
                        # A new request may start another worker immediately;
                        # this worker's finalizer must not clear that handle.
                        self._finish_current_worker()
                        return
                self._stop.wait(.1)
        except Exception as exc:
            with self._mutex:
                self._record_failure(exc)
                self._finish_current_worker()
        finally:
            with self._mutex:
                self._finish_current_worker()

    def _finish_current_worker(self):
        """Called only with _mutex held; never deregister a newer worker."""
        if self._thread is not threading.current_thread():
            return
        if self._job.get("running"):
            self._set_job(state="cancelled", running=False,
                          message="학습 작업을 중단했습니다. 저장된 기준 계산과 기존 모델은 유지됩니다.")
        self._thread = None

    def _bind_reference(self, baseline, record, fingerprints):
        if (not isinstance(baseline, dict) or baseline.get("status") != "completed"
                or baseline.get("solver", {}).get("completed") is not True
                or baseline.get("balance", {}).get("passed") is not True
                or baseline.get("mechanism", {}).get("sha256") != fingerprints["mechanism_sha256"]
                or baseline.get("mechanism", {}).get("pfr_code_sha256") != fingerprints["pfr_code_sha256"]):
            raise ValueError("현재 메커니즘·실행 코드로 완료한 PFR 기준 계산이 아닙니다.")
        parameters, composition = validate_inputs(baseline.get("parameters"), baseline.get("composition"))
        expected = record["payload"]
        expected_parameters, expected_composition = validate_inputs(expected["parameters"], expected["composition"])
        if condition_signature(parameters, composition) != condition_signature(expected_parameters, expected_composition):
            raise ValueError("실측 조건과 기준 계산 조건이 다릅니다.")
        if current_fingerprints() != fingerprints:
            raise ValueError("기준 계산 중 메커니즘이나 실행 코드가 바뀌었습니다.")
        result = deepcopy(baseline)
        result["_learning_fingerprints"] = deepcopy(fingerprints)
        return result

    def _calculate_reference(self, record, fingerprints):
        while not self._stop.is_set() and not self._cancel.is_set():
            if self._calculation_lock.acquire(timeout=.2):
                try:
                    payload = record["payload"]
                    baseline = self._simulator(deepcopy(payload["parameters"]), deepcopy(payload["composition"]))
                    return self._bind_reference(baseline, record, fingerprints)
                finally:
                    self._calculation_lock.release()
        return None

    def _run_cycle(self):
        records = self.library.eligible_measurements()
        if len(records) < MINIMUM_DATA["distinct_conditions"] or len({r["group_id"] for r in records}) < MINIMUM_DATA["independent_groups"]:
            report = self._insufficient(records)
            self.library.set_setting("latest_learning_result", report)
            self._set_job(state="insufficient_real_data", running=False, total=len(records))
            return False
        fingerprints = current_fingerprints()
        cache_key = {key: fingerprints[key] for key in ("mechanism_sha256", "pfr_code_sha256")}
        signature = _digest({"records": sorted(self._ids(records)), "fingerprints": fingerprints})
        paired, reused_conditions = [], {}
        calculated = 0
        self._set_job(state="running", running=True, completed=0, total=len(records),
                      failed=len(self._failed), message="실측 조건에 대응하는 PFR 기준값을 계산합니다.")
        for record in records:
            if self._stop.is_set() or self._cancel.is_set():
                return False
            record_id = record["id"]
            if record_id in self._failed:
                continue
            condition = condition_signature(record["payload"]["parameters"], record["payload"]["composition"])
            baseline = self.library.get_baseline(record_id, cache_key)
            if baseline is None:
                baseline = reused_conditions.get(condition)
            if baseline is None:
                if calculated >= self.MAX_BASELINES_PER_CYCLE:
                    self._set_job(message="기준 계산을 저장했습니다. 남은 자료를 이어서 처리합니다.")
                    return True
                try:
                    calculated += 1
                    baseline = self._calculate_reference(record, fingerprints)
                    if baseline is None:
                        return False
                    self.library.save_simulation(baseline, label="학습용 실측 조건 PFR 기준값", source="learning_baseline")
                except Exception as exc:
                    # Missing/failed references never become zero-yield targets.
                    self._failed[record_id] = str(exc)[:1000]
                    self.library.record_event("baseline_failed", {"record_id": record_id, "message": str(exc)[:1000]})
                    self._set_job(completed=len(paired) + len(self._failed), failed=len(self._failed))
                    continue
            try:
                baseline = self._bind_reference(baseline, record, fingerprints)
                self.library.store_baseline(record_id, baseline, cache_key)
                reused_conditions[condition] = baseline
                paired.append({**record, "baseline": baseline})
            except (ValueError, KeyError, TypeError) as exc:
                self._failed[record_id] = str(exc)[:1000]
                self.library.record_event("baseline_rejected", {"record_id": record_id, "message": str(exc)[:1000]})
            self._set_job(completed=len(paired) + len(self._failed), failed=len(self._failed))
        if self._stop.is_set() or self._cancel.is_set():
            return False
        incumbent, _ = self._usable_model(records, fingerprints)
        self._set_job(state="validating", running=True, message="독립 실험군 검증과 기존 모델을 비교합니다.")
        report = train_residual_model(paired, incumbent)
        if self._stop.is_set() or self._cancel.is_set():
            return False
        if current_fingerprints() != fingerprints:
            raise ValueError("학습 중 메커니즘이나 실행 코드가 바뀌었습니다.")
        if self._ids(self.library.eligible_measurements()) != self._ids(records):
            self.library.set_setting("latest_learning_result", {
                "state": "insufficient_real_data", "decision": "deferred", "candidate": None,
                "reasons": ["measurements_changed_during_training"],
                "message": "학습 중 실측 자료가 바뀌어 현재 자료로 다시 검증합니다.", "plant_validated": False})
            self._failed = {}
            return True
        candidate = report.get("candidate")
        if candidate:
            previous = self.library.get_model(candidate["id"])
            if previous:
                without_time = lambda model: {key: value for key, value in model.items() if key != "trained_at"}
                if without_time(previous) != without_time(candidate):
                    raise ValueError("같은 모델 ID의 내용이 달라 기존 모델을 유지합니다.")
                report["candidate"] = previous
            else:
                self.library.save_model(candidate)
            if report["decision"] == "promote":
                self.library.activate_model(candidate["id"])
        report["baseline_failures"] = deepcopy(self._failed)
        report["completed_at"] = _now()
        self.library.set_setting("latest_learning_result", report)
        self.library.set_setting("last_learning_attempt_signature", signature)
        self.library.record_event("learning_completed", {
            "decision": report["decision"], "model_id": candidate.get("id") if candidate else None,
            "counts": report.get("counts"), "baseline_failures": self._failed})
        self._set_job(state="completed", running=False, completed=len(records), total=len(records),
                      failed=len(self._failed), message=report.get("message", "학습 판정을 저장했습니다."))
        return False

    def learned_estimate(self, baseline):
        records = self.library.eligible_measurements()
        try:
            fingerprints = current_fingerprints()
            model, reason = self._usable_model(records, fingerprints)
            if model is None:
                return {"status": "not_applicable", "model_id": self.library.get_setting("active_model_id"),
                        "estimated_yields": None, "reason": reason, "plant_validated": False}
            # The same provenance boundary applies to interactive predictions.
            record = {"payload": {"parameters": baseline["parameters"], "composition": baseline["composition"]}}
            reference = self._bind_reference(baseline, record, fingerprints)
            return apply_residual_model(model, reference)
        except (ValueError, KeyError, TypeError) as exc:
            return {"status": "not_applicable", "model_id": self.library.get_setting("active_model_id"),
                    "estimated_yields": None, "reason": str(exc), "plant_validated": False}

    def shutdown(self, wait=False):
        with self._mutex:
            self._closed = True
            self._stop.set()
            self._cancel.set()
            thread = self._thread
        if wait and thread and thread is not threading.current_thread():
            thread.join(timeout=25)
