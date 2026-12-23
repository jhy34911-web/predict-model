"""Verified peer-reviewed literature dataset loader, LOGO-CV accuracy evaluator, and opt-in trainer.

Maintains strict scientific honesty and provenance boundaries:
  - Never auto-loads into a fresh DataLibrary (keeps default measured count == 0).
  - Offline accuracy evaluation runs inside an isolated temporary SQLite DataLibrary
    so the user's live library and default tests remain untouched.
  - Opt-in import adds verified open-access experimental rows with full DOI/URL
    citations and runs the exact same Leave-One-Group-Out Cross-Validation (LOGO-CV)
    promotion gate used for plant measurements.
"""
from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timezone
import json
import math
from pathlib import Path
import tempfile
from typing import Any

import numpy as np

from .continual_learning import (
    _digest,
    continual_fingerprint,
    train_continual_model,
)
from .data_library import DataLibrary, validate_process_measurement
from .model_selector import PRODUCTS_BY_ID
from .process_models import get_model

ROOT = Path(__file__).resolve().parents[1]
LITERATURE_DATASET_PATH = ROOT / "data/public_benchmarks/literature_experimental_dataset.json"
LITERATURE_REPORT_PATH = ROOT / "data/public_benchmarks/literature_accuracy_report.json"


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def load_literature_dataset() -> dict[str, Any]:
    if not LITERATURE_DATASET_PATH.exists():
        return {"schema_version": 1, "datasets": []}
    return json.loads(LITERATURE_DATASET_PATH.read_text(encoding="utf-8"))


def _to_measurement_row(entry: dict[str, Any]) -> dict[str, Any]:
    """Convert a curated literature entry into a DataLibrary process-measurement row."""
    citation_parts = [str(entry.get("citation") or "").strip()]
    if entry.get("doi_or_url"):
        citation_parts.append(str(entry["doi_or_url"]).strip())
    if entry.get("catalyst"):
        citation_parts.append(f"Catalyst: {entry['catalyst']}")
    if entry.get("conversion_formula"):
        citation_parts.append(f"Conversion: {entry['conversion_formula']}")
    return {
        "product_id": entry["product_id"],
        "model_id": entry["model_id"],
        "parameters": dict(entry["parameters"]),
        "composition": dict(entry.get("composition") or {}),
        "observed_yields": dict(entry["observed_yields"]),
        "group_id": entry["group_id"],
        "source": entry["source"],
        "observed_date": entry["observed_date"],
        "yield_basis": entry.get("yield_basis", "feed_wt_pct"),
        "rights_confirmed": bool(entry.get("rights_confirmed", True)),
        "use_for_training": bool(entry.get("use_for_training", True)),
        "citation": " | ".join(p for p in citation_parts if p),
        "label": entry.get("label") or entry["id"],
    }


def _build_interpretation(
    product_name: str,
    model_short: str,
    decision: str,
    baseline_mae: float,
    candidate_mae: float | None,
    rel_pct: float | None,
    groups_count: int,
    cv_in_domain_samples: int | None = None,
    cv_total_samples: int | None = None,
    cv_in_domain_groups: int | None = None,
) -> str:
    if decision == "promote" and candidate_mae is not None and rel_pct is not None:
        cov = (
            f" (도메인 내 검증 {cv_in_domain_samples}/{cv_total_samples}건 · {cv_in_domain_groups}/{groups_count}군)"
            if cv_in_domain_samples is not None and cv_total_samples is not None and cv_in_domain_groups is not None
            else ""
        )
        return (
            f"{groups_count}개 실험군의 교차검증{cov} 결과, "
            f"물리 기준 오차(MAE {baseline_mae:.2f} wt%)를 보정 후 MAE {candidate_mae:.2f} wt%로 "
            f"{rel_pct:.1f}% 개선했습니다."
        )
    if decision == "keep_incumbent" and candidate_mae is not None and rel_pct is not None:
        if cv_in_domain_samples == 0 and cv_total_samples:
            return (
                f"실험군별 교차검증(LOGO-CV) {cv_total_samples}건 모두 "
                f"학습 범위를 벗어나 실제 예측 시 보정이 적용되지 않으므로(개선율 0.0%) 물리 기준 모델을 유지합니다."
            )
        if (
            cv_in_domain_samples is not None
            and cv_total_samples is not None
            and cv_in_domain_groups is not None
            and (cv_in_domain_samples < 2 or cv_in_domain_groups < 2)
        ):
            return (
                f"물리 기준 유지 (도메인 내 검증 표본 부족): 도메인 제한 LOGO-CV에서 학습 범위 내 검증 표본이 "
                f"{cv_in_domain_samples}/{cv_total_samples}건({cv_in_domain_groups}/{groups_count}군)에 불과해 "
                f"단일 지점 과적합을 방지하고자 물리 기준 모델을 유지합니다."
            )
        if rel_pct > 0:
            return (
                f"물리 기준 유지 (보수적 게이트): 도메인 제한 LOGO-CV에서 {rel_pct:.1f}% 소폭 개선되었으나 "
                f"승인 기준(>=5% 및 >=0.05)에 미달하여 물리 기준 모델을 유지합니다."
            )
        return (
            f"실험군별 교차검증에서 보정 후 MAE({candidate_mae:.2f} wt%)가 "
            f"물리 모델의 MAE({baseline_mae:.2f} wt%)보다 낮아지지 않아 물리 모델을 유지합니다."
        )
    return (
        f"{product_name} ({model_short}) 문헌 데이터가 최소 학습 기준에 도달하지 않아 물리 기준을 유지합니다."
    )


def evaluate_literature_dataset(*, save_report: bool = True) -> dict[str, Any]:
    """Run reproducible LOGO-CV accuracy evaluation on the curated literature dataset in an isolated temp DB."""
    raw = load_literature_dataset()
    entries: list[dict[str, Any]] = list(raw.get("datasets") or [])

    grouped: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    for entry in entries:
        grouped[(entry["product_id"], entry["model_id"])].append(entry)

    # Deduplicate identical (model_id, parameters, composition) physics solves within this run
    # (e.g., ethylene and propylene from the exact same Ghent naphtha cracking run share one Cantera solve!)
    solve_cache: dict[str, dict[str, Any]] = {}

    evaluations: list[dict[str, Any]] = []
    with tempfile.TemporaryDirectory(prefix="predict_model_lit_eval_") as tmpdir:
        lib = DataLibrary(data_dir=tmpdir, bootstrap=False)
        rows = [_to_measurement_row(e) for e in entries]
        import_summary = lib.import_process_measurements(rows)
        baseline_cache: dict[str, Any] = {}

        for (product_id, model_id), pair_entries in sorted(grouped.items()):
            model = get_model(model_id)
            product_spec = PRODUCTS_BY_ID.get(product_id)
            product_name_ko = product_spec.name_ko if product_spec else product_id
            fp = continual_fingerprint(model_id)
            fp_sig = _digest({"continual_fp": fp, "product_id": product_id, "model_id": model_id})

            point_details: list[dict[str, Any]] = []
            baseline_abs_errors: list[float] = []
            baseline_sq_errors: list[float] = []
            baseline_signed_errors: list[float] = []
            unit = "wt%"
            primary_key = ""

            for entry in pair_entries:
                comp = entry.get("composition") or None
                solve_key = _digest({"model_id": model_id, "parameters": entry["parameters"], "composition": comp or {}})
                if solve_key not in solve_cache:
                    # Offline evaluations can use the solver's full budget without changing interactive limits.
                    options = {"max_runtime_s": 60.0} if model_id == "naphtha_steam_cracking_pfr" else {}
                    solve_cache[solve_key] = model.predict(entry["parameters"], comp, product_id=product_id, **options)
                cached_pred = solve_cache[solve_key]

                # Derive product-specific primary metric cleanly even when reusing a shared multi-product solve
                if model_id == "naphtha_steam_cracking_pfr":
                    naphtha_pm_map = {
                        "ethylene": ("ethylene_yield_pct", "에틸렌 (C₂H₄) 수율"),
                        "propylene": ("propylene_yield_pct", "프로필렌 (C₃H₆) 수율"),
                        "butadiene": ("butadiene_yield_pct", "1,3-부타디엔 (C₄H₆) 수율"),
                        "btx": ("benzene_yield_pct", "벤젠 (C₆H₆) 수율"),
                    }
                    primary_key, pm_label = naphtha_pm_map.get(
                        product_id,
                        (f"{product_id}_yield_pct", f"{product_name_ko} 수율"),
                    )
                    unit = "wt%"
                    physics_val = float(cached_pred["metrics"][primary_key])
                    pm = {
                        "key": primary_key,
                        "label": pm_label,
                        "value": physics_val,
                        "unit": "wt%",
                        "basis": "건조 원료 질량 기준",
                    }
                else:
                    pm = cached_pred["primary_metric"]
                    primary_key = pm["key"]
                    unit = pm.get("unit", "wt%")
                    physics_val = float(pm["value"])

                # Seed continual_learning baseline cache so train_continual_model reuses exact live physics
                rec_id = validate_process_measurement(_to_measurement_row(entry))["id"]
                b_key = f"{rec_id}::{fp_sig[:16]}"
                baseline_cache[b_key] = {
                    "parameters": cached_pred["parameters"],
                    "composition": cached_pred.get("composition") or {},
                    "primary_metric": pm,
                }

                obs_val = float(entry["observed_yields"][primary_key])
                err = obs_val - physics_val
                baseline_abs_errors.append(abs(err))
                baseline_sq_errors.append(err * err)
                baseline_signed_errors.append(err)
                point_details.append({
                    "id": entry["id"],
                    "record_id": rec_id,
                    "label": entry["label"],
                    "group_id": entry["group_id"],
                    "catalyst": entry.get("catalyst", ""),
                    "citation": entry.get("citation", ""),
                    "doi_or_url": entry.get("doi_or_url", ""),
                    "observed_value": round(obs_val, 3),
                    "physics_baseline_value": round(physics_val, 3),
                    "residual_obs_minus_physics": round(err, 3),
                    "abs_error": round(abs(err), 3),
                    "normalized_parameters": cached_pred["parameters"],
                    "normalized_composition": cached_pred.get("composition") or {},
                    "primary_metric": pm,
                })

            lib.set_setting("continual_learning_baseline_cache", baseline_cache)
            train_report = train_continual_model(lib, product_id, model_id)
            val = train_report.get("validation") or {}
            baseline_mae = float(val["baseline_mae"]) if "baseline_mae" in val else float(np.mean(baseline_abs_errors))
            baseline_rmse = float(math.sqrt(float(np.mean(baseline_sq_errors))))
            baseline_bias = float(np.mean(baseline_signed_errors))
            candidate_mae = float(val["candidate_mae"]) if "candidate_mae" in val else None
            rel_pct = float(val["relative_improvement_pct"]) if "relative_improvement_pct" in val else None
            abs_improv = float(val["absolute_improvement"]) if "absolute_improvement" in val else None

            unique_sources = sorted({
                f"{e.get('citation', '')} ({e.get('doi_or_url', '')})"
                for e in pair_entries
            })
            unique_groups = sorted({e["group_id"] for e in pair_entries})

            cv_total_samples = val.get("cv_total_samples")
            cv_in_domain_samples = val.get("cv_in_domain_samples")
            cv_out_of_domain_samples = val.get("cv_out_of_domain_samples")
            cv_in_domain_groups = val.get("cv_in_domain_groups")
            cv_in_domain_coverage_pct = val.get("cv_in_domain_coverage_pct")

            evaluations.append({
                "product_id": product_id,
                "product_name_ko": product_name_ko,
                "model_id": model_id,
                "model_short_name": model.short_name,
                "reactor_type": getattr(model, "reactor_type", "PFR"),
                "primary_metric_key": primary_key,
                "unit": unit,
                "fingerprints": fp,
                "row_count": len(pair_entries),
                "distinct_conditions": int(train_report.get("counts", {}).get("distinct_conditions", len(pair_entries))),
                "independent_groups": len(unique_groups),
                "group_ids": unique_groups,
                "domain_guard_applied_in_cv": bool(val.get("domain_guard_applied_in_cv", False)),
                "cv_total_samples": cv_total_samples,
                "cv_in_domain_samples": cv_in_domain_samples,
                "cv_out_of_domain_samples": cv_out_of_domain_samples,
                "cv_in_domain_groups": cv_in_domain_groups,
                "cv_in_domain_coverage_pct": cv_in_domain_coverage_pct,
                "baseline_mae": round(baseline_mae, 4),
                "baseline_rmse": round(baseline_rmse, 4),
                "baseline_bias_obs_minus_physics": round(baseline_bias, 4),
                "calibrated_logo_cv_mae": round(candidate_mae, 4) if candidate_mae is not None else None,
                "in_domain_baseline_mae": val.get("in_domain_baseline_mae"),
                "in_domain_calibrated_mae": val.get("in_domain_candidate_mae"),
                "in_domain_relative_improvement_pct": val.get("in_domain_relative_improvement_pct"),
                "absolute_improvement": round(abs_improv, 4) if abs_improv is not None else None,
                "relative_improvement_pct": round(rel_pct, 2) if rel_pct is not None else None,
                "decision": train_report.get("decision"),
                "state": train_report.get("state"),
                "promoted": train_report.get("decision") == "promote",
                "reasons": train_report.get("reasons") or [],
                "interpretation_ko": _build_interpretation(
                    product_name_ko,
                    model.short_name,
                    str(train_report.get("decision")),
                    baseline_mae,
                    candidate_mae,
                    rel_pct,
                    len(unique_groups),
                    cv_in_domain_samples=cv_in_domain_samples,
                    cv_total_samples=cv_total_samples,
                    cv_in_domain_groups=cv_in_domain_groups,
                ),
                "sources": unique_sources,
                "points": point_details,
            })

    total_rows = len(entries)
    unique_papers = sorted({str(e.get("doi_or_url") or e.get("citation")) for e in entries})
    promoted_models = [ev for ev in evaluations if ev["promoted"]]
    report = {
        "schema_version": 1,
        "generated_at": _now(),
        "dataset_path": str(LITERATURE_DATASET_PATH.relative_to(ROOT)),
        "validation_method": (
            "Domain-guarded Leave-One-Group-Out Cross-Validation (LOGO-CV) across experimental campaign IDs, which may share a publication "
            "(matching live inference operating-domain bounds)"
        ),
        "policy": (
            "같은 문헌의 자료도 실험군 ID가 다르면 서로 다른 군에 포함될 수 있습니다. 실제 예측과 같은 적용 범위로 "
            "실험군별 교차검증(LOGO-CV)을 수행하고, 범위 안에서 최소 2개 조건과 2개 실험군을 검증한 모델 중 "
            "물리 기준 대비 MAE >=5% 및 >=0.05 개선을 모두 충족한 모델만 승인합니다."
        ),
        "summary": {
            "total_experimental_rows": total_rows,
            "unique_literature_sources": len(unique_papers),
            "evaluated_model_pairs": len(evaluations),
            "promoted_model_pairs": len(promoted_models),
            "kept_physics_baseline_pairs": len(evaluations) - len(promoted_models),
            "import_rejected_rows": len(import_summary.get("rejected") or []),
        },
        "evaluations": evaluations,
    }

    if save_report:
        LITERATURE_REPORT_PATH.parent.mkdir(parents=True, exist_ok=True)
        LITERATURE_REPORT_PATH.write_text(
            json.dumps(report, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
    return report


def load_literature_accuracy_report(*, recompute_if_missing: bool = True) -> dict[str, Any]:
    if LITERATURE_REPORT_PATH.exists():
        return json.loads(LITERATURE_REPORT_PATH.read_text(encoding="utf-8"))
    if recompute_if_missing:
        return evaluate_literature_dataset(save_report=True)
    return {"status": "not_run", "evaluations": []}


def _seed_verified_baseline_cache(library: DataLibrary, target_pairs: list[tuple[str, str]]) -> None:
    """Pre-populate continual_learning_baseline_cache ONLY when cached report physics fingerprints match exact code SHA-256."""
    if not LITERATURE_REPORT_PATH.exists():
        return
    try:
        report = json.loads(LITERATURE_REPORT_PATH.read_text(encoding="utf-8"))
    except Exception:
        return
    cache: dict[str, Any] = dict(library.get_setting("continual_learning_baseline_cache", {}) or {})
    dirty = False
    target_set = set(target_pairs)
    for ev in report.get("evaluations") or []:
        pair = (ev.get("product_id"), ev.get("model_id"))
        if pair not in target_set:
            continue
        fp = continual_fingerprint(ev["model_id"])
        if ev.get("fingerprints") != fp:
            continue
        fp_sig = _digest({"continual_fp": fp, "product_id": pair[0], "model_id": pair[1]})
        for pt in ev.get("points") or []:
            rec_id = pt.get("record_id")
            if rec_id and pt.get("normalized_parameters") and pt.get("primary_metric"):
                b_key = f"{rec_id}::{fp_sig[:16]}"
                if b_key not in cache:
                    cache[b_key] = {
                        "parameters": pt["normalized_parameters"],
                        "composition": pt.get("normalized_composition") or {},
                        "primary_metric": pt["primary_metric"],
                    }
                    dirty = True
    if dirty:
        library.set_setting("continual_learning_baseline_cache", cache)


def import_and_train_literature_dataset(
    library: DataLibrary,
    *,
    product_id: str | None = None,
    model_id: str | None = None,
) -> dict[str, Any]:
    """Opt-in import of verified peer-reviewed literature rows into the active DataLibrary and run continual training."""
    raw = load_literature_dataset()
    entries: list[dict[str, Any]] = list(raw.get("datasets") or [])
    filtered = [
        e for e in entries
        if (not product_id or e["product_id"] == product_id)
        and (not model_id or e["model_id"] == model_id)
    ]
    if not filtered:
        raise ValueError("지정한 제품/모델에 해당하는 검증된 공개 논문 실측 데이터가 없습니다.")

    rows = [_to_measurement_row(e) for e in filtered]
    import_result = library.import_process_measurements(rows)
    target_pairs = sorted({(e["product_id"], e["model_id"]) for e in filtered})
    _seed_verified_baseline_cache(library, target_pairs)
    training_results = [train_continual_model(library, pid, mid) for pid, mid in target_pairs]
    promoted = [r for r in training_results if r.get("decision") in ("promote", "already_current")]

    return {
        "status": "completed",
        "selected_rows": len(filtered),
        "imported_count": int(import_result.get("inserted", 0)),
        "duplicate_count": int(import_result.get("duplicates", 0)),
        "rejected_count": len(import_result.get("rejected") or []),
        "trained_pairs": len(training_results),
        "promoted_or_active_pairs": len(promoted),
        "results": training_results,
        "message": (
            f"검증된 공개 논문 실측 데이터 {len(filtered)}건 처리 완료 "
            f"(신규 적재 {int(import_result.get('inserted', 0))}건, 중복 건너뜀 {int(import_result.get('duplicates', 0))}건). "
            f"{len(training_results)}개 공정 모델 중 {len(promoted)}개가 LOGO-CV 검증을 통과해 보정 활성화되었고, "
            f"나머지는 물리 기준 모델을 안전하게 유지합니다."
        ),
    }
