"""Parallel units share a feed basis. Serial kinetic stages share an outlet state."""
from __future__ import annotations

import hashlib
import json
import math
import time
from typing import Any

from .continual_learning import apply_continual_calibration
from .model_selector import recommend_model, resolve_product
from .product_basis import FEED_KEYS, product_mass
from .process_models import _TrainStage, _finite_number, get_model, predict_model


TEMP_KEYS = ("cot_c", "outlet_temperature_c", "temperature_c")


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

    raw_units = units if units is not None else [{"tag": "R-101A", "status": "online", "temp_delta_c": 0.0, "load_pct": 100.0}]
    if not (1 <= len(raw_units) <= 12):
        raise ValueError("플랜트 트레인 리액터 수는 1기~12기 범위여야 합니다.")

    temp_key = next((key for key in TEMP_KEYS if key in bounds), None)
    feed_key = next((key for key in FEED_KEYS if key in bounds), None)
    if temp_key is None or feed_key is None:
        raise ValueError("이 모델에는 트레인 운전에 필요한 온도 또는 공급량 기준이 없습니다.")
    base_feed = _finite_number(base_params[feed_key], feed_key)
    base_temp = _finite_number(base_params[temp_key], temp_key)

    normalized_units: list[dict[str, Any]] = []
    for idx, u in enumerate(raw_units):
        default_tag = f"R-101{chr(65 + idx)}" if topo == "parallel" else f"R-{101 + idx}"
        tag = str(u.get("tag") or default_tag).strip()[:24] or default_tag
        status = str(u.get("status") or "online").strip().lower()
        if status not in ("online", "standby"):
            raise ValueError(f"{tag}의 운전 상태는 online 또는 standby여야 합니다.")
        td = _finite_number(u.get("temp_delta_c", 0.0), "temp_delta_c")
        load_pct = _finite_number(u.get("load_pct", 100.0), "load_pct")
        if status == "online" and load_pct <= 0:
            raise ValueError(f"{tag}의 부하는 0보다 커야 합니다. 정지하려면 대기를 선택하세요.")
        normalized_units.append({
            "index": idx,
            "tag": tag,
            "status": status,
            "temp_delta_c": td,
            "load_pct": load_pct,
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
            res = predict_model(model, unit_params, composition, product_id=spec.id, include_profile=False)
            res["learned_estimate"] = apply_continual_calibration(library, res)
            solve_cache[key] = res
            unique_solves += 1
        return solve_cache[key]

    is_batch = rt == "BR"
    series = topo == "series"
    multi_stage = series and len(online_units) > 1
    total_load = sum(u["load_pct"] for u in online_units)
    if not math.isfinite(total_load):
        raise ValueError("트레인 부하의 합계가 허용 범위를 벗어났습니다.")

    from .aspen_tools import enrich_hmb_and_utilities

    unit_results: list[dict[str, Any]] = []
    total_in_mass = total_out_mass = total_product_mass = 0.0
    total_feed_basis = 0.0
    weighted_yield = weighted_cal = total_basis = 0.0
    weighted_conv = 0.0
    conv_key: str | None = None
    has_conv = True
    blended_conv: float | None = None
    total_heat_kw = 0.0
    total_heat_mj_batch = 0.0
    has_heat_duty = True
    heat_duty_method = ""
    total_co2_kg_h = 0.0
    has_co2 = False
    calibration_complete = True
    cumulative = prev_yield = 0.0
    previous_outlet = None
    previous_enthalpy_kw = None
    interstage_kw = 0.0
    pm: dict[str, Any] = {}
    for u in normalized_units:
        row = {
            "tag": u["tag"],
            "status": u["status"],
            "temp_delta_c": u["temp_delta_c"],
            "load_pct": 0.0,
            "operating_temperature_c": base_temp,
            "feed_rate_kg_h": 0.0,
            "outlet_mass_kg_h": 0.0,
            "primary_yield": None,
            "calibrated_yield": None,
            "product_mass_kg_h": 0.0,
            "mass_balance_error_pct": 0.0,
        }
        unit_results.append(row)
        if u["status"] == "standby":
            if series:
                row.update(stage_fraction_pct=0.0, stage_gain=None)
            continue

        share = u["load_pct"] / total_load
        unit_params = dict(base_params)
        unit_params[temp_key] = base_temp + u["temp_delta_c"]
        operating_temp = unit_params[temp_key]
        if not series:
            # Let the physical model reject unsupported flow/temperature instead
            # of silently solving another operating point and rescaling its mass.
            scale = share if feed_scaling_mode == "split_total" else u["load_pct"] / 100.0
            unit_params[feed_key] = base_feed * scale

        if multi_stage and rt != "EQUILIBRIUM":
            # Never use the parallel cache or a single-reactor residual model.
            # Identical controls can describe stages with different inlet states.
            stage = _TrainStage(start=cumulative, fraction=share, inlet=previous_outlet)
            if "inlet_temperature_c" in unit_params:
                # Apply this stage's offset to its slice of the full linear ramp.
                t0 = _finite_number(base_params["inlet_temperature_c"], "inlet_temperature_c")
                unit_params["inlet_temperature_c"] = t0 + u["temp_delta_c"]
                operating_temp = unit_params["inlet_temperature_c"] + stage.position(1.0) * (base_temp - t0)
            res = model.predict(unit_params, composition, product_id=spec.id, _stage=stage)
            if stage.outlet is None:
                raise ValueError("선택한 모델은 직렬 반응기의 출구 상태 전달을 지원하지 않습니다.")
            previous_outlet = stage.outlet
            unique_solves += 1
        else:
            # With no interstage separation, equilibrium depends only on the
            # conserved elemental inventory and the current temperature/pressure.
            res = solve_once(unit_params)

        pm = res["primary_metric"]
        y_val = float(pm["value"])
        bal = res["balance"]
        in_mass = float(bal.get("inlet_mass_kg_h", bal.get("wet_inlet_mass_kg_h")))
        out_mass = float(bal.get("outlet_mass_kg_h", bal.get("wet_outlet_mass_kg_h")))
        basis = float(unit_params[feed_key])
        prod_mass = product_mass(res, basis)
        est = res.get("learned_estimate") or {}
        cal_val = est.get("calibrated_value") if est.get("status") == "applied" and not multi_stage else None
        hmb = enrich_hmb_and_utilities(res)
        metrics_map = res.get("metrics") or {}
        if conv_key is None:
            conv_key = next(
                (k for k, v in metrics_map.items() if "conversion" in k and isinstance(v, (int, float)) and math.isfinite(v)),
                None,
            )
        unit_conv = float(metrics_map[conv_key]) if (conv_key and isinstance(metrics_map.get(conv_key), (int, float)) and math.isfinite(metrics_map[conv_key])) else None

        if series:
            if cumulative == 0.0:
                total_in_mass = in_mass
            else:
                in_mass = total_out_mass
            cumulative += share
            row.update(
                stage_fraction_pct=round(share * 100.0, 1),
                cumulative_fraction_pct=round(cumulative * 100.0, 1),
                stage_gain=round(y_val - prev_yield, 3),
            )
            prev_yield = y_val
            total_out_mass = out_mass
            total_product_mass = prod_mass
            total_feed_basis = basis
            blended_yield = y_val
            blended_cal = cal_val
            blended_conv = unit_conv
            stage_duty_method = str(hmb.get("heat_duty_method") or "")
            heat_duty_method = stage_duty_method or heat_duty_method
            # Each Cantera stage has its own thermal profile. Include the signed
            # heating/cooling between adjacent online stages at the same composition.
            # NIST ΔH_f,298° estimates and equilibrium stages compare each stage outlet against
            # the fresh feed, so the final online stage already equals the cumulative train duty.
            incremental_stage_duty = (
                multi_stage
                and rt != "EQUILIBRIUM"
                and stage_duty_method == "exact_cantera_enthalpy"
            )
            if is_batch:
                if incremental_stage_duty:
                    if hmb.get("heat_duty_mj_batch") is None:
                        has_heat_duty = False
                    else:
                        total_heat_mj_batch += float(hmb["heat_duty_mj_batch"])
                else:
                    has_heat_duty = hmb.get("heat_duty_mj_batch") is not None
                    total_heat_mj_batch = float(hmb["heat_duty_mj_batch"]) if has_heat_duty else 0.0
            else:
                if incremental_stage_duty:
                    if hmb.get("heat_duty_kw") is None:
                        has_heat_duty = False
                    else:
                        if stage.inlet_enthalpy_kw is None or stage.outlet_enthalpy_kw is None:
                            raise ValueError("직렬 반응기 입출구 엔탈피를 확인할 수 없습니다.")
                        gap_kw = 0.0 if previous_enthalpy_kw is None else stage.inlet_enthalpy_kw - previous_enthalpy_kw
                        row["interstage_heat_duty_kw"] = round(gap_kw, 6)
                        interstage_kw += gap_kw
                        total_heat_kw += float(hmb["heat_duty_kw"]) + gap_kw
                        previous_enthalpy_kw = stage.outlet_enthalpy_kw
                else:
                    has_heat_duty = hmb.get("heat_duty_kw") is not None
                    total_heat_kw = float(hmb["heat_duty_kw"]) if has_heat_duty else 0.0
            if hmb.get("direct_co2_kg_per_t_product") is not None and prod_mass > 0:
                has_co2 = True
                total_co2_kg_h = float(hmb["direct_co2_kg_per_t_product"]) * (prod_mass / 1000.0)
            else:
                has_co2 = False
                total_co2_kg_h = 0.0
        else:
            total_in_mass += in_mass
            total_out_mass += out_mass
            total_product_mass += prod_mass
            total_feed_basis += basis
            total_basis += basis
            weighted_yield += y_val * basis
            if unit_conv is None:
                has_conv = False
            else:
                weighted_conv += unit_conv * basis
            if cal_val is None:
                calibration_complete = False
            else:
                weighted_cal += cal_val * basis
            heat_duty_method = heat_duty_method or str(hmb.get("heat_duty_method") or "")
            if is_batch:
                if hmb.get("heat_duty_mj_batch") is None:
                    has_heat_duty = False
                else:
                    total_heat_mj_batch += float(hmb["heat_duty_mj_batch"])
            else:
                if hmb.get("heat_duty_kw") is None:
                    has_heat_duty = False
                else:
                    total_heat_kw += float(hmb["heat_duty_kw"])
            if hmb.get("direct_co2_kg_per_t_product") is not None and prod_mass > 0:
                has_co2 = True
                total_co2_kg_h += float(hmb["direct_co2_kg_per_t_product"]) * (prod_mass / 1000.0)

        row.update(
            load_pct=u["load_pct"],
            operating_temperature_c=round(operating_temp, 4),
            feed_rate_kg_h=round(in_mass, 2),
            outlet_mass_kg_h=round(out_mass, 2),
            primary_yield=round(y_val, 3),
            calibrated_yield=round(cal_val, 3) if cal_val is not None else None,
            product_mass_kg_h=round(prod_mass, 2),
            mass_balance_error_pct=100.0 * (out_mass - in_mass) / in_mass,
        )

    primary_unit = pm["unit"]
    for row in unit_results:
        row["unit"] = primary_unit
    plant_mass_err = (total_out_mass - total_in_mass) / total_in_mass * 100.0
    if not math.isfinite(plant_mass_err) or abs(plant_mass_err) > 1e-4:
        raise ValueError("트레인 전체 질량 수지가 허용오차를 벗어났습니다.")
    annual_kt_yr = None if is_batch else total_product_mass * 8000.0 / 1e6
    feed_to_product = (total_feed_basis / total_product_mass) if (total_product_mass > 1e-6 and total_feed_basis > 0) else None
    specific_gj_per_t = None
    if has_heat_duty and total_product_mass > 1e-6:
        duty_mj = abs(total_heat_mj_batch) if is_batch else abs(total_heat_kw) * 3.6
        specific_gj_per_t = duty_mj / total_product_mass
    direct_co2_kg_per_t = (total_co2_kg_h / (total_product_mass / 1000.0)) if (has_co2 and total_product_mass > 1e-6) else None
    if not series:
        blended_yield = weighted_yield / total_basis
        blended_cal = weighted_cal / total_basis if calibration_complete else None
        blended_conv = (weighted_conv / total_basis) if (has_conv and conv_key and total_basis > 0) else None
        modeling_note = (
            f"병렬 {len(online_units)}기 운전({len(normalized_units) - len(online_units)}기 대기) 기준 "
            f"원료량 가중 평균 수율과 제품 질량 합계를 계산했습니다 (고유 물리 해석 {unique_solves}회)."
        )
    elif rt == "EQUILIBRIUM":
        modeling_note = "단간 분리 없이 동일한 원소량으로 단계별 평형을 계산합니다. 최종 평형은 마지막 단의 조건으로 결정됩니다."
    else:
        modeling_note = (
            f"직렬 {len(online_units)}단에 부하 비율로 전체 반응 시간 또는 반응기 크기를 배분했습니다. "
            "각 단의 출구 조성을 다음 단으로 전달하며 수율은 최초 원료 기준입니다."
        )

    if previous_enthalpy_kw is not None:
        modeling_note += " 총 열부하는 단간 가열·냉각을 포함한 입출구 순 엔탈피 차입니다."

    return {
        "product_id": spec.id,
        "product_name_ko": spec.name_ko,
        "model_id": selected_model_id,
        "model_short_name": model.short_name,
        "reactor_type": rt,
        "topology": topo,
        "feed_scaling_mode": feed_scaling_mode,
        "primary_metric": {
            "key": pm["key"],
            "basis": pm["basis"],
            "label": pm["label"],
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
            "blended_conversion_pct": round(blended_conv, 3) if blended_conv is not None else None,
            "conversion_label": conv_key or "",
            "total_primary_product_kg_h": round(total_product_mass, 2),
            "annual_capacity_kt_yr": round(annual_kt_yr, 2) if annual_kt_yr is not None else None,
            "heat_duty_mw": round(total_heat_kw / 1000.0, 4) if (not is_batch and has_heat_duty) else None,
            "heat_duty_mj_batch": round(total_heat_mj_batch, 3) if (is_batch and has_heat_duty) else None,
            "specific_heat_duty_gj_per_t": round(specific_gj_per_t, 4) if specific_gj_per_t is not None else None,
            "feed_to_product_t_per_t": round(feed_to_product, 4) if feed_to_product is not None else None,
            "direct_co2_kg_per_t_product": round(direct_co2_kg_per_t, 2) if direct_co2_kg_per_t is not None else None,
            "heat_duty_method": heat_duty_method,
            "interstage_heat_duty_kw": round(interstage_kw, 6) if previous_enthalpy_kw is not None else None,
            "plant_mass_balance_error_pct": plant_mass_err,
            "unit": primary_unit,
            "unique_physics_solves": unique_solves,
            "runtime_s": round(time.monotonic() - start, 4),
            "is_batch": is_batch,
        },
        "units": unit_results,
        "modeling_note": modeling_note,
    }
