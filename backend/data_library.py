"""Append-only scientific data library, with explicit origin and learning rights.

Personal data lives outside the checkout. A simulation, an analytical check and
an out-of-domain observation never become measured naphtha training labels.
"""
from __future__ import annotations

from contextlib import contextmanager
from datetime import date, datetime, timedelta, timezone
from functools import lru_cache
import hashlib
import json
import math
from numbers import Real
import os
from pathlib import Path
import sqlite3
import uuid

from .measurement_targets import measurement_target, observed_value, validate_stored_target
from .naphtha_model import DEFAULTS, validate_inputs

ROOT = Path(__file__).resolve().parents[1]
KINDS = ("simulation", "measured", "verification", "external_observation")
YIELDS = ("ethylene_yield_pct", "propylene_yield_pct")
COMMON_PARAMETERS = {"inlet_temperature_c", "cot_c", "pressure_bar", "pressure_drop_bar", "steam_ratio", "feed_rate_kg_h", "tube_diameter_m", "reactor_basis"}


def _now():
    return datetime.now(timezone.utc).isoformat()


def _numeric_json_value(value):
    # JSON/JavaScript has one number type. A browser round-trip turns 850.0
    # into 850; that must not change the integrity of the same numeric facts.
    if isinstance(value, float) and math.isfinite(value) and value.is_integer():
        return int(value)
    if isinstance(value, dict):
        return {key: _numeric_json_value(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_numeric_json_value(item) for item in value]
    return value


def _json(value):
    return json.dumps(_numeric_json_value(value), sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)


def _digest(value):
    return hashlib.sha256(_json(value).encode()).hexdigest()


def _timestamp(value, name):
    """Validate an aware ISO timestamp and normalize its ordering key to UTC."""
    if not isinstance(value, str) or not value or len(value) > 64:
        raise ValueError(f"{name}은 시간대가 포함된 ISO 날짜·시간이어야 합니다.")
    try:
        parsed = datetime.fromisoformat(value)
        if parsed.tzinfo is None or parsed.utcoffset() is None:
            raise ValueError()
        return parsed.astimezone(timezone.utc).isoformat()
    except (ValueError, OverflowError) as exc:
        raise ValueError(f"{name}은 시간대가 포함된 ISO 날짜·시간이어야 합니다.") from exc


def _backup_digest(backup):
    # Integrity detects changed backup facts; it does not authenticate a
    # publisher or certify that user-declared observations are measurements.
    return _digest({key: value for key, value in backup.items() if key != "backup_sha256"})


def _text(value, name, maximum=2000):
    if not isinstance(value, str) or not value.strip() or len(value) > maximum:
        raise ValueError(f"{name}은 비어 있지 않은 문자열이어야 합니다.")
    return value.strip()


def _finite(value, name, lower=0, upper=100):
    if isinstance(value, bool) or not isinstance(value, Real) or not math.isfinite(value) or not lower <= value <= upper:
        raise ValueError(f"{name}은 {lower}~{upper} 범위의 유한한 숫자여야 합니다.")
    return float(value)


def _content(record):
    return {key: record[key] for key in ("kind", "label", "group_id", "source", "payload", "provenance", "training_eligible", "compatible")}


def _record(kind, payload, *, label="", group_id=None, source="", provenance=None, training_eligible=False, compatible=False):
    if kind not in KINDS:
        raise ValueError("지원하지 않는 자료 종류입니다.")
    record = {"schema_version": 1, "kind": kind, "label": str(label), "group_id": group_id,
              "source": source, "payload": payload, "provenance": provenance or {},
              "training_eligible": bool(training_eligible), "compatible": bool(compatible)}
    digest = _digest(_content(record))
    record.update(id=f"{kind}_{digest}", content_sha256=digest, created_at=_now())
    return record


def validate_measurement(row, *, declaration_revision: int | None = None):
    """Reject missing measured inputs; only the inactive basis field is defaulted."""
    if not isinstance(row, dict):
        raise ValueError("실측 자료 행은 객체여야 합니다.")
    allowed = {"parameters", "composition", "observed_yields", "group_id", "source", "observed_date", "yield_basis", "rights_confirmed", "use_for_training", "citation", "uncertainty", "label"}
    if set(row) - allowed:
        raise ValueError("알 수 없는 실측 필드: " + ", ".join(sorted(set(row) - allowed)))
    parameters = row.get("parameters")
    if not isinstance(parameters, dict):
        raise ValueError("실제 운전 parameters를 명시해야 합니다.")
    basis = parameters.get("reactor_basis")
    active = "residence_time_s" if basis == "residence_time" else "coil_length_m"
    required = COMMON_PARAMETERS | {active}
    if required - set(parameters):
        raise ValueError("실측 조건이 누락됐습니다: " + ", ".join(sorted(required - set(parameters))))
    if "composition" not in row or row["composition"] is None:
        raise ValueError("실측 원료 조성을 명시해야 합니다.")
    normalized, feed = validate_inputs(parameters, row["composition"])
    observed = row.get("observed_yields")
    if not isinstance(observed, dict) or set(observed) != set(YIELDS):
        raise ValueError("에틸렌·프로필렌 실측 질량 수율을 모두 명시해야 합니다.")
    observed = {key: _finite(observed[key], key) for key in YIELDS}
    if sum(observed.values()) > 100 + 1e-9:
        raise ValueError("에틸렌·프로필렌 실측 수율 합이 100wt%를 초과합니다.")
    if row.get("yield_basis") != "dryfeed_wt_pct":
        raise ValueError("실측 수율 기준은 dryfeed_wt_pct여야 합니다.")
    source = _text(row.get("source"), "source")
    group = _text(row.get("group_id"), "독립 실험 group_id", 256)
    observed_date = _text(row.get("observed_date"), "observed_date", 10)
    try:
        if date.fromisoformat(observed_date).isoformat() != observed_date:
            raise ValueError()
    except ValueError as exc:
        raise ValueError("observed_date는 YYYY-MM-DD 형식이어야 합니다.") from exc
    flags = {}
    for key in ("rights_confirmed", "use_for_training"):
        value = row.get(key, False)
        if not isinstance(value, bool):
            raise ValueError(f"{key}는 true 또는 false여야 합니다.")
        flags[key] = value
    uncertainty = row.get("uncertainty")
    if uncertainty is not None:
        if not isinstance(uncertainty, dict) or set(uncertainty) != set(YIELDS):
            raise ValueError("불확도는 null 또는 두 생성물의 wt%p 값이어야 합니다.")
        uncertainty = {key: _finite(uncertainty[key], "uncertainty." + key) for key in YIELDS}
    citation = row.get("citation", "")
    if not isinstance(citation, str) or len(citation) > 5000:
        raise ValueError("citation은 문자열이어야 합니다.")
    inactive = "coil_length_m" if basis == "residence_time" else "residence_time_s"
    payload = {"parameters": normalized, "composition": feed, "observed_yields": observed,
               "observed_date": observed_date, "yield_basis": "dryfeed_wt_pct"}
    identity_parameters = {key: value for key, value in normalized.items() if key != inactive}
    provenance = {"source": source, "citation": citation, "uncertainty": uncertainty, **flags,
                  "origin": "user_declared_measurement", "independence": "user_declared_campaign_group",
                  "inactive_parameter_fields": [inactive], "inactive_fields_are_not_measurements": True,
                  "measurement_identity": _digest({"parameters": identity_parameters, "composition": feed,
                       "observed_yields": observed, "source": source, "observed_date": observed_date})}
    if declaration_revision is not None:
        if isinstance(declaration_revision, bool) or not isinstance(declaration_revision, int) or declaration_revision < 2:
            raise ValueError("declaration_revision은 2 이상의 정수여야 합니다.")
        provenance["declaration_revision"] = declaration_revision
    return _record("measured", payload, label=row.get("label", "실측 자료"), group_id=group,
                   source=source, provenance=provenance, compatible=True,
                   training_eligible=flags["rights_confirmed"] and flags["use_for_training"])


_NON_MASS_BALANCE_YIELD_MARKERS = ("conversion", "selectivity", "purity", "ratio", "efficiency")


@lru_cache(maxsize=64)
def _process_contract(product_id, model_id):
    from .process_models import get_model

    target = measurement_target(product_id, model_id)
    schema = get_model(model_id).schema(product_id=product_id)
    return target, schema.get("defaults") or {}, schema.get("default_composition") or {}


def _process_identity(payload, source, *, legacy=False, active_only=False):
    """Compare the actual conditions without rewriting submitted facts or old checksums."""
    pid, mid = payload["product_id"], payload["model_id"]
    params, comp, yields = payload["parameters"], payload["composition"], payload["observed_yields"]
    if not legacy:
        target, defaults, default_comp = _process_contract(pid, mid)
        params = {**defaults, **params}
        if active_only and mid == "naphtha_steam_cracking_pfr":
            # The other coordinate is a calculated output. Exclude it from
            # comparisons without changing the record hashes in older exports.
            inactive = "residence_time_s" if params["reactor_basis"] == "fixed_geometry" else "coil_length_m"
            params.pop(inactive, None)
        comp = {k: v for k, v in (comp or default_comp).items() if v != 0}
        if len(yields) == 1:
            yields = {target.key: observed_value(target, yields, payload["yield_basis"])}
    return _digest({
        "product_id": pid, "model_id": mid, "parameters": params, "composition": comp,
        "observed_yields": yields, "source": source, "observed_date": payload["observed_date"],
    })


def measurement_identity(record):
    prov = record["provenance"]
    if prov.get("origin") != "chemical_process_measurement":
        return prov.get("measurement_identity") or record["id"]
    try:
        # Recompute for rows written before defaults and yield aliases were normalized.
        return _process_identity(record["payload"], record["source"], active_only=True)
    except (KeyError, TypeError, ValueError, AttributeError):
        # Incompatible historical rows are retained for review, not identity matching.
        return record["id"]


def validate_process_measurement(row, *, declaration_revision: int | None = None):
    """Validate a measured observation for any registered chemical process/product."""
    from .model_selector import PRODUCTS_BY_ID

    if not isinstance(row, dict):
        raise ValueError("실측 자료 행은 객체여야 합니다.")
    allowed = {
        "product_id", "model_id", "parameters", "composition", "observed_yields",
        "group_id", "source", "observed_date", "yield_basis",
        "rights_confirmed", "use_for_training", "citation", "uncertainty", "label",
    }
    if set(row) - allowed:
        raise ValueError("알 수 없는 실측 필드: " + ", ".join(sorted(set(row) - allowed)))
    product_id = _text(row.get("product_id"), "product_id", 64)
    if product_id not in PRODUCTS_BY_ID:
        raise ValueError(f"지원하지 않는 product_id입니다: {product_id}")
    model_id = _text(row.get("model_id"), "model_id", 128)
    target = measurement_target(product_id, model_id)
    from .process_models import get_model
    parameters = row.get("parameters")
    if not isinstance(parameters, dict) or not parameters:
        raise ValueError("실제 운전 parameters를 명시해야 합니다.")
    _json(parameters)
    composition = row.get("composition") or {}
    if not isinstance(composition, dict):
        raise ValueError("composition은 객체여야 합니다.")
    _json(composition)

    model = get_model(model_id)
    schema = model.schema(product_id=product_id)
    bounds = schema.get("bounds") or {}
    defaults = schema.get("defaults") or {}
    allowed_params = set(bounds) | set(defaults)
    unknown_params = set(parameters) - allowed_params
    if unknown_params:
        raise ValueError("지원하지 않는 운전 파라미터입니다: " + ", ".join(sorted(unknown_params)))
    select_options = {
        f["key"]: {opt["value"] for opt in f.get("options", [])}
        for f in schema.get("parameter_fields", [])
        if f.get("type") == "select" and f.get("options")
    }
    for key, val in parameters.items():
        if key in select_options:
            if not isinstance(val, str) or val not in select_options[key]:
                raise ValueError(f"{key} 허용값이 아닙니다: {val}")
        elif key in bounds:
            b = bounds[key]
            _finite(val, key, b["min"], b["max"])
    merged_params = {**defaults, **parameters}
    if model_id == "naphtha_steam_cracking_pfr":
        validate_inputs(merged_params, composition if composition else None)
    else:
        if "inlet_temperature_c" in merged_params:
            out_key = "cot_c" if "cot_c" in merged_params else ("outlet_temperature_c" if "outlet_temperature_c" in merged_params else None)
            if out_key and float(merged_params[out_key]) < float(merged_params["inlet_temperature_c"]):
                raise ValueError(f"{out_key}는 inlet_temperature_c 이상이어야 합니다.")
        if model_id.startswith("methanol_synthesis"):
            gas_sum = sum(float(merged_params.get(k, 0.0)) for k in ("h2_mole_pct", "co_mole_pct", "co2_mole_pct"))
            if gas_sum > 100.0 + 1e-9:
                raise ValueError("H2/CO/CO2 몰분율 합계는 100% 이하여야 합니다.")
        if composition:
            if not schema.get("supports_composition"):
                raise ValueError(f"모델 '{model_id}'은(는) composition 입력을 지원하지 않습니다.")
            allowed_species = {
                c["id"] for c in (schema.get("feed_components") or [])
                if isinstance(c, dict) and c.get("id")
            }
            if allowed_species:
                unknown_species = set(composition) - allowed_species
                if unknown_species:
                    raise ValueError("지원하지 않는 원료 성분: " + ", ".join(sorted(unknown_species)))
            comp_vals = [_finite(v, f"composition.{k}", 0, 100) for k, v in composition.items()]
            if abs(sum(comp_vals) - 100.0) > 1e-4:
                raise ValueError("composition 합계는 100%여야 합니다.")
            if hasattr(model, "validate") and callable(model.validate):
                model.validate(merged_params, composition)

    observed = row.get("observed_yields")
    if not isinstance(observed, dict) or not observed:
        raise ValueError("관측 수율 observed_yields를 1개 이상 명시해야 합니다.")
    observed = {str(key): _finite(val, f"observed_yields.{key}", 0, 100) for key, val in observed.items()}
    product_yield_values = [
        val for key, val in observed.items()
        if not any(marker in key.lower() for marker in _NON_MASS_BALANCE_YIELD_MARKERS)
    ]
    if len(product_yield_values) > 1 and sum(product_yield_values) > 100.0 + 1e-6:
        raise ValueError(
            f"실측 생성물 수율 합계({sum(product_yield_values):.2f}%)가 100%를 초과하여 물질수지에 위배됩니다."
        )
    yield_basis = _text(row.get("yield_basis", "feed_wt_pct"), "yield_basis", 64)
    observed_value(target, observed, yield_basis)
    source = _text(row.get("source"), "source")
    group = _text(row.get("group_id"), "독립 실험 group_id", 256)
    observed_date = _text(row.get("observed_date"), "observed_date", 10)
    try:
        if date.fromisoformat(observed_date).isoformat() != observed_date:
            raise ValueError()
    except ValueError as exc:
        raise ValueError("observed_date는 YYYY-MM-DD 형식이어야 합니다.") from exc
    flags = {}
    for key in ("rights_confirmed", "use_for_training"):
        value = row.get(key, False)
        if not isinstance(value, bool):
            raise ValueError(f"{key}는 true 또는 false여야 합니다.")
        flags[key] = value
    citation = row.get("citation", "")
    if not isinstance(citation, str) or len(citation) > 5000:
        raise ValueError("citation은 문자열이어야 합니다.")
    uncertainty = row.get("uncertainty")
    if uncertainty is not None:
        if not isinstance(uncertainty, dict):
            raise ValueError("불확도는 null 또는 숫자 사전이어야 합니다.")
        uncertainty = {str(k): _finite(v, f"uncertainty.{k}", 0, 100) for k, v in uncertainty.items()}
    payload = {
        "product_id": product_id,
        "model_id": model_id,
        "parameters": parameters,
        "composition": composition,
        "observed_yields": observed,
        "observed_date": observed_date,
        "yield_basis": yield_basis,
    }
    provenance = {
        "source": source,
        "citation": citation,
        "uncertainty": uncertainty,
        **flags,
        "origin": "chemical_process_measurement",
        "product_id": product_id,
        "model_id": model_id,
        "independence": "user_declared_campaign_group",
        "measurement_identity": _process_identity(payload, source),
    }
    if declaration_revision is not None:
        if isinstance(declaration_revision, bool) or not isinstance(declaration_revision, int) or declaration_revision < 2:
            raise ValueError("declaration_revision은 2 이상의 정수여야 합니다.")
        provenance["declaration_revision"] = declaration_revision
    return _record(
        "measured",
        payload,
        label=row.get("label") or f"{product_id} 실측 자료",
        group_id=group,
        source=source,
        provenance=provenance,
        compatible=True,
        training_eligible=flags["rights_confirmed"] and flags["use_for_training"],
    )


def default_data_dir() -> Path:
    if env_dir := os.environ.get("NAPHTHA_DATA_DIR"):
        return Path(env_dir)
    if xdg_data := os.environ.get("XDG_DATA_HOME"):
        return Path(xdg_data) / "predict-model"
    return Path.home() / ".local" / "share" / "predict-model"


class DataLibrary:
    def __init__(self, data_dir=None, *, bootstrap=True):
        self.data_dir = Path(data_dir) if data_dir is not None else default_data_dir()
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.path = self.data_dir / "library.sqlite3"
        with self._connection() as connection:
            connection.executescript("""
            CREATE TABLE IF NOT EXISTS records(id TEXT PRIMARY KEY,kind TEXT NOT NULL,created_at TEXT NOT NULL,content_sha256 TEXT NOT NULL,record_json TEXT NOT NULL);
            CREATE INDEX IF NOT EXISTS records_kind ON records(kind,created_at);
            CREATE TABLE IF NOT EXISTS models(id TEXT PRIMARY KEY,created_at TEXT NOT NULL,model_json TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY,value_json TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS events(id TEXT PRIMARY KEY,kind TEXT NOT NULL,created_at TEXT NOT NULL,payload_json TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS baselines(record_id TEXT NOT NULL,fingerprint TEXT NOT NULL,prediction_json TEXT NOT NULL,PRIMARY KEY(record_id,fingerprint));
            CREATE TABLE IF NOT EXISTS seed_documents(id TEXT PRIMARY KEY,source_path TEXT NOT NULL,content_sha256 TEXT NOT NULL,payload_json TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS archival_baselines(id TEXT PRIMARY KEY,record_id TEXT NOT NULL,fingerprint TEXT NOT NULL,prediction_json TEXT NOT NULL);
            """)
        if bootstrap:
            self.bootstrap()

    @contextmanager
    def _connection(self):
        connection = sqlite3.connect(self.path, timeout=10)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA busy_timeout=10000")
        connection.execute("PRAGMA journal_mode=WAL")
        try:
            yield connection
            connection.commit()
        except BaseException:
            connection.rollback()
            raise
        finally:
            connection.close()

    @staticmethod
    def _insert(connection, record):
        cursor = connection.execute("INSERT OR IGNORE INTO records VALUES(?,?,?,?,?)",
                                   (record["id"], record["kind"], _timestamp(record["created_at"], "created_at"), record["content_sha256"], _json(record)))
        return cursor.rowcount == 1

    def bootstrap(self):
        manifest_path = ROOT / "data/library_seed_manifest.json"
        manifest_bytes = manifest_path.read_bytes()
        marker = hashlib.sha256(manifest_bytes).hexdigest()
        if self.get_setting("seed_manifest_sha256") == marker:
            return
        manifest = json.loads(manifest_bytes)
        documents = {}
        for item in manifest["documents"]:
            payload = (ROOT / item["path"]).read_bytes()
            if hashlib.sha256(payload).hexdigest() != item["sha256"]:
                raise ValueError("기존 검산 자료의 고정 체크섬이 다릅니다: " + item["path"])
            documents[item["path"]] = (json.loads(payload), item["sha256"])
        records = []
        for path, (document, digest) in documents.items():
            provenance = {"origin": "frozen_previous_test", "source_document_sha256": digest,
                          "source_document": path, "rights_confirmed": False, "use_for_training": False,
                          "measurement_uncertainty": None, "not_experimental_measurement": True}
            if path.endswith("naphtha-default-scenario.json"):
                records.append(_record("simulation", document, label="기존 기본 조건 계산", source=path, provenance=provenance))
            elif path.endswith("naphtha-fixed-coil-comparison.json"):
                for name, result in document.items():
                    records.append(_record("simulation", result, label="기존 고정 코일 " + name, source=path + "#" + name, provenance=provenance))
            elif path.endswith("naphtha-first-order-report.json"):
                records.append(_record("verification", document, label="기존 1차 반응 해석해 검산", source=path, provenance=provenance))
            else:
                conditions = {key: document[key] for key in ("pressure_pa", "feed_mole_fractions", "molar_flow_mol_s", "diameter_m", "length_m")}
                for observation in document["observations"]:
                    external_provenance = {**provenance, "origin": "secondary_public_digitization", "citation": document["citation"],
                         "license_status": document["license_status"], "repository": document["repository"],
                         "not_experimental_measurement": False, "not_naphtha_steam_domain": True,
                         "exclusion_reason": "toluene/argon mole-fraction data, not compatible naphtha/steam dry-feed wt%"}
                    records.append(_record("external_observation", {"observation": observation, "conditions": conditions},
                         label=f"Yuan2015 {observation['species']} {observation['temperature_k']:g}K", group_id=document["case_id"],
                         source=document["repository"]["url"], provenance=external_provenance))
        with self._connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            for path, (document, digest) in documents.items():
                connection.execute("INSERT OR IGNORE INTO seed_documents VALUES(?,?,?,?)", (digest, path, digest, _json(document)))
            for record in records:
                self._insert(connection, record)
            self._set_setting(connection, "seed_manifest_sha256", marker)
            self._set_setting(connection, "seed_status", {"status": "preserved", "manifest_sha256": marker,
                          "simulation": 3, "verification": 1, "external_observation": 57, "training_eligible": 0})

    def get_record(self, record_id):
        with self._connection() as connection:
            row = connection.execute("SELECT record_json FROM records WHERE id=?", (record_id,)).fetchone()
        return json.loads(row[0]) if row else None

    @staticmethod
    def _record_identity_tags(record):
        payload = record.get("payload") if isinstance(record.get("payload"), dict) else {}
        prov = record.get("provenance") if isinstance(record.get("provenance"), dict) else {}
        model_id = prov.get("model_id") or payload.get("model_id")
        product_id = prov.get("product_id") or payload.get("product_id")
        if model_id is None and record.get("kind") in ("simulation", "measured"):
            if prov.get("origin") in ("cantera_pfr_simulation", "frozen_previous_test", "user_declared_measurement"):
                model_id = "naphtha_steam_cracking_pfr"
                product_id = product_id or "ethylene"
        return product_id, model_id

    def list_records(self, kind=None, limit=100, offset=0, product_id=None, model_id=None):
        if kind is not None and kind not in KINDS:
            raise ValueError("지원하지 않는 자료 종류입니다.")
        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 10000 or isinstance(offset, bool) or not isinstance(offset, int) or offset < 0:
            raise ValueError("자료 조회 범위가 잘못됐습니다.")
        where = " WHERE kind=?" if kind else ""
        with self._connection() as connection:
            if product_id or model_id:
                rows = connection.execute(
                    "SELECT record_json FROM records" + where + " ORDER BY created_at DESC,id",
                    (kind,) if kind else (),
                ).fetchall()
                matched = []
                for row in rows:
                    rec = json.loads(row[0])
                    r_prod, r_model = self._record_identity_tags(rec)
                    if product_id and r_prod != product_id:
                        continue
                    if model_id and r_model != model_id:
                        continue
                    matched.append(rec)
                return matched[offset:offset + limit]
            values = (kind, limit, offset) if kind else (limit, offset)
            rows = connection.execute("SELECT record_json FROM records" + where + " ORDER BY created_at DESC,id LIMIT ? OFFSET ?", values).fetchall()
        return [json.loads(row[0]) for row in rows]

    def all_measured_records(self, *, product_id=None, model_id=None):
        """Return every measured record in newest-first order without the list_records 10,000-row cap."""
        with self._connection() as connection:
            rows = connection.execute(
                "SELECT record_json FROM records WHERE kind='measured' ORDER BY created_at DESC,id"
            ).fetchall()
        if not (product_id or model_id):
            return [json.loads(row[0]) for row in rows]
        matched = []
        for row in rows:
            rec = json.loads(row[0])
            r_prod, r_model = self._record_identity_tags(rec)
            if product_id and r_prod != product_id:
                continue
            if model_id and r_model != model_id:
                continue
            matched.append(rec)
        return matched

    def current_process_declarations(self, *, product_id=None, model_id=None):
        """Keep the original evidence ID across consecutive identical declarations.

        A backup can reaffirm consent at a later timestamp. Keep that timestamp
        in the append-only history for future merges, but only replace evidence
        when the declaration changes (including a withdrawal and re-grant).
        """
        records = self.all_measured_records(product_id=product_id, model_id=model_id)
        current = {}
        for rec in reversed(records):
            if (rec.get("provenance") or {}).get("origin") != "chemical_process_measurement":
                continue
            key = measurement_identity(rec)
            previous = current.get(key)
            if previous is None or self._declaration_content(previous) != self._declaration_content(rec):
                current[key] = rec
        return sorted(current.values(), key=lambda r: r.get("created_at", ""), reverse=True)

    def count_records(self, kind=None, product_id=None, model_id=None):
        if kind is not None and kind not in KINDS:
            raise ValueError("지원하지 않는 자료 종류입니다.")
        where = " WHERE kind=?" if kind else ""
        with self._connection() as connection:
            if product_id or model_id:
                rows = connection.execute(
                    "SELECT record_json FROM records" + where,
                    (kind,) if kind else (),
                ).fetchall()
                total = 0
                for row in rows:
                    r_prod, r_model = self._record_identity_tags(json.loads(row[0]))
                    if product_id and r_prod != product_id:
                        continue
                    if model_id and r_model != model_id:
                        continue
                    total += 1
                return total
            row = connection.execute(
                "SELECT COUNT(*) FROM records" + where,
                (kind,) if kind else (),
            ).fetchone()
            return int(row[0]) if row else 0

    def eligible_measurements(self):
        # One physical observation cannot enter twice merely under a new group
        # name or a revised declaration. Prefer the latest stored revision.
        # Keep Naphtha residual learning strictly scoped to naphtha-domain measurements.
        with self._connection() as connection:
            rows = connection.execute("SELECT record_json FROM records WHERE kind='measured' ORDER BY created_at DESC,id").fetchall()
        seen, accepted = set(), []
        for row in rows:
            record = json.loads(row[0])
            if record.get("provenance", {}).get("origin") == "chemical_process_measurement":
                continue
            identity = record["provenance"]["measurement_identity"]
            if identity in seen:
                continue
            seen.add(identity)
            if record["training_eligible"] and record["compatible"]:
                accepted.append(record)
        return accepted

    def model_evidence(self, model_id: str, product_id: str | None = None):
        """Summarize internal library evidence for a specific (model_id, product_id)."""
        sim_count = 0
        measured_count = 0
        eligible_count = 0
        with self._connection() as connection:
            rows = connection.execute("SELECT kind, record_json FROM records WHERE kind IN ('simulation','measured') ORDER BY created_at DESC,id").fetchall()
        seen_identities: set[str] = set()
        for kind, raw in rows:
            rec = json.loads(raw)
            r_prod, r_model = self._record_identity_tags(rec)
            if r_model != model_id:
                continue
            if product_id and r_prod != product_id:
                # Legacy naphtha ethylene records also inform naphtha cracking propylene/butadiene/btx evidence only if exact product matches
                continue
            if kind == "simulation":
                sim_count += 1
            elif kind == "measured":
                measured_count += 1
                prov = rec.get("provenance") or {}
                identity = measurement_identity(rec)
                if identity in seen_identities:
                    continue
                seen_identities.add(identity)
                if rec.get("training_eligible") and rec.get("compatible"):
                    if prov.get("origin") == "chemical_process_measurement":
                        try:
                            validate_stored_target(rec)
                            row = {
                                **(rec.get("payload") or {}),
                                "source": rec.get("source"),
                                "group_id": rec.get("group_id"),
                                "label": rec.get("label"),
                            }
                            for key in ("rights_confirmed", "use_for_training", "citation", "uncertainty"):
                                if key in prov:
                                    row[key] = prov[key]
                            validate_process_measurement(row)
                        except ValueError:
                            continue
                    eligible_count += 1

        active = None
        mae_key = "candidate_mae_pp"
        if model_id == "naphtha_steam_cracking_pfr" and (not product_id or f"{product_id}_yield_pct" in YIELDS):
            active = self.active_model()
        if product_id and (not active or active.get("status") != "approved"):
            from .continual_learning import get_active_continual_model
            active = get_active_continual_model(self, product_id, model_id)
            mae_key = "candidate_mae"
        has_approved = bool(active and active.get("status") == "approved")
        holdout_mae = None
        if has_approved and isinstance(active.get("validation"), dict):
            holdout_mae = active["validation"].get(mae_key)
        return {
            "simulation_count": sim_count,
            "measured_count": measured_count,
            "training_eligible_count": eligible_count,
            "total_records": sim_count + measured_count,
            "has_approved_calibration": has_approved,
            "approved_model_id": active.get("id") if has_approved else None,
            "holdout_mae_pp": holdout_mae,
        }

    def summary(self):
        with self._connection() as connection:
            counts = {kind: 0 for kind in KINDS}
            counts.update({row[0]: row[1] for row in connection.execute("SELECT kind,COUNT(*) FROM records GROUP BY kind")})
        return {"total": sum(counts.values()), "counts": counts, "training_eligible": len(self.eligible_measurements()),
                "compatible_measurements": counts["measured"], "seed_status": self.get_setting("seed_status", {"status": "not_bootstrapped"})}

    def save_simulation(self, result, label="", source="runtime"):
        if not isinstance(result, dict) or result.get("status") != "completed" or not result.get("solver", {}).get("completed") or not result.get("balance", {}).get("passed"):
            raise ValueError("완료되고 수지가 검증된 시뮬레이션만 보존할 수 있습니다.")
        validate_inputs(result.get("parameters"), result.get("composition"))
        if not isinstance(result.get("mechanism", {}).get("sha256"), str):
            raise ValueError("계산에 사용한 메커니즘 지문이 필요합니다.")
        _json(result)
        provenance = {"origin": "cantera_pfr_simulation", "rights_confirmed": False, "use_for_training": False,
                      "not_experimental_measurement": True, "mechanism_sha256": result["mechanism"]["sha256"],
                      "pfr_code_sha256": result["mechanism"].get("pfr_code_sha256", "not_recorded_in_legacy_result"),
                      "measurement_uncertainty": None}
        record = _record("simulation", result, label=label or "PFR 계산 결과", source=source, provenance=provenance)
        with self._connection() as connection:
            self._insert(connection, record)
        return self.get_record(record["id"])

    def save_process_simulation(self, result, label="", source="platform_prediction"):
        """Persist any completed, mass-balance-verified multi-chemical simulation."""
        from .process_models import get_all_model_ids

        if (
            not isinstance(result, dict)
            or result.get("status") != "completed"
            or not result.get("solver", {}).get("completed")
            or not result.get("balance", {}).get("passed")
        ):
            raise ValueError("완료되고 질량·원소 수지가 검증된 시뮬레이션만 보존할 수 있습니다.")
        model_id = _text(result.get("model_id"), "model_id", 128)
        if model_id not in get_all_model_ids():
            raise ValueError(f"지원하지 않는 model_id입니다: {model_id}")
        product_id = _text(result.get("product_id"), "product_id", 64)
        if not isinstance(result.get("parameters"), dict) or not isinstance(result.get("metrics"), dict):
            raise ValueError("시뮬레이션 결과에 parameters와 metrics가 필요합니다.")
        _json(result)
        provenance = {
            "origin": "chemical_process_simulation",
            "model_id": model_id,
            "product_id": product_id,
            "model_name": result.get("model_name", model_id),
            "rights_confirmed": False,
            "use_for_training": False,
            "not_experimental_measurement": True,
            "measurement_uncertainty": None,
        }
        default_label = label or f"{result.get('model_name', model_id)} ({product_id})"
        record = _record("simulation", result, label=default_label, source=source, provenance=provenance)
        with self._connection() as connection:
            self._insert(connection, record)
        return self.get_record(record["id"])

    def save_verification(self, result, label="", source="runtime"):
        if not isinstance(result, dict) or result.get("status") != "completed" or not isinstance(result.get("passed"), bool):
            raise ValueError("완료된 해석해 검산 결과만 보존할 수 있습니다.")
        _json(result)
        record = _record("verification", result, label=label or "1차 반응 해석해 검산", source=source,
                         provenance={"origin": "isolated_analytical_reference", "rights_confirmed": False,
                                     "use_for_training": False, "not_experimental_measurement": True})
        with self._connection() as connection:
            self._insert(connection, record)
        return self.get_record(record["id"])

    @staticmethod
    def _declarations(connection, identities):
        """Build one index per batch, including legacy records with a different raw key."""
        latest, revisions = {}, {}
        if identities:
            rows = connection.execute(
                "SELECT record_json FROM records WHERE kind='measured' ORDER BY created_at DESC,id"
            )
            for row in rows:
                record = json.loads(row[0])
                key = measurement_identity(record)
                if key in identities:
                    latest.setdefault(key, record)
                    rev = record["provenance"].get("declaration_revision", 1)
                    revisions[key] = max(revisions.get(key, 1), rev)
        return latest, revisions

    @staticmethod
    def _declaration_content(record):
        content = _content(record)
        prov = dict(record["provenance"])
        prov.pop("declaration_revision", None)
        if prov.get("origin") == "chemical_process_measurement":
            # The normalized identity already covers all physical facts and the
            # target basis is checked by validate_process_measurement.
            prov["measurement_identity"] = measurement_identity(record)
            content.pop("payload")
        return _digest({**content, "provenance": prov})

    @staticmethod
    def _revised(record, revision):
        content = _content(record)
        content["provenance"] = {**content["provenance"], "declaration_revision": revision}
        return {**_record(**content), "created_at": record["created_at"]}

    def _import_measured(self, records):
        inserted = 0
        record_ids = []
        with self._connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            keys = [measurement_identity(record) for record in records]
            latest, revisions = self._declarations(connection, set(keys))
            for key, record in zip(keys, records):
                previous = latest.get(key)
                if previous is not None:
                    if self._declaration_content(previous) == self._declaration_content(record):
                        record_ids.append(previous["id"])
                        continue
                    previous_time = datetime.fromisoformat(previous["created_at"])
                    if datetime.fromisoformat(record["created_at"]) <= previous_time:
                        record["created_at"] = (previous_time + timedelta(microseconds=1)).isoformat()
                if not self._insert(connection, record):
                    # OFF -> ON -> OFF reuses the first content digest.
                    revisions[key] = revisions.get(key, 1) + 1
                    record = self._revised(record, revisions[key])
                    if not self._insert(connection, record):
                        raise ValueError("실측 선언 이력의 개정 번호가 중복됩니다.")
                latest[key] = record
                inserted += 1
                record_ids.append(record["id"])
        return {"inserted": inserted, "duplicates": len(records) - inserted, "record_ids": record_ids}

    def import_measurements(self, rows):
        if not isinstance(rows, list) or not 1 <= len(rows) <= 1000:
            raise ValueError("실측 자료는 1~1000개 행의 배열이어야 합니다.")
        return self._import_measured([validate_measurement(row) for row in rows])

    def import_process_measurements(self, rows):
        if not isinstance(rows, list) or not 1 <= len(rows) <= 1000:
            raise ValueError("실측 자료는 1~1000개 행의 배열이어야 합니다.")
        records = []
        for index, row in enumerate(rows, 1):
            try:
                records.append(validate_process_measurement(row))
            except ValueError as exc:
                raise ValueError(f"실측 자료 {index}행 오류 · {exc}") from exc
        return self._import_measured(records)

    def store_baseline(self, record_id, prediction, fingerprint):
        record = self.get_record(record_id)
        if record is None:
            raise ValueError("기준 계산을 연결할 자료가 없습니다.")
        key = fingerprint if isinstance(fingerprint, str) else _json(fingerprint)
        if not key:
            raise ValueError("기준 계산 지문이 필요합니다.")
        if not isinstance(prediction, dict) or prediction.get("status") != "completed" or not prediction.get("solver", {}).get("completed") or not prediction.get("balance", {}).get("passed"):
            raise ValueError("완료된 PFR 기준 계산이 필요합니다.")
        if record["kind"] != "measured":
            raise ValueError("실측 자료에만 학습 기준 계산을 연결할 수 있습니다.")
        supplied, composition = validate_inputs(prediction.get("parameters"), prediction.get("composition"))
        measured = record["payload"]["parameters"]
        inactive = record["provenance"]["inactive_parameter_fields"]
        if any(supplied[key] != value for key, value in measured.items() if key not in inactive) or composition != record["payload"]["composition"]:
            raise ValueError("기준 계산 조건이 실측 자료의 실제 조건과 다릅니다.")
        if isinstance(fingerprint, dict):
            expected = fingerprint.get("mechanism_sha256", fingerprint.get("mechanism"))
            if isinstance(expected, str) and prediction.get("mechanism", {}).get("sha256") != expected:
                raise ValueError("기준 계산 메커니즘 지문이 다릅니다.")
        payload = _json(prediction)
        with self._connection() as connection:
            connection.execute("INSERT OR IGNORE INTO baselines VALUES(?,?,?)", (record_id, key, payload))

    def get_baseline(self, record_id, fingerprint):
        key = fingerprint if isinstance(fingerprint, str) else _json(fingerprint)
        with self._connection() as connection:
            row = connection.execute("SELECT prediction_json FROM baselines WHERE record_id=? AND fingerprint=?", (record_id, key)).fetchone()
        return json.loads(row[0]) if row else None

    cache_baseline = store_baseline
    save_baseline = store_baseline
    get_cached_baseline = get_baseline

    def save_model(self, model):
        if not isinstance(model, dict) or model.get("status") not in ("approved", "rejected", "archived"):
            raise ValueError("모델 상태는 approved/rejected/archived여야 합니다.")
        model_id = _text(model.get("id"), "model id", 256)
        payload = _json(model)
        with self._connection() as connection:
            old = connection.execute("SELECT model_json FROM models WHERE id=?", (model_id,)).fetchone()
            if old and old[0] != payload:
                raise ValueError("같은 모델 ID의 내용을 덮어쓸 수 없습니다.")
            connection.execute("INSERT OR IGNORE INTO models VALUES(?,?,?)", (model_id, _now(), payload))
        return self.get_model(model_id)

    def get_model(self, model_id):
        with self._connection() as connection:
            row = connection.execute("SELECT model_json FROM models WHERE id=?", (model_id,)).fetchone()
        return json.loads(row[0]) if row else None

    def list_models(self, limit=100):
        with self._connection() as connection:
            rows = connection.execute("SELECT model_json FROM models ORDER BY created_at DESC,id LIMIT ?", (min(10000, max(1, int(limit))),)).fetchall()
        return [json.loads(row[0]) for row in rows]

    def active_model(self):
        model_id = self.get_setting("active_model_id")
        return self.get_model(model_id) if model_id else None

    def activate_model(self, model_id):
        with self._connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            row = connection.execute("SELECT model_json FROM models WHERE id=?", (model_id,)).fetchone()
            if not row or json.loads(row[0]).get("status") != "approved":
                raise ValueError("검증을 통과한 approved 모델만 적용할 수 있습니다.")
            self._set_setting(connection, "active_model_id", model_id)
        return self.get_model(model_id)

    set_active_model = activate_model

    def deactivate_model(self):
        self.set_setting("active_model_id", None)

    @staticmethod
    def _set_setting(connection, key, value):
        connection.execute("INSERT INTO settings VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value_json=excluded.value_json", (key, _json(value)))

    def reserve_continual_version(self, pair_key, previous):
        """Allocate a per-pair sequence number independently of the active model."""
        key = f"continual_version::{pair_key}"
        with self._connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            entry = connection.execute("SELECT value_json FROM settings WHERE key=?", (key,)).fetchone()
            version = max(previous, int(entry[0]) if entry else 0) + 1
            self._set_setting(connection, key, version)
            return version

    def set_setting(self, key, value):
        _text(key, "setting key", 256)
        with self._connection() as connection:
            self._set_setting(connection, key, value)

    def get_setting(self, key, default=None):
        with self._connection() as connection:
            row = connection.execute("SELECT value_json FROM settings WHERE key=?", (key,)).fetchone()
        return json.loads(row[0]) if row else default

    def record_event(self, kind, payload):
        event = {"id": "event_" + uuid.uuid4().hex, "kind": _text(kind, "event kind", 256), "created_at": _now(), "payload": payload}
        with self._connection() as connection:
            connection.execute("INSERT INTO events VALUES(?,?,?,?)", (event["id"], event["kind"], event["created_at"], _json(payload)))
        return event

    def list_events(self, limit=100):
        with self._connection() as connection:
            rows = connection.execute("SELECT * FROM events ORDER BY created_at DESC,id LIMIT ?", (min(10000, max(1, int(limit))),)).fetchall()
        return [{"id": row["id"], "kind": row["kind"], "created_at": row["created_at"], "payload": json.loads(row["payload_json"])} for row in rows]

    def export_library(self):
        with self._connection() as connection:
            # One read transaction gives a consistent backup across all tables.
            connection.execute("BEGIN")
            records = [json.loads(row[0]) for row in connection.execute("SELECT record_json FROM records ORDER BY created_at,id")]
            models = [json.loads(row[0]) for row in connection.execute("SELECT model_json FROM models ORDER BY created_at,id")]
            settings = {row[0]: json.loads(row[1]) for row in connection.execute("SELECT key,value_json FROM settings")}
            events = [{"id": row[0], "kind": row[1], "created_at": row[2], "payload": json.loads(row[3])} for row in connection.execute("SELECT * FROM events ORDER BY created_at,id")]
            baselines = [{"record_id": row[0], "fingerprint": row[1], "prediction": json.loads(row[2])} for row in connection.execute("SELECT * FROM baselines")]
            documents = [{"id": row[0], "source_path": row[1], "content_sha256": row[2], "payload_sha256": _digest(json.loads(row[3])), "payload": json.loads(row[3])} for row in connection.execute("SELECT * FROM seed_documents")]
            archival_baselines = [{"id": row[0], "record_id": row[1], "fingerprint": row[2], "prediction": json.loads(row[3])} for row in connection.execute("SELECT * FROM archival_baselines")]
        backup = {"format": "naphtha_data_library", "schema_version": 1, "exported_at": _now(), "records": records,
                "models": models, "settings": settings, "events": events, "baselines": baselines, "archival_baselines": archival_baselines, "seed_documents": documents}
        backup["backup_sha256"] = _backup_digest(backup)
        return backup

    def restore_records(self, backup):
        """Restore provenance-preserving facts; imported models never activate."""
        if not isinstance(backup, dict) or backup.get("format") != "naphtha_data_library" or backup.get("schema_version") != 1:
            raise ValueError("지원하는 자료 라이브러리 백업이 아닙니다.")
        if not isinstance(backup.get("backup_sha256"), str) or _backup_digest(backup) != backup["backup_sha256"]:
            raise ValueError("백업 전체 체크섬이 다릅니다. 수정되지 않은 라이브러리 백업을 사용하세요.")
        _timestamp(backup.get("exported_at"), "exported_at")
        records = backup.get("records")
        if not isinstance(records, list) or len(records) > 100000:
            raise ValueError("백업의 자료 목록이 잘못됐습니다.")
        validated = []
        incompatible_legacy: list[dict[str, str]] = []
        for original in records:
            if not isinstance(original, dict) or original.get("kind") not in KINDS:
                raise ValueError("백업에 지원하지 않는 자료 종류가 있습니다.")
            _timestamp(original.get("created_at"), "created_at")
            if _digest(_content(original)) != original.get("content_sha256") or original.get("id") != original["kind"] + "_" + original["content_sha256"]:
                raise ValueError("백업 자료의 체크섬이 다릅니다.")
            if original["kind"] == "measured":
                prov = original.get("provenance") if isinstance(original.get("provenance"), dict) else {}
                decl_rev = prov.get("declaration_revision")
                if decl_rev is not None and (isinstance(decl_rev, bool) or not isinstance(decl_rev, int) or decl_rev < 2):
                    raise ValueError("실측 백업의 선언 개정 번호가 올바르지 않습니다.")
                row = {**original["payload"], "source": original["source"], "group_id": original["group_id"], "label": original["label"]}
                row.update({key: prov.get(key) for key in ("rights_confirmed", "use_for_training", "citation", "uncertainty")})
                if prov.get("origin") == "chemical_process_measurement":
                    try:
                        checked = validate_process_measurement(row, declaration_revision=decl_rev)
                    except ValueError as legacy_exc:
                        # Preserve unmodified historical records written by older permissive versions
                        # without letting a single incompatible legacy row block restoring valid data.
                        # Forged permission flags or missing identifiers are still rejected atomically.
                        payload = original.get("payload")
                        rights = prov.get("rights_confirmed")
                        use_train = prov.get("use_for_training")
                        if (
                            not isinstance(payload, dict)
                            or not payload.get("product_id")
                            or not payload.get("model_id")
                            or not isinstance(rights, bool)
                            or not isinstance(use_train, bool)
                            or original.get("training_eligible") is not (rights and use_train)
                            or not isinstance(original.get("compatible"), bool)
                        ):
                            raise ValueError("실측 백업의 학습 권한·조건 기록이 일치하지 않습니다.") from legacy_exc
                        incompatible_legacy.append({"id": original["id"], "reason": str(legacy_exc)})
                    else:
                        if checked["content_sha256"] != original["content_sha256"]:
                            # Older backups hashed the original parameter and yield spellings.
                            checked["provenance"]["measurement_identity"] = _process_identity(
                                checked["payload"], checked["source"], legacy=True,
                            )
                            if _digest(_content(checked)) != original["content_sha256"]:
                                raise ValueError("실측 백업의 학습 권한·조건 기록이 일치하지 않습니다.")
                else:
                    checked = validate_measurement(row, declaration_revision=decl_rev)
                    if checked["content_sha256"] != original["content_sha256"]:
                        raise ValueError("실측 백업의 학습 권한·조건 기록이 일치하지 않습니다.")
            elif original.get("training_eligible") or original.get("compatible"):
                raise ValueError("시뮬레이션·검산·범위 밖 관측을 학습 실측으로 복구할 수 없습니다.")
            _json(original)
            validated.append(original)
        imported_models = []
        for model in backup.get("models", []):
            if not isinstance(model, dict) or not isinstance(model.get("id"), str):
                raise ValueError("백업의 모델 기록이 잘못됐습니다.")
            archived = {**model, "id": "imported_" + _digest(model), "status": "archived", "imported_original_id": model["id"],
                        "import_notice": "Imported for review; never automatically activated."}
            imported_models.append(archived)
        documents = []
        for item in backup.get("seed_documents", []):
            # The original byte hash remains provenance; the separate canonical
            # fact hash validates parsed JSON independent of source whitespace.
            if not isinstance(item, dict) or not isinstance(item.get("payload"), dict) or _digest(item["payload"]) != item.get("payload_sha256"):
                raise ValueError("백업의 원본 문서 수치 체크섬이 다릅니다.")
            documents.append(item)
        events = backup.get("events", [])
        for event in events:
            if not isinstance(event, dict) or not all(isinstance(event.get(key), str) and event[key] for key in ("id", "kind", "created_at")) or "payload" not in event:
                raise ValueError("백업의 이력 기록이 잘못됐습니다.")
            _timestamp(event["created_at"], "event.created_at")
            _json(event)
        archival_baselines = []
        for baseline in [*backup.get("baselines", []), *backup.get("archival_baselines", [])]:
            if not isinstance(baseline, dict) or not isinstance(baseline.get("record_id"), str) or not isinstance(baseline.get("fingerprint"), str) or not isinstance(baseline.get("prediction"), dict):
                raise ValueError("백업의 보존용 기준 계산 기록이 잘못됐습니다.")
            _json(baseline)
            archival_baselines.append(baseline)
        inserted = 0
        with self._connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            # Separate databases can give the same content ID different
            # timestamps (e.g. OFF→ON here, then ON→OFF on the other device).
            # Preserve the newer declaration as a revision, never overwrite the
            # original record or give an old backup the time of this restore.
            collisions = {}
            for i, record in enumerate(validated):
                if self._insert(connection, record):
                    inserted += 1
                elif record["kind"] == "measured":
                    key = measurement_identity(record)
                    ts = _timestamp(record["created_at"], "created_at")
                    if key not in collisions or ts > collisions[key][0]:
                        collisions[key] = (ts, i)
            latest, revisions = self._declarations(connection, collisions)
            for key, (ts, i) in collisions.items():
                if ts <= _timestamp(latest[key]["created_at"], "created_at"):
                    continue
                revised = self._revised(validated[i], revisions[key] + 1)
                inserted += self._insert(connection, revised)
                validated[i] = revised
            for model in imported_models:
                connection.execute("INSERT OR IGNORE INTO models VALUES(?,?,?)", (model["id"], _now(), _json(model)))
            for document in documents:
                connection.execute("INSERT OR IGNORE INTO seed_documents VALUES(?,?,?,?)", (document["id"], document["source_path"], document["content_sha256"], _json(document["payload"])))
            for event in events:
                connection.execute("INSERT OR IGNORE INTO events VALUES(?,?,?,?)", (event["id"], event["kind"], _timestamp(event["created_at"], "event.created_at"), _json(event["payload"])))
            for baseline in archival_baselines:
                archive_id = _digest({key: baseline[key] for key in ("record_id", "fingerprint", "prediction")})
                connection.execute("INSERT OR IGNORE INTO archival_baselines VALUES(?,?,?,?)", (archive_id, baseline["record_id"], baseline["fingerprint"], _json(baseline["prediction"])))
        self.record_event("backup_restored", {"inserted": inserted, "duplicates": len(validated) - inserted, "models_archived": len(imported_models), "settings_activated": False, "incompatible_legacy_records": len(incompatible_legacy)})
        return {"inserted": inserted, "duplicates": len(validated) - inserted, "models_archived": len(imported_models),
                "record_ids": [record["id"] for record in validated], "automatic_activation": False,
                "events_preserved": len(events), "baselines_archived_untrusted": len(archival_baselines),
                "incompatible_legacy_records": incompatible_legacy}
