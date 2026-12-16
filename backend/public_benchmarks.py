"""Curated public literature benchmark loader and environment-alignment diagnostics.

Matches user operating conditions and reactor type (PFR / CSTR / BR) against
peer-reviewed and industrial reference data so predictions are always accompanied
by transparent literature context and operating-window awareness.
"""
from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
BENCHMARK_FILE = ROOT / "data/public_benchmarks/chemical_benchmarks.json"

_CACHE: dict[str, Any] | None = None


def load_benchmarks() -> list[dict[str, Any]]:
    global _CACHE
    if _CACHE is None:
        raw = json.loads(BENCHMARK_FILE.read_text(encoding="utf-8"))
        _CACHE = raw
    return list(_CACHE.get("benchmarks", []))


def list_benchmarks(
    *,
    product_id: str | None = None,
    reactor_type: str | None = None,
    model_id: str | None = None,
) -> list[dict[str, Any]]:
    rows = load_benchmarks()
    result = []
    for item in rows:
        if product_id and item.get("product_id") != product_id:
            continue
        if reactor_type and item.get("reactor_type", "").upper() != reactor_type.upper():
            continue
        if model_id and item.get("model_id") != model_id:
            continue
        result.append(item)
    return result


def benchmark_evidence_for_model(product_id: str, model_id: str, reactor_type: str | None = None) -> dict[str, Any]:
    exact = list_benchmarks(product_id=product_id, model_id=model_id)
    same_reactor = list_benchmarks(product_id=product_id, reactor_type=reactor_type) if reactor_type else []
    same_product = list_benchmarks(product_id=product_id)
    return {
        "exact_model_count": len(exact),
        "same_reactor_count": len(same_reactor),
        "product_total_count": len(same_product),
        "benchmarks": exact or same_reactor,
    }


def _param_similarity(user_params: dict[str, Any], bench_params: dict[str, Any]) -> tuple[float, list[str]]:
    """Compute 0-100 similarity score between user parameters and a public benchmark's environment."""
    if not bench_params:
        return 70.0, []
    # Map equivalent temperature keys across PFR/CSTR/BR/Equilibrium models
    def lookup(params: dict[str, Any], key: str) -> float | None:
        if key in params and isinstance(params[key], (int, float)):
            return float(params[key])
        temp_aliases = ("temperature_c", "outlet_temperature_c", "cot_c")
        if key in temp_aliases:
            for alt in temp_aliases:
                if alt in params and isinstance(params[alt], (int, float)):
                    return float(params[alt])
        time_aliases = ("residence_time_min", "batch_time_min")
        if key in time_aliases:
            for alt in time_aliases:
                if alt in params and isinstance(params[alt], (int, float)):
                    return float(params[alt])
        return None

    diffs = []
    notes = []
    for key, b_val in bench_params.items():
        if not isinstance(b_val, (int, float)):
            continue
        u_val = lookup(user_params, key)
        if u_val is None:
            continue
        scale = max(abs(float(b_val)), 1.0)
        if "temperature" in key or key == "cot_c":
            # 100 C difference -> 1.0 normalized distance
            dist = abs(u_val - float(b_val)) / 100.0
        else:
            dist = abs(u_val - float(b_val)) / scale
        diffs.append(min(dist, 2.0))
        if dist > 0.35:
            notes.append(f"{key}: 입력 {u_val:g} vs 문헌 {b_val:g}")
    if not diffs:
        return 75.0, notes
    mean_dist = sum(diffs) / len(diffs)
    score = max(10.0, min(100.0, 100.0 * math.exp(-0.9 * mean_dist)))
    return round(score, 1), notes


def evaluate_against_benchmarks(prediction: dict[str, Any]) -> dict[str, Any]:
    """Compare a completed model prediction against curated public literature benchmarks."""
    product_id = prediction.get("product_id")
    model_id = prediction.get("model_id")
    reactor_type = (prediction.get("reactor_type") or ("EQUILIBRIUM" if "equilibrium" in str(model_id) else "PFR")).upper()
    user_params = prediction.get("parameters") or {}
    metrics = prediction.get("metrics") or {}

    all_for_product = list_benchmarks(product_id=product_id)
    if not all_for_product:
        return {
            "available": False,
            "count": 0,
            "nearest": None,
            "comparisons": [],
            "guidance": "이 물질에 등록된 공개 문헌 벤치마크가 아직 없습니다. 내부 라이브러리에 실측 자료를 등록해 비교할 수 있습니다.",
        }

    comparisons = []
    for bench in all_for_product:
        sim_score, diff_notes = _param_similarity(user_params, bench.get("parameters", {}))
        same_model = bench.get("model_id") == model_id
        same_reactor = bench.get("reactor_type", "").upper() == reactor_type
        rank_score = sim_score + (18.0 if same_model else 0.0) + (10.0 if same_reactor else -8.0)

        obs = bench["observed"]
        obs_key = obs["primary_key"]
        obs_val = float(obs["primary_value"])
        obs_low, obs_high = obs.get("primary_range", [obs_val, obs_val])
        pred_val = metrics.get(obs_key)
        delta = (float(pred_val) - obs_val) if isinstance(pred_val, (int, float)) else None
        within_range = (obs_low <= float(pred_val) <= obs_high) if isinstance(pred_val, (int, float)) else None

        comparisons.append({
            "id": bench["id"],
            "title": bench["title"],
            "reactor_type": bench["reactor_type"],
            "model_id": bench["model_id"],
            "data_type": bench["data_type"],
            "citation": bench["citation"],
            "doi_or_url": bench.get("doi_or_url", ""),
            "environment_summary": bench["environment_summary"],
            "same_model": same_model,
            "same_reactor": same_reactor,
            "environment_match_pct": sim_score,
            "rank_score": round(rank_score, 1),
            "parameter_differences": diff_notes,
            "observed_label": obs["primary_label"],
            "observed_value": obs_val,
            "observed_range": [obs_low, obs_high],
            "unit": obs["unit"],
            "predicted_value": float(pred_val) if isinstance(pred_val, (int, float)) else None,
            "delta_from_benchmark": round(delta, 2) if delta is not None else None,
            "within_observed_range": within_range,
            "notes": bench.get("notes", ""),
        })

    comparisons.sort(key=lambda item: (-item["rank_score"], -item["environment_match_pct"]))
    nearest = comparisons[0]

    if nearest["same_reactor"] and nearest["environment_match_pct"] >= 80.0:
        if nearest["within_observed_range"]:
            guidance = (
                f"현재 운전 조건은 공개 문헌 기준('{nearest['title']}', {nearest['reactor_type']})과 환경 일치도 {nearest['environment_match_pct']:.0f}%로 "
                f"매우 유사하며, 예측값({nearest['predicted_value']:.2f} {nearest['unit']})이 문헌 보고 범위({nearest['observed_range'][0]}~{nearest['observed_range'][1]} {nearest['unit']}) 안에 있습니다."
            )
        else:
            guidance = (
                f"현재 조건은 '{nearest['title']}'({nearest['reactor_type']})와 환경 일치도 {nearest['environment_match_pct']:.0f}%이며, "
                f"예측값({nearest['predicted_value']:.2f})과 문헌 기준값({nearest['observed_value']:.2f} {nearest['unit']})의 차이는 {nearest['delta_from_benchmark']:+.2f}입니다. 원료 조성·촉매 활성·열수지 가정을 함께 확인하세요."
            )
    elif not nearest["same_reactor"]:
        guidance = (
            f"선택한 반응기 유형({reactor_type})과 직접 일치하는 공개 벤치마크가 적어 '{nearest['title']}'({nearest['reactor_type']})을 참고 기준으로 표시합니다. "
            f"반응기 혼합 특성(PFR vs CSTR vs BR)에 따른 전환율·선택도 차이를 감안해 해석하세요."
        )
    else:
        guidance = (
            f"현재 입력 조건이 가장 가까운 공개 문헌 조건('{nearest['title']}')과 다소 떨어져 있습니다(환경 일치도 {nearest['environment_match_pct']:.0f}%). "
            f"외삽 구간이므로 참고용으로 해석하고 가능하면 실측 자료를 내부 라이브러리에 등록해 검증하세요."
        )

    return {
        "available": True,
        "count": len(comparisons),
        "nearest": nearest,
        "comparisons": comparisons,
        "guidance": guidance,
    }
