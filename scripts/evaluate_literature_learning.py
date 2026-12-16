#!/usr/bin/env python3
"""Run reproducible LOGO-CV accuracy evaluation on the curated peer-reviewed literature dataset."""
from __future__ import annotations

import argparse
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.literature_training import LITERATURE_REPORT_PATH, evaluate_literature_dataset  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description="Evaluate continual learning accuracy on peer-reviewed literature data.")
    parser.add_argument("--no-save", action="store_true", help="Do not overwrite literature_accuracy_report.json")
    args = parser.parse_args()

    report = evaluate_literature_dataset(save_report=not args.no_save)
    s = report["summary"]
    print("=" * 88)
    print("검증된 공개 학술논문 실측 데이터 · 독립 논문 교차검증(LOGO-CV) 정확도 테스트 결과")
    print("=" * 88)
    print(
        f"총 실측 행: {s['total_experimental_rows']}건 | "
        f"고유 문헌 출처: {s['unique_literature_sources']}편 | "
        f"평가 모델: {s['evaluated_model_pairs']}개 | "
        f"승인(Promote): {s['promoted_model_pairs']}개 | "
        f"물리기준 유지: {s['kept_physics_baseline_pairs']}개"
    )
    if s["import_rejected_rows"]:
        print(f"[WARNING] 거절된 행: {s['import_rejected_rows']}건")
    print("-" * 102)
    print(
        f"{'물질/모델':38s} | {'행/군':6s} | {'도메인내':10s} | {'물리 MAE':9s} | {'보정 MAE':9s} | {'개선율':8s} | {'판정':12s}"
    )
    print("-" * 102)
    for ev in report["evaluations"]:
        label = f"{ev['product_name_ko']} ({ev['model_short_name'][:18]})"
        cnt = f"{ev['distinct_conditions']}/{ev['independent_groups']}"
        cov = (
            f"{ev['cv_in_domain_samples']}/{ev['cv_total_samples']}({ev['cv_in_domain_groups']}군)"
            if ev.get("cv_in_domain_samples") is not None and ev.get("cv_total_samples") is not None
            else "N/A"
        )
        base = f"{ev['baseline_mae']:.2f} {ev['unit']}"
        cal = f"{ev['calibrated_logo_cv_mae']:.2f} {ev['unit']}" if ev["calibrated_logo_cv_mae"] is not None else "N/A"
        imp = f"{ev['relative_improvement_pct']:+.1f}%" if ev["relative_improvement_pct"] is not None else "N/A"
        dec = "PROMOTE" if ev["promoted"] else str(ev["decision"]).upper()
        print(f"{label:38s} | {cnt:6s} | {cov:10s} | {base:9s} | {cal:9s} | {imp:8s} | {dec:12s}")
    print("-" * 102)
    for ev in report["evaluations"]:
        print(f"\n[{ev['product_id']} / {ev['model_id']}] {ev['interpretation_ko']}")
        for pt in ev["points"]:
            print(
                f"  - {pt['id']:36s} | obs={pt['observed_value']:6.2f} | "
                f"phys={pt['physics_baseline_value']:6.2f} | diff={pt['residual_obs_minus_physics']:+6.2f} | grp={pt['group_id']}"
            )
    if not args.no_save:
        print(f"\n리포트 저장 완료: {LITERATURE_REPORT_PATH}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
