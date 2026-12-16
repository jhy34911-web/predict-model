"""Source boundaries and an independent expanding-PFR reference."""
import hashlib
import json
import math

import cantera as ct
import pytest

from backend.experimental_validation import (DIRECTORY, MECHANISM, load_reviewed_case,
    strict_matches, simulate_spatial_profile, reviewed_report)
import backend.experimental_validation as module


def test_exact_source_admission_and_independent_temperature_columns():
    case, admission = load_reviewed_case()
    accepted, rejected = strict_matches(case)
    assert admission["verified_positive_points"] == 57
    assert len(case["profiles"]) == 14
    assert len(accepted) == 4 and len(rejected) == 53
    assert sum(row["mechanism_species"] != "AR" for row in accepted) == 3
    assert {(r["species"], r["temperature_k"]) for r in accepted} == {
        ("C7H8", 1150), ("C7H8", 1250), ("C2H4", 1150), ("AR", 1150)}
    assert case["excluded_or_missing_count"] == 6
    assert not admission["automatic_training_admitted"]
    assert any(r["temperature_k"] == 1140 for r in rejected)


def test_changed_dataset_is_not_admitted_without_review(tmp_path):
    for name in ["yuan2015_toluene_secondary.json", "yuan2015_admission.json"]:
        (tmp_path / name).write_bytes((DIRECTORY / name).read_bytes())
    path = tmp_path / "yuan2015_toluene_secondary.json"
    data = json.loads(path.read_text())
    data["observations"][0]["mole_fraction"] += .01
    path.write_text(json.dumps(data))
    with pytest.raises(ValueError, match="체크섬"):
        load_reviewed_case(tmp_path)


def test_admitted_bytes_are_parsed_even_if_file_changes_after_that_read(tmp_path, monkeypatch):
    """A concurrent edit must not replace validated bytes with unreviewed data."""
    for name in ["yuan2015_toluene_secondary.json", "yuan2015_admission.json"]:
        (tmp_path / name).write_bytes((DIRECTORY / name).read_bytes())
    target = tmp_path / "yuan2015_toluene_secondary.json"
    before = json.loads(target.read_bytes())
    read_bytes = module.Path.read_bytes

    def read_then_edit(path):
        payload = read_bytes(path)
        if path == target:
            changed = json.loads(payload)
            changed["observations"][0]["mole_fraction"] = .99
            path.write_text(json.dumps(changed))
        return payload

    monkeypatch.setattr(module.Path, "read_bytes", read_then_edit)
    admitted, _ = load_reviewed_case(tmp_path)
    assert admitted["observations"][0] == before["observations"][0]


def test_zero_missing_boolean_and_rounded_temperature_not_invented_targets():
    case = {"profiles": [{"nominal_temperature_k": 1150}], "observations": [
        {"temperature_k": 1150, "mole_fraction": 0},
        {"temperature_k": 1150, "mole_fraction": None},
        {"temperature_k": 1150, "mole_fraction": True},
        {"temperature_k": 1149.99, "mole_fraction": .01},
        {"temperature_k": 1150, "mole_fraction": .01}]}
    accepted, rejected = strict_matches(case)
    assert len(accepted) == 1 and len(rejected) == 4


def gas_fixture():
    species = []
    for name, atoms in [("FUEL", {"C": 2, "H": 6}), ("C2H4", {"C": 2, "H": 4}),
                        ("H2", {"H": 2}), ("AR", {"Ar": 1})]:
        item = ct.Species(name, atoms)
        item.thermo = ct.ConstantCp(200, 5000, ct.one_atm, [298.15, 0, 0, 100000])
        species.append(item)
    return ct.Solution(thermo="ideal-gas", kinetics="gas", species=species,
        reactions=[ct.Reaction(equation="FUEL => C2H4 + H2", rate=ct.ArrheniusRate(4, 0, 0))])


def basic_case():
    return {"pressure_pa": 4000., "diameter_m": .0068, "length_m": .21,
            "molar_flow_mol_s": .001, "feed_mole_fractions": {"FUEL": .05, "AR": .95}}


def basic_profile():
    return {"position_m": [0, .1, .21], "temperature_k": [1000, 1000, 1000],
            "nominal_temperature_k": 1000}


def test_spatial_adapter_matches_independent_first_order_expansion_solution():
    case = basic_case()
    result = simulate_spatial_profile(gas_fixture(), case, basic_profile())
    assert result["molar_flow_kmol_s"] == 1e-6
    out = result["mole_fractions"]
    total_out = .95e-6 / out["AR"]
    conversion = 1 - out["FUEL"] * total_out / .05e-6
    tau = result["residence_time_s"]
    assert conversion == pytest.approx(1 - math.exp(-4 * tau), abs=1e-7)
    inlet_q = 1e-6 * ct.gas_constant * 1000 / 4000
    area = math.pi * .0068**2 / 4
    expected_length = inlet_q / area * (1.05 * tau - .05 * (1 - math.exp(-4*tau)) / 4)
    assert expected_length == pytest.approx(.21, rel=1e-7)
    assert abs(result["mass_balance_error_pct"]) < 1e-6


def test_mm_profile_cannot_be_mistaken_for_meters():
    profile = basic_profile()
    profile["position_m"] = [0, 100, 210]
    with pytest.raises(ValueError, match="길이"):
        simulate_spatial_profile(gas_fixture(), basic_case(), profile)


@pytest.mark.parametrize("runtime", [True, 0, -1, float("nan"), float("inf")])
def test_invalid_runtime_rejected(runtime):
    with pytest.raises(ValueError, match="한도"):
        simulate_spatial_profile(gas_fixture(), basic_case(), basic_profile(), max_runtime_s=runtime)


def test_report_invalidated_by_changed_evaluator_as_well_as_data_and_mechanism(tmp_path):
    _, admission = load_reviewed_case()
    if not MECHANISM.is_file():
        pytest.skip("Mechanism provisioning has not completed")
    digest = lambda path: hashlib.sha256(path.read_bytes()).hexdigest()
    report = {"status": "completed_out_of_domain_diagnostic", "source_review": admission,
              "evaluator_sha256": digest(module.Path(module.__file__)),
              "admission_sha256": digest(DIRECTORY / "yuan2015_admission.json"),
              "variants": [{"id": "original", "mechanism_sha256": digest(MECHANISM)}]}
    path = tmp_path / "report.json"
    path.write_text(json.dumps(report))
    assert reviewed_report(path)["status"] == "completed_out_of_domain_diagnostic"
    for key in ["evaluator", "mechanism", "data", "admission"]:
        broken = json.loads(json.dumps(report))
        if key == "evaluator": broken["evaluator_sha256"] = "0" * 64
        elif key == "mechanism": broken["variants"][0]["mechanism_sha256"] = "0" * 64
        elif key == "admission": broken["admission_sha256"] = "0" * 64
        else: broken["source_review"]["dataset_sha256"] = "0" * 64
        path.write_text(json.dumps(broken))
        assert reviewed_report(path)["status"] == "stale_source_or_mechanism"


@pytest.mark.parametrize("edited", ["mechanism", "admission"])
def test_edit_during_evaluation_cannot_label_old_computation_with_new_hash(tmp_path, monkeypatch, edited):
    for name in ["yuan2015_toluene_secondary.json", "yuan2015_admission.json"]:
        (tmp_path / name).write_bytes((DIRECTORY / name).read_bytes())
    mechanism_path = tmp_path / "jetsurf2.yaml"
    mechanism_path.write_bytes(MECHANISM.read_bytes())
    monkeypatch.setattr(module, "DIRECTORY", tmp_path)
    monkeypatch.setattr(module, "MECHANISM", mechanism_path)
    calls = []

    def concurrent_edit(gas, case, profile):
        calls.append(profile["nominal_temperature_k"])
        if len(calls) == 1:
            if edited == "mechanism":
                mechanism_path.write_bytes(mechanism_path.read_bytes() + b"\n# Changed during evaluation\n")
            else:
                path = tmp_path / "yuan2015_admission.json"
                review = json.loads(path.read_bytes())
                review["review_notes"].append("Changed during evaluation")
                path.write_text(json.dumps(review))
        return {"mole_fractions": {"C6H5CH3": .05, "C2H4": .001, "AR": .95}}

    monkeypatch.setattr(module, "simulate_spatial_profile", concurrent_edit)
    with pytest.raises(ValueError, match="계산 중"):
        module.evaluate_reviewed_benchmark()
    assert calls == [1150, 1250]


def test_changed_code_after_import_requires_a_fresh_evaluator_process(monkeypatch):
    monkeypatch.setattr(module, "_LOADED_EVALUATOR_SHA256", "0" * 64)
    with pytest.raises(ValueError, match="로드된 뒤"):
        module.evaluate_reviewed_benchmark()
