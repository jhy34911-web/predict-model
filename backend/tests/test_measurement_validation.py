"""Process labels must match the selected product, model and measurement basis."""
from fastapi.testclient import TestClient
import pytest

from backend.continual_learning import (
    SETTINGS_ACTIVE_KEY,
    continual_learning_status,
    train_continual_model,
)
from backend.data_library import DataLibrary, _record, validate_process_measurement
from backend.literature_training import _to_measurement_row, load_literature_dataset
from backend.main import app, learning_service
from backend.measurement_targets import measurement_target, observed_value

client = TestClient(app)
NAPHTHA = "naphtha_steam_cracking_pfr"


def literature_row(product, model=NAPHTHA):
    entries = load_literature_dataset()["datasets"]
    return _to_measurement_row(next(e for e in entries if (e["product_id"], e["model_id"]) == (product, model)))


def test_all_literature_targets_match_model_contract():
    entries = load_literature_dataset()["datasets"]
    assert entries
    for entry in entries:
        row = _to_measurement_row(entry)
        assert validate_process_measurement(row)["payload"]["observed_yields"] == row["observed_yields"]


def test_import_rejects_cross_product_label_atomically():
    valid = literature_row("propylene")
    wrong = dict(valid, product_id="ethylene")
    response = client.post("/api/platform/library/import", json={"records": [valid, wrong]})
    assert response.status_code == 422
    assert "2행" in response.json()["detail"] and "ethylene_yield_pct" in response.json()["detail"]
    assert not learning_service().library.list_records(kind="measured")


@pytest.mark.parametrize("update,expected", [
    ({"model_id": "smr_kinetics_pfr"}, "지원하지 않습니다"),
    ({"yield_basis": "feed_wt_pct"}, "dryfeed_wt_pct"),
    ({"yield_basis": "molar_yield_pct"}, "dryfeed_wt_pct"),
    ({"observed_yields": {"yield_pct": 1, "propylene_yield_pct": 2}}, "별칭"),
    ({"observed_yields": {"benzene_yield_pct": True}}, "유한한 숫자"),
    ({"observed_yields": {"btx_yield_pct": 1}}, "benzene_yield_pct"),
])
def test_import_rejects_ambiguous_or_incompatible_rows(update, expected):
    row = {**literature_row("btx"), **update}
    with pytest.raises(ValueError, match=expected):
        validate_process_measurement(row)


def test_target_contract_preserves_valid_multi_yields_and_single_aliases():
    row = literature_row("ethylene")
    row["observed_yields"].update(literature_row("propylene")["observed_yields"])
    obs = validate_process_measurement(row)["payload"]["observed_yields"]
    target = measurement_target("ethylene", NAPHTHA)
    assert observed_value(target, obs, target.basis) == obs[target.key]
    for alias in ("yield_pct", "primary_yield_pct", "target_yield_pct"):
        assert observed_value(target, {alias: obs[target.key]}, target.basis) == obs[target.key]
    assert measurement_target("btx", NAPHTHA).key == "benzene_yield_pct"
    assert measurement_target("btx", "ethylbenzene_dehydrogenation_pfr").key == "btx_yield_pct"
    assert measurement_target("btx", "ethylbenzene_dehydrogenation_cstr").key == "btx_yield_pct"


def test_quick_measurement_enforces_molar_basis_and_reports_default():
    # Isolated API fixture, never eligible for learning.
    body = {"product_id": "meg", "model_id": "meg_hydration_br", "group_id": "test",
            "observed_yield": 0, "use_for_training": False}
    path = "/api/platform/measurements"
    assert client.post(path, json={**body, "observed_yield": True}).status_code == 422
    bad = client.post(path, json={**body, "yield_basis": "feed_wt_pct"})
    assert bad.status_code == 422 and "molar_yield_pct" in bad.json()["detail"]
    assert not learning_service().library.list_records(kind="measured")
    response = client.post(path, json=body)
    assert response.status_code == 200, response.text
    assert response.json()["yield_basis"] == "molar_yield_pct"
    assert response.json()["unit"] == "mol%"
    assert response.json()["primary_key"] == "meg_molar_yield_pct"


@pytest.mark.parametrize("wrong", [{"observed_yields": {"propylene_yield_pct": 15.4}},
                                   {"yield_basis": "feed_wt_pct"}])
def test_historical_incompatible_rows_retained_but_never_used(tmp_path, wrong):
    library = DataLibrary(tmp_path, bootstrap=False)
    # Recreate a row stored by the previous permissive importer, without
    # bypassing production validation for any new measurements.
    valid = validate_process_measurement(literature_row("ethylene"))
    old = _record("measured", {**valid["payload"], **wrong}, group_id=valid["group_id"],
                  source=valid["source"], provenance=valid["provenance"], training_eligible=True, compatible=True)
    with library._connection() as connection:
        library._insert(connection, old)
    library.set_setting(SETTINGS_ACTIVE_KEY, {f"ethylene::{NAPHTHA}": {
        "id": "old", "product_id": "ethylene", "model_id": NAPHTHA, "status": "approved",
        "version": 1, "fingerprints": {},
    }})
    report = train_continual_model(library, "ethylene", NAPHTHA)
    assert report["counts"]["excluded_rows"] == 1
    assert report["counts"]["eligible_rows"] == report["counts"]["distinct_conditions"] == 0
    assert old["id"] in report["excluded"][0]
    assert report["active_version"] is None
    status = continual_learning_status(library)
    assert status["total_process_measurements"] == status["active_calibrated_models_count"] == 0
    assert library.model_evidence(NAPHTHA, "ethylene")["training_eligible_count"] == 0
    assert library.get_record(old["id"]) == old


def test_naphtha_evidence_uses_only_the_requested_product(tmp_path, monkeypatch):
    from backend.continual_learning import continual_fingerprint

    library = DataLibrary(tmp_path, bootstrap=False)
    legacy = {"id": "joint", "status": "approved"}
    monkeypatch.setattr(library, "active_model", lambda: legacy)
    assert library.model_evidence(NAPHTHA, "ethylene")["approved_model_id"] == "joint"
    assert not library.model_evidence(NAPHTHA, "butadiene")["has_approved_calibration"]
    library.set_setting(SETTINGS_ACTIVE_KEY, {f"butadiene::{NAPHTHA}": {
        "id": "butadiene", "product_id": "butadiene", "model_id": NAPHTHA,
        "status": "approved", "fingerprints": continual_fingerprint(NAPHTHA),
        "validation": {"candidate_mae": 0.81},
    }})
    evidence = library.model_evidence(NAPHTHA, "butadiene")
    assert evidence["approved_model_id"] == "butadiene"
    assert evidence["holdout_mae_pp"] == 0.81
    assert not library.model_evidence(NAPHTHA, "btx")["has_approved_calibration"]


def test_no_zero_placeholder_or_training_for_unmodeled_butadiene():
    gas = "ethane_steam_cracking_pfr"
    pair = {"model_id": gas, "product_id": "butadiene"}
    rec = client.post("/api/platform/recommend", json={"query": "butadiene", "preference": "gas_feed"})
    assert rec.status_code == 200, rec.text
    assert [c["model_id"] for c in rec.json()["candidates"]] == [NAPHTHA]
    assert client.get(f"/api/platform/models/{gas}/schema?product_id=butadiene").status_code == 422
    assert client.post("/api/platform/predict", json=pair).status_code == 422
    measurement = {**pair, "observed_yield": 1, "group_id": "test", "use_for_training": False}
    assert client.post("/api/platform/measurements", json=measurement).status_code == 422
    assert not learning_service().library.list_records(kind="measured")
