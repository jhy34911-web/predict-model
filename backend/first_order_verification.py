"""Isolated forward first-order analytical reference, not naphtha yield kinetics."""
from __future__ import annotations

import hashlib
import math
from pathlib import Path
from numbers import Real

import cantera as ct
import numpy as np
from scipy.integrate import solve_ivp

from .naphtha_model import MECHANISM

DEFAULTS = {"temperature_c": 850.0, "volume_m3": 0.1, "volumetric_flow_m3_s": 0.5,
            "pressure_bar": 1.01325, "reactant_mole_fraction": 0.1}
BOUNDS = {"temperature_c": (400, 1100), "volume_m3": (1e-6, 100), "volumetric_flow_m3_s": (1e-6, 100),
          "pressure_bar": (.05, 10), "reactant_mole_fraction": (1e-8, 1)}


def _gas_and_digest():
    payload = Path(MECHANISM).read_bytes()
    return ct.Solution(yaml=payload.decode("utf-8")), hashlib.sha256(payload).hexdigest()


def _eligible(gas):
    entries = []
    for index, reaction in enumerate(gas.reactions()):
        if len(reaction.reactants) != 1 or next(iter(reaction.reactants.values())) != 1:
            continue
        if getattr(reaction, "third_body", None) is not None or reaction.orders:
            continue
        if not isinstance(reaction.rate, ct.ArrheniusRate):
            continue
        if reaction.rate.pre_exponential_factor <= 0:
            continue
        entries.append({"reaction_index": index, "equation": reaction.equation,
                        "reactant": next(iter(reaction.reactants)),
                        "A_per_s": float(reaction.rate.pre_exponential_factor),
                        "b": float(reaction.rate.temperature_exponent),
                        "Ea_j_mol": float(reaction.rate.activation_energy / 1000),
                        "source_reaction_is_reversible": bool(reaction.reversible)})
    return entries


def first_order_catalog():
    gas, digest = _gas_and_digest()
    entries = _eligible(gas)
    default = next(row for row in entries if row["reactant"] == "cC6H12" and "C6H12" in row["equation"] and row["A_per_s"] == 5.01e16)
    return {"defaults": {**DEFAULTS, "reaction_index": default["reaction_index"]}, "default_reaction": default,
            "reactions": entries, "bounds": {name: {"min": bound[0], "max": bound[1]} for name, bound in BOUNDS.items()},
            "scope": "A published unimolecular forward rate, isolated at constant T and Q. Reverse/other reactions and expansion deliberately omitted.",
            "formula": "k=A*T^b*exp(-Ea/(R*T)); tau=V/Q; X=1-exp(-k*tau)",
            "mechanism_sha256": digest}


def verify_first_order(parameters=None):
    if parameters is None:
        parameters = {}
    if not isinstance(parameters, dict) or set(parameters) - (set(DEFAULTS) | {"reaction_index"}):
        raise ValueError("지원하지 않는 1차 검산 입력입니다.")
    catalog = first_order_catalog()
    p = {**catalog["defaults"], **parameters}
    for name, (lower, upper) in BOUNDS.items():
        value = p[name]
        if isinstance(value, bool) or not isinstance(value, Real) or not math.isfinite(value) or not lower <= value <= upper:
            raise ValueError(f"{name}은 {lower:g}~{upper:g} 범위의 유한한 숫자여야 합니다.")
        p[name] = float(value)
    if isinstance(p["reaction_index"], bool) or not isinstance(p["reaction_index"], int):
        raise ValueError("reaction_index는 정수여야 합니다.")
    selected = next((row for row in catalog["reactions"] if row["reaction_index"] == p["reaction_index"]), None)
    if selected is None:
        raise ValueError("단일 분자 1차 반응만 별도 해석해와 비교할 수 있습니다.")
    temperature = p["temperature_c"] + 273.15
    k = selected["A_per_s"] * temperature**selected["b"] * math.exp(-selected["Ea_j_mol"] / ((ct.gas_constant / 1000) * temperature))
    tau = p["volume_m3"] / p["volumetric_flow_m3_s"]
    if not math.isfinite(k) or k * tau > 1e6:
        raise ValueError("검산 반응의 k*tau가 너무 큽니다. 더 낮은 온도나 짧은 체류시간을 사용하세요.")
    initial_concentration = p["reactant_mole_fraction"] * p["pressure_bar"] * 1e5 / ((ct.gas_constant / 1000) * temperature)
    analytical = -math.expm1(-k * tau)
    # Integrate conversion itself: subtracting C/C0 from one erases physically
    # tiny positive conversions through floating-point cancellation.
    solution = solve_ivp(lambda t, x: k * (1 - x), (0, tau), [0.0], method="Radau",
                         jac=np.array([[-k]]), rtol=1e-10, atol=1e-13, dense_output=True)
    if not solution.success or not np.isfinite(solution.y).all():
        raise ValueError("1차 검산 적분에 실패했습니다.")
    numerical = float(solution.y[0, -1])
    error_pp = abs(numerical - analytical) * 100
    points = np.linspace(0, tau, 41)
    return {"status": "completed", "parameters": p, "reaction": selected,
            "temperature_k": temperature, "rate_constant_per_s": k, "residence_time_s": tau,
            "initial_concentration_mol_m3": initial_concentration, "initial_rate_mol_m3_s": k * initial_concentration,
            "analytical_conversion_pct": 100 * analytical, "numerical_conversion_pct": 100 * numerical,
            "absolute_error_pp": error_pp, "passed": error_pp < 1e-6,
            "profile": [{"time_s": float(t), "analytical_conversion_pct": float(-100 * math.expm1(-k*t)),
                         "numerical_conversion_pct": float(100 * solution.sol(t)[0])} for t in points],
            "mechanism_sha256": catalog["mechanism_sha256"],
            "assumptions": ["Forward-only published unimolecular rate; source reverse reaction intentionally omitted.",
                            "Constant temperature and volumetric flow; tau=V/Q; no product-flow expansion.",
                            "This verifies an isolated first-order calculation, not the detailed naphtha product yields."]}


catalog = first_order_catalog
verify = verify_first_order
