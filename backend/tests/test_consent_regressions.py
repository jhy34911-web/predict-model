"""Consent, independent validation and version history across import paths."""
from backend.continual_learning import (
    SETTINGS_HISTORY_KEY,
    _unseen_components,
    continual_learning_status,
    train_continual_model,
)
from backend.data_library import DataLibrary, _content, _digest, _record, validate_process_measurement
from backend.literature_training import _to_measurement_row, load_literature_dataset

PID = "propylene"
MID = "propane_dehydrogenation_pfr"


def pdh_rows():
    return [
        _to_measurement_row(row)
        for row in load_literature_dataset()["datasets"]
        if row["model_id"] == MID
    ]


def alternate_spelling(row):
    params = dict(row["parameters"])
    assert params.pop("feed_rate_kg_h") == 1000
    return {
        **row, "parameters": params,
        "observed_yields": {"yield_pct": row["observed_yields"]["propylene_yield_pct"]},
    }


def test_aliases_and_omitted_defaults_cannot_repeat_evidence_or_bypass_withdrawal(tmp_path):
    lib = DataLibrary(tmp_path, bootstrap=False)
    rows = pdh_rows()
    first = lib.import_process_measurements(rows)
    assert train_continual_model(lib, PID, MID)["active_version"] == 1

    aliases = [alternate_spelling(r) for r in rows]
    duplicate = lib.import_process_measurements(aliases)
    assert duplicate["record_ids"] == first["record_ids"]
    assert duplicate["inserted"] == 0
    report = train_continual_model(lib, PID, MID)
    assert report["decision"] == "already_current"
    assert report["counts"]["eligible_rows"] == len(rows)
    assert report["validation"]["incumbent_unseen_mae"] is None

    for version in (2, 3):
        lib.import_process_measurements([{**r, "use_for_training": False} for r in aliases])
        assert lib.model_evidence(MID, PID)["training_eligible_count"] == 0
        assert continual_learning_status(lib)["active_calibrated_models_count"] == 0
        assert train_continual_model(lib, PID, MID)["decision"] == "deferred"
        lib.set_setting(SETTINGS_HISTORY_KEY, [])  # Simulate history truncation.
        lib.import_process_measurements(rows)
        assert train_continual_model(lib, PID, MID)["active_version"] == version


def test_legacy_backup_uses_normalized_identity_without_rewriting_original(tmp_path):
    source = DataLibrary(tmp_path / "source", bootstrap=False)
    row = pdh_rows()[0]
    source.import_process_measurements([row])
    raw = validate_process_measurement({**alternate_spelling(row), "rights_confirmed": False})
    content = _content(raw)
    facts = {k: v for k, v in raw["payload"].items() if k != "yield_basis"}
    content["provenance"]["measurement_identity"] = _digest({**facts, "source": row["source"]})
    legacy = _record(**content)
    with source._connection() as conn:
        source._insert(conn, legacy)

    for name in ("first", "second"):
        restored = DataLibrary(tmp_path / name, bootstrap=False)
        result = restored.restore_records(source.export_library())
        assert result["inserted"] == 2
        assert restored.get_record(legacy["id"]) == legacy
        assert restored.model_evidence(MID, PID)["training_eligible_count"] == 0
        assert continual_learning_status(restored)["total_process_measurements"] == 0
        source = restored


def test_restore_newer_withdrawal_wins_over_duplicate_and_older_backups(tmp_path):
    local, remote = [DataLibrary(tmp_path / name, bootstrap=False) for name in ("local", "remote")]
    allowed = pdh_rows()
    withdrawn = [{**r, "use_for_training": False} for r in allowed]
    local.import_process_measurements(withdrawn)
    local.import_process_measurements(allowed)
    assert train_continual_model(local, PID, MID)["active_version"] == 1
    old = local.export_library()

    remote.import_process_measurements(allowed)
    remote.import_process_measurements(withdrawn)
    newer = remote.export_library()
    merged = local.restore_records(newer)
    assert merged["inserted"] == len(allowed)
    assert local.restore_records(newer)["inserted"] == 0
    assert local.restore_records(old)["inserted"] == 0
    assert continual_learning_status(local)["active_calibrated_models_count"] == 0
    assert local.model_evidence(MID, PID)["training_eligible_count"] == 0

    restored = DataLibrary(tmp_path / "merged", bootstrap=False)
    restored.restore_records(local.export_library())
    assert continual_learning_status(restored)["total_process_measurements"] == 0
    restored.import_process_measurements(allowed)
    assert restored.restore_records(newer)["inserted"] == 0
    assert restored.model_evidence(MID, PID)["training_eligible_count"] == len(allowed)


def test_unseen_requires_an_independent_campaign_and_an_unseen_condition():
    # A shared condition links groups A and B in the existing union-find.
    records = [
        {"id": "old", "group_id": "A"},
        {"id": "replicate", "group_id": "B"},
        {"id": "other", "group_id": "B"},
        {"id": "other_old_campaign", "group_id": "C"},
        {"id": "fresh", "group_id": "D"},
        {"id": "old_excluded_this_run", "group_id": "C"},
    ]
    samples = [
        {"component": "A", "record_ids": ["old", "replicate"]},
        {"component": "A", "record_ids": ["other"]},
        {"component": "C", "record_ids": ["other_old_campaign"]},
        {"component": "D", "record_ids": ["fresh"]},
    ]
    incumbent = {"train_record_ids": ["old", "old_excluded_this_run"]}
    assert _unseen_components(samples, records, incumbent) == {"D"}


def test_reaffirmation_by_another_library_preserves_active_evidence(tmp_path):
    local, remote = [DataLibrary(tmp_path / name, bootstrap=False) for name in ("local", "remote")]
    rows = pdh_rows()
    local.import_process_measurements(rows)
    active = train_continual_model(local, PID, MID)
    remote.import_process_measurements(rows)
    local.restore_records(remote.export_library())
    assert continual_learning_status(local)["active_calibrated_models_count"] == 1
    repeat = train_continual_model(local, PID, MID)
    assert repeat["decision"] == "already_current"
    assert repeat["active_model_id"] == active["active_model_id"]


def test_inactive_naphtha_length_cannot_bypass_withdrawal(tmp_path):
    lib = DataLibrary(tmp_path, bootstrap=False)
    row = next(_to_measurement_row(e) for e in load_literature_dataset()["datasets"]
               if e["product_id"] == "ethylene" and e["parameters"]["reactor_basis"] == "residence_time")
    lib.import_process_measurements([row])
    changed = {**row["parameters"], "coil_length_m": 87.0}
    lib.import_process_measurements([{**row, "parameters": changed, "use_for_training": False}])
    assert continual_learning_status(lib)["total_process_measurements"] == 0
