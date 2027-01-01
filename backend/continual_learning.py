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

from .measurement_targets import measurement_target, observed_value, validate_stored_target
from .process_models import get_model

ROOT = Path(__file__).resolve().parents[1]
MINIMUM_CONTINUAL_DATA = {"distinct_conditions": 6, "independent_groups": 3}
MIN_IN_DOMAIN_CV_SAMPLES = 2
MIN_IN_DOMAIN_CV_GROUPS = 2
DOMAIN_REL_TOL = 1e-6
RIDGE_ALPHA = 1.0
RIDGE_ALPHA_GRID = (0.3, 1.0, 3.0, 10.0, 30.0, 100.0, float("inf"))
MIN_RELATIVE_IMPROVEMENT = 0.05
MIN_ABSOLUTE_IMPROVEMENT = 0.05
SETTINGS_ACTIVE_KEY = "continual_learning_active_models"
SETTINGS_HISTORY_KEY = "continual_learning_history"
SETTINGS_REPORTS_KEY = "continual_learning_latest_reports"

# Extensive plant/lab scale parameters that do not alter intensive percentage yields (wt% / mol%)
SCALE_INVARIANT_THROUGHPUT_KEYS = frozenset({
    "feed_rate_kg_h",
    "initial_charge_kg",
    "initial_eo_kg",
    "eo_feed_kg_h",
    "initial_propane_kg",
    "initial_syngas_kg",
})
FIXED_GEOMETRY_ONLY_KEYS = frozenset({"coil_length_m", "tube_diameter_m"})
COMPOSITION_DESCRIPTOR_KEYS = (
    "__comp_naphthene_frac__",
    "__comp_aromatic_frac__",
    "__comp_heavy_c7plus_frac__",
)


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
        "measurement_targets_sha256": ROOT / "backend/measurement_targets.py",
    }
    fp = {"model_id": model_id}
    for key, path in files.items():
        fp[key] = hashlib.sha256(path.read_bytes()).hexdigest() if path.exists() else ""
    return fp


def _model_key(product_id: str, model_id: str) -> str:
    return f"{product_id}::{model_id}"


def _numeric_feature_names(schema: dict[str, Any], *, include_fixed_geometry: bool = False) -> list[str]:
    has_reactor_basis = "reactor_basis" in (schema.get("defaults") or {})
    names = []
    for field in schema.get("parameter_fields", []):
        key = field.get("key")
        if field.get("type") != "number" or key not in schema.get("bounds", {}):
            continue
        if key in SCALE_INVARIANT_THROUGHPUT_KEYS:
            continue
        if has_reactor_basis and not include_fixed_geometry and key in FIXED_GEOMETRY_ONLY_KEYS:
            continue
        names.append(key)
    return sorted(names)


def _composition_descriptor_map(
    composition: dict[str, Any] | None,
    default_composition: dict[str, Any] | None = None,
) -> dict[str, float]:
    comp = composition if (isinstance(composition, dict) and composition) else (default_composition or {})
    total = sum(float(v) for v in comp.values() if isinstance(v, (int, float)) and not isinstance(v, bool) and float(v) > 0.0)
    if total <= 0.0:
        return {
            "__comp_naphthene_frac__": 0.0,
            "__comp_aromatic_frac__": 0.0,
            "__comp_heavy_c7plus_frac__": 0.0,
        }
    naphthene = float(comp.get("cC6H12", 0.0)) / total
    aromatic = (float(comp.get("C6H5CH3", 0.0)) + float(comp.get("C6H6", 0.0))) / total
    heavy_c7plus = (float(comp.get("NC7H16", 0.0)) + float(comp.get("NC8H18", 0.0))) / total
    return {
        "__comp_naphthene_frac__": naphthene,
        "__comp_aromatic_frac__": aromatic,
        "__comp_heavy_c7plus_frac__": heavy_c7plus,
    }


def _extract_feature_vector(
    parameters: dict[str, Any],
    physics_value: float,
    feature_names: list[str],
    defaults: dict[str, Any],
    composition: dict[str, Any] | None = None,
    default_composition: dict[str, Any] | None = None,
) -> np.ndarray:
    comp_desc = _composition_descriptor_map(composition, default_composition)
    vals: list[float] = []
    for name in feature_names:
        if name in comp_desc:
            raw: Any = comp_desc[name]
        else:
            raw = parameters.get(name, defaults.get(name))
        if isinstance(raw, bool) or not isinstance(raw, (int, float)) or not math.isfinite(float(raw)):
            raise ValueError(f"특성 값 {name}이 유효한 숫자가 아닙니다.")
        vals.append(float(raw))
    if not math.isfinite(float(physics_value)):
        raise ValueError("물리 기준 예측값이 유효한 숫자가 아닙니다.")
    vals.append(float(physics_value))
    return np.asarray(vals, dtype=float)


def _is_within_domain(
    vec: np.ndarray,
    low: np.ndarray,
    high: np.ndarray,
    rel_tol: float = DOMAIN_REL_TOL,
    domain_dim: int | None = None,
) -> bool:
    """Return True iff intensive operating-parameter features `vec[:d]` lie within `[low[:d], high[:d]]`."""
    d = (len(vec) - 1) if domain_dim is None else max(0, min(int(domain_dim), len(vec) - 1))
    if d == 0:
        return True
    tol = rel_tol * np.maximum(1.0, np.maximum(np.abs(low[:d]), np.abs(high[:d])))
    return not bool(np.any(vec[:d] < low[:d] - tol) or np.any(vec[:d] > high[:d] + tol))


def _campaign_sample_weights(rows: list[dict[str, Any]], campaign_balanced: bool) -> np.ndarray | None:
    if not campaign_balanced or not rows:
        return None
    counts: dict[str, int] = defaultdict(int)
    for r in rows:
        counts[str(r["component"])] += 1
    if len(counts) < 2:
        return None
    return np.asarray([1.0 / counts[str(r["component"])] for r in rows], dtype=float)


def _active_feature_indices(n_cols: int, domain_dim: int, feature_mode: str) -> list[int]:
    if feature_mode == "physics_anchor":
        return [n_cols - 1]
    if feature_mode == "operating_plus_physics":
        return [*range(min(domain_dim, n_cols - 1)), n_cols - 1]
    return list(range(n_cols))


def _fit_ridge(
    X: np.ndarray,
    y_residual: np.ndarray,
    alpha: float = RIDGE_ALPHA,
    library=None,
    *,
    feature_mode: str = "full",
    domain_dim: int | None = None,
    sample_weights: np.ndarray | None = None,
) -> tuple[np.ndarray, np.ndarray, np.ndarray, str]:
    """Fit standardized (optionally campaign-weighted & feature-masked) Ridge regression on GPU or CPU."""
    n_cols = int(X.shape[1])
    d_dim = (n_cols - 1) if domain_dim is None else int(domain_dim)
    if math.isinf(alpha) or feature_mode == "bias_only":
        mean = X.mean(axis=0)
        scale = np.ones(n_cols, dtype=float)
        coeffs = np.zeros(n_cols + 1, dtype=float)
        if sample_weights is not None and float(np.sum(sample_weights)) > 0.0:
            coeffs[0] = float(np.average(y_residual, weights=sample_weights))
        else:
            coeffs[0] = float(np.mean(y_residual))
        return mean, scale, coeffs, "cpu (bias-shrinkage)"

    from .compute_device import solve_ridge_accelerated

    active_idx = _active_feature_indices(n_cols, d_dim, feature_mode)
    if len(active_idx) == n_cols:
        return solve_ridge_accelerated(X, y_residual, alpha=alpha, library=library, sample_weights=sample_weights)

    X_sub = X[:, active_idx]
    m_sub, s_sub, c_sub, backend = solve_ridge_accelerated(
        X_sub, y_residual, alpha=alpha, library=library, sample_weights=sample_weights
    )
    mean = np.mean(X, axis=0)
    scale = np.ones(n_cols, dtype=float)
    coeffs = np.zeros(n_cols + 1, dtype=float)
    mean[active_idx] = m_sub
    scale[active_idx] = s_sub
    coeffs[0] = c_sub[0]
    for k, col_j in enumerate(active_idx):
        coeffs[1 + col_j] = c_sub[1 + k]
    return mean, scale, coeffs, backend


def _predict_ridge(x: np.ndarray, mean: np.ndarray, scale: np.ndarray, coeffs: np.ndarray) -> float:
    z = (x - mean) / scale
    return float(np.r_[1.0, z] @ coeffs)


def _predict_with_domain_guard(
    vec: np.ndarray,
    physics_value: float,
    mean: np.ndarray,
    scale: np.ndarray,
    coeffs: np.ndarray,
    low: np.ndarray,
    high: np.ndarray,
    domain_dim: int | None = None,
) -> tuple[float, bool]:
    """Predict using the exact inference-time operating-domain and physical [0, 100] guards.

    Returns `(predicted_value, calibration_applied)`.
    """
    if not _is_within_domain(vec, low, high, domain_dim=domain_dim):
        return float(physics_value), False
    cand = float(physics_value) + _predict_ridge(vec, mean, scale, coeffs)
    if not (0.0 <= cand <= 100.0):
        return float(physics_value), False
    return cand, True


def _select_ridge_config(
    train_rows: list[dict[str, Any]],
    *,
    domain_dim: int,
    library=None,
) -> tuple[float, bool, str]:
    """Select `(alpha, campaign_balanced, feature_mode)` strictly inside `train_rows` via domain-guarded inner LOGO-CV."""
    if len(train_rows) < 4:
        return float("inf"), False, "bias_only"

    n_cols = int(train_rows[0]["features"].shape[0])
    has_comp_features = n_cols > (domain_dim + 1)
    finite_modes = ["physics_anchor", "operating_plus_physics"]
    if has_comp_features:
        finite_modes.append("full")

    # Ordered from most conservative shrinkage to most flexible so ties default to conservative regularization
    candidates: list[tuple[float, bool, str]] = [
        (float("inf"), False, "bias_only"),
        (float("inf"), True, "bias_only"),
    ]
    for alpha in reversed(RIDGE_ALPHA_GRID):
        if math.isinf(alpha):
            continue
        for f_mode in finite_modes:
            for balanced in (False, True):
                candidates.append((alpha, balanced, f_mode))

    inner_groups = sorted({r["component"] for r in train_rows})
    best_cfg: tuple[float, bool, str] = (float("inf"), False, "bias_only")
    best_mae = float("inf")

    for alpha, balanced, f_mode in candidates:
        errs: list[float] = []
        if len(inner_groups) >= 2:
            for inner_held in inner_groups:
                tr = [r for r in train_rows if r["component"] != inner_held]
                va = [r for r in train_rows if r["component"] == inner_held]
                if len(tr) < 2:
                    continue
                X_tr = np.vstack([r["features"] for r in tr])
                y_tr = np.asarray([r["observed"] - r["physics"] for r in tr], dtype=float)
                w_tr = _campaign_sample_weights(tr, balanced)
                low_tr = np.min(X_tr, axis=0)
                high_tr = np.max(X_tr, axis=0)
                m, s, c, _ = _fit_ridge(
                    X_tr, y_tr, alpha=alpha, library=library,
                    feature_mode=f_mode, domain_dim=domain_dim, sample_weights=w_tr,
                )
                for v in va:
                    pred, _ = _predict_with_domain_guard(
                        v["features"], v["physics"], m, s, c, low_tr, high_tr, domain_dim=domain_dim
                    )
                    errs.append(abs(v["observed"] - pred))
        if not errs:
            for idx in range(len(train_rows)):
                tr = [r for j, r in enumerate(train_rows) if j != idx]
                v = train_rows[idx]
                if len(tr) < 2:
                    continue
                X_tr = np.vstack([r["features"] for r in tr])
                y_tr = np.asarray([r["observed"] - r["physics"] for r in tr], dtype=float)
                w_tr = _campaign_sample_weights(tr, balanced)
                low_tr = np.min(X_tr, axis=0)
                high_tr = np.max(X_tr, axis=0)
                m, s, c, _ = _fit_ridge(
                    X_tr, y_tr, alpha=alpha, library=library,
                    feature_mode=f_mode, domain_dim=domain_dim, sample_weights=w_tr,
                )
                pred, _ = _predict_with_domain_guard(
                    v["features"], v["physics"], m, s, c, low_tr, high_tr, domain_dim=domain_dim
                )
                errs.append(abs(v["observed"] - pred))
        mae = float(np.mean(errs)) if errs else float("inf")
        if mae < best_mae - 1e-9:
            best_mae = mae
            best_cfg = (alpha, balanced, f_mode)
    return best_cfg


def _stored_process_row(rec: dict[str, Any]) -> dict[str, Any]:
    prov = rec.get("provenance") or {}
    row = {
        **(rec.get("payload") or {}),
        "source": rec.get("source"),
        "group_id": rec.get("group_id"),
        "label": rec.get("label"),
    }
    for key in ("rights_confirmed", "use_for_training", "citation", "uncertainty"):
        if key in prov:
            row[key] = prov[key]
    return row


def _collect_process_measurements(
    library,
    product_id: str | None = None,
    model_id: str | None = None,
    excluded: list[str] | None = None,
) -> list[dict[str, Any]]:
    """Return deduplicated, training-eligible multi-chemical measurements from DataLibrary."""
    from .data_library import validate_process_measurement

    accepted: list[dict[str, Any]] = []
    for rec in library.current_process_declarations(product_id=product_id, model_id=model_id):
        if rec.get("training_eligible") is True and rec.get("compatible") is True:
            try:
                validate_stored_target(rec)
                validate_process_measurement(_stored_process_row(rec))
            except ValueError as exc:
                if excluded is not None:
                    excluded.append(f"{rec['id']}: {exc}")
                continue
            accepted.append(rec)
    return accepted


def _pair_and_collapse_samples(
    library,
    product_id: str,
    model_id: str,
    records: list[dict[str, Any]],
    fingerprint: dict[str, str],
) -> tuple[list[dict[str, Any]], list[str], int, str | None, str, str, list[str]]:
    """Compute/reuse cached physics baselines, deduplicate replicates, and connect shared groups."""
    model = get_model(model_id)
    schema = model.schema(product_id=product_id)
    defaults = schema.get("defaults", {})
    default_comp = schema.get("default_composition") or {}
    uses_fixed_geometry = any(
        ((rec.get("payload") or {}).get("parameters") or {}).get("reactor_basis") == "fixed_geometry"
        for rec in records
    )
    operating_feature_names = _numeric_feature_names(schema, include_fixed_geometry=uses_fixed_geometry)
    domain_dim = len(operating_feature_names)
    required_reactor_basis = (
        "residence_time"
        if ("reactor_basis" in defaults and not uses_fixed_geometry)
        else None
    )
    if schema.get("supports_composition"):
        feature_names = [*operating_feature_names, *COMPOSITION_DESCRIPTOR_KEYS]
    else:
        feature_names = list(operating_feature_names)

    baseline_cache: dict[str, Any] = dict(library.get_setting("continual_learning_baseline_cache", {}) or {})
    cache_dirty = False
    fp_sig = _digest({"continual_fp": fingerprint, "product_id": product_id, "model_id": model_id})

    prepared = []
    excluded: list[str] = []
    target = measurement_target(product_id, model_id)
    primary_key, primary_unit = target.key, target.unit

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
        if (pm.get("key"), pm.get("unit")) != (primary_key, primary_unit):
            excluded.append(f"{rec['id']}: target_metric_mismatch")
            continue
        physics_val = pm.get("value")
        try:
            obs_val = observed_value(target, payload.get("observed_yields"), payload.get("yield_basis"))
        except ValueError as exc:
            excluded.append(f"{rec['id']}: {exc}")
            continue
        if not isinstance(physics_val, (int, float)) or not math.isfinite(physics_val):
            excluded.append(f"{rec['id']}: target_metric_mismatch")
            continue
        if not (0.0 <= obs_val <= 100.0 and 0.0 <= float(physics_val) <= 100.0):
            excluded.append(f"{rec['id']}: outside_physical_bounds")
            continue

        try:
            vec = _extract_feature_vector(
                baseline["parameters"],
                float(physics_val),
                feature_names,
                defaults,
                composition=baseline.get("composition") or comp,
                default_composition=default_comp,
            )
        except ValueError as exc:
            excluded.append(f"{rec['id']}: {exc}")
            continue

        cond_params = {
            k: v for k, v in (baseline["parameters"] or {}).items()
            if k not in SCALE_INVARIANT_THROUGHPUT_KEYS
            and (uses_fixed_geometry or k not in FIXED_GEOMETRY_ONLY_KEYS)
        }
        cond_sig = _digest({"parameters": cond_params, "composition": baseline.get("composition") or {}})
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
        return [], feature_names, domain_dim, required_reactor_basis, primary_key, primary_unit, excluded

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

    return samples, feature_names, domain_dim, required_reactor_basis, primary_key, primary_unit, excluded


def _unseen_components(samples, records, incumbent) -> set[str]:
    """An old condition or campaign makes its entire connected component seen."""
    old_ids = set((incumbent or {}).get("train_record_ids", []))
    if not old_ids:
        return set()
    campaigns = {r["id"]: r["group_id"] for r in records}
    seen_groups = {campaigns[rid] for rid in old_ids if rid in campaigns}
    seen = {
        sample["component"] for sample in samples
        if any(campaigns[rid] in seen_groups for rid in sample["record_ids"])
    }
    return {sample["component"] for sample in samples} - seen


def _evaluate_incumbent_unseen(
    incumbent: dict[str, Any] | None,
    unseen: list[dict[str, Any]],
    fp: dict[str, str],
) -> tuple[float | None, int, int]:
    """Evaluate incumbent model strictly out-of-sample on samples not in its training set.

    Returns (unseen_mae, unseen_count, out_of_domain_new_count).
    """
    if not incumbent or incumbent.get("status") != "approved" or incumbent.get("fingerprints") != fp:
        return None, 0, 0
    if not unseen:
        return None, 0, 0

    mean = np.asarray(incumbent["scaler"]["mean"], dtype=float)
    scale = np.asarray(incumbent["scaler"]["scale"], dtype=float)
    coeffs = np.asarray(incumbent["coefficients"], dtype=float)
    low = np.asarray(incumbent["domain"]["minimum"], dtype=float)
    high = np.asarray(incumbent["domain"]["maximum"], dtype=float)
    inc_domain_dim = incumbent.get("domain_feature_count")
    errs = []
    ood_count = 0
    for s in unseen:
        vec = s["features"]
        if len(vec) != len(mean):
            return None, 0, 0
        if not _is_within_domain(vec, low, high, domain_dim=inc_domain_dim):
            ood_count += 1
            pred = s["physics"]
        else:
            pred, _ = _predict_with_domain_guard(
                vec, s["physics"], mean, scale, coeffs, low, high, domain_dim=inc_domain_dim
            )
        errs.append(abs(s["observed"] - pred))
    return float(np.mean(errs)), len(unseen), ood_count


def _active_model_evidence_valid(
    library,
    model: dict[str, Any] | None,
    *,
    expected_fp: dict[str, str] | None = None,
    eligible_ids: set[str] | None = None,
) -> bool:
    """Return True iff an approved continual model matches current code AND all its training evidence remains admitted."""
    if not model or model.get("status") != "approved":
        return False
    mid = model.get("model_id")
    pid = model.get("product_id")
    if not mid or not pid:
        return False
    fp = expected_fp if expected_fp is not None else continual_fingerprint(mid)
    if model.get("fingerprints") != fp:
        return False
    if "train_record_ids" in model:
        evidence = set(model.get("train_record_ids") or [])
        if not evidence:
            return False
        admitted = (
            eligible_ids
            if eligible_ids is not None
            else {r["id"] for r in _collect_process_measurements(library, product_id=pid, model_id=mid)}
        )
        if not evidence.issubset(admitted):
            return False
    return True


def train_continual_model(library, product_id: str, model_id: str) -> dict[str, Any]:
    """Run continual residual self-learning for (product_id, model_id) using all existing + new measurements."""
    key = _model_key(product_id, model_id)
    fp = continual_fingerprint(model_id)
    incompatible = []
    records = _collect_process_measurements(library, product_id=product_id, model_id=model_id, excluded=incompatible)
    eligible_ids = {r["id"] for r in records}
    active_map: dict[str, Any] = dict(library.get_setting(SETTINGS_ACTIVE_KEY, {}) or {})
    reports_map: dict[str, Any] = dict(library.get_setting(SETTINGS_REPORTS_KEY, {}) or {})
    history_list: list[dict[str, Any]] = list(library.get_setting(SETTINGS_HISTORY_KEY, []) or [])
    previous = active_map.get(key)
    # Revoke obsolete models without resetting the per-pair version sequence.
    incumbent = (
        previous
        if previous and _active_model_evidence_valid(library, previous, expected_fp=fp, eligible_ids=eligible_ids)
        else None
    )
    if previous is not None and incumbent is None:
        active_map.pop(key, None)
        library.set_setting(SETTINGS_ACTIVE_KEY, active_map)

    samples, feature_names, domain_dim, required_reactor_basis, primary_key, primary_unit, excluded = _pair_and_collapse_samples(
        library, product_id, model_id, records, fp
    )
    excluded = incompatible + excluded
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
    # Applies the exact same operating-domain & physical [0, 100] guard used during live inference
    unseen_components = _unseen_components(samples, records, incumbent)
    baseline_errors: list[float] = []
    candidate_errors: list[float] = []
    candidate_unseen_errors: list[float] = []
    in_domain_baseline_errors: list[float] = []
    in_domain_candidate_errors: list[float] = []
    in_domain_val_count = 0
    out_of_domain_val_count = 0
    in_domain_groups: set[str] = set()
    for held_group in groups:
        train_rows = [s for s in samples if s["component"] != held_group]
        val_rows = [s for s in samples if s["component"] == held_group]
        if len(train_rows) < 2:
            continue
        X_tr = np.vstack([r["features"] for r in train_rows])
        y_res_tr = np.asarray([r["observed"] - r["physics"] for r in train_rows], dtype=float)
        low_cv = np.min(X_tr, axis=0)
        high_cv = np.max(X_tr, axis=0)
        fold_alpha, fold_balanced, fold_fmode = _select_ridge_config(
            train_rows, domain_dim=domain_dim, library=library
        )
        w_cv = _campaign_sample_weights(train_rows, fold_balanced)
        mean_cv, scale_cv, coeffs_cv, _ = _fit_ridge(
            X_tr, y_res_tr, alpha=fold_alpha, library=library,
            feature_mode=fold_fmode, domain_dim=domain_dim, sample_weights=w_cv,
        )
        for v in val_rows:
            base_err = abs(v["observed"] - v["physics"])
            baseline_errors.append(base_err)
            pred, applied = _predict_with_domain_guard(
                v["features"], v["physics"], mean_cv, scale_cv, coeffs_cv, low_cv, high_cv, domain_dim=domain_dim
            )
            err = abs(v["observed"] - pred)
            candidate_errors.append(err)
            if applied:
                in_domain_val_count += 1
                in_domain_groups.add(held_group)
                in_domain_baseline_errors.append(base_err)
                in_domain_candidate_errors.append(err)
            else:
                out_of_domain_val_count += 1
            if held_group in unseen_components:
                candidate_unseen_errors.append(err)

    cv_total_samples = len(candidate_errors)
    cv_in_domain_groups = len(in_domain_groups)
    cv_in_domain_coverage_pct = (100.0 * in_domain_val_count / cv_total_samples) if cv_total_samples else 0.0
    baseline_mae = float(np.mean(baseline_errors))
    candidate_mae = float(np.mean(candidate_errors))
    abs_improv = baseline_mae - candidate_mae
    rel_improv = (abs_improv / baseline_mae) if baseline_mae > 1e-12 else 0.0
    in_domain_baseline_mae = float(np.mean(in_domain_baseline_errors)) if in_domain_baseline_errors else None
    in_domain_candidate_mae = float(np.mean(in_domain_candidate_errors)) if in_domain_candidate_errors else None
    in_domain_rel_improv_pct = (
        ((in_domain_baseline_mae - in_domain_candidate_mae) / in_domain_baseline_mae) * 100.0
        if in_domain_baseline_mae is not None and in_domain_candidate_mae is not None and in_domain_baseline_mae > 1e-12
        else None
    )
    unseen = [s for s in samples if s["component"] in unseen_components]
    incumbent_unseen_mae, unseen_count, ood_new_count = _evaluate_incumbent_unseen(incumbent, unseen, fp)
    incumbent_prev_cv_mae = (
        float(incumbent["validation"]["candidate_mae"])
        if incumbent and isinstance(incumbent.get("validation"), dict) and incumbent["validation"].get("candidate_mae") is not None
        else None
    )

    # Fit final continual calibration model on ALL existing + new data
    X_all = np.vstack([s["features"] for s in samples])
    y_res_all = np.asarray([s["observed"] - s["physics"] for s in samples], dtype=float)
    final_alpha, final_balanced, final_fmode = _select_ridge_config(
        samples, domain_dim=domain_dim, library=library
    )
    w_all = _campaign_sample_weights(samples, final_balanced)
    mean_all, scale_all, coeffs_all, compute_backend = _fit_ridge(
        X_all, y_res_all, alpha=final_alpha, library=library,
        feature_mode=final_fmode, domain_dim=domain_dim, sample_weights=w_all,
    )

    prev_version = int(previous["version"]) if previous else 0
    record_ids = sorted({rid for s in samples for rid in s["record_ids"]})
    data_sig = _digest({"record_ids": record_ids, "fp": fp})

    # Promotion gate (strictly out-of-sample, domain-guarded, with minimum in-domain coverage)
    reasons: list[str] = []
    enough_in_domain = (
        in_domain_val_count >= MIN_IN_DOMAIN_CV_SAMPLES
        and cv_in_domain_groups >= MIN_IN_DOMAIN_CV_GROUPS
    )
    if not enough_in_domain:
        if in_domain_val_count == 0:
            reasons.append(
                f"도메인 제한을 적용한 교차검증(LOGO-CV)에서 검증 조건 {cv_total_samples}건 모두 "
                f"학습 범위를 벗어나 실제 예측 시 보정이 적용되지 않으므로(개선율 0.0%) 물리 기준 모델을 유지합니다."
            )
        else:
            reasons.append(
                f"도메인 제한 교차검증(LOGO-CV)에서 학습 범위 내 검증 표본이 "
                f"{in_domain_val_count}/{cv_total_samples}건({cv_in_domain_groups}/{len(groups)}개 실험군)에 불과해 "
                f"최소 도메인 내 검증 기준(>= {MIN_IN_DOMAIN_CV_SAMPLES}건 및 >= {MIN_IN_DOMAIN_CV_GROUPS}개 독립 실험군)을 충족하지 못했습니다."
            )
    beats_physics = (abs_improv >= MIN_ABSOLUTE_IMPROVEMENT) and (rel_improv >= MIN_RELATIVE_IMPROVEMENT)
    if not beats_physics:
        reasons.append(
            f"도메인 제한 독립 실험군 교차검증(LOGO-CV) 오차 개선({abs_improv:+.3f}, {rel_improv * 100:+.1f}%)이 "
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

    approved = beats_physics and enough_in_domain and no_regression
    status = "approved" if approved else "rejected"
    decision = "promote" if approved else "keep_incumbent"

    already_current = approved and incumbent is not None and incumbent.get("data_signature") == data_sig
    if already_current:
        next_version = prev_version
    else:
        # The active map is cleared on revocation and history is capped at 100.
        # Seed older libraries from the retained history, then reserve atomically.
        previous_numbers = [
            h["version"] for h in history_list
            if h["product_id"] == product_id and h["model_id"] == model_id
        ]
        next_version = library.reserve_continual_version(key, max([prev_version, *previous_numbers]))
    cand_id = f"continual_{product_id}_{model_id}_v{next_version}_{data_sig[:10]}"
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
        "domain_feature_count": domain_dim,
        "required_reactor_basis": required_reactor_basis,
        "selected_hyperparameters": {
            "ridge_alpha": "inf" if math.isinf(final_alpha) else round(float(final_alpha), 4),
            "campaign_balanced": final_balanced,
            "feature_mode": final_fmode,
        },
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
            "domain_guard_applied_in_cv": True,
            "scale_invariant_domain_guard": True,
            "independent_groups": len(groups),
            "cv_total_samples": cv_total_samples,
            "cv_in_domain_samples": in_domain_val_count,
            "cv_out_of_domain_samples": out_of_domain_val_count,
            "cv_in_domain_groups": cv_in_domain_groups,
            "cv_in_domain_coverage_pct": round(cv_in_domain_coverage_pct, 1),
            "baseline_mae": round(baseline_mae, 4),
            "candidate_mae": round(candidate_mae, 4),
            "in_domain_baseline_mae": round(in_domain_baseline_mae, 4) if in_domain_baseline_mae is not None else None,
            "in_domain_candidate_mae": round(in_domain_candidate_mae, 4) if in_domain_candidate_mae is not None else None,
            "in_domain_relative_improvement_pct": round(in_domain_rel_improv_pct, 2) if in_domain_rel_improv_pct is not None else None,
            "incumbent_unseen_count": unseen_count,
            "incumbent_unseen_mae": round(incumbent_unseen_mae, 4) if incumbent_unseen_mae is not None else None,
            "absolute_improvement": round(abs_improv, 4),
            "relative_improvement_pct": round(rel_improv * 100.0, 2),
            "compute_backend": compute_backend,
        },
    }

    if approved:
        # Skip duplicate promotion if exact same data_signature is already active
        if already_current:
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
            f"(누적 {len(samples)}개 조건·{len(groups)}개 독립 실험군, 도메인 내 검증 {in_domain_val_count}/{cv_total_samples}건, "
            f"교차검증 MAE {baseline_mae:.3f} → {candidate_mae:.3f} {primary_unit}, {rel_improv * 100:.1f}% 개선, 연산: {compute_backend})"
        )
    elif decision == "already_current":
        msg = (
            f"현재 승인 모델 v{candidate_doc['version']}이 이미 최신 누적 데이터({len(samples)}개 조건)를 반영하고 있습니다 "
            f"(MAE {baseline_mae:.3f} → {candidate_mae:.3f} {primary_unit})."
        )
    else:
        msg = "신규 후보 보정 모델이 독립 실험군 검증 기준을 통과하지 못해 기존 모델/물리 기준을 유지합니다. " + " ".join(reasons)

    active = candidate_doc if approved else incumbent
    report = {
        "product_id": product_id,
        "model_id": model_id,
        "state": "approved" if approved else "rejected",
        "decision": decision,
        "counts": counts,
        "minimum_data": MINIMUM_CONTINUAL_DATA,
        "active_version": active["version"] if active else None,
        "active_model_id": active["id"] if active else None,
        "compute_backend": compute_backend,
        "validation": candidate_doc["validation"],
        "reasons": reasons,
        "excluded": excluded[:10],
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


def train_all_continual_models(
    library,
    *,
    target_pairs: list[tuple[str, str]] | None = None,
    product_id: str | None = None,
    model_id: str | None = None,
) -> dict[str, Any]:
    """Train/update continual residual models across all (or specified) (product_id, model_id) pairs."""
    if target_pairs is None:
        all_meas = _collect_process_measurements(library, product_id=product_id, model_id=model_id)
        active_map = library.get_setting(SETTINGS_ACTIVE_KEY, {}) or {}
        pair_set = {
            (r["payload"]["product_id"], r["payload"]["model_id"])
            for r in all_meas
            if r.get("payload", {}).get("product_id") and r.get("payload", {}).get("model_id")
        }
        for m in active_map.values():
            if not isinstance(m, dict) or not m.get("product_id") or not m.get("model_id"):
                continue
            if product_id and m["product_id"] != product_id:
                continue
            if model_id and m["model_id"] != model_id:
                continue
            pair_set.add((m["product_id"], m["model_id"]))
        pairs = sorted(pair_set)
    else:
        pairs = sorted(set(target_pairs))

    results = [train_continual_model(library, pid, mid) for pid, mid in pairs]
    return {
        "updated_pairs": len(results),
        "promoted_count": sum(1 for r in results if r["decision"] == "promote"),
        "results": results,
        "summary": continual_learning_status(library, product_id=product_id, model_id=model_id),
    }


def get_active_continual_model(library, product_id: str, model_id: str) -> dict[str, Any] | None:
    active_map = library.get_setting(SETTINGS_ACTIVE_KEY, {}) or {}
    model = active_map.get(_model_key(product_id, model_id))
    if not _active_model_evidence_valid(library, model):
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
    defaults = schema.get("defaults", {})
    req_basis = cal.get("required_reactor_basis")
    if req_basis:
        actual_basis = (prediction.get("parameters") or {}).get("reactor_basis", defaults.get("reactor_basis"))
        if actual_basis != req_basis:
            return {
                "status": "out_of_domain",
                "model_id": cal["id"],
                "version": cal["version"],
                "reason": "reactor_basis_outside_continual_training_domain",
                "physics_value": round(float(physics_val), 4),
                "calibrated_value": None,
                "unit": cal["target_unit"],
                "validation": cal["validation"],
                "counts": cal["counts"],
            }

    param_feature_names = [f for f in cal["feature_names"] if f != "__physics_baseline__"]
    domain_dim = int(cal.get("domain_feature_count", len(param_feature_names)))
    try:
        vec = _extract_feature_vector(
            prediction.get("parameters") or {},
            float(physics_val),
            param_feature_names,
            defaults,
            composition=prediction.get("composition"),
            default_composition=schema.get("default_composition") or {},
        )
    except ValueError as exc:
        return {"status": "not_applicable", "reason": str(exc)}

    low = np.asarray(cal["domain"]["minimum"], dtype=float)
    high = np.asarray(cal["domain"]["maximum"], dtype=float)
    if not _is_within_domain(vec, low, high, domain_dim=domain_dim):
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
    per_pair_ids: dict[str, set[str]] = defaultdict(set)
    for rec in all_meas:
        p = rec.get("payload") or {}
        if p.get("product_id") and p.get("model_id"):
            pair_key = _model_key(p["product_id"], p["model_id"])
            per_pair_counts[pair_key] += 1
            per_pair_ids[pair_key].add(rec["id"])

    active_models = []
    for k, m in sorted(active_map.items()):
        if product_id and m.get("product_id") != product_id:
            continue
        if model_id and m.get("model_id") != model_id:
            continue
        if not _active_model_evidence_valid(library, m, eligible_ids=per_pair_ids.get(k, set())):
            continue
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
            "fingerprint_valid": True,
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
