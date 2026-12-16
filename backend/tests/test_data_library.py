"""Persistent facts, provenance separation and atomic scientific data admission."""
from copy import deepcopy
import hashlib
import json
from pathlib import Path

import pytest

from backend.data_library import DataLibrary, ROOT, validate_measurement
from backend.naphtha_model import DEFAULTS, DEFAULT_COMPOSITION


def measurement(**changes):
    """Synthetic input fixture only; never bundled as measured app data."""
    row = {"parameters": {key: value for key, value in DEFAULTS.items() if key != "coil_length_m"},
           "composition": DEFAULT_COMPOSITION, "observed_yields": {"ethylene_yield_pct": 30.0, "propylene_yield_pct": 12.0},
           "group_id": "unit-test-only-campaign", "source": "synthetic unit-test fixture, not real measurements",
           "observed_date": "2026-11-20", "yield_basis": "dryfeed_wt_pct", "rights_confirmed": True,
           "use_for_training": True, "uncertainty": None}
    row.update(changes)
    return deepcopy(row)


def test_previous_values_and_origin_are_preserved_across_restart(tmp_path):
    library = DataLibrary(tmp_path)
    summary = library.summary()
    assert summary["counts"] == {"simulation": 3, "verification": 1, "external_observation": 57, "measured": 0}
    assert summary["training_eligible"] == 0
    assert len(library.list_records("simulation")[0]["payload"]["profile"]) == 61
    assert all(not row["compatible"] and not row["training_eligible"] for row in library.list_records(limit=100))
    records = library.export_library()["records"]
    restarted = DataLibrary(tmp_path)
    assert restarted.summary()["total"] == 61
    assert restarted.export_library()["records"] == records


def test_measurement_admission_only_defaults_inactive_parameter(tmp_path):
    library = DataLibrary(tmp_path, bootstrap=False)
    report = library.import_measurements([measurement()])
    record = library.get_record(report["record_ids"][0])
    assert record["training_eligible"] and record["compatible"]
    assert record["provenance"]["inactive_parameter_fields"] == ["coil_length_m"]
    assert len(library.eligible_measurements()) == 1
    wrong = measurement()
    del wrong["parameters"]["cot_c"]
    with pytest.raises(ValueError, match="누락"):
        library.import_measurements([wrong])
    fixed = measurement()
    fixed["parameters"].update(reactor_basis="fixed_geometry", coil_length_m=50)
    del fixed["parameters"]["residence_time_s"]
    assert validate_measurement(fixed)["provenance"]["inactive_parameter_fields"] == ["residence_time_s"]


@pytest.mark.parametrize("changes", [
    {"composition": None}, {"source": ""}, {"group_id": ""}, {"observed_date": "2026-13-01"},
    {"yield_basis": "mole_fraction"}, {"rights_confirmed": "true"},
    {"observed_yields": {"ethylene_yield_pct": True, "propylene_yield_pct": 10}},
    {"observed_yields": {"ethylene_yield_pct": float("nan"), "propylene_yield_pct": 10}},
    {"observed_yields": {"ethylene_yield_pct": 90, "propylene_yield_pct": 20}},
])
def test_wrong_units_missing_sources_and_invalid_observations_rejected(tmp_path, changes):
    library = DataLibrary(tmp_path, bootstrap=False)
    with pytest.raises(ValueError):
        library.import_measurements([measurement(**changes)])
    assert library.summary()["total"] == 0


def test_batch_is_atomic_and_duplicate_inputs_do_not_overwrite_history(tmp_path):
    library = DataLibrary(tmp_path, bootstrap=False)
    bad = measurement(group_id="another-campaign")
    bad["observed_yields"]["ethylene_yield_pct"] = None
    with pytest.raises(ValueError):
        library.import_measurements([measurement(), bad])
    assert library.summary()["total"] == 0
    first = library.import_measurements([measurement(), measurement()])
    assert first["inserted"] == 1 and first["duplicates"] == 1
    original = library.get_record(first["record_ids"][0])
    repeated = library.import_measurements([measurement()])
    assert repeated["inserted"] == 0
    assert library.get_record(repeated["record_ids"][0]) == original


def test_no_training_without_rights_or_permission_and_no_duplicate_campaign_leakage(tmp_path):
    library = DataLibrary(tmp_path, bootstrap=False)
    library.import_measurements([measurement(rights_confirmed=False)])
    assert library.eligible_measurements() == []
    library.import_measurements([measurement()])
    library.import_measurements([measurement(group_id="renamed-same-campaign")])
    assert library.summary()["counts"]["measured"] == 3
    assert len(library.eligible_measurements()) == 1


def test_new_simulations_and_verifications_are_preserved_but_not_training(tmp_path):
    library = DataLibrary(tmp_path, bootstrap=False)
    result = json.loads((ROOT / "data/library_seeds/naphtha-default-scenario.json").read_text())
    first = library.save_simulation(result)
    assert library.save_simulation(result)["id"] == first["id"]
    assert library.summary()["counts"]["simulation"] == 1
    assert first["provenance"]["pfr_code_sha256"] == "not_recorded_in_legacy_result"
    reference = json.loads((ROOT / "data/library_seeds/naphtha-first-order-report.json").read_text())
    library.save_verification(reference)
    assert library.summary()["counts"]["verification"] == 1
    assert library.eligible_measurements() == []
    result["status"] = "incomplete"
    with pytest.raises(ValueError):
        library.save_simulation(result)


def test_baseline_cache_is_bound_to_measured_inputs_and_physics_fingerprint(tmp_path):
    library = DataLibrary(tmp_path, bootstrap=False)
    record_id = library.import_measurements([measurement()])["record_ids"][0]
    result = json.loads((ROOT / "data/library_seeds/naphtha-default-scenario.json").read_text())
    fingerprint = {"mechanism_sha256": result["mechanism"]["sha256"], "pfr_code_sha256": "test-only"}
    library.save_baseline(record_id, result, fingerprint)
    assert library.get_baseline(record_id, fingerprint) == result
    assert library.get_baseline(record_id, {**fingerprint, "pfr_code_sha256": "changed"}) is None
    changed = deepcopy(result)
    changed["parameters"]["cot_c"] += 5
    with pytest.raises(ValueError, match="조건"):
        library.save_baseline(record_id, changed, fingerprint)
    with pytest.raises(ValueError, match="지문"):
        library.save_baseline(record_id, result, {"mechanism_sha256": "wrong"})


def test_models_settings_events_persist_and_rejected_model_cannot_activate(tmp_path):
    library = DataLibrary(tmp_path, bootstrap=False)
    rejected = {"id": "test-rejected", "status": "rejected", "validation": {"passed": False}}
    library.save_model(rejected)
    with pytest.raises(ValueError):
        library.activate_model(rejected["id"])
    approved = {"id": "test-approved", "status": "approved", "validation": {"passed": True}}
    library.save_model(approved)
    library.activate_model(approved["id"])
    library.set_setting("auto_training", True)
    event = library.record_event("test-only-model-check", {"model_id": approved["id"]})
    restored = DataLibrary(tmp_path, bootstrap=False)
    assert restored.active_model() == approved
    assert restored.get_setting("auto_training") is True
    assert restored.list_events()[0] == event
    with pytest.raises(ValueError, match="덮어쓸"):
        restored.save_model({**approved, "validation": {"passed": False}})


def test_backup_restores_facts_but_archives_models_and_baselines(tmp_path):
    original = DataLibrary(tmp_path / "original")
    record_id = original.import_measurements([measurement()])["record_ids"][0]
    result = json.loads((ROOT / "data/library_seeds/naphtha-default-scenario.json").read_text())
    fingerprint = {"mechanism_sha256": result["mechanism"]["sha256"]}
    original.save_baseline(record_id, result, fingerprint)
    original.save_model({"id": "test-model", "status": "approved"})
    original.activate_model("test-model")
    original.record_event("test-only", {"record_id": record_id})
    backup = original.export_library()
    target = DataLibrary(tmp_path / "restored", bootstrap=False)
    report = target.restore_records(backup)
    assert report["inserted"] == 62 and report["models_archived"] == 1
    assert target.summary()["counts"] == original.summary()["counts"]
    assert target.active_model() is None
    assert target.get_baseline(record_id, fingerprint) is None
    assert len(target.export_library()["archival_baselines"]) == 1
    assert target.list_models()[0]["status"] == "archived"
    assert target.restore_records(backup)["inserted"] == 0
    assert target.get_record(record_id) == original.get_record(record_id)


def test_changed_backup_payload_or_origin_flags_rejected_atomically(tmp_path):
    original = DataLibrary(tmp_path / "original")
    backup = original.export_library()
    backup["seed_documents"][0]["payload"]["malicious_change"] = 1
    target = DataLibrary(tmp_path / "restored", bootstrap=False)
    with pytest.raises(ValueError, match="チェック|체크"):
        target.restore_records(backup)
    assert target.summary()["total"] == 0
    backup = original.export_library()
    backup["records"][0]["training_eligible"] = True
    with pytest.raises(ValueError):
        target.restore_records(backup)
    assert target.summary()["total"] == 0


def resign_test_backup(backup):
    """Test only: exercise schema checks behind the integrity check."""
    payload = {key: value for key, value in backup.items() if key != "backup_sha256"}
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)
    backup["backup_sha256"] = hashlib.sha256(canonical.encode()).hexdigest()


def test_timestamp_only_backup_edit_cannot_reverse_training_permission(tmp_path):
    original = DataLibrary(tmp_path / "original", bootstrap=False)
    original.import_measurements([measurement()])
    original.import_measurements([measurement(use_for_training=False)])
    assert original.eligible_measurements() == []
    backup = original.export_library()
    original_ids = [row["id"] for row in backup["records"]]
    for row in backup["records"]:
        if not row["training_eligible"]:
            row["created_at"] = "1900-01-01T00:00:00+00:00"
    target = DataLibrary(tmp_path / "target", bootstrap=False)
    with pytest.raises(ValueError, match="전체 체크섬"):
        target.restore_records(backup)
    assert target.summary()["total"] == 0
    assert target.list_events() == []
    untouched = original.export_library()
    target.restore_records(untouched)
    assert target.eligible_measurements() == []
    assert [row["id"] for row in target.export_library()["records"]] == original_ids
    assert target.export_library()["records"] == untouched["records"]


@pytest.mark.parametrize("timestamp", [None, "", "not-a-date", "2026-11-22", "2026-11-22T12:34:56", "0001-01-01T00:00:00+14:00"])
def test_restore_rejects_non_timezone_iso_created_at_before_any_insert(tmp_path, timestamp):
    original = DataLibrary(tmp_path / "original", bootstrap=False)
    original.import_measurements([measurement()])
    backup = original.export_library()
    backup["records"][0]["created_at"] = timestamp
    resign_test_backup(backup)
    target = DataLibrary(tmp_path / "target", bootstrap=False)
    with pytest.raises(ValueError, match="시간대"):
        target.restore_records(backup)
    assert target.summary()["total"] == 0


def test_backup_checksum_covers_settings_and_is_required(tmp_path):
    original = DataLibrary(tmp_path / "original", bootstrap=False)
    original.import_measurements([measurement()])
    original.set_setting("auto_train", True)
    target = DataLibrary(tmp_path / "target", bootstrap=False)
    backup = original.export_library()
    backup["settings"]["auto_train"] = False
    with pytest.raises(ValueError, match="전체 체크섬"):
        target.restore_records(backup)
    backup = original.export_library()
    del backup["backup_sha256"]
    with pytest.raises(ValueError, match="전체 체크섬"):
        target.restore_records(backup)
    assert target.summary()["total"] == 0


def test_aware_timestamp_ordering_uses_instants_and_preserves_original_text(tmp_path):
    original = DataLibrary(tmp_path / "original", bootstrap=False)
    original.import_measurements([measurement()])
    original.import_measurements([measurement(use_for_training=False)])
    backup = original.export_library()
    for row in backup["records"]:
        row["created_at"] = "2026-11-22T00:00:00+00:00" if row["training_eligible"] else "2026-11-22T08:00:00+09:00"
    # A checksum protects integrity, not who authored or authorized the facts.
    resign_test_backup(backup)
    target = DataLibrary(tmp_path / "target", bootstrap=False)
    target.restore_records(backup)
    assert len(target.eligible_measurements()) == 1  # The true declaration is one hour newer.
    assert {row["id"]: row["created_at"] for row in target.export_library()["records"]} == {
        row["id"]: row["created_at"] for row in backup["records"]}


def test_backup_integrity_survives_browser_number_round_trip(tmp_path):
    original = DataLibrary(tmp_path / "original")
    original.import_measurements([measurement()])
    backup = original.export_library()

    def browser_numbers(value):
        if isinstance(value, bool):
            return value
        if isinstance(value, (int, float)):
            number = float(value)
            return int(number) if number.is_integer() else number
        if isinstance(value, list):
            return [browser_numbers(item) for item in value]
        if isinstance(value, dict):
            return {key: browser_numbers(item) for key, item in value.items()}
        return value

    target = DataLibrary(tmp_path / "restored", bootstrap=False)
    result = target.restore_records(browser_numbers(backup))
    assert result["inserted"] == original.summary()["total"]
    assert {row["id"] for row in target.export_library()["records"]} == {row["id"] for row in backup["records"]}
