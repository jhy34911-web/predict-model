"""Ideal-gas, prescribed-temperature naphtha-surrogate plug-flow reactor.

Flows are kmol/s internally; Cantera uses J/kmol.  This is a detailed kinetic
engineering calculation, not a calibrated plant model or primary-only model.
"""
from __future__ import annotations

import hashlib
import json
import math
import threading
import time
from numbers import Real
from pathlib import Path

import cantera as ct
import numpy as np
from scipy.integrate import solve_ivp
from threadpoolctl import threadpool_limits

ROOT = Path(__file__).resolve().parents[1]
LOADED_CODE_SHA256 = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
MECHANISM = ROOT / "data/mechanisms/jetsurf2.yaml"
DEFAULTS = {
    "inlet_temperature_c": 700.0, "cot_c": 850.0,
    "pressure_bar": 1.01325, "pressure_drop_bar": 0.0,
    "steam_ratio": 0.6, "residence_time_s": 0.25,
    "feed_rate_kg_h": 1000.0, "tube_diameter_m": 0.08,
    "coil_length_m": 65.2441, "reactor_basis": "residence_time",
}
BOUNDS = {
    "inlet_temperature_c": (400.0, 1100.0), "cot_c": (650.0, 1100.0),
    "pressure_bar": (0.05, 10.0), "pressure_drop_bar": (0.0, 5.0),
    "steam_ratio": (0.0, 2.0), "residence_time_s": (0.01, 2.0),
    "feed_rate_kg_h": (1.0, 10000.0), "tube_diameter_m": (0.005, 0.5),
    "coil_length_m": (0.01, 500.0),
}
FEED_LABELS = {
    "NC5H12": "n-펜탄", "NC6H14": "n-헥산", "NC7H16": "n-헵탄",
    "NC8H18": "n-옥탄", "cC6H12": "사이클로헥산", "C6H5CH3": "톨루엔",
    "C6H6": "벤젠", "C6H12": "1-헥센",
}
DEFAULT_COMPOSITION = {"NC5H12": 10.0, "NC6H14": 30.0, "NC7H16": 35.0, "cC6H12": 15.0, "C6H5CH3": 10.0}
PRODUCTS = {"C2H4": "에틸렌", "C3H6": "프로필렌", "CH4": "메탄", "H2": "수소", "C2H6": "에탄", "C2H2": "아세틸렌", "C4H6": "부타디엔", "C6H6": "벤젠"}
LIMITATIONS = [
    "JetSurF 2.0 상세 반응에는 2차·라디칼·역반응이 포함됩니다. 일차 분해만의 모델이 아닙니다.",
    "나프타를 지원되는 8개 실제 분자의 질량 조성으로 근사합니다. C5+ 이소파라핀과 전체 PIONA 매핑은 지원하지 않습니다.",
    "온도·압력은 입력한 선형 프로파일입니다. 벽 열전달·에너지수지·압력강하 운동량수지를 연립해 풀지 않습니다.",
    "원본 메커니즘의 기준 압력은 약 1 atm입니다. 입력 허용 범위가 검증된 압력 범위는 아닙니다.",
    "독립 나프타 실측자료로 검증하거나 계수를 학습한 모델이 아닙니다. 공장 정확도·MAE는 확인되지 않았습니다.",
    "수율은 생성 성분 출구 질량유량/건조 원료 유입 질량유량입니다. 유입 스팀을 포함한 합계를 100%로 정규화하지 않습니다.",
]


class SimulationBudgetExceeded(RuntimeError):
    def __init__(self, budget_s: float, elapsed_s: float):
        self.budget_s, self.elapsed_s = budget_s, elapsed_s
        super().__init__(f"PFR 계산 시간 한도 {budget_s:g}초를 초과했습니다. 미완료 수율은 반환하지 않습니다.")


def _number(value, name: str) -> float:
    if isinstance(value, bool) or not isinstance(value, Real) or not math.isfinite(value):
        raise ValueError(f"{name}은 유한한 숫자여야 합니다.")
    return float(value)


def validate_inputs(parameters=None, composition=None):
    if parameters is None:
        parameters = {}
    if not isinstance(parameters, dict):
        raise ValueError("parameters는 객체여야 합니다.")
    unknown = set(parameters) - set(DEFAULTS)
    if unknown:
        raise ValueError("지원하지 않는 입력: " + ", ".join(sorted(unknown)))
    p = {**DEFAULTS, **parameters}
    for name, (lower, upper) in BOUNDS.items():
        p[name] = _number(p[name], name)
        if not lower <= p[name] <= upper:
            raise ValueError(f"{name} 허용 범위는 {lower:g}~{upper:g}입니다.")
    if p["reactor_basis"] not in ("residence_time", "fixed_geometry"):
        raise ValueError("reactor_basis는 residence_time 또는 fixed_geometry여야 합니다.")
    if p["inlet_temperature_c"] > p["cot_c"]:
        raise ValueError("입구 온도가 출구 온도보다 높을 수 없습니다.")
    if p["pressure_bar"] + p["pressure_drop_bar"] > 10:
        raise ValueError("입구 절대압력이 10 bar를 초과합니다.")
    if composition is None:
        composition = DEFAULT_COMPOSITION
    if isinstance(composition, list):
        normalized = {}
        for entry in composition:
            if not isinstance(entry, dict) or set(entry) != {"species", "weight_pct"}:
                raise ValueError("조성 행은 species와 weight_pct를 포함해야 합니다.")
            species = entry["species"]
            if not isinstance(species, str) or species in normalized:
                raise ValueError("조성 성분명이 잘못됐거나 중복됐습니다.")
            normalized[species] = entry["weight_pct"]
        composition = normalized
    if not isinstance(composition, dict) or not composition:
        raise ValueError("원료 조성은 성분명: 질량% 객체여야 합니다.")
    if set(composition) - set(FEED_LABELS):
        raise ValueError("지원하지 않는 원료 성분: " + ", ".join(sorted(set(composition) - set(FEED_LABELS))))
    feed = {name: _number(value, name) for name, value in composition.items()}
    if any(value < 0 or value > 100 for value in feed.values()):
        raise ValueError("질량%는 0~100이어야 합니다.")
    if not math.isclose(sum(feed.values()), 100.0, abs_tol=1e-7):
        raise ValueError("원료 질량% 합은 정확히 100이어야 합니다.")
    return p, {name: value for name, value in feed.items() if value > 0}


class NaphthaCrackingModel:
    def __init__(self, mechanism: str | Path = MECHANISM):
        self.mechanism = Path(mechanism)
        # Parse and identify exactly the same bytes, including during editing.
        # Reading a filename in Cantera and hashing it afterwards can identify
        # a different revision when the file changes between those operations.
        mechanism_bytes = self.mechanism.read_bytes()
        self.file_sha256 = hashlib.sha256(mechanism_bytes).hexdigest()
        self.gas = ct.Solution(yaml=mechanism_bytes.decode("utf-8"))
        metadata_path = self.mechanism.with_name("metadata.json")
        self.metadata = json.loads(metadata_path.read_text()) if metadata_path.exists() else {}
        self._lock = threading.RLock()
        self._mw = self.gas.molecular_weights
        self._atoms = np.array([[self.gas.n_atoms(i, element) for i in range(self.gas.n_species)] for element in self.gas.element_names])

    def catalog(self):
        return {
            "model": {"name": "나프타 스팀 크래킹 PFR", "version": "1.0.0", "plant_validated": False},
            "defaults": DEFAULTS, "default_composition": DEFAULT_COMPOSITION,
            "bounds": {key: {"min": value[0], "max": value[1]} for key, value in BOUNDS.items()},
            "feed_components": [{"id": name, "label": label, "molecular_weight_kg_kmol": float(self._mw[self.gas.species_index(name)])} for name, label in FEED_LABELS.items()],
            "mechanism": {"name": self.metadata.get("name", "JetSurF 2.0"), "species": self.gas.n_species, "reactions": self.gas.n_reactions, "sha256": self.file_sha256,
                          "cantera_version": ct.__version__, "reference_pressure_bar": 1.01325, "source": self.metadata},
            "parameter_units": {"inlet_temperature_c": "°C", "cot_c": "°C", "pressure_bar": "bar(a), outlet", "pressure_drop_bar": "bar, inlet minus outlet", "steam_ratio": "kg steam / kg dry feed", "residence_time_s": "s", "feed_rate_kg_h": "kg dry feed/h", "tube_diameter_m": "m", "coil_length_m": "m"},
            "limitations": LIMITATIONS,
        }

    def _inlet(self, p, feed):
        result = np.zeros(self.gas.n_species)
        dry_mass_kg_s = p["feed_rate_kg_h"] / 3600
        for name, percent in feed.items():
            i = self.gas.species_index(name)
            result[i] += dry_mass_kg_s * percent / 100 / self._mw[i]
        water = self.gas.species_index("H2O")
        result[water] += dry_mass_kg_s * p["steam_ratio"] / self._mw[water]
        return result

    def _system(self, p, inlet, budget_s=20.0, started=None):
        """Return RHS/Jacobian for independent finite-difference verification."""
        gas, n = self.gas, self.gas.n_species
        started = time.monotonic() if started is None else started
        area = math.pi * p["tube_diameter_m"]**2 / 4
        fixed = p["reactor_basis"] == "fixed_geometry"
        end = p["coil_length_m"] if fixed else p["residence_time_s"]
        def state(coordinate, flows):
            if time.monotonic() - started > budget_s:
                raise SimulationBudgetExceeded(budget_s, time.monotonic() - started)
            positive = np.maximum(flows, 0)
            total = float(positive.sum())
            if total <= 0 or not math.isfinite(total):
                raise ValueError("총 몰유량이 양수가 아닙니다.")
            fraction = min(1.0, max(0.0, coordinate / end))
            temperature = p["inlet_temperature_c"] + 273.15 + fraction * (p["cot_c"] - p["inlet_temperature_c"])
            pressure = 1e5 * (p["pressure_bar"] + (1 - fraction) * p["pressure_drop_bar"])
            gas.TPX = temperature, pressure, positive / total
            beta = ct.gas_constant * temperature / pressure
            return positive, total, beta * total, beta
        def rhs(coordinate, values):
            _, _, q, _ = state(coordinate, values[:n])
            if fixed:
                return np.r_[area * gas.net_production_rates, area / q]
            return np.r_[q * gas.net_production_rates, q / area]
        def jac(coordinate, values):
            positive, total, q, beta = state(coordinate, values[:n])
            derivative = gas.net_production_rates_ddCi
            if hasattr(derivative, "toarray"):
                derivative = derivative.toarray()
            derivative = np.asarray(derivative)
            y = positive / total
            chain = derivative - (derivative @ y)[:, None]
            result = np.zeros((n + 1, n + 1))
            if fixed:
                result[:n, :n] = area / q * chain
                result[n, :n] = -area * beta / q**2
            else:
                result[:n, :n] = chain + (beta * gas.net_production_rates)[:, None]
                result[n, :n] = beta / area
            # max(F,0) is locally constant for negative Newton trial flows.
            # At exactly zero use the admissible right-hand derivative.
            result[:, :n] *= (values[:n] >= 0)[None, :]
            return result
        return rhs, jac, end

    def _accept(self, inlet, raw):
        wet_mass = float(inlet @ self._mw)
        negative_mass = float(-np.minimum(raw, 0) @ self._mw)
        outlet = np.maximum(raw, 0)
        mass_error = 100 * (float(outlet @ self._mw) - wet_mass) / wet_mass
        before, after = self._atoms @ inlet, self._atoms @ outlet
        element_errors = {}
        for name, a, b in zip(self.gas.element_names, before, after):
            if a > 1e-20:
                element_errors[name] = float(100 * (b - a) / a)
            elif abs(b) > 1e-18:
                raise ValueError(f"공급되지 않은 원소 {name}가 생성됐습니다.")
            else:
                element_errors[name] = 0.0
        if negative_mass / wet_mass > 1e-8 or abs(mass_error) > 1e-4 or any(abs(v) > 1e-4 for v in element_errors.values()):
            raise ValueError("적분 결과의 음수·질량·원소 수지가 허용오차를 벗어났습니다.")
        return outlet, {"wet_inlet_mass_kg_h": wet_mass * 3600, "wet_outlet_mass_kg_h": float(outlet @ self._mw) * 3600,
                        "mass_balance_error_pct": mass_error, "negative_trial_outlet_mass_fraction": negative_mass / wet_mass,
                        "element_errors_pct": element_errors, "passed": True}

    def predict(self, parameters=None, composition=None, *, max_runtime_s=20.0, _stage=None):
        budget = _number(max_runtime_s, "max_runtime_s")
        if budget <= 0 or budget > 60:
            raise ValueError("max_runtime_s는 0초 초과, 60초 이하여야 합니다.")
        p, feed = validate_inputs(parameters, composition)
        if _stage is not None:
            # Slice the validated coil profile once. The ODE, profiles and
            # enthalpy calculation all use the same local end conditions.
            left, right = _stage.position(0.0), _stage.position(1.0)
            start = p["inlet_temperature_c"]
            delta = p["cot_c"] - start
            p["inlet_temperature_c"] = start + left * delta
            p["cot_c"] = start + right * delta
            p["pressure_bar"] += (1.0 - right) * p["pressure_drop_bar"]
            p["pressure_drop_bar"] *= _stage.fraction
            axis = "coil_length_m" if p["reactor_basis"] == "fixed_geometry" else "residence_time_s"
            p[axis] *= _stage.fraction
        with self._lock, threadpool_limits(limits=1, user_api="blas"):
            started = time.monotonic()
            # Keep every species (including steam and radicals) in kmol/s.
            # Fresh dry feed remains the yield denominator for every stage.
            inlet = _stage.inlet if _stage is not None and _stage.inlet is not None else self._inlet(p, feed)
            rhs, jac, end = self._system(p, inlet, budget, started)
            n = self.gas.n_species
            attempts = []
            for rtol, relative_atol in [(2e-7, 1e-14), (2e-9, 1e-16)]:
                solution = solve_ivp(rhs, (0, end), np.r_[inlet, 0], method="BDF", jac=jac,
                                     rtol=rtol, atol=np.r_[np.full(n, inlet.sum() * relative_atol), 1e-11],
                                     dense_output=True, max_step=end / 40)
                attempt = {"rtol": rtol, "relative_atol": relative_atol, "nfev": int(solution.nfev), "success": bool(solution.success)}
                attempts.append(attempt)
                if not solution.success or not np.isfinite(solution.y).all():
                    attempt["failure"] = solution.message
                    continue
                try:
                    outlet, balance = self._accept(inlet, solution.y[:n, -1])
                    break
                except ValueError as exc:
                    attempt["failure"] = str(exc)
            else:
                raise ValueError("PFR 적분이 물리적 허용오차 내에서 완료되지 않았습니다.")
            if time.monotonic() - started > budget:
                raise SimulationBudgetExceeded(budget, time.monotonic() - started)
            result = self._result(p, feed, inlet, outlet, balance, solution, attempts, time.monotonic() - started, stage=_stage)
            if _stage is not None:
                _stage.outlet = outlet
            return result

    simulate = predict

    def _result(self, p, feed, inlet, outlet, balance, solution, attempts, elapsed, *, stage=None):
        gas, n = self.gas, self.gas.n_species
        dry_mass = p["feed_rate_kg_h"] / 3600
        mass_yields = 100 * outlet * self._mw / dry_mass
        def amount(name):
            return float(mass_yields[gas.species_index(name)]) if name in gas.species_names else 0.0
        feed_indices = [gas.species_index(name) for name in feed]
        original_out = float(outlet[feed_indices] @ self._mw[feed_indices])
        conversion = 100 * (1 - original_out / dry_mass)
        fixed = p["reactor_basis"] == "fixed_geometry"
        actual_tau = float(solution.y[n, -1]) if fixed else p["residence_time_s"]
        actual_length = p["coil_length_m"] if fixed else float(solution.y[n, -1])
        ethylene, propylene = amount("C2H4"), amount("C3H6")
        coordinates = np.linspace(0, float(solution.t[-1]), 61)
        states = solution.sol(coordinates)
        profile = []
        for index, coordinate in enumerate(coordinates):
            flows = np.maximum(states[:n, index], 0)
            progress = coordinate / coordinates[-1]
            temperature = p["inlet_temperature_c"] + progress * (p["cot_c"] - p["inlet_temperature_c"])
            pressure = p["pressure_bar"] + (1 - progress) * p["pressure_drop_bar"]
            q = float(flows.sum()) * ct.gas_constant * (temperature + 273.15) / (pressure * 1e5)
            profile.append({"position_m": float(coordinate if fixed else states[n, index]),
                            "time_s": float(states[n, index] if fixed else coordinate),
                            "temperature_c": float(temperature), "pressure_bar": float(pressure),
                            "volumetric_flow_m3_s": q,
                            "ethylene_yield_pct": float(100 * flows[gas.species_index("C2H4")] * self._mw[gas.species_index("C2H4")] / dry_mass),
                            "propylene_yield_pct": float(100 * flows[gas.species_index("C3H6")] * self._mw[gas.species_index("C3H6")] / dry_mass)})
        gas.TPX = p["inlet_temperature_c"] + 273.15, 1e5 * (p["pressure_bar"] + p["pressure_drop_bar"]), inlet
        enthalpy_in = float(inlet @ gas.partial_molar_enthalpies)
        gas.TPX = p["cot_c"] + 273.15, p["pressure_bar"] * 1e5, outlet
        enthalpy_out = float(outlet @ gas.partial_molar_enthalpies)
        if stage is not None:
            stage.inlet_enthalpy_kw = enthalpy_in / 1000.0
            stage.outlet_enthalpy_kw = enthalpy_out / 1000.0
        species = [{"species": name, "yield_pct": float(value), "mass_flow_kg_h": float(outlet[i] * self._mw[i] * 3600), "mole_fraction": float(outlet[i] / outlet.sum())}
                   for i, (name, value) in enumerate(zip(gas.species_names, mass_yields)) if value > 1e-7]
        species.sort(key=lambda row: row["yield_pct"], reverse=True)
        warnings = list(LIMITATIONS)
        if p["reactor_basis"] == "residence_time":
            warnings.append("체류시간 고정 기준에서는 유량을 바꿔도 수율이 같을 수 있습니다. 코일 길이가 대신 변합니다.")
        if conversion < 0:
            warnings.append("공급 대리성분이 2차 반응에서 재생돼 공급성분 소실 기준 전환율이 음수입니다.")
        return {"status": "completed", "parameters": p, "composition": feed,
                "mechanism": {"name": self.metadata.get("name", "JetSurF 2.0"), "species": gas.n_species, "reactions": gas.n_reactions, "sha256": self.file_sha256,
                              "pfr_code_sha256": LOADED_CODE_SHA256},
                "metrics": {"conversion_pct": conversion, "ethylene_yield_pct": ethylene, "propylene_yield_pct": propylene,
                            "pe_ratio": propylene / ethylene if ethylene > 1e-12 else None,
                            "ethylene_selectivity_mass_pct": ethylene / (conversion / 100) if conversion > 1e-8 else None,
                            "propylene_selectivity_mass_pct": propylene / (conversion / 100) if conversion > 1e-8 else None,
                            "actual_residence_time_s": actual_tau, "coil_length_m": actual_length,
                            "enthalpy_change_kw": (enthalpy_out - enthalpy_in) / 1000,
                            "mass_balance_error_pct": balance["mass_balance_error_pct"]},
                "products": [{"species": name, "label": label, "yield_pct": amount(name)} for name, label in PRODUCTS.items()],
                "species": species, "profile": profile, "balance": balance,
                "solver": {"method": "BDF", "coordinate": "position_m" if fixed else "time_s", "runtime_s": elapsed, "attempts": attempts,
                           "jacobian_state_projection": "Negative trial-flow columns are zero; zero uses admissible right derivative.",
                           "completed": True},
                "definitions": {"yield": "outlet species mass / dry-feed inlet mass, wt%", "balance": "whole wet stream including steam",
                                "conversion": "disappearance of the originally supplied molecular surrogate species, which can also be formed secondarily",
                                "pe_ratio": "propylene mass yield / ethylene mass yield", "temperature_profile": "prescribed linear in selected integration coordinate"},
                "warnings": warnings, "plant_validated": False}
