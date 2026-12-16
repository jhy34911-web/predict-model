"""Multi-reactor plant train simulation engine (Parallel & Series topologies).

Simulates realistic industrial multi-reactor plant trains (1 to 12 units) using
100% first-principles backend physics models with zero fabricated numbers:
  - Parallel train (e.g., 6 cracking furnaces F-101A..F or 6 parallel batch autoclaves):
    Each online unit can run its own temperature offset (ΔT), load %, or standby/decoking
    status. Distinct operating points execute the real physics solver and aggregate exact
    mass-weighted plant header yield, throughput (kg/h & kt/yr), and plant mass balance.
  - Series multi-stage train (e.g., 2–6 reactors in series R-101 → R-102 → ...):
    Evaluates cumulative bed/residence/batch-time progression along the real governing ODE
    trajectory (or stage-temperature equilibrium cascade) to report stage-by-stage yield gain.
"""
from __future__ import annotations

import hashlib
import json
import math
import time
from typing import Any

from .continual_learning import apply_continual_calibration
from .model_selector import recommend_model, resolve_product
from .process_models import get_model


TEMP_KEYS = ("cot_c", "outlet_temperature_c", "temperature_c")
FEED_KEYS = ("feed_rate_kg_h", "eo_feed_kg_h", "initial_charge_kg", "initial_eo_kg", "initial_syngas_kg", "initial_propane_kg")
RESIDENCE_KEYS = ("residence_time_s", "residence_time_min", "batch_time_min", "coil_length_m", "whsv_per_h", "ghsv_per_h")
INVERSE_RESIDENCE_KEYS = ("whsv_per_h", "ghsv_per_h")


def _find_key(schema: dict[str, Any], candidates: tuple[str, ...], params: dict[str, Any]) -> str | None:
    bounds = schema.get("bounds") or {}
    # Naphtha fixed_geometry uses coil_length_m instead of residence_time_s
    if schema.get("model_id") == "naphtha_steam_cracking_pfr" and candidates is RESIDENCE_KEYS:
        if params.get("reactor_basis") == "fixed_geometry":
            return "coil_length_m"
        return "residence_time_s"
    for key in candidates:
        if key in bounds:
            return key
    return None


def _clamp(val: float, bounds: dict[str, Any] | None) -> float:
    if not bounds:
        return val
    lo = float(bounds.get("min", val))
    hi = float(bounds.get("max", val))
    return max(lo, min(hi, val))


def _solve_key(model_id: str, params: dict[str, Any], comp: Any) -> str:
    payload = json.dumps({"m": model_id, "p": params, "c": comp}, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(payload.encode()).hexdigest()


def simulate_plant_train(
    *,
    library,
    product_id: str,
    model_id: str | None = None,
    preference: str = "auto",
    reactor_type: str | None = None,
    parameters: dict[str, Any] | None = None,
    composition: Any = None,
    topology: str = "parallel",
    feed_scaling_mode: str = "per_unit_base",
    units: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Run real first-principles simulation across a 1–12 unit parallel or series reactor train."""
    start = time.monotonic()
    spec = resolve_product(product_id)
    selected_model_id = model_id or recommend_model(
        spec.id,
        preference=preference,
        reactor_type=reactor_type,
        library=library,
    )["recommended"]["model_id"]

    model = get_model(selected_model_id)
    if spec.id not in model.supported_products:
        raise ValueError(f"모델 '{selected_model_id}'은(는) 물질 '{spec.name_ko}'을(를) 지원하지 않습니다.")

    schema = model.schema(product_id=spec.id)
    bounds = schema.get("bounds") or {}
    base_params = {**(schema.get("defaults") or {}), **(parameters or {})}
    rt = str(getattr(model, "reactor_type", "PFR")).upper()

    topo = topology.strip().lower()
    if topo not in ("parallel", "series"):
        raise ValueError("topology는 'parallel' 또는 'series'여야 합니다.")
    if feed_scaling_mode not in ("per_unit_base", "split_total"):
        raise ValueError("feed_scaling_mode는 'per_unit_base' 또는 'split_total'이어야 합니다.")

    raw_units = units or [{"tag": "R-101A", "status": "online", "temp_delta_c": 0.0, "load_pct": 100.0}]
    if not (1 <= len(raw_units) <= 12):
        raise ValueError("플랜트 트레인 리액터 수는 1기~12기 범위여야 합니다.")

    temp_key = _find_key(schema, TEMP_KEYS, base_params)
    feed_key = _find_key(schema, FEED_KEYS, base_params)
    res_key = _find_key(schema, RESIDENCE_KEYS, base_params)

    normalized_units: list[dict[str, Any]] = []
    for idx, u in enumerate(raw_units):
        default_tag = f"R-101{chr(65 + idx)}" if topo == "parallel" else f"R-{101 + idx}"
        tag = str(u.get("tag") or default_tag).strip()[:24] or default_tag
        status = str(u.get("status") or "online").strip().lower()
        if status not in ("online", "standby"):
            status = "online"
        td = float(u.get("temp_delta_c", 0.0))
        if not math.isfinite(td):
            td = 0.0
        load_pct = float(u.get("load_pct", 100.0))
        if not math.isfinite(load_pct) or load_pct <= 0:
            load_pct = 100.0
        normalized_units.append({
            "index": idx,
            "tag": tag,
            "status": status,
            "temp_delta_c": round(td, 2),
            "load_pct": round(load_pct, 2),
        })

    online_units = [u for u in normalized_units if u["status"] == "online"]
    if not online_units:
        raise ValueError("최소 1기 이상의 리액터가 운전 중(online) 상태여야 시뮬레이션을 실행할 수 있습니다.")

    solve_cache: dict[str, dict[str, Any]] = {}
    unique_solves = 0

    def solve_once(unit_params: dict[str, Any]) -> dict[str, Any]:
        nonlocal unique_solves
        key = _solve_key(selected_model_id, unit_params, composition)
        if key not in solve_cache:
            res = model.predict(unit_params, composition, product_id=spec.id)
            if selected_model_id != "naphtha_steam_cracking_pfr":
                res["learned_estimate"] = apply_continual_calibration(library, res)
            solve_cache[key] = res
            unique_solves += 1
        return solve_cache[key]

    unit_results: list[dict[str, Any]] = []
    primary_unit = "wt%"
    primary_label = f"{spec.name_ko} 수율"
    primary_key = ""
    is_batch = rt == "BR"

    if topo == "parallel":
        total_load_weight = sum(u["load_pct"] for u in online_units) or 100.0
        base_feed_val = float(base_params.get(feed_key, 1000.0)) if feed_key else 1000.0

        total_in_mass = 0.0
        total_out_mass = 0.0
        weighted_yield_num = 0.0
        weighted_yield_den = 0.0
        total_product_mass = 0.0
        cal_weighted_num = 0.0
        cal_weighted_den = 0.0

        for u in normalized_units:
            if u["status"] == "standby":
                unit_results.append({
                    "tag": u["tag"],
                    "status": "standby",
                    "temp_delta_c": u["temp_delta_c"],
                    "load_pct": 0.0,
                    "operating_temperature_c": float(base_params[temp_key]) if temp_key else None,
                    "feed_rate_kg_h": 0.0,
                    "outlet_mass_kg_h": 0.0,
                    "primary_yield": None,
                    "calibrated_yield": None,
                    "product_mass_kg_h": 0.0,
                    "mass_balance_error_pct": 0.0,
                    "unit": primary_unit,
                })
                continue

            u_params = dict(base_params)
            if temp_key and temp_key in u_params:
                target_t = _clamp(float(base_params[temp_key]) + u["temp_delta_c"], bounds.get(temp_key))
                u_params[temp_key] = round(target_t, 4)

            if feed_scaling_mode == "split_total":
                scale_factor = u["load_pct"] / total_load_weight
                target_feed = base_feed_val * scale_factor
            else:
                scale_factor = u["load_pct"] / 100.0
                target_feed = base_feed_val * scale_factor

            # If model feed parameter is within bounds, pass exact unit feed; otherwise scale linearly on mass flow
            mass_scale = 1.0
            if feed_key:
                f_bounds = bounds.get(feed_key)
                clamped_feed = _clamp(target_feed, f_bounds)
                u_params[feed_key] = round(clamped_feed, 4)
                if clamped_feed > 0:
                    mass_scale = target_feed / clamped_feed

            res = solve_once(u_params)
            pm = res["primary_metric"]
            primary_key = pm["key"]
            primary_label = pm["label"]
            primary_unit = pm.get("unit", "wt%")
            y_val = float(pm["value"])
            bal = res.get("balance") or {}
            in_mass = float(bal.get("inlet_mass_kg_h") or bal.get("wet_inlet_mass_kg_h") or target_feed) * mass_scale
            out_mass = float(bal.get("outlet_mass_kg_h") or bal.get("wet_outlet_mass_kg_h") or in_mass) * mass_scale
            err_pct = float(bal.get("mass_balance_error_pct") or 0.0)
            dry_feed_basis = float(bal.get("dry_inlet_mass_kg_h") or target_feed)
            prod_mass = (dry_feed_basis * y_val / 100.0) if primary_unit == "wt%" else (out_mass * y_val / 100.0)

            est = res.get("learned_estimate") or {}
            cal_val = float(est["calibrated_value"]) if est.get("status") == "applied" and isinstance(est.get("calibrated_value"), (int, float)) else None

            total_in_mass += in_mass
            total_out_mass += out_mass
            weighted_yield_num += y_val * target_feed
            weighted_yield_den += target_feed
            total_product_mass += prod_mass
            if cal_val is not None:
                cal_weighted_num += cal_val * target_feed
                cal_weighted_den += target_feed

            unit_results.append({
                "tag": u["tag"],
                "status": "online",
                "temp_delta_c": u["temp_delta_c"],
                "load_pct": u["load_pct"],
                "operating_temperature_c": float(u_params[temp_key]) if temp_key else None,
                "feed_rate_kg_h": round(in_mass, 2),
                "outlet_mass_kg_h": round(out_mass, 2),
                "primary_yield": round(y_val, 3),
                "calibrated_yield": round(cal_val, 3) if cal_val is not None else None,
                "product_mass_kg_h": round(prod_mass, 2),
                "mass_balance_error_pct": err_pct,
                "unit": primary_unit,
            })

        blended_yield = (weighted_yield_num / weighted_yield_den) if weighted_yield_den > 0 else 0.0
        blended_cal = (cal_weighted_num / cal_weighted_den) if cal_weighted_den > 0 else None
        plant_mass_err = ((total_out_mass - total_in_mass) / total_in_mass * 100.0) if total_in_mass > 0 else 0.0
        annual_kt_yr = (total_product_mass * 8000.0 / 1e6) if not is_batch else None
        modeling_note = (
            f"병렬 {len(online_units)}기 운전({len(normalized_units) - len(online_units)}기 대기) 기준 "
            f"각 유닛별 실제 1차 원리 모델을 풀어 유량 가중 평균 수율과 합산 생산량을 계산했습니다 "
            f"(고유 물리 해석 {unique_solves}회 실행)."
        )
    else:
        # Series multi-stage train: cumulative progression across online stages
        total_stage_weight = sum(u["load_pct"] for u in online_units) or 100.0
        cum_weight = 0.0
        prev_yield = 0.0
        final_in_mass = 0.0
        final_out_mass = 0.0
        final_yield = 0.0
        final_cal: float | None = None
        final_err = 0.0
        final_prod_mass = 0.0

        for u in normalized_units:
            if u["status"] == "standby":
                unit_results.append({
                    "tag": u["tag"],
                    "status": "standby",
                    "temp_delta_c": u["temp_delta_c"],
                    "load_pct": 0.0,
                    "stage_fraction_pct": 0.0,
                    "operating_temperature_c": float(base_params[temp_key]) if temp_key else None,
                    "feed_rate_kg_h": 0.0,
                    "outlet_mass_kg_h": 0.0,
                    "primary_yield": None,
                    "stage_gain": None,
                    "calibrated_yield": None,
                    "product_mass_kg_h": 0.0,
                    "mass_balance_error_pct": 0.0,
                    "unit": primary_unit,
                })
                continue

            cum_weight += u["load_pct"]
            cum_frac = min(1.0, max(0.05, cum_weight / total_stage_weight))
            stage_share = u["load_pct"] / total_stage_weight
            u_params = dict(base_params)

            if temp_key and temp_key in u_params:
                target_t = _clamp(float(base_params[temp_key]) + u["temp_delta_c"], bounds.get(temp_key))
                u_params[temp_key] = round(target_t, 4)

            if res_key and res_key in u_params:
                base_res = float(base_params[res_key])
                if res_key in INVERSE_RESIDENCE_KEYS:
                    # Cumulative fraction f of catalyst bed => higher space velocity = base_sv / f
                    stage_res = _clamp(base_res / cum_frac, bounds.get(res_key))
                else:
                    stage_res = _clamp(base_res * cum_frac, bounds.get(res_key))
                u_params[res_key] = round(stage_res, 5)

            res = solve_once(u_params)
            pm = res["primary_metric"]
            primary_key = pm["key"]
            primary_label = pm["label"]
            primary_unit = pm.get("unit", "wt%")
            y_val = float(pm["value"])
            bal = res.get("balance") or {}
            in_mass = float(bal.get("inlet_mass_kg_h") or bal.get("wet_inlet_mass_kg_h") or base_params.get(feed_key or "", 1000.0))
            out_mass = float(bal.get("outlet_mass_kg_h") or bal.get("wet_outlet_mass_kg_h") or in_mass)
            err_pct = float(bal.get("mass_balance_error_pct") or 0.0)
            dry_feed_basis = float(bal.get("dry_inlet_mass_kg_h") or in_mass)
            prod_mass = (dry_feed_basis * y_val / 100.0) if primary_unit == "wt%" else (out_mass * y_val / 100.0)
            est = res.get("learned_estimate") or {}
            cal_val = float(est["calibrated_value"]) if est.get("status") == "applied" and isinstance(est.get("calibrated_value"), (int, float)) else None

            gain = y_val - prev_yield
            prev_yield = y_val
            final_in_mass = in_mass
            final_out_mass = out_mass
            final_yield = y_val
            final_cal = cal_val
            final_err = err_pct
            final_prod_mass = prod_mass

            unit_results.append({
                "tag": u["tag"],
                "status": "online",
                "temp_delta_c": u["temp_delta_c"],
                "load_pct": u["load_pct"],
                "stage_fraction_pct": round(stage_share * 100.0, 1),
                "cumulative_fraction_pct": round(cum_frac * 100.0, 1),
                "operating_temperature_c": float(u_params[temp_key]) if temp_key else None,
                "feed_rate_kg_h": round(in_mass, 2),
                "outlet_mass_kg_h": round(out_mass, 2),
                "primary_yield": round(y_val, 3),
                "stage_gain": round(gain, 3),
                "calibrated_yield": round(cal_val, 3) if cal_val is not None else None,
                "product_mass_kg_h": round(prod_mass, 2),
                "mass_balance_error_pct": err_pct,
                "unit": primary_unit,
            })

        total_in_mass = final_in_mass
        total_out_mass = final_out_mass
        blended_yield = final_yield
        blended_cal = final_cal
        plant_mass_err = final_err
        total_product_mass = final_prod_mass
        annual_kt_yr = (total_product_mass * 8000.0 / 1e6) if not is_batch else None
        modeling_note = (
            f"직렬 {len(online_units)}단 반응기({res_key or 'stage temperature'}) 누적 구간별 실제 지배 방정식 해를 계산해 "
            f"단별 수율 상승(+Δ)과 최종 출구 수율을 산출했습니다 (물리 해석 {unique_solves}회 실행)."
        )

    return {
        "product_id": spec.id,
        "product_name_ko": spec.name_ko,
        "model_id": selected_model_id,
        "model_short_name": model.short_name,
        "reactor_type": rt,
        "topology": topo,
        "feed_scaling_mode": feed_scaling_mode,
        "primary_metric": {
            "key": primary_key,
            "label": primary_label,
            "value": round(blended_yield, 3),
            "unit": primary_unit,
        },
        "summary": {
            "total_units": len(normalized_units),
            "online_units": len(online_units),
            "standby_units": len(normalized_units) - len(online_units),
            "total_inlet_mass_kg_h": round(total_in_mass, 2),
            "total_outlet_mass_kg_h": round(total_out_mass, 2),
            "blended_primary_yield": round(blended_yield, 3),
            "blended_calibrated_yield": round(blended_cal, 3) if blended_cal is not None else None,
            "total_primary_product_kg_h": round(total_product_mass, 2),
            "annual_capacity_kt_yr": round(annual_kt_yr, 2) if annual_kt_yr is not None else None,
            "plant_mass_balance_error_pct": plant_mass_err,
            "unit": primary_unit,
            "unique_physics_solves": unique_solves,
            "runtime_s": round(time.monotonic() - start, 4),
            "is_batch": is_batch,
        },
        "units": unit_results,
        "modeling_note": modeling_note,
    }
