#!/usr/bin/env python3
"""Reproduce source-gated public experimental diagnostic, without fitting."""
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from backend.experimental_validation import evaluate_reviewed_benchmark, REPORT

if __name__ == "__main__":
    report = evaluate_reviewed_benchmark()
    payload = json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
    REPORT.parent.mkdir(parents=True, exist_ok=True)
    REPORT.write_text(payload)
    artifact = ROOT / "artifacts/naphtha-experimental-comparison.json"
    artifact.parent.mkdir(parents=True, exist_ok=True)
    artifact.write_text(payload)
    print(json.dumps({"status": report["status"], "matched": report["matched_observations"],
                      "reactive": report["reactive_observations"], "fitting": False,
                      "by_species": report["variants"][0]["by_species"]}, ensure_ascii=False))
