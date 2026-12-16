"""Test-only biased observations verify learning gates; never shipped as data.

These fixtures deliberately synthesize known residuals to test the algorithm.
They do not establish that naphtha measured accuracy improved.
"""
from copy import deepcopy
import json

import numpy as np
import pytest

from backend.learning_model import (MINIMUM_DATA, _holdout_group, apply_residual_model,
    condition_signature, current_fingerprints, train_residual_model)
from backend.naphtha_model import DEFAULT_COMPOSITION, DEFAULTS


def rows_fixture():
    fingerprint = current_fingerprints()
    train_names = [f"test-only-campaign-{i}" for i in range(100) if not _holdout_group(f"test-only-campaign-{i}")][:5]
    test_name = next(f"test-only-campaign-{i}" for i in range(100) if _holdout_group(f"test-only-campaign-{i}"))
    groups = [*train_names[:2], test_name, *train_names[2:]]
    rows = []
    for group_index, name in enumerate(groups):
        for point in range(6):
            parameters = {**DEFAULTS, "cot_c": 800 + 20 * point,
                          "steam_ratio": .4 + .02 * group_index, "residence_time_s": .1 + .02 * point}
            ethylene = 30 + point + parameters["steam_ratio"]
            propylene = 9 + .2 * point
            baseline = {"status": "completed", "parameters": parameters,
                "composition": deepcopy(DEFAULT_COMPOSITION),
                "mechanism": {"sha256": fingerprint["mechanism_sha256"]},
                "_learning_fingerprints": deepcopy(fingerprint),
                "metrics": {"ethylene_yield_pct": ethylene, "propylene_yield_pct": propylene,
                            "actual_residence_time_s": parameters["residence_time_s"],
                            "coil_length_m": 40 + 2 * point + group_index},
                "solver": {"completed": True}, "balance": {"passed": True}}
            rows.append({"id": f"test-only-{group_index}-{point}", "kind": "measured",
                "training_eligible": True, "group_id": name, "source": "test-only generated fixtures, not real observations",
                "provenance": {"rights_confirmed": True, "use_for_training": True},
                "payload": {"parameters": deepcopy(parameters), "composition": deepcopy(DEFAULT_COMPOSITION),
                            "observed_yields": {"ethylene_yield_pct": ethylene + 2,
                                                "propylene_yield_pct": propylene + 1},
                            "yield_basis": "dryfeed_wt_pct"}, "baseline": baseline})
    return rows


def test_library_simulations_and_out_of_domain_observations_never_become_targets():
    rows = rows_fixture()
    for index, row in enumerate(rows):
        row["kind"] = "simulation" if index % 2 else "external_observation"
    report = train_residual_model(rows)
    assert report["decision"] == "deferred"
    assert report["counts"]["eligible_rows"] == 0
    assert report["candidate"] is None


def test_insufficient_groups_and_rows_keep_unmodified_physics_reference():
    report = train_residual_model(rows_fixture()[:12])
    assert report["state"] == "insufficient_real_data"
    assert report["candidate"] is None
    assert report["minimum_data"] == MINIMUM_DATA


def test_known_test_only_bias_is_learned_on_group_holdout_and_serializable():
    rows = rows_fixture()
    report = train_residual_model(rows)
    assert report["decision"] == "promote", report
    model = report["candidate"]
    assert model["status"] == "approved"
    assert report["counts"]["distinct_conditions"] == 36
    assert report["counts"]["independent_groups"] == 6
    assert report["counts"]["holdout_rows"] == 6
    assert set(model["train_record_ids"]).isdisjoint(model["test_record_ids"])
    assert set(model["train_condition_signatures"]).isdisjoint(model["test_condition_signatures"])
    validation = model["validation"]
    assert set(validation["train_groups"]).isdisjoint(validation["holdout_groups"])
    assert not validation["holdout_used_for_fitting_or_hyperparameter_selection"]
    assert validation["baseline_mae_pp"]["ethylene_yield_pct"] == pytest.approx(2)
    assert validation["candidate_mae_pp"]["ethylene_yield_pct"] < 1e-10
    assert validation["candidate_mae_pp"]["propylene_yield_pct"] < 1e-10
    json.dumps(report, allow_nan=False)
    baseline = deepcopy(next(row for row in rows if _holdout_group(row["group_id"]))["baseline"])
    untouched = deepcopy(baseline)
    estimate = apply_residual_model(model, baseline)
    assert estimate["status"] == "applied"
    assert estimate["estimated_yields"]["ethylene_yield_pct"] == pytest.approx(baseline["metrics"]["ethylene_yield_pct"] + 2)
    assert baseline == untouched
    assert not estimate["plant_validated"]


def test_holdout_does_not_fit_scaler_and_extrapolation_cannot_pass_gate():
    rows = rows_fixture()
    for row in rows:
        if _holdout_group(row["group_id"]):
            row["payload"]["parameters"]["cot_c"] = 1000
            row["baseline"]["parameters"]["cot_c"] = 1000
    report = train_residual_model(rows)
    assert report["decision"] == "reject"
    model = report["candidate"]
    temperature_index = model["feature_names"].index("cot_c")
    training_values = [row["payload"]["parameters"]["cot_c"] for row in rows if not _holdout_group(row["group_id"])]
    assert model["scaler"]["mean"][temperature_index] == pytest.approx(np.mean(training_values))
    assert "holdout_outside_supported_candidate_domain_or_physical_guard" in report["reasons"]


def test_model_must_improve_each_product_and_cannot_replace_better_incumbent():
    rows = rows_fixture()
    incumbent = train_residual_model(rows)["candidate"]
    assert incumbent["status"] == "approved"
    changed = deepcopy(rows)
    for row in changed:
        row["id"] += "-revision"
        if not _holdout_group(row["group_id"]):
            row["payload"]["observed_yields"]["ethylene_yield_pct"] += 1
            row["payload"]["observed_yields"]["propylene_yield_pct"] += .5
    report = train_residual_model(changed, incumbent)
    assert report["decision"] == "reject"
    assert "candidate_worse_than_incumbent_on_same_holdout" in report["reasons"]
    assert report["validation"]["incumbent_mae_pp_same_holdout"]["ethylene_yield_pct"] < 1e-10
    # It improves the baseline but is worse than the retained approved model.
    assert report["validation"]["candidate_mae_pp"]["ethylene_yield_pct"] < report["validation"]["baseline_mae_pp"]["ethylene_yield_pct"]


def test_identical_condition_replicates_do_not_create_independent_groups_or_leak():
    rows = rows_fixture()
    extra = deepcopy(next(row for row in rows if _holdout_group(row["group_id"])))
    extra["id"] = "test-only-cross-source-repeat"
    extra["group_id"] = next(row["group_id"] for row in rows if not _holdout_group(row["group_id"]))
    report = train_residual_model([*rows, extra])
    assert report["decision"] == "deferred"
    assert report["counts"]["distinct_conditions"] == 36
    assert report["counts"]["independent_groups"] == 5


@pytest.mark.parametrize("change,reason", [
    ("temperature", "operating_conditions_outside_training_domain"),
    ("composition", "composition_or_reactor_basis_outside_training_cohort"),
    ("reactor_basis", "composition_or_reactor_basis_outside_training_cohort"),
    ("fingerprint", "model_calculation_fingerprint_mismatch"),
])
def test_approved_correction_is_not_extrapolated_or_used_with_stale_kinetics(change, reason):
    rows = rows_fixture()
    model = train_residual_model(rows)["candidate"]
    baseline = deepcopy(rows[12]["baseline"])
    if change == "temperature": baseline["parameters"]["cot_c"] = 1000
    elif change == "composition": baseline["composition"] = {"NC7H16": 100}
    elif change == "reactor_basis": baseline["parameters"]["reactor_basis"] = "fixed_geometry"
    else: model["fingerprints"]["mechanism_sha256"] = "0" * 64
    report = apply_residual_model(model, baseline)
    assert report["status"] == "not_applicable"
    assert report["reason"] == reason


def test_missing_rights_or_current_calculation_provenance_prevents_training():
    rows = rows_fixture()
    for index, row in enumerate(rows):
        if index % 2:
            row["provenance"]["rights_confirmed"] = False
        else:
            row["baseline"].pop("_learning_fingerprints")
    report = train_residual_model(rows)
    assert report["counts"]["eligible_rows"] == 0
    assert report["candidate"] is None


def test_condition_signature_ignores_inactive_parameter_and_preserves_active_geometry():
    a = {**DEFAULTS}
    b = {**DEFAULTS, "coil_length_m": 100}
    assert condition_signature(a, DEFAULT_COMPOSITION) == condition_signature(b, DEFAULT_COMPOSITION)
    a["reactor_basis"] = b["reactor_basis"] = "fixed_geometry"
    assert condition_signature(a, DEFAULT_COMPOSITION) != condition_signature(b, DEFAULT_COMPOSITION)
