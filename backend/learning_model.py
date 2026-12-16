"""Measured-data residual calibration with an immutable physics reference.

No simulation output is an observed target. This module never runs or changes
PFR kinetics: a worker must pair each eligible observation with a current,
fingerprinted PFR result. Fixed hyperparameters and campaign holdouts are used;
the holdout does not select a regularization strength or a feature set.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from copy import deepcopy
from datetime import datetime, timezone
import hashlib
import json
import math
from numbers import Real
from pathlib import Path

import numpy as np

from .naphtha_model import FEED_LABELS, MECHANISM, validate_inputs
from . import naphtha_model as physics

ROOT = Path(__file__).resolve().parents[1]
TARGETS = ("ethylene_yield_pct", "propylene_yield_pct")
PARAMETER_FEATURES = ("inlet_temperature_c", "cot_c", "pressure_bar", "pressure_drop_bar",
                      "steam_ratio", "feed_rate_kg_h", "tube_diameter_m")
METRIC_FEATURES = ("actual_residence_time_s", "coil_length_m", *TARGETS)
COMPOSITION_FEATURES = tuple(FEED_LABELS)
FEATURES = (*PARAMETER_FEATURES, *METRIC_FEATURES,
            *(f"composition_{name}_wt_pct" for name in COMPOSITION_FEATURES))
MINIMUM_DATA = {"distinct_conditions": 24, "independent_groups": 6,
                "training_rows": 12, "holdout_rows": 6}
RIDGE_ALPHA = 1.0
MIN_RELATIVE_IMPROVEMENT = 0.05
MIN_ABSOLUTE_IMPROVEMENT_PP = 0.01
HOLDOUT_SALT = "naphtha-measured-campaign-holdout-v1:"
_LOADED_LEARNER_SHA256 = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()


def _canonical(value) -> str:
    # A persisted JSON number may return as 10 instead of 10.0. Cohort and
    # condition identities must follow numeric facts rather than Python types.
    def normalized(item):
        if isinstance(item, float) and math.isfinite(item) and item.is_integer():
            return int(item)
        if isinstance(item, dict):
            return {key: normalized(element) for key, element in item.items()}
        if isinstance(item, (list, tuple)):
            return [normalized(element) for element in item]
        return item
    return json.dumps(normalized(value), sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)


def _digest(value) -> str:
    return hashlib.sha256(_canonical(value).encode()).hexdigest()


def current_fingerprints() -> dict:
    """Cache/model identity includes the actual kinetics and calculation code."""
    pfr_digest = hashlib.sha256((ROOT / "backend/naphtha_model.py").read_bytes()).hexdigest()
    learner_digest = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
    if pfr_digest != physics.LOADED_CODE_SHA256 or learner_digest != _LOADED_LEARNER_SHA256:
        raise ValueError("계산·학습 코드가 실행 중 바뀌었습니다. 서버를 재시작한 후 다시 실행하세요.")
    return {"mechanism_sha256": hashlib.sha256(Path(MECHANISM).read_bytes()).hexdigest(),
            "pfr_code_sha256": pfr_digest, "learner_code_sha256": learner_digest}


def _finite(value, name):
    if isinstance(value, bool) or not isinstance(value, Real) or not math.isfinite(value):
        raise ValueError(f"{name}은 유한한 숫자여야 합니다.")
    return float(value)


def _composition_signature(composition):
    return {name: float(composition.get(name, 0)) for name in COMPOSITION_FEATURES}


def _cohort(parameters, composition):
    return {"reactor_basis": parameters["reactor_basis"],
            "composition": _composition_signature(composition)}


def condition_signature(parameters, composition):
    """Ignore the inactive geometry/time input when identifying duplicate cases."""
    active = {name: parameters[name] for name in PARAMETER_FEATURES}
    active["reactor_basis"] = parameters["reactor_basis"]
    name = "coil_length_m" if parameters["reactor_basis"] == "fixed_geometry" else "residence_time_s"
    active[name] = parameters[name]
    return _digest({"parameters": active, "composition": _composition_signature(composition)})


def _feature_vector(baseline):
    parameters, composition = validate_inputs(baseline["parameters"], baseline["composition"])
    metrics = baseline["metrics"]
    values = [_finite(parameters[name], name) for name in PARAMETER_FEATURES]
    values += [_finite(metrics[name], name) for name in METRIC_FEATURES]
    values += [float(composition.get(name, 0)) for name in COMPOSITION_FEATURES]
    if values[len(PARAMETER_FEATURES)] <= 0 or metrics["coil_length_m"] <= 0:
        raise ValueError("실제 체류시간과 코일 길이는 양수여야 합니다.")
    return np.asarray(values, dtype=float), parameters, composition


def _physical(values):
    return bool(np.isfinite(values).all() and np.all(values >= 0) and np.all(values <= 100)
                and np.all(np.sum(values, axis=-1) <= 100 + 1e-9))


def _prepare_record(record, fingerprints):
    if record.get("kind") != "measured" or record.get("training_eligible") is not True:
        raise ValueError("not_an_admitted_measurement")
    provenance = record.get("provenance", {})
    if provenance.get("rights_confirmed") is not True or provenance.get("use_for_training") is not True:
        raise ValueError("measurement_training_permission_missing")
    payload, baseline = record["payload"], record["baseline"]
    if payload.get("yield_basis") != "dryfeed_wt_pct":
        raise ValueError("unsupported_observed_yield_basis")
    if not isinstance(record.get("id"), str) or not record["id"] or not isinstance(record.get("group_id"), str) or not record["group_id"].strip():
        raise ValueError("measurement_identity_or_group_missing")
    if baseline.get("_learning_fingerprints") != fingerprints:
        raise ValueError("baseline_calculation_fingerprint_mismatch")
    if (baseline.get("status") != "completed" or baseline.get("solver", {}).get("completed") is not True
            or baseline.get("balance", {}).get("passed") is not True
            or baseline.get("mechanism", {}).get("sha256") != fingerprints["mechanism_sha256"]):
        raise ValueError("baseline_not_completed_or_source_mismatch")
    if (baseline.get("mechanism", {}).get("pfr_code_sha256") is not None
            and baseline["mechanism"]["pfr_code_sha256"] != fingerprints["pfr_code_sha256"]):
        raise ValueError("baseline_loaded_pfr_code_mismatch")
    parameters, composition = validate_inputs(payload["parameters"], payload["composition"])
    vector, actual_parameters, actual_composition = _feature_vector(baseline)
    if condition_signature(parameters, composition) != condition_signature(actual_parameters, actual_composition):
        raise ValueError("measurement_and_baseline_condition_mismatch")
    observed = np.asarray([_finite(payload["observed_yields"][name], name) for name in TARGETS])
    physics = np.asarray([_finite(baseline["metrics"][name], name) for name in TARGETS])
    if not _physical(observed) or not _physical(physics):
        raise ValueError("observed_or_reference_yield_outside_physical_guard")
    return {"id": record["id"], "group_id": record["group_id"].strip(), "features": vector,
            "cohort": _cohort(parameters, composition), "baseline": physics, "observed": observed,
            "condition": condition_signature(parameters, composition), "record": record}


def _holdout_group(group_id):
    # Stable for future imports; adding a new group never reassigns old groups.
    return hashlib.sha256((HOLDOUT_SALT + group_id).encode()).digest()[0] % 5 == 0


def _samples_and_groups(rows):
    """Collapse condition replicates and connect groups sharing a condition.

    All connected campaigns must stay in a single partition. If any campaign
    was assigned to holdout, its entire connected component stays in holdout.
    Replicates are averaged once, so repeating an observation cannot increase
    either effective sample count or its fitting weight.
    """
    parent = {row["group_id"]: row["group_id"] for row in rows}
    def find(name):
        while parent[name] != name:
            parent[name] = parent[parent[name]]
            name = parent[name]
        return name
    def union(a, b):
        a, b = find(a), find(b)
        if a != b:
            parent[max(a, b)] = min(a, b)
    conditions = defaultdict(list)
    for row in rows:
        conditions[row["condition"]].append(row)
    for replicas in conditions.values():
        for row in replicas[1:]:
            union(replicas[0]["group_id"], row["group_id"])
    components = defaultdict(set)
    for name in parent:
        components[find(name)].add(name)
    samples = []
    for signature, replicas in sorted(conditions.items()):
        replicas.sort(key=lambda row: row["id"])
        first = replicas[0]
        if any(not np.allclose(row["baseline"], first["baseline"], rtol=0, atol=1e-6) for row in replicas[1:]):
            raise ValueError("동일 조건의 물리 모델 기준값이 일치하지 않습니다.")
        groups = sorted(components[find(first["group_id"])])
        samples.append({**first, "record_ids": sorted(row["id"] for row in replicas),
                        "observed": np.mean([row["observed"] for row in replicas], axis=0),
                        "groups": groups, "component": _digest(groups),
                        "holdout": any(_holdout_group(group) for group in groups)})
    return samples, components


def _deferred(counts, reasons, rejected=None, cohorts=None):
    return {"state": "insufficient_real_data", "decision": "deferred", "candidate": None,
            "counts": counts, "minimum_data": MINIMUM_DATA, "reasons": reasons,
            "message": "학습에 사용할 독립 실측자료가 부족하거나 조건이 맞지 않아 물리 모델을 유지합니다.",
            "excluded_reasons": dict(rejected or {}), "cohorts": cohorts or [],
            "plant_validated": False}


def _model_prediction(model, sample):
    if model.get("fingerprints") != current_fingerprints():
        return None, "model_calculation_fingerprint_mismatch"
    if model.get("cohort") != sample["cohort"]:
        return None, "composition_or_reactor_basis_outside_training_cohort"
    vector = sample["features"]
    low, high = np.asarray(model["domain"]["minimum"]), np.asarray(model["domain"]["maximum"])
    tolerance = 1e-8 * np.maximum(1.0, np.maximum(np.abs(low), np.abs(high)))
    if np.any(vector < low - tolerance) or np.any(vector > high + tolerance):
        return None, "operating_conditions_outside_training_domain"
    scale = np.asarray(model["scaler"]["scale"])
    mean = np.asarray(model["scaler"]["mean"])
    standardized = (vector - mean) / scale
    correction = np.r_[1.0, standardized] @ np.asarray(model["coefficients"])
    estimate = sample["baseline"] + correction
    if not _physical(estimate):
        return None, "corrected_yields_outside_physical_guard"
    return estimate, None


def train_residual_model(records: list[dict], current_model: dict | None = None) -> dict:
    """Fit one fixed ridge candidate on a frozen group split, or explain why not.

    The active model's exact-composition/reactor-basis cohort is retained when
    present. Otherwise choose the cohort with the most distinct conditions.
    Other cohorts remain preserved data, rather than being silently combined.
    """
    fingerprints = current_fingerprints()
    if fingerprints["learner_code_sha256"] != _LOADED_LEARNER_SHA256:
        raise ValueError("학습 코드가 실행 중 바뀌었습니다. 서버를 재시작한 후 다시 학습하세요.")
    if not isinstance(records, list):
        raise ValueError("실측 기록 목록이 필요합니다.")
    prepared, excluded = [], Counter()
    for record in records:
        try:
            prepared.append(_prepare_record(record, fingerprints))
        except (ValueError, KeyError, TypeError) as exc:
            excluded[str(exc)] += 1
    by_cohort = defaultdict(list)
    for row in prepared:
        by_cohort[_canonical(row["cohort"])].append(row)
    cohort_counts = [{"cohort": rows[0]["cohort"], "records": len(rows),
                      "distinct_conditions": len({row["condition"] for row in rows})}
                     for _, rows in sorted(by_cohort.items())]
    counts = {"eligible_rows": len(prepared), "distinct_conditions": 0,
              "independent_groups": 0, "training_rows": 0, "holdout_rows": 0}
    if not prepared:
        return _deferred(counts, ["no_eligible_measured_yields"], excluded, cohort_counts)
    cohort_key = _canonical(current_model["cohort"]) if current_model and "cohort" in current_model else max(
        by_cohort, key=lambda key: (len({row["condition"] for row in by_cohort[key]}), key))
    if cohort_key not in by_cohort:
        return _deferred(counts, ["active_model_cohort_has_no_new_eligible_data"], excluded, cohort_counts)
    rows = by_cohort[cohort_key]
    samples, groups = _samples_and_groups(rows)
    training = [row for row in samples if not row["holdout"]]
    holdout = [row for row in samples if row["holdout"]]
    counts.update({"cohort_rows": len(rows), "distinct_conditions": len(samples),
                   "independent_groups": len(groups), "training_rows": len(training), "holdout_rows": len(holdout)})
    reasons = [f"minimum_{name}_not_met" for name, minimum in MINIMUM_DATA.items() if counts[name] < minimum]
    if reasons:
        return _deferred(counts, reasons, excluded, cohort_counts)
    train_ids = sorted({name for row in training for name in row["record_ids"]})
    test_ids = sorted({name for row in holdout for name in row["record_ids"]})
    train_conditions = sorted(row["condition"] for row in training)
    test_conditions = sorted(row["condition"] for row in holdout)
    if current_model and (set(current_model.get("train_record_ids", [])) & set(test_ids)
                          or set(current_model.get("train_condition_signatures", [])) & set(test_conditions)):
        return _deferred(counts, ["incumbent_training_data_overlaps_current_holdout"], excluded, cohort_counts)
    x = np.stack([row["features"] for row in training])
    y = np.stack([row["observed"] - row["baseline"] for row in training])
    mean, scale = x.mean(axis=0), x.std(axis=0)
    scale = np.where(scale > 1e-12, scale, 1.0)
    design = np.column_stack([np.ones(len(x)), (x - mean) / scale])
    penalty = np.eye(design.shape[1]) * RIDGE_ALPHA
    penalty[0, 0] = 0.0
    coefficients = np.linalg.solve(design.T @ design + penalty, design.T @ y)
    candidate = {"id": "", "status": "rejected", "trained_at": datetime.now(timezone.utc).isoformat(),
        "algorithm": "fixed-ridge-physics-residual-v1", "ridge_alpha": RIDGE_ALPHA,
        "feature_names": list(FEATURES), "targets": list(TARGETS), "cohort": rows[0]["cohort"],
        "fingerprints": fingerprints, "scaler": {"mean": mean.tolist(), "scale": scale.tolist()},
        "coefficients": coefficients.tolist(), "domain": {"minimum": x.min(axis=0).tolist(), "maximum": x.max(axis=0).tolist()},
        "train_record_ids": train_ids, "test_record_ids": test_ids,
        "train_condition_signatures": train_conditions, "test_condition_signatures": test_conditions,
        "training_data_sha256": _digest([{ "ids": row["record_ids"], "condition": row["condition"],
                         "observed": row["observed"].tolist(), "baseline": row["baseline"].tolist()} for row in samples]),
        "counts": counts, "plant_validated": False,
        "scope_notice": "Measured-data correction for two yields only; raw PFR species, profiles and mass balances remain separate.",
        "validation": {"split": "frozen campaign hash; linked duplicate conditions kept together",
                       "train_groups": sorted({g for row in training for g in row["groups"]}),
                       "holdout_groups": sorted({g for row in holdout for g in row["groups"]}),
                       "holdout_used_for_fitting_or_hyperparameter_selection": False,
                       "repeated_monitoring_notice": "Repeated promotion checks reuse a monitoring holdout; independent prospective validation is still required."}}
    predicted, inapplicable = [], []
    for sample in holdout:
        estimate, reason = _model_prediction(candidate, sample)
        if estimate is None:
            inapplicable.append(reason)
        else:
            predicted.append(estimate)
    reasons = []
    validation = candidate["validation"]
    observed = np.stack([row["observed"] for row in holdout])
    reference = np.stack([row["baseline"] for row in holdout])
    baseline_mae = np.mean(np.abs(reference - observed), axis=0)
    validation["baseline_mae_pp"] = dict(zip(TARGETS, map(float, baseline_mae)))
    if inapplicable:
        reasons.append("holdout_outside_supported_candidate_domain_or_physical_guard")
        validation.update({"candidate_mae_pp": None, "improvement_fraction": None,
                           "unsupported_holdout_rows": len(inapplicable), "unsupported_reasons": dict(Counter(inapplicable))})
    else:
        candidate_mae = np.mean(np.abs(np.stack(predicted) - observed), axis=0)
        improvement = np.divide(baseline_mae - candidate_mae, baseline_mae,
                                out=np.zeros_like(baseline_mae), where=baseline_mae > 0)
        validation.update({"candidate_mae_pp": dict(zip(TARGETS, map(float, candidate_mae))),
                           "improvement_fraction": dict(zip(TARGETS, map(float, improvement))),
                           "minimum_relative_improvement": MIN_RELATIVE_IMPROVEMENT,
                           "minimum_absolute_improvement_pp": MIN_ABSOLUTE_IMPROVEMENT_PP})
        if not np.all((baseline_mae - candidate_mae >= MIN_ABSOLUTE_IMPROVEMENT_PP)
                      & (improvement >= MIN_RELATIVE_IMPROVEMENT)):
            reasons.append("both_product_holdout_improvement_gate_not_met")
        if current_model:
            previous = [_model_prediction(current_model, row)[0] for row in holdout]
            if any(value is None for value in previous):
                reasons.append("incumbent_cannot_be_independently_compared_on_same_holdout")
            else:
                incumbent_mae = np.mean(np.abs(np.stack(previous) - observed), axis=0)
                validation["incumbent_mae_pp_same_holdout"] = dict(zip(TARGETS, map(float, incumbent_mae)))
                if np.any(candidate_mae > incumbent_mae + 1e-9):
                    reasons.append("candidate_worse_than_incumbent_on_same_holdout")
    if current_fingerprints() != fingerprints:
        raise ValueError("학습 중 반응 메커니즘이나 계산 코드가 바뀌었습니다. 결과를 저장하지 않습니다.")
    accepted = not reasons
    candidate["status"] = "approved" if accepted else "rejected"
    candidate["decision_reasons"] = reasons
    candidate["id"] = "residual-" + _digest({key: value for key, value in candidate.items() if key not in ("id", "trained_at")})[:24]
    return {"state": "candidate_approved" if accepted else "candidate_rejected",
            "decision": "promote" if accepted else "reject", "candidate": candidate, "counts": counts,
            "minimum_data": MINIMUM_DATA, "reasons": reasons, "excluded_reasons": dict(excluded),
            "cohorts": cohort_counts, "validation": validation, "plant_validated": False,
            "message": "독립 실측 검증 기준을 통과한 보정 후보입니다." if accepted else "검증 기준을 통과하지 못해 기존 모델을 유지합니다."}


def apply_residual_model(model: dict | None, baseline: dict) -> dict:
    """Return a separate two-yield estimate. Never mutate physics or balances."""
    inactive = {"status": "not_applicable", "model_id": model.get("id") if model else None,
                "estimated_yields": None, "plant_validated": False}
    if not model:
        return {**inactive, "reason": "no_approved_measured_data_model"}
    if model.get("status") not in ("approved", "active", "promoted", "accepted"):
        return {**inactive, "reason": "model_not_approved"}
    try:
        fingerprints = current_fingerprints()
        if baseline.get("_learning_fingerprints") != fingerprints:
            return {**inactive, "reason": "physics_reference_calculation_fingerprint_mismatch"}
        if (baseline.get("mechanism", {}).get("sha256") != fingerprints["mechanism_sha256"]
                or baseline.get("status") != "completed" or baseline.get("solver", {}).get("completed") is not True
                or baseline.get("balance", {}).get("passed") is not True):
            return {**inactive, "reason": "physics_reference_not_current_and_complete"}
        if (baseline.get("mechanism", {}).get("pfr_code_sha256") is not None
                and baseline["mechanism"]["pfr_code_sha256"] != fingerprints["pfr_code_sha256"]):
            return {**inactive, "reason": "physics_reference_loaded_pfr_code_mismatch"}
        vector, parameters, composition = _feature_vector(baseline)
        sample = {"features": vector, "cohort": _cohort(parameters, composition),
                  "baseline": np.asarray([_finite(baseline["metrics"][name], name) for name in TARGETS])}
        estimate, reason = _model_prediction(model, sample)
        if estimate is None:
            return {**inactive, "reason": reason}
        return {"status": "applied", "model_id": model["id"],
                "estimated_yields": dict(zip(TARGETS, map(float, estimate))),
                "baseline_yields": dict(zip(TARGETS, map(float, sample["baseline"]))),
                "validation": deepcopy(model["validation"]), "plant_validated": False,
                "scope_notice": model["scope_notice"],
                "reason": "approved_model_within_training_cohort_and_domain"}
    except (ValueError, KeyError, TypeError, IndexError):
        return {**inactive, "reason": "incomplete_or_invalid_model_or_reference"}


train = train_residual_model
apply = apply_residual_model
