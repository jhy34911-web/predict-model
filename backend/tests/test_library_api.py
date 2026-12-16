"""HTTP library persistence, strict measurement admission and honest learning state."""
from copy import deepcopy
from fastapi.testclient import TestClient

from backend.main import app
from backend.naphtha_model import DEFAULTS, DEFAULT_COMPOSITION


def observed_fixture():
    return {"parameters": {key: value for key, value in DEFAULTS.items() if key != "coil_length_m"},
            "composition": deepcopy(DEFAULT_COMPOSITION),
            "observed_yields": {"ethylene_yield_pct": 35, "propylene_yield_pct": 11},
            "group_id": "synthetic-http-test-only", "source": "unit-test fixture, never production measurements",
            "observed_date": "2026-11-22", "yield_basis": "dryfeed_wt_pct",
            "rights_confirmed": True, "use_for_training": True}


def test_library_preserves_seed_kinds_and_no_false_trained_model():
    with TestClient(app) as client:
        summary = client.get("/api/library/summary").json()
        assert summary["counts"] == {"simulation": 3, "verification": 1, "external_observation": 57, "measured": 0}
        assert summary["training_eligible"] == 0
        status = client.get("/api/learning/status").json()
        assert status["settings"]["auto_train"] is True
        assert not status["active_model"]
        trained = client.post("/api/learning/train", json={}).json()
        assert trained["state"] == "insufficient_real_data"
        assert not trained["job"]["running"]
        assert client.get("/api/learning/models").json() == []


def test_library_import_atomic_dedup_and_source_based_learning_trigger():
    with TestClient(app) as client:
        before = client.get("/api/library/summary").json()["total"]
        row = observed_fixture()
        bad = deepcopy(row)
        bad["yield_basis"] = "mole_fraction"
        assert client.post("/api/library/import", json={"records": [row, bad]}).status_code == 422
        assert client.get("/api/library/summary").json()["total"] == before
        imported = client.post("/api/library/import", json={"records": [row, row]})
        assert imported.status_code == 200, imported.text
        report = imported.json()
        assert report["inserted"] == 1 and report["duplicates"] == 1
        assert report["training_job"]["state"] == "insufficient_real_data"
        record = client.get("/api/library/records/" + report["record_ids"][0]).json()
        assert record["kind"] == "measured" and record["training_eligible"]
        assert record["payload"]["observed_yields"] == row["observed_yields"]


def test_settings_are_strict_and_backup_does_not_activate_imported_models():
    with TestClient(app) as client:
        assert client.patch("/api/learning/settings", json={"auto_train": "false"}).status_code == 422
        result = client.patch("/api/learning/settings", json={"auto_train": False})
        assert result.status_code == 200
        assert not result.json()["settings"]["auto_train"]
        backup_response = client.get("/api/library/export")
        assert "attachment" in backup_response.headers["content-disposition"]
        backup = backup_response.json()
        restored = client.post("/api/library/restore", json={"backup": backup})
        assert restored.status_code == 200, restored.text
        assert restored.json()["inserted"] == 0
        assert not restored.json()["automatic_activation"]
        assert not client.get("/api/learning/status").json()["active_model"]


def test_library_pagination_lookup_and_invalid_kind():
    with TestClient(app) as client:
        first = client.get("/api/library/records?kind=external_observation&limit=2&offset=0").json()
        second = client.get("/api/library/records?kind=external_observation&limit=2&offset=2").json()
        assert len(first) == len(second) == 2
        assert {r["id"] for r in first}.isdisjoint(r["id"] for r in second)
        assert all(not row["training_eligible"] for row in first + second)
        assert client.get("/api/library/records?kind=unknown").status_code == 422
        assert client.get("/api/library/records/missing").status_code == 404
