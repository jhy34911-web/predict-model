"""Reviewed experimental facts and an explicitly out-of-domain PFR diagnostic.

The measured temperatures are independent per species. Only exact nominal
temperature/profile pairs are compared. Neither an unknown condition nor an
ambiguous zero is filled with a model-generated measurement.
"""
from __future__ import annotations

from copy import deepcopy
from datetime import datetime, timezone
import hashlib
import json
import math
from numbers import Real
from pathlib import Path
import time

import cantera as ct
import numpy as np
from scipy.integrate import solve_ivp
from threadpoolctl import threadpool_limits

ROOT = Path(__file__).resolve().parents[1]
DIRECTORY = ROOT / "data/naphtha_validation/public_benchmarks"
REPORT = ROOT / "data/naphtha_validation/experimental_comparison.json"
MECHANISM = ROOT / "data/mechanisms/jetsurf2.yaml"


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


_LOADED_EVALUATOR_SHA256 = _sha(Path(__file__))


def _reviewed_case_snapshot(directory: Path) -> tuple[dict, dict, dict]:
    """Parse the very bytes that passed admission, with no second file read."""
    path = directory / "yuan2015_toluene_secondary.json"
    payload = path.read_bytes()
    admission_payload = (directory / "yuan2015_admission.json").read_bytes()
    admission = json.loads(admission_payload)
    if not admission.get("comparison_admitted") or admission.get("status") != "verified_secondary_numeric_transcription":
        raise ValueError("실험 자료의 수치·조건 검토가 완료되지 않았습니다.")
    digest = hashlib.sha256(payload).hexdigest()
    if digest != admission.get("dataset_sha256"):
        raise ValueError("검토된 실험 자료의 체크섬이 다릅니다. 출처를 다시 검토해야 합니다.")
    return json.loads(payload), admission, {"dataset_sha256": digest,
        "admission_sha256": hashlib.sha256(admission_payload).hexdigest()}


def load_reviewed_case(directory: Path = DIRECTORY) -> tuple[dict, dict]:
    case, admission, _ = _reviewed_case_snapshot(directory)
    return case, admission


def strict_matches(case: dict) -> tuple[list[dict], list[dict]]:
    profile_temperatures = {float(item["nominal_temperature_k"]) for item in case["profiles"]}
    accepted, rejected = [], []
    for row in case["observations"]:
        value = row.get("mole_fraction")
        if isinstance(value, bool) or not isinstance(value, Real) or not math.isfinite(value) or not 0 < value <= 1:
            rejected.append({**row, "reason": "not_a_verified_positive_mole_fraction"})
        elif row["temperature_k"] not in profile_temperatures:
            rejected.append({**row, "reason": "no_exact_spatial_profile_temperature_match"})
        else:
            accepted.append(deepcopy(row))
    return accepted, rejected


def reviewed_report(path: Path = REPORT) -> dict:
    if not path.is_file():
        return {"status": "not_run", "plant_validated": False, "fitting_performed": False}
    report = json.loads(path.read_text())
    _, admission, source_snapshot = _reviewed_case_snapshot(DIRECTORY)
    variants = report.get("variants", [])
    if (not MECHANISM.is_file()
            or report.get("source_review", {}).get("dataset_sha256") != admission["dataset_sha256"]
            or report.get("admission_sha256") != source_snapshot["admission_sha256"]
            or len(variants) != 1 or variants[0].get("id") != "original"
            or variants[0].get("mechanism_sha256") != _sha(MECHANISM)
            or report.get("evaluator_sha256") != _sha(Path(__file__))):
        return {"status": "stale_source_or_mechanism", "plant_validated": False, "fitting_performed": False,
                "message": "원자료·메커니즘·계산 코드가 바뀌었습니다. 실험 비교를 다시 계산해야 합니다."}
    return report


def simulate_spatial_profile(gas: ct.Solution, case: dict, profile: dict, *, max_runtime_s: float = 20) -> dict:
    """Actual Ar-feed geometry and measured T(z), not UI defaults or peak COT.

    F: kmol/s, z: m, omega: kmol/m3/s, Q: m3/s. Thus
    dF/dz=Ac*omega and dt/dz=Ac/Q. Temperature/pressure are prescribed.
    """
    if isinstance(max_runtime_s, bool) or not isinstance(max_runtime_s, Real) or not math.isfinite(max_runtime_s) or max_runtime_s <= 0:
        raise ValueError("실행 시간 한도는 유한한 양수여야 합니다.")
    started = time.monotonic()
    z = np.asarray(profile["position_m"], dtype=float)
    temperatures = np.asarray(profile["temperature_k"], dtype=float)
    if z.ndim != 1 or len(z) < 3 or len(z) != len(temperatures) or not np.isfinite(z).all() or not np.isfinite(temperatures).all():
        raise ValueError("공간 온도 프로파일 형식이 잘못됐습니다.")
    length, pressure = float(case["length_m"]), float(case["pressure_pa"])
    diameter, molar_flow = float(case["diameter_m"]), float(case["molar_flow_mol_s"]) / 1000
    if not all(math.isfinite(x) and x > 0 for x in [length, pressure, diameter, molar_flow]):
        raise ValueError("실험 압력·형상·몰유량은 유한한 양수여야 합니다.")
    if z[0] != 0 or np.any(np.diff(z) <= 0) or not math.isclose(z[-1], length, abs_tol=1e-12):
        raise ValueError("공간 좌표와 실제 반응기 길이가 일치해야 합니다.")
    if np.any(temperatures <= 0) or not math.isclose(float(max(temperatures)), profile["nominal_temperature_k"], abs_tol=1e-6):
        raise ValueError("기록된 최고 온도와 실제 공간 프로파일이 다릅니다.")
    composition = case["feed_mole_fractions"]
    if not composition or any(name not in gas.species_names or not math.isfinite(value) or value < 0 for name, value in composition.items()):
        raise ValueError("메커니즘에 실험 공급성분이 없거나 몰분율이 잘못됐습니다.")
    if not math.isclose(sum(composition.values()), 1, abs_tol=1e-12):
        raise ValueError("공급 몰분율 합은1이어야 합니다.")
    n, area = gas.n_species, math.pi * diameter**2 / 4
    inlet = np.zeros(n)
    for name, fraction in composition.items():
        inlet[gas.species_index(name)] = molar_flow * fraction
    molecular_weights = gas.molecular_weights
    atom_matrix = np.array([[gas.n_atoms(k, e) for k in range(n)] for e in gas.element_names])

    def state(position, flows):
        elapsed = time.monotonic() - started
        if elapsed >= max_runtime_s:
            raise RuntimeError(f"실험 진단 계산 시간 한도({max_runtime_s:g}초)를 초과했습니다. 부분 수율을 반환하지 않습니다.")
        positive = np.maximum(flows, 0)
        total = float(positive.sum())
        if not math.isfinite(total) or total <= 0:
            raise ValueError("적분 중 총 몰유량이 잘못됐습니다.")
        temperature = float(np.interp(position, z, temperatures))
        gas.TPX = temperature, pressure, positive / total
        return total, total * ct.gas_constant * temperature / pressure

    def rhs(position, values):
        _, q = state(position, values[:n])
        return np.r_[area * gas.net_production_rates, area / q]

    def jac(position, values):
        total, q = state(position, values[:n])
        fractions = np.maximum(values[:n], 0) / total
        derivative = gas.net_production_rates_ddCi
        if hasattr(derivative, "toarray"):
            derivative = derivative.toarray()
        derivative = np.asarray(derivative)
        matrix = np.zeros((n + 1, n + 1))
        matrix[:n, :n] = area / q * (derivative - (derivative @ fractions)[:, None])
        matrix[n, :n] = -area * ct.gas_constant * gas.T / pressure / q**2
        # RHS uses max(F,0): negative Newton columns must have zero derivative.
        # Exact zeros retain the admissible positive one-sided derivative.
        matrix[:, :n] *= (values[:n] >= 0)[None, :]
        return matrix

    with threadpool_limits(limits=1, user_api="blas"):
        solution = solve_ivp(rhs, (0, length), np.r_[inlet, 0], method="BDF", jac=jac,
                             rtol=2e-8, atol=np.r_[np.full(n, molar_flow * 1e-15), 1e-12],
                             max_step=float(np.min(np.diff(z))) / 2)
    if not solution.success or not np.isfinite(solution.y).all():
        raise ValueError(f"실험 조건 PFR 적분 실패: {solution.message}")
    raw = solution.y[:n, -1]
    mass_in = float(inlet @ molecular_weights)
    negative = float(-np.minimum(raw, 0) @ molecular_weights)
    outlet = np.maximum(raw, 0)
    mass_error = 100 * (float(outlet @ molecular_weights) - mass_in) / mass_in
    before, after = atom_matrix @ inlet, atom_matrix @ outlet
    errors = {name: float(100 * (b - a) / a) if a > 1e-22 else 0.0 for name, a, b in zip(gas.element_names, before, after)}
    unfed_created = any(a <= 1e-22 and abs(b) > 1e-20 for a, b in zip(before, after))
    if negative / mass_in > 1e-7 or abs(mass_error) > 1e-4 or unfed_created or any(abs(v) > 1e-4 for v in errors.values()):
        raise ValueError("실험 진단 적분의 음수·질량·원소 수지가 허용오차를 벗어났습니다.")
    return {"mole_fractions": dict(zip(gas.species_names, map(float, outlet / outlet.sum()))),
            "residence_time_s": float(solution.y[n, -1]), "peak_temperature_k": float(max(temperatures)),
            "exit_temperature_k": float(temperatures[-1]), "pressure_pa": pressure,
            "molar_flow_kmol_s": molar_flow, "mass_balance_error_pct": mass_error,
            "element_errors_pct": errors,
            "solver": {"method": "BDF spatial PFR", "nfev": int(solution.nfev), "runtime_s": time.monotonic() - started}}


def evaluate_reviewed_benchmark() -> dict:
    # Bind results to the bytes actually loaded, not files inspected after the
    # solve. Editing source/kinetics while this offline task runs invalidates it.
    if _sha(Path(__file__)) != _LOADED_EVALUATOR_SHA256:
        raise ValueError("평가 코드가 로드된 뒤 변경됐습니다. 새 프로세스에서 다시 계산하세요.")
    case, admission, source_snapshot = _reviewed_case_snapshot(DIRECTORY)
    mechanism_payload = MECHANISM.read_bytes()
    mechanism_digest = hashlib.sha256(mechanism_payload).hexdigest()
    accepted, rejected = strict_matches(case)
    profiles = {p["nominal_temperature_k"]: p for p in case["profiles"]}
    temperatures = sorted({row["temperature_k"] for row in accepted})
    gas = ct.Solution(yaml=mechanism_payload.decode("utf-8"))
    runs = {t: simulate_spatial_profile(gas, case, profiles[t]) for t in temperatures}
    rows = []
    for observation in accepted:
        predicted = runs[observation["temperature_k"]]["mole_fractions"][observation["mechanism_species"]]
        error = predicted - observation["mole_fraction"]
        rows.append({**observation, "mechanism_variant": "original", "predicted_mole_fraction": predicted,
                     "signed_error_mole_fraction": error, "absolute_error_mole_fraction": abs(error),
                     "absolute_error_mole_percentage_points": abs(error) * 100,
                     "used_for_reactive_error_summary": observation["mechanism_species"] != "AR"})
    by_species = []
    for species in sorted({r["species"] for r in rows if r["used_for_reactive_error_summary"]}):
        group = [row for row in rows if row["species"] == species]
        by_species.append({"species": species, "points": len(group),
                           "mae_mole_fraction": sum(r["absolute_error_mole_fraction"] for r in group) / len(group)})
    _, _, current_source = _reviewed_case_snapshot(DIRECTORY)
    if (current_source != source_snapshot or _sha(MECHANISM) != mechanism_digest
            or _sha(Path(__file__)) != _LOADED_EVALUATOR_SHA256):
        raise ValueError("계산 중 원자료·검토 승인·메커니즘·평가 코드가 변경됐습니다. 결과를 저장하지 않고 다시 계산해야 합니다.")
    return {"status": "completed_out_of_domain_diagnostic", "evaluated_at_utc": datetime.now(timezone.utc).isoformat(),
            "case_id": case["case_id"], "source_review": admission, "evaluator_sha256": _LOADED_EVALUATOR_SHA256,
            "admission_sha256": source_snapshot["admission_sha256"],
            "citation": case["citation"], "repository": case["repository"], "license_status": case["license_status"],
            "conditions": {key: case[key] for key in ["pressure_pa", "feed_mole_fractions", "molar_flow_mol_s", "diameter_m", "length_m"]},
            "matched_observations": len(accepted), "reactive_observations": sum(r["mechanism_species"] != "AR" for r in accepted),
            "unmatched_observations_excluded": len(rejected), "ambiguous_zero_or_missing_excluded": case["excluded_or_missing_count"],
            "profile_interpolation_between_nominal_cases": False, "results": rows,
            "variants": [{"id": "original", "mechanism_sha256": mechanism_digest, "by_species": by_species,
                          "runs": [{"nominal_peak_temperature_k": t, **{k: v for k, v in run.items() if k != "mole_fractions"}} for t, run in runs.items()]}],
            "global_accuracy_score": None, "fitting_performed": False, "default_model_changed": False, "plant_validated": False,
            "limitations": ["Only4exact matches (3reactive) cannot establish general accuracy.",
                            "40mbar toluene/argon pyrolysis is outside naphtha/steam UI domain and source pressure reference.",
                            "Secondary digitization, unknown measurement uncertainty; no zero imputation or temperature rounding.",
                            "Argon is a balance diagnostic excluded from reactive error summaries.",
                            "Observed molefractions are not converted to fabricated measured wt% using model mixture MW.",
                            "No coefficients fitted or model automatically promoted.",
                            "Pressure-interpolated evaluation variant from the previous workspace is not restored; original only."]}
