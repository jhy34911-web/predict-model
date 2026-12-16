"""Independent conservation, analytical-PFR, unit and response regressions."""
import math
import threading
from copy import deepcopy

import cantera as ct
import numpy as np
import pytest
from scipy.optimize import brentq

from backend.naphtha_model import DEFAULTS, DEFAULT_COMPOSITION, NaphthaCrackingModel, SimulationBudgetExceeded, validate_inputs
from backend.first_order_verification import first_order_catalog, verify_first_order


def toy_model():
    # Exact balanced first-order reaction: C7H16 -> 3 C2H4 + CH4.
    components = []
    for name, atoms in [("NC7H16", {"C": 7, "H": 16}), ("C2H4", {"C": 2, "H": 4}),
                        ("CH4", {"C": 1, "H": 4}), ("C3H6", {"C": 3, "H": 6}), ("H2O", {"H": 2, "O": 1})]:
        species = ct.Species(name, atoms)
        species.thermo = ct.ConstantCp(200, 5000, ct.one_atm, [298.15, 0, 0, 100000])
        components.append(species)
    model = NaphthaCrackingModel.__new__(NaphthaCrackingModel)
    model.gas = ct.Solution(thermo="ideal-gas", kinetics="gas", species=components,
                            reactions=[ct.Reaction(equation="NC7H16 => 3 C2H4 + CH4", rate=ct.ArrheniusRate(4, 0, 0))])
    model._mw = model.gas.molecular_weights
    model._atoms = np.array([[model.gas.n_atoms(k, e) for k in range(model.gas.n_species)] for e in model.gas.element_names])
    model._lock = threading.RLock()
    model.file_sha256, model.metadata = "test-only", {"name": "analytic fixture, never production"}
    return model


def isothermal_parameters(**overrides):
    return {"inlet_temperature_c": 800, "cot_c": 800, "residence_time_s": .2, "feed_rate_kg_h": 1000, **overrides}


def test_expanding_first_order_time_pfr_matches_analytic_conversion_and_length():
    model = toy_model()
    p = {**DEFAULTS, **isothermal_parameters()}
    result = model.predict(p, {"NC7H16": 100})
    expected = -math.expm1(-4 * .2)
    assert result["metrics"]["conversion_pct"] == pytest.approx(100 * expected, abs=1e-5)
    inlet = model._inlet(p, {"NC7H16": 100})
    fuel = inlet[model.gas.species_index("NC7H16")]
    steam = inlet[model.gas.species_index("H2O")]
    beta = ct.gas_constant * 1073.15 / (p["pressure_bar"] * 1e5)
    area = math.pi * p["tube_diameter_m"]**2 / 4
    expected_length = beta / area * ((steam + 4 * fuel) * .2 - 3 * fuel * expected / 4)
    assert result["metrics"]["coil_length_m"] == pytest.approx(expected_length, rel=1e-7)
    assert result["profile"][-1]["volumetric_flow_m3_s"] > result["profile"][0]["volumetric_flow_m3_s"]
    assert abs(result["balance"]["mass_balance_error_pct"]) < 1e-9
    assert sum(row["yield_pct"] for row in result["species"]) == pytest.approx(160, abs=1e-7)


def test_fixed_length_flow_effect_matches_independent_expansion_equation():
    model = toy_model()
    p = {**DEFAULTS, **isothermal_parameters(reactor_basis="fixed_geometry", coil_length_m=20)}
    result = model.predict(p, {"NC7H16": 100})
    inlet = model._inlet(p, {"NC7H16": 100})
    fuel, steam = inlet[0], inlet[4]
    beta = ct.gas_constant * 1073.15 / (p["pressure_bar"] * 1e5)
    area = math.pi * p["tube_diameter_m"]**2 / 4
    expected_tau = brentq(lambda t: beta / area * ((steam + 4*fuel)*t - 3*fuel*(-math.expm1(-4*t))/4) - 20, 0, 10)
    assert result["metrics"]["actual_residence_time_s"] == pytest.approx(expected_tau, rel=1e-7)
    assert result["metrics"]["conversion_pct"] == pytest.approx(100 * -math.expm1(-4*expected_tau), abs=1e-5)
    higher = model.predict({**p, "feed_rate_kg_h": 1500}, {"NC7H16": 100})
    assert higher["metrics"]["actual_residence_time_s"] < result["metrics"]["actual_residence_time_s"]
    assert higher["metrics"]["ethylene_yield_pct"] < result["metrics"]["ethylene_yield_pct"]


def test_time_basis_flow_changes_length_without_fake_yield_multiplier():
    model = toy_model()
    lower = model.predict(isothermal_parameters(), {"NC7H16": 100})
    higher = model.predict(isothermal_parameters(feed_rate_kg_h=1500), {"NC7H16": 100})
    assert lower["metrics"]["ethylene_yield_pct"] == pytest.approx(higher["metrics"]["ethylene_yield_pct"], rel=1e-7)
    assert higher["metrics"]["coil_length_m"] == pytest.approx(lower["metrics"]["coil_length_m"] * 1.5, rel=1e-7)


@pytest.mark.parametrize("basis", ["residence_time", "fixed_geometry"])
@pytest.mark.parametrize("trial_sign", [-1, 0, 1])
def test_projected_jacobian_has_correct_negative_zero_and_positive_derivative(basis, trial_sign):
    model = toy_model()
    p = {**DEFAULTS, **isothermal_parameters(reactor_basis=basis)}
    inlet = model._inlet(p, {"NC7H16": 100})
    # All species positive apart from trial fuel, so an admissible forward difference is well-defined.
    values = np.r_[inlet + 1e-5, 0]
    values[0] = trial_sign * 1e-4
    rhs, jac, end = model._system(p, inlet)
    coordinate = end / 2
    step = 1e-9
    perturbed = values.copy()
    perturbed[0] += step
    difference = (rhs(coordinate, perturbed) - rhs(coordinate, values)) / step
    np.testing.assert_allclose(jac(coordinate, values)[:, 0], difference, rtol=2e-5, atol=2e-5)


@pytest.mark.parametrize("parameters", [
    {"steam_ratio": -1}, {"steam_ratio": True}, {"cot_c": float("nan")},
    {"feed_rate_kg_h": 0}, {"tube_diameter_m": 0}, {"reactor_basis": "fake"},
    {"pressure_bar": 9, "pressure_drop_bar": 2}, {"inlet_temperature_c": 1000, "cot_c": 800},
    {"unused_input": 1},
])
def test_invalid_operating_inputs_are_rejected(parameters):
    with pytest.raises(ValueError):
        validate_inputs(parameters)


@pytest.mark.parametrize("composition", [
    {}, {"unknown": 100}, {"NC7H16": 99}, {"NC7H16": True},
    [{"species": "NC7H16", "weight_pct": 50}, {"species": "NC7H16", "weight_pct": 50}],
])
def test_invalid_feed_is_rejected_without_normalization(composition):
    with pytest.raises(ValueError):
        validate_inputs({}, composition)


def test_composition_rows_and_dict_have_identical_mass_basis():
    _, feed = validate_inputs({}, [{"species": "NC7H16", "weight_pct": 100}])
    assert feed == {"NC7H16": 100}


def test_solver_time_budget_returns_no_incomplete_yield():
    with pytest.raises(SimulationBudgetExceeded):
        toy_model().predict(isothermal_parameters(), {"NC7H16": 100}, max_runtime_s=1e-12)


def test_published_first_order_coefficients_and_analytic_reference():
    catalog = first_order_catalog()
    reaction = catalog["default_reaction"]
    assert reaction["reactant"] == "cC6H12"
    assert reaction["A_per_s"] == 5.01e16
    assert reaction["b"] == 0
    assert reaction["Ea_j_mol"] == pytest.approx(369162.688)
    result = verify_first_order()
    assert result["rate_constant_per_s"] == pytest.approx(.33995719647, rel=1e-9)
    assert result["analytical_conversion_pct"] == pytest.approx(6.573152846, abs=1e-8)
    assert result["absolute_error_pp"] < 1e-7
    assert result["passed"]


def test_real_mechanism_predicts_finite_balanced_products_and_responds_to_temperature():
    model = NaphthaCrackingModel()
    result = model.predict()
    assert model.gas.n_species == 348 and model.gas.n_reactions == 2163
    assert 0 < result["metrics"]["ethylene_yield_pct"] < 100
    assert 0 < result["metrics"]["propylene_yield_pct"] < 100
    assert abs(result["balance"]["mass_balance_error_pct"]) < 1e-4
    assert all(abs(v) < 1e-4 for v in result["balance"]["element_errors_pct"].values())
    hotter = model.predict({"cot_c": 860})
    assert abs(hotter["metrics"]["ethylene_yield_pct"] - result["metrics"]["ethylene_yield_pct"]) > .01
    assert hotter["profile"][-1]["temperature_c"] == 860
