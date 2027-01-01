"""Multi-chemical industrial yield models grounded in real kinetics & thermodynamics.

Every model enforces finite numeric bounds, strict mass and elemental conservation
checks (< 1e-4% tolerance), and transparent provenance/limitations. No yields are
fabricated or silently normalized to 100%.
"""
from __future__ import annotations

import hashlib
import inspect
import math
import time
from dataclasses import dataclass
from numbers import Real
from pathlib import Path
from typing import Any

import cantera as ct
import numpy as np
from scipy.integrate import solve_ivp
from scipy.optimize import brentq, root
from threadpoolctl import threadpool_limits

from .naphtha_model import (
    DEFAULT_COMPOSITION as NAPHTHA_DEFAULT_COMPOSITION,
    DEFAULTS as NAPHTHA_DEFAULTS,
    FEED_LABELS as NAPHTHA_FEED_LABELS,
    LIMITATIONS as NAPHTHA_LIMITATIONS,
    MECHANISM,
    NaphthaCrackingModel,
    PRODUCTS as NAPHTHA_PRODUCTS,
    SimulationBudgetExceeded,
    validate_inputs as validate_naphtha_inputs,
)

ROOT = Path(__file__).resolve().parents[1]
PROCESS_CODE_SHA256 = hashlib.sha256(Path(__file__).read_bytes()).hexdigest() if Path(__file__).exists() else ""
R_GAS = 8.314462618  # J/(mol*K)

# Standard atomic weights (IUPAC) used to compute exact molecular weights and elemental balances.
ATOMIC_WEIGHTS = {"C": 12.011, "H": 1.008, "O": 15.999, "N": 14.007, "Ar": 39.948}

SPECIES_FORMULAS: dict[str, dict[str, int]] = {
    "H2": {"H": 2},
    "N2": {"N": 2},
    "NH3": {"N": 1, "H": 3},
    "Ar": {"Ar": 1},
    "CH4": {"C": 1, "H": 4},
    "H2O": {"H": 2, "O": 1},
    "CO": {"C": 1, "O": 1},
    "CO2": {"C": 1, "O": 2},
    "CH3OH": {"C": 1, "H": 4, "O": 1},
    "C2H4": {"C": 2, "H": 4},
    "C2H6": {"C": 2, "H": 6},
    "C3H6": {"C": 3, "H": 6},
    "C3H8": {"C": 3, "H": 8},
    "C6H6": {"C": 6, "H": 6},
    "C7H8": {"C": 7, "H": 8},
    "C8H8": {"C": 8, "H": 8},
    "C8H10": {"C": 8, "H": 10},
}

SPECIES_LABELS: dict[str, str] = {
    "H2": "수소 (H₂)",
    "N2": "질소 (N₂)",
    "NH3": "암모니아 (NH₃)",
    "Ar": "아르곤 (Ar)",
    "CH4": "메탄 (CH₄)",
    "H2O": "수증기 (H₂O)",
    "CO": "일산화탄소 (CO)",
    "CO2": "이산화탄소 (CO₂)",
    "CH3OH": "메탄올 (CH₃OH)",
    "C2H4": "에틸렌 (C₂H₄)",
    "C2H6": "에탄 (C₂H₆)",
    "C3H6": "프로필렌 (C₃H₆)",
    "C3H8": "프로판 (C₃H₈)",
    "C6H6": "벤젠 (C₆H₆)",
    "C7H8": "톨루엔 (C₇H₈)",
    "C8H8": "스티렌 (C₈H₈)",
    "C8H10": "에틸벤젠 (C₈H₁₀)",
}


@dataclass
class _TrainStage:
    """A segment of one kinetic train. Never stored on the shared model instance.

    The solver starts from the previous outlet in its native coordinates (flows,
    amounts or concentrations). Fresh feed remains the basis for reported yields,
    overall conservation, and sizing the full bed, residence or batch time.
    """
    start: float = 0.0
    fraction: float = 1.0
    inlet: np.ndarray | None = None
    outlet: np.ndarray | None = None
    inlet_enthalpy_kw: float | None = None
    outlet_enthalpy_kw: float | None = None

    def segment(self, fresh: np.ndarray, extent: float) -> tuple[np.ndarray, float]:
        return fresh if self.inlet is None else self.inlet, extent * self.fraction

    def position(self, local_fraction: float) -> float:
        return min(1.0, self.start + self.fraction * local_fraction)


def molecular_weight(species: str) -> float:
    return sum(ATOMIC_WEIGHTS[el] * count for el, count in SPECIES_FORMULAS[species].items())


def _finite_number(value: Any, name: str) -> float:
    if isinstance(value, bool) or not isinstance(value, Real) or not math.isfinite(value):
        raise ValueError(f"{name}은 유한한 숫자여야 합니다.")
    return float(value)


def _validate_param_dict(
    parameters: dict[str, Any] | None,
    defaults: dict[str, Any],
    bounds: dict[str, tuple[float, float]],
    enum_fields: dict[str, tuple[str, ...]] | None = None,
) -> dict[str, Any]:
    if parameters is None:
        parameters = {}
    if not isinstance(parameters, dict):
        raise ValueError("parameters는 객체여야 합니다.")
    unknown = set(parameters) - set(defaults)
    if unknown:
        raise ValueError("지원하지 않는 입력: " + ", ".join(sorted(unknown)))
    merged = {**defaults, **parameters}
    enum_fields = enum_fields or {}
    for key, (low, high) in bounds.items():
        merged[key] = _finite_number(merged[key], key)
        if not low <= merged[key] <= high:
            raise ValueError(f"{key} 허용 범위는 {low:g}~{high:g}입니다.")
    for key, allowed in enum_fields.items():
        if merged[key] not in allowed:
            raise ValueError(f"{key}은 {', '.join(allowed)} 중 하나여야 합니다.")
    return merged


def _check_balance(species_list: list[str], inlet_mol_s: np.ndarray, outlet_mol_s: np.ndarray) -> dict[str, Any]:
    mw = np.array([molecular_weight(sp) for sp in species_list], dtype=float)
    inlet_mass = float(inlet_mol_s @ mw)  # g/s == kg/s if flows are kmol/s
    outlet_clean = np.maximum(outlet_mol_s, 0.0)
    neg_mass = float(-np.minimum(outlet_mol_s, 0.0) @ mw)
    outlet_mass = float(outlet_clean @ mw)
    if inlet_mass <= 0:
        raise ValueError("유입 질량유량이 양수가 아닙니다.")
    mass_error_pct = 100.0 * (outlet_mass - inlet_mass) / inlet_mass

    elements = sorted({el for sp in species_list for el in SPECIES_FORMULAS[sp]})
    element_errors: dict[str, float] = {}
    for el in elements:
        counts = np.array([SPECIES_FORMULAS[sp].get(el, 0) for sp in species_list], dtype=float)
        before = float(counts @ inlet_mol_s)
        after = float(counts @ outlet_clean)
        if before > 1e-18:
            element_errors[el] = float(100.0 * (after - before) / before)
        elif abs(after) > 1e-16:
            raise ValueError(f"공급되지 않은 원소 {el}가 생성됐습니다.")
        else:
            element_errors[el] = 0.0

    passed = (
        neg_mass / inlet_mass <= 1e-6
        and abs(mass_error_pct) <= 1e-4
        and all(abs(err) <= 1e-4 for err in element_errors.values())
    )
    if not passed:
        raise ValueError("적분 또는 평형 계산의 질량·원소 수지가 허용오차를 벗어났습니다.")

    return {
        "inlet_mass_kg_h": inlet_mass * 3600.0,
        "outlet_mass_kg_h": outlet_mass * 3600.0,
        "mass_balance_error_pct": mass_error_pct,
        "negative_trial_outlet_mass_fraction": neg_mass / inlet_mass,
        "element_errors_pct": element_errors,
        "passed": True,
    }


def _build_product_table(
    species_list: list[str],
    outlet_kmol_s: np.ndarray,
    dry_feed_mass_kg_s: float,
    exclude_species: set[str] | None = None,
) -> list[dict[str, Any]]:
    exclude_species = exclude_species or set()
    total_mol = float(np.sum(outlet_kmol_s))
    rows = []
    for sp, mol_s in zip(species_list, outlet_kmol_s):
        if sp in exclude_species:
            continue
        mass_kg_s = float(mol_s) * molecular_weight(sp)
        yield_pct = 100.0 * mass_kg_s / dry_feed_mass_kg_s if dry_feed_mass_kg_s > 0 else 0.0
        mole_pct = 100.0 * float(mol_s) / total_mol if total_mol > 0 else 0.0
        rows.append({
            "species": sp,
            "label": SPECIES_LABELS.get(sp, sp),
            "yield_pct": yield_pct,
            "mole_fraction_pct": mole_pct,
            "mass_flow_kg_h": mass_kg_s * 3600.0,
        })
    rows.sort(key=lambda item: item["yield_pct"], reverse=True)
    return rows


# ---------------------------------------------------------------------------
# 1. Naphtha Steam Cracking Adapter (wraps existing verified Cantera PFR)
# ---------------------------------------------------------------------------

class NaphthaCrackingAdapter:
    model_id = "naphtha_steam_cracking_pfr"
    name = "나프타 스팀 크래킹 상세 PFR (JetSurF 2.0)"
    short_name = "나프타 스팀 크래킹 PFR"
    category = "detailed_kinetics"
    supported_products = ("ethylene", "propylene", "butadiene", "btx")
    solver_summary = "Cantera 3.2 + SciPy BDF (348성분 · 2,163반응)"
    reference = "JetSurF 2.0 (Caltech, Wang et al., 2010) — 이상기체 PFR 물질수지"
    equation_summary = "dF/dt = Q·ω (또는 dF/dz = A_c·ω), Q = ΣF·RT/P, 348성분 상세 라디칼 메커니즘"
    supports_composition = True

    _NAPHTHA_MW = {
        "NC5H12": 72.150, "NC6H14": 86.177, "NC7H16": 100.204, "NC8H18": 114.231,
        "cC6H12": 84.161, "C6H5CH3": 92.140, "C6H6": 78.113, "C6H12": 84.161,
    }

    def __init__(self):
        self._model = None

    def _ensure_model(self) -> NaphthaCrackingModel:
        if self._model is None:
            self._model = NaphthaCrackingModel()
        return self._model

    def defaults_for(self, product_id: str) -> tuple[dict[str, Any], dict[str, float]]:
        if product_id == "propylene":
            # Milder cracking severity favors propylene / higher P/E ratio.
            return (
                {**NAPHTHA_DEFAULTS, "inlet_temperature_c": 650.0, "cot_c": 805.0, "steam_ratio": 0.5, "residence_time_s": 0.22},
                dict(NAPHTHA_DEFAULT_COMPOSITION),
            )
        if product_id == "butadiene":
            # Naphtha rich in C6-C7 + cycloalkane at moderate-high severity.
            return (
                {**NAPHTHA_DEFAULTS, "inlet_temperature_c": 680.0, "cot_c": 835.0, "steam_ratio": 0.55, "residence_time_s": 0.25},
                {"NC5H12": 10.0, "NC6H14": 25.0, "NC7H16": 25.0, "cC6H12": 30.0, "C6H5CH3": 10.0},
            )
        if product_id == "btx":
            # Aromatic/cycloalkane-rich pyrolysis feed for BTX yield analysis.
            return (
                {**NAPHTHA_DEFAULTS, "inlet_temperature_c": 680.0, "cot_c": 845.0, "steam_ratio": 0.55, "residence_time_s": 0.28},
                {"NC5H12": 5.0, "NC6H14": 20.0, "NC7H16": 20.0, "cC6H12": 25.0, "C6H5CH3": 20.0, "C6H6": 10.0},
            )
        return dict(NAPHTHA_DEFAULTS), dict(NAPHTHA_DEFAULT_COMPOSITION)

    def schema(self, product_id: str = "ethylene") -> dict[str, Any]:
        from .naphtha_model import BOUNDS as NAPHTHA_BOUNDS
        defaults, default_comp = self.defaults_for(product_id)
        return {
            "model_id": self.model_id,
            "name": self.name,
            "short_name": self.short_name,
            "category": self.category,
            "supported_products": list(self.supported_products),
            "solver_summary": self.solver_summary,
            "reference": self.reference,
            "equation_summary": self.equation_summary,
            "supports_composition": True,
            "uses_legacy_naphtha_workbench": True,
            "defaults": defaults,
            "default_composition": default_comp,
            "bounds": {k: {"min": v[0], "max": v[1]} for k, v in NAPHTHA_BOUNDS.items()},
            "feed_components": [
                {"id": sp, "label": lbl, "molecular_weight_kg_kmol": self._NAPHTHA_MW[sp]}
                for sp, lbl in NAPHTHA_FEED_LABELS.items()
            ],
            "parameter_fields": [
                {"key": "reactor_basis", "label": "반응기 계산 기준", "unit": "", "type": "select",
                 "options": [{"value": "residence_time", "label": "체류시간 고정 · 코일 길이 계산"},
                             {"value": "fixed_geometry", "label": "코일 형상 고정 · 체류시간 계산"}]},
                {"key": "inlet_temperature_c", "label": "입구 온도", "unit": "°C", "type": "number"},
                {"key": "cot_c", "label": "출구 온도 · COT", "unit": "°C", "type": "number"},
                {"key": "pressure_bar", "label": "출구 절대압력", "unit": "bar(a)", "type": "number"},
                {"key": "pressure_drop_bar", "label": "압력차", "unit": "bar", "type": "number"},
                {"key": "steam_ratio", "label": "스팀 / 건조 원료", "unit": "kg/kg", "type": "number"},
                {"key": "residence_time_s", "label": "체류시간", "unit": "s", "type": "number"},
                {"key": "feed_rate_kg_h", "label": "건조 원료 유량", "unit": "kg/h", "type": "number"},
                {"key": "tube_diameter_m", "label": "관 내경", "unit": "m", "type": "number"},
                {"key": "coil_length_m", "label": "코일 길이", "unit": "m", "type": "number"},
            ],
            "limitations": list(NAPHTHA_LIMITATIONS),
        }

    def predict(self, parameters: dict[str, Any] | None = None, composition: Any = None, *,
                product_id: str = "ethylene", max_runtime_s: float = 20.0, _stage=None) -> dict[str, Any]:
        defaults, default_comp = self.defaults_for(product_id)
        merged_params = {**defaults, **(parameters or {})}
        comp = default_comp if composition is None else composition
        raw = self._ensure_model().predict(merged_params, comp, max_runtime_s=max_runtime_s, _stage=_stage)

        products_by_sp = {row["species"]: row["yield_pct"] for row in raw["products"]}
        # Extract toluene as well from raw products or metrics if needed
        btx_benzene = products_by_sp.get("C6H6", 0.0)
        butadiene_yield = products_by_sp.get("C4H6", 0.0)
        metrics = {
            **raw["metrics"],
            "butadiene_yield_pct": float(butadiene_yield),
            "benzene_yield_pct": float(btx_benzene),
        }

        if product_id == "propylene":
            primary = {"key": "propylene_yield_pct", "label": "프로필렌 (C₃H₆) 수율", "value": metrics["propylene_yield_pct"], "unit": "wt%", "basis": "건조 원료 질량 기준"}
            kpis = [
                {"title": "프로필렌 · C₃H₆", "value": metrics["propylene_yield_pct"], "unit": "wt%", "sub": "건조 원료 기준", "key": "propylene_yield_pct"},
                {"title": "에틸렌 · C₂H₄", "value": metrics["ethylene_yield_pct"], "unit": "wt%", "sub": "병산 올레핀", "key": "ethylene_yield_pct"},
                {"title": "원료 소실률", "value": metrics["conversion_pct"], "unit": "%", "sub": "유입 대리성분 기준", "key": "conversion_pct"},
                {"title": "P / E 비", "value": metrics["pe_ratio"], "unit": "", "sub": "프로필렌 / 에틸렌 질량비", "key": "pe_ratio"},
            ]
        elif product_id == "butadiene":
            primary = {"key": "butadiene_yield_pct", "label": "1,3-부타디엔 (C₄H₆) 수율", "value": metrics["butadiene_yield_pct"], "unit": "wt%", "basis": "건조 원료 질량 기준"}
            kpis = [
                {"title": "부타디엔 · C₄H₆", "value": metrics["butadiene_yield_pct"], "unit": "wt%", "sub": "건조 원료 기준", "key": "butadiene_yield_pct"},
                {"title": "에틸렌 · C₂H₄", "value": metrics["ethylene_yield_pct"], "unit": "wt%", "sub": "병산 에틸렌", "key": "ethylene_yield_pct"},
                {"title": "프로필렌 · C₃H₆", "value": metrics["propylene_yield_pct"], "unit": "wt%", "sub": "병산 프로필렌", "key": "propylene_yield_pct"},
                {"title": "원료 소실률", "value": metrics["conversion_pct"], "unit": "%", "sub": "유입 대리성분 기준", "key": "conversion_pct"},
            ]
        elif product_id == "btx":
            primary = {"key": "benzene_yield_pct", "label": "벤젠 (C₆H₆) 수율", "value": metrics["benzene_yield_pct"], "unit": "wt%", "basis": "건조 원료 질량 기준"}
            kpis = [
                {"title": "벤젠 · C₆H₆", "value": metrics["benzene_yield_pct"], "unit": "wt%", "sub": "건조 원료 기준", "key": "benzene_yield_pct"},
                {"title": "에틸렌 · C₂H₄", "value": metrics["ethylene_yield_pct"], "unit": "wt%", "sub": "병산 에틸렌", "key": "ethylene_yield_pct"},
                {"title": "부타디엔 · C₄H₆", "value": metrics["butadiene_yield_pct"], "unit": "wt%", "sub": "병산 부타디엔", "key": "butadiene_yield_pct"},
                {"title": "원료 소실률", "value": metrics["conversion_pct"], "unit": "%", "sub": "유입 대리성분 기준", "key": "conversion_pct"},
            ]
        else:
            primary = {"key": "ethylene_yield_pct", "label": "에틸렌 (C₂H₄) 수율", "value": metrics["ethylene_yield_pct"], "unit": "wt%", "basis": "건조 원료 질량 기준"}
            kpis = [
                {"title": "에틸렌 · C₂H₄", "value": metrics["ethylene_yield_pct"], "unit": "wt%", "sub": "건조 원료 기준", "key": "ethylene_yield_pct"},
                {"title": "프로필렌 · C₃H₆", "value": metrics["propylene_yield_pct"], "unit": "wt%", "sub": "건조 원료 기준", "key": "propylene_yield_pct"},
                {"title": "원료 소실률", "value": metrics["conversion_pct"], "unit": "%", "sub": "유입 대리성분 기준", "key": "conversion_pct"},
                {"title": "P / E 비", "value": metrics["pe_ratio"], "unit": "", "sub": "프로필렌 / 에틸렌 질량비", "key": "pe_ratio"},
            ]

        profile_points = [
            {
                "x": pt["position_m"],
                "temperature_c": pt["temperature_c"],
                "ethylene_yield_pct": pt["ethylene_yield_pct"],
                "propylene_yield_pct": pt["propylene_yield_pct"],
            }
            for pt in raw["profile"]
        ]

        return {
            **raw,
            "model_id": self.model_id,
            "model_name": self.name,
            "product_id": product_id,
            "metrics": metrics,
            "primary_metric": primary,
            "kpis": kpis,
            "chart_profile": {
                "title": "코일 위치에 따른 올레핀 수율 변화",
                "x_label": "코일 위치 (m)",
                "y_label": "wt%",
                "series": [
                    {"key": "ethylene_yield_pct", "label": "에틸렌 (C₂H₄)", "color": "#214e38"},
                    {"key": "propylene_yield_pct", "label": "프로필렌 (C₃H₆)", "color": "#a9bc74"},
                ],
                "points": profile_points,
            },
            "equations": self.equation_summary,
            "reference": self.reference,
            "limitations": list(NAPHTHA_LIMITATIONS),
        }


# ---------------------------------------------------------------------------
# 2. Ethane / Light-Gas Steam Cracking PFR (JetSurF 2.0 real Cantera kinetics)
# ---------------------------------------------------------------------------

ETHANE_DEFAULTS = {
    "inlet_temperature_c": 650.0,
    "cot_c": 840.0,
    "pressure_bar": 1.7,
    "pressure_drop_bar": 0.2,
    "steam_ratio": 0.35,
    "residence_time_s": 0.35,
    "feed_rate_kg_h": 1000.0,
    "tube_diameter_m": 0.10,
}
ETHANE_BOUNDS = {
    "inlet_temperature_c": (450.0, 1000.0),
    "cot_c": (700.0, 1000.0),
    "pressure_bar": (0.5, 6.0),
    "pressure_drop_bar": (0.0, 3.0),
    "steam_ratio": (0.1, 1.5),
    "residence_time_s": (0.05, 1.5),
    "feed_rate_kg_h": (10.0, 10000.0),
    "tube_diameter_m": (0.02, 0.4),
}
ETHANE_FEED_LABELS = {
    "C2H6": "에탄 (C₂H₆)",
    "C3H8": "프로판 (C₃H₈)",
    "CH4": "메탄 (CH₄)",
}
ETHANE_DEFAULT_COMPOSITION = {"C2H6": 92.0, "C3H8": 6.0, "CH4": 2.0}
ETHANE_LIMITATIONS = [
    "Cantera 내장 GRI-Mech 3.0(53성분·325반응) 상세 라디칼 메커니즘을 에탄/프로판 가스 크래킹 PFR에 직접 적분합니다.",
    "C4+ 중질 방향족 및 코킹·벽 열전달 에너지수지는 포함하지 않으며, 선형 온도·압력 프로파일을 사용합니다.",
    "실제 가스 크래커 공장 실측으로 보정되지 않은 공정 검토용 계산 결과입니다.",
]


class EthaneCrackingPFRModel:
    model_id = "ethane_steam_cracking_pfr"
    name = "에탄/LPG 스팀 크래킹 상세 PFR (GRI-Mech 3.0)"
    short_name = "에탄 스팀 크래킹 PFR"
    category = "detailed_kinetics"
    supported_products = ("ethylene",)
    solver_summary = "Cantera 3.2 + SciPy BDF (GRI-Mech 3.0 · 53성분 · 325반응)"
    reference = "GRI-Mech 3.0 (Smith et al., UC Berkeley) — C1–C3 가스 크래킹 상세 PFR"
    equation_summary = "dF/dt = Q·ω, dz/dt = Q/A_c (C₂H₆ → C₂H₄ + H₂ 및 325개 연쇄 라디칼 반응)"
    supports_composition = True

    def __init__(self):
        self.gas = None
        self._mw = None
        self._atoms = None

    def _ensure_gas(self):
        if self.gas is None:
            self.gas = ct.Solution("gri30.yaml")
            self._mw = self.gas.molecular_weights
            self._atoms = np.array(
                [[self.gas.n_atoms(i, el) for i in range(self.gas.n_species)] for el in self.gas.element_names]
            )

    def _check_product(self, product_id: str) -> None:
        if product_id not in self.supported_products:
            raise ValueError("에탄 분해 모델은 에틸렌 수율을 계산합니다. 부타디엔은 C4 반응을 포함하는 나프타 분해 모델을 선택하세요.")

    def schema(self, product_id: str = "ethylene") -> dict[str, Any]:
        self._check_product(product_id)
        return {
            "model_id": self.model_id,
            "name": self.name,
            "short_name": self.short_name,
            "category": self.category,
            "supported_products": list(self.supported_products),
            "solver_summary": self.solver_summary,
            "reference": self.reference,
            "equation_summary": self.equation_summary,
            "supports_composition": True,
            "defaults": dict(ETHANE_DEFAULTS),
            "default_composition": dict(ETHANE_DEFAULT_COMPOSITION),
            "bounds": {k: {"min": v[0], "max": v[1]} for k, v in ETHANE_BOUNDS.items()},
            "feed_components": [
                {"id": sp, "label": lbl, "molecular_weight_kg_kmol": molecular_weight(sp)}
                for sp, lbl in ETHANE_FEED_LABELS.items()
            ],
            "parameter_fields": [
                {"key": "inlet_temperature_c", "label": "입구 온도", "unit": "°C", "type": "number"},
                {"key": "cot_c", "label": "출구 온도 · COT", "unit": "°C", "type": "number"},
                {"key": "pressure_bar", "label": "출구 절대압력", "unit": "bar(a)", "type": "number"},
                {"key": "pressure_drop_bar", "label": "압력차", "unit": "bar", "type": "number"},
                {"key": "steam_ratio", "label": "스팀 / 원료 질량비", "unit": "kg/kg", "type": "number"},
                {"key": "residence_time_s", "label": "체류시간", "unit": "s", "type": "number"},
                {"key": "feed_rate_kg_h", "label": "건조 원료 유량", "unit": "kg/h", "type": "number"},
                {"key": "tube_diameter_m", "label": "관 내경", "unit": "m", "type": "number"},
            ],
            "limitations": list(ETHANE_LIMITATIONS),
        }

    def validate(self, parameters=None, composition=None):
        p = _validate_param_dict(parameters, ETHANE_DEFAULTS, ETHANE_BOUNDS)
        if p["inlet_temperature_c"] > p["cot_c"]:
            raise ValueError("입구 온도가 출구 온도보다 높을 수 없습니다.")
        comp = ETHANE_DEFAULT_COMPOSITION if composition is None else composition
        if isinstance(comp, list):
            normalized: dict[str, Any] = {}
            for row in comp:
                if not isinstance(row, dict) or set(row) != {"species", "weight_pct"}:
                    raise ValueError("조성 행은 species와 weight_pct를 포함해야 합니다.")
                species = row["species"]
                if not isinstance(species, str) or species in normalized:
                    raise ValueError("조성 성분명이 잘못됐거나 중복됐습니다.")
                normalized[species] = row["weight_pct"]
            comp = normalized
        if not isinstance(comp, dict) or not comp:
            raise ValueError("원료 조성은 성분명: 질량% 객체여야 합니다.")
        if set(comp) - set(ETHANE_FEED_LABELS):
            raise ValueError("지원하지 않는 원료 성분: " + ", ".join(sorted(set(comp) - set(ETHANE_FEED_LABELS))))
        feed = {k: _finite_number(v, k) for k, v in comp.items()}
        if any(v < 0 or v > 100 for v in feed.values()) or not math.isclose(sum(feed.values()), 100.0, abs_tol=1e-6):
            raise ValueError("원료 질량% 합은 100%여야 합니다.")
        return p, {k: v for k, v in feed.items() if v > 0}

    def predict(self, parameters=None, composition=None, *, product_id: str = "ethylene", _stage: _TrainStage | None = None) -> dict[str, Any]:
        self._check_product(product_id)
        p, feed = self.validate(parameters, composition)
        self._ensure_gas()
        stage = _stage or _TrainStage()
        started = time.monotonic()
        gas, n = self.gas, self.gas.n_species
        dry_mass = p["feed_rate_kg_h"] / 3600.0
        inlet = np.zeros(n)
        for sp, pct in feed.items():
            idx = gas.species_index(sp)
            inlet[idx] += dry_mass * pct / 100.0 / self._mw[idx]
        h2o_idx = gas.species_index("H2O")
        inlet[h2o_idx] += dry_mass * p["steam_ratio"] / self._mw[h2o_idx]

        area = math.pi * p["tube_diameter_m"] ** 2 / 4.0
        stage_inlet, end = stage.segment(inlet, p["residence_time_s"])

        def state(t, flows):
            if time.monotonic() - started > 15.0:
                raise SimulationBudgetExceeded(15.0, time.monotonic() - started)
            pos = np.maximum(flows, 0.0)
            tot = float(pos.sum())
            frac = stage.position(min(1.0, max(0.0, t / end)))
            temp = p["inlet_temperature_c"] + 273.15 + frac * (p["cot_c"] - p["inlet_temperature_c"])
            pres = 1e5 * (p["pressure_bar"] + (1.0 - frac) * p["pressure_drop_bar"])
            gas.TPX = temp, pres, pos / tot
            beta = ct.gas_constant * temp / pres
            return pos, tot, beta * tot, beta

        def rhs(t, y):
            _, _, q, _ = state(t, y[:n])
            return np.r_[q * gas.net_production_rates, q / area]

        with threadpool_limits(limits=1, user_api="blas"):
            sol = solve_ivp(
                rhs, (0.0, end), np.r_[stage_inlet, 0.0], method="BDF",
                rtol=1e-6, atol=np.r_[np.full(n, inlet.sum() * 1e-13), 1e-10],
                dense_output=True, max_step=end / 30.0,
            )
        if not sol.success or not np.isfinite(sol.y).all():
            raise ValueError("에탄 크래킹 PFR 적분에 실패했습니다.")

        raw_out = sol.y[:n, -1]
        outlet = np.maximum(raw_out, 0.0)
        wet_in = float(inlet @ self._mw)
        wet_out = float(outlet @ self._mw)
        mass_err = 100.0 * (wet_out - wet_in) / wet_in
        before, after = self._atoms @ inlet, self._atoms @ outlet
        el_err = {el: (float(100.0 * (b - a) / a) if a > 1e-20 else 0.0) for el, a, b in zip(gas.element_names, before, after)}
        if abs(mass_err) > 1e-4 or any(abs(v) > 1e-4 for v in el_err.values()):
            raise ValueError("에탄 크래킹 질량·원소 수지가 허용오차를 벗어났습니다.")

        stage.outlet = outlet
        mass_yields = 100.0 * outlet * self._mw / dry_mass
        c2h4_idx = gas.species_index("C2H4")
        h2_idx = gas.species_index("H2")
        ch4_idx = gas.species_index("CH4")
        c2h6_idx = gas.species_index("C2H6")
        c2h2_idx = gas.species_index("C2H2")

        c2h4_y = float(mass_yields[c2h4_idx])
        h2_y = float(mass_yields[h2_idx])
        c2h2_y = float(mass_yields[c2h2_idx])
        ethane_conv = 100.0 * (1.0 - outlet[c2h6_idx] / inlet[c2h6_idx]) if inlet[c2h6_idx] > 0 else 0.0
        ethane_sel = (100.0 * outlet[c2h4_idx] / max(1e-12, inlet[c2h6_idx] - outlet[c2h6_idx])) if inlet[c2h6_idx] > outlet[c2h6_idx] else 0.0

        grid = np.linspace(0.0, end, 61)
        sampled = sol.sol(grid)
        points = []
        for idx_pt, t_val in enumerate(grid):
            f_pt = np.maximum(sampled[:n, idx_pt], 0.0)
            frac = stage.position(t_val / end)
            points.append({
                "x": float(sampled[n, idx_pt]),
                "time_s": float(t_val),
                "temperature_c": float(p["inlet_temperature_c"] + frac * (p["cot_c"] - p["inlet_temperature_c"])),
                "ethylene_yield_pct": float(100.0 * f_pt[c2h4_idx] * self._mw[c2h4_idx] / dry_mass),
                "hydrogen_yield_pct": float(100.0 * f_pt[h2_idx] * self._mw[h2_idx] / dry_mass),
                "methane_yield_pct": float(100.0 * f_pt[ch4_idx] * self._mw[ch4_idx] / dry_mass),
            })

        total_out_mol = float(outlet.sum())
        products_list = []
        for sp, label in [("C2H4", "에틸렌 (C₂H₄)"), ("C2H6", "미반응 에탄 (C₂H₆)"), ("CH4", "메탄 (CH₄)"),
                          ("H2", "수소 (H₂)"), ("C3H8", "미반응 프로판 (C₃H₈)"), ("C2H2", "아세틸렌 (C₂H₂)"), ("CO", "일산화탄소 (CO)")]:
            i = gas.species_index(sp)
            products_list.append({
                "species": sp,
                "label": label,
                "yield_pct": float(mass_yields[i]),
                "mole_fraction_pct": float(100.0 * outlet[i] / total_out_mol),
                "mass_flow_kg_h": float(outlet[i] * self._mw[i] * 3600.0),
            })
        products_list.sort(key=lambda r: r["yield_pct"], reverse=True)

        left, right = stage.position(0.0), stage.position(1.0)
        t_in = p["inlet_temperature_c"] + 273.15 + left * (p["cot_c"] - p["inlet_temperature_c"])
        p_in = 1e5 * (p["pressure_bar"] + (1.0 - left) * p["pressure_drop_bar"])
        t_out = p["inlet_temperature_c"] + 273.15 + right * (p["cot_c"] - p["inlet_temperature_c"])
        p_out = 1e5 * (p["pressure_bar"] + (1.0 - right) * p["pressure_drop_bar"])
        gas.TPX = t_in, p_in, stage_inlet / float(stage_inlet.sum())
        enthalpy_in = float(stage_inlet @ gas.partial_molar_enthalpies)
        gas.TPX = t_out, p_out, outlet / float(outlet.sum())
        enthalpy_out = float(outlet @ gas.partial_molar_enthalpies)
        stage.inlet_enthalpy_kw = enthalpy_in / 1000.0
        stage.outlet_enthalpy_kw = enthalpy_out / 1000.0

        metrics = {
            "ethylene_yield_pct": c2h4_y,
            "hydrogen_yield_pct": h2_y,
            "acetylene_yield_pct": c2h2_y,
            "ethane_conversion_pct": float(ethane_conv),
            "ethylene_molar_selectivity_pct": float(min(100.0, ethane_sel)),
            "coil_length_m": float(sampled[n, -1]),
            "actual_residence_time_s": float(end),
            "enthalpy_change_kw": float((enthalpy_out - enthalpy_in) / 1000.0),
        }

        primary = {"key": "ethylene_yield_pct", "label": "에틸렌 (C₂H₄) 수율", "value": c2h4_y, "unit": "wt%", "basis": "건조 원료 질량 기준"}
        kpis = [
            {"title": "에틸렌 · C₂H₄", "value": c2h4_y, "unit": "wt%", "sub": "건조 원료 기준", "key": "ethylene_yield_pct"},
            {"title": "에탄 전환율", "value": ethane_conv, "unit": "%", "sub": "몰 기준 전환율", "key": "ethane_conversion_pct"},
            {"title": "에틸렌 선택도", "value": metrics["ethylene_molar_selectivity_pct"], "unit": "%", "sub": "전환 에탄 대비 몰비", "key": "ethylene_molar_selectivity_pct"},
            {"title": "수소 · H₂", "value": h2_y, "unit": "wt%", "sub": "탈수소 부생 수율", "key": "hydrogen_yield_pct"},
        ]

        return {
            "status": "completed",
            "model_id": self.model_id,
            "model_name": self.name,
            "product_id": product_id,
            "parameters": p,
            "composition": feed,
            "metrics": metrics,
            "primary_metric": primary,
            "kpis": kpis,
            # Keep all species for balances. The product list below is a display subset.
            "species": [
                {
                    "species": sp,
                    "mass_flow_kg_h": float(outlet[i] * self._mw[i] * 3600.0),
                    "molecular_weight": float(self._mw[i]),
                }
                for i, sp in enumerate(gas.species_names) if outlet[i] > 0
            ],
            "products": products_list,
            "chart_profile": {
                "title": "에탄 크래킹 코일 내부 수율 변화",
                "x_label": "코일 위치 (m)",
                "y_label": "wt%",
                "series": [
                    {"key": "ethylene_yield_pct", "label": "에틸렌 (C₂H₄)", "color": "#214e38"},
                    {"key": "methane_yield_pct", "label": "메탄 (CH₄)", "color": "#a9bc74"},
                    {"key": "hydrogen_yield_pct", "label": "수소 (H₂)", "color": "#c9964a"},
                ],
                "points": points,
            },
            "balance": {
                "inlet_mass_kg_h": wet_in * 3600.0,
                "outlet_mass_kg_h": wet_out * 3600.0,
                "mass_balance_error_pct": mass_err,
                "element_errors_pct": el_err,
                "passed": True,
            },
            "solver": {"method": "SciPy BDF + Cantera GRI-Mech 3.0", "completed": True, "runtime_s": time.monotonic() - started, "nfev": int(sol.nfev)},
            "mechanism": {"name": "GRI-Mech 3.0", "species": n, "reactions": gas.n_reactions},
            "equations": self.equation_summary,
            "reference": self.reference,
            "limitations": list(ETHANE_LIMITATIONS),
            "warnings": [],
            "plant_validated": False,
        }


# ---------------------------------------------------------------------------
# 3. Propane Dehydrogenation (PDH) Catalytic PFR (Pt-Sn/Al2O3 LHHW Kinetics)
# ---------------------------------------------------------------------------

PDH_DEFAULTS = {
    "temperature_c": 610.0,
    "pressure_bar": 1.2,
    "h2_to_propane_ratio": 0.4,
    "whsv_per_h": 3.0,
    "feed_rate_kg_h": 1000.0,
}
PDH_BOUNDS = {
    "temperature_c": (500.0, 680.0),
    "pressure_bar": (0.3, 5.0),
    "h2_to_propane_ratio": (0.0, 2.0),
    "whsv_per_h": (0.5, 20.0),
    "feed_rate_kg_h": (10.0, 50000.0),
}
PDH_SPECIES = ["C3H8", "C3H6", "H2", "C2H4", "CH4"]
PDH_LIMITATIONS = [
    "Pt-Sn/Al₂O₃ 촉매 기반 등온 플러그흐름(PFR) LHHW 가역 속도식과 부반응(열분해·수소화분해)을 연립 적분합니다.",
    "촉매 비활성화(코킹)와 단열 냉각 온도 강하는 포함하지 않으며, 등온 촉매층 기준으로 계산합니다.",
    "실제 상용 PDH 공정(Oleflex/CATOFIN)의 현장 실측으로 보정되지 않은 검토용 모델입니다.",
]


def _pdh_kp_bar(temp_k: float) -> float:
    """Thermodynamic equilibrium constant Kp [bar] for C3H8 <-> C3H6 + H2."""
    # Standard Gibbs energy fit against NIST-JANAF data across 750-1000 K:
    # dG0(T) = 129500 - 134.5 * T [J/mol] -> at 883 K (610 C), Kp ~ 0.233 bar.
    dg = 129500.0 - 134.5 * temp_k
    return math.exp(-dg / (R_GAS * temp_k))


class PropaneDehydrogenationPFRModel:
    model_id = "propane_dehydrogenation_pfr"
    name = "프로판 탈수소화(PDH) 촉매 PFR (Pt-Sn/Al₂O₃)"
    short_name = "프로판 탈수소화(PDH) PFR"
    category = "catalytic_kinetics"
    supported_products = ("propylene",)
    solver_summary = "SciPy BDF 촉매층 PFR 적분 (LHHW 가역 + 부반응)"
    reference = "Lobera et al. (2008) / Bhasin et al. (2001) Pt-Sn/Al₂O₃ PDH LHHW 속도식"
    equation_summary = "C₃H₈ ⇌ C₃H₆ + H₂ (주반응), C₃H₈ → C₂H₄ + CH₄, C₃H₆ + H₂ → C₂H₄ + CH₄"
    supports_composition = False

    def schema(self, product_id: str = "propylene") -> dict[str, Any]:
        return {
            "model_id": self.model_id,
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
                {"key": "temperature_c", "label": "반응 온도", "unit": "°C", "type": "number"},
                {"key": "pressure_bar", "label": "반응 절대압력", "unit": "bar(a)", "type": "number"},
                {"key": "h2_to_propane_ratio", "label": "H₂ / 프로판 몰비", "unit": "mol/mol", "type": "number"},
                {"key": "whsv_per_h", "label": "공간속도 (WHSV)", "unit": "h⁻¹", "type": "number"},
                {"key": "feed_rate_kg_h", "label": "프로판 공급 유량", "unit": "kg/h", "type": "number"},
            ],
            "limitations": list(PDH_LIMITATIONS),
        }

    def predict(self, parameters=None, composition=None, *, product_id: str = "propylene", _stage: _TrainStage | None = None) -> dict[str, Any]:
        p = _validate_param_dict(parameters, PDH_DEFAULTS, PDH_BOUNDS)
        stage = _stage or _TrainStage()
        started = time.monotonic()
        temp_k = p["temperature_c"] + 273.15
        pres = p["pressure_bar"]
        mw_c3h8 = molecular_weight("C3H8")
        mw_c3h6 = molecular_weight("C3H6")

        f_c3h8_0 = (p["feed_rate_kg_h"] / 3600.0) / mw_c3h8  # kmol/s
        f_h2_0 = f_c3h8_0 * p["h2_to_propane_ratio"]
        inlet = np.array([f_c3h8_0, 0.0, f_h2_0, 0.0, 0.0], dtype=float)
        catalyst_mass_kg = p["feed_rate_kg_h"] / p["whsv_per_h"]

        kp1 = _pdh_kp_bar(temp_k)
        # Published-scale Pt-Sn/Al2O3 rate parameters (kmol / (kg_cat * s * bar))
        k1 = 3.2e4 * math.exp(-132000.0 / (R_GAS * temp_k))
        k_ads_c3h6 = 1.4e-2 * math.exp(38000.0 / (R_GAS * temp_k))
        k2 = 1.2e5 * math.exp(-202000.0 / (R_GAS * temp_k))
        k3 = 2.8e3 * math.exp(-172000.0 / (R_GAS * temp_k))

        def rhs(w_cat, f):
            pos = np.maximum(f, 0.0)
            ft = float(pos.sum())
            p_c3h8, p_c3h6, p_h2 = pres * pos[0] / ft, pres * pos[1] / ft, pres * pos[2] / ft
            r1 = k1 * (p_c3h8 - p_c3h6 * p_h2 / kp1) / (1.0 + k_ads_c3h6 * p_c3h6)
            r2 = k2 * p_c3h8
            r3 = k3 * p_c3h6 * math.sqrt(max(p_h2, 0.0))
            return np.array([
                -r1 - r2,        # C3H8
                r1 - r3,         # C3H6
                r1 - r3,         # H2
                r2 + r3,         # C2H4
                r2 + r3,         # CH4
            ], dtype=float)

        stage_inlet, catalyst_mass_kg = stage.segment(inlet, catalyst_mass_kg)
        sol = solve_ivp(rhs, (0.0, catalyst_mass_kg), stage_inlet, method="BDF", rtol=1e-8, atol=1e-14, dense_output=True)
        if not sol.success or not np.isfinite(sol.y).all():
            raise ValueError("PDH 촉매층 PFR 적분에 실패했습니다.")

        outlet = np.maximum(sol.y[:, -1], 0.0)
        stage.outlet = outlet
        balance = _check_balance(PDH_SPECIES, inlet, outlet)
        dry_feed_kg_s = p["feed_rate_kg_h"] / 3600.0

        conversion = 100.0 * (f_c3h8_0 - outlet[0]) / f_c3h8_0
        reacted = max(f_c3h8_0 - outlet[0], 1e-18)
        selectivity = 100.0 * outlet[1] / reacted if f_c3h8_0 > outlet[0] else 0.0
        propylene_yield_wt = 100.0 * (outlet[1] * mw_c3h6) / dry_feed_kg_s
        ethylene_yield_wt = 100.0 * (outlet[3] * molecular_weight("C2H4")) / dry_feed_kg_s

        # Theoretical single-reaction equilibrium conversion for reference
        a_h2 = p["h2_to_propane_ratio"]
        def eq_residual(x):
            tot = 1.0 + a_h2 + x
            return pres * x * (a_h2 + x) / ((1.0 - x) * tot) - kp1
        eq_conv = 100.0 * brentq(eq_residual, 1e-9, 1.0 - 1e-9)

        w_grid = np.linspace(0.0, catalyst_mass_kg, 61)
        sampled = sol.sol(w_grid)
        points = []
        for idx_pt, w_val in enumerate(w_grid):
            f_pt = np.maximum(sampled[:, idx_pt], 0.0)
            points.append({
                "x": float(100.0 * w_val / catalyst_mass_kg),
                "propylene_yield_pct": float(100.0 * f_pt[1] * mw_c3h6 / dry_feed_kg_s),
                "propane_conversion_pct": float(100.0 * (f_c3h8_0 - f_pt[0]) / f_c3h8_0),
                "ethylene_yield_pct": float(100.0 * f_pt[3] * molecular_weight("C2H4") / dry_feed_kg_s),
            })

        metrics = {
            "propylene_yield_pct": float(propylene_yield_wt),
            "propane_conversion_pct": float(conversion),
            "propylene_selectivity_pct": float(min(100.0, selectivity)),
            "equilibrium_conversion_pct": float(eq_conv),
            "ethylene_yield_pct": float(ethylene_yield_wt),
            "catalyst_mass_kg": float(catalyst_mass_kg),
        }

        return {
            "status": "completed",
            "model_id": self.model_id,
            "model_name": self.name,
            "product_id": product_id,
            "parameters": p,
            "composition": {"C3H8": 100.0},
            "metrics": metrics,
            "primary_metric": {"key": "propylene_yield_pct", "label": "프로필렌 (C₃H₆) 질량 수율", "value": metrics["propylene_yield_pct"], "unit": "wt%", "basis": "유입 프로판 질량 기준"},
            "kpis": [
                {"title": "프로필렌 · C₃H₆", "value": metrics["propylene_yield_pct"], "unit": "wt%", "sub": "유입 프로판 질량 기준", "key": "propylene_yield_pct"},
                {"title": "프로판 전환율", "value": metrics["propane_conversion_pct"], "unit": "%", "sub": f"열역학 평형 한계 {eq_conv:.1f}%", "key": "propane_conversion_pct"},
                {"title": "프로필렌 선택도", "value": metrics["propylene_selectivity_pct"], "unit": "%", "sub": "전환 프로판 대비 몰비", "key": "propylene_selectivity_pct"},
                {"title": "에틸렌 부생", "value": metrics["ethylene_yield_pct"], "unit": "wt%", "sub": "열분해·수소화분해 부생", "key": "ethylene_yield_pct"},
            ],
            "products": _build_product_table(PDH_SPECIES, outlet, dry_feed_kg_s),
            "chart_profile": {
                "title": "촉매층 위치에 따른 프로필렌 수율 · 전환율",
                "x_label": "촉매층 위치 (%)",
                "y_label": "% / wt%",
                "series": [
                    {"key": "propylene_yield_pct", "label": "프로필렌 수율 (wt%)", "color": "#214e38"},
                    {"key": "propane_conversion_pct", "label": "프로판 전환율 (%)", "color": "#a9bc74"},
                    {"key": "ethylene_yield_pct", "label": "에틸렌 부생 (wt%)", "color": "#c9964a"},
                ],
                "points": points,
            },
            "balance": balance,
            "solver": {"method": "SciPy BDF (LHHW PFR)", "completed": True, "runtime_s": time.monotonic() - started, "nfev": int(sol.nfev)},
            "equations": self.equation_summary,
            "reference": self.reference,
            "limitations": list(PDH_LIMITATIONS),
            "warnings": [],
            "plant_validated": False,
        }


# ---------------------------------------------------------------------------
# 4. Haber-Bosch Ammonia Synthesis (Temkin-Pyzhev PFR & Equilibrium)
# ---------------------------------------------------------------------------

NH3_DEFAULTS = {
    "inlet_temperature_c": 400.0,
    "outlet_temperature_c": 465.0,
    "pressure_bar": 150.0,
    "h2_to_n2_ratio": 3.0,
    "inert_mole_pct": 2.0,
    "ghsv_per_h": 12000.0,
    "feed_rate_kg_h": 1000.0,
}
NH3_BOUNDS = {
    "inlet_temperature_c": (320.0, 520.0),
    "outlet_temperature_c": (340.0, 560.0),
    "pressure_bar": (50.0, 350.0),
    "h2_to_n2_ratio": (1.5, 4.5),
    "inert_mole_pct": (0.0, 20.0),
    "ghsv_per_h": (2000.0, 40000.0),
    "feed_rate_kg_h": (10.0, 100000.0),
}
NH3_SPECIES = ["N2", "H2", "NH3", "Ar"]


def _nh3_kp_atm(temp_k: float) -> float:
    """Gillespie & Beattie (1930) equilibrium constant for 0.5 N2 + 1.5 H2 <-> NH3 [atm^-1]."""
    log10_kp = (
        -2.691122 * math.log10(temp_k)
        - 5.519265e-5 * temp_k
        + 1.848863e-7 * (temp_k ** 2)
        + 2001.6 / temp_k
        + 2.6899
    )
    return 10.0 ** log10_kp


def _nh3_fugacity_coeffs(temp_k: float, pres_atm: float) -> tuple[float, float, float]:
    """Dyson & Simon (1968) fugacity coefficient correlations for N2, H2, NH3."""
    phi_n2 = (
        0.93431737
        + 0.3101804e-3 * temp_k
        + 0.295896e-3 * pres_atm
        - 0.2707279e-6 * temp_k ** 2
        + 0.4775207e-6 * pres_atm ** 2
    )
    phi_h2 = math.exp(
        math.exp(-3.8402 * (temp_k ** 0.125) + 0.541) * pres_atm
        - math.exp(-0.1263 * (temp_k ** 0.5) - 15.980) * (pres_atm ** 2)
        + 300.0 * math.exp(-0.011901 * temp_k - 5.941) * (math.exp(-pres_atm / 300.0) - 1.0)
    )
    phi_nh3 = (
        0.1438996
        + 2.028538e-3 * temp_k
        - 4.487672e-4 * pres_atm
        - 1.142945e-6 * temp_k ** 2
        + 2.761216e-7 * pres_atm ** 2
    )
    return max(0.5, phi_n2), max(0.5, phi_h2), max(0.3, phi_nh3)


def _nh3_inlet_flows(feed_rate_kg_h: float, h2_n2: float, inert_pct: float) -> np.ndarray:
    y_ar = inert_pct / 100.0
    y_n2 = (1.0 - y_ar) / (1.0 + h2_n2)
    y_h2 = y_n2 * h2_n2
    y_vec = np.array([y_n2, y_h2, 0.0, y_ar], dtype=float)
    mw_vec = np.array([molecular_weight(sp) for sp in NH3_SPECIES], dtype=float)
    avg_mw = float(y_vec @ mw_vec)
    total_kmol_s = (feed_rate_kg_h / 3600.0) / avg_mw
    return total_kmol_s * y_vec


def _nh3_equilibrium_outlet(inlet: np.ndarray, temp_k: float, pres_bar: float) -> np.ndarray:
    pres_atm = pres_bar / 1.01325
    kp = _nh3_kp_atm(temp_k)
    phi_n2, phi_h2, phi_nh3 = _nh3_fugacity_coeffs(temp_k, pres_atm)
    k_phi = phi_nh3 / ((phi_n2 ** 0.5) * (phi_h2 ** 1.5))
    f_n2, f_h2, f_nh3, f_ar = inlet
    xi_max = min(f_n2, f_h2 / 3.0)

    def residual(xi: float) -> float:
        n_n2 = f_n2 - xi
        n_h2 = f_h2 - 3.0 * xi
        n_nh3 = f_nh3 + 2.0 * xi
        n_tot = n_n2 + n_h2 + n_nh3 + f_ar
        p_n2 = pres_atm * n_n2 / n_tot
        p_h2 = pres_atm * n_h2 / n_tot
        p_nh3 = pres_atm * n_nh3 / n_tot
        lhs = k_phi * p_nh3 / ((p_n2 ** 0.5) * (p_h2 ** 1.5))
        return lhs - kp

    xi_eq = brentq(residual, 1e-12 * xi_max, (1.0 - 1e-9) * xi_max)
    return np.array([f_n2 - xi_eq, f_h2 - 3.0 * xi_eq, f_nh3 + 2.0 * xi_eq, f_ar], dtype=float)


class HaberBoschKineticsPFRModel:
    model_id = "haber_bosch_kinetics_pfr"
    name = "하버-보슈 암모니아 합성 촉매 PFR (Temkin-Pyzhev)"
    short_name = "암모니아 합성 촉매 PFR"
    category = "catalytic_kinetics"
    supported_products = ("ammonia",)
    solver_summary = "SciPy BDF 촉매층 PFR 적분 (Dyson-Simon fugacity 보정)"
    reference = "Dyson & Simon (1968), Ind. Eng. Chem. Fundam. 7, 605–610 · Gillespie-Beattie 평형"
    equation_summary = "N₂ + 3 H₂ ⇌ 2 NH₃, r_NH3 = 2k₂[K_a² a_N2 (a_H2³/a_NH3²)^0.5 − (a_NH3²/a_H2³)^0.5]"
    supports_composition = False

    def schema(self, product_id: str = "ammonia") -> dict[str, Any]:
        return {
            "model_id": self.model_id,
            "name": self.name,
            "short_name": self.short_name,
            "category": self.category,
            "supported_products": list(self.supported_products),
            "solver_summary": self.solver_summary,
            "reference": self.reference,
            "equation_summary": self.equation_summary,
            "supports_composition": False,
            "defaults": dict(NH3_DEFAULTS),
            "default_composition": {},
            "bounds": {k: {"min": v[0], "max": v[1]} for k, v in NH3_BOUNDS.items()},
            "feed_components": [],
            "parameter_fields": [
                {"key": "inlet_temperature_c", "label": "촉매층 입구 온도", "unit": "°C", "type": "number"},
                {"key": "outlet_temperature_c", "label": "촉매층 출구 온도", "unit": "°C", "type": "number"},
                {"key": "pressure_bar", "label": "합성 압력", "unit": "bar(a)", "type": "number"},
                {"key": "h2_to_n2_ratio", "label": "H₂ / N₂ 몰비", "unit": "mol/mol", "type": "number"},
                {"key": "inert_mole_pct", "label": "불활성 가스(Ar) 함량", "unit": "mol%", "type": "number"},
                {"key": "ghsv_per_h", "label": "기체 공간속도 (GHSV)", "unit": "h⁻¹", "type": "number"},
                {"key": "feed_rate_kg_h", "label": "합성가스 공급 유량", "unit": "kg/h", "type": "number"},
            ],
            "limitations": [
                "Dyson & Simon (1968) 촉진 철 촉매 Temkin-Pyzhev 속도식과 비이상 기체 퓨개시티 보정을 사용합니다.",
                "촉매층 온도는 입구~출구 선형 프로파일을 사용하며, 단열 열수지·압력강하 및 내부 확산 저항 계수(η)는 고정값(η=0.65)으로 근사합니다.",
                "단일 통과(once-through) 수율이며, 미반응 가스 재순환 루프 전체 수율과 구분됩니다.",
            ],
        }

    def predict(self, parameters=None, composition=None, *, product_id: str = "ammonia", _stage: _TrainStage | None = None) -> dict[str, Any]:
        p = _validate_param_dict(parameters, NH3_DEFAULTS, NH3_BOUNDS)
        stage = _stage or _TrainStage()
        started = time.monotonic()
        inlet = _nh3_inlet_flows(p["feed_rate_kg_h"], p["h2_to_n2_ratio"], p["inert_mole_pct"])
        pres_atm = p["pressure_bar"] / 1.01325
        # Standard volume flow (Nm3/h at 273.15 K, 1 atm): 22.414 Nm3/kmol
        vol_stp_m3_h = float(inlet.sum()) * 3600.0 * 22.414
        bed_volume_m3 = vol_stp_m3_h / p["ghsv_per_h"]
        eta = 0.65  # industrial catalyst effectiveness factor

        def rhs(v_cat, f):
            pos = np.maximum(f, 0.0)
            tot = float(pos.sum())
            frac = stage.position(min(1.0, max(0.0, v_cat / bed_volume_m3)))
            temp_k = p["inlet_temperature_c"] + 273.15 + frac * (p["outlet_temperature_c"] - p["inlet_temperature_c"])
            kp = _nh3_kp_atm(temp_k)
            phi_n2, phi_h2, phi_nh3 = _nh3_fugacity_coeffs(temp_k, pres_atm)
            a_n2 = phi_n2 * pres_atm * pos[0] / tot
            a_h2 = max(1e-9, phi_h2 * pres_atm * pos[1] / tot)
            # Small numerical floor on initial NH3 activity to avoid 0^-1 singularity at z=0
            a_nh3 = max(0.02, phi_nh3 * pres_atm * pos[2] / tot)
            k2 = 8.849e14 * math.exp(-40765.0 / (1.9872 * temp_k)) / 3600.0  # kmol/(m3*s)
            r_nh3 = eta * 2.0 * k2 * (
                (kp ** 2) * a_n2 * math.sqrt((a_h2 ** 3) / (a_nh3 ** 2))
                - math.sqrt((a_nh3 ** 2) / (a_h2 ** 3))
            )
            return np.array([-0.5 * r_nh3, -1.5 * r_nh3, r_nh3, 0.0], dtype=float)

        stage_inlet, bed_volume_m3 = stage.segment(inlet, bed_volume_m3)
        sol = solve_ivp(rhs, (0.0, bed_volume_m3), stage_inlet, method="BDF", rtol=1e-7, atol=1e-13, dense_output=True)
        if not sol.success or not np.isfinite(sol.y).all():
            raise ValueError("암모니아 합성 PFR 적분에 실패했습니다.")

        outlet = np.maximum(sol.y[:, -1], 0.0)
        stage.outlet = outlet
        balance = _check_balance(NH3_SPECIES, inlet, outlet)
        feed_kg_s = p["feed_rate_kg_h"] / 3600.0
        nh3_yield_wt = 100.0 * outlet[2] * molecular_weight("NH3") / feed_kg_s
        n2_conv = 100.0 * (inlet[0] - outlet[0]) / inlet[0]
        nh3_mole_pct = 100.0 * outlet[2] / float(outlet.sum())

        eq_out = _nh3_equilibrium_outlet(inlet, p["outlet_temperature_c"] + 273.15, p["pressure_bar"])
        eq_yield_wt = 100.0 * eq_out[2] * molecular_weight("NH3") / feed_kg_s

        v_grid = np.linspace(0.0, bed_volume_m3, 61)
        sampled = sol.sol(v_grid)
        points = []
        for idx_pt, v_val in enumerate(v_grid):
            f_pt = np.maximum(sampled[:, idx_pt], 0.0)
            points.append({
                "x": float(100.0 * v_val / bed_volume_m3),
                "ammonia_yield_pct": float(100.0 * f_pt[2] * molecular_weight("NH3") / feed_kg_s),
                "n2_conversion_pct": float(100.0 * (inlet[0] - f_pt[0]) / inlet[0]),
                "ammonia_mole_pct": float(100.0 * f_pt[2] / float(f_pt.sum())),
            })

        metrics = {
            "ammonia_yield_pct": float(nh3_yield_wt),
            "n2_conversion_pct": float(n2_conv),
            "ammonia_mole_pct": float(nh3_mole_pct),
            "equilibrium_ammonia_yield_pct": float(eq_yield_wt),
            "catalyst_bed_volume_m3": float(bed_volume_m3),
        }

        return {
            "status": "completed",
            "model_id": self.model_id,
            "model_name": self.name,
            "product_id": product_id,
            "parameters": p,
            "composition": {},
            "metrics": metrics,
            "primary_metric": {"key": "ammonia_yield_pct", "label": "암모니아 (NH₃) 단일통과 수율", "value": metrics["ammonia_yield_pct"], "unit": "wt%", "basis": "유입 합성가스 질량 기준"},
            "kpis": [
                {"title": "암모니아 · NH₃", "value": metrics["ammonia_yield_pct"], "unit": "wt%", "sub": "유입 합성가스 질량 기준", "key": "ammonia_yield_pct"},
                {"title": "출구 NH₃ 몰분율", "value": metrics["ammonia_mole_pct"], "unit": "mol%", "sub": "출구 가스 조성", "key": "ammonia_mole_pct"},
                {"title": "질소(N₂) 전환율", "value": metrics["n2_conversion_pct"], "unit": "%", "sub": "단일 통과 기준", "key": "n2_conversion_pct"},
                {"title": "출구 열역학 평형 한계", "value": metrics["equilibrium_ammonia_yield_pct"], "unit": "wt%", "sub": f"{p['outlet_temperature_c']:g}°C 평형 상한", "key": "equilibrium_ammonia_yield_pct"},
            ],
            "products": _build_product_table(NH3_SPECIES, outlet, feed_kg_s),
            "chart_profile": {
                "title": "촉매층 위치에 따른 암모니아 수율 변화",
                "x_label": "촉매층 위치 (%)",
                "y_label": "wt% / mol%",
                "series": [
                    {"key": "ammonia_yield_pct", "label": "암모니아 질량 수율 (wt%)", "color": "#214e38"},
                    {"key": "ammonia_mole_pct", "label": "암모니아 몰분율 (mol%)", "color": "#a9bc74"},
                ],
                "points": points,
            },
            "balance": balance,
            "solver": {"method": "SciPy BDF (Temkin-Pyzhev PFR)", "completed": True, "runtime_s": time.monotonic() - started, "nfev": int(sol.nfev)},
            "equations": self.equation_summary,
            "reference": self.reference,
            "limitations": self.schema()["limitations"],
            "warnings": [],
            "plant_validated": False,
        }


NH3_EQ_DEFAULTS = {
    "temperature_c": 450.0,
    "pressure_bar": 150.0,
    "h2_to_n2_ratio": 3.0,
    "inert_mole_pct": 2.0,
    "feed_rate_kg_h": 1000.0,
}
NH3_EQ_BOUNDS = {
    "temperature_c": (300.0, 600.0),
    "pressure_bar": (20.0, 400.0),
    "h2_to_n2_ratio": (1.5, 4.5),
    "inert_mole_pct": (0.0, 20.0),
    "feed_rate_kg_h": (10.0, 100000.0),
}


class HaberBoschEquilibriumModel:
    model_id = "haber_bosch_equilibrium"
    name = "암모니아 합성 열역학 평형 모델 (Gillespie-Beattie)"
    short_name = "암모니아 열역학 평형"
    category = "thermodynamic_equilibrium"
    supported_products = ("ammonia",)
    solver_summary = "SciPy Brentq 비이상 퓨개시티 평형 해법"
    reference = "Gillespie & Beattie (1930) + Dyson-Simon (1968) 비이상 퓨개시티 평형"
    equation_summary = "K_p(T) = (φ_NH3 / (φ_N2^0.5 φ_H2^1.5)) · (p_NH3 / (p_N2^0.5 p_H2^1.5))"
    supports_composition = False

    def schema(self, product_id: str = "ammonia") -> dict[str, Any]:
        return {
            "model_id": self.model_id,
            "name": self.name,
            "short_name": self.short_name,
            "category": self.category,
            "supported_products": list(self.supported_products),
            "solver_summary": self.solver_summary,
            "reference": self.reference,
            "equation_summary": self.equation_summary,
            "supports_composition": False,
            "defaults": dict(NH3_EQ_DEFAULTS),
            "default_composition": {},
            "bounds": {k: {"min": v[0], "max": v[1]} for k, v in NH3_EQ_BOUNDS.items()},
            "feed_components": [],
            "parameter_fields": [
                {"key": "temperature_c", "label": "평형 온도", "unit": "°C", "type": "number"},
                {"key": "pressure_bar", "label": "압력", "unit": "bar(a)", "type": "number"},
                {"key": "h2_to_n2_ratio", "label": "H₂ / N₂ 몰비", "unit": "mol/mol", "type": "number"},
                {"key": "inert_mole_pct", "label": "불활성 가스(Ar) 함량", "unit": "mol%", "type": "number"},
                {"key": "feed_rate_kg_h", "label": "합성가스 공급 유량", "unit": "kg/h", "type": "number"},
            ],
            "limitations": [
                "열역학 평형 상한값(무한 체류시간)을 계산하므로, 반응속도 제한이 있는 실제 촉매층 출구 수율보다 높게 나옵니다.",
                "공정 운전 조건 탐색 및 최대 이론 수율 한계 확인용으로 적합합니다.",
            ],
        }

    def predict(
        self,
        parameters=None,
        composition=None,
        *,
        product_id: str = "ammonia",
        include_profile: bool = True,
    ) -> dict[str, Any]:
        p = _validate_param_dict(parameters, NH3_EQ_DEFAULTS, NH3_EQ_BOUNDS)
        started = time.monotonic()
        inlet = _nh3_inlet_flows(p["feed_rate_kg_h"], p["h2_to_n2_ratio"], p["inert_mole_pct"])
        outlet = _nh3_equilibrium_outlet(inlet, p["temperature_c"] + 273.15, p["pressure_bar"])
        balance = _check_balance(NH3_SPECIES, inlet, outlet)
        feed_kg_s = p["feed_rate_kg_h"] / 3600.0
        nh3_yield_wt = 100.0 * outlet[2] * molecular_weight("NH3") / feed_kg_s
        n2_conv = 100.0 * (inlet[0] - outlet[0]) / inlet[0]
        nh3_mole_pct = 100.0 * outlet[2] / float(outlet.sum())

        temps = np.linspace(320.0, 560.0, 49)
        points = []
        for t_c in (temps if include_profile else ()):
            eq_t = _nh3_equilibrium_outlet(inlet, float(t_c) + 273.15, p["pressure_bar"])
            points.append({
                "x": float(t_c),
                "ammonia_yield_pct": float(100.0 * eq_t[2] * molecular_weight("NH3") / feed_kg_s),
                "ammonia_mole_pct": float(100.0 * eq_t[2] / float(eq_t.sum())),
            })

        metrics = {
            "ammonia_yield_pct": float(nh3_yield_wt),
            "n2_conversion_pct": float(n2_conv),
            "ammonia_mole_pct": float(nh3_mole_pct),
            "kp_atm_inv": float(_nh3_kp_atm(p["temperature_c"] + 273.15)),
        }

        return {
            "status": "completed",
            "model_id": self.model_id,
            "model_name": self.name,
            "product_id": product_id,
            "parameters": p,
            "composition": {},
            "metrics": metrics,
            "primary_metric": {"key": "ammonia_yield_pct", "label": "암모니아 (NH₃) 평형 수율 상한", "value": metrics["ammonia_yield_pct"], "unit": "wt%", "basis": "유입 합성가스 질량 기준"},
            "kpis": [
                {"title": "평형 암모니아 · NH₃", "value": metrics["ammonia_yield_pct"], "unit": "wt%", "sub": "열역학 평형 상한", "key": "ammonia_yield_pct"},
                {"title": "평형 NH₃ 몰분율", "value": metrics["ammonia_mole_pct"], "unit": "mol%", "sub": "출구 평형 조성", "key": "ammonia_mole_pct"},
                {"title": "평형 N₂ 전환율", "value": metrics["n2_conversion_pct"], "unit": "%", "sub": "이론 최대 전환율", "key": "n2_conversion_pct"},
                {"title": "운전 압력", "value": p["pressure_bar"], "unit": "bar(a)", "sub": f"{p['temperature_c']:g}°C 평형", "key": "pressure_bar"},
            ],
            "products": _build_product_table(NH3_SPECIES, outlet, feed_kg_s),
            "chart_profile": {
                "title": "온도에 따른 암모니아 평형 수율 곡선",
                "x_label": "온도 (°C)",
                "y_label": "wt% / mol%",
                "series": [
                    {"key": "ammonia_yield_pct", "label": "평형 NH₃ 질량 수율 (wt%)", "color": "#214e38"},
                    {"key": "ammonia_mole_pct", "label": "평형 NH₃ 몰분율 (mol%)", "color": "#a9bc74"},
                ],
                "points": points,
            },
            "balance": balance,
            "solver": {"method": "SciPy Brentq (Gillespie-Beattie Equilibrium)", "completed": True, "runtime_s": time.monotonic() - started},
            "equations": self.equation_summary,
            "reference": self.reference,
            "limitations": self.schema()["limitations"],
            "warnings": [],
            "plant_validated": False,
        }


# ---------------------------------------------------------------------------
# 5. Methanol Synthesis (Vanden Bussche & Froment 1996 PFR & Equilibrium)
# ---------------------------------------------------------------------------

MEOH_DEFAULTS = {
    "temperature_c": 250.0,
    "pressure_bar": 50.0,
    "h2_mole_pct": 72.0,
    "co_mole_pct": 12.0,
    "co2_mole_pct": 6.0,
    "whsv_per_h": 8.0,
    "feed_rate_kg_h": 1000.0,
}
MEOH_BOUNDS = {
    "temperature_c": (180.0, 320.0),
    "pressure_bar": (20.0, 120.0),
    "h2_mole_pct": (30.0, 95.0),
    "co_mole_pct": (0.0, 40.0),
    "co2_mole_pct": (1.0, 40.0),
    "whsv_per_h": (0.1, 30.0),
    "feed_rate_kg_h": (10.0, 100000.0),
}
MEOH_SPECIES = ["CO2", "CO", "H2", "CH3OH", "H2O", "CH4"]


def _meoh_keq(temp_k: float) -> tuple[float, float]:
    """Graaf / Vanden Bussche & Froment (1996) equilibrium constants.
    Returns (K1_star [bar^-2] for CO2+3H2<->CH3OH+H2O, K_rwgs [-] for CO2+H2<->CO+H2O).
    """
    k1_star = 10.0 ** (3066.0 / temp_k - 10.592)
    k_rwgs = 10.0 ** (-2073.0 / temp_k + 2.029)
    return k1_star, k_rwgs


def _meoh_inlet(p: dict[str, Any]) -> np.ndarray:
    y_h2, y_co, y_co2 = p["h2_mole_pct"] / 100.0, p["co_mole_pct"] / 100.0, p["co2_mole_pct"] / 100.0
    if y_h2 + y_co + y_co2 > 1.0 + 1e-9:
        raise ValueError("H₂ + CO + CO₂ 몰분율 합계가 100%를 초과할 수 없습니다.")
    y_ch4 = max(0.0, 1.0 - (y_h2 + y_co + y_co2))
    y_vec = np.array([y_co2, y_co, y_h2, 0.0, 0.0, y_ch4], dtype=float)
    mw_vec = np.array([molecular_weight(sp) for sp in MEOH_SPECIES], dtype=float)
    total_kmol_s = (p["feed_rate_kg_h"] / 3600.0) / float(y_vec @ mw_vec)
    return total_kmol_s * y_vec


def _meoh_equilibrium_outlet(inlet: np.ndarray, temp_k: float, pres_bar: float) -> np.ndarray:
    """Solve both Graaf equilibria on the physically feasible feed interval."""
    k1, k2 = _meoh_keq(temp_k)
    scale = float(inlet.sum())
    co2, co, h2, _, _, methane = inlet / scale

    # Per mole of fresh feed, x is methanol formed and w is water formed.
    # The two reaction extents are x and w-x. Nonnegative species bound both.
    def water(x):
        lo, hi = max(0.0, x - co), min(co2, h2 - 2 * x)
        if hi <= lo:
            return lo

        def rwgs(w):
            return (co - x + w) * w - k2 * (co2 - w) * (h2 - 2 * x - w)

        return brentq(rwgs, lo, hi, xtol=1e-16)

    def residual(x):
        w = water(x)
        # Divide K1 by K2 to avoid a spurious zero when H2 and H2O vanish
        # together at the hydrogen-limited endpoint. Total moles = 1 - 2*x.
        return x * (1 - 2 * x)**2 - (k1 / k2) * pres_bar**2 * (co - x + w) * (h2 - 2 * x - w)**2

    upper = min(co2 + co, h2 / 2, (h2 + co) / 3)
    x = brentq(residual, 0.0, upper, xtol=1e-16)
    w = water(x)
    out = np.array([co2 - w, co - x + w, h2 - 2 * x - w, x, w, methane])
    if not np.isfinite(out).all() or np.any(out[:5] <= 0):
        raise ValueError("메탄올 평형 계산에서 유효한 출구 조성을 구하지 못했습니다.")
    a, b, c, d, e, _ = pres_bar * out / out.sum()
    q1, q2 = d * e / (a * c**3), b * e / (a * c)
    if not (math.isclose(q1, k1, rel_tol=1e-7) and math.isclose(q2, k2, rel_tol=1e-7)):
        raise ValueError("메탄올 합성과 역수성가스전환 평형식의 허용 오차를 충족하지 못했습니다.")
    return out * scale


class MethanolSynthesisPFRModel:
    model_id = "methanol_synthesis_pfr"
    name = "메탄올 합성 촉매 PFR (Vanden Bussche-Froment Cu/ZnO/Al₂O₃)"
    short_name = "메탄올 합성 촉매 PFR"
    category = "catalytic_kinetics"
    supported_products = ("methanol",)
    solver_summary = "SciPy BDF 촉매층 PFR 적분 (CO₂ 수소화 + RWGS LHHW)"
    reference = "Vanden Bussche & Froment (1996), J. Catal. 161, 1–10 · Graaf 평형 상수"
    equation_summary = "CO₂ + 3 H₂ ⇌ CH₃OH + H₂O, CO₂ + H₂ ⇌ CO + H₂O (Cu/ZnO/Al₂O₃ LHHW)"
    supports_composition = False

    def schema(self, product_id: str = "methanol") -> dict[str, Any]:
        return {
            "model_id": self.model_id,
            "name": self.name,
            "short_name": self.short_name,
            "category": self.category,
            "supported_products": list(self.supported_products),
            "solver_summary": self.solver_summary,
            "reference": self.reference,
            "equation_summary": self.equation_summary,
            "supports_composition": False,
            "defaults": dict(MEOH_DEFAULTS),
            "default_composition": {},
            "bounds": {k: {"min": v[0], "max": v[1]} for k, v in MEOH_BOUNDS.items()},
            "feed_components": [],
            "parameter_fields": [
                {"key": "temperature_c", "label": "반응 온도", "unit": "°C", "type": "number"},
                {"key": "pressure_bar", "label": "합성 압력", "unit": "bar(a)", "type": "number"},
                {"key": "h2_mole_pct", "label": "유입 H₂ 몰분율", "unit": "mol%", "type": "number"},
                {"key": "co_mole_pct", "label": "유입 CO 몰분율", "unit": "mol%", "type": "number"},
                {"key": "co2_mole_pct", "label": "유입 CO₂ 몰분율", "unit": "mol%", "type": "number"},
                {"key": "whsv_per_h", "label": "공간속도 (WHSV)", "unit": "h⁻¹", "type": "number"},
                {"key": "feed_rate_kg_h", "label": "합성가스 공급 유량", "unit": "kg/h", "type": "number"},
            ],
            "limitations": [
                "Vanden Bussche & Froment (1996) Cu/ZnO/Al₂O₃ 촉매 속도식을 등온 이상기체 플러그흐름 반응기에 적용합니다.",
                "고압 비이상성 퓨개시티 보정과 발열 냉각 열수지는 포함하지 않으며, 잔여 몰분율은 불활성 메탄(CH₄)으로 처리합니다.",
                "단일 통과 수율이며 미반응 합성가스 재순환 공정 전체 수율과 구분됩니다.",
            ],
        }

    def predict(self, parameters=None, composition=None, *, product_id: str = "methanol", _stage: _TrainStage | None = None) -> dict[str, Any]:
        p = _validate_param_dict(parameters, MEOH_DEFAULTS, MEOH_BOUNDS)
        stage = _stage or _TrainStage()
        started = time.monotonic()
        inlet = _meoh_inlet(p)
        temp_k = p["temperature_c"] + 273.15
        pres = p["pressure_bar"]
        catalyst_mass_kg = p["feed_rate_kg_h"] / p["whsv_per_h"]

        k1_star, k_rwgs = _meoh_keq(temp_k)
        # Bussche & Froment (1996) Table 3 (mol/(kg_cat*s) -> /1000 for kmol/(kg_cat*s))
        k_meoh = 1.07 * math.exp(36696.0 / (R_GAS * temp_k)) * 1e-3
        k_wgs = 1.22e10 * math.exp(-94765.0 / (R_GAS * temp_k)) * 1e-3
        k_ratio_h2o_h2 = 3453.38
        sqrt_k_h2 = 0.499 * math.exp(17197.0 / (R_GAS * temp_k))
        k_h2o = 6.62e-11 * math.exp(124119.0 / (R_GAS * temp_k))

        def rhs(w_cat, f):
            pos = np.maximum(f, 0.0)
            tot = float(pos.sum())
            p_co2, p_co, p_h2, p_meoh, p_h2o = (pres * pos[i] / tot for i in range(5))
            p_h2_safe = max(p_h2, 1e-9)
            denom = 1.0 + k_ratio_h2o_h2 * (p_h2o / p_h2_safe) + sqrt_k_h2 * math.sqrt(p_h2_safe) + k_h2o * p_h2o
            r1 = k_meoh * p_co2 * p_h2 * (1.0 - (p_h2o * p_meoh) / (max(p_h2_safe ** 3 * p_co2, 1e-18) * k1_star)) / (denom ** 3)
            r2 = k_wgs * p_co2 * (1.0 - (p_h2o * p_co) / (max(p_h2_safe * p_co2, 1e-18) * k_rwgs)) / denom
            return np.array([-r1 - r2, r2, -3.0 * r1 - r2, r1, r1 + r2, 0.0], dtype=float)

        stage_inlet, catalyst_mass_kg = stage.segment(inlet, catalyst_mass_kg)
        sol = solve_ivp(rhs, (0.0, catalyst_mass_kg), stage_inlet, method="BDF", rtol=1e-7, atol=1e-13, dense_output=True)
        if not sol.success or not np.isfinite(sol.y).all():
            raise ValueError("메탄올 합성 PFR 적분에 실패했습니다.")

        outlet = np.maximum(sol.y[:, -1], 0.0)
        stage.outlet = outlet
        balance = _check_balance(MEOH_SPECIES, inlet, outlet)
        feed_kg_s = p["feed_rate_kg_h"] / 3600.0
        mw_meoh = molecular_weight("CH3OH")
        meoh_yield_wt = 100.0 * outlet[3] * mw_meoh / feed_kg_s
        cox_in = inlet[0] + inlet[1]
        cox_out = outlet[0] + outlet[1]
        cox_conv = 100.0 * (cox_in - cox_out) / cox_in if cox_in > 0 else 0.0
        meoh_mole_pct = 100.0 * outlet[3] / float(outlet.sum())
        eq_out = _meoh_equilibrium_outlet(inlet, temp_k, pres)
        eq_yield_wt = 100.0 * eq_out[3] * mw_meoh / feed_kg_s

        w_grid = np.linspace(0.0, catalyst_mass_kg, 61)
        sampled = sol.sol(w_grid)
        points = []
        for idx_pt, w_val in enumerate(w_grid):
            f_pt = np.maximum(sampled[:, idx_pt], 0.0)
            points.append({
                "x": float(100.0 * w_val / catalyst_mass_kg),
                "methanol_yield_pct": float(100.0 * f_pt[3] * mw_meoh / feed_kg_s),
                "cox_conversion_pct": float(100.0 * (cox_in - (f_pt[0] + f_pt[1])) / cox_in) if cox_in > 0 else 0.0,
            })

        metrics = {
            "methanol_yield_pct": float(meoh_yield_wt),
            "cox_conversion_pct": float(cox_conv),
            "methanol_mole_pct": float(meoh_mole_pct),
            "equilibrium_methanol_yield_pct": float(eq_yield_wt),
            "catalyst_mass_kg": float(catalyst_mass_kg),
        }

        return {
            "status": "completed",
            "model_id": self.model_id,
            "model_name": self.name,
            "product_id": product_id,
            "parameters": p,
            "composition": {},
            "metrics": metrics,
            "primary_metric": {"key": "methanol_yield_pct", "label": "메탄올 (CH₃OH) 질량 수율", "value": metrics["methanol_yield_pct"], "unit": "wt%", "basis": "유입 합성가스 질량 기준"},
            "kpis": [
                {"title": "메탄올 · CH₃OH", "value": metrics["methanol_yield_pct"], "unit": "wt%", "sub": "유입 합성가스 질량 기준", "key": "methanol_yield_pct"},
                {"title": "CO+CO₂ 전환율", "value": metrics["cox_conversion_pct"], "unit": "%", "sub": "탄소산화물 단일 통과", "key": "cox_conversion_pct"},
                {"title": "출구 CH₃OH 몰분율", "value": metrics["methanol_mole_pct"], "unit": "mol%", "sub": "출구 가스 조성", "key": "methanol_mole_pct"},
                {"title": "열역학 평형 상한", "value": metrics["equilibrium_methanol_yield_pct"], "unit": "wt%", "sub": f"{p['temperature_c']:g}°C 평형 한계", "key": "equilibrium_methanol_yield_pct"},
            ],
            "products": _build_product_table(MEOH_SPECIES, outlet, feed_kg_s),
            "chart_profile": {
                "title": "촉매층 위치에 따른 메탄올 수율 · COx 전환율",
                "x_label": "촉매층 위치 (%)",
                "y_label": "wt% / %",
                "series": [
                    {"key": "methanol_yield_pct", "label": "메탄올 질량 수율 (wt%)", "color": "#214e38"},
                    {"key": "cox_conversion_pct", "label": "CO+CO₂ 전환율 (%)", "color": "#a9bc74"},
                ],
                "points": points,
            },
            "balance": balance,
            "solver": {"method": "SciPy BDF (Bussche-Froment LHHW PFR)", "completed": True, "runtime_s": time.monotonic() - started, "nfev": int(sol.nfev)},
            "equations": self.equation_summary,
            "reference": self.reference,
            "limitations": self.schema()["limitations"],
            "warnings": [],
            "plant_validated": False,
        }


MEOH_EQ_DEFAULTS = {k: v for k, v in MEOH_DEFAULTS.items() if k != "whsv_per_h"}
MEOH_EQ_BOUNDS = {k: v for k, v in MEOH_BOUNDS.items() if k != "whsv_per_h"}


class MethanolEquilibriumModel:
    model_id = "methanol_synthesis_equilibrium"
    name = "메탄올 합성 동시 열역학 평형 모델 (CO/CO₂/H₂)"
    short_name = "메탄올 열역학 평형"
    category = "thermodynamic_equilibrium"
    supported_products = ("methanol",)
    solver_summary = "CO₂ 수소화 + RWGS 동시 평형 해법 (Graaf 상수)"
    reference = "Graaf et al. (1986) / Vanden Bussche & Froment (1996) 동시 화학 평형"
    equation_summary = "K₁*(T) = p_CH3OH·p_H2O / (p_CO2·p_H2³), K_RWGS(T) = p_CO·p_H2O / (p_CO2·p_H2)"
    supports_composition = False

    def schema(self, product_id: str = "methanol") -> dict[str, Any]:
        return {
            "model_id": self.model_id,
            "name": self.name,
            "short_name": self.short_name,
            "category": self.category,
            "supported_products": list(self.supported_products),
            "solver_summary": self.solver_summary,
            "reference": self.reference,
            "equation_summary": self.equation_summary,
            "supports_composition": False,
            "defaults": dict(MEOH_EQ_DEFAULTS),
            "default_composition": {},
            "bounds": {k: {"min": v[0], "max": v[1]} for k, v in MEOH_EQ_BOUNDS.items()},
            "feed_components": [],
            "parameter_fields": [
                {"key": "temperature_c", "label": "평형 온도", "unit": "°C", "type": "number"},
                {"key": "pressure_bar", "label": "합성 압력", "unit": "bar(a)", "type": "number"},
                {"key": "h2_mole_pct", "label": "유입 H₂ 몰분율", "unit": "mol%", "type": "number"},
                {"key": "co_mole_pct", "label": "유입 CO 몰분율", "unit": "mol%", "type": "number"},
                {"key": "co2_mole_pct", "label": "유입 CO₂ 몰분율", "unit": "mol%", "type": "number"},
                {"key": "feed_rate_kg_h", "label": "합성가스 공급 유량", "unit": "kg/h", "type": "number"},
            ],
            "limitations": [
                "메탄올 합성과 역수성가스전환(RWGS)이 완전 평형에 도달했을 때의 이론 상한값을 계산합니다.",
                "촉매 반응속도 및 체류시간 제한은 반영하지 않습니다.",
            ],
        }

    def predict(
        self,
        parameters=None,
        composition=None,
        *,
        product_id: str = "methanol",
        include_profile: bool = True,
    ) -> dict[str, Any]:
        p = _validate_param_dict(parameters, MEOH_EQ_DEFAULTS, MEOH_EQ_BOUNDS)
        started = time.monotonic()
        inlet = _meoh_inlet(p)
        outlet = _meoh_equilibrium_outlet(inlet, p["temperature_c"] + 273.15, p["pressure_bar"])
        balance = _check_balance(MEOH_SPECIES, inlet, outlet)
        feed_kg_s = p["feed_rate_kg_h"] / 3600.0
        mw_meoh = molecular_weight("CH3OH")
        meoh_yield_wt = 100.0 * outlet[3] * mw_meoh / feed_kg_s
        cox_in = inlet[0] + inlet[1]
        cox_conv = 100.0 * (cox_in - (outlet[0] + outlet[1])) / cox_in if cox_in > 0 else 0.0
        meoh_mole_pct = 100.0 * outlet[3] / float(outlet.sum())

        temps = np.linspace(200.0, 310.0, 23)
        points = []
        for t_c in (temps if include_profile else ()):
            eq_t = _meoh_equilibrium_outlet(inlet, float(t_c) + 273.15, p["pressure_bar"])
            points.append({
                "x": float(t_c),
                "methanol_yield_pct": float(100.0 * eq_t[3] * mw_meoh / feed_kg_s),
                "cox_conversion_pct": float(100.0 * (cox_in - (eq_t[0] + eq_t[1])) / cox_in) if cox_in > 0 else 0.0,
            })

        metrics = {
            "methanol_yield_pct": float(meoh_yield_wt),
            "cox_conversion_pct": float(cox_conv),
            "methanol_mole_pct": float(meoh_mole_pct),
        }

        return {
            "status": "completed",
            "model_id": self.model_id,
            "model_name": self.name,
            "product_id": product_id,
            "parameters": p,
            "composition": {},
            "metrics": metrics,
            "primary_metric": {"key": "methanol_yield_pct", "label": "메탄올 (CH₃OH) 평형 수율 상한", "value": metrics["methanol_yield_pct"], "unit": "wt%", "basis": "유입 합성가스 질량 기준"},
            "kpis": [
                {"title": "평형 메탄올 · CH₃OH", "value": metrics["methanol_yield_pct"], "unit": "wt%", "sub": "열역학 평형 상한", "key": "methanol_yield_pct"},
                {"title": "평형 CO+CO₂ 전환율", "value": metrics["cox_conversion_pct"], "unit": "%", "sub": "이론 최대 전환율", "key": "cox_conversion_pct"},
                {"title": "평형 CH₃OH 몰분율", "value": metrics["methanol_mole_pct"], "unit": "mol%", "sub": "출구 평형 조성", "key": "methanol_mole_pct"},
                {"title": "운전 압력", "value": p["pressure_bar"], "unit": "bar(a)", "sub": f"{p['temperature_c']:g}°C 평형", "key": "pressure_bar"},
            ],
            "products": _build_product_table(MEOH_SPECIES, outlet, feed_kg_s),
            "chart_profile": {
                "title": "온도에 따른 메탄올 평형 수율 곡선",
                "x_label": "온도 (°C)",
                "y_label": "wt% / %",
                "series": [
                    {"key": "methanol_yield_pct", "label": "평형 메탄올 수율 (wt%)", "color": "#214e38"},
                    {"key": "cox_conversion_pct", "label": "평형 COx 전환율 (%)", "color": "#a9bc74"},
                ],
                "points": points,
            },
            "balance": balance,
            "solver": {"method": "Coupled Equilibrium (Graaf, Brent)", "completed": True, "runtime_s": time.monotonic() - started},
            "equations": self.equation_summary,
            "reference": self.reference,
            "limitations": self.schema()["limitations"],
            "warnings": [],
            "plant_validated": False,
        }


# ---------------------------------------------------------------------------
# 6. Steam Methane Reforming — Hydrogen & Syngas (Xu-Froment PFR & Cantera Eq)
# ---------------------------------------------------------------------------

SMR_DEFAULTS = {
    "inlet_temperature_c": 550.0,
    "outlet_temperature_c": 850.0,
    "pressure_bar": 20.0,
    "steam_to_carbon_ratio": 3.0,
    "whsv_per_h": 2.0,
    "feed_rate_kg_h": 1000.0,
}
SMR_BOUNDS = {
    "inlet_temperature_c": (450.0, 800.0),
    "outlet_temperature_c": (650.0, 1000.0),
    "pressure_bar": (1.0, 45.0),
    "steam_to_carbon_ratio": (1.5, 6.0),
    "whsv_per_h": (0.2, 15.0),
    "feed_rate_kg_h": (10.0, 100000.0),
}
SMR_SPECIES = ["CH4", "H2O", "CO", "CO2", "H2"]


class SMRKineticsPFRModel:
    model_id = "smr_kinetics_pfr"
    name = "스팀 메탄 개질(SMR) 촉매 PFR (Xu-Froment Ni/MgAl₂O₄)"
    short_name = "스팀 메탄 개질(SMR) PFR"
    category = "catalytic_kinetics"
    supported_products = ("hydrogen",)
    solver_summary = "SciPy BDF 촉매층 PFR 적분 (Xu-Froment 3반응 LHHW)"
    reference = "Xu & Froment (1989), AIChE J. 35(1), 88–96 — Ni/MgAl₂O₄ SMR 속도식"
    equation_summary = "CH₄ + H₂O ⇌ CO + 3 H₂, CO + H₂O ⇌ CO₂ + H₂, CH₄ + 2 H₂O ⇌ CO₂ + 4 H₂"
    supports_composition = False

    def schema(self, product_id: str = "hydrogen") -> dict[str, Any]:
        return {
            "model_id": self.model_id,
            "name": self.name,
            "short_name": self.short_name,
            "category": self.category,
            "supported_products": list(self.supported_products),
            "solver_summary": self.solver_summary,
            "reference": self.reference,
            "equation_summary": self.equation_summary,
            "supports_composition": False,
            "defaults": dict(SMR_DEFAULTS),
            "default_composition": {},
            "bounds": {k: {"min": v[0], "max": v[1]} for k, v in SMR_BOUNDS.items()},
            "feed_components": [],
            "parameter_fields": [
                {"key": "inlet_temperature_c", "label": "개질관 입구 온도", "unit": "°C", "type": "number"},
                {"key": "outlet_temperature_c", "label": "개질관 출구 온도", "unit": "°C", "type": "number"},
                {"key": "pressure_bar", "label": "개질 압력", "unit": "bar(a)", "type": "number"},
                {"key": "steam_to_carbon_ratio", "label": "스팀 / 메탄 몰비 (S/C)", "unit": "mol/mol", "type": "number"},
                {"key": "whsv_per_h", "label": "메탄 기준 공간속도 (WHSV)", "unit": "h⁻¹", "type": "number"},
                {"key": "feed_rate_kg_h", "label": "메탄 공급 유량", "unit": "kg/h", "type": "number"},
            ],
            "limitations": [
                "Xu & Froment (1989) Ni/MgAl₂O₄ 촉매 LHHW 3반응 속도식을 선형 온도 프로파일 PFR에 적용합니다.",
                "실제 개질기 관행에 맞춰 촉매 환원 유지용 미량 수소(CH₄ 대비 2 mol%)를 입구에 포함합니다.",
                "내부 확산 유효인자(η=0.1)를 고정 적용하며, 복사 열전달·에너지수지는 연립하지 않습니다.",
            ],
        }

    def predict(self, parameters=None, composition=None, *, product_id: str = "hydrogen", _stage: _TrainStage | None = None) -> dict[str, Any]:
        p = _validate_param_dict(parameters, SMR_DEFAULTS, SMR_BOUNDS)
        if p["inlet_temperature_c"] > p["outlet_temperature_c"]:
            raise ValueError("입구 온도가 출구 온도보다 높을 수 없습니다.")
        stage = _stage or _TrainStage()
        started = time.monotonic()
        mw_ch4 = molecular_weight("CH4")
        mw_h2 = molecular_weight("H2")
        f_ch4_0 = (p["feed_rate_kg_h"] / 3600.0) / mw_ch4
        f_h2o_0 = f_ch4_0 * p["steam_to_carbon_ratio"]
        f_h2_0 = 0.02 * f_ch4_0  # small industrial recycle H2 for catalyst reduction & rate denominator
        inlet = np.array([f_ch4_0, f_h2o_0, 0.0, 0.0, f_h2_0], dtype=float)
        catalyst_mass_kg = p["feed_rate_kg_h"] / p["whsv_per_h"]
        pres = p["pressure_bar"]
        eta = 0.10  # industrial pellet effectiveness factor

        def rhs(w_cat, f):
            pos = np.maximum(f, 0.0)
            tot = float(pos.sum())
            frac = stage.position(min(1.0, max(0.0, w_cat / catalyst_mass_kg)))
            t_k = p["inlet_temperature_c"] + 273.15 + frac * (p["outlet_temperature_c"] - p["inlet_temperature_c"])
            p_ch4, p_h2o, p_co, p_co2, p_h2 = (pres * pos[i] / tot for i in range(5))
            p_h2_safe = max(p_h2, 1e-6)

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

            den = 1.0 + k_co * p_co + k_h2 * p_h2_safe + k_ch4 * p_ch4 + k_h2o * p_h2o / p_h2_safe
            r1 = eta * (k1 / (p_h2_safe ** 2.5)) * (p_ch4 * p_h2o - (p_h2_safe ** 3) * p_co / ke1) / (den ** 2)
            r2 = eta * (k2 / p_h2_safe) * (p_co * p_h2o - p_h2_safe * p_co2 / ke2) / (den ** 2)
            r3 = eta * (k3 / (p_h2_safe ** 3.5)) * (p_ch4 * (p_h2o ** 2) - (p_h2_safe ** 4) * p_co2 / ke3) / (den ** 2)

            return np.array([
                -r1 - r3,          # CH4
                -r1 - r2 - 2.0 * r3,  # H2O
                r1 - r2,           # CO
                r2 + r3,           # CO2
                3.0 * r1 + r2 + 4.0 * r3,  # H2
            ], dtype=float)

        stage_inlet, catalyst_mass_kg = stage.segment(inlet, catalyst_mass_kg)
        sol = solve_ivp(rhs, (0.0, catalyst_mass_kg), stage_inlet, method="BDF", rtol=1e-7, atol=1e-13, dense_output=True)
        if not sol.success or not np.isfinite(sol.y).all():
            raise ValueError("SMR 촉매층 PFR 적분에 실패했습니다.")

        outlet = np.maximum(sol.y[:, -1], 0.0)
        stage.outlet = outlet
        balance = _check_balance(SMR_SPECIES, inlet, outlet)
        feed_ch4_kg_s = p["feed_rate_kg_h"] / 3600.0
        net_h2_kmol_s = max(0.0, outlet[4] - f_h2_0)
        h2_yield_wt_ch4 = 100.0 * net_h2_kmol_s * mw_h2 / feed_ch4_kg_s  # max theoretical 50.3 wt% of CH4 (4 mol H2 / mol CH4)
        ch4_conv = 100.0 * (f_ch4_0 - outlet[0]) / f_ch4_0
        h2_co_ratio = outlet[4] / outlet[2] if outlet[2] > 1e-12 else 0.0
        dry_total = outlet[0] + outlet[2] + outlet[3] + outlet[4]
        h2_dry_mol_pct = 100.0 * outlet[4] / dry_total if dry_total > 0 else 0.0

        w_grid = np.linspace(0.0, catalyst_mass_kg, 61)
        sampled = sol.sol(w_grid)
        points = []
        for idx_pt, w_val in enumerate(w_grid):
            f_pt = np.maximum(sampled[:, idx_pt], 0.0)
            points.append({
                "x": float(100.0 * w_val / catalyst_mass_kg),
                "hydrogen_yield_pct": float(100.0 * max(0.0, f_pt[4] - f_h2_0) * mw_h2 / feed_ch4_kg_s),
                "methane_conversion_pct": float(100.0 * (f_ch4_0 - f_pt[0]) / f_ch4_0),
            })

        metrics = {
            "hydrogen_yield_pct": float(h2_yield_wt_ch4),
            "methane_conversion_pct": float(ch4_conv),
            "h2_dry_mole_pct": float(h2_dry_mol_pct),
            "syngas_h2_co_ratio": float(h2_co_ratio),
            "hydrogen_production_kg_h": float(net_h2_kmol_s * mw_h2 * 3600.0),
        }

        return {
            "status": "completed",
            "model_id": self.model_id,
            "model_name": self.name,
            "product_id": product_id,
            "parameters": p,
            "composition": {},
            "metrics": metrics,
            "primary_metric": {"key": "hydrogen_yield_pct", "label": "수소 (H₂) 질량 수율", "value": metrics["hydrogen_yield_pct"], "unit": "wt%", "basis": "유입 메탄 질량 기준 (이론 최대 50.3 wt%)"},
            "kpis": [
                {"title": "수소 · H₂ 수율", "value": metrics["hydrogen_yield_pct"], "unit": "wt%", "sub": "유입 CH₄ 질량 기준 (최대 50.3)", "key": "hydrogen_yield_pct"},
                {"title": "메탄 전환율", "value": metrics["methane_conversion_pct"], "unit": "%", "sub": "CH₄ 몰 전환율", "key": "methane_conversion_pct"},
                {"title": "건조 가스 H₂ 농도", "value": metrics["h2_dry_mole_pct"], "unit": "mol%", "sub": "수분 제거 기준", "key": "h2_dry_mole_pct"},
                {"title": "합성가스 H₂ / CO 비", "value": metrics["syngas_h2_co_ratio"], "unit": "", "sub": "출구 몰비", "key": "syngas_h2_co_ratio"},
            ],
            "products": _build_product_table(SMR_SPECIES, outlet, feed_ch4_kg_s, exclude_species={"H2O"}),
            "chart_profile": {
                "title": "개질 촉매층 위치에 따른 수소 수율 · 메탄 전환율",
                "x_label": "촉매층 위치 (%)",
                "y_label": "wt% / %",
                "series": [
                    {"key": "hydrogen_yield_pct", "label": "수소 수율 (wt% of CH₄)", "color": "#214e38"},
                    {"key": "methane_conversion_pct", "label": "메탄 전환율 (%)", "color": "#a9bc74"},
                ],
                "points": points,
            },
            "balance": balance,
            "solver": {"method": "SciPy BDF (Xu-Froment LHHW PFR)", "completed": True, "runtime_s": time.monotonic() - started, "nfev": int(sol.nfev)},
            "equations": self.equation_summary,
            "reference": self.reference,
            "limitations": self.schema()["limitations"],
            "warnings": [],
            "plant_validated": False,
        }


SMR_EQ_DEFAULTS = {
    "temperature_c": 850.0,
    "pressure_bar": 20.0,
    "steam_to_carbon_ratio": 3.0,
    "feed_rate_kg_h": 1000.0,
}
SMR_EQ_BOUNDS = {
    "temperature_c": (500.0, 1050.0),
    "pressure_bar": (1.0, 50.0),
    "steam_to_carbon_ratio": (1.5, 6.0),
    "feed_rate_kg_h": (10.0, 100000.0),
}


class SMREquilibriumModel:
    model_id = "smr_equilibrium"
    name = "스팀 메탄 개질 열역학 평형 모델 (Cantera Gibbs 최소화)"
    short_name = "SMR 열역학 평형 (Cantera)"
    category = "thermodynamic_equilibrium"
    supported_products = ("hydrogen",)
    solver_summary = "Cantera 3.2 Gibbs 자유에너지 최소화 (GRI-Mech 3.0 NASA 열역학)"
    reference = "Cantera 3.2 equilibrate('TP') · GRI-Mech 3.0 NASA7 열역학 데이터"
    equation_summary = "min G(T, P, n) subject to C, H, O 원소 보존 (CH₄, H₂O, CO, CO₂, H₂)"
    supports_composition = False

    def __init__(self):
        self.gas = None
        self._mw = None

    def _ensure_gas(self):
        if self.gas is None:
            full = ct.Solution("gri30.yaml")
            species_objs = [full.species(sp) for sp in SMR_SPECIES]
            self.gas = ct.Solution(thermo="ideal-gas", species=species_objs)
            self._mw = self.gas.molecular_weights

    def schema(self, product_id: str = "hydrogen") -> dict[str, Any]:
        return {
            "model_id": self.model_id,
            "name": self.name,
            "short_name": self.short_name,
            "category": self.category,
            "supported_products": list(self.supported_products),
            "solver_summary": self.solver_summary,
            "reference": self.reference,
            "equation_summary": self.equation_summary,
            "supports_composition": False,
            "defaults": dict(SMR_EQ_DEFAULTS),
            "default_composition": {},
            "bounds": {k: {"min": v[0], "max": v[1]} for k, v in SMR_EQ_BOUNDS.items()},
            "feed_components": [],
            "parameter_fields": [
                {"key": "temperature_c", "label": "평형 온도", "unit": "°C", "type": "number"},
                {"key": "pressure_bar", "label": "개질 압력", "unit": "bar(a)", "type": "number"},
                {"key": "steam_to_carbon_ratio", "label": "스팀 / 메탄 몰비 (S/C)", "unit": "mol/mol", "type": "number"},
                {"key": "feed_rate_kg_h", "label": "메탄 공급 유량", "unit": "kg/h", "type": "number"},
            ],
            "limitations": [
                "Cantera의 Gibbs 자유에너지 최소화로 이상기체 열역학 평형 상한을 계산합니다.",
                "고체 탄소(코크) 석출상과 촉매 속도 제한은 포함하지 않습니다.",
            ],
        }

    def _equilibrate_at(self, temp_c: float, pres_bar: float, sc: float, f_ch4_0: float) -> np.ndarray:
        self._ensure_gas()
        inlet = np.array([f_ch4_0, f_ch4_0 * sc, 0.0, 0.0, 0.0], dtype=float)
        inlet_mass = float(inlet @ self._mw)
        self.gas.TPX = temp_c + 273.15, pres_bar * 1e5, inlet / float(inlet.sum())
        self.gas.equilibrate("TP")
        out_mol_total = inlet_mass / float(self.gas.mean_molecular_weight)
        return out_mol_total * np.asarray(self.gas.X, dtype=float)

    def predict(
        self,
        parameters=None,
        composition=None,
        *,
        product_id: str = "hydrogen",
        include_profile: bool = True,
    ) -> dict[str, Any]:
        p = _validate_param_dict(parameters, SMR_EQ_DEFAULTS, SMR_EQ_BOUNDS)
        self._ensure_gas()
        started = time.monotonic()
        mw_ch4 = float(self._mw[0])
        mw_h2 = float(self._mw[4])
        f_ch4_0 = (p["feed_rate_kg_h"] / 3600.0) / mw_ch4
        inlet = np.array([f_ch4_0, f_ch4_0 * p["steam_to_carbon_ratio"], 0.0, 0.0, 0.0], dtype=float)
        outlet = self._equilibrate_at(p["temperature_c"], p["pressure_bar"], p["steam_to_carbon_ratio"], f_ch4_0)
        balance = _check_balance(SMR_SPECIES, inlet, outlet)

        feed_ch4_kg_s = p["feed_rate_kg_h"] / 3600.0
        h2_yield_wt = 100.0 * outlet[4] * mw_h2 / feed_ch4_kg_s
        ch4_conv = 100.0 * (f_ch4_0 - outlet[0]) / f_ch4_0
        h2_co = outlet[4] / outlet[2] if outlet[2] > 1e-12 else 0.0
        dry_tot = outlet[0] + outlet[2] + outlet[3] + outlet[4]
        h2_dry_mol = 100.0 * outlet[4] / dry_tot if dry_tot > 0 else 0.0

        temps = np.linspace(550.0, 950.0, 41)
        points = []
        for t_c in (temps if include_profile else ()):
            eq_t = self._equilibrate_at(float(t_c), p["pressure_bar"], p["steam_to_carbon_ratio"], f_ch4_0)
            points.append({
                "x": float(t_c),
                "hydrogen_yield_pct": float(100.0 * eq_t[4] * mw_h2 / feed_ch4_kg_s),
                "methane_conversion_pct": float(100.0 * (f_ch4_0 - eq_t[0]) / f_ch4_0),
            })

        metrics = {
            "hydrogen_yield_pct": float(h2_yield_wt),
            "methane_conversion_pct": float(ch4_conv),
            "h2_dry_mole_pct": float(h2_dry_mol),
            "syngas_h2_co_ratio": float(h2_co),
        }

        return {
            "status": "completed",
            "model_id": self.model_id,
            "model_name": self.name,
            "product_id": product_id,
            "parameters": p,
            "composition": {},
            "metrics": metrics,
            "primary_metric": {"key": "hydrogen_yield_pct", "label": "수소 (H₂) 평형 수율 상한", "value": metrics["hydrogen_yield_pct"], "unit": "wt%", "basis": "유입 메탄 질량 기준"},
            "kpis": [
                {"title": "평형 수소 · H₂", "value": metrics["hydrogen_yield_pct"], "unit": "wt%", "sub": "유입 CH₄ 질량 기준", "key": "hydrogen_yield_pct"},
                {"title": "평형 메탄 전환율", "value": metrics["methane_conversion_pct"], "unit": "%", "sub": "Gibbs 최소화 결과", "key": "methane_conversion_pct"},
                {"title": "건조 가스 H₂ 농도", "value": metrics["h2_dry_mole_pct"], "unit": "mol%", "sub": "수분 제거 기준", "key": "h2_dry_mole_pct"},
                {"title": "합성가스 H₂ / CO 비", "value": metrics["syngas_h2_co_ratio"], "unit": "", "sub": "평형 출구 몰비", "key": "syngas_h2_co_ratio"},
            ],
            "products": _build_product_table(SMR_SPECIES, outlet, feed_ch4_kg_s, exclude_species={"H2O"}),
            "chart_profile": {
                "title": "온도에 따른 SMR 수소 평형 수율 곡선",
                "x_label": "온도 (°C)",
                "y_label": "wt% / %",
                "series": [
                    {"key": "hydrogen_yield_pct", "label": "평형 수소 수율 (wt% of CH₄)", "color": "#214e38"},
                    {"key": "methane_conversion_pct", "label": "평형 메탄 전환율 (%)", "color": "#a9bc74"},
                ],
                "points": points,
            },
            "balance": balance,
            "solver": {"method": "Cantera 3.2 equilibrate('TP')", "completed": True, "runtime_s": time.monotonic() - started},
            "equations": self.equation_summary,
            "reference": self.reference,
            "limitations": self.schema()["limitations"],
            "warnings": [],
            "plant_validated": False,
        }


# ---------------------------------------------------------------------------
# 7. Ethylbenzene Dehydrogenation to Styrene (Fe2O3-K2O PFR & Equilibrium)
# ---------------------------------------------------------------------------

EBDH_DEFAULTS = {
    "temperature_c": 620.0,
    "pressure_bar": 1.1,
    "steam_to_eb_molar_ratio": 10.0,
    "whsv_per_h": 0.6,
    "feed_rate_kg_h": 1000.0,
}
EBDH_BOUNDS = {
    "temperature_c": (520.0, 680.0),
    "pressure_bar": (0.3, 3.0),
    "steam_to_eb_molar_ratio": (3.0, 18.0),
    "whsv_per_h": (0.15, 8.0),
    "feed_rate_kg_h": (10.0, 100000.0),
}
EBDH_SPECIES = ["C8H10", "C8H8", "H2", "C6H6", "C2H4", "C7H8", "CH4", "H2O"]


def _ebdh_kp_bar(temp_k: float) -> float:
    """Sheel & Crowe (1969) / Elnashaie et al. (1993) equilibrium constant Kp [bar] for EB <-> SM + H2."""
    return math.exp(15.5408 - 14852.6 / temp_k)


class EthylbenzeneDehydrogenationPFRModel:
    model_id = "ethylbenzene_dehydrogenation_pfr"
    name = "에틸벤젠 탈수소화(EB→SM) 촉매 PFR (Fe₂O₃-K₂O)"
    short_name = "에틸벤젠 탈수소화 PFR"
    category = "catalytic_kinetics"
    supported_products = ("styrene", "btx")
    solver_summary = "SciPy BDF 촉매층 PFR 적분 (Sheel-Crowe / Lee 3반응 속도식)"
    reference = "Sheel & Crowe (1969) / Lee (1974) / Elnashaie et al. (1993) Fe₂O₃-K₂O 촉매 속도식"
    equation_summary = "C₈H₁₀ ⇌ C₈H₈ + H₂ (스티렌), C₈H₁₀ → C₆H₆ + C₂H₄ (벤젠), C₈H₁₀ + H₂ → C₇H₈ + CH₄ (톨루엔)"
    supports_composition = False

    def schema(self, product_id: str = "styrene") -> dict[str, Any]:
        return {
            "model_id": self.model_id,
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
                {"key": "temperature_c", "label": "반응 온도", "unit": "°C", "type": "number"},
                {"key": "pressure_bar", "label": "반응 압력", "unit": "bar(a)", "type": "number"},
                {"key": "steam_to_eb_molar_ratio", "label": "스팀 / 에틸벤젠 몰비", "unit": "mol/mol", "type": "number"},
                {"key": "whsv_per_h", "label": "공간속도 (WHSV)", "unit": "h⁻¹", "type": "number"},
                {"key": "feed_rate_kg_h", "label": "에틸벤젠 공급 유량", "unit": "kg/h", "type": "number"},
            ],
            "limitations": [
                "Fe₂O₃-K₂O 촉매 기반 등온 플러그흐름(PFR) 3반응 속도식으로 스티렌 및 벤젠·톨루엔 부생을 계산합니다.",
                "단열 온도 강하(실제 공정에서는 다단 재가열 필요)와 스팀 개질 부반응은 포함하지 않습니다.",
                "실제 스티렌 공장 운전 데이터로 보정되지 않은 검토용 물리 모델입니다.",
            ],
        }

    def predict(self, parameters=None, composition=None, *, product_id: str = "styrene", _stage: _TrainStage | None = None) -> dict[str, Any]:
        p = _validate_param_dict(parameters, EBDH_DEFAULTS, EBDH_BOUNDS)
        stage = _stage or _TrainStage()
        started = time.monotonic()
        temp_k = p["temperature_c"] + 273.15
        pres = p["pressure_bar"]
        mw_eb = molecular_weight("C8H10")
        mw_sm = molecular_weight("C8H8")
        mw_bz = molecular_weight("C6H6")
        mw_tol = molecular_weight("C7H8")

        f_eb_0 = (p["feed_rate_kg_h"] / 3600.0) / mw_eb
        f_h2o_0 = f_eb_0 * p["steam_to_eb_molar_ratio"]
        inlet = np.array([f_eb_0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, f_h2o_0], dtype=float)
        catalyst_mass_kg = p["feed_rate_kg_h"] / p["whsv_per_h"]

        kp1 = _ebdh_kp_bar(temp_k)
        # Sheel & Crowe (1969) / Lee (1974) kinetic constants already in kmol/(kg_cat*s*bar)
        k1 = math.exp(-0.08539 - 10925.0 / temp_k)
        k2 = math.exp(13.2392 - 25000.0 / temp_k)
        k3 = math.exp(0.2961 - 11000.0 / temp_k)

        def rhs(w_cat, f):
            pos = np.maximum(f, 0.0)
            tot = float(pos.sum())
            p_eb = pres * pos[0] / tot
            p_sm = pres * pos[1] / tot
            p_h2 = pres * pos[2] / tot
            r1 = k1 * (p_eb - p_sm * p_h2 / kp1)
            r2 = k2 * p_eb
            r3 = k3 * p_eb * p_h2
            return np.array([
                -r1 - r2 - r3,  # C8H10 (EB)
                r1,             # C8H8 (SM)
                r1 - r3,        # H2
                r2,             # C6H6
                r2,             # C2H4
                r3,             # C7H8
                r3,             # CH4
                0.0,            # H2O
            ], dtype=float)

        stage_inlet, catalyst_mass_kg = stage.segment(inlet, catalyst_mass_kg)
        sol = solve_ivp(rhs, (0.0, catalyst_mass_kg), stage_inlet, method="BDF", rtol=1e-8, atol=1e-14, dense_output=True)
        if not sol.success or not np.isfinite(sol.y).all():
            raise ValueError("에틸벤젠 탈수소화 PFR 적분에 실패했습니다.")

        outlet = np.maximum(sol.y[:, -1], 0.0)
        stage.outlet = outlet
        balance = _check_balance(EBDH_SPECIES, inlet, outlet)
        dry_feed_kg_s = p["feed_rate_kg_h"] / 3600.0

        eb_conv = 100.0 * (f_eb_0 - outlet[0]) / f_eb_0
        reacted = max(f_eb_0 - outlet[0], 1e-18)
        sm_sel = 100.0 * outlet[1] / reacted if f_eb_0 > outlet[0] else 0.0
        sm_yield_wt = 100.0 * outlet[1] * mw_sm / dry_feed_kg_s
        bz_yield_wt = 100.0 * outlet[3] * mw_bz / dry_feed_kg_s
        tol_yield_wt = 100.0 * outlet[5] * mw_tol / dry_feed_kg_s
        btx_yield_wt = bz_yield_wt + tol_yield_wt

        s_ratio = p["steam_to_eb_molar_ratio"]
        def eq_res(x):
            return pres * (x ** 2) / ((1.0 - x) * (1.0 + s_ratio + x)) - kp1
        eq_conv = 100.0 * brentq(eq_res, 1e-9, 1.0 - 1e-9)

        w_grid = np.linspace(0.0, catalyst_mass_kg, 61)
        sampled = sol.sol(w_grid)
        points = []
        for idx_pt, w_val in enumerate(w_grid):
            f_pt = np.maximum(sampled[:, idx_pt], 0.0)
            points.append({
                "x": float(100.0 * w_val / catalyst_mass_kg),
                "styrene_yield_pct": float(100.0 * f_pt[1] * mw_sm / dry_feed_kg_s),
                "eb_conversion_pct": float(100.0 * (f_eb_0 - f_pt[0]) / f_eb_0),
                "btx_yield_pct": float(100.0 * (f_pt[3] * mw_bz + f_pt[5] * mw_tol) / dry_feed_kg_s),
            })

        metrics = {
            "styrene_yield_pct": float(sm_yield_wt),
            "eb_conversion_pct": float(eb_conv),
            "styrene_selectivity_pct": float(min(100.0, sm_sel)),
            "equilibrium_conversion_pct": float(eq_conv),
            "benzene_yield_pct": float(bz_yield_wt),
            "toluene_yield_pct": float(tol_yield_wt),
            "btx_yield_pct": float(btx_yield_wt),
        }

        if product_id == "btx":
            primary = {"key": "btx_yield_pct", "label": "벤젠·톨루엔 (BTX) 부생 수율", "value": metrics["btx_yield_pct"], "unit": "wt%", "basis": "유입 에틸벤젠 질량 기준"}
            kpis = [
                {"title": "벤젠+톨루엔 부생", "value": metrics["btx_yield_pct"], "unit": "wt%", "sub": "유입 EB 질량 기준", "key": "btx_yield_pct"},
                {"title": "벤젠 · C₆H₆", "value": metrics["benzene_yield_pct"], "unit": "wt%", "sub": "탈알킬 부생", "key": "benzene_yield_pct"},
                {"title": "톨루엔 · C₇H₈", "value": metrics["toluene_yield_pct"], "unit": "wt%", "sub": "수소화분해 부생", "key": "toluene_yield_pct"},
                {"title": "주생성물 스티렌", "value": metrics["styrene_yield_pct"], "unit": "wt%", "sub": "스티렌 수율", "key": "styrene_yield_pct"},
            ]
        else:
            primary = {"key": "styrene_yield_pct", "label": "스티렌 (C₈H₈) 질량 수율", "value": metrics["styrene_yield_pct"], "unit": "wt%", "basis": "유입 에틸벤젠 질량 기준"}
            kpis = [
                {"title": "스티렌 · C₈H₈", "value": metrics["styrene_yield_pct"], "unit": "wt%", "sub": "유입 EB 질량 기준", "key": "styrene_yield_pct"},
                {"title": "에틸벤젠 전환율", "value": metrics["eb_conversion_pct"], "unit": "%", "sub": f"열역학 평형 한계 {eq_conv:.1f}%", "key": "eb_conversion_pct"},
                {"title": "스티렌 선택도", "value": metrics["styrene_selectivity_pct"], "unit": "%", "sub": "전환 EB 대비 몰비", "key": "styrene_selectivity_pct"},
                {"title": "벤젠·톨루엔 부생", "value": metrics["btx_yield_pct"], "unit": "wt%", "sub": "BTX 부생 합계", "key": "btx_yield_pct"},
            ]

        return {
            "status": "completed",
            "model_id": self.model_id,
            "model_name": self.name,
            "product_id": product_id,
            "parameters": p,
            "composition": {},
            "metrics": metrics,
            "primary_metric": primary,
            "kpis": kpis,
            "products": _build_product_table(EBDH_SPECIES, outlet, dry_feed_kg_s, exclude_species={"H2O"}),
            "chart_profile": {
                "title": "촉매층 위치에 따른 스티렌 수율 · 에틸벤젠 전환율",
                "x_label": "촉매층 위치 (%)",
                "y_label": "wt% / %",
                "series": [
                    {"key": "styrene_yield_pct", "label": "스티렌 수율 (wt%)", "color": "#214e38"},
                    {"key": "eb_conversion_pct", "label": "에틸벤젠 전환율 (%)", "color": "#a9bc74"},
                    {"key": "btx_yield_pct", "label": "BTX 부생 (wt%)", "color": "#c9964a"},
                ],
                "points": points,
            },
            "balance": balance,
            "solver": {"method": "SciPy BDF (Sheel-Crowe / Lee PFR)", "completed": True, "runtime_s": time.monotonic() - started, "nfev": int(sol.nfev)},
            "equations": self.equation_summary,
            "reference": self.reference,
            "limitations": self.schema()["limitations"],
            "warnings": [],
            "plant_validated": False,
        }


EBDH_EQ_DEFAULTS = {k: v for k, v in EBDH_DEFAULTS.items() if k != "whsv_per_h"}
EBDH_EQ_BOUNDS = {k: v for k, v in EBDH_BOUNDS.items() if k != "whsv_per_h"}


class EthylbenzeneEquilibriumModel:
    model_id = "ethylbenzene_dehydrogenation_equilibrium"
    name = "에틸벤젠 탈수소화 열역학 평형 모델"
    short_name = "스티렌 열역학 평형"
    category = "thermodynamic_equilibrium"
    supported_products = ("styrene",)
    solver_summary = "SciPy Brentq 가역 평형 해법"
    reference = "Sheel & Crowe (1969) / Elnashaie et al. (1993) C₈H₁₀ ⇌ C₈H₈ + H₂ 열역학 평형"
    equation_summary = "K_p(T) = exp(15.5408 − 14852.6/T) = p_SM · p_H2 / p_EB"
    supports_composition = False

    def schema(self, product_id: str = "styrene") -> dict[str, Any]:
        return {
            "model_id": self.model_id,
            "name": self.name,
            "short_name": self.short_name,
            "category": self.category,
            "supported_products": list(self.supported_products),
            "solver_summary": self.solver_summary,
            "reference": self.reference,
            "equation_summary": self.equation_summary,
            "supports_composition": False,
            "defaults": dict(EBDH_EQ_DEFAULTS),
            "default_composition": {},
            "bounds": {k: {"min": v[0], "max": v[1]} for k, v in EBDH_EQ_BOUNDS.items()},
            "feed_components": [],
            "parameter_fields": [
                {"key": "temperature_c", "label": "평형 온도", "unit": "°C", "type": "number"},
                {"key": "pressure_bar", "label": "반응 압력", "unit": "bar(a)", "type": "number"},
                {"key": "steam_to_eb_molar_ratio", "label": "스팀 / 에틸벤젠 몰비", "unit": "mol/mol", "type": "number"},
                {"key": "feed_rate_kg_h", "label": "에틸벤젠 공급 유량", "unit": "kg/h", "type": "number"},
            ],
            "limitations": [
                "주반응(EB ⇌ SM + H₂)의 이론 평형 상한만 계산하며, 벤젠·톨루엔 부반응과 반응속도 제한은 반영하지 않습니다.",
            ],
        }

    def predict(
        self,
        parameters=None,
        composition=None,
        *,
        product_id: str = "styrene",
        include_profile: bool = True,
    ) -> dict[str, Any]:
        p = _validate_param_dict(parameters, EBDH_EQ_DEFAULTS, EBDH_EQ_BOUNDS)
        started = time.monotonic()
        mw_eb = molecular_weight("C8H10")
        mw_sm = molecular_weight("C8H8")
        f_eb_0 = (p["feed_rate_kg_h"] / 3600.0) / mw_eb
        s_ratio = p["steam_to_eb_molar_ratio"]
        f_h2o_0 = f_eb_0 * s_ratio
        inlet = np.array([f_eb_0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, f_h2o_0], dtype=float)

        def solve_x(t_c: float) -> float:
            kp = _ebdh_kp_bar(t_c + 273.15)
            return brentq(lambda x: p["pressure_bar"] * (x ** 2) / ((1.0 - x) * (1.0 + s_ratio + x)) - kp, 1e-9, 1.0 - 1e-9)

        x_eq = solve_x(p["temperature_c"])
        outlet = np.array([f_eb_0 * (1.0 - x_eq), f_eb_0 * x_eq, f_eb_0 * x_eq, 0.0, 0.0, 0.0, 0.0, f_h2o_0], dtype=float)
        balance = _check_balance(EBDH_SPECIES, inlet, outlet)
        dry_feed_kg_s = p["feed_rate_kg_h"] / 3600.0
        sm_yield_wt = 100.0 * outlet[1] * mw_sm / dry_feed_kg_s

        temps = np.linspace(540.0, 670.0, 27)
        points = []
        for t_c in (temps if include_profile else ()):
            xt = solve_x(float(t_c))
            points.append({
                "x": float(t_c),
                "styrene_yield_pct": float(100.0 * xt * mw_sm / mw_eb),
                "eb_conversion_pct": float(100.0 * xt),
            })

        metrics = {
            "styrene_yield_pct": float(sm_yield_wt),
            "eb_conversion_pct": float(100.0 * x_eq),
            "kp_bar": float(_ebdh_kp_bar(p["temperature_c"] + 273.15)),
        }

        return {
            "status": "completed",
            "model_id": self.model_id,
            "model_name": self.name,
            "product_id": product_id,
            "parameters": p,
            "composition": {},
            "metrics": metrics,
            "primary_metric": {"key": "styrene_yield_pct", "label": "스티렌 (C₈H₈) 평형 수율 상한", "value": metrics["styrene_yield_pct"], "unit": "wt%", "basis": "유입 에틸벤젠 질량 기준"},
            "kpis": [
                {"title": "평형 스티렌 · C₈H₈", "value": metrics["styrene_yield_pct"], "unit": "wt%", "sub": "열역학 평형 상한", "key": "styrene_yield_pct"},
                {"title": "평형 EB 전환율", "value": metrics["eb_conversion_pct"], "unit": "%", "sub": "이론 최대 전환율", "key": "eb_conversion_pct"},
                {"title": "평형 상수 K_p", "value": metrics["kp_bar"], "unit": "bar", "sub": f"{p['temperature_c']:g}°C 기준", "key": "kp_bar"},
                {"title": "스팀 / EB 몰비", "value": p["steam_to_eb_molar_ratio"], "unit": "mol/mol", "sub": "분압 희석 효과", "key": "steam_to_eb_molar_ratio"},
            ],
            "products": _build_product_table(EBDH_SPECIES, outlet, dry_feed_kg_s, exclude_species={"H2O"}),
            "chart_profile": {
                "title": "온도에 따른 스티렌 평형 수율 곡선",
                "x_label": "온도 (°C)",
                "y_label": "wt% / %",
                "series": [
                    {"key": "styrene_yield_pct", "label": "평형 스티렌 수율 (wt%)", "color": "#214e38"},
                    {"key": "eb_conversion_pct", "label": "평형 EB 전환율 (%)", "color": "#a9bc74"},
                ],
                "points": points,
            },
            "balance": balance,
            "solver": {"method": "SciPy Brentq (EB Dehydrogenation Equilibrium)", "completed": True, "runtime_s": time.monotonic() - started},
            "equations": self.equation_summary,
            "reference": self.reference,
            "limitations": self.schema()["limitations"],
            "warnings": [],
            "plant_validated": False,
        }


# ---------------------------------------------------------------------------
# Registry Factory (cached singleton instances)
# ---------------------------------------------------------------------------

MODEL_CLASSES: dict[str, type] = {
    "naphtha_steam_cracking_pfr": NaphthaCrackingAdapter,
    "ethane_steam_cracking_pfr": EthaneCrackingPFRModel,
    "propane_dehydrogenation_pfr": PropaneDehydrogenationPFRModel,
    "haber_bosch_kinetics_pfr": HaberBoschKineticsPFRModel,
    "haber_bosch_equilibrium": HaberBoschEquilibriumModel,
    "methanol_synthesis_pfr": MethanolSynthesisPFRModel,
    "methanol_synthesis_equilibrium": MethanolEquilibriumModel,
    "smr_kinetics_pfr": SMRKineticsPFRModel,
    "smr_equilibrium": SMREquilibriumModel,
    "ethylbenzene_dehydrogenation_pfr": EthylbenzeneDehydrogenationPFRModel,
    "ethylbenzene_dehydrogenation_equilibrium": EthylbenzeneEquilibriumModel,
}

_MODEL_CACHE: dict[str, Any] = {}
_EXTRA_LOADED = False


def _wrap_with_reactor_type(cls: type, reactor_type: str) -> None:
    if getattr(cls, "_reactor_type_wrapped", False):
        return
    orig_schema = cls.schema
    orig_predict = cls.predict
    accepts_profile = "include_profile" in inspect.signature(orig_predict).parameters

    def schema_with_rt(self, *args, **kwargs):
        data = orig_schema(self, *args, **kwargs)
        if isinstance(data, dict) and not data.get("reactor_type"):
            data["reactor_type"] = reactor_type
        return data

    def predict_with_rt(self, *args, **kwargs):
        if not accepts_profile:
            kwargs.pop("include_profile", None)
        data = orig_predict(self, *args, **kwargs)
        if isinstance(data, dict) and not data.get("reactor_type"):
            data["reactor_type"] = reactor_type
        return data

    cls.schema = schema_with_rt
    cls.predict = predict_with_rt
    cls._accepts_include_profile = accepts_profile
    cls._reactor_type_wrapped = True


def _callable_accepts_include_profile(model: Any) -> bool:
    if "predict" in getattr(model, "__dict__", {}):
        params = inspect.signature(model.predict).parameters
        return "include_profile" in params or any(
            p.kind == inspect.Parameter.VAR_KEYWORD for p in params.values()
        )
    return bool(getattr(type(model), "_accepts_include_profile", False))


def predict_model(
    model: Any,
    parameters: dict[str, Any] | None = None,
    composition: Any = None,
    *,
    product_id: str,
    include_profile: bool = True,
) -> dict[str, Any]:
    """Call model.predict with include_profile=False only when the callable accepts it."""
    if not include_profile and _callable_accepts_include_profile(model):
        return model.predict(parameters, composition, product_id=product_id, include_profile=False)
    return model.predict(parameters, composition, product_id=product_id)


def _ensure_all_models():
    global _EXTRA_LOADED
    if not _EXTRA_LOADED:
        from .reactor_models import EXTRA_MODEL_CLASSES
        MODEL_CLASSES.update(EXTRA_MODEL_CLASSES)
        # Ensure all model classes expose reactor_type on class, schema(), and predict()
        for mid, cls in MODEL_CLASSES.items():
            rt = getattr(cls, "reactor_type", None) or ("EQUILIBRIUM" if "equilibrium" in mid else "PFR")
            cls.reactor_type = rt
            _wrap_with_reactor_type(cls, rt)
        _EXTRA_LOADED = True


def get_all_model_ids() -> list[str]:
    _ensure_all_models()
    return list(MODEL_CLASSES)


def get_model(model_id: str):
    _ensure_all_models()
    if model_id not in MODEL_CLASSES:
        raise ValueError(f"지원하지 않는 예측 모델입니다: {model_id}")
    if model_id not in _MODEL_CACHE:
        _MODEL_CACHE[model_id] = MODEL_CLASSES[model_id]()
    return _MODEL_CACHE[model_id]
