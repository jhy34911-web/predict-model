"""CSTR, Batch Reactor (BR), and Liquid-Phase Industrial Chemical Process Models.

Every reactor model solves true reactor design equations:
  - PFR:  dF_i/dW = r_i'(F)  or  dF_i/dV = r_i(C)
  - CSTR: F_{i,0} - F_i + W * r_i'(F_out) = 0  (algebraic steady-state balance)
  - BR:   dN_i/dt = W_cat * r_i'(N(t))  or  dC_i/dt = r_i(C(t))

All models enforce strict numeric validation and verify exact mass and elemental
conservation (< 1e-4% error).
"""
from __future__ import annotations

import math
import time
from typing import Any, Callable

import numpy as np
from scipy.integrate import solve_ivp
from scipy.optimize import brentq, root

from .process_models import (
    ATOMIC_WEIGHTS,
    EBDH_BOUNDS,
    EBDH_DEFAULTS,
    EBDH_SPECIES,
    MEOH_BOUNDS,
    MEOH_DEFAULTS,
    MEOH_SPECIES,
    NH3_SPECIES,
    PDH_BOUNDS,
    PDH_DEFAULTS,
    PDH_SPECIES,
    R_GAS,
    SMR_SPECIES,
    SPECIES_FORMULAS,
    SPECIES_LABELS,
    _TrainStage,
    _build_product_table,
    _check_balance,
    _ebdh_kp_bar,
    _meoh_equilibrium_outlet,
    _meoh_inlet,
    _meoh_keq,
    _nh3_equilibrium_outlet,
    _nh3_fugacity_coeffs,
    _nh3_inlet_flows,
    _nh3_kp_atm,
    _pdh_kp_bar,
    _validate_param_dict,
    molecular_weight,
)

# Register liquid-phase species formulas & Korean labels
SPECIES_FORMULAS.update({
    "CH3COOH": {"C": 2, "H": 4, "O": 2},
    "C2H5OH": {"C": 2, "H": 6, "O": 1},
    "CH3COOC2H5": {"C": 4, "H": 8, "O": 2},
    "C2H4O": {"C": 2, "H": 4, "O": 1},
    "C2H6O2": {"C": 2, "H": 6, "O": 2},
    "C4H10O3": {"C": 4, "H": 10, "O": 3},
})
SPECIES_LABELS.update({
    "CH3COOH": "아세트산 (CH₃COOH)",
    "C2H5OH": "에탄올 (C₂H₅OH)",
    "CH3COOC2H5": "초산에틸 (CH₃COOC₂H₅)",
    "C2H4O": "에틸렌 옥사이드 (EO)",
    "C2H6O2": "모노에틸렌 글리콜 (MEG)",
    "C4H10O3": "디에틸렌 글리콜 (DEG)",
})


def _solve_cstr_steady_state(
    inlet: np.ndarray,
    scale: float,
    rate_fn: Callable[[np.ndarray], np.ndarray],
) -> tuple[np.ndarray, float]:
    """Solve CSTR algebraic balance: F_in - F_out + scale * r(F_out) = 0.

    Uses physical pseudo-transient BDF integration to approach the unique positive
    steady state, followed by Newton-Powell (hybr) polishing to machine accuracy.
    Returns (F_out, max_relative_residual).
    """
    if scale <= 0:
        return inlet.copy(), 0.0

    def transient_rhs(_, f):
        pos = np.maximum(f, 0.0)
        return inlet - pos + scale * rate_fn(pos)

    sol = solve_ivp(transient_rhs, (0.0, 25.0), inlet, method="BDF", rtol=1e-8, atol=1e-13)
    guess = np.maximum(sol.y[:, -1], 0.0) if sol.success else inlet.copy()

    def residual(f):
        pos = np.maximum(f, 0.0)
        return inlet - pos + scale * rate_fn(pos)

    polished = root(residual, guess, method="hybr", tol=1e-12)
    cand = np.maximum(polished.x, 0.0) if polished.success else guess
    res_norm = float(np.max(np.abs(residual(cand)))) / max(float(inlet.sum()), 1e-18)
    if res_norm > 1e-5:
        # Extend transient relaxation if stiff
        sol2 = solve_ivp(transient_rhs, (0.0, 200.0), cand, method="BDF", rtol=1e-9, atol=1e-14)
        cand = np.maximum(sol2.y[:, -1], 0.0)
        res_norm = float(np.max(np.abs(residual(cand)))) / max(float(inlet.sum()), 1e-18)
    return cand, res_norm


# ---------------------------------------------------------------------------
# 1. Propane Dehydrogenation (PDH) — CSTR (Fluidized Bed) & BR (Batch Autoclave)
# ---------------------------------------------------------------------------

def _pdh_rate_fn(temp_k: float, pres: float) -> Callable[[np.ndarray], np.ndarray]:
    kp1 = _pdh_kp_bar(temp_k)
    k1 = 3.2e4 * math.exp(-132000.0 / (R_GAS * temp_k))
    k_ads = 1.4e-2 * math.exp(38000.0 / (R_GAS * temp_k))
    k2 = 1.2e5 * math.exp(-202000.0 / (R_GAS * temp_k))
    k3 = 2.8e3 * math.exp(-172000.0 / (R_GAS * temp_k))

    def rate(f: np.ndarray) -> np.ndarray:
        pos = np.maximum(f, 0.0)
        ft = max(float(pos.sum()), 1e-18)
        p_c3h8, p_c3h6, p_h2 = pres * pos[0] / ft, pres * pos[1] / ft, pres * pos[2] / ft
        r1 = k1 * (p_c3h8 - p_c3h6 * p_h2 / kp1) / (1.0 + k_ads * p_c3h6)
        r2 = k2 * p_c3h8
        r3 = k3 * p_c3h6 * math.sqrt(max(p_h2, 0.0))
        return np.array([-r1 - r2, r1 - r3, r1 - r3, r2 + r3, r2 + r3], dtype=float)

    return rate


class PropaneDehydrogenationCSTRModel:
    model_id = "propane_dehydrogenation_cstr"
    reactor_type = "CSTR"
    name = "프로판 탈수소화(PDH) 유동층/완전혼합 CSTR (Pt-Sn/Al₂O₃)"
    short_name = "PDH 유동층 CSTR"
    category = "catalytic_kinetics"
    supported_products = ("propylene",)
    solver_summary = "CSTR 대수 정상상태 해법 (F₀ − F + W·r(F) = 0)"
    reference = "Lobera et al. (2008), Ind. Eng. Chem. Res. 47, 9314 — Fluidized-Bed PDH CSTR 근사"
    equation_summary = "F_i,0 − F_i + W_cat · r_i(F_out) = 0  (C₃H₈ ⇌ C₃H₆ + H₂ 및 부반응)"
    supports_composition = False

    def schema(self, product_id: str = "propylene") -> dict[str, Any]:
        return {
            "model_id": self.model_id,
            "reactor_type": self.reactor_type,
            "name": self.name,
            "short_name": self.short_name,
            "category": self.category,
            "supported_products": list(self.supported_products),
            "solver_summary": self.solver_summary,
            "reference": self.reference,
            "equation_summary": self.equation_summary,
            "supports_composition": False,
            "defaults": dict(PDH_DEFAULTS),
            "default_composition": {},
            "bounds": {k: {"min": v[0], "max": v[1]} for k, v in PDH_BOUNDS.items()},
            "feed_components": [],
            "parameter_fields": [
                {"key": "temperature_c", "label": "유동층 온도", "unit": "°C", "type": "number"},
                {"key": "pressure_bar", "label": "반응 압력", "unit": "bar(a)", "type": "number"},
                {"key": "h2_to_propane_ratio", "label": "H₂ / 프로판 몰비", "unit": "mol/mol", "type": "number"},
                {"key": "whsv_per_h", "label": "공간속도 (WHSV)", "unit": "h⁻¹", "type": "number"},
                {"key": "feed_rate_kg_h", "label": "프로판 공급 유량", "unit": "kg/h", "type": "number"},
            ],
            "limitations": [
                "유동층 촉매층을 등온 완전혼합 CSTR(F₀ − F + W·r = 0)로 모델링합니다.",
                "기포상/에멀전상 물질전달 저항과 촉매 순환 재생 속도는 포함하지 않으며, 동일 촉매량 기준 PFR 대비 역혼합 효과를 정량 비교할 수 있습니다.",
            ],
        }

    def predict(
        self,
        parameters=None,
        composition=None,
        *,
        product_id: str = "propylene",
        _stage: _TrainStage | None = None,
        include_profile: bool = True,
    ) -> dict[str, Any]:
        stage = _stage or _TrainStage()
        p = _validate_param_dict(parameters, PDH_DEFAULTS, PDH_BOUNDS)
        started = time.monotonic()
        temp_k = p["temperature_c"] + 273.15
        mw_c3h8, mw_c3h6 = molecular_weight("C3H8"), molecular_weight("C3H6")
        f_c3h8_0 = (p["feed_rate_kg_h"] / 3600.0) / mw_c3h8
        inlet = np.array([f_c3h8_0, 0.0, f_c3h8_0 * p["h2_to_propane_ratio"], 0.0, 0.0], dtype=float)
        w_cat = p["feed_rate_kg_h"] / p["whsv_per_h"]
        rate_fn = _pdh_rate_fn(temp_k, p["pressure_bar"])

        stage_inlet, w_cat = stage.segment(inlet, w_cat)
        outlet, res_norm = _solve_cstr_steady_state(stage_inlet, w_cat, rate_fn)
        stage.outlet = outlet
        balance = _check_balance(PDH_SPECIES, inlet, outlet)
        dry_feed_kg_s = p["feed_rate_kg_h"] / 3600.0
        conv = 100.0 * (f_c3h8_0 - outlet[0]) / f_c3h8_0
        reacted = max(f_c3h8_0 - outlet[0], 1e-18)
        sel = 100.0 * outlet[1] / reacted if f_c3h8_0 > outlet[0] else 0.0
        prop_y = 100.0 * outlet[1] * mw_c3h6 / dry_feed_kg_s
        eth_y = 100.0 * outlet[3] * molecular_weight("C2H4") / dry_feed_kg_s

        kp1 = _pdh_kp_bar(temp_k)
        a_h2 = p["h2_to_propane_ratio"]
        eq_conv = 100.0 * brentq(lambda x: p["pressure_bar"] * x * (a_h2 + x) / ((1.0 - x) * (1.0 + a_h2 + x)) - kp1, 1e-9, 1.0 - 1e-9)

        # Space-time curve (catalyst weight ratio W/W_design from 0 to 200%)
        ratios = np.linspace(0.05, 2.0, 21)
        points = [{"x": 0.0, "propylene_yield_pct": 0.0, "propane_conversion_pct": 0.0}]
        for r in (() if (_stage or not include_profile) else ratios):
            out_r, _ = _solve_cstr_steady_state(inlet, w_cat * float(r), rate_fn)
            points.append({
                "x": float(r * 100.0),
                "propylene_yield_pct": float(100.0 * out_r[1] * mw_c3h6 / dry_feed_kg_s),
                "propane_conversion_pct": float(100.0 * (f_c3h8_0 - out_r[0]) / f_c3h8_0),
            })

        metrics = {
            "propylene_yield_pct": float(prop_y),
            "propane_conversion_pct": float(conv),
            "propylene_selectivity_pct": float(min(100.0, sel)),
            "equilibrium_conversion_pct": float(eq_conv),
            "ethylene_yield_pct": float(eth_y),
            "catalyst_mass_kg": float(w_cat),
        }
        return {
            "status": "completed",
            "reactor_type": self.reactor_type,
            "model_id": self.model_id,
            "model_name": self.name,
            "product_id": product_id,
            "parameters": p,
            "composition": {"C3H8": 100.0},
            "metrics": metrics,
            "primary_metric": {"key": "propylene_yield_pct", "label": "프로필렌 (C₃H₆) CSTR 수율", "value": metrics["propylene_yield_pct"], "unit": "wt%", "basis": "유입 프로판 질량 기준"},
            "kpis": [
                {"title": "프로필렌 · C₃H₆ (CSTR)", "value": metrics["propylene_yield_pct"], "unit": "wt%", "sub": "완전혼합 정상상태", "key": "propylene_yield_pct"},
                {"title": "프로판 전환율", "value": metrics["propane_conversion_pct"], "unit": "%", "sub": f"열역학 평형 한계 {eq_conv:.1f}%", "key": "propane_conversion_pct"},
                {"title": "프로필렌 선택도", "value": metrics["propylene_selectivity_pct"], "unit": "%", "sub": "전환 프로판 대비 몰비", "key": "propylene_selectivity_pct"},
                {"title": "에틸렌 부생", "value": metrics["ethylene_yield_pct"], "unit": "wt%", "sub": "크래킹 부생", "key": "ethylene_yield_pct"},
            ],
            "products": _build_product_table(PDH_SPECIES, outlet, dry_feed_kg_s),
            "chart_profile": {
                "title": "CSTR 촉매량(체류시간) 대비 프로필렌 수율 곡선",
                "x_label": "설계 촉매량 대비 비율 (%)",
                "y_label": "wt% / %",
                "series": [
                    {"key": "propylene_yield_pct", "label": "프로필렌 수율 (wt%)", "color": "#214e38"},
                    {"key": "propane_conversion_pct", "label": "프로판 전환율 (%)", "color": "#a9bc74"},
                ],
                "points": points,
            },
            "balance": balance,
            "solver": {"method": "CSTR Algebraic Steady-State (BDF + Hybr)", "completed": True, "runtime_s": time.monotonic() - started, "residual": res_norm},
            "equations": self.equation_summary,
            "reference": self.reference,
            "limitations": self.schema()["limitations"],
            "warnings": [],
            "plant_validated": False,
        }


PDH_BR_DEFAULTS = {
    "temperature_c": 610.0,
    "pressure_bar": 1.2,
    "h2_to_propane_ratio": 0.4,
    "catalyst_to_feed_ratio": 0.25,
    "batch_time_min": 20.0,
    "initial_propane_kg": 100.0,
}
PDH_BR_BOUNDS = {
    "temperature_c": (500.0, 680.0),
    "pressure_bar": (0.3, 5.0),
    "h2_to_propane_ratio": (0.0, 2.0),
    "catalyst_to_feed_ratio": (0.02, 2.0),
    "batch_time_min": (1.0, 180.0),
    "initial_propane_kg": (1.0, 50000.0),
}


class PropaneDehydrogenationBRModel:
    model_id = "propane_dehydrogenation_br"
    reactor_type = "BR"
    name = "프로판 탈수소화(PDH) 회분식 오토클레이브 BR (Pt-Sn/Al₂O₃)"
    short_name = "PDH 회분식 BR"
    category = "catalytic_kinetics"
    supported_products = ("propylene",)
    solver_summary = "SciPy BDF 회분식 ODE 적분 (dN/dt = W_cat · r(N))"
    reference = "Lobera et al. (2008) / Bhasin et al. (2001) Pt-Sn/Al₂O₃ 회분식 촉매 스크리닝 모델"
    equation_summary = "dN_i/dt = W_cat · r_i(N(t)),  t ∈ [0, t_batch]"
    supports_composition = False

    def schema(self, product_id: str = "propylene") -> dict[str, Any]:
        return {
            "model_id": self.model_id,
            "reactor_type": self.reactor_type,
            "name": self.name,
            "short_name": self.short_name,
            "category": self.category,
            "supported_products": list(self.supported_products),
            "solver_summary": self.solver_summary,
            "reference": self.reference,
            "equation_summary": self.equation_summary,
            "supports_composition": False,
            "defaults": dict(PDH_BR_DEFAULTS),
            "default_composition": {},
            "bounds": {k: {"min": v[0], "max": v[1]} for k, v in PDH_BR_BOUNDS.items()},
            "feed_components": [],
            "parameter_fields": [
                {"key": "temperature_c", "label": "반응 온도", "unit": "°C", "type": "number"},
                {"key": "pressure_bar", "label": "운전 압력 (정압 유지)", "unit": "bar(a)", "type": "number"},
                {"key": "h2_to_propane_ratio", "label": "초기 H₂ / 프로판 몰비", "unit": "mol/mol", "type": "number"},
                {"key": "catalyst_to_feed_ratio", "label": "촉매 / 초기 프로판 질량비", "unit": "kg/kg", "type": "number"},
                {"key": "batch_time_min", "label": "회분 반응 시간", "unit": "min", "type": "number"},
                {"key": "initial_propane_kg", "label": "초기 프로판 투입량", "unit": "kg", "type": "number"},
            ],
            "limitations": [
                "정온·정압 회분식 촉매 오토클레이브(dN/dt = W_cat · r)로 실험실·파일럿 촉매 스크리닝 거동을 계산합니다.",
                "장시간 회분 운전 시 촉매 코킹 비활성화는 반영하지 않습니다.",
            ],
        }

    def predict(self, parameters=None, composition=None, *, product_id: str = "propylene", _stage: _TrainStage | None = None) -> dict[str, Any]:
        stage = _stage or _TrainStage()
        p = _validate_param_dict(parameters, PDH_BR_DEFAULTS, PDH_BR_BOUNDS)
        started = time.monotonic()
        temp_k = p["temperature_c"] + 273.15
        mw_c3h8, mw_c3h6 = molecular_weight("C3H8"), molecular_weight("C3H6")
        n_c3h8_0 = p["initial_propane_kg"] / mw_c3h8  # kmol
        n_init = np.array([n_c3h8_0, 0.0, n_c3h8_0 * p["h2_to_propane_ratio"], 0.0, 0.0], dtype=float)
        w_cat = p["initial_propane_kg"] * p["catalyst_to_feed_ratio"]
        stage_inlet, t_end_s = stage.segment(n_init, p["batch_time_min"] * 60.0)
        rate_fn = _pdh_rate_fn(temp_k, p["pressure_bar"])

        sol = solve_ivp(lambda _, n: w_cat * rate_fn(n), (0.0, t_end_s), stage_inlet, method="BDF", rtol=1e-8, atol=1e-13, dense_output=True)
        if not sol.success or not np.isfinite(sol.y).all():
            raise ValueError("PDH 회분식(BR) 적분에 실패했습니다.")

        n_final = np.maximum(sol.y[:, -1], 0.0)
        stage.outlet = n_final
        # Convert batch kmol to kmol/s over 3600s nominal basis for shared balance helper
        balance = _check_balance(PDH_SPECIES, n_init / 3600.0, n_final / 3600.0)
        conv = 100.0 * (n_c3h8_0 - n_final[0]) / n_c3h8_0
        reacted = max(n_c3h8_0 - n_final[0], 1e-18)
        sel = 100.0 * n_final[1] / reacted if n_c3h8_0 > n_final[0] else 0.0
        prop_y = 100.0 * (n_final[1] * mw_c3h6) / p["initial_propane_kg"]
        eth_y = 100.0 * (n_final[3] * molecular_weight("C2H4")) / p["initial_propane_kg"]

        t_grid = np.linspace(0.0, t_end_s, 61)
        sampled = sol.sol(t_grid)
        points = []
        for idx, t_s in enumerate(t_grid):
            nt = np.maximum(sampled[:, idx], 0.0)
            points.append({
                "x": float(t_s / 60.0),
                "propylene_yield_pct": float(100.0 * nt[1] * mw_c3h6 / p["initial_propane_kg"]),
                "propane_conversion_pct": float(100.0 * (n_c3h8_0 - nt[0]) / n_c3h8_0),
            })

        metrics = {
            "propylene_yield_pct": float(prop_y),
            "propane_conversion_pct": float(conv),
            "propylene_selectivity_pct": float(min(100.0, sel)),
            "ethylene_yield_pct": float(eth_y),
            "batch_time_min": float(p["batch_time_min"]),
        }
        return {
            "status": "completed",
            "reactor_type": self.reactor_type,
            "model_id": self.model_id,
            "model_name": self.name,
            "product_id": product_id,
            "parameters": p,
            "composition": {"C3H8": 100.0},
            "metrics": metrics,
            "primary_metric": {"key": "propylene_yield_pct", "label": "프로필렌 (C₃H₆) 회분식 수율", "value": metrics["propylene_yield_pct"], "unit": "wt%", "basis": "초기 프로판 투입 질량 기준"},
            "kpis": [
                {"title": "프로필렌 · C₃H₆ (BR)", "value": metrics["propylene_yield_pct"], "unit": "wt%", "sub": f"{p['batch_time_min']:g}분 회분 종료", "key": "propylene_yield_pct"},
                {"title": "프로판 전환율", "value": metrics["propane_conversion_pct"], "unit": "%", "sub": "회분 최종 전환율", "key": "propane_conversion_pct"},
                {"title": "프로필렌 선택도", "value": metrics["propylene_selectivity_pct"], "unit": "%", "sub": "전환 프로판 대비 몰비", "key": "propylene_selectivity_pct"},
                {"title": "에틸렌 부생", "value": metrics["ethylene_yield_pct"], "unit": "wt%", "sub": "열분해·수소화분해 부생", "key": "ethylene_yield_pct"},
            ],
            "products": _build_product_table(PDH_SPECIES, n_final / 3600.0, p["initial_propane_kg"] / 3600.0),
            "chart_profile": {
                "title": "회분 반응 시간에 따른 프로필렌 수율 · 전환율",
                "x_label": "회분 시간 (min)",
                "y_label": "wt% / %",
                "series": [
                    {"key": "propylene_yield_pct", "label": "프로필렌 수율 (wt%)", "color": "#214e38"},
                    {"key": "propane_conversion_pct", "label": "프로판 전환율 (%)", "color": "#a9bc74"},
                ],
                "points": points,
            },
            "balance": balance,
            "solver": {"method": "SciPy BDF (Batch Reactor ODE)", "completed": True, "runtime_s": time.monotonic() - started, "nfev": int(sol.nfev)},
            "equations": self.equation_summary,
            "reference": self.reference,
            "limitations": self.schema()["limitations"],
            "warnings": [],
            "plant_validated": False,
        }


# ---------------------------------------------------------------------------
# 2. Haber-Bosch Ammonia CSTR (Gradientless Berty Backmixed Reactor)
# ---------------------------------------------------------------------------

NH3_CSTR_DEFAULTS = {
    "temperature_c": 440.0,
    "pressure_bar": 150.0,
    "h2_to_n2_ratio": 3.0,
    "inert_mole_pct": 2.0,
    "ghsv_per_h": 12000.0,
    "feed_rate_kg_h": 1000.0,
}
NH3_CSTR_BOUNDS = {
    "temperature_c": (340.0, 540.0),
    "pressure_bar": (50.0, 350.0),
    "h2_to_n2_ratio": (1.5, 4.5),
    "inert_mole_pct": (0.0, 20.0),
    "ghsv_per_h": (2000.0, 40000.0),
    "feed_rate_kg_h": (10.0, 100000.0),
}


class HaberBoschCSTRModel:
    model_id = "haber_bosch_cstr"
    reactor_type = "CSTR"
    name = "암모니아 합성 완전혼합 Berty CSTR (Temkin-Pyzhev)"
    short_name = "암모니아 Berty CSTR"
    category = "catalytic_kinetics"
    supported_products = ("ammonia",)
    solver_summary = "CSTR 대수 정상상태 해법 (Dyson-Simon 속도식)"
    reference = "Dyson & Simon (1968) / Nielsen (1995) — 무구배(Berty) 완전혼합 CSTR 촉매 평가"
    equation_summary = "F_i,0 − F_i + V_cat · r_i(F_out) = 0  (N₂ + 3 H₂ ⇌ 2 NH₃)"
    supports_composition = False

    def schema(self, product_id: str = "ammonia") -> dict[str, Any]:
        return {
            "model_id": self.model_id,
            "reactor_type": self.reactor_type,
            "name": self.name,
            "short_name": self.short_name,
            "category": self.category,
            "supported_products": list(self.supported_products),
            "solver_summary": self.solver_summary,
            "reference": self.reference,
            "equation_summary": self.equation_summary,
            "supports_composition": False,
            "defaults": dict(NH3_CSTR_DEFAULTS),
            "default_composition": {},
            "bounds": {k: {"min": v[0], "max": v[1]} for k, v in NH3_CSTR_BOUNDS.items()},
            "feed_components": [],
            "parameter_fields": [
                {"key": "temperature_c", "label": "반응기 온도", "unit": "°C", "type": "number"},
                {"key": "pressure_bar", "label": "합성 압력", "unit": "bar(a)", "type": "number"},
                {"key": "h2_to_n2_ratio", "label": "H₂ / N₂ 몰비", "unit": "mol/mol", "type": "number"},
                {"key": "inert_mole_pct", "label": "불활성 가스(Ar) 함량", "unit": "mol%", "type": "number"},
                {"key": "ghsv_per_h", "label": "공간속도 (GHSV)", "unit": "h⁻¹", "type": "number"},
                {"key": "feed_rate_kg_h", "label": "합성가스 공급 유량", "unit": "kg/h", "type": "number"},
            ],
            "limitations": [
                "실험실 무구배(Berty) 재순환 CSTR 또는 완전혼합 촉매층을 가정합니다.",
                "생성물 NH₃의 강한 억제 효과로 인해 동일 공간속도에서 고정층 PFR보다 수율이 낮아지며, 상용 암모니아 생산에는 고정층 PFR이 표준입니다.",
            ],
        }

    def predict(
        self,
        parameters=None,
        composition=None,
        *,
        product_id: str = "ammonia",
        _stage: _TrainStage | None = None,
        include_profile: bool = True,
    ) -> dict[str, Any]:
        stage = _stage or _TrainStage()
        p = _validate_param_dict(parameters, NH3_CSTR_DEFAULTS, NH3_CSTR_BOUNDS)
        started = time.monotonic()
        inlet = _nh3_inlet_flows(p["feed_rate_kg_h"], p["h2_to_n2_ratio"], p["inert_mole_pct"])
        pres_atm = p["pressure_bar"] / 1.01325
        temp_k = p["temperature_c"] + 273.15
        vol_stp_m3_h = float(inlet.sum()) * 3600.0 * 22.414
        bed_vol = vol_stp_m3_h / p["ghsv_per_h"]
        kp = _nh3_kp_atm(temp_k)
        phi_n2, phi_h2, phi_nh3 = _nh3_fugacity_coeffs(temp_k, pres_atm)
        k2 = 8.849e14 * math.exp(-40765.0 / (1.9872 * temp_k)) / 3600.0
        eta = 0.65

        def rate_fn(f: np.ndarray) -> np.ndarray:
            pos = np.maximum(f, 0.0)
            tot = max(float(pos.sum()), 1e-18)
            a_n2 = phi_n2 * pres_atm * pos[0] / tot
            a_h2 = max(1e-9, phi_h2 * pres_atm * pos[1] / tot)
            a_nh3 = max(0.02, phi_nh3 * pres_atm * pos[2] / tot)
            r_nh3 = eta * 2.0 * k2 * (
                (kp ** 2) * a_n2 * math.sqrt((a_h2 ** 3) / (a_nh3 ** 2))
                - math.sqrt((a_nh3 ** 2) / (a_h2 ** 3))
            )
            return np.array([-0.5 * r_nh3, -1.5 * r_nh3, r_nh3, 0.0], dtype=float)

        stage_inlet, bed_vol = stage.segment(inlet, bed_vol)
        outlet, res_norm = _solve_cstr_steady_state(stage_inlet, bed_vol, rate_fn)
        stage.outlet = outlet
        balance = _check_balance(NH3_SPECIES, inlet, outlet)
        feed_kg_s = p["feed_rate_kg_h"] / 3600.0
        nh3_y = 100.0 * outlet[2] * molecular_weight("NH3") / feed_kg_s
        n2_conv = 100.0 * (inlet[0] - outlet[0]) / inlet[0]
        nh3_mol = 100.0 * outlet[2] / float(outlet.sum())
        eq_out = _nh3_equilibrium_outlet(inlet, temp_k, p["pressure_bar"])
        eq_y = 100.0 * eq_out[2] * molecular_weight("NH3") / feed_kg_s

        points = [{"x": 0.0, "ammonia_yield_pct": 0.0, "ammonia_mole_pct": 0.0}]
        for r in (() if (_stage or not include_profile) else np.linspace(0.1, 2.0, 20)):
            out_r, _ = _solve_cstr_steady_state(inlet, bed_vol * float(r), rate_fn)
            points.append({
                "x": float(r * 100.0),
                "ammonia_yield_pct": float(100.0 * out_r[2] * molecular_weight("NH3") / feed_kg_s),
                "ammonia_mole_pct": float(100.0 * out_r[2] / float(out_r.sum())),
            })

        metrics = {
            "ammonia_yield_pct": float(nh3_y),
            "n2_conversion_pct": float(n2_conv),
            "ammonia_mole_pct": float(nh3_mol),
            "equilibrium_ammonia_yield_pct": float(eq_y),
        }
        return {
            "status": "completed",
            "reactor_type": self.reactor_type,
            "model_id": self.model_id,
            "model_name": self.name,
            "product_id": product_id,
            "parameters": p,
            "composition": {},
            "metrics": metrics,
            "primary_metric": {"key": "ammonia_yield_pct", "label": "암모니아 (NH₃) CSTR 수율", "value": metrics["ammonia_yield_pct"], "unit": "wt%", "basis": "유입 합성가스 질량 기준"},
            "kpis": [
                {"title": "암모니아 · NH₃ (CSTR)", "value": metrics["ammonia_yield_pct"], "unit": "wt%", "sub": "완전혼합 정상상태", "key": "ammonia_yield_pct"},
                {"title": "출구 NH₃ 몰분율", "value": metrics["ammonia_mole_pct"], "unit": "mol%", "sub": "출구 가스 조성", "key": "ammonia_mole_pct"},
                {"title": "질소(N₂) 전환율", "value": metrics["n2_conversion_pct"], "unit": "%", "sub": "CSTR 단일 통과", "key": "n2_conversion_pct"},
                {"title": "열역학 평형 상한", "value": metrics["equilibrium_ammonia_yield_pct"], "unit": "wt%", "sub": f"{p['temperature_c']:g}°C 평형 한계", "key": "equilibrium_ammonia_yield_pct"},
            ],
            "products": _build_product_table(NH3_SPECIES, outlet, feed_kg_s),
            "chart_profile": {
                "title": "CSTR 촉매 부피(체류시간) 대비 암모니아 수율",
                "x_label": "설계 촉매 부피 대비 비율 (%)",
                "y_label": "wt% / mol%",
                "series": [
                    {"key": "ammonia_yield_pct", "label": "암모니아 질량 수율 (wt%)", "color": "#214e38"},
                    {"key": "ammonia_mole_pct", "label": "암모니아 몰분율 (mol%)", "color": "#a9bc74"},
                ],
                "points": points,
            },
            "balance": balance,
            "solver": {"method": "CSTR Algebraic Steady-State (Temkin-Pyzhev)", "completed": True, "runtime_s": time.monotonic() - started, "residual": res_norm},
            "equations": self.equation_summary,
            "reference": self.reference,
            "limitations": self.schema()["limitations"],
            "warnings": [],
            "plant_validated": False,
        }


# ---------------------------------------------------------------------------
# 3. Methanol Synthesis — Slurry CSTR (LPMEOH™) & Batch Autoclave (BR)
# ---------------------------------------------------------------------------

def _meoh_rate_fn(temp_k: float, pres: float) -> Callable[[np.ndarray], np.ndarray]:
    k1_star, k_rwgs = _meoh_keq(temp_k)
    k_meoh = 1.07 * math.exp(36696.0 / (R_GAS * temp_k)) * 1e-3
    k_wgs = 1.22e10 * math.exp(-94765.0 / (R_GAS * temp_k)) * 1e-3
    k_ratio = 3453.38
    sqrt_k_h2 = 0.499 * math.exp(17197.0 / (R_GAS * temp_k))
    k_h2o = 6.62e-11 * math.exp(124119.0 / (R_GAS * temp_k))

    def rate(f: np.ndarray) -> np.ndarray:
        pos = np.maximum(f, 0.0)
        tot = max(float(pos.sum()), 1e-18)
        p_co2, p_co, p_h2, p_meoh, p_h2o = (pres * pos[i] / tot for i in range(5))
        p_h2_safe = max(p_h2, 1e-9)
        denom = 1.0 + k_ratio * (p_h2o / p_h2_safe) + sqrt_k_h2 * math.sqrt(p_h2_safe) + k_h2o * p_h2o
        r1 = k_meoh * p_co2 * p_h2 * (1.0 - (p_h2o * p_meoh) / (max(p_h2_safe ** 3 * p_co2, 1e-18) * k1_star)) / (denom ** 3)
        r2 = k_wgs * p_co2 * (1.0 - (p_h2o * p_co) / (max(p_h2_safe * p_co2, 1e-18) * k_rwgs)) / denom
        return np.array([-r1 - r2, r2, -3.0 * r1 - r2, r1, r1 + r2, 0.0], dtype=float)

    return rate


class MethanolSlurryCSTRModel:
    model_id = "methanol_synthesis_cstr"
    reactor_type = "CSTR"
    name = "메탄올 액상 슬러리 기포탑 CSTR (LPMEOH™ · Cu/ZnO/Al₂O₃)"
    short_name = "메탄올 슬러리 CSTR (LPMEOH)"
    category = "catalytic_kinetics"
    supported_products = ("methanol",)
    solver_summary = "CSTR 대수 정상상태 해법 (Bussche-Froment LHHW)"
    reference = "Air Products / U.S. DOE LaPorte LPMEOH™ (1996) · Vanden Bussche & Froment (1996)"
    equation_summary = "F_i,0 − F_i + W_cat · r_i(F_out) = 0  (CO₂ + 3 H₂ ⇌ CH₃OH + H₂O, RWGS)"
    supports_composition = False

    def schema(self, product_id: str = "methanol") -> dict[str, Any]:
        return {
            "model_id": self.model_id,
            "reactor_type": self.reactor_type,
            "name": self.name,
            "short_name": self.short_name,
            "category": self.category,
            "supported_products": list(self.supported_products),
            "solver_summary": self.solver_summary,
            "reference": self.reference,
            "equation_summary": self.equation_summary,
            "supports_composition": False,
            "defaults": {**MEOH_DEFAULTS, "pressure_bar": 52.0},
            "default_composition": {},
            "bounds": {k: {"min": v[0], "max": v[1]} for k, v in MEOH_BOUNDS.items()},
            "feed_components": [],
            "parameter_fields": [
                {"key": "temperature_c", "label": "슬러리 온도", "unit": "°C", "type": "number"},
                {"key": "pressure_bar", "label": "합성 압력", "unit": "bar(a)", "type": "number"},
                {"key": "h2_mole_pct", "label": "유입 H₂ 몰분율", "unit": "mol%", "type": "number"},
                {"key": "co_mole_pct", "label": "유입 CO 몰분율", "unit": "mol%", "type": "number"},
                {"key": "co2_mole_pct", "label": "유입 CO₂ 몰분율", "unit": "mol%", "type": "number"},
                {"key": "whsv_per_h", "label": "공간속도 (WHSV)", "unit": "h⁻¹", "type": "number"},
                {"key": "feed_rate_kg_h", "label": "합성가스 공급 유량", "unit": "kg/h", "type": "number"},
            ],
            "limitations": [
                "상용 LPMEOH™ 액상 슬러리 기포탑을 등온 완전혼합 CSTR(기액 평형 저항 무시)로 근사합니다.",
                "고발열 CO-리치 합성가스(석탄·바이오매스 가스화) 처리 시 등온 제어가 우수한 대신, 역혼합으로 인해 동일 촉매량 기준 PFR보다 단일 통과 전환율이 낮습니다.",
            ],
        }

    def predict(
        self,
        parameters=None,
        composition=None,
        *,
        product_id: str = "methanol",
        _stage: _TrainStage | None = None,
        include_profile: bool = True,
    ) -> dict[str, Any]:
        stage = _stage or _TrainStage()
        p = _validate_param_dict(parameters, {**MEOH_DEFAULTS, "pressure_bar": 52.0}, MEOH_BOUNDS)
        started = time.monotonic()
        inlet = _meoh_inlet(p)
        temp_k = p["temperature_c"] + 273.15
        w_cat = p["feed_rate_kg_h"] / p["whsv_per_h"]
        rate_fn = _meoh_rate_fn(temp_k, p["pressure_bar"])

        stage_inlet, w_cat = stage.segment(inlet, w_cat)
        outlet, res_norm = _solve_cstr_steady_state(stage_inlet, w_cat, rate_fn)
        stage.outlet = outlet
        balance = _check_balance(MEOH_SPECIES, inlet, outlet)
        feed_kg_s = p["feed_rate_kg_h"] / 3600.0
        mw_meoh = molecular_weight("CH3OH")
        meoh_y = 100.0 * outlet[3] * mw_meoh / feed_kg_s
        cox_in = inlet[0] + inlet[1]
        cox_conv = 100.0 * (cox_in - (outlet[0] + outlet[1])) / cox_in if cox_in > 0 else 0.0
        meoh_mol = 100.0 * outlet[3] / float(outlet.sum())
        eq_out = _meoh_equilibrium_outlet(inlet, temp_k, p["pressure_bar"])
        eq_y = 100.0 * eq_out[3] * mw_meoh / feed_kg_s

        points = [{"x": 0.0, "methanol_yield_pct": 0.0, "cox_conversion_pct": 0.0}]
        for r in (() if (_stage or not include_profile) else np.linspace(0.1, 2.0, 20)):
            out_r, _ = _solve_cstr_steady_state(inlet, w_cat * float(r), rate_fn)
            points.append({
                "x": float(r * 100.0),
                "methanol_yield_pct": float(100.0 * out_r[3] * mw_meoh / feed_kg_s),
                "cox_conversion_pct": float(100.0 * (cox_in - (out_r[0] + out_r[1])) / cox_in) if cox_in > 0 else 0.0,
            })

        metrics = {
            "methanol_yield_pct": float(meoh_y),
            "cox_conversion_pct": float(cox_conv),
            "methanol_mole_pct": float(meoh_mol),
            "equilibrium_methanol_yield_pct": float(eq_y),
        }
        return {
            "status": "completed",
            "reactor_type": self.reactor_type,
            "model_id": self.model_id,
            "model_name": self.name,
            "product_id": product_id,
            "parameters": p,
            "composition": {},
            "metrics": metrics,
            "primary_metric": {"key": "methanol_yield_pct", "label": "메탄올 (CH₃OH) 슬러리 CSTR 수율", "value": metrics["methanol_yield_pct"], "unit": "wt%", "basis": "유입 합성가스 질량 기준"},
            "kpis": [
                {"title": "메탄올 · CH₃OH (CSTR)", "value": metrics["methanol_yield_pct"], "unit": "wt%", "sub": "슬러리 완전혼합 정상상태", "key": "methanol_yield_pct"},
                {"title": "CO+CO₂ 전환율", "value": metrics["cox_conversion_pct"], "unit": "%", "sub": "단일 통과 전환율", "key": "cox_conversion_pct"},
                {"title": "출구 CH₃OH 몰분율", "value": metrics["methanol_mole_pct"], "unit": "mol%", "sub": "출구 가스 조성", "key": "methanol_mole_pct"},
                {"title": "열역학 평형 상한", "value": metrics["equilibrium_methanol_yield_pct"], "unit": "wt%", "sub": f"{p['temperature_c']:g}°C 평형 한계", "key": "equilibrium_methanol_yield_pct"},
            ],
            "products": _build_product_table(MEOH_SPECIES, outlet, feed_kg_s),
            "chart_profile": {
                "title": "슬러리 CSTR 촉매량 대비 메탄올 수율 · 전환율",
                "x_label": "설계 촉매량 대비 비율 (%)",
                "y_label": "wt% / %",
                "series": [
                    {"key": "methanol_yield_pct", "label": "메탄올 수율 (wt%)", "color": "#214e38"},
                    {"key": "cox_conversion_pct", "label": "CO+CO₂ 전환율 (%)", "color": "#a9bc74"},
                ],
                "points": points,
            },
            "balance": balance,
            "solver": {"method": "CSTR Algebraic Steady-State (LPMEOH LHHW)", "completed": True, "runtime_s": time.monotonic() - started, "residual": res_norm},
            "equations": self.equation_summary,
            "reference": self.reference,
            "limitations": self.schema()["limitations"],
            "warnings": [],
            "plant_validated": False,
        }


MEOH_BR_DEFAULTS = {
    "temperature_c": 250.0,
    "pressure_bar": 50.0,
    "h2_mole_pct": 72.0,
    "co_mole_pct": 12.0,
    "co2_mole_pct": 6.0,
    "catalyst_to_feed_ratio": 0.15,
    "batch_time_min": 30.0,
    "initial_syngas_kg": 100.0,
}
MEOH_BR_BOUNDS = {
    "temperature_c": (180.0, 320.0),
    "pressure_bar": (20.0, 120.0),
    "h2_mole_pct": (30.0, 90.0),
    "co_mole_pct": (0.0, 40.0),
    "co2_mole_pct": (1.0, 40.0),
    "catalyst_to_feed_ratio": (0.01, 2.0),
    "batch_time_min": (1.0, 240.0),
    "initial_syngas_kg": (1.0, 50000.0),
}


class MethanolBatchReactorModel:
    model_id = "methanol_synthesis_br"
    reactor_type = "BR"
    name = "메탄올 합성 회분식 오토클레이브 BR (Cu/ZnO/Al₂O₃)"
    short_name = "메탄올 회분식 BR"
    category = "catalytic_kinetics"
    supported_products = ("methanol",)
    solver_summary = "SciPy BDF 회분식 ODE 적분 (dN/dt = W_cat · r(N))"
    reference = "Vanden Bussche & Froment (1996) — 실험실 고압 회분 오토클레이브 적용"
    equation_summary = "dN_i/dt = W_cat · r_i(N(t)),  t ∈ [0, t_batch]"
    supports_composition = False

    def schema(self, product_id: str = "methanol") -> dict[str, Any]:
        return {
            "model_id": self.model_id,
            "reactor_type": self.reactor_type,
            "name": self.name,
            "short_name": self.short_name,
            "category": self.category,
            "supported_products": list(self.supported_products),
            "solver_summary": self.solver_summary,
            "reference": self.reference,
            "equation_summary": self.equation_summary,
            "supports_composition": False,
            "defaults": dict(MEOH_BR_DEFAULTS),
            "default_composition": {},
            "bounds": {k: {"min": v[0], "max": v[1]} for k, v in MEOH_BR_BOUNDS.items()},
            "feed_components": [],
            "parameter_fields": [
                {"key": "temperature_c", "label": "반응 온도", "unit": "°C", "type": "number"},
                {"key": "pressure_bar", "label": "운전 압력 (정압 유지)", "unit": "bar(a)", "type": "number"},
                {"key": "h2_mole_pct", "label": "초기 H₂ 몰분율", "unit": "mol%", "type": "number"},
                {"key": "co_mole_pct", "label": "초기 CO 몰분율", "unit": "mol%", "type": "number"},
                {"key": "co2_mole_pct", "label": "초기 CO₂ 몰분율", "unit": "mol%", "type": "number"},
                {"key": "catalyst_to_feed_ratio", "label": "촉매 / 초기 가스 질량비", "unit": "kg/kg", "type": "number"},
                {"key": "batch_time_min", "label": "회분 반응 시간", "unit": "min", "type": "number"},
                {"key": "initial_syngas_kg", "label": "초기 합성가스 투입량", "unit": "kg", "type": "number"},
            ],
            "limitations": [
                "정온·정압 조건의 실험실 회분식 오토클레이브 촉매 활성 평가용 모델입니다.",
            ],
        }

    def predict(self, parameters=None, composition=None, *, product_id: str = "methanol", _stage: _TrainStage | None = None) -> dict[str, Any]:
        stage = _stage or _TrainStage()
        p = _validate_param_dict(parameters, MEOH_BR_DEFAULTS, MEOH_BR_BOUNDS)
        started = time.monotonic()
        inlet_rate = _meoh_inlet({**p, "feed_rate_kg_h": p["initial_syngas_kg"]})
        n_init = inlet_rate * 3600.0  # kmol
        w_cat = p["initial_syngas_kg"] * p["catalyst_to_feed_ratio"]
        stage_inlet, t_end_s = stage.segment(n_init, p["batch_time_min"] * 60.0)
        rate_fn = _meoh_rate_fn(p["temperature_c"] + 273.15, p["pressure_bar"])

        sol = solve_ivp(lambda _, n: w_cat * rate_fn(n), (0.0, t_end_s), stage_inlet, method="BDF", rtol=1e-7, atol=1e-13, dense_output=True)
        if not sol.success or not np.isfinite(sol.y).all():
            raise ValueError("메탄올 회분식(BR) 적분에 실패했습니다.")

        n_final = np.maximum(sol.y[:, -1], 0.0)
        stage.outlet = n_final
        balance = _check_balance(MEOH_SPECIES, n_init / 3600.0, n_final / 3600.0)
        mw_meoh = molecular_weight("CH3OH")
        meoh_y = 100.0 * n_final[3] * mw_meoh / p["initial_syngas_kg"]
        cox_in = n_init[0] + n_init[1]
        cox_conv = 100.0 * (cox_in - (n_final[0] + n_final[1])) / cox_in if cox_in > 0 else 0.0
        meoh_mol = 100.0 * n_final[3] / float(n_final.sum())

        t_grid = np.linspace(0.0, t_end_s, 61)
        sampled = sol.sol(t_grid)
        points = []
        for idx, t_s in enumerate(t_grid):
            nt = np.maximum(sampled[:, idx], 0.0)
            points.append({
                "x": float(t_s / 60.0),
                "methanol_yield_pct": float(100.0 * nt[3] * mw_meoh / p["initial_syngas_kg"]),
                "cox_conversion_pct": float(100.0 * (cox_in - (nt[0] + nt[1])) / cox_in) if cox_in > 0 else 0.0,
            })

        metrics = {
            "methanol_yield_pct": float(meoh_y),
            "cox_conversion_pct": float(cox_conv),
            "methanol_mole_pct": float(meoh_mol),
            "batch_time_min": float(p["batch_time_min"]),
        }
        return {
            "status": "completed",
            "reactor_type": self.reactor_type,
            "model_id": self.model_id,
            "model_name": self.name,
            "product_id": product_id,
            "parameters": p,
            "composition": {},
            "metrics": metrics,
            "primary_metric": {"key": "methanol_yield_pct", "label": "메탄올 (CH₃OH) 회분식 수율", "value": metrics["methanol_yield_pct"], "unit": "wt%", "basis": "초기 합성가스 투입 질량 기준"},
            "kpis": [
                {"title": "메탄올 · CH₃OH (BR)", "value": metrics["methanol_yield_pct"], "unit": "wt%", "sub": f"{p['batch_time_min']:g}분 회분 종료", "key": "methanol_yield_pct"},
                {"title": "CO+CO₂ 전환율", "value": metrics["cox_conversion_pct"], "unit": "%", "sub": "회분 최종 전환율", "key": "cox_conversion_pct"},
                {"title": "최종 CH₃OH 몰분율", "value": metrics["methanol_mole_pct"], "unit": "mol%", "sub": "회분 종료 조성", "key": "methanol_mole_pct"},
                {"title": "회분 반응 시간", "value": p["batch_time_min"], "unit": "min", "sub": f"촉매비 {p['catalyst_to_feed_ratio']:g} kg/kg", "key": "batch_time_min"},
            ],
            "products": _build_product_table(MEOH_SPECIES, n_final / 3600.0, p["initial_syngas_kg"] / 3600.0),
            "chart_profile": {
                "title": "회분 반응 시간에 따른 메탄올 수율 · COx 전환율",
                "x_label": "회분 시간 (min)",
                "y_label": "wt% / %",
                "series": [
                    {"key": "methanol_yield_pct", "label": "메탄올 수율 (wt%)", "color": "#214e38"},
                    {"key": "cox_conversion_pct", "label": "CO+CO₂ 전환율 (%)", "color": "#a9bc74"},
                ],
                "points": points,
            },
            "balance": balance,
            "solver": {"method": "SciPy BDF (Batch Reactor ODE)", "completed": True, "runtime_s": time.monotonic() - started, "nfev": int(sol.nfev)},
            "equations": self.equation_summary,
            "reference": self.reference,
            "limitations": self.schema()["limitations"],
            "warnings": [],
            "plant_validated": False,
        }


# ---------------------------------------------------------------------------
# 4. SMR CSTR & Ethylbenzene Dehydrogenation CSTR
# ---------------------------------------------------------------------------

SMR_CSTR_DEFAULTS = {
    "temperature_c": 820.0,
    "pressure_bar": 20.0,
    "steam_to_carbon_ratio": 3.0,
    "whsv_per_h": 2.0,
    "feed_rate_kg_h": 1000.0,
}
SMR_CSTR_BOUNDS = {
    "temperature_c": (600.0, 1000.0),
    "pressure_bar": (1.0, 45.0),
    "steam_to_carbon_ratio": (1.5, 6.0),
    "whsv_per_h": (0.2, 15.0),
    "feed_rate_kg_h": (10.0, 100000.0),
}


class SMRCSTRModel:
    model_id = "smr_cstr"
    reactor_type = "CSTR"
    name = "스팀 메탄 개질(SMR) 유동층/완전혼합 CSTR (Xu-Froment)"
    short_name = "SMR 유동층 CSTR"
    category = "catalytic_kinetics"
    supported_products = ("hydrogen",)
    solver_summary = "CSTR 대수 정상상태 해법 (Xu-Froment 3반응 LHHW)"
    reference = "Xu & Froment (1989) — 유동층/완전혼합 개질기 CSTR 해석"
    equation_summary = "F_i,0 − F_i + W_cat · r_i(F_out) = 0  (SMR + WGS 3반응)"
    supports_composition = False

    def schema(self, product_id: str = "hydrogen") -> dict[str, Any]:
        return {
            "model_id": self.model_id,
            "reactor_type": self.reactor_type,
            "name": self.name,
            "short_name": self.short_name,
            "category": self.category,
            "supported_products": list(self.supported_products),
            "solver_summary": self.solver_summary,
            "reference": self.reference,
            "equation_summary": self.equation_summary,
            "supports_composition": False,
            "defaults": dict(SMR_CSTR_DEFAULTS),
            "default_composition": {},
            "bounds": {k: {"min": v[0], "max": v[1]} for k, v in SMR_CSTR_BOUNDS.items()},
            "feed_components": [],
            "parameter_fields": [
                {"key": "temperature_c", "label": "유동층 개질 온도", "unit": "°C", "type": "number"},
                {"key": "pressure_bar", "label": "개질 압력", "unit": "bar(a)", "type": "number"},
                {"key": "steam_to_carbon_ratio", "label": "스팀 / 메탄 몰비 (S/C)", "unit": "mol/mol", "type": "number"},
                {"key": "whsv_per_h", "label": "메탄 기준 공간속도 (WHSV)", "unit": "h⁻¹", "type": "number"},
                {"key": "feed_rate_kg_h", "label": "메탄 공급 유량", "unit": "kg/h", "type": "number"},
            ],
            "limitations": [
                "유동층 개질기를 등온 완전혼합 CSTR로 모델링하며, 기포-에멀전 물질전달 제한은 포함하지 않습니다.",
            ],
        }

    def predict(
        self,
        parameters=None,
        composition=None,
        *,
        product_id: str = "hydrogen",
        _stage: _TrainStage | None = None,
        include_profile: bool = True,
    ) -> dict[str, Any]:
        stage = _stage or _TrainStage()
        p = _validate_param_dict(parameters, SMR_CSTR_DEFAULTS, SMR_CSTR_BOUNDS)
        started = time.monotonic()
        mw_ch4, mw_h2 = molecular_weight("CH4"), molecular_weight("H2")
        f_ch4_0 = (p["feed_rate_kg_h"] / 3600.0) / mw_ch4
        f_h2_0 = 0.02 * f_ch4_0
        inlet = np.array([f_ch4_0, f_ch4_0 * p["steam_to_carbon_ratio"], 0.0, 0.0, f_h2_0], dtype=float)
        w_cat = p["feed_rate_kg_h"] / p["whsv_per_h"]
        t_k, pres, eta = p["temperature_c"] + 273.15, p["pressure_bar"], 0.10

        k1 = 4.225e15 * math.exp(-240100.0 / (R_GAS * t_k)) / 3600.0
        k2 = 1.955e6 * math.exp(-67130.0 / (R_GAS * t_k)) / 3600.0
        k3 = 1.020e15 * math.exp(-243900.0 / (R_GAS * t_k)) / 3600.0
        k_co = 8.23e-5 * math.exp(70650.0 / (R_GAS * t_k))
        k_h2 = 6.12e-9 * math.exp(82900.0 / (R_GAS * t_k))
        k_ch4 = 6.65e-4 * math.exp(38280.0 / (R_GAS * t_k))
        k_h2o = 1.77e5 * math.exp(-88680.0 / (R_GAS * t_k))
        ke1 = math.exp(-26830.0 / t_k + 30.114)
        ke2 = math.exp(4400.0 / t_k - 4.036)
        ke3 = ke1 * ke2

        def rate_fn(f: np.ndarray) -> np.ndarray:
            pos = np.maximum(f, 0.0)
            tot = max(float(pos.sum()), 1e-18)
            p_ch4, p_h2o, p_co, p_co2, p_h2 = (pres * pos[i] / tot for i in range(5))
            p_h2_s = max(p_h2, 1e-6)
            den = 1.0 + k_co * p_co + k_h2 * p_h2_s + k_ch4 * p_ch4 + k_h2o * p_h2o / p_h2_s
            r1 = eta * (k1 / (p_h2_s ** 2.5)) * (p_ch4 * p_h2o - (p_h2_s ** 3) * p_co / ke1) / (den ** 2)
            r2 = eta * (k2 / p_h2_s) * (p_co * p_h2o - p_h2_s * p_co2 / ke2) / (den ** 2)
            r3 = eta * (k3 / (p_h2_s ** 3.5)) * (p_ch4 * (p_h2o ** 2) - (p_h2_s ** 4) * p_co2 / ke3) / (den ** 2)
            return np.array([-r1 - r3, -r1 - r2 - 2.0 * r3, r1 - r2, r2 + r3, 3.0 * r1 + r2 + 4.0 * r3], dtype=float)

        stage_inlet, w_cat = stage.segment(inlet, w_cat)
        outlet, res_norm = _solve_cstr_steady_state(stage_inlet, w_cat, rate_fn)
        stage.outlet = outlet
        balance = _check_balance(SMR_SPECIES, inlet, outlet)
        feed_ch4_kg_s = p["feed_rate_kg_h"] / 3600.0
        net_h2 = max(0.0, outlet[4] - f_h2_0)
        h2_y = 100.0 * net_h2 * mw_h2 / feed_ch4_kg_s
        ch4_conv = 100.0 * (f_ch4_0 - outlet[0]) / f_ch4_0
        dry_tot = outlet[0] + outlet[2] + outlet[3] + outlet[4]
        h2_dry = 100.0 * outlet[4] / dry_tot if dry_tot > 0 else 0.0
        h2_co = outlet[4] / outlet[2] if outlet[2] > 1e-12 else 0.0

        points = [{"x": 0.0, "hydrogen_yield_pct": 0.0, "methane_conversion_pct": 0.0}]
        for r in (() if (_stage or not include_profile) else np.linspace(0.1, 2.0, 20)):
            out_r, _ = _solve_cstr_steady_state(inlet, w_cat * float(r), rate_fn)
            points.append({
                "x": float(r * 100.0),
                "hydrogen_yield_pct": float(100.0 * max(0.0, out_r[4] - f_h2_0) * mw_h2 / feed_ch4_kg_s),
                "methane_conversion_pct": float(100.0 * (f_ch4_0 - out_r[0]) / f_ch4_0),
            })

        metrics = {
            "hydrogen_yield_pct": float(h2_y),
            "methane_conversion_pct": float(ch4_conv),
            "h2_dry_mole_pct": float(h2_dry),
            "syngas_h2_co_ratio": float(h2_co),
        }
        return {
            "status": "completed",
            "reactor_type": self.reactor_type,
            "model_id": self.model_id,
            "model_name": self.name,
            "product_id": product_id,
            "parameters": p,
            "composition": {},
            "metrics": metrics,
            "primary_metric": {"key": "hydrogen_yield_pct", "label": "수소 (H₂) CSTR 수율", "value": metrics["hydrogen_yield_pct"], "unit": "wt%", "basis": "유입 메탄 질량 기준"},
            "kpis": [
                {"title": "수소 · H₂ (CSTR)", "value": metrics["hydrogen_yield_pct"], "unit": "wt%", "sub": "완전혼합 정상상태", "key": "hydrogen_yield_pct"},
                {"title": "메탄 전환율", "value": metrics["methane_conversion_pct"], "unit": "%", "sub": "CH₄ 몰 전환율", "key": "methane_conversion_pct"},
                {"title": "건조 가스 H₂ 농도", "value": metrics["h2_dry_mole_pct"], "unit": "mol%", "sub": "수분 제거 기준", "key": "h2_dry_mole_pct"},
                {"title": "합성가스 H₂ / CO 비", "value": metrics["syngas_h2_co_ratio"], "unit": "", "sub": "출구 몰비", "key": "syngas_h2_co_ratio"},
            ],
            "products": _build_product_table(SMR_SPECIES, outlet, feed_ch4_kg_s, exclude_species={"H2O"}),
            "chart_profile": {
                "title": "SMR CSTR 촉매량 대비 수소 수율 · 전환율",
                "x_label": "설계 촉매량 대비 비율 (%)",
                "y_label": "wt% / %",
                "series": [
                    {"key": "hydrogen_yield_pct", "label": "수소 수율 (wt% of CH₄)", "color": "#214e38"},
                    {"key": "methane_conversion_pct", "label": "메탄 전환율 (%)", "color": "#a9bc74"},
                ],
                "points": points,
            },
            "balance": balance,
            "solver": {"method": "CSTR Algebraic Steady-State (Xu-Froment)", "completed": True, "runtime_s": time.monotonic() - started, "residual": res_norm},
            "equations": self.equation_summary,
            "reference": self.reference,
            "limitations": self.schema()["limitations"],
            "warnings": [],
            "plant_validated": False,
        }


class EthylbenzeneDehydrogenationCSTRModel:
    model_id = "ethylbenzene_dehydrogenation_cstr"
    reactor_type = "CSTR"
    name = "에틸벤젠 탈수소화 유동층 CSTR (Fe₂O₃-K₂O)"
    short_name = "에틸벤젠 탈수소화 CSTR"
    category = "catalytic_kinetics"
    supported_products = ("styrene", "btx")
    solver_summary = "CSTR 대수 정상상태 해법 (Sheel-Crowe / Lee 3반응)"
    reference = "Sheel & Crowe (1969) / Elnashaie et al. (1993) — 유동층 완전혼합 CSTR 비교"
    equation_summary = "F_i,0 − F_i + W_cat · r_i(F_out) = 0  (EB ⇌ SM + H₂ 및 벤젠/톨루엔 부반응)"
    supports_composition = False

    def schema(self, product_id: str = "styrene") -> dict[str, Any]:
        return {
            "model_id": self.model_id,
            "reactor_type": self.reactor_type,
            "name": self.name,
            "short_name": self.short_name,
            "category": self.category,
            "supported_products": list(self.supported_products),
            "solver_summary": self.solver_summary,
            "reference": self.reference,
            "equation_summary": self.equation_summary,
            "supports_composition": False,
            "defaults": dict(EBDH_DEFAULTS),
            "default_composition": {},
            "bounds": {k: {"min": v[0], "max": v[1]} for k, v in EBDH_BOUNDS.items()},
            "feed_components": [],
            "parameter_fields": [
                {"key": "temperature_c", "label": "유동층 온도", "unit": "°C", "type": "number"},
                {"key": "pressure_bar", "label": "반응 압력", "unit": "bar(a)", "type": "number"},
                {"key": "steam_to_eb_molar_ratio", "label": "스팀 / 에틸벤젠 몰비", "unit": "mol/mol", "type": "number"},
                {"key": "whsv_per_h", "label": "공간속도 (WHSV)", "unit": "h⁻¹", "type": "number"},
                {"key": "feed_rate_kg_h", "label": "에틸벤젠 공급 유량", "unit": "kg/h", "type": "number"},
            ],
            "limitations": [
                "유동층 에틸벤젠 탈수소화 반응기를 등온 완전혼합 CSTR로 모델링합니다.",
                "동일 촉매량에서 역혼합으로 인해 고정층 PFR보다 에틸벤젠 전환율이 낮아지는 거동을 보여줍니다.",
            ],
        }

    def predict(
        self,
        parameters=None,
        composition=None,
        *,
        product_id: str = "styrene",
        _stage: _TrainStage | None = None,
        include_profile: bool = True,
    ) -> dict[str, Any]:
        stage = _stage or _TrainStage()
        p = _validate_param_dict(parameters, EBDH_DEFAULTS, EBDH_BOUNDS)
        started = time.monotonic()
        temp_k, pres = p["temperature_c"] + 273.15, p["pressure_bar"]
        mw_eb, mw_sm = molecular_weight("C8H10"), molecular_weight("C8H8")
        mw_bz, mw_tol = molecular_weight("C6H6"), molecular_weight("C7H8")
        f_eb_0 = (p["feed_rate_kg_h"] / 3600.0) / mw_eb
        inlet = np.array([f_eb_0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, f_eb_0 * p["steam_to_eb_molar_ratio"]], dtype=float)
        w_cat = p["feed_rate_kg_h"] / p["whsv_per_h"]

        kp1 = _ebdh_kp_bar(temp_k)
        k1 = math.exp(-0.08539 - 10925.0 / temp_k)
        k2 = math.exp(13.2392 - 25000.0 / temp_k)
        k3 = math.exp(0.2961 - 11000.0 / temp_k)

        def rate_fn(f: np.ndarray) -> np.ndarray:
            pos = np.maximum(f, 0.0)
            tot = max(float(pos.sum()), 1e-18)
            p_eb, p_sm, p_h2 = pres * pos[0] / tot, pres * pos[1] / tot, pres * pos[2] / tot
            r1 = k1 * (p_eb - p_sm * p_h2 / kp1)
            r2 = k2 * p_eb
            r3 = k3 * p_eb * p_h2
            return np.array([-r1 - r2 - r3, r1, r1 - r3, r2, r2, r3, r3, 0.0], dtype=float)

        stage_inlet, w_cat = stage.segment(inlet, w_cat)
        outlet, res_norm = _solve_cstr_steady_state(stage_inlet, w_cat, rate_fn)
        stage.outlet = outlet
        balance = _check_balance(EBDH_SPECIES, inlet, outlet)
        dry_feed_kg_s = p["feed_rate_kg_h"] / 3600.0
        eb_conv = 100.0 * (f_eb_0 - outlet[0]) / f_eb_0
        reacted = max(f_eb_0 - outlet[0], 1e-18)
        sm_sel = 100.0 * outlet[1] / reacted if f_eb_0 > outlet[0] else 0.0
        sm_y = 100.0 * outlet[1] * mw_sm / dry_feed_kg_s
        bz_y = 100.0 * outlet[3] * mw_bz / dry_feed_kg_s
        tol_y = 100.0 * outlet[5] * mw_tol / dry_feed_kg_s
        btx_y = bz_y + tol_y

        points = [{"x": 0.0, "styrene_yield_pct": 0.0, "eb_conversion_pct": 0.0}]
        for r in (() if (_stage or not include_profile) else np.linspace(0.1, 2.0, 20)):
            out_r, _ = _solve_cstr_steady_state(inlet, w_cat * float(r), rate_fn)
            points.append({
                "x": float(r * 100.0),
                "styrene_yield_pct": float(100.0 * out_r[1] * mw_sm / dry_feed_kg_s),
                "eb_conversion_pct": float(100.0 * (f_eb_0 - out_r[0]) / f_eb_0),
            })

        metrics = {
            "styrene_yield_pct": float(sm_y),
            "eb_conversion_pct": float(eb_conv),
            "styrene_selectivity_pct": float(min(100.0, sm_sel)),
            "benzene_yield_pct": float(bz_y),
            "toluene_yield_pct": float(tol_y),
            "btx_yield_pct": float(btx_y),
        }
        return {
            "status": "completed",
            "reactor_type": self.reactor_type,
            "model_id": self.model_id,
            "model_name": self.name,
            "product_id": product_id,
            "parameters": p,
            "composition": {},
            "metrics": metrics,
            "primary_metric": (
                {"key": "btx_yield_pct", "label": "벤젠·톨루엔 CSTR 부생 수율", "value": metrics["btx_yield_pct"], "unit": "wt%", "basis": "유입 EB 질량 기준"}
                if product_id == "btx"
                else {"key": "styrene_yield_pct", "label": "스티렌 (C₈H₈) CSTR 수율", "value": metrics["styrene_yield_pct"], "unit": "wt%", "basis": "유입 EB 질량 기준"}
            ),
            "kpis": [
                {"title": "스티렌 · C₈H₈ (CSTR)", "value": metrics["styrene_yield_pct"], "unit": "wt%", "sub": "완전혼합 정상상태", "key": "styrene_yield_pct"},
                {"title": "에틸벤젠 전환율", "value": metrics["eb_conversion_pct"], "unit": "%", "sub": "CSTR 단일 통과", "key": "eb_conversion_pct"},
                {"title": "스티렌 선택도", "value": metrics["styrene_selectivity_pct"], "unit": "%", "sub": "전환 EB 대비 몰비", "key": "styrene_selectivity_pct"},
                {"title": "벤젠·톨루엔 부생", "value": metrics["btx_yield_pct"], "unit": "wt%", "sub": "BTX 부생 합계", "key": "btx_yield_pct"},
            ],
            "products": _build_product_table(EBDH_SPECIES, outlet, dry_feed_kg_s, exclude_species={"H2O"}),
            "chart_profile": {
                "title": "CSTR 촉매량 대비 스티렌 수율 · EB 전환율",
                "x_label": "설계 촉매량 대비 비율 (%)",
                "y_label": "wt% / %",
                "series": [
                    {"key": "styrene_yield_pct", "label": "스티렌 수율 (wt%)", "color": "#214e38"},
                    {"key": "eb_conversion_pct", "label": "에틸벤젠 전환율 (%)", "color": "#a9bc74"},
                ],
                "points": points,
            },
            "balance": balance,
            "solver": {"method": "CSTR Algebraic Steady-State (Sheel-Crowe)", "completed": True, "runtime_s": time.monotonic() - started, "residual": res_norm},
            "equations": self.equation_summary,
            "reference": self.reference,
            "limitations": self.schema()["limitations"],
            "warnings": [],
            "plant_validated": False,
        }


# ---------------------------------------------------------------------------
# 5. Liquid-Phase Ethyl Acetate Esterification (BR, CSTR, PFR)
#    CH3COOH + C2H5OH <-> CH3COOC2H5 + H2O
# ---------------------------------------------------------------------------

ETOAC_SPECIES = ["CH3COOH", "C2H5OH", "CH3COOC2H5", "H2O"]
ETOAC_COMMON_BOUNDS = {
    "temperature_c": (40.0, 95.0),
    "ethanol_to_acid_ratio": (0.5, 4.0),
    "catalyst_wt_pct": (0.5, 15.0),
    "feed_mass_kg": (10.0, 100000.0),
}


def _etoac_kinetics(temp_c: float, cat_wt_pct: float) -> tuple[float, float]:
    """Acid-catalyzed liquid esterification kinetics (Calvar et al. 2007 / Hangx et al. 2001).
    Returns (kf_eff [L/(mol*s)], Keq [-]).
    """
    t_k = temp_c + 273.15
    keq = 2.93 * math.exp(690.0 / (R_GAS * t_k))  # ~3.72 at 75 C -> X_eq = 65.9% at 1:1
    # Reference kf at 75 C (348.15 K) and 5 wt% Amberlyst-15: 2.0e-4 L/(mol*s)
    kf = 2.0e-4 * (cat_wt_pct / 5.0) * math.exp(-(58500.0 / R_GAS) * (1.0 / t_k - 1.0 / 348.15))
    return kf, keq


def _etoac_initial_state(total_mass_kg: float, m_ratio: float) -> tuple[np.ndarray, float]:
    """Compute initial liquid molar amounts [kmol] and constant liquid volume [m3]."""
    mw_ac, mw_et = molecular_weight("CH3COOH"), molecular_weight("C2H5OH")
    # 1 mol AcOH + m_ratio mol EtOH -> mass = mw_ac + m_ratio * mw_et
    n_ac = total_mass_kg / (mw_ac + m_ratio * mw_et)  # kmol
    n_et = n_ac * m_ratio
    # Liquid densities at ~70 C: AcOH ~1000 kg/m3, EtOH ~750 kg/m3
    vol_m3 = (n_ac * mw_ac) / 1000.0 + (n_et * mw_et) / 750.0
    return np.array([n_ac, n_et, 0.0, 0.0], dtype=float), vol_m3


def _etoac_eq_conversion(m_ratio: float, keq: float) -> float:
    return 100.0 * brentq(lambda x: (x ** 2) - keq * (1.0 - x) * (m_ratio - x), 1e-9, min(1.0, m_ratio) - 1e-9)


class _EthylAcetateBase:
    supported_products = ("ethyl_acetate",)
    category = "liquid_phase_kinetics"
    reference = "Calvar et al. (2007), Chem. Eng. J. 129, 129–137 · Fogler/MDPI (2023) 액상 에스터화 속도식"
    supports_composition = False
    reactor_type = "BR"
    model_id = ""
    name = ""
    short_name = ""
    time_key = "batch_time_min"
    time_label = "회분 반응 시간"
    feed_key = "initial_charge_kg"
    feed_label = "초기 반응물 총 투입량"
    feed_unit = "kg"

    def schema(self, product_id: str = "ethyl_acetate") -> dict[str, Any]:
        defaults = {
            "temperature_c": 75.0,
            "ethanol_to_acid_ratio": 1.0 if self.reactor_type == "BR" else 1.5,
            "catalyst_wt_pct": 5.0,
            self.time_key: 60.0,
            self.feed_key: 1000.0,
        }
        bounds = {
            "temperature_c": {"min": 40.0, "max": 95.0},
            "ethanol_to_acid_ratio": {"min": 0.5, "max": 4.0},
            "catalyst_wt_pct": {"min": 0.5, "max": 15.0},
            self.time_key: {"min": 2.0, "max": 360.0},
            self.feed_key: {"min": 10.0, "max": 100000.0},
        }
        return {
            "model_id": self.model_id,
            "reactor_type": self.reactor_type,
            "name": self.name,
            "short_name": self.short_name,
            "category": self.category,
            "supported_products": list(self.supported_products),
            "solver_summary": self.solver_summary,
            "reference": self.reference,
            "equation_summary": self.equation_summary,
            "supports_composition": False,
            "defaults": defaults,
            "default_composition": {},
            "bounds": bounds,
            "feed_components": [],
            "parameter_fields": [
                {"key": "temperature_c", "label": "액상 반응 온도", "unit": "°C", "type": "number"},
                {"key": "ethanol_to_acid_ratio", "label": "에탄올 / 아세트산 몰비", "unit": "mol/mol", "type": "number"},
                {"key": "catalyst_wt_pct", "label": "산 촉매 투입비 (Amberlyst-15)", "unit": "wt%", "type": "number"},
                {"key": self.time_key, "label": self.time_label, "unit": "min", "type": "number"},
                {"key": self.feed_key, "label": self.feed_label, "unit": self.feed_unit, "type": "number"},
            ],
            "limitations": [
                "등온·일정 밀도 액상 가역 2차 속도식(CH₃COOH + C₂H₅OH ⇌ CH₃COOC₂H₅ + H₂O)을 사용합니다.",
                "비이상 액상 활동도계수(UNIQUAC/NRTL) 및 반응증류(물 연속 제거) 효과는 포함하지 않으므로 단일 반응기 평형 한계(~66% at 1:1)를 따릅니다.",
            ],
        }

    def predict(
        self,
        parameters=None,
        composition=None,
        *,
        product_id: str = "ethyl_acetate",
        _stage: _TrainStage | None = None,
        include_profile: bool = True,
    ) -> dict[str, Any]:
        stage = _stage or _TrainStage()
        sc = self.schema(product_id)
        bounds_tuple = {k: (v["min"], v["max"]) for k, v in sc["bounds"].items()}
        p = _validate_param_dict(parameters, sc["defaults"], bounds_tuple)
        started = time.monotonic()

        kf, keq = _etoac_kinetics(p["temperature_c"], p["catalyst_wt_pct"])
        total_mass = p[self.feed_key]
        n_init, vol_m3 = _etoac_initial_state(total_mass, p["ethanol_to_acid_ratio"])
        tau_s = p[self.time_key] * 60.0
        # Concentrations in mol/L == kmol/m3: C = N / vol_m3
        # dC/dt [kmol/(m3*s)] = kf * (C_ac*C_et - C_ea*C_w / keq)
        # => dN/dt [kmol/s] = vol_m3 * kf * (N_ac*N_et - N_ea*N_w / keq) / vol_m3^2
        #                   = (kf / vol_m3) * (N_ac*N_et - N_ea*N_w / keq)
        c_init, tau_s = stage.segment(n_init / vol_m3, tau_s)  # kmol/m3 (== mol/L)

        def rate_conc(c: np.ndarray) -> np.ndarray:
            pos = np.maximum(c, 0.0)
            r = kf * (pos[0] * pos[1] - pos[2] * pos[3] / keq)
            return np.array([-r, -r, r, r], dtype=float)

        mw_ea = molecular_weight("CH3COOC2H5")
        eq_conv = _etoac_eq_conversion(p["ethanol_to_acid_ratio"], keq)

        if self.reactor_type == "CSTR":
            c_out, res_norm = _solve_cstr_steady_state(c_init, tau_s, rate_conc)
            n_out = c_out * vol_m3
            points = [{"x": 0.0, "ethyl_acetate_yield_pct": 0.0, "acid_conversion_pct": 0.0}]
            for frac in (() if (_stage or not include_profile) else np.linspace(0.05, 2.0, 25)):
                t_m = p[self.time_key] * float(frac)
                cr, _ = _solve_cstr_steady_state(c_init, t_m * 60.0, rate_conc)
                nr = cr * vol_m3
                points.append({
                    "x": float(t_m),
                    "ethyl_acetate_yield_pct": float(100.0 * nr[2] * mw_ea / total_mass),
                    "acid_conversion_pct": float(100.0 * (n_init[0] - nr[0]) / n_init[0]),
                })
            chart_title = "CSTR 체류시간(τ) 대비 초산에틸 수율 · 아세트산 전환율"
            x_label = "체류시간 τ (min)"
            solver_meta = {"method": "CSTR Algebraic Steady-State (BDF + Hybr)", "completed": True, "runtime_s": time.monotonic() - started, "residual": res_norm}
        else:
            sol = solve_ivp(lambda _, c: rate_conc(c), (0.0, tau_s), c_init, method="BDF", rtol=1e-8, atol=1e-13, dense_output=True)
            if not sol.success or not np.isfinite(sol.y).all():
                raise ValueError("초산에틸 에스터화 적분에 실패했습니다.")
            c_out = np.maximum(sol.y[:, -1], 0.0)
            n_out = c_out * vol_m3
            t_grid = np.linspace(0.0, tau_s, 61)
            sampled = sol.sol(t_grid)
            points = []
            for idx, t_s in enumerate(t_grid):
                ct_v = np.maximum(sampled[:, idx], 0.0)
                nt = ct_v * vol_m3
                points.append({
                    "x": float(t_s / 60.0) if self.reactor_type == "BR" else float(100.0 * t_s / tau_s),
                    "ethyl_acetate_yield_pct": float(100.0 * nt[2] * mw_ea / total_mass),
                    "acid_conversion_pct": float(100.0 * (n_init[0] - nt[0]) / n_init[0]),
                })
            chart_title = "회분 반응 시간에 따른 초산에틸 수율 변화" if self.reactor_type == "BR" else "관형 반응기(PFR) 위치에 따른 초산에틸 수율 변화"
            x_label = "회분 반응 시간 (min)" if self.reactor_type == "BR" else "반응기 위치 (%)"
            solver_meta = {"method": f"SciPy BDF ({self.reactor_type} Liquid ODE)", "completed": True, "runtime_s": time.monotonic() - started, "nfev": int(sol.nfev)}

        stage.outlet = c_out
        balance = _check_balance(ETOAC_SPECIES, n_init / 3600.0, n_out / 3600.0)
        acid_conv = 100.0 * (n_init[0] - n_out[0]) / n_init[0]
        ea_yield_wt = 100.0 * n_out[2] * mw_ea / total_mass
        ea_conc_mol_l = float(c_out[2])

        metrics = {
            "ethyl_acetate_yield_pct": float(ea_yield_wt),
            "acid_conversion_pct": float(acid_conv),
            "equilibrium_conversion_pct": float(eq_conv),
            "ethyl_acetate_conc_mol_l": ea_conc_mol_l,
            "keq": float(keq),
        }
        return {
            "status": "completed",
            "reactor_type": self.reactor_type,
            "model_id": self.model_id,
            "model_name": self.name,
            "product_id": product_id,
            "parameters": p,
            "composition": {},
            "metrics": metrics,
            "primary_metric": {"key": "ethyl_acetate_yield_pct", "label": f"초산에틸 ({self.reactor_type}) 질량 수율", "value": metrics["ethyl_acetate_yield_pct"], "unit": "wt%", "basis": "총 액상 반응물 질량 기준"},
            "kpis": [
                {"title": f"초산에틸 ({self.reactor_type})", "value": metrics["ethyl_acetate_yield_pct"], "unit": "wt%", "sub": "총 투입 액상 질량 기준", "key": "ethyl_acetate_yield_pct"},
                {"title": "아세트산 전환율", "value": metrics["acid_conversion_pct"], "unit": "%", "sub": f"열역학 평형 한계 {eq_conv:.1f}%", "key": "acid_conversion_pct"},
                {"title": "출구/최종 농도", "value": metrics["ethyl_acetate_conc_mol_l"], "unit": "mol/L", "sub": "액상 초산에틸 몰농도", "key": "ethyl_acetate_conc_mol_l"},
                {"title": "평형 상수 K_eq", "value": metrics["keq"], "unit": "", "sub": f"{p['temperature_c']:g}°C 액상 평형", "key": "keq"},
            ],
            "products": _build_product_table(ETOAC_SPECIES, n_out / 3600.0, total_mass / 3600.0),
            "chart_profile": {
                "title": chart_title,
                "x_label": x_label,
                "y_label": "wt% / %",
                "series": [
                    {"key": "ethyl_acetate_yield_pct", "label": "초산에틸 질량 수율 (wt%)", "color": "#214e38"},
                    {"key": "acid_conversion_pct", "label": "아세트산 전환율 (%)", "color": "#a9bc74"},
                ],
                "points": points,
            },
            "balance": balance,
            "solver": solver_meta,
            "equations": self.equation_summary,
            "reference": self.reference,
            "limitations": sc["limitations"],
            "warnings": [],
            "plant_validated": False,
        }


class EthylAcetateBRModel(_EthylAcetateBase):
    model_id = "ethyl_acetate_br"
    reactor_type = "BR"
    name = "초산에틸 액상 에스터화 회분식 반응기 (BR · Amberlyst-15)"
    short_name = "초산에틸 회분식 BR"
    solver_summary = "SciPy BDF 액상 회분식 ODE (dC/dt = r(C))"
    equation_summary = "dC_i/dt = ±k_f(T)·(C_AcOH·C_EtOH − C_EtOAc·C_H2O / K_eq)"
    time_key = "batch_time_min"
    time_label = "회분 반응 시간"
    feed_key = "initial_charge_kg"
    feed_label = "초기 액상 총 투입량"
    feed_unit = "kg"


class EthylAcetateCSTRModel(_EthylAcetateBase):
    model_id = "ethyl_acetate_cstr"
    reactor_type = "CSTR"
    name = "초산에틸 액상 에스터화 연속 교반탱크 (CSTR)"
    short_name = "초산에틸 연속 CSTR"
    solver_summary = "CSTR 정상상태 대수 해법 (C₀ − C + τ·r(C) = 0)"
    equation_summary = "C_i,0 − C_i + τ·k_f(T)·(C_AcOH·C_EtOH − C_EtOAc·C_H2O / K_eq) = 0"
    time_key = "residence_time_min"
    time_label = "평균 체류시간 (τ)"
    feed_key = "feed_rate_kg_h"
    feed_label = "액상 총 공급 유량"
    feed_unit = "kg/h"


class EthylAcetatePFRModel(_EthylAcetateBase):
    model_id = "ethyl_acetate_pfr"
    reactor_type = "PFR"
    name = "초산에틸 액상 에스터화 관형 반응기 (PFR)"
    short_name = "초산에틸 연속 PFR"
    solver_summary = "SciPy BDF 액상 관형 PFR ODE (dC/dτ = r(C))"
    equation_summary = "dC_i/dτ = ±k_f(T)·(C_AcOH·C_EtOH − C_EtOAc·C_H2O / K_eq)"
    time_key = "residence_time_min"
    time_label = "공간 시간 (τ)"
    feed_key = "feed_rate_kg_h"
    feed_label = "액상 총 공급 유량"
    feed_unit = "kg/h"


# ---------------------------------------------------------------------------
# 6. Liquid-Phase Ethylene Oxide Hydration to MEG (PFR, CSTR, BR)
#    (R1) C2H4O + H2O -> C2H6O2 (MEG)
#    (R2) C2H4O + C2H6O2 -> C4H10O3 (DEG byproduct)
# ---------------------------------------------------------------------------

MEG_SPECIES = ["C2H4O", "H2O", "C2H6O2", "C4H10O3"]


def _meg_kinetics(temp_c: float) -> tuple[float, float]:
    """Non-catalytic high-temperature EO hydration kinetics (Lichtenstein & Twigg / Rebsdat & Mayer / Fogler).
    Returns (k1, k2) in [L/(mol*s)] where k2/k1 ≈ 2.1.
    """
    t_k = temp_c + 273.15
    k1 = 4.2e-5 * math.exp(-(79500.0 / R_GAS) * (1.0 / t_k - 1.0 / 443.15))
    k2 = 2.1 * k1
    return k1, k2


def _meg_initial_state(eo_mass_kg: float, water_eo_ratio: float) -> tuple[np.ndarray, float]:
    mw_eo, mw_w = molecular_weight("C2H4O"), molecular_weight("H2O")
    n_eo = eo_mass_kg / mw_eo  # kmol
    n_w = n_eo * water_eo_ratio
    # Liquid density at ~170 C: EO ~700 kg/m3, H2O ~900 kg/m3
    vol_m3 = (n_eo * mw_eo) / 700.0 + (n_w * mw_w) / 900.0
    return np.array([n_eo, n_w, 0.0, 0.0], dtype=float), vol_m3


class _MEGHydrationBase:
    supported_products = ("meg",)
    category = "liquid_phase_kinetics"
    reference = "Rebsdat & Mayer (Ullmann's) · Fogler Elements of Chemical Reaction Engineering — EO 수화 축차 반응"
    supports_composition = False
    reactor_type = "PFR"
    model_id = ""
    name = ""
    short_name = ""
    time_key = "residence_time_min"
    time_label = "체류시간 (τ)"
    feed_key = "eo_feed_kg_h"
    feed_label = "에틸렌 옥사이드(EO) 공급 유량"
    feed_unit = "kg/h"

    def schema(self, product_id: str = "meg") -> dict[str, Any]:
        defaults = {
            "temperature_c": 170.0,
            "water_to_eo_ratio": 15.0 if self.reactor_type != "CSTR" else 12.0,
            self.time_key: 30.0,
            self.feed_key: 1000.0,
        }
        bounds = {
            "temperature_c": {"min": 100.0, "max": 220.0},
            "water_to_eo_ratio": {"min": 3.0, "max": 30.0},
            self.time_key: {"min": 2.0, "max": 180.0},
            self.feed_key: {"min": 10.0, "max": 100000.0},
        }
        return {
            "model_id": self.model_id,
            "reactor_type": self.reactor_type,
            "name": self.name,
            "short_name": self.short_name,
            "category": self.category,
            "supported_products": list(self.supported_products),
            "solver_summary": self.solver_summary,
            "reference": self.reference,
            "equation_summary": self.equation_summary,
            "supports_composition": False,
            "defaults": defaults,
            "default_composition": {},
            "bounds": bounds,
            "feed_components": [],
            "parameter_fields": [
                {"key": "temperature_c", "label": "반응 온도 (고압 액상)", "unit": "°C", "type": "number"},
                {"key": "water_to_eo_ratio", "label": "물 / EO 몰비", "unit": "mol/mol", "type": "number"},
                {"key": self.time_key, "label": self.time_label, "unit": "min", "type": "number"},
                {"key": self.feed_key, "label": self.feed_label, "unit": self.feed_unit, "type": "number"},
            ],
            "limitations": [
                "고압 액상 무촉매 EO 수화(EO+H₂O→MEG, EO+MEG→DEG)의 축차 2차 속도식(k₂/k₁=2.1)을 등온 조건에서 계산합니다.",
                "고차 글리콜(TEG 이상)과 단열 발열 온도 상승은 포함하지 않으며, PFR/BR과 CSTR 간의 MEG 선택도 차이를 명확히 비교할 수 있습니다.",
            ],
        }

    def predict(
        self,
        parameters=None,
        composition=None,
        *,
        product_id: str = "meg",
        _stage: _TrainStage | None = None,
        include_profile: bool = True,
    ) -> dict[str, Any]:
        stage = _stage or _TrainStage()
        sc = self.schema(product_id)
        bounds_tuple = {k: (v["min"], v["max"]) for k, v in sc["bounds"].items()}
        p = _validate_param_dict(parameters, sc["defaults"], bounds_tuple)
        started = time.monotonic()

        k1, k2 = _meg_kinetics(p["temperature_c"])
        eo_mass = p[self.feed_key]
        n_init, vol_m3 = _meg_initial_state(eo_mass, p["water_to_eo_ratio"])
        tau_s = p[self.time_key] * 60.0
        c_init, tau_s = stage.segment(n_init / vol_m3, tau_s)

        def rate_conc(c: np.ndarray) -> np.ndarray:
            pos = np.maximum(c, 0.0)
            r1 = k1 * pos[0] * pos[1]
            r2 = k2 * pos[0] * pos[2]
            return np.array([-r1 - r2, -r1, r1 - r2, r2], dtype=float)

        mw_meg, mw_deg = molecular_weight("C2H6O2"), molecular_weight("C4H10O3")

        if self.reactor_type == "CSTR":
            c_out, res_norm = _solve_cstr_steady_state(c_init, tau_s, rate_conc)
            n_out = c_out * vol_m3
            points = [{"x": 0.0, "meg_molar_yield_pct": 0.0, "eo_conversion_pct": 0.0, "deg_molar_yield_pct": 0.0}]
            for frac in (() if (_stage or not include_profile) else np.linspace(0.05, 2.0, 25)):
                t_m = p[self.time_key] * float(frac)
                cr, _ = _solve_cstr_steady_state(c_init, t_m * 60.0, rate_conc)
                nr = cr * vol_m3
                points.append({
                    "x": float(t_m),
                    "meg_molar_yield_pct": float(100.0 * nr[2] / n_init[0]),
                    "eo_conversion_pct": float(100.0 * (n_init[0] - nr[0]) / n_init[0]),
                    "deg_molar_yield_pct": float(100.0 * 2.0 * nr[3] / n_init[0]),
                })
            chart_title = "CSTR 체류시간(τ) 대비 MEG 몰 수율 · DEG 부생"
            x_label = "체류시간 τ (min)"
            solver_meta = {"method": "CSTR Algebraic Steady-State (BDF + Hybr)", "completed": True, "runtime_s": time.monotonic() - started, "residual": res_norm}
        else:
            sol = solve_ivp(lambda _, c: rate_conc(c), (0.0, tau_s), c_init, method="BDF", rtol=1e-8, atol=1e-13, dense_output=True)
            if not sol.success or not np.isfinite(sol.y).all():
                raise ValueError("MEG 수화 적분에 실패했습니다.")
            c_out = np.maximum(sol.y[:, -1], 0.0)
            n_out = c_out * vol_m3
            t_grid = np.linspace(0.0, tau_s, 61)
            sampled = sol.sol(t_grid)
            points = []
            for idx, t_s in enumerate(t_grid):
                ct_v = np.maximum(sampled[:, idx], 0.0)
                nt = ct_v * vol_m3
                points.append({
                    "x": float(t_s / 60.0) if self.reactor_type == "BR" else float(100.0 * t_s / tau_s),
                    "meg_molar_yield_pct": float(100.0 * nt[2] / n_init[0]),
                    "eo_conversion_pct": float(100.0 * (n_init[0] - nt[0]) / n_init[0]),
                    "deg_molar_yield_pct": float(100.0 * 2.0 * nt[3] / n_init[0]),
                })
            chart_title = "회분 시간에 따른 MEG 수율 · DEG 부생" if self.reactor_type == "BR" else "관형 PFR 위치에 따른 MEG 수율 · DEG 부생"
            x_label = "회분 반응 시간 (min)" if self.reactor_type == "BR" else "반응기 위치 (%)"
            solver_meta = {"method": f"SciPy BDF ({self.reactor_type} Liquid ODE)", "completed": True, "runtime_s": time.monotonic() - started, "nfev": int(sol.nfev)}

        stage.outlet = c_out
        balance = _check_balance(MEG_SPECIES, n_init / 3600.0, n_out / 3600.0)
        eo_conv = 100.0 * (n_init[0] - n_out[0]) / n_init[0]
        reacted_eo = max(n_init[0] - n_out[0], 1e-18)
        # Molar EO selectivity to MEG: 1 mol EO -> 1 mol MEG, 2 mol EO -> 1 mol DEG
        meg_sel = 100.0 * n_out[2] / reacted_eo if n_init[0] > n_out[0] else 0.0
        meg_molar_yield = 100.0 * n_out[2] / n_init[0]
        deg_molar_yield = 100.0 * 2.0 * n_out[3] / n_init[0]
        meg_yield_on_eo_wt = 100.0 * (n_out[2] * mw_meg) / eo_mass  # >100% possible because H2O adds mass to EO!

        metrics = {
            "meg_molar_yield_pct": float(meg_molar_yield),
            "meg_selectivity_pct": float(min(100.0, meg_sel)),
            "eo_conversion_pct": float(eo_conv),
            "deg_molar_yield_pct": float(deg_molar_yield),
            "meg_yield_on_eo_pct": float(meg_yield_on_eo_wt),
        }
        return {
            "status": "completed",
            "reactor_type": self.reactor_type,
            "model_id": self.model_id,
            "model_name": self.name,
            "product_id": product_id,
            "parameters": p,
            "composition": {},
            "metrics": metrics,
            "primary_metric": {"key": "meg_molar_yield_pct", "label": f"MEG ({self.reactor_type}) EO 기준 몰 수율", "value": metrics["meg_molar_yield_pct"], "unit": "mol%", "basis": "유입 EO 몰 기준 (이론 최대 100 mol%)"},
            "kpis": [
                {"title": f"MEG 몰 수율 ({self.reactor_type})", "value": metrics["meg_molar_yield_pct"], "unit": "mol%", "sub": "유입 EO 몰 기준", "key": "meg_molar_yield_pct"},
                {"title": "MEG 선택도", "value": metrics["meg_selectivity_pct"], "unit": "%", "sub": "축차 부반응 억제 지표", "key": "meg_selectivity_pct"},
                {"title": "EO 전환율", "value": metrics["eo_conversion_pct"], "unit": "%", "sub": "에틸렌 옥사이드 전환율", "key": "eo_conversion_pct"},
                {"title": "DEG 부생 (EO 기준)", "value": metrics["deg_molar_yield_pct"], "unit": "mol%", "sub": "디에틸렌 글리콜 손실", "key": "deg_molar_yield_pct"},
            ],
            "products": _build_product_table(MEG_SPECIES, n_out / 3600.0, eo_mass / 3600.0, exclude_species={"H2O"}),
            "chart_profile": {
                "title": chart_title,
                "x_label": x_label,
                "y_label": "mol% / %",
                "series": [
                    {"key": "meg_molar_yield_pct", "label": "MEG 몰 수율 (mol%)", "color": "#214e38"},
                    {"key": "eo_conversion_pct", "label": "EO 전환율 (%)", "color": "#a9bc74"},
                    {"key": "deg_molar_yield_pct", "label": "DEG 부생 (mol%)", "color": "#c9964a"},
                ],
                "points": points,
            },
            "balance": balance,
            "solver": solver_meta,
            "equations": self.equation_summary,
            "reference": self.reference,
            "limitations": sc["limitations"],
            "warnings": [],
            "plant_validated": False,
        }


class MEGHydrationPFRModel(_MEGHydrationBase):
    model_id = "meg_hydration_pfr"
    reactor_type = "PFR"
    name = "MEG 액상 에틸렌옥사이드 수화 관형 반응기 (PFR)"
    short_name = "MEG 관형 PFR"
    solver_summary = "SciPy BDF 액상 관형 PFR ODE (축차 수화 반응)"
    equation_summary = "dC_EO/dτ = −k₁C_EO·C_H2O − k₂C_EO·C_MEG,  dC_MEG/dτ = k₁C_EO·C_H2O − k₂C_EO·C_MEG"
    time_key = "residence_time_min"
    time_label = "체류시간 (τ)"
    feed_key = "eo_feed_kg_h"
    feed_label = "EO 공급 유량"
    feed_unit = "kg/h"


class MEGHydrationCSTRModel(_MEGHydrationBase):
    model_id = "meg_hydration_cstr"
    reactor_type = "CSTR"
    name = "MEG 액상 에틸렌옥사이드 수화 연속 교반탱크 (CSTR)"
    short_name = "MEG 연속 CSTR"
    solver_summary = "CSTR 정상상태 대수 해법 (C₀ − C + τ·r(C) = 0)"
    equation_summary = "C_i,0 − C_i + τ·r_i(C_out) = 0  (EO+H₂O→MEG, EO+MEG→DEG)"
    time_key = "residence_time_min"
    time_label = "평균 체류시간 (τ)"
    feed_key = "eo_feed_kg_h"
    feed_label = "EO 공급 유량"
    feed_unit = "kg/h"


class MEGHydrationBRModel(_MEGHydrationBase):
    model_id = "meg_hydration_br"
    reactor_type = "BR"
    name = "MEG 액상 에틸렌옥사이드 수화 회분식 반응기 (BR)"
    short_name = "MEG 회분식 BR"
    solver_summary = "SciPy BDF 액상 회분식 ODE (dC/dt = r(C))"
    equation_summary = "dC_EO/dt = −k₁C_EO·C_H2O − k₂C_EO·C_MEG,  dC_MEG/dt = k₁C_EO·C_H2O − k₂C_EO·C_MEG"
    time_key = "batch_time_min"
    time_label = "회분 반응 시간"
    feed_key = "initial_eo_kg"
    feed_label = "초기 EO 투입량"
    feed_unit = "kg"


EXTRA_MODEL_CLASSES: dict[str, type] = {
    "propane_dehydrogenation_cstr": PropaneDehydrogenationCSTRModel,
    "propane_dehydrogenation_br": PropaneDehydrogenationBRModel,
    "haber_bosch_cstr": HaberBoschCSTRModel,
    "methanol_synthesis_cstr": MethanolSlurryCSTRModel,
    "methanol_synthesis_br": MethanolBatchReactorModel,
    "smr_cstr": SMRCSTRModel,
    "ethylbenzene_dehydrogenation_cstr": EthylbenzeneDehydrogenationCSTRModel,
    "ethyl_acetate_br": EthylAcetateBRModel,
    "ethyl_acetate_cstr": EthylAcetateCSTRModel,
    "ethyl_acetate_pfr": EthylAcetatePFRModel,
    "meg_hydration_pfr": MEGHydrationPFRModel,
    "meg_hydration_cstr": MEGHydrationCSTRModel,
    "meg_hydration_br": MEGHydrationBRModel,
}
