"""Functional HTTP contract and rejection of misleading partial predictions."""
import json
from fastapi.testclient import TestClient
import pytest

from backend.main import app
from backend.naphtha_model import SimulationBudgetExceeded

client = TestClient(app)


def test_health_and_actual_catalog():
    assert client.get("/api/health").json()["version"] == "1.0.0"
    catalog = client.get("/api/cracking/catalog").json()
    assert catalog["mechanism"]["species"] == 348
    assert catalog["mechanism"]["reactions"] == 2163
    assert len(catalog["feed_components"]) == 8
    assert not catalog["model"]["plant_validated"]


def test_prediction_returns_real_profile_and_unrenormalized_wet_mass():
    response = client.post("/api/cracking/predict", json={"parameters": {}})
    assert response.status_code == 200, response.text
    data = response.json()
    assert 0 < data["metrics"]["ethylene_yield_pct"] < 60
    assert len(data["profile"]) == 61
    assert data["profile"][-1]["ethylene_yield_pct"] == pytest.approx(data["metrics"]["ethylene_yield_pct"], abs=1e-4)
    assert data["balance"]["wet_inlet_mass_kg_h"] == pytest.approx(1600)
    assert abs(data["balance"]["mass_balance_error_pct"]) < 1e-4
    assert not data["plant_validated"]
    json.dumps(data, allow_nan=False)
    stored = client.get("/api/library/records/" + data["library_record_id"]).json()
    assert stored["payload"]["metrics"] == data["metrics"]
    assert stored["payload"]["learned_estimate"] == data["learned_estimate"]
    assert stored["kind"] == "simulation" and not stored["training_eligible"]


@pytest.mark.parametrize("body", [
    {"parameters": {"steam_ratio": True}},
    {"parameters": {"cot_c": "850"}},
    {"parameters": {"fake_yield_multiplier": 1.1}},
    {"parameters": {}, "composition": {"NC7H16": 99}},
    {"parameters": {}, "mechanism_variant": "unverified"},
])
def test_invalid_inputs_not_silently_coerced_or_ignored(body):
    assert client.post("/api/cracking/predict", json=body).status_code == 422


def test_first_order_http_uses_published_coefficients():
    response = client.post("/api/cracking/verification/first-order", json={"parameters": {}})
    assert response.status_code == 200, response.text
    result = response.json()
    assert result["passed"]
    assert result["reaction"]["A_per_s"] == 5.01e16
    assert result["reaction"]["Ea_j_mol"] == pytest.approx(369162.688)


def test_incomplete_solver_does_not_return_zero_yield(monkeypatch):
    def timeout(*args, **kwargs):
        raise SimulationBudgetExceeded(20, 20.1)
    monkeypatch.setattr("backend.main.NaphthaCrackingModel.predict", timeout)
    result = client.post("/api/cracking/predict", json={"parameters": {}})
    assert result.status_code == 503
    assert not result.json()["prediction_complete"]
    sweep = client.post("/api/cracking/sweep", json={"variable": "cot_c", "values": [840, 850]})
    assert sweep.status_code == 200
    assert not sweep.json()["complete"]
    assert all(row["metrics"] is None for row in sweep.json()["results"])


def test_fixed_coil_cannot_sweep_residence_time_as_if_independent():
    response = client.post("/api/cracking/sweep", json={
        "parameters": {"reactor_basis": "fixed_geometry"},
        "variable": "residence_time_s", "values": [.1, .2]})
    assert response.status_code == 422


def test_sweep_rejects_boolean_and_invalid_point_before_calculation(monkeypatch):
    calls = []
    monkeypatch.setattr("backend.main.NaphthaCrackingModel.predict", lambda *args: calls.append(args))
    assert client.post("/api/cracking/sweep", json={"variable": "steam_ratio", "values": [True, .6]}).status_code == 422
    assert client.post("/api/cracking/sweep", json={"variable": "cot_c", "values": [850, 5000]}).status_code == 422
    assert calls == []
