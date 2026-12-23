"""Unit and target contracts for process measurements, independent of solver execution."""
from __future__ import annotations

import math
from typing import NamedTuple

from .process_models import get_model


class MeasurementTarget(NamedTuple):
    key: str
    unit: str
    basis: str


_ALIASES = {"yield_pct", "primary_yield_pct", "target_yield_pct"}
_DRY_FEED_MODELS = {"naphtha_steam_cracking_pfr", "ethane_steam_cracking_pfr"}


def measurement_target(product_id: str, model_id: str) -> MeasurementTarget:
    """Resolve the exact predicted quantity before any row is inserted or paired."""
    model = get_model(model_id)
    if product_id not in model.supported_products:
        raise ValueError(f"모델 '{model_id}'은 물질 '{product_id}'을 지원하지 않습니다.")
    if product_id == "meg":
        return MeasurementTarget("meg_molar_yield_pct", "mol%", "molar_yield_pct")
    # Naphtha reports benzene alone. Ethylbenzene dehydrogenation reports
    # combined benzene + toluene. The two BTX labels are not interchangeable.
    if model_id in _DRY_FEED_MODELS:
        key = "benzene_yield_pct" if product_id == "btx" else f"{product_id}_yield_pct"
        return MeasurementTarget(key, "wt%", "dryfeed_wt_pct")
    return MeasurementTarget(f"{product_id}_yield_pct", "wt%", "feed_wt_pct")


def observed_value(target: MeasurementTarget, observed: dict, basis: str) -> float:
    if basis != target.basis:
        raise ValueError(f"{target.key} 수율 기준은 yield_basis='{target.basis}' ({target.unit})여야 합니다.")
    if not isinstance(observed, dict) or not observed:
        raise ValueError("관측 수율 observed_yields를 1개 이상 명시해야 합니다.")
    key = target.key
    aliases = _ALIASES.intersection(observed)
    if aliases:
        if len(observed) != 1:
            raise ValueError(f"여러 수율을 입력할 때는 공통 별칭 대신 '{key}' 등 개별 지표명을 사용하세요.")
        key = next(iter(aliases))
    if key not in observed:
        raise ValueError(f"선택한 물질과 모델에 맞는 수율 '{target.key}'이 observed_yields에 필요합니다.")
    value = observed[key]
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or not 0 <= value <= 100:
        raise ValueError(f"{key}은 0~100 범위의 유한한 숫자여야 합니다.")
    return float(value)


def validate_stored_target(record: dict) -> None:
    """Recheck append-only rows written by older versions before trusting their flags."""
    payload = record["payload"]
    provenance = record["provenance"]
    for field in ("product_id", "model_id"):
        if not payload.get(field) or payload[field] != provenance.get(field):
            raise ValueError(f"실측 자료의 출처와 {field}가 일치하지 않습니다.")
    target = measurement_target(payload["product_id"], payload["model_id"])
    observed_value(target, payload.get("observed_yields"), payload.get("yield_basis"))
