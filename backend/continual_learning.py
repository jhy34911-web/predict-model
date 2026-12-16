"""Multi-chemical continual residual self-learning engine (existing + new data).

Preserves strict scientific honesty and provenance boundaries:
  - Never trains on self-generated simulation outputs; only explicitly admitted
    real measurements (`kind == "measured"`, `training_eligible == True`) are used.
  - Never mutates first-principles PFR/CSTR/BR/Equilibrium kinetic parameters.
  - Learns standardized Ridge residual corrections Δy(x) = y_measured - y_physics(x)
    over all accumulated measurements (existing + newly ingested) for each
    (product_id, model_id) pair.
  - Validates strictly via Leave-One-Group-Out cross-validation across independent
    `group_id` campaigns (preventing campaign leakage or duplicate inflation).
  - Promotes a new version v(N+1) only when out-of-group MAE beats the raw
    physics baseline by >= 5% (and >= 0.05 units) without regressing against
    the previously approved calibration version.
"""
from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timezone
import hashlib
import json
import math
from pathlib import Path
from typing import Any

import numpy as np

from .process_models import get_model

ROOT = Path(__file__).resolve().parents[1]
MINIMUM_CONTINUAL_DATA = {"distinct_conditions": 6, "independent_groups": 3}
RIDGE_ALPHA = 1.0
RIDGE_ALPHA_GRID = (1.0, 10.0, 100.0, float("inf"))
MIN_RELATIVE_IMPROVEMENT = 0.05
MIN_ABSOLUTE_IMPROVEMENT = 0.05
SETTINGS_ACTIVE_KEY = "continual_learning_active_models"
SETTINGS_HISTORY_KEY = "continual_learning_history"
SETTINGS_REPORTS_KEY = "continual_learning_latest_reports"


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _canonical(value: Any) -> str:
    def normalized(item):
        if isinstance(item, float) and math.isfinite(item) and item.is_integer():
            return int(item)
        if isinstance(item, dict):
            return {k: normalized(v) for k, v in item.items()}
        if isinstance(item, (list, tuple)):
            return [normalized(v) for v in item]
        return item

    return json.dumps(normalized(value), sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)


def _digest(value: Any) -> str:
    return hashlib.sha256(_canonical(value).encode()).hexdigest()


def continual_fingerprint(model_id: str) -> dict[str, str]:
    files = {
        "process_models_sha256": ROOT / "backend/process_models.py",
        "reactor_models_sha256": ROOT / "backend/reactor_models.py",
        "continual_learner_sha256": Path(__file__),
    }
    fp = {"model_id": model_id}
    for key, path in files.items():
        fp[key] = hashlib.sha256(path.read_bytes()).hexdigest() if path.exists() else ""
    return fp


def _model_key(product_id: str, model_id: str) -> str:
    return f"{product_id}::{model_id}"


def _numeric_feature_names(schema: dict[str, Any]) -> list[str]:
    names = []
    for field in schema.get("parameter_fields", []):
        if field.get("type") == "number" and field.get("key") in schema.get("bounds", {}):
            names.append(field["key"])
    return sorted(names)


def _extract_feature_vector(
    parameters: dict[str, Any],
    physics_value: float,
    feature_names: list[str],
    defaults: dict[str, Any],
) -> np.ndarray:
    vals: list[float] = []
    for name in feature_names:
        raw = parameters.get(name, defaults.get(name))
        if isinstance(raw, bool) or not isinstance(raw, (int, float)) or not math.isfinite(float(raw)):
            raise ValueError(f"특성 값 {name}이 유효한 숫자가 아닙니다.")
        vals.append(float(raw))
    if not math.isfinite(float(physics_value)):
        raise ValueError("물리 기준 예측값이 유효한 숫자가 아닙니다.")
    vals.append(float(physics_value))
    return np.asarray(vals, dtype=float)


def _fit_ridge(
    X: np.ndarray,
    y_residual: np.ndarray,
    alpha: float = RIDGE_ALPHA,
    library=None,
) -> tuple[np.ndarray, np.ndarray, np.ndarray, str]:
    """Fit standardized Ridge regression on active compute device (GPU if enabled & ready, else CPU)."""
    if math.isinf(alpha):
        mean = X.mean(axis=0)
        scale = np.ones(X.shape[1], dtype=float)
        coeffs = np.zeros(X.shape[1] + 1, dtype=float)
        coeffs[0] = float(np.mean(y_residual))
        return mean, scale, coeffs, "cpu (bias-shrinkage)"
    from .compute_device import solve_ridge_accelerated
    return solve_ridge_accelerated(X, y_residual, alpha=alpha, library=library)


def _predict_ridge(x: np.ndarray, mean: np.ndarray, scale: np.ndarray, coeffs: np.ndarray) -> float:
    z = (x - mean) / scale
    return float(np.r_[1.0, z] @ coeffs)


def _select_ridge_alpha(train_rows: list[dict[str, Any]], library=None) -> float:
    """Select Ridge regularization strength strictly within `train_rows` via inner LOGO-CV (zero test leakage)."""
    if len(train_rows) < 4:
        return float("inf")
    inner_groups = sorted({r["component"] for r in train_rows})
    best_alpha = float("inf")
    best_mae = float("inf")
    for alpha in RIDGE_ALPHA_GRID:
        errs: list[float] = []
        if len(inner_groups) >= 2:
            for inner_held in inner_groups:
                tr = [r for r in train_rows if r["component"] != inner_held]
                va = [r for r in train_rows if r["component"] == inner_held]
                if len(tr) < 2:
                    continue
                X_tr = np.vstack([r["features"] for r in tr])
                y_tr = np.asarray([r["observed"] - r["physics"] for r in tr], dtype=float)
                m, s, c, _ = _fit_ridge(X_tr, y_tr, alpha=alpha, library=library)
                for v in va:
                    pred = v["physics"] + _predict_ridge(v["features"], m, s, c)
                    if not (0.0 <= pred <= 100.0):
                        pred = v["physics"]
                    errs.append(abs(v["observed"] - pred))
        if not errs:
            for idx in range(len(train_rows)):
                tr = [r for j, r in enumerate(train_rows) if j != idx]
                v = train_rows[idx]
                if len(tr) < 2:
                    continue
                X_tr = np.vstack([r["features"] for r in tr])
                y_tr = np.asarray([r["observed"] - r["physics"] for r in tr], dtype=float)
                m, s, c, _ = _fit_ridge(X_tr, y_tr, alpha=alpha, library=library)
                pred = v["physics"] + _predict_ridge(v["features"], m, s, c)
                if not (0.0 <= pred <= 100.0):
                    pred = v["physics"]
                errs.append(abs(v["observed"] - pred))
        mae = float(np.mean(errs)) if errs else float("inf")
        if mae < best_mae - 1e-9:
            best_mae = mae
            best_alpha = alpha
    return best_alpha


def _collect_process_measurements(
    library,
    product_id: str | None = None,
    model_id: str | None = None,
) -> list[dict[str, Any]]:
    """Return deduplicated, training-eligible multi-chemical measurements from DataLibrary."""
    records = library.list_records(kind="measured", limit=10000, product_id=product_id, model_id=model_id)
    seen: set[str] = set()
    accepted: list[dict[str, Any]] = []
    for rec in records:
        prov = rec.get("provenance") or {}
        if prov.get("origin") != "chemical_process_measurement":
            continue
        identity = prov.get("measurement_identity") or rec["id"]
        if identity in seen:
            continue
        seen.add(identity)
        if rec.get("training_eligible") is True and rec.get("compatible") is True:
            accepted.append(rec)
    return accepted


def _resolve_observed_value(observed_yields: dict[str, Any], primary_key: str) -> float | None:
    if primary_key in observed_yields and isinstance(observed_yields[primary_key], (int, float)):
        return float(observed_yields[primary_key])
    # Allow explicit generic aliases if only one yield metric was recorded
    for alias in ("yield_pct", "primary_yield_pct", "target_yield_pct"):
        if alias in observed_yields and isinstance(observed_yields[alias], (int, float)):
            return float(observed_yields[alias])
    if len(observed_yields) == 1:
        val = next(iter(observed_yields.values()))
        if isinstance(val, (int, float)):
            return float(val)
    return None


def _pair_and_collapse_samples(
    library,
    product_id: str,
    model_id: str,
    records: list[dict[str, Any]],
    fingerprint: dict[str, str],
) -> tuple[list[dict[str, Any]], list[str], str, str, list[str]]:
    """Compute/reuse cached physics baselines, deduplicate replicates, and connect shared groups."""
    model = get_model(model_id)
    schema = model.schema(product_id=product_id)
    feature_names = _numeric_feature_names(schema)
    defaults = schema.get("defaults", {})
    baseline_cache: dict[str, Any] = dict(library.get_setting("continual_learning_baseline_cache", {}) or {})
    cache_dirty = False
    fp_sig = _digest({"continual_fp": fingerprint, "product_id": product_id, "model_id": model_id})

    prepared = []
    excluded: list[str] = []
    primary_key = ""
    primary_unit = "wt%"

    for rec in records:
        payload = rec.get("payload") or {}
        params = {**defaults, **(payload.get("parameters") or {})}
        comp = payload.get("composition") or None
        group_id = str(rec.get("group_id") or "").strip()
        if not group_id:
            excluded.append(f"{rec['id']}: missing_group_id")
            continue

        b_key = f"{rec['id']}::{fp_sig[:16]}"
        baseline = baseline_cache.get(b_key)
        if baseline is None:
            try:
                raw_pred = model.predict(params, comp if comp else None, product_id=product_id)
                baseline = {
                    "parameters": raw_pred["parameters"],
                    "composition": raw_pred.get("composition") or {},
                    "primary_metric": raw_pred["primary_metric"],
                }
                baseline_cache[b_key] = baseline
                cache_dirty = True
            except Exception as exc:
                excluded.append(f"{rec['id']}: baseline_failed({exc})")
                continue

        pm = baseline.get("primary_metric") or {}
        primary_key = pm.get("key") or primary_key
        primary_unit = pm.get("unit") or primary_unit
        physics_val = pm.get("value")
        obs_val = _resolve_observed_value(payload.get("observed_yields") or {}, primary_key)
        if obs_val is None or not isinstance(physics_val, (int, float)) or not math.isfinite(physics_val):
            excluded.append(f"{rec['id']}: target_metric_mismatch")
            continue
        if not (0.0 <= obs_val <= 100.0 and 0.0 <= float(physics_val) <= 100.0):
            excluded.append(f"{rec['id']}: outside_physical_bounds")
            continue

        try:
            vec = _extract_feature_vector(baseline["parameters"], float(physics_val), feature_names, defaults)
        except ValueError as exc:
            excluded.append(f"{rec['id']}: {exc}")
            continue

        cond_sig = _digest({"parameters": baseline["parameters"], "composition": baseline.get("composition") or {}})
        prepared.append({
            "id": rec["id"],
            "group_id": group_id,
            "condition": cond_sig,
            "features": vec,
            "physics": float(physics_val),
            "observed": float(obs_val),
        })

    if cache_dirty:
        library.set_setting("continual_learning_baseline_cache", baseline_cache)

    if not prepared:
        return [], feature_names, primary_key, primary_unit, excluded

    # Union-find to keep groups sharing an identical physical condition together
    parent = {row["group_id"]: row["group_id"] for row in prepared}

    def find(name: str) -> str:
        while parent[name] != name:
            parent[name] = parent[parent[name]]
            name = parent[name]
        return name

    def union(a: str, b: str) -> None:
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[max(ra, rb)] = min(ra, rb)

    by_cond: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in prepared:
        by_cond[row["condition"]].append(row)
    for reps in by_cond.values():
        for row in reps[1:]:
            union(reps[0]["group_id"], row["group_id"])

    samples = []
    for cond_sig, reps in sorted(by_cond.items()):
        reps.sort(key=lambda r: r["id"])
        first = reps[0]
        comp_id = find(first["group_id"])
        samples.append({
            "condition": cond_sig,
            "component": comp_id,
            "record_ids": [r["id"] for r in reps],
            "features": first["features"],
            "physics": float(np.mean([r["physics"] for r in reps])),
            "observed": float(np.mean([r["observed"] for r in reps])),
        })

    return samples, feature_names, primary_key, primary_unit, excluded


def _evaluate_incumbent_unseen(
    incumbent: dict[str, Any] | None,
    samples: list[dict[str, Any]],
    fp: dict[str, str],
) -> tuple[float | None, int, int]:
    """Evaluate incumbent model strictly out-of-sample on samples not in its training set.

    Returns (unseen_mae, unseen_count, out_of_domain_new_count).
    """
    if not incumbent or incumbent.get("status") != "approved" or incumbent.get("fingerprints") != fp:
        return None, 0, 0
    old_ids = set(incumbent.get("train_record_ids") or [])
    unseen = [s for s in samples if not set(s["record_ids"]).issubset(old_ids)]
    if not unseen:
        return None, 0, 0

    mean = np.asarray(incumbent["scaler"]["mean"], dtype=float)
    scale = np.asarray(incumbent["scaler"]["scale"], dtype=float)
    coeffs = np.asarray(incumbent["coefficients"], dtype=float)
    low = np.asarray(incumbent["domain"]["minimum"], dtype=float)
    high = np.asarray(incumbent["domain"]["maximum"], dtype=float)
    tol = 1e-8 * np.maximum(1.0, np.maximum(np.abs(low), np.abs(high)))

    errs = []
    ood_count = 0
    for s in unseen:
        vec = s["features"]
        if np.any(vec[:-1] < low[:-1] - tol[:-1]) or np.any(vec[:-1] > high[:-1] + tol[:-1]):
            ood_count += 1
            pred = s["physics"]
        else:
            corr = _predict_ridge(vec, mean, scale, coeffs)
            cand = s["physics"] + corr
            pred = cand if 0.0 <= cand <= 100.0 else s["physics"]
        errs.append(abs(s["observed"] - pred))
    return float(np.mean(errs)), len(unseen), ood_count


def train_continual_model(library, product_id: str, model_id: str) -> dict[str, Any]:
    """Run continual residual self-learning for (product_id, model_id) using all existing + new measurements."""
    key = _model_key(product_id, model_id)
    fp = continual_fingerprint(model_id)
    records = _collect_process_measurements(library, product_id=product_id, model_id=model_id)
    active_map: dict[str, Any] = dict(library.get_setting(SETTINGS_ACTIVE_KEY, {}) or {})
    reports_map: dict[str, Any] = dict(library.get_setting(SETTINGS_REPORTS_KEY, {}) or {})
    history_list: list[dict[str, Any]] = list(library.get_setting(SETTINGS_HISTORY_KEY, []) or [])
    incumbent = active_map.get(key)

    samples, feature_names, primary_key, primary_unit, excluded = _pair_and_collapse_samples(
        library, product_id, model_id, records, fp
    )
    groups = sorted({s["component"] for s in samples})
    counts = {
        "eligible_rows": len(records),
        "distinct_conditions": len(samples),
        "independent_groups": len(groups),
        "excluded_rows": len(excluded),
    }

    if (
        len(samples) < MINIMUM_CONTINUAL_DATA["distinct_conditions"]
        or len(groups) < MINIMUM_CONTINUAL_DATA["independent_groups"]
    ):
        need_cond = max(0, MINIMUM_CONTINUAL_DATA["distinct_conditions"] - len(samples))
        need_grp = max(0, MINIMUM_CONTINUAL_DATA["independent_groups"] - len(groups))
        report = {
            "product_id": product_id,
            "model_id": model_id,
            "state": "collecting_data",
            "decision": "deferred",
            "counts": counts,
            "minimum_data": MINIMUM_CONTINUAL_DATA,
            "active_version": incumbent["version"] if incumbent else None,
            "active_model_id": incumbent["id"] if incumbent else None,
            "message": (
                f"지속 학습 대기 중: 현재 독립 조건 {len(samples)}/{MINIMUM_CONTINUAL_DATA['distinct_conditions']}건, "
                f"독립 실험군 {len(groups)}/{MINIMUM_CONTINUAL_DATA['independent_groups']}개 확보 "
                f"(추가 필요: 조건 {need_cond}건, 실험군 {need_grp}개). 기준 물리 모델을 유지합니다."
            ),
            "excluded": excluded[:10],
            "updated_at": _now(),
        }
        reports_map[key] = report
        library.set_setting(SETTINGS_REPORTS_KEY, reports_map)
        return report

    # Leave-One-Group-Out Cross-Validation across independent campaigns
    old_ids = set(incumbent.get("train_record_ids") or []) if incumbent else set()
    baseline_errors: list[float] = []
    candidate_errors: list[float] = []
    candidate_unseen_errors: list[float] = []
    for held_group in groups:
        train_rows = [s for s in samples if s["component"] != held_group]
        val_rows = [s for s in samples if s["component"] == held_group]
        if len(train_rows) < 2:
            continue
        X_tr = np.vstack([r["features"] for r in train_rows])
        y_res_tr = np.asarray([r["observed"] - r["physics"] for r in train_rows], dtype=float)
        fold_alpha = _select_ridge_alpha(train_rows, library=library)
        mean_cv, scale_cv, coeffs_cv, _ = _fit_ridge(X_tr, y_res_tr, alpha=fold_alpha, library=library)
        for v in val_rows:
            baseline_errors.append(abs(v["observed"] - v["physics"]))
            corr = _predict_ridge(v["features"], mean_cv, scale_cv, coeffs_cv)
            pred = v["physics"] + corr
            if not (0.0 <= pred <= 100.0):
                pred = v["physics"]
            err = abs(v["observed"] - pred)
            candidate_errors.append(err)
            if old_ids and not set(v["record_ids"]).issubset(old_ids):
                candidate_unseen_errors.append(err)

    baseline_mae = float(np.mean(baseline_errors))
    candidate_mae = float(np.mean(candidate_errors))
    abs_improv = baseline_mae - candidate_mae
    rel_improv = (abs_improv / baseline_mae) if baseline_mae > 1e-12 else 0.0
    incumbent_unseen_mae, unseen_count, ood_new_count = _evaluate_incumbent_unseen(incumbent, samples, fp)
    incumbent_prev_cv_mae = (
        float(incumbent["validation"]["candidate_mae"])
        if incumbent and isinstance(incumbent.get("validation"), dict) and incumbent["validation"].get("candidate_mae") is not None
        else None
    )

    # Fit final continual calibration model on ALL existing + new data
    X_all = np.vstack([s["features"] for s in samples])
    y_res_all = np.asarray([s["observed"] - s["physics"] for s in samples], dtype=float)
    final_alpha = _select_ridge_alpha(samples, library=library)
    mean_all, scale_all, coeffs_all, compute_backend = _fit_ridge(X_all, y_res_all, alpha=final_alpha, library=library)

    prev_version = int(incumbent["version"]) if incumbent else 0
    next_version = prev_version + 1
    record_ids = sorted({rid for s in samples for rid in s["record_ids"]})
    data_sig = _digest({"record_ids": record_ids, "fp": fp})
    cand_id = f"continual_{product_id}_{model_id}_v{next_version}_{data_sig[:10]}"

    # Promotion gate (strictly out-of-sample)
    reasons: list[str] = []
    beats_physics = (abs_improv >= MIN_ABSOLUTE_IMPROVEMENT) and (rel_improv >= MIN_RELATIVE_IMPROVEMENT)
    if not beats_physics:
        reasons.append(
            f"독립 실험군 교차검증(LOGO-CV) 오차 개선({abs_improv:+.3f}, {rel_improv * 100:+.1f}%)이 "
            f"승인 기준(>=5% 및 >=0.05)을 충족하지 못했습니다."
        )
    no_regression = True
    if incumbent is not None and incumbent.get("data_signature") != data_sig:
        cand_new_mae = float(np.mean(candidate_unseen_errors)) if candidate_unseen_errors else candidate_mae
        # Reject if new data significantly worsens overall CV MAE while NOT improving out-of-sample on unseen data
        if (
            incumbent_unseen_mae is not None
            and ood_new_count == 0
            and cand_new_mae > incumbent_unseen_mae + 0.15
        ):
            no_regression = False
            reasons.append(
                f"신규 미관측 데이터 검증 오차({cand_new_mae:.3f})가 기존 v{prev_version}({incumbent_unseen_mae:.3f})보다 악화되어 기존 버전을 유지합니다."
            )
        elif (
            incumbent_prev_cv_mae is not None
            and ood_new_count == 0
            and candidate_mae > max(incumbent_prev_cv_mae * 1.35, incumbent_prev_cv_mae + 0.25)
        ):
            no_regression = False
            reasons.append(
                f"전체 교차검증 MAE({candidate_mae:.3f})가 기존 v{prev_version}({incumbent_prev_cv_mae:.3f}) 대비 크게 악화되어 기존 버전을 유지합니다."
            )

    approved = beats_physics and no_regression
    status = "approved" if approved else "rejected"
    decision = "promote" if approved else "keep_incumbent"

    candidate_doc = {
        "id": cand_id,
        "version": next_version,
        "product_id": product_id,
        "model_id": model_id,
        "target_key": primary_key,
        "target_unit": primary_unit,
        "status": status,
        "trained_at": _now(),
        "data_signature": data_sig,
        "fingerprints": fp,
        "feature_names": [*feature_names, "__physics_baseline__"],
        "scaler": {"mean": mean_all.tolist(), "scale": scale_all.tolist()},
        "coefficients": coeffs_all.tolist(),
        "domain": {
            "minimum": np.min(X_all, axis=0).tolist(),
            "maximum": np.max(X_all, axis=0).tolist(),
        },
        "train_record_ids": record_ids,
        "counts": counts,
        "validation": {
            "method": "leave_one_group_out_cv",
            "independent_groups": len(groups),
            "baseline_mae": round(baseline_mae, 4),
            "candidate_mae": round(candidate_mae, 4),
            "incumbent_unseen_mae": round(incumbent_unseen_mae, 4) if incumbent_unseen_mae is not None else None,
            "absolute_improvement": round(abs_improv, 4),
            "relative_improvement_pct": round(rel_improv * 100.0, 2),
            "compute_backend": compute_backend,
        },
    }

    if approved:
        # Skip duplicate promotion if exact same data_signature is already active
        if incumbent and incumbent.get("data_signature") == data_sig:
            candidate_doc = incumbent
            decision = "already_current"
        else:
            active_map[key] = candidate_doc
            library.set_setting(SETTINGS_ACTIVE_KEY, active_map)

    history_entry = {
        "id": candidate_doc["id"],
        "version": candidate_doc["version"],
        "product_id": product_id,
        "model_id": model_id,
        "status": status,
        "decision": decision,
        "counts": counts,
        "validation": candidate_doc["validation"],
        "trained_at": candidate_doc["trained_at"],
    }
    history_list.insert(0, history_entry)
    library.set_setting(SETTINGS_HISTORY_KEY, history_list[:100])

    if decision == "promote":
        msg = (
            f"지속 학습 v{candidate_doc['version']} 승인·적용 완료! "
            f"(누적 {len(samples)}개 조건·{len(groups)}개 독립 실험군, "
            f"교차검증 MAE {baseline_mae:.3f} → {candidate_mae:.3f} {primary_unit}, {rel_improv * 100:.1f}% 개선, 연산: {compute_backend})"
        )
    elif decision == "already_current":
        msg = (
            f"현재 승인 모델 v{candidate_doc['version']}이 이미 최신 누적 데이터({len(samples)}개 조건)를 반영하고 있습니다 "
            f"(MAE {baseline_mae:.3f} → {candidate_mae:.3f} {primary_unit})."
        )
    else:
        msg = "신규 후보 보정 모델이 독립 실험군 검증 기준을 통과하지 못해 기존 모델/물리 기준을 유지합니다. " + " ".join(reasons)

    report = {
        "product_id": product_id,
        "model_id": model_id,
        "state": "approved" if approved else "rejected",
        "decision": decision,
        "counts": counts,
        "minimum_data": MINIMUM_CONTINUAL_DATA,
        "active_version": active_map[key]["version"] if key in active_map else None,
        "active_model_id": active_map[key]["id"] if key in active_map else None,
        "compute_backend": compute_backend,
        "validation": candidate_doc["validation"],
        "reasons": reasons,
        "message": msg,
        "updated_at": _now(),
    }
    reports_map[key] = report
    library.set_setting(SETTINGS_REPORTS_KEY, reports_map)
    library.record_event("continual_learning_update", {
        "product_id": product_id,
        "model_id": model_id,
        "decision": decision,
        "version": candidate_doc["version"],
        "validation": candidate_doc["validation"],
    })
    return report


def train_all_continual_models(library, *, target_pairs: list[tuple[str, str]] | None = None) -> dict[str, Any]:
    """Train/update continual residual models across all (or specified) (product_id, model_id) pairs."""
    if target_pairs is None:
        all_meas = _collect_process_measurements(library)
        pairs = sorted({
            (r["payload"]["product_id"], r["payload"]["model_id"])
            for r in all_meas
            if r.get("payload", {}).get("product_id") and r.get("payload", {}).get("model_id")
        })
    else:
        pairs = sorted(set(target_pairs))

    results = [train_continual_model(library, pid, mid) for pid, mid in pairs]
    return {
        "updated_pairs": len(results),
        "promoted_count": sum(1 for r in results if r["decision"] == "promote"),
        "results": results,
        "summary": continual_learning_status(library),
    }


def get_active_continual_model(library, product_id: str, model_id: str) -> dict[str, Any] | None:
    active_map = library.get_setting(SETTINGS_ACTIVE_KEY, {}) or {}
    model = active_map.get(_model_key(product_id, model_id))
    if not model or model.get("status") != "approved":
        return None
    if model.get("fingerprints") != continual_fingerprint(model_id):
        return None
    return model


def apply_continual_calibration(library, prediction: dict[str, Any]) -> dict[str, Any]:
    """Apply approved continual residual calibration (if active & inside domain) to a physics prediction."""
    product_id = prediction.get("product_id")
    model_id = prediction.get("model_id")
    if not product_id or not model_id:
        return {"status": "not_applicable", "reason": "missing_product_or_model"}

    cal = get_active_continual_model(library, product_id, model_id)
    if cal is None:
        reports_map = library.get_setting(SETTINGS_REPORTS_KEY, {}) or {}
        rep = reports_map.get(_model_key(product_id, model_id))
        return {
            "status": "not_applicable",
            "reason": "collecting_data" if rep and rep.get("state") == "collecting_data" else "no_approved_continual_model",
            "counts": rep.get("counts") if rep else None,
            "minimum_data": MINIMUM_CONTINUAL_DATA,
        }

    pm = prediction.get("primary_metric") or {}
    physics_val = pm.get("value")
    if not isinstance(physics_val, (int, float)) or not math.isfinite(physics_val):
        return {"status": "not_applicable", "reason": "invalid_physics_value"}

    model = get_model(model_id)
    schema = model.schema(product_id=product_id)
    param_feature_names = [f for f in cal["feature_names"] if f != "__physics_baseline__"]
    try:
        vec = _extract_feature_vector(prediction.get("parameters") or {}, float(physics_val), param_feature_names, schema.get("defaults", {}))
    except ValueError as exc:
        return {"status": "not_applicable", "reason": str(exc)}

    low = np.asarray(cal["domain"]["minimum"], dtype=float)
    high = np.asarray(cal["domain"]["maximum"], dtype=float)
    tol = 1e-6 * np.maximum(1.0, np.maximum(np.abs(low), np.abs(high)))
    if np.any(vec[:-1] < low[:-1] - tol[:-1]) or np.any(vec[:-1] > high[:-1] + tol[:-1]):
        return {
            "status": "out_of_domain",
            "model_id": cal["id"],
            "version": cal["version"],
            "reason": "operating_conditions_outside_continual_training_domain",
            "physics_value": round(float(physics_val), 4),
            "calibrated_value": None,
            "unit": cal["target_unit"],
            "validation": cal["validation"],
            "counts": cal["counts"],
        }

    mean = np.asarray(cal["scaler"]["mean"], dtype=float)
    scale = np.asarray(cal["scaler"]["scale"], dtype=float)
    coeffs = np.asarray(cal["coefficients"], dtype=float)
    correction = _predict_ridge(vec, mean, scale, coeffs)
    calibrated = float(physics_val) + correction
    if not (0.0 <= calibrated <= 100.0):
        return {
            "status": "not_applicable",
            "model_id": cal["id"],
            "version": cal["version"],
            "reason": "calibrated_value_outside_physical_guard",
        }

    return {
        "status": "applied",
        "model_id": cal["id"],
        "version": cal["version"],
        "target_key": cal["target_key"],
        "target_label": pm.get("label", cal["target_key"]),
        "unit": cal["target_unit"],
        "physics_value": round(float(physics_val), 4),
        "residual_correction": round(float(correction), 4),
        "calibrated_value": round(float(calibrated), 4),
        "trained_at": cal["trained_at"],
        "counts": cal["counts"],
        "validation": cal["validation"],
        "plant_validated": False,
    }


def continual_learning_status(library, *, product_id: str | None = None, model_id: str | None = None) -> dict[str, Any]:
    """Return full status of multi-chemical continual self-learning across all models."""
    active_map: dict[str, Any] = library.get_setting(SETTINGS_ACTIVE_KEY, {}) or {}
    reports_map: dict[str, Any] = library.get_setting(SETTINGS_REPORTS_KEY, {}) or {}
    history: list[dict[str, Any]] = library.get_setting(SETTINGS_HISTORY_KEY, []) or []
    all_meas = _collect_process_measurements(library, product_id=product_id, model_id=model_id)

    per_pair_counts: dict[str, int] = defaultdict(int)
    for rec in all_meas:
        p = rec.get("payload") or {}
        if p.get("product_id") and p.get("model_id"):
            per_pair_counts[_model_key(p["product_id"], p["model_id"])] += 1

    active_models = []
    for k, m in sorted(active_map.items()):
        if product_id and m.get("product_id") != product_id:
            continue
        if model_id and m.get("model_id") != model_id:
            continue
        fp_valid = m.get("fingerprints") == continual_fingerprint(m["model_id"])
        active_models.append({
            "id": m["id"],
            "version": m["version"],
            "product_id": m["product_id"],
            "model_id": m["model_id"],
            "target_key": m["target_key"],
            "target_unit": m["target_unit"],
            "trained_at": m["trained_at"],
            "counts": m["counts"],
            "validation": m["validation"],
            "fingerprint_valid": fp_valid,
        })

    reports = []
    for k, r in sorted(reports_map.items()):
        if product_id and r.get("product_id") != product_id:
            continue
        if model_id and r.get("model_id") != model_id:
            continue
        reports.append(r)

    filtered_history = [
        h for h in history
        if (not product_id or h.get("product_id") == product_id)
        and (not model_id or h.get("model_id") == model_id)
    ]

    return {
        "auto_continual_learning": bool(library.get_setting("auto_train", True)),
        "minimum_data": MINIMUM_CONTINUAL_DATA,
        "total_process_measurements": len(all_meas),
        "active_calibrated_models_count": len(active_models),
        "active_models": active_models,
        "latest_reports": reports,
        "history": filtered_history[:30],
        "measurement_counts_by_pair": dict(per_pair_counts),
    }
