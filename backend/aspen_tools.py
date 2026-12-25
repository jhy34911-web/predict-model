"""Modern Aspen Plus / HYSYS engineering analysis suite for predict-model.

Provides four zero-fabrication, physically transparent capabilities designed to
address classic usability gaps in legacy desktop simulators:
  1. enrich_hmb_and_utilities(): Full HMB species stream table (kmol/h, kg/h, wt%, mol%),
     reaction heat duty (exact Cantera enthalpy delta for naphtha PFR; NIST WebBook
     standard ΔH_f,298° estimate explicitly labeled for other models), utility intensity
     (GJ/t-product, t-feed/t-product, kt/yr), and net CO2 footprint intensity.
  2. solve_design_spec(): Bracketed root-finding (ADJUST / Design Spec) with upfront
     operating-envelope feasibility scan, natural-language diagnostics when a target
     is unattainable, and complete iteration trace.
  3. run_case_study_2d(): Constraint-safe 2D operating-window matrix evaluation
     (Case Studies / Optimization) with optimal cell identification.
  4. solve_recycle_loop(): Component-wise steady-state MIX -> R-101 -> SEP -> TEE
     (Purge/Recycle) mass-balance tear-stream solver plus an instant purge-rate
     trade-off curve (overall conversion vs recycle ratio R/F vs inert buildup).
"""
from __future__ import annotations

import math
import time
from typing import Any

import numpy as np
from scipy.optimize import brentq

from .learning_service import platform_estimate
from .model_selector import recommend_model, resolve_product
from .naphtha_model import SimulationBudgetExceeded
from .process_models import (
    ATOMIC_WEIGHTS,
    EBDH_SPECIES,
    MEOH_SPECIES,
    NH3_SPECIES,
    PDH_SPECIES,
    SMR_SPECIES,
    SPECIES_FORMULAS,
    SPECIES_LABELS,
    _meoh_inlet,
    _nh3_inlet_flows,
    get_model,
    molecular_weight,
    predict_model,
)
from .product_basis import FEED_KEYS, product_mass
from .public_benchmarks import evaluate_against_benchmarks

# NIST Chemistry WebBook standard enthalpies of formation at 298.15 K (kJ/mol).
# Gas phase for gas-phase reactors; liquid phase for ethyl_acetate and meg models.
STANDARD_ENTHALPY_F298_GAS_KJ_MOL: dict[str, float] = {
    "H2": 0.0,
    "N2": 0.0,
    "Ar": 0.0,
    "NH3": -45.94,
    "CH4": -74.87,
    "H2O": -241.83,
    "CO": -110.53,
    "CO2": -393.51,
    "CH3OH": -201.0,
    "C2H2": 227.4,
    "C2H4": 52.4,
    "C2H6": -84.0,
    "C3H6": 20.0,
    "C3H8": -103.85,
    "C6H6": 82.9,
    "C7H8": 50.1,
    "C8H8": 147.36,
    "C8H10": 29.9,
}

STANDARD_ENTHALPY_F298_LIQ_KJ_MOL: dict[str, float] = {
    "CH3COOH": -484.3,
    "C2H5OH": -277.6,
    "CH3COOC2H5": -479.3,
    "H2O": -285.83,
    "C2H4O": -78.0,
    "C2H6O2": -454.8,
    "C4H10O3": -628.5,
}

PRODUCT_PRIMARY_SPECIES: dict[str, str] = {
    "ethylene": "C2H4",
    "propylene": "C3H6",
    "butadiene": "C4H6",
    "btx": "C6H6",
    "ammonia": "NH3",
    "methanol": "CH3OH",
    "hydrogen": "H2",
    "styrene": "C8H8",
    "ethyl_acetate": "CH3COOC2H5",
    "meg": "C2H6O2",
}

LIMITING_REACTANT_MAP: dict[str, str] = {
    "ethane_steam_cracking_pfr": "C2H6",
    "propane_dehydrogenation_pfr": "C3H8",
    "propane_dehydrogenation_cstr": "C3H8",
    "propane_dehydrogenation_br": "C3H8",
    "haber_bosch_kinetics_pfr": "N2",
    "haber_bosch_equilibrium": "N2",
    "haber_bosch_cstr": "N2",
    "methanol_synthesis_pfr": "CO2",
    "methanol_synthesis_equilibrium": "CO2",
    "methanol_synthesis_cstr": "CO2",
    "methanol_synthesis_br": "CO2",
    "smr_kinetics_pfr": "CH4",
    "smr_equilibrium": "CH4",
    "smr_cstr": "CH4",
    "ethylbenzene_dehydrogenation_pfr": "C8H10",
    "ethylbenzene_dehydrogenation_equilibrium": "C8H10",
    "ethylbenzene_dehydrogenation_cstr": "C8H10",
    "ethyl_acetate_br": "CH3COOH",
    "ethyl_acetate_cstr": "CH3COOH",
    "ethyl_acetate_pfr": "CH3COOH",
    "meg_hydration_pfr": "C2H4O",
    "meg_hydration_cstr": "C2H4O",
    "meg_hydration_br": "C2H4O",
}

_METRIC_LABELS_KO: dict[str, tuple[str, str]] = {
    "ethylene_yield_pct": ("에틸렌 (C₂H₄) 수율", "wt%"),
    "propylene_yield_pct": ("프로필렌 (C₃H₆) 수율", "wt%"),
    "butadiene_yield_pct": ("1,3-부타디엔 (C₄H₆) 수율", "wt%"),
    "benzene_yield_pct": ("벤젠 (C₆H₆) 수율", "wt%"),
    "ammonia_yield_pct": ("암모니아 (NH₃) 수율", "wt%"),
    "methanol_yield_pct": ("메탄올 (CH₃OH) 수율", "wt%"),
    "hydrogen_yield_pct": ("수소 (H₂) 수율", "wt%"),
    "styrene_yield_pct": ("스티렌 (C₈H₈) 수율", "wt%"),
    "ethyl_acetate_yield_pct": ("초산에틸 수율", "wt%"),
    "meg_molar_yield_pct": ("MEG 몰 수율", "mol%"),
    "meg_selectivity_pct": ("MEG 선택도", "%"),
    "conversion_pct": ("원료 소실률(전환율)", "%"),
    "ethane_conversion_pct": ("에탄 전환율", "%"),
    "propane_conversion_pct": ("프로판 전환율", "%"),
    "n2_conversion_pct": ("질소(N₂) 전환율", "%"),
    "cox_conversion_pct": ("탄소산화물(COx) 전환율", "%"),
    "methane_conversion_pct": ("메탄(CH₄) 전환율", "%"),
    "eb_conversion_pct": ("에틸벤젠(EB) 전환율", "%"),
    "acid_conversion_pct": ("아세트산 전환율", "%"),
    "eo_conversion_pct": ("EO 전환율", "%"),
    "pe_ratio": ("P/E 질량비", ""),
    "ammonia_mole_pct": ("출구 NH₃ 몰분율", "mol%"),
    "methanol_selectivity_pct": ("메탄올 선택도", "%"),
    "styrene_selectivity_pct": ("스티렌 선택도", "%"),
    "propylene_selectivity_pct": ("프로필렌 선택도", "%"),
    "ethylene_molar_selectivity_pct": ("에틸렌 몰 선택도", "%"),
    "deg_molar_yield_pct": ("DEG 부생 수율", "mol%"),
    "h2_to_co_ratio": ("H₂/CO 몰비", ""),
}

_LIQUID_PHASE_MODELS = {
    "ethyl_acetate_br",
    "ethyl_acetate_cstr",
    "ethyl_acetate_pfr",
    "meg_hydration_pfr",
    "meg_hydration_cstr",
    "meg_hydration_br",
}

_NAPHTHA_SURROGATE_LABELS = {
    "NC5H12": "n-펜탄 (n-C₅H₁₂)",
    "NC6H14": "n-헥산 (n-C₆H₁₄)",
    "NC7H16": "n-헵탄 (n-C₇H₁₆)",
    "NC8H18": "n-옥탄 (n-C₈H₁₈)",
    "cC6H12": "사이클로헥산 (c-C₆H₁₂)",
    "C6H5CH3": "톨루엔 (C₇H₈)",
    "C6H6": "벤젠 (C₆H₆)",
    "C6H12": "1-헥센 (C₆H₁₂)",
    "C2H6": "에탄 (C₂H₆)",
    "C3H8": "프로판 (C₃H₈)",
    "CH4": "메탄 (CH₄)",
    "H2O": "수증기 (H₂O)",
}

_NAPHTHA_MW_APPROX = {
    "NC5H12": 72.15,
    "NC6H14": 86.18,
    "NC7H16": 100.20,
    "NC8H18": 114.23,
    "cC6H12": 84.16,
    "C6H5CH3": 92.14,
    "C6H6": 78.11,
    "C6H12": 84.16,
    "C2H6": 30.07,
    "C3H8": 44.10,
    "CH4": 16.04,
    "H2O": 18.015,
}


def _safe_mw(species: str) -> float:
    if species in SPECIES_FORMULAS:
        return molecular_weight(species)
    if species in _NAPHTHA_MW_APPROX:
        return _NAPHTHA_MW_APPROX[species]
    return 0.0


def _label_for_species(species: str) -> str:
    return SPECIES_LABELS.get(species) or _NAPHTHA_SURROGATE_LABELS.get(species) or species


def _target_species(result: dict[str, Any]) -> tuple[str, ...]:
    # The EB models report benzene + toluene. Naphtha's BTX metric is benzene alone.
    if result["primary_metric"]["key"] == "btx_yield_pct":
        return ("C6H6", "C7H8")
    return (PRODUCT_PRIMARY_SPECIES[result["product_id"]],)


def _is_batch_result(result: dict[str, Any]) -> bool:
    rt = str(result.get("reactor_type") or "").upper()
    params = result.get("parameters") or {}
    return rt == "BR" and any(k in params for k in ("initial_charge_kg", "initial_eo_kg", "initial_propane_kg", "initial_syngas_kg"))


def _get_feed_basis_kg_h(result: dict[str, Any]) -> float:
    params = result.get("parameters") or {}
    for key in FEED_KEYS:
        if key in params and isinstance(params[key], (int, float)) and params[key] > 0:
            return float(params[key])
    bal = result.get("balance") or {}
    return float(bal.get("inlet_mass_kg_h") or bal.get("wet_inlet_mass_kg_h") or 0.0)


def _reconstruct_inlet_kmol_h(result: dict[str, Any]) -> dict[str, float]:
    """Reconstruct exact species inlet molar flows (kmol/h) from model parameters."""
    model_id = str(result.get("model_id") or "")
    params = result.get("parameters") or {}
    comp = result.get("composition") or {}

    if model_id == "naphtha_steam_cracking_pfr":
        dry_kg_h = float(params.get("feed_rate_kg_h") or 0.0)
        flows: dict[str, float] = {}
        for sp, pct in comp.items():
            mw = _safe_mw(sp)
            if mw > 0 and float(pct) > 0:
                flows[sp] = (dry_kg_h * float(pct) / 100.0) / mw
        steam_kg_h = dry_kg_h * float(params.get("steam_ratio") or 0.0)
        if steam_kg_h > 0:
            flows["H2O"] = flows.get("H2O", 0.0) + steam_kg_h / molecular_weight("H2O")
        return flows

    if model_id == "ethane_steam_cracking_pfr":
        dry_kg_h = float(params.get("feed_rate_kg_h") or 0.0)
        flows = {}
        if not comp:
            comp = {"C2H6": 100.0}
        for sp, pct in comp.items():
            mw = _safe_mw(sp)
            if mw > 0 and float(pct) > 0:
                flows[sp] = (dry_kg_h * float(pct) / 100.0) / mw
        steam_kg_h = dry_kg_h * float(params.get("steam_ratio") or 0.0)
        if steam_kg_h > 0:
            flows["H2O"] = flows.get("H2O", 0.0) + steam_kg_h / molecular_weight("H2O")
        return flows

    if model_id.startswith("propane_dehydrogenation"):
        c3h8_mass = float(params.get("feed_rate_kg_h") or params.get("initial_propane_kg") or 0.0)
        f_c3h8 = c3h8_mass / molecular_weight("C3H8")
        f_h2 = f_c3h8 * float(params.get("h2_to_propane_ratio") or 0.0)
        return {"C3H8": f_c3h8, "H2": f_h2}

    if model_id.startswith("haber_bosch"):
        inlet = _nh3_inlet_flows(
            float(params.get("feed_rate_kg_h") or 0.0),
            float(params.get("h2_to_n2_ratio") or 3.0),
            float(params.get("inert_mole_pct") or 0.0),
        ) * 3600.0
        return {sp: float(val) for sp, val in zip(NH3_SPECIES, inlet) if val > 0}

    if model_id.startswith("methanol_synthesis"):
        meoh_params = dict(params)
        if "feed_rate_kg_h" not in meoh_params:
            meoh_params["feed_rate_kg_h"] = float(params.get("initial_syngas_kg") or 0.0)
        inlet = _meoh_inlet(meoh_params) * 3600.0
        return {sp: float(val) for sp, val in zip(MEOH_SPECIES, inlet) if val > 0}

    if model_id.startswith("smr_"):
        f_ch4 = float(params.get("feed_rate_kg_h") or 0.0) / molecular_weight("CH4")
        f_h2o = f_ch4 * float(params.get("steam_to_carbon_ratio") or 0.0)
        f_h2 = 0.02 * f_ch4 if model_id in ("smr_kinetics_pfr", "smr_cstr") else 0.0
        out = {"CH4": f_ch4, "H2O": f_h2o}
        if f_h2 > 0:
            out["H2"] = f_h2
        return out

    if model_id.startswith("ethylbenzene_dehydrogenation"):
        f_eb = float(params.get("feed_rate_kg_h") or 0.0) / molecular_weight("C8H10")
        f_h2o = f_eb * float(params.get("steam_to_eb_molar_ratio") or 0.0)
        return {"C8H10": f_eb, "H2O": f_h2o}

    if model_id.startswith("ethyl_acetate"):
        total_mass = float(params.get("initial_charge_kg") or params.get("feed_rate_kg_h") or 0.0)
        m_ratio = float(params.get("ethanol_to_acid_ratio") or 1.0)
        mw_ac, mw_et = molecular_weight("CH3COOH"), molecular_weight("C2H5OH")
        n_ac = total_mass / (mw_ac + m_ratio * mw_et)
        return {"CH3COOH": n_ac, "C2H5OH": n_ac * m_ratio}

    if model_id.startswith("meg_hydration"):
        eo_mass = float(params.get("initial_eo_kg") or params.get("eo_feed_kg_h") or 0.0)
        n_eo = eo_mass / molecular_weight("C2H4O")
        n_w = n_eo * float(params.get("water_to_eo_ratio") or 0.0)
        return {"C2H4O": n_eo, "H2O": n_w}

    return {}


def _reconstruct_outlet_kg_h(result: dict[str, Any], inlet_kmol_h: dict[str, float]) -> dict[str, float]:
    """Reconstruct complete outlet species mass flows (kg/h), restoring excluded H2O."""
    model_id = str(result.get("model_id") or "")
    bal = result.get("balance") or {}
    total_out_kg_h = float(bal.get("outlet_mass_kg_h") or bal.get("wet_outlet_mass_kg_h") or 0.0)

    if model_id in {"naphtha_steam_cracking_pfr", "ethane_steam_cracking_pfr"}:
        rows = result["species"]
        outlet = {str(r["species"]): float(r["mass_flow_kg_h"]) for r in rows if float(r.get("mass_flow_kg_h") or 0.0) > 0}
        return outlet

    outlet = {}
    for row in result.get("products") or []:
        sp = str(row["species"])
        mf = row.get("mass_flow_kg_h")
        if mf is not None:
            outlet[sp] = float(mf)

    # Restore H2O when models exclude dilution/excess steam/water from `products`.
    if "H2O" in inlet_kmol_h and "H2O" not in outlet and total_out_kg_h > 0:
        missing_mass = total_out_kg_h - sum(outlet.values())
        if missing_mass > 1e-6:
            outlet["H2O"] = missing_mass
    return outlet


def _available_target_metrics(result: dict[str, Any]) -> list[dict[str, str]]:
    pm = result.get("primary_metric") or {}
    metrics = result.get("metrics") or {}
    items: list[dict[str, str]] = []
    seen: set[str] = set()
    if pm.get("key") and isinstance(metrics.get(pm["key"]), (int, float)):
        items.append({"key": str(pm["key"]), "label": str(pm.get("label") or pm["key"]), "unit": str(pm.get("unit") or "")})
        seen.add(str(pm["key"]))
    for key, val in metrics.items():
        if key in seen or not isinstance(val, (int, float)) or isinstance(val, bool) or not math.isfinite(val):
            continue
        if key in _METRIC_LABELS_KO:
            lbl, unit = _METRIC_LABELS_KO[key]
            items.append({"key": key, "label": lbl, "unit": unit})
            seen.add(key)
    return items


def enrich_hmb_and_utilities(result: dict[str, Any]) -> dict[str, Any]:
    """Compute full Aspen-style HMB stream table, heat duty, and utility KPIs."""
    model_id = str(result.get("model_id") or "")
    is_batch = _is_batch_result(result)
    mass_unit = "kg/batch" if is_batch else "kg/h"

    inlet_kmol_h = _reconstruct_inlet_kmol_h(result)
    outlet_kg_h = _reconstruct_outlet_kg_h(result, inlet_kmol_h)
    inlet_kg_h = {sp: n * _safe_mw(sp) for sp, n in inlet_kmol_h.items()}

    all_species = sorted(
        set(inlet_kg_h) | set(outlet_kg_h),
        key=lambda sp: max(outlet_kg_h.get(sp, 0.0), inlet_kg_h.get(sp, 0.0)),
        reverse=True,
    )

    total_in_kg = sum(inlet_kg_h.values())
    total_out_kg = sum(outlet_kg_h.values())

    species_mw = {row["species"]: row["molecular_weight"] for row in result.get("species", [])
                  if row.get("molecular_weight")}
    outlet_kmol_h: dict[str, float] = {}
    for sp in all_species:
        mw = species_mw.get(sp) or _safe_mw(sp)
        outlet_kmol_h[sp] = (outlet_kg_h.get(sp, 0.0) / mw) if mw > 0 else 0.0
    total_in_kmol = sum(inlet_kmol_h.values())
    total_out_kmol = sum(outlet_kmol_h.values())

    stream_table = []
    for sp in all_species:
        mw = species_mw.get(sp) or _safe_mw(sp)
        in_kg = inlet_kg_h.get(sp, 0.0)
        out_kg = outlet_kg_h.get(sp, 0.0)
        in_kmol = inlet_kmol_h.get(sp, 0.0)
        out_kmol = outlet_kmol_h.get(sp, 0.0)
        if in_kg < 1e-6 and out_kg < 1e-6:
            continue
        stream_table.append({
            "species": sp,
            "label": _label_for_species(sp),
            "mw_g_mol": round(mw, 3) if mw > 0 else None,
            "inlet_kg_h": in_kg,
            "outlet_kg_h": out_kg,
            "delta_kg_h": out_kg - in_kg,
            "inlet_kmol_h": in_kmol,
            "outlet_kmol_h": out_kmol,
            "outlet_wt_pct": (100.0 * out_kg / total_out_kg) if total_out_kg > 0 else 0.0,
            "outlet_mol_pct": (100.0 * out_kmol / total_out_kmol) if (total_out_kmol > 0 and mw > 0) else None,
        })

    # For naphtha with hundreds of trace radical species, keep top 20 by mass while preserving totals.
    truncated_species_count = 0
    if len(stream_table) > 24:
        truncated_species_count = len(stream_table) - 24
        stream_table = stream_table[:24]

    # Reaction heat duty calculation (exact Cantera vs NIST ΔH_f,298° standard heat estimate)
    metrics = result.get("metrics") or {}
    raw_cantera_kw = metrics.get("enthalpy_change_kw")
    if isinstance(raw_cantera_kw, (int, float)) and not isinstance(raw_cantera_kw, bool) and math.isfinite(raw_cantera_kw):
        heat_duty_kw = float(raw_cantera_kw)
        heat_duty_method = "exact_cantera_enthalpy"
        heat_duty_basis_ko = "Cantera 정밀 부분몰 엔탈피 차 (입구 T_in, P_in → 출구 T_out, P_out 현열+반응열 포함)"
    else:
        hf_map = STANDARD_ENTHALPY_F298_LIQ_KJ_MOL if model_id in _LIQUID_PHASE_MODELS else STANDARD_ENTHALPY_F298_GAS_KJ_MOL
        if all(sp in hf_map for sp in (set(inlet_kmol_h) | set(outlet_kg_h))):
            # (kmol/h) * (kJ/mol) = MJ/h; divide by 3.6 -> kW (for BR, kmol/batch * kJ/mol = MJ/batch)
            dh_mj = sum(
                (outlet_kmol_h.get(sp, 0.0) - inlet_kmol_h.get(sp, 0.0)) * hf_map[sp]
                for sp in set(inlet_kmol_h) | set(outlet_kmol_h)
            )
            heat_duty_kw = dh_mj / 3.6
            heat_duty_method = "nist_delta_hf_298_estimate"
            phase_txt = "액상" if model_id in _LIQUID_PHASE_MODELS else "기상"
            heat_duty_basis_ko = f"NIST 표준 생성엔탈피 ΔH_f,298°({phase_txt}) 기반 등온 반응열 추정 (현열·열손실 제외)"
        else:
            heat_duty_kw = None
            heat_duty_method = "unavailable"
            heat_duty_basis_ko = "해당 화학종의 표준 엔탈피 자료 미등록"

    heat_duty_mj_batch = (heat_duty_kw * 3.6) if (is_batch and heat_duty_kw is not None) else None
    if heat_duty_kw is None:
        regime, regime_ko = "unknown", "미산출"
    elif abs(heat_duty_kw) < 0.05:
        regime, regime_ko = "neutral", "열적 중립"
    elif heat_duty_kw > 0:
        regime, regime_ko = "endothermic", "흡열 (가열 필요)"
    else:
        regime, regime_ko = "exothermic", "발열 (냉각·열회수)"

    # Target product rate, feed intensity, annual capacity, utility intensity, direct CO2 intensity
    prod_sp = "+".join(_target_species(result))
    feed_basis_kg = _get_feed_basis_kg_h(result)
    product_rate_kg = product_mass(result, feed_basis_kg)
    feed_to_product = (feed_basis_kg / product_rate_kg) if (product_rate_kg > 1e-6 and feed_basis_kg > 0) else None
    annual_kt_yr = (product_rate_kg * 8000.0 / 1e6) if (not is_batch and product_rate_kg > 0) else None

    specific_gj_per_t = None
    if heat_duty_kw is not None and product_rate_kg > 1e-6:
        duty_mj_basis = abs(heat_duty_mj_batch) if (is_batch and heat_duty_mj_batch is not None) else abs(heat_duty_kw) * 3.6
        # (MJ / product_kg) == (GJ / metric_ton)
        specific_gj_per_t = duty_mj_basis / product_rate_kg

    # Direct process CO2 emission intensity ONLY when CO2 is net-produced (e.g. SMR / cracking).
    net_co2_kg = outlet_kg_h.get("CO2", 0.0) - inlet_kg_h.get("CO2", 0.0)
    direct_co2_kg_per_t = (net_co2_kg / (product_rate_kg / 1000.0)) if (net_co2_kg > 1e-3 and product_rate_kg > 1e-6) else None

    return {
        "is_batch": is_batch,
        "mass_unit": mass_unit,
        "energy_unit": "MJ/batch" if is_batch else "kW",
        "stream_table": stream_table,
        "truncated_species_count": truncated_species_count,
        "total_inlet_kg_h": total_in_kg,
        "total_outlet_kg_h": total_out_kg,
        "total_inlet_kmol_h": total_in_kmol,
        "total_outlet_kmol_h": total_out_kmol,
        "product_species": prod_sp,
        "product_label": "벤젠 + 톨루엔" if prod_sp == "C6H6+C7H8" else _label_for_species(prod_sp),
        "product_rate_kg_h": product_rate_kg,
        "product_capacity_kt_yr": annual_kt_yr,
        "feed_basis_kg_h": feed_basis_kg,
        "feed_to_product_t_per_t": feed_to_product,
        "heat_duty_kw": None if is_batch else heat_duty_kw,
        "heat_duty_mw": (heat_duty_kw / 1000.0) if (not is_batch and heat_duty_kw is not None) else None,
        "heat_duty_mj_batch": heat_duty_mj_batch,
        "heat_duty_regime": regime,
        "heat_duty_label_ko": regime_ko,
        "heat_duty_method": heat_duty_method,
        "heat_duty_basis_ko": heat_duty_basis_ko,
        "specific_heat_duty_gj_per_t": specific_gj_per_t,
        "direct_co2_kg_per_t_product": direct_co2_kg_per_t,
        "available_target_metrics": _available_target_metrics(result),
    }


def _design_spec_bounds(
    model_id: str,
    params: dict[str, Any],
    variable: str,
    lo: float,
    hi: float,
) -> tuple[float, float]:
    """Intersect the search interval with constraints. Never move a fixed input."""
    if model_id in {"naphtha_steam_cracking_pfr", "ethane_steam_cracking_pfr", "smr_kinetics_pfr"}:
        outlet = "cot_c" if "cot_c" in params else "outlet_temperature_c"
        if variable == outlet:
            lo = max(lo, float(params["inlet_temperature_c"]))
        elif variable == "inlet_temperature_c":
            hi = min(hi, float(params[outlet]))
    if model_id == "naphtha_steam_cracking_pfr":
        if variable == "pressure_bar":
            hi = min(hi, 10.0 - float(params["pressure_drop_bar"]))
        elif variable == "pressure_drop_bar":
            hi = min(hi, 10.0 - float(params["pressure_bar"]))
    gas_fractions = ("h2_mole_pct", "co_mole_pct", "co2_mole_pct")
    if model_id.startswith("methanol_synthesis") and variable in gas_fractions:
        hi = min(hi, 100.0 - sum(float(params[k]) for k in gas_fractions if k != variable))
    if lo > hi:
        raise ValueError("고정 운전 조건을 유지하면서 조작 변수를 탐색할 수 있는 범위가 없습니다.")
    return lo, hi


def _attach_prediction_context(service, result: dict[str, Any]) -> dict[str, Any]:
    """Attach benchmark comparison, continual calibration, and HMB utilities."""
    result["benchmark_comparison"] = evaluate_against_benchmarks(result)
    if service is not None:
        result["learned_estimate"] = platform_estimate(service, result)
    result["hmb_analysis"] = enrich_hmb_and_utilities(result)
    return result


def solve_design_spec(
    *,
    service,
    product_id: str,
    model_id: str | None = None,
    preference: str = "auto",
    reactor_type: str | None = None,
    parameters: dict[str, Any] | None = None,
    composition: Any = None,
    target_metric: str | None = None,
    target_value: float,
    manipulated_variable: str,
    min_bound: float | None = None,
    max_bound: float | None = None,
    tolerance: float = 0.05,
    max_iter: int = 15,
    max_runtime_s: float = 35.0,
) -> dict[str, Any]:
    """Aspen Design Spec / HYSYS ADJUST solver with feasibility envelope diagnostics."""
    library = service.library if service is not None else None
    spec = resolve_product(product_id)
    selected_model_id = model_id or recommend_model(
        spec.id, preference=preference, reactor_type=reactor_type, library=library
    )["recommended"]["model_id"]
    model = get_model(selected_model_id)
    if spec.id not in model.supported_products:
        raise ValueError(f"모델 '{selected_model_id}'은(는) 물질 '{spec.name_ko}'을(를) 지원하지 않습니다.")

    schema = model.schema(product_id=spec.id)
    bounds = schema.get("bounds") or {}
    if manipulated_variable not in bounds:
        raise ValueError(f"조작 변수로 사용할 수 없는 항목입니다: {manipulated_variable}")

    base_params = {**schema["defaults"], **(parameters or {})}
    if (
        selected_model_id == "naphtha_steam_cracking_pfr"
        and manipulated_variable == "residence_time_s"
        and base_params.get("reactor_basis") == "fixed_geometry"
    ):
        raise ValueError("고정 코일 형상 모드에서는 체류시간이 계산 결과입니다. 유량(feed_rate_kg_h)이나 COT(cot_c)를 조작 변수로 선택하세요.")

    if (
        selected_model_id == "naphtha_steam_cracking_pfr"
        and manipulated_variable == "coil_length_m"
        and base_params.get("reactor_basis") == "residence_time"
    ):
        raise ValueError("체류시간 고정 모드에서는 코일 길이가 계산 결과입니다. 체류시간을 조작 변수로 선택하세요.")

    if not math.isfinite(target_value):
        raise ValueError("목표값은 유한한 숫자여야 합니다.")
    if not math.isfinite(tolerance) or tolerance <= 0:
        raise ValueError("허용 오차(tolerance)는 양수여야 합니다.")

    schema_lo = float(bounds[manipulated_variable]["min"])
    schema_hi = float(bounds[manipulated_variable]["max"])
    lo = schema_lo if min_bound is None else float(min_bound)
    hi = schema_hi if max_bound is None else float(max_bound)
    if not (math.isfinite(lo) and math.isfinite(hi)) or lo >= hi:
        raise ValueError(f"탐색 하한({lo:g})은 상한({hi:g})보다 작아야 합니다.")
    if lo < schema_lo or hi > schema_hi:
        raise ValueError(f"{manipulated_variable} 탐색 범위는 허용 한계({schema_lo:g}~{schema_hi:g}) 안이어야 합니다.")

    lo, hi = _design_spec_bounds(selected_model_id, base_params, manipulated_variable, lo, hi)
    field_meta = next((f for f in schema.get("parameter_fields", []) if f["key"] == manipulated_variable), None)
    var_label = field_meta["label"] if field_meta else manipulated_variable
    var_unit = field_meta["unit"] if field_meta else ""

    started = time.monotonic()
    trace: list[dict[str, Any]] = []
    cache: dict[float, dict[str, Any]] = {}
    chosen_metric_key = target_metric
    metric_label = ""
    metric_unit = ""

    def evaluate(x_val: float) -> tuple[float, dict[str, Any]]:
        nonlocal chosen_metric_key, metric_label, metric_unit
        x_key = float(x_val)
        if x_key in cache:
            res = cache[x_key]
        else:
            if time.monotonic() - started > max_runtime_s:
                raise SimulationBudgetExceeded(max_runtime_s, time.monotonic() - started)
            p_try = {**base_params, manipulated_variable: x_key}
            res = predict_model(model, p_try, composition, product_id=spec.id, include_profile=False)
            cache[x_key] = res
        if chosen_metric_key is None:
            pm = res["primary_metric"]
            chosen_metric_key = str(pm["key"])
            metric_label = str(pm.get("label") or chosen_metric_key)
            metric_unit = str(pm.get("unit") or "")
        elif not metric_label:
            avail = {m["key"]: m for m in _available_target_metrics(res)}
            if chosen_metric_key in avail:
                metric_label = avail[chosen_metric_key]["label"]
                metric_unit = avail[chosen_metric_key]["unit"]
            else:
                lbl, unit = _METRIC_LABELS_KO.get(chosen_metric_key, (chosen_metric_key, ""))
                metric_label, metric_unit = lbl, unit

        val = res.get("metrics", {}).get(chosen_metric_key)
        if not isinstance(val, (int, float)) or isinstance(val, bool) or not math.isfinite(val):
            raise ValueError(f"목표 지표 '{chosen_metric_key}'를 모델 '{selected_model_id}'에서 계산할 수 없습니다.")
        y_val = float(val)
        trace.append({
            "step": len(trace) + 1,
            "phase": "scan",
            "x_value": float(x_val),
            "y_value": y_val,
            "residual": y_val - float(target_value),
        })
        return y_val, res

    # Step 1: Upfront feasibility envelope scan (solves Aspen's blind-guess frustration).
    n_scan = 5 if selected_model_id == "naphtha_steam_cracking_pfr" else 7
    scan_xs = np.linspace(lo, hi, n_scan) if lo < hi else [lo]
    scan_points: list[tuple[float, float, dict[str, Any]]] = []
    budget_hit = False
    for xv in scan_xs:
        try:
            yv, res = evaluate(float(xv))
            scan_points.append((float(xv), yv, res))
        except SimulationBudgetExceeded:
            budget_hit = True
            if time.monotonic() - started >= max_runtime_s - 2.0:
                break
            continue
        except ValueError:
            continue

    if not scan_points:
        if budget_hit:
            raise SimulationBudgetExceeded(max_runtime_s, time.monotonic() - started)
        raise ValueError("지정한 탐색 범위에서 유효한 반응기 해를 찾지 못했습니다. 조건 범위를 확인해 주세요.")

    min_pt = min(scan_points, key=lambda pt: pt[1])
    max_pt = max(scan_points, key=lambda pt: pt[1])
    closest_pt = min(scan_points, key=lambda pt: abs(pt[1] - target_value))

    def _find_bracket(points: list[tuple[float, float, dict[str, Any]]]) -> tuple[tuple[float, float], tuple[float, float]] | None:
        ordered = sorted(points, key=lambda pt: pt[0])
        found: tuple[tuple[float, float], tuple[float, float]] | None = None
        best_gap = float("inf")
        for i in range(len(ordered) - 1):
            x1, y1, _ = ordered[i]
            x2, y2, _ = ordered[i + 1]
            r1, r2 = y1 - target_value, y2 - target_value
            if r1 * r2 < 0:
                gap = abs(x2 - x1)
                if gap < best_gap:
                    best_gap = gap
                    found = ((x1, y1), (x2, y2))
        return found

    # If the target lies beyond the coarse scan envelope, refine around the best
    # extremum (golden-section search) to catch interior peaks/valleys on
    # non-monotonic curves (e.g., thermal cracking COT yield maxima).
    bracket = _find_bracket(scan_points) if abs(closest_pt[1] - target_value) > tolerance else None
    if (
        bracket is None
        and abs(closest_pt[1] - target_value) > tolerance
        and not budget_hit
        and len(scan_points) >= 3
        and (target_value > max_pt[1] or target_value < min_pt[1])
    ):
        seeking_max = target_value > max_pt[1]
        ordered_scan = sorted(scan_points, key=lambda pt: pt[0])
        ext_idx = (
            max(range(len(ordered_scan)), key=lambda i: ordered_scan[i][1])
            if seeking_max
            else min(range(len(ordered_scan)), key=lambda i: ordered_scan[i][1])
        )
        a = ordered_scan[max(0, ext_idx - 1)][0]
        b = ordered_scan[min(len(ordered_scan) - 1, ext_idx + 1)][0]
        if b > a:
            inv_phi = (math.sqrt(5.0) - 1.0) / 2.0
            inv_phi2 = (3.0 - math.sqrt(5.0)) / 2.0
            h_span = b - a
            c = a + inv_phi2 * h_span
            d = a + inv_phi * h_span

            def _eval_refine(xv: float) -> float | None:
                nonlocal budget_hit
                try:
                    yv, r_ev = evaluate(float(xv))
                    trace[-1]["phase"] = "peak_refine"
                    scan_points.append((float(xv), yv, r_ev))
                    return yv
                except SimulationBudgetExceeded:
                    budget_hit = True
                    return None
                except ValueError:
                    return None

            yc = _eval_refine(c)
            yd = _eval_refine(d) if not budget_hit else None
            for _ in range(8):
                if budget_hit or yc is None or yd is None:
                    break
                crossed = (
                    (seeking_max and (yc >= target_value - tolerance or yd >= target_value - tolerance))
                    or (not seeking_max and (yc <= target_value + tolerance or yd <= target_value + tolerance))
                )
                if crossed or (b - a) <= max((hi - lo) * 1e-4, 1e-6):
                    break
                better_c = (yc > yd) if seeking_max else (yc < yd)
                if better_c:
                    b, d, yd = d, c, yc
                    h_span = b - a
                    c = a + inv_phi2 * h_span
                    yc = _eval_refine(c)
                else:
                    a, c, yc = c, d, yd
                    h_span = b - a
                    d = a + inv_phi * h_span
                    yd = _eval_refine(d)

            min_pt = min(scan_points, key=lambda pt: pt[1])
            max_pt = max(scan_points, key=lambda pt: pt[1])
            closest_pt = min(scan_points, key=lambda pt: abs(pt[1] - target_value))
            bracket = _find_bracket(scan_points)

    achievable_range = {
        "min_value": min_pt[1],
        "min_at": min_pt[0],
        "max_value": max_pt[1],
        "max_at": max_pt[0],
    }

    # Check if scan already hits target within tolerance
    if abs(closest_pt[1] - target_value) <= tolerance:
        best_x, best_y, best_res = closest_pt
        status = "converged"
        summary_ko = (
            f"탐색 스캔에서 목표 달성: {var_label} = {best_x:.3f} {var_unit}에서 "
            f"{metric_label} = {best_y:.2f} {metric_unit} (오차 {best_y - target_value:+.3f})."
        )
    else:
        if bracket is None:
            best_x, best_y, best_res = closest_pt
            status = "partial" if budget_hit else "unattainable_target"
            if budget_hit:
                summary_ko = f"탐색 시간이 초과되어 목표 달성 여부를 확인하지 못했습니다. 가장 근접한 값은 {best_y:.3f} {metric_unit}입니다."
            elif target_value > max_pt[1]:
                summary_ko = (
                    f"목표 미달(탐색 상한): 고정 조건을 유지한 탐색 구간({lo:g}~{hi:g} {var_unit})에서 확인한 최대 {metric_label}은 "
                    f"{max_pt[1]:.2f} {metric_unit} ({var_label}={max_pt[0]:g})입니다. "
                    f"목표값 {target_value:.2f} {metric_unit}에 도달하는 해를 찾지 못했습니다."
                )
            elif target_value < min_pt[1]:
                summary_ko = (
                    f"목표 미달(탐색 하한): 고정 조건을 유지한 탐색 구간({lo:g}~{hi:g} {var_unit})에서 확인한 최소 {metric_label}은 "
                    f"{min_pt[1]:.2f} {metric_unit} ({var_label}={min_pt[0]:g})입니다. "
                    f"목표값 {target_value:.2f} {metric_unit}에 도달하는 해를 찾지 못했습니다."
                )
            else:
                summary_ko = f"탐색 시간 예산 내에서 목표 구간을 찾지 못했습니다. 가장 근접한 값은 {best_y:.2f} {metric_unit} ({var_label}={best_x:g})입니다."
        else:
            (bx1, _), (bx2, _) = bracket
            xtol = max((hi - lo) * 1e-10, 1e-12)

            def f_root(x_val: float) -> float:
                yv, _ = evaluate(x_val)
                trace[-1]["phase"] = "brentq"
                return yv - float(target_value)

            try:
                sol_x = float(brentq(f_root, bx1, bx2, xtol=xtol, maxiter=max(5, int(max_iter))))
                sol_y, best_res = evaluate(sol_x)
                trace[-1]["phase"] = "solution"
                best_x, best_y = sol_x, sol_y
                status = "converged" if abs(best_y - target_value) <= tolerance else "partial"
                conclusion = "수렴 완료" if status == "converged" else "허용 오차 미충족"
                summary_ko = (
                    f"{conclusion} ({len(trace)}회 평가): {var_label} = {best_x:.3f} {var_unit}에서 "
                    f"{metric_label} = {best_y:.2f} {metric_unit} (목표 {target_value:.2f}, 잔차 {best_y - target_value:+.4f})."
                )
            except (SimulationBudgetExceeded, ValueError, RuntimeError):
                # Return closest evaluated point honestly instead of throwing 500
                best_entry = min(trace, key=lambda t: abs(t["residual"]))
                best_x = best_entry["x_value"]
                best_y, best_res = evaluate(best_x)
                status = "partial"
                summary_ko = (
                    f"부분 수렴: 가장 가까운 해는 {var_label} = {best_x:.3f} {var_unit} "
                    f"({metric_label} = {best_y:.2f} {metric_unit}, 잔차 {best_y - target_value:+.4f})."
                )

    if len((best_res.get("chart_profile") or {}).get("points") or []) <= 1:
        try:
            best_res = predict_model(
                model,
                {**base_params, manipulated_variable: float(best_x)},
                composition,
                product_id=spec.id,
                include_profile=True,
            )
        except SimulationBudgetExceeded:
            pass

    best_res = _attach_prediction_context(service, best_res)
    suggested_val = max_pt[1] if target_value > max_pt[1] else (min_pt[1] if target_value < min_pt[1] else best_y)
    return {
        "status": status,
        "product_id": spec.id,
        "model_id": selected_model_id,
        "reactor_type": best_res.get("reactor_type"),
        "target_metric": chosen_metric_key,
        "target_label": metric_label,
        "target_unit": metric_unit,
        "target_value": float(target_value),
        "manipulated_variable": manipulated_variable,
        "manipulated_label": var_label,
        "manipulated_unit": var_unit,
        "bounds_searched": {"min": lo, "max": hi},
        "solution_value": float(best_x),
        "achieved_value": float(best_y),
        "residual_error": float(best_y - target_value),
        "tolerance": float(tolerance),
        "suggested_target": float(suggested_val),
        "achievable_range": achievable_range,
        "iterations": len(trace),
        "trace": trace,
        "elapsed_s": time.monotonic() - started,
        "prediction": best_res,
        "summary_ko": summary_ko,
    }


def run_case_study_2d(
    *,
    service,
    product_id: str,
    model_id: str | None = None,
    preference: str = "auto",
    reactor_type: str | None = None,
    parameters: dict[str, Any] | None = None,
    composition: Any = None,
    var_x: str,
    values_x: list[float],
    var_y: str,
    values_y: list[float],
    target_metric: str | None = None,
    objective: str = "maximize",
    max_runtime_s: float = 40.0,
) -> dict[str, Any]:
    """Constraint-safe 2D operating-window matrix evaluation with optimal point detection."""
    if var_x == var_y:
        raise ValueError("X축 변수와 Y축 변수는 서로 다른 운전 변수여야 합니다.")
    if objective not in ("maximize", "minimize"):
        raise ValueError("objective는 maximize 또는 minimize여야 합니다.")
    if not (2 <= len(values_x) <= 5 and 2 <= len(values_y) <= 5):
        raise ValueError("2D 케이스 스터디는 X축·Y축 각각 2~5개 값을 지정해야 합니다.")

    library = service.library if service is not None else None
    spec = resolve_product(product_id)
    selected_model_id = model_id or recommend_model(
        spec.id, preference=preference, reactor_type=reactor_type, library=library
    )["recommended"]["model_id"]
    model = get_model(selected_model_id)
    if spec.id not in model.supported_products:
        raise ValueError(f"모델 '{selected_model_id}'은(는) 물질 '{spec.name_ko}'을(를) 지원하지 않습니다.")

    schema = model.schema(product_id=spec.id)
    bounds = schema.get("bounds") or {}
    for vn, vals in ((var_x, values_x), (var_y, values_y)):
        if vn not in bounds:
            raise ValueError(f"케이스 스터디로 사용할 수 없는 변수입니다: {vn}")
        lo, hi = float(bounds[vn]["min"]), float(bounds[vn]["max"])
        for v in vals:
            if not math.isfinite(v) or not lo <= v <= hi:
                raise ValueError(f"{vn} 허용 범위({lo:g}~{hi:g})를 벗어난 값이 있습니다: {v}")

    base_params = {**schema["defaults"], **(parameters or {})}
    if selected_model_id == "naphtha_steam_cracking_pfr":
        basis = base_params.get("reactor_basis", "residence_time")
        for vn in (var_x, var_y):
            if vn == "residence_time_s" and basis == "fixed_geometry":
                raise ValueError("고정 코일 형상 모드에서는 체류시간이 계산 결과입니다. 유량이나 온도를 선택하세요.")
            if vn == "coil_length_m" and basis != "fixed_geometry":
                raise ValueError("체류시간 고정 모드에서는 코일 길이가 계산 결과입니다. 체류시간을 선택하세요.")
    fx_meta = next((f for f in schema.get("parameter_fields", []) if f["key"] == var_x), None)
    fy_meta = next((f for f in schema.get("parameter_fields", []) if f["key"] == var_y), None)

    started = time.monotonic()
    matrix: list[list[dict[str, Any]]] = []
    flat_rows: list[dict[str, Any]] = []
    valid_cells: list[dict[str, Any]] = []
    chosen_metric_key = target_metric
    metric_label = ""
    metric_unit = ""

    for yi, yv in enumerate(values_y):
        row_cells: list[dict[str, Any]] = []
        for xi, xv in enumerate(values_x):
            if time.monotonic() - started >= max_runtime_s:
                cell = {
                    "xi": xi, "yi": yi, "x_value": float(xv), "y_value": float(yv),
                    "value": None, "status": "not_run_time_budget", "message": "계산 시간 예산 초과",
                }
                row_cells.append(cell)
                flat_rows.append(cell)
                continue

            p_cell = {**base_params, var_x: float(xv), var_y: float(yv)}
            try:
                res = predict_model(model, p_cell, composition, product_id=spec.id, include_profile=False)
                if chosen_metric_key is None:
                    pm = res["primary_metric"]
                    chosen_metric_key = str(pm["key"])
                    metric_label = str(pm.get("label") or chosen_metric_key)
                    metric_unit = str(pm.get("unit") or "")
                elif not metric_label:
                    avail = {m["key"]: m for m in _available_target_metrics(res)}
                    if chosen_metric_key in avail:
                        metric_label = avail[chosen_metric_key]["label"]
                        metric_unit = avail[chosen_metric_key]["unit"]
                    else:
                        lbl, unit = _METRIC_LABELS_KO.get(chosen_metric_key, (chosen_metric_key, ""))
                        metric_label, metric_unit = lbl, unit

                val = res.get("metrics", {}).get(chosen_metric_key)
                if not isinstance(val, (int, float)) or isinstance(val, bool) or not math.isfinite(val):
                    raise ValueError(f"지표 '{chosen_metric_key}' 미지원")
                cell = {
                    "xi": xi, "yi": yi, "x_value": float(xv), "y_value": float(yv),
                    "value": float(val),
                    "status": "completed",
                    "parameters": p_cell,
                }
                valid_cells.append(cell)
            except ValueError as exc:
                cell = {
                    "xi": xi, "yi": yi, "x_value": float(xv), "y_value": float(yv),
                    "value": None, "status": "constraint_violation", "message": str(exc),
                }
            except SimulationBudgetExceeded as exc:
                cell = {
                    "xi": xi, "yi": yi, "x_value": float(xv), "y_value": float(yv),
                    "value": None, "status": "solver_time_budget", "message": str(exc),
                }
            row_cells.append(cell)
            flat_rows.append(cell)
        matrix.append(row_cells)

    if valid_cells:
        vals_only = [c["value"] for c in valid_cells]
        opt_cell = max(valid_cells, key=lambda c: c["value"]) if objective == "maximize" else min(valid_cells, key=lambda c: c["value"])
        stats = {
            "min": float(min(vals_only)),
            "max": float(max(vals_only)),
            "mean": float(sum(vals_only) / len(vals_only)),
            "completed_cells": len(valid_cells),
            "total_cells": len(values_x) * len(values_y),
            "invalid_cells": sum(1 for c in flat_rows if c["status"] == "constraint_violation"),
        }
        obj_ko = "최대" if objective == "maximize" else "최소"
        summary_ko = (
            f"2D 운전 창 탐색 완료 ({stats['completed_cells']}/{stats['total_cells']}셀): "
            f"{obj_ko} {metric_label} = {opt_cell['value']:.2f} {metric_unit} "
            f"({var_x}={opt_cell['x_value']:g}, {var_y}={opt_cell['y_value']:g})."
        )
    else:
        opt_cell = None
        stats = {
            "min": None, "max": None, "mean": None,
            "completed_cells": 0, "total_cells": len(values_x) * len(values_y),
            "invalid_cells": sum(1 for c in flat_rows if c["status"] == "constraint_violation"),
        }
        summary_ko = "유효한 격자점을 계산하지 못했습니다. 변수 범위나 제약 조건을 조정해 주세요."

    return {
        "product_id": spec.id,
        "model_id": selected_model_id,
        "reactor_type": getattr(model, "reactor_type", "PFR"),
        "var_x": var_x,
        "var_x_label": fx_meta["label"] if fx_meta else var_x,
        "var_x_unit": fx_meta["unit"] if fx_meta else "",
        "values_x": [float(v) for v in values_x],
        "var_y": var_y,
        "var_y_label": fy_meta["label"] if fy_meta else var_y,
        "var_y_unit": fy_meta["unit"] if fy_meta else "",
        "values_y": [float(v) for v in values_y],
        "target_metric": chosen_metric_key,
        "target_label": metric_label,
        "target_unit": metric_unit,
        "objective": objective,
        "optimal_cell": opt_cell,
        "stats": stats,
        "matrix": matrix,
        "flat_rows": flat_rows,
        "elapsed_s": time.monotonic() - started,
        "summary_ko": summary_ko,
    }


def _element_mass_fractions(model, species_list: list[str]) -> dict[str, np.ndarray]:
    """Element kg per species kg, using the solver's own mechanism for cracking."""
    if model.model_id in {"naphtha_steam_cracking_pfr", "ethane_steam_cracking_pfr"}:
        gas = model._ensure_model().gas if model.model_id == "naphtha_steam_cracking_pfr" else model.gas
        indices = [gas.species_index(sp) for sp in species_list]
        weights = gas.molecular_weights[indices]
        return {
            el: gas.atomic_weight(el) * np.array([gas.n_atoms(i, el) for i in indices]) / weights
            for el in gas.element_names
        }
    elements = sorted({el for sp in species_list for el in SPECIES_FORMULAS[sp]})
    return {
        el: ATOMIC_WEIGHTS[el] * np.array([SPECIES_FORMULAS[sp].get(el, 0) / molecular_weight(sp) for sp in species_list])
        for el in elements
    }


def _solve_steady_recycle_once(
    *,
    species_list: list[str],
    fresh_kg_h: dict[str, float],
    single_in_kg_h: dict[str, float],
    single_out_kg_h: dict[str, float],
    limiting_sp: str,
    product_indices: list[int],
    sep_eff_frac: float,
    purge_frac: float,
    element_fractions: dict[str, np.ndarray],
) -> dict[str, Any]:
    """Solve linear steady-state component mass balance for MIX -> R-101 -> SEP -> TEE."""
    n = len(species_list)
    idx = {sp: i for i, sp in enumerate(species_list)}
    f_fresh = np.array([fresh_kg_h.get(sp, 0.0) for sp in species_list], dtype=float)
    s_in = np.array([single_in_kg_h.get(sp, 0.0) for sp in species_list], dtype=float)
    s_out = np.array([single_out_kg_h.get(sp, 0.0) for sp in species_list], dtype=float)

    lim_i = idx[limiting_sp]
    if s_in[lim_i] <= 1e-12:
        raise ValueError(f"한계 반응물 '{limiting_sp}'의 유입 유량이 0입니다.")

    # Keep the single-pass reaction vector intact, including co-reactants.
    delta = s_out - s_in
    x_sp = -delta[lim_i] / s_in[lim_i]
    if not 0 < x_sp <= 1 or f_fresh[lim_i] <= 0:
        raise ValueError("기준 반응물이 단일 통과에서 소비되지 않아 재순환을 계산할 수 없습니다.")

    # At steady state, escape * outlet = fresh + extent * delta.
    # The reference conversion fixes the requested extent. No consumed species
    # may leave the whole loop at a negative rate, even at very small purges.
    sep_to_product = np.zeros(n, dtype=float)
    sep_to_product[product_indices] = sep_eff_frac
    escape = sep_to_product + (1.0 - sep_to_product) * purge_frac
    requested = f_fresh[lim_i] / (s_in[lim_i] * (escape[lim_i] + (1 - escape[lim_i]) * x_sp))
    consumed = np.flatnonzero(delta < 0)
    limits = f_fresh[consumed] / -delta[consumed]
    binding = int(np.argmin(limits))
    extent = min(requested, limits[binding])
    constraint = species_list[consumed[binding]] if requested > extent * (1 + 1e-12) else None

    fresh_total = float(f_fresh.sum())
    net_exit = f_fresh + extent * delta
    if np.any(net_exit < -1e-12 * fresh_total) or not np.isfinite(net_exit).all():
        raise ValueError("재순환 계산에서 유효하지 않은 성분 유량이 발생했습니다.")
    # Only roundoff at a fully depleted reactant may be negative.
    reactor_out = np.maximum(net_exit, 0.0) / escape
    product_stream = reactor_out * sep_to_product
    overhead = reactor_out * (1.0 - sep_to_product)
    purge_stream = overhead * purge_frac
    recycle_final = overhead * (1.0 - purge_frac)
    inlet = f_fresh + recycle_final

    # Verify one full pass and the external mass and atom balances. Do not
    # normalize away a nonphysical answer or include it in the trade-off curve.
    actual_extent = min(inlet[lim_i] / s_in[lim_i], np.min(inlet[consumed] / -delta[consumed]))
    if not np.allclose(reactor_out, inlet + actual_extent * delta, rtol=1e-10, atol=1e-10 * fresh_total):
        raise ValueError("재순환 유량이 반응기 성분수지와 일치하지 않습니다.")
    exit_flows = product_stream + purge_stream
    bal_err_pct = 100.0 * (float(exit_flows.sum()) - fresh_total) / fresh_total
    if not math.isfinite(bal_err_pct) or abs(bal_err_pct) > 1e-4:
        raise ValueError("재순환 루프 질량수지 오차가 허용 한계를 초과했습니다.")
    element_errors, element_residuals = {}, {}
    for element, coeff in element_fractions.items():
        before, after = float(coeff @ f_fresh), float(coeff @ exit_flows)
        residual = after - before
        # No inlet atoms means no relative element denominator. Report the
        # residual against total feed and limit solver traces to both 1 ppt
        # of feed mass and 10 micrograms/hour, including after recycle.
        error_pct = 100.0 * residual / (before if before > 0 else fresh_total)
        trace_exceeded = before == 0 and abs(residual) > min(1e-8, 1e-12 * fresh_total)
        if not math.isfinite(error_pct) or abs(error_pct) > 1e-4 or trace_exceeded:
            raise ValueError(f"재순환 루프의 {element} 원소수지 오차가 허용 한계를 초과했습니다.")
        element_errors[element] = error_pct
        element_residuals[element] = residual

    # Limiting reactant overall conversion = (fresh_lim - purge_lim - prod_lim) / fresh_lim
    overall_conv_pct = 100.0 * (f_fresh[lim_i] - purge_stream[lim_i] - product_stream[lim_i]) / f_fresh[lim_i]
    recovered_mass = float(product_stream[product_indices].sum())
    single_yield_wt_pct = 100.0 * s_out[product_indices].sum() / float(s_in.sum()) if s_in.sum() > 0 else 0.0
    overall_yield_wt_pct = 100.0 * recovered_mass / fresh_total if fresh_total > 0 else 0.0
    r_f_ratio = float(recycle_final.sum()) / fresh_total if fresh_total > 0 else 0.0

    # Inert accumulation factor (ratio of inert mass fraction in reactor inlet vs fresh feed)
    inert_candidates = [
        sp for sp in ("Ar", "CH4", "N2")
        if sp in idx and sp != limiting_sp and f_fresh[idx[sp]] > 1e-9
        and math.isclose(s_out[idx[sp]], s_in[idx[sp]], rel_tol=1e-8)
    ]
    inert_buildup_factor = None
    inert_species = None
    if inert_candidates:
        sp_in = inert_candidates[0]
        inert_species = sp_in
        y_fresh = f_fresh[idx[sp_in]] / fresh_total
        y_inlet = inlet[idx[sp_in]] / max(float(inlet.sum()), 1e-12)
        inert_buildup_factor = y_inlet / y_fresh if y_fresh > 0 else None

    return {
        "converged": True,
        "iterations": 1,
        "constraining_reactant": constraint,
        "loop_element_errors_pct": element_errors,
        "loop_element_residuals_kg_h": element_residuals,
        "single_pass_conversion_pct": 100.0 * x_sp,
        "overall_conversion_pct": float(overall_conv_pct),
        "single_pass_yield_pct": float(single_yield_wt_pct),
        "overall_yield_pct": float(overall_yield_wt_pct),
        "recycle_to_fresh_ratio": float(r_f_ratio),
        "inert_species": inert_species,
        "inert_buildup_factor": float(inert_buildup_factor) if inert_buildup_factor is not None else None,
        "loop_mass_balance_error_pct": float(bal_err_pct),
        "purge_loss_kg_h": float(purge_stream.sum()),
        "product_recovery_kg_h": recovered_mass,
        "streams": {
            "S-101": f_fresh,
            "S-102": inlet,
            "S-103": reactor_out,
            "S-104": product_stream,
            "S-105": overhead,
            "S-106": purge_stream,
            "S-107": recycle_final,
        },
    }


def solve_recycle_loop(
    *,
    service,
    product_id: str,
    model_id: str | None = None,
    preference: str = "auto",
    reactor_type: str | None = None,
    parameters: dict[str, Any] | None = None,
    composition: Any = None,
    separation_efficiency_pct: float = 98.0,
    purge_fraction_pct: float = 5.0,
) -> dict[str, Any]:
    """Steady-state Recycle + Separator + Purge loop mass balance & trade-off curve."""
    if not (math.isfinite(separation_efficiency_pct) and 50.0 <= separation_efficiency_pct <= 99.9):
        raise ValueError("분리 효율(separation_efficiency_pct)은 50~99.9% 범위여야 합니다.")
    if not (math.isfinite(purge_fraction_pct) and 0.1 <= purge_fraction_pct <= 100.0):
        raise ValueError("퍼지율(purge_fraction_pct)은 0.1~100% 범위여야 합니다.")

    library = service.library if service is not None else None
    spec = resolve_product(product_id)
    selected_model_id = model_id or recommend_model(
        spec.id, preference=preference, reactor_type=reactor_type, library=library
    )["recommended"]["model_id"]
    model = get_model(selected_model_id)
    if spec.id not in model.supported_products:
        raise ValueError(f"모델 '{selected_model_id}'은(는) 물질 '{spec.name_ko}'을(를) 지원하지 않습니다.")

    started = time.monotonic()
    res = predict_model(model, parameters, composition, product_id=spec.id, include_profile=False)
    hmb = enrich_hmb_and_utilities(res)
    inlet_kmol_h = _reconstruct_inlet_kmol_h(res)
    single_in_kg_h = {sp: n * _safe_mw(sp) for sp, n in inlet_kmol_h.items()}
    single_out_kg_h = _reconstruct_outlet_kg_h(res, inlet_kmol_h)
    species_list = sorted(
        set(single_in_kg_h) | set(single_out_kg_h),
        key=lambda sp: max(single_in_kg_h.get(sp, 0.0), single_out_kg_h.get(sp, 0.0)),
        reverse=True,
    )

    targets = _target_species(res)
    for sp in targets:
        if sp not in species_list:
            raise ValueError(f"주 생성물 화학종({sp})을 출구 스트림에서 찾을 수 없습니다.")
    product_indices = [species_list.index(sp) for sp in targets]

    limiting_sp = LIMITING_REACTANT_MAP.get(selected_model_id)
    if not limiting_sp or single_in_kg_h.get(limiting_sp, 0.0) <= single_out_kg_h.get(limiting_sp, 0.0):
        consumed = [
            (sp, single_in_kg_h.get(sp, 0.0) - single_out_kg_h.get(sp, 0.0))
            for sp in species_list
            if single_in_kg_h.get(sp, 0.0) - single_out_kg_h.get(sp, 0.0) > 1e-6
        ]
        if not consumed:
            raise ValueError("반응기 내에서 소비된 한계 반응물을 식별할 수 없어 재순환 루프를 구성할 수 없습니다.")
        limiting_sp = max(consumed, key=lambda pair: pair[1])[0]

    sep_eff = separation_efficiency_pct / 100.0
    purge_f = purge_fraction_pct / 100.0
    element_fractions = _element_mass_fractions(model, species_list)

    def solve_at_purge(purge: float) -> dict[str, Any]:
        return _solve_steady_recycle_once(
            species_list=species_list,
            fresh_kg_h=single_in_kg_h,
            single_in_kg_h=single_in_kg_h,
            single_out_kg_h=single_out_kg_h,
            limiting_sp=limiting_sp,
            product_indices=product_indices,
            sep_eff_frac=sep_eff,
            purge_frac=purge,
            element_fractions=element_fractions,
        )

    solved = solve_at_purge(purge_f)

    # Instant purge trade-off curve (answers "what happens if I drop purge from 10% to 2%?")
    purge_sweep_vals = [1.0, 2.0, 5.0, 10.0, 20.0, 40.0, 100.0]
    purge_curve = []
    for pv in sorted(set(purge_sweep_vals + [purge_fraction_pct])):
        ps = solved if pv == purge_fraction_pct else solve_at_purge(pv / 100.0)
        purge_curve.append({
            "purge_fraction_pct": pv,
            "constraining_reactant": ps["constraining_reactant"],
            "overall_conversion_pct": ps["overall_conversion_pct"],
            "overall_yield_pct": ps["overall_yield_pct"],
            "recycle_to_fresh_ratio": ps["recycle_to_fresh_ratio"],
            "inert_buildup_factor": ps["inert_buildup_factor"],
        })

    def _stream_obj(code: str, name_ko: str, vec: np.ndarray) -> dict[str, Any]:
        tot_kg = float(vec.sum())
        lim_idx = species_list.index(limiting_sp)
        top_comps = [
            {
                "species": sp,
                "label": _label_for_species(sp),
                "mass_kg_h": float(vec[i]),
                "wt_pct": (100.0 * float(vec[i]) / tot_kg) if tot_kg > 0 else 0.0,
            }
            for i, sp in enumerate(species_list)
            if vec[i] > 1e-4
        ][:8]
        return {
            "stream_id": code,
            "name_ko": name_ko,
            "total_mass_kg_h": tot_kg,
            "limiting_kg_h": float(vec[lim_idx]),
            "product_kg_h": float(vec[product_indices].sum()),
            "components": top_comps,
        }

    s = solved["streams"]
    stream_rows = [
        _stream_obj("S-101", "신선 원료 (Fresh Feed)", s["S-101"]),
        _stream_obj("S-102", "반응기 유입 (Fresh+Recycle)", s["S-102"]),
        _stream_obj("S-103", "반응기 출구 (Effluent)", s["S-103"]),
        _stream_obj("S-104", "제품 회수 (Product)", s["S-104"]),
        _stream_obj("S-105", "미반응 분리탑 상부", s["S-105"]),
        _stream_obj("S-106", "퍼지 배출 (Purge)", s["S-106"]),
        _stream_obj("S-107", "재순환 복귀 (Recycle)", s["S-107"]),
    ]

    warnings: list[str] = []
    if hmb["is_batch"]:
        warnings.append("선택한 모델은 회분식(BR) 반응기입니다. 연속 재순환/퍼지 루프는 가정된 연속 운전 기준 질량수지 참고값으로 제공됩니다.")
    if solved["inert_buildup_factor"] is not None and solved["inert_buildup_factor"] >= 3.0:
        warnings.append(
            f"불활성 성분({solved['inert_species']})이 신선 원료 대비 {solved['inert_buildup_factor']:.1f}배 누적됩니다. "
            "퍼지율을 높이거나 원료 순도를 개선하면 압축기 부하(R/F)를 줄일 수 있습니다."
        )
    if solved["recycle_to_fresh_ratio"] >= 8.0:
        warnings.append(
            f"재순환비(R/F)가 {solved['recycle_to_fresh_ratio']:.1f}으로 매우 높습니다. 실제 플랜트에서는 압축기 동력과 반응기 크기 제한을 검토해야 합니다."
        )
    if solved["constraining_reactant"]:
        warnings.append(
            f"{solved['constraining_reactant']} 공급량이 반응량을 제한합니다. "
            "표시된 전환율은 해당 성분을 전량 소비하는 경우의 상한입니다."
        )

    summary_ko = (
        f"재순환 루프 계산 완료 (분리효율 {separation_efficiency_pct:g}%, 퍼지율 {purge_fraction_pct:g}%): "
        f"단일 통과 전환율 {solved['single_pass_conversion_pct']:.1f}% → 총괄 전환율 {solved['overall_conversion_pct']:.1f}% "
        f"(R/F={solved['recycle_to_fresh_ratio']:.2f}, 루프 질량수지 오차 {solved['loop_mass_balance_error_pct']:.2e}%)."
    )

    return {
        "status": "converged",
        "constraining_reactant": solved["constraining_reactant"],
        "loop_element_errors_pct": solved["loop_element_errors_pct"],
        "loop_element_residuals_kg_h": solved["loop_element_residuals_kg_h"],
        "product_id": spec.id,
        "model_id": selected_model_id,
        "reactor_type": res.get("reactor_type"),
        "limiting_reactant": limiting_sp,
        "limiting_label": _label_for_species(limiting_sp),
        "product_species": hmb["product_species"],
        "product_label": hmb["product_label"],
        "separation_efficiency_pct": float(separation_efficiency_pct),
        "purge_fraction_pct": float(purge_fraction_pct),
        "single_pass_conversion_pct": solved["single_pass_conversion_pct"],
        "overall_conversion_pct": solved["overall_conversion_pct"],
        "single_pass_yield_pct": solved["single_pass_yield_pct"],
        "overall_yield_pct": solved["overall_yield_pct"],
        "recycle_to_fresh_ratio": solved["recycle_to_fresh_ratio"],
        "inert_species": solved["inert_species"],
        "inert_buildup_factor": solved["inert_buildup_factor"],
        "purge_loss_kg_h": solved["purge_loss_kg_h"],
        "product_recovery_kg_h": solved["product_recovery_kg_h"],
        "loop_mass_balance_error_pct": solved["loop_mass_balance_error_pct"],
        "iterations": solved["iterations"],
        "streams": stream_rows,
        "purge_curve": purge_curve,
        "warnings": warnings,
        "modeling_note": (
            "단일 통과 전환율과 반응 비율을 바탕으로 모든 반응물의 공급량을 고려해 정상상태 성분수지를 계산합니다. "
            "불활성 누적이나 조성 변화에 따른 반응속도식 재적분 및 기액평형 분리탑(Flash/Distillation) 에너지수지는 포함하지 않습니다."
        ),
        "elapsed_s": time.monotonic() - started,
        "summary_ko": summary_ko,
    }
