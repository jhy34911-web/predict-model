"""Natural-language Korean/English prompt command interpreter and executor.

Allows users to operate the multi-chemical yield prediction, reactor comparison,
sensitivity sweep, continual self-learning, public benchmark, and data library
workflows directly via natural-language prompts (similar to chatting with an AI
process engineer), with 100% deterministic physics execution and zero external
API-key dependencies.
"""
from __future__ import annotations

from datetime import date
import math
import re
from typing import Any

from .continual_learning import (
    continual_learning_status,
    train_all_continual_models,
    train_continual_model,
)
from .learning_service import platform_estimate
from .measurement_targets import measurement_target
from .model_selector import (
    PRODUCTS_CATALOG,
    get_production_environments,
    list_products,
    recommend_model,
    resolve_product,
)
from .process_models import get_model
from .public_benchmarks import evaluate_against_benchmarks, list_benchmarks

EXAMPLE_PROMPTS: list[dict[str, Any]] = [
    {"label": "단일 수율 예측", "prompt": "암모니아 200bar 450도에서 수율 예측해줘", "fill_only": False, "mutates_library": False},
    {"label": "CSTR 슬러리 예측", "prompt": "메탄올 CSTR로 60bar 250도 수율 계산해줘", "fill_only": False, "mutates_library": False},
    {"label": "반응기(PFR vs CSTR) 비교", "prompt": "MEG PFR이랑 CSTR 비교해줘", "fill_only": False, "mutates_library": False},
    {"label": "운전 변수 민감도 분석", "prompt": "암모니아 압력 100, 150, 200 bar로 민감도 비교해줘", "fill_only": False, "mutates_library": False},
    {"label": "생산 환경 추천 질문", "prompt": "초산에틸은 어떤 반응기 환경에서 생산하는게 좋아?", "fill_only": False, "mutates_library": False},
    {
        "label": "실측 등록 + 지속 학습 (양식)",
        "prompt": "초산에틸 BR 75도 60분 실측 수율 <실측값>% 그룹 <실험군ID>로 등록하고 재학습해줘",
        "fill_only": True,
        "mutates_library": True,
    },
    {"label": "지속 학습 현황 조회", "prompt": "지속 학습 상태랑 보정 모델 현황 알려줘", "fill_only": False, "mutates_library": False},
    {"label": "논문 정확도 테스트 결과", "prompt": "공개 논문 정확도 테스트 결과 보여줘", "fill_only": False, "mutates_library": False},
    {
        "label": "논문 데이터 학습 적용 (입력)",
        "prompt": "공개 논문 데이터 불러와서 학습해줘",
        "fill_only": True,
        "mutates_library": True,
    },
    {"label": "공개 문헌 대조 조회", "prompt": "메탄올 공개 문헌 데이터 보여줘", "fill_only": False, "mutates_library": False},
    {"label": "목표 수율 역산 (Design Spec)", "prompt": "초산에틸 BR 수율 50% 만들려면 온도 몇 도여야 해?", "fill_only": False, "mutates_library": False},
    {"label": "재순환 · 퍼지 루프", "prompt": "암모니아 퍼지 5% 재순환 루프 총괄 전환율 계산해줘", "fill_only": False, "mutates_library": False},
]


def _normalize(text: str) -> str:
    return re.sub(r"[\s_\-·/(),]+", "", text.strip().lower())


def _extract_product(prompt: str, context: dict[str, Any] | None = None) -> tuple[str | None, str]:
    """Extract product_id from prompt text (longest alias match), or fall back to active context."""
    norm = _normalize(prompt)
    best_id: str | None = None
    best_len = 0
    for spec in PRODUCTS_CATALOG:
        for alias in (spec.id, spec.name_ko, spec.name_en, spec.formula, *spec.aliases):
            a_norm = _normalize(alias)
            if len(a_norm) < 2:
                continue
            # Avoid matching short ASCII aliases like "sm" or "c2" inside unrelated English words
            if a_norm.isascii() and len(a_norm) <= 3:
                if not re.search(rf"(?<![a-z0-9]){re.escape(a_norm)}(?![a-z0-9])", prompt.lower()):
                    continue
            if a_norm in norm and len(a_norm) > best_len:
                best_id = spec.id
                best_len = len(a_norm)
    if best_id:
        return best_id, "prompt"
    if context and context.get("product_id"):
        try:
            spec = resolve_product(str(context["product_id"]))
            return spec.id, "context"
        except ValueError:
            pass
    return None, "none"


def _extract_reactors(prompt: str) -> list[str]:
    """Extract all reactor types mentioned in the prompt in order of appearance."""
    patterns = [
        ("PFR", r"(?<![a-z])pfr(?![a-z])|관형|고정층|플러그"),
        ("CSTR", r"(?<![a-z])cstr(?![a-z])|교반\s*탱크|연속\s*교반|유동층|슬러리|완전\s*혼합"),
        ("BR", r"(?<![a-z])br(?![a-z])|회분식|회분|배치|오토클레이브|batch"),
        ("EQUILIBRIUM", r"(?<![a-z])equilibrium(?![a-z])|열역학\s*평형|평형\s*상한|평형으로|평형\s*계산|평형\s*모델"),
    ]
    found: list[tuple[int, str]] = []
    lower = prompt.lower()
    for rt, pat in patterns:
        m = re.search(pat, lower)
        if m:
            found.append((m.start(), rt))
    found.sort(key=lambda pair: pair[0])
    return [rt for _, rt in found]


_SIGNED_NUM = r"(?<![0-9.a-zA-Z])([+\-−]?\d+(?:\.\d+)?)"
_PRESSURE_DROP = r"(?:압력\s*차|압력\s*강하|차압|압손|pressure\s*drop|delta\s*p|δp)"
_PRESSURE_UNITS = {"bar": 1.0, "atm": 1.01325, "기압": 1.01325, "mpa": 10.0, "kpa": 0.01}
_PRESSURE_UNIT = r"(?:bar|기압|atm|mpa|kpa)"


def _parse_signed_float(raw: str) -> float:
    return float(re.sub(r"\s+", "", raw).replace("−", "-"))


def _mask_span(text: str, match: re.Match[str]) -> str:
    return text[:match.start()] + (" " * (match.end() - match.start())) + text[match.end():]


def _extract_parameters_for_schema(prompt: str, schema: dict[str, Any]) -> dict[str, Any]:
    """Extract numeric/select operating parameters from natural-language text constrained to schema bounds."""
    bounds = schema.get("bounds") or {}
    params: dict[str, Any] = {}
    lower = prompt.lower()

    # 1. Explicit key=value pairs (highest priority)
    for key, raw_val in re.findall(r"([a-zA-Z_][a-zA-Z0-9_]*)\s*=\s*([+\-−]?\d+(?:\.\d+)?)", prompt):
        if key in bounds:
            params[key] = _parse_signed_float(raw_val)

    # 2. Inlet / outlet / COT temperatures — mask matched inlet/outlet spans so the
    # general temperature fallback never copies an inlet temperature onto outlet/COT.
    temp_scan = lower
    m_in = re.search(
        r"(?:입구(?:\s*온도)?|inlet(?:\s*temperature)?)\s*(?:은|는|을|를|[:=])?\s*([+\-−]?\d+(?:\.\d+)?)\s*(°?\s*c|℃|도|k(?![a-z/]))?",
        temp_scan,
    )
    if m_in:
        val = _parse_signed_float(m_in.group(1))
        if (m_in.group(2) or "").strip() == "k":
            val = round(val - 273.15, 2)
        if "inlet_temperature_c" in bounds and "inlet_temperature_c" not in params:
            params["inlet_temperature_c"] = val
        temp_scan = _mask_span(temp_scan, m_in)

    m_out = re.search(
        r"(?:출구(?:\s*온도)?|cot|outlet(?:\s*temperature)?)\s*(?:은|는|을|를|[:=])?\s*([+\-−]?\d+(?:\.\d+)?)\s*(°?\s*c|℃|도|k(?![a-z/]))?",
        temp_scan,
    )
    if m_out:
        val = _parse_signed_float(m_out.group(1))
        if (m_out.group(2) or "").strip() == "k":
            val = round(val - 273.15, 2)
        for k in ("cot_c", "outlet_temperature_c", "temperature_c"):
            if k in bounds and k not in params:
                params[k] = val
                break
        temp_scan = _mask_span(temp_scan, m_out)

    # General temperature mention (e.g., "450도", "75°C", "−75°C", "250 C", "723K")
    if not any(k in params for k in ("temperature_c", "cot_c", "outlet_temperature_c")):
        m_temp_c = re.search(_SIGNED_NUM + r"\s*(?:°\s*c|℃|도|\s+c(?![a-z]))", temp_scan)
        m_temp_k = re.search(_SIGNED_NUM + r"\s*k(?![a-z/])", temp_scan) if not m_temp_c else None
        temp_val = None
        if m_temp_c:
            temp_val = _parse_signed_float(m_temp_c.group(1))
        elif m_temp_k:
            temp_val = round(_parse_signed_float(m_temp_k.group(1)) - 273.15, 2)
        if temp_val is not None:
            for k in ("temperature_c", "cot_c", "outlet_temperature_c"):
                if k in bounds:
                    params[k] = temp_val
                    break

    # 3. Pressure drop (extract & mask BEFORE operating pressure so "압력차 1 bar" never sets pressure_bar)
    pressure_scan = lower
    m_dp = re.search(
        _PRESSURE_DROP + r"\s*(?:을|를|이|가|은|는|만|[:=])?\s*([+\-−]?\d+(?:\.\d+)?)\s*(" + _PRESSURE_UNIT + r")?",
        pressure_scan,
    )
    if m_dp:
        val = _parse_signed_float(m_dp.group(1))
        val *= _PRESSURE_UNITS[m_dp.group(2) or "bar"]
        if "pressure_drop_bar" in bounds and "pressure_drop_bar" not in params:
            params["pressure_drop_bar"] = val
        pressure_scan = _mask_span(pressure_scan, m_dp)

    # 3b. Operating pressure (bar / atm / 기압)
    if "pressure_bar" in bounds and "pressure_bar" not in params:
        m_p = re.search(_SIGNED_NUM + r"\s*(" + _PRESSURE_UNIT + r")", pressure_scan)
        if not m_p:
            m_p = re.search(
                r"(?:압력|pressure)\s*(?:을|를|이|가|은|는|[:=])?\s*([+\-−]?\d+(?:\.\d+)?)\s*(bar|기압|atm)?",
                pressure_scan,
            )
        if m_p:
            val = _parse_signed_float(m_p.group(1))
            params["pressure_bar"] = val * _PRESSURE_UNITS[m_p.group(2) or "bar"]

    # 4. Time (compound "1시간 30분" / "1 hr 30 min", or single hour / min / sec)
    m_hr_min = re.search(
        _SIGNED_NUM + r"\s*(?:시간|hrs?|hours?|h(?=\s*\d))\s*(?:및|과|와|and)?\s*([+]?\d+(?:\.\d+)?)\s*(?:분|min(?:utes?)?)",
        lower,
    )
    m_min = re.search(_SIGNED_NUM + r"\s*(?:분|min(?:utes?)?)", lower)
    m_hr = re.search(_SIGNED_NUM + r"\s*(?:시간|hrs?|hours?)", lower)
    m_sec = re.search(_SIGNED_NUM + r"\s*(?:초(?!산)|s(?:ec(?:onds?)?)?(?![a-z]))", lower)
    mins: float | None = None
    if m_hr_min:
        hr_val = _parse_signed_float(m_hr_min.group(1))
        min_val = _parse_signed_float(m_hr_min.group(2))
        mins = (hr_val * 60.0 - min_val) if hr_val < 0 else (hr_val * 60.0 + min_val)
    elif m_hr and m_min:
        hr_val = _parse_signed_float(m_hr.group(1))
        min_val = _parse_signed_float(m_min.group(1))
        mins = (hr_val * 60.0 - min_val) if (hr_val < 0 and min_val > 0) else (hr_val * 60.0 + min_val)
    elif m_min:
        mins = _parse_signed_float(m_min.group(1))
    elif m_hr:
        mins = _parse_signed_float(m_hr.group(1)) * 60.0
    if mins is not None or m_sec:
        seconds = _parse_signed_float(m_sec.group(1)) if m_sec else 0.0
        if mins is not None and mins < 0:
            seconds = -abs(seconds)
        seconds += (mins or 0.0) * 60.0
        for k in ("batch_time_min", "residence_time_min", "residence_time_s"):
            if k in bounds and k not in params:
                params[k] = seconds if k == "residence_time_s" else seconds / 60.0
                break

    # 5. GHSV / WHSV
    m_ghsv = re.search(r"ghsv\s*[:=]?\s*([+\-−]?\d+(?:\.\d+)?)", lower)
    if m_ghsv and "ghsv_per_h" in bounds and "ghsv_per_h" not in params:
        params["ghsv_per_h"] = _parse_signed_float(m_ghsv.group(1))
    m_whsv = re.search(r"whsv\s*[:=]?\s*([+\-−]?\d+(?:\.\d+)?)", lower)
    if m_whsv and "whsv_per_h" in bounds and "whsv_per_h" not in params:
        params["whsv_per_h"] = _parse_signed_float(m_whsv.group(1))

    # 6. Ratios, Inerts, Catalyst, Geometry & Feed rate
    ratio_patterns = [
        (r"(?:불활성(?:\s*(?:성분|가스|기체))?(?:\s*(?:비율|함량|농도|분율|몰분율))?|아르곤|inert(?:\s*(?:gas|mole|fraction|pct|content|level))?)\s*(?:을|를|이|가|은|는|[:=])?\s*([+\-−]?\d+(?:\.\d+)?)\s*(?:mol\s*%|몰\s*%|%)?", ("inert_mole_pct",)),
        (r"(?:스팀비|steam\s*ratio|sor)\s*[:=]?\s*([+\-−]?\d+(?:\.\d+)?)", ("steam_ratio", "steam_to_eb_molar_ratio", "steam_to_carbon_ratio")),
        (r"(?:s/c|스팀/탄소|steam/carbon)\s*[:=]?\s*([+\-−]?\d+(?:\.\d+)?)", ("steam_to_carbon_ratio",)),
        (r"(?:h2/n2|수소/질소)\s*[:=]?\s*([+\-−]?\d+(?:\.\d+)?)", ("h2_to_n2_ratio",)),
        (r"(?:h2/c3h8|수소/프로판)\s*[:=]?\s*([+\-−]?\d+(?:\.\d+)?)", ("h2_to_propane_ratio",)),
        (r"(?:물/eo|h2o/eo|수분비|물비)\s*[:=]?\s*([+\-−]?\d+(?:\.\d+)?)", ("water_to_eo_ratio",)),
        (r"(?:에탄올비|에탄올/초산|몰비)\s*[:=]?\s*([+\-−]?\d+(?:\.\d+)?)", ("ethanol_to_acid_ratio", "water_to_eo_ratio", "h2_to_n2_ratio")),
        (r"(?:촉매량|촉매|catalyst)\s*[:=]?\s*([+\-−]?\d+(?:\.\d+)?)\s*%?", ("catalyst_wt_pct", "catalyst_to_feed_ratio")),
        (r"(?:코일\s*길이|coil\s*length)\s*[:=]?\s*([+\-−]?\d+(?:\.\d+)?)\s*m?", ("coil_length_m",)),
        (r"(?:관\s*내경|tube\s*diameter)\s*[:=]?\s*([+\-−]?\d+(?:\.\d+)?)\s*m?", ("tube_diameter_m",)),
        (r"(?:유량|공급량|원료량|투입량|feed)\s*[:=]?\s*([+\-−]?\d+(?:\.\d+)?)\s*(?:kg/h|kg)?", ("feed_rate_kg_h", "eo_feed_kg_h", "initial_charge_kg", "initial_eo_kg", "initial_propane_kg", "initial_syngas_kg")),
        (_SIGNED_NUM + r"\s*kg/h", ("feed_rate_kg_h", "eo_feed_kg_h")),
    ]
    for pat, keys in ratio_patterns:
        m = re.search(pat, lower)
        if m:
            val = _parse_signed_float(m.group(1))
            for k in keys:
                if k in bounds and k not in params:
                    params[k] = val
                    break

    return params


_SWEEP_ITEM_UNIT = (
    r"(?:°\s*c|℃|도|" + _PRESSURE_UNIT +
    r"|시간|hrs?|hours?|분|min(?:utes?)?|초(?!산)|s(?:ec(?:onds?)?)?(?![a-z])|mol\s*%|wt\s*%|%|kg/h)"
)
_SWEEP_ITEM = r"[+\-−]?\d+(?:\.\d+)?(?:\s*" + _SWEEP_ITEM_UNIT + r")?"
_SWEEP_STEP = re.compile(_SIGNED_NUM + r"\s*(" + _SWEEP_ITEM_UNIT + r")?\s*간격")
_SWEEP_COUNT_ERROR = "민감도 분석은 2~7개 조건을 지원합니다. 조건 수나 간격을 조정해 주세요."


def _classify_sweep_unit(unit: str | None) -> tuple[str | None, float]:
    """Return (unit_family, multiplier_to_canonical) for a sweep value suffix."""
    if not unit:
        return None, 1.0
    u = re.sub(r"\s+", "", unit.lower())
    if u in ("°c", "℃", "도"):
        return "temp", 1.0
    if u in _PRESSURE_UNITS:
        return "pressure", _PRESSURE_UNITS[u]
    if u in ("분", "min", "minute", "minutes"):
        return "time_min", 1.0
    if u in ("시간", "hr", "hrs", "hour", "hours"):
        return "time_min", 60.0
    if u in ("초", "s", "sec", "second", "seconds"):
        return "time_min", 1.0 / 60.0
    if u == "kg/h":
        return "flow", 1.0
    if "%" in u:
        return "pct", 1.0
    return None, 1.0


def _resolve_sweep_variable(
    lower: str,
    bounds: dict[str, Any],
    span: tuple[int, int],
    unit_family: str | None,
) -> str | None:
    """Resolve the swept variable prioritizing attached value units and preceding variable nouns over fixed conditions."""
    before = lower[max(0, span[0] - 28):span[0]]
    # A value belonging to an earlier qualifier (e.g. 입구 400도 고정) is
    # outside the noun phrase immediately introducing the sweep.
    qualifier = re.split(r"[\d,;]|고정|유지|\bfixed\b", before)[-1]

    # 1. Unit directly attached to the sweep list/range (e.g. "50,60,70분", "140도, 170도, 190도", "100, 150, 200 bar")
    if unit_family == "temp":
        if re.search(r"입구|inlet", qualifier) and "inlet_temperature_c" in bounds:
            return "inlet_temperature_c"
        for k in ("cot_c", "temperature_c", "outlet_temperature_c", "inlet_temperature_c"):
            if k in bounds:
                return k
    elif unit_family == "pressure":
        if re.search(_PRESSURE_DROP, qualifier) and "pressure_drop_bar" in bounds:
            return "pressure_drop_bar"
        if "pressure_bar" in bounds:
            return "pressure_bar"
    elif unit_family == "time_min":
        for k in ("batch_time_min", "residence_time_min", "residence_time_s"):
            if k in bounds:
                return k
        raise ValueError("선택한 모델에서 반응 시간을 직접 변경할 수 없습니다.")
    elif unit_family == "flow":
        for k in ("feed_rate_kg_h", "eo_feed_kg_h"):
            if k in bounds:
                return k
    elif unit_family == "pct":
        if re.search(r"촉매|catalyst", before):
            for k in ("catalyst_wt_pct", "catalyst_to_feed_ratio"):
                if k in bounds:
                    return k
        if re.search(r"불활성|아르곤|inert", before) and "inert_mole_pct" in bounds:
            return "inert_mole_pct"

    var_candidates = [
        (_PRESSURE_DROP, ("pressure_drop_bar",)),
        (r"입구\s*온도|inlet", ("inlet_temperature_c",)),
        (r"온도|(?<![a-z])cot(?![a-z])|(?<![a-z])temp(?:erature)?(?![a-z])|°\s*c|℃|\d\s*도", ("cot_c", "temperature_c", "outlet_temperature_c", "inlet_temperature_c")),
        (r"압력|(?<![a-z])bar(?![a-z])|기압|pressure", ("pressure_bar",)),
        (r"배치\s*시간|체류\s*시간|반응\s*시간|시간|\bmin(?:utes?)?\b|\d\s*분|\d\s*초(?!산)", ("batch_time_min", "residence_time_min", "residence_time_s")),
        (r"ghsv|공간\s*속도", ("ghsv_per_h",)),
        (r"whsv", ("whsv_per_h",)),
        (r"불활성|아르곤|inert", ("inert_mole_pct",)),
        (r"스팀비|steam|s/c|sor", ("steam_ratio", "steam_to_carbon_ratio", "steam_to_eb_molar_ratio")),
        (r"물/eo|h2o/eo|수분비", ("water_to_eo_ratio",)),
        (r"에탄올비|몰비", ("ethanol_to_acid_ratio", "water_to_eo_ratio", "h2_to_n2_ratio")),
        (r"촉매", ("catalyst_wt_pct", "catalyst_to_feed_ratio")),
        (r"유량|공급량|(?<![a-z])feed(?![a-z])", ("feed_rate_kg_h", "eo_feed_kg_h")),
    ]

    # 2. Variable noun directly preceding the sweep span (closest match to span[0])
    near_matches: list[tuple[int, int, str]] = []
    for order_idx, (pat, keys) in enumerate(var_candidates):
        resolved = next((k for k in keys if k in bounds), None)
        if not resolved:
            continue
        for m in re.finditer(pat, before):
            near_matches.append((m.end(), -order_idx, resolved))
    if near_matches:
        near_matches.sort(reverse=True)
        return near_matches[0][2]

    # 3. Fallback across full prompt, demoting explicitly fixed parameters ("75도 고정")
    fix_re = re.compile(r"고정|유지|조건에서|fixed|hold|keep")
    scored: list[tuple[int, int, str]] = []
    for order_idx, (pat, keys) in enumerate(var_candidates):
        resolved = next((k for k in keys if k in bounds), None)
        if not resolved:
            continue
        matches = list(re.finditer(pat, lower))
        if not matches:
            continue
        is_fixed = all(
            bool(fix_re.search(lower[m.end():min(len(lower), m.end() + 18)]))
            for m in matches
        )
        scored.append((0 if is_fixed else 1, -order_idx, resolved))
    if scored:
        scored.sort(reverse=True)
        return scored[0][2]
    return None


def _extract_sweep_spec_with_span(prompt: str, schema: dict[str, Any]) -> tuple[str, list[float], tuple[int, int]] | None:
    """Parse variable name, 2..7 sweep values, and matched text span from a sensitivity/sweep prompt."""
    bounds = schema.get("bounds") or {}
    lower = prompt.lower()

    # Strip chemical IUPAC locant prefixes like "1,3-부타디엔" / "1,3-butadiene" using equal-length spaces
    # so character spans stay aligned with prompt/lower.
    cleaned_lower = re.sub(
        r"\b\d{1,2}(?:,\d{1,2})+(?=\s*[-‐‑–—]\s*(?:부타디엔|butadiene|[a-z가-힣]))",
        lambda m: " " * len(m.group(0)),
        lower,
    )

    # Pattern A: explicit comma-separated values with optional per-item or trailing unit
    # (e.g. "100, 150, 200 bar", "150,170,190도", "140도, 170도, 190도", "50,60,70분")
    item_re = re.compile(r"([+\-−]?\d+(?:\.\d+)?)\s*(" + _SWEEP_ITEM_UNIT + r")?")
    for m_list in re.finditer(
        r"(?<![0-9.a-zA-Z])(" + _SWEEP_ITEM + r"(?:\s*,\s*" + _SWEEP_ITEM + r")+)",
        cleaned_lower,
    ):
        parts = [p.strip() for p in m_list.group(1).split(",")]
        if len(parts) > 7:
            raise ValueError(_SWEEP_COUNT_ERROR)
        parsed_items: list[tuple[float, str | None, float]] = []
        valid_list = True
        for part in parts:
            im = item_re.fullmatch(part)
            if not im:
                valid_list = False
                break
            num = _parse_signed_float(im.group(1))
            fam, mult = _classify_sweep_unit(im.group(2))
            parsed_items.append((num, fam, mult))
        if not valid_list:
            continue
        families = {fam for _, fam, _ in parsed_items if fam is not None}
        # Reject mixed incompatible units like "75도, 60분"
        if len(families) > 1:
            continue
        unit_family = next(iter(families), None)
        trailing_mult = next((mult for _, fam, mult in reversed(parsed_items) if fam is not None), 1.0)
        span = (m_list.start(), m_list.end())
        var_key = _resolve_sweep_variable(lower, bounds, span, unit_family)
        if var_key is not None:
            scale = 60.0 if unit_family == "time_min" and var_key == "residence_time_s" else 1.0
            vals = [
                num * ((mult if fam is not None else trailing_mult) * scale)
                for num, fam, mult in parsed_items
            ]
            return var_key, vals, span

    # Pattern B: signed range with step or count: "-150~170도", "150에서 190까지 10 간격", "150~190 5단계"
    m_range = re.search(
        r"(?<![0-9.a-zA-Z])([+\-−]?\d+(?:\.\d+)?)\s*(" + _SWEEP_ITEM_UNIT + r")?\s*"
        r"(?:~|～|에서|부터|[-–—]|\bto\b)\s*"
        r"([+\-−]?\d+(?:\.\d+)?)\s*(" + _SWEEP_ITEM_UNIT + r")?\s*(?:까지)?",
        cleaned_lower,
    )
    if m_range:
        lo_raw = _parse_signed_float(m_range.group(1))
        hi_raw = _parse_signed_float(m_range.group(3))
        fam1, mult1 = _classify_sweep_unit(m_range.group(2))
        fam2, mult2 = _classify_sweep_unit(m_range.group(4))
        families = {f for f in (fam1, fam2) if f is not None}
        if len(families) <= 1:
            unit_family = next(iter(families), None)
            span = (m_range.start(), m_range.end())
            var_key = _resolve_sweep_variable(lower, bounds, span, unit_family)
            if var_key is not None:
                scale = 60.0 if unit_family == "time_min" and var_key == "residence_time_s" else 1.0
                lo = lo_raw * ((mult1 if fam1 is not None else mult2) * scale)
                hi = hi_raw * ((mult2 if fam2 is not None else mult1) * scale)
                if not (math.isfinite(lo) and math.isfinite(hi)) or lo == hi:
                    raise ValueError("민감도 분석에는 서로 다른 유한한 시작값과 끝값이 필요합니다.")
                m_step = _SWEEP_STEP.search(lower)
                m_cnt = re.search(r"(\d+)\s*(?:단계|개|점)", lower)
                if m_step:
                    step_family, step_mult = _classify_sweep_unit(m_step.group(2))
                    if step_family and unit_family and step_family != unit_family:
                        raise ValueError("분석 범위와 간격의 단위가 일치하지 않습니다.")
                    step = _parse_signed_float(m_step.group(1)) * (step_mult if step_family else mult2 if fam2 else mult1) * scale
                    if not math.isfinite(step) or step <= 0:
                        raise ValueError("분석 간격은 양수여야 합니다.")
                    intervals = abs(hi - lo) / step
                    if not math.isfinite(intervals) or intervals > 6 + 1e-9:
                        raise ValueError(_SWEEP_COUNT_ERROR)
                    if not math.isclose(intervals, round(intervals), abs_tol=1e-9):
                        raise ValueError("시작값과 끝값의 차이를 나누어떨어지게 하는 간격을 입력해 주세요.")
                    cnt = round(intervals) + 1
                else:
                    cnt = int(m_cnt.group(1)) if m_cnt else 5
                if not 2 <= cnt <= 7:
                    raise ValueError(_SWEEP_COUNT_ERROR)
                vals = [lo, *(lo + (hi - lo) * i / (cnt - 1) for i in range(1, cnt - 1)), hi]
                return var_key, vals, span

    return None


def _extract_sweep_spec(prompt: str, schema: dict[str, Any]) -> tuple[str, list[float]] | None:
    """Parse variable name + 2..7 sweep values from a sensitivity/sweep prompt."""
    res = _extract_sweep_spec_with_span(prompt, schema)
    return (res[0], res[1]) if res is not None else None


def _is_question(text: str) -> bool:
    """Detect Korean/English interrogative or permission-seeking phrasing that must never mutate state."""
    return bool(re.search(
        r"[?？]|"
        r"어떻게|어떤|무엇|뭐가|왜\s|하면\s*(?:돼|되|될|어때)|해\s*본\s*적|"
        r"\b(?:what|why|how|when|whether|what\s+if)\b|"
        r"(?:해도|꺼도|켜도|써도|바꿔도|돌려도|불러와도|실행해도|등록해도|저장해도|학습해도|재학습해도)\s*(?:돼|되|될|괜찮)|"
        r"(?:되나요|될까요|할까요|인가요|건가요|가능한가요|가능할까요|가능해요|괜찮나요|괜찮을까요)|"
        r"(?:나요|까요|을까요|는지|할지|인지)\s*[.!?？]?$|"
        r"\b(?:can|could|may|should|would|is\s+it\s+ok(?:ay)?|do\s+you\s+think)\s+(?:i|we|you)\b",
        text,
    ))


def _skip_library_save(text: str) -> bool:
    """Detect explicit instructions not to persist simulation outputs to the internal data library."""
    return bool(re.search(
        r"(?:저장|기록|등록|보존|남기)(?:은|는|을|를)?\s*(?:(?:하)?지(?:는)?\s*(?:마|말|않)|해서는\s*안|하면\s*안|해선\s*안|말고|안\s*(?:해|함|하|할)|없이|제외|금지|불가)|"
        r"안\s*(?:저장|기록|등록)|"
        r"(?:라이브러리|db|기록)(?:에|에는)?\s*(?:저장|기록|남기)(?:지\s*(?:마|말|않)|하지\s*(?:마|말|않)|안)|"
        r"(?:저장|기록)\s*없[이은]|"
        r"\b(?:do\s+not|don['’]?t|never|no|without|skip)\s+(?:save|store|persist|record|log)\b|"
        r"\b(?:read[- ]?only|dry[- ]?run|no[- ]?save)\b",
        text,
    ))


def _read_only(text: str) -> bool:
    """A comparison or negated command must never opt a user into training or mutate settings."""
    return bool(re.search(
        r"(?:하지|켜지|끄지|쓰지|바꾸지|돌리지|넣지|지)\s*(?:마|말|않)|"
        r"(?:해서는|하면|해선|하셔선|되어선|돼선)\s*안\s*(?:돼|되|됩니다|됨)|"
        r"하지는\s*마|싶지\s*않|금지|없이|제외|안\s*(?:해|함|할|하|돼|되|됩니다|저장|등록|학습|켜|써|쓰)|"
        r"(?:저장|등록|기록|학습|추가)\s*(?:말고|하지|해서는\s*안|하면\s*안|해선\s*안|안|불가|제외|없이|금지)|"
        r"\b(?:no|not|never|without|don['’]?t|do\s+not|must\s+not|should\s+not|skip|avoid|read[- ]?only|dry[- ]?run)\b",
        text,
    ))


def _measurement_write_requested(text: str) -> bool:
    if _read_only(text) or _skip_library_save(text) or _is_question(text) or re.search(r"비교|차이|조회|보여|가능|방법|어떻게|\b(?:compare|difference|show|how)\b", text):
        return False
    return bool(re.search(
        r"(?:등록|저장|기록|추가)\s*(?:해|시켜|하고|후|및|부탁|요청|[.!]?$)|"
        r"(?:^|[,.;!]\s*|\band\s+)(?:please\s+)?(?:save|register|record|store|add|log)\b", text,
    ))


_CONDITION_PERCENT = re.compile(
    r"(?:불활성(?:\s*(?:성분|가스|기체))?(?:\s*(?:비율|함량|농도|분율|몰분율))?|아르곤|촉매량?|"
    r"inert(?:\s*(?:gas|mole|fraction|pct|content|level))?|catalyst)"
    r"\s*(?:을|를|이|가|은|는|[:=])?\s*[+\-−]?\d+(?:\.\d+)?\s*(?:wt|mol|mass|mole|질량|중량|몰)?\s*[%％]"
)


def _extract_observed_measurement(prompt: str, expected_unit: str) -> tuple[float, str]:
    """Pair the number with its own unit. Bare % uses the model's yield basis."""
    lower = _CONDITION_PERCENT.sub(" ", prompt.lower())
    marker = r"(?:실측|측정|실험|관측|observed|measured|measurement)\s*(?:수율|값|yield)?"
    amount = r"(?<![\d.,+\-−])([+\-−]?\s*\d+(?:\.\d+)?)\s*((?:[a-z]+|질량|중량|몰)?\s*[%％])"
    matches = re.findall(marker + r"\s*[:=]?\s*" + amount, lower)
    if not matches:
        matches = re.findall(amount + r"\s*(?:실측|측정|observed|measured)", lower)
    if len(matches) != 1 or len(re.findall(r"[%％]", lower)) != 1:
        raise ValueError("모델과 비교하거나 등록할 실측 수율을 단위와 함께 한 건만 입력하세요 (예: 실측 수율 23.1 wt%).")
    raw, unit = matches[0]
    unit = re.sub(r"\s+", "", unit).replace("％", "%")
    unit = {"질량%": "wt%", "중량%": "wt%", "mass%": "wt%", "몰%": "mol%", "mole%": "mol%"}.get(unit, unit)
    if unit not in ("%", expected_unit):
        raise ValueError(f"입력 단위({unit})와 모델의 수율 단위({expected_unit})가 다릅니다. 같은 기준으로 환산해 입력하세요.")
    val = _parse_signed_float(raw)
    if not 0 <= val <= 100:
        raise ValueError("실측 수율은 0~100 사이여야 합니다.")

    m_grp = re.search(r"(?:그룹|실험군|캠페인|group(?:_id)?)\s*[:=]?\s*([a-zA-Z0-9가-힣_\-]+)", prompt, re.IGNORECASE)
    if m_grp:
        raw_grp = m_grp.group(1)
        cleaned = re.sub(r"(?:으로|에서|로|에|은|는|이|가)$", "", raw_grp)
        group_id = cleaned if cleaned else raw_grp
    else:
        group_id = f"prompt_campaign_{date.today().isoformat()}"
    return val, group_id


def _resolve_active_model(
    spec_id: str,
    reactors: list[str],
    context: dict[str, Any] | None,
    library: Any,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Resolve recommendation and active workbench model when staying on the same product."""
    active = context if (isinstance(context, dict) and context.get("product_id") == spec_id) else {}
    req_rt = reactors[0] if reactors else active.get("reactor_type")
    pref = "equilibrium" if req_rt == "EQUILIBRIUM" else "auto"
    rec = recommend_model(spec_id, preference=pref, reactor_type=req_rt, library=library)
    active_mid = active.get("model_id")
    if active_mid and (not reactors or active.get("reactor_type") == req_rt):
        chosen = next((c for c in rec["candidates"] if c["model_id"] == active_mid), rec["recommended"])
    else:
        chosen = rec["recommended"]
    return rec, chosen


def _merge_context_inputs(
    context: dict[str, Any] | None,
    product_id: str,
    model_id: str,
    schema: dict[str, Any],
    extracted_params: dict[str, Any],
) -> tuple[dict[str, Any], Any]:
    """Carry over compatible active workbench parameters/composition for the same product & model."""
    defaults = schema.get("defaults") or {}
    bounds = schema.get("bounds") or {}
    active = context if (isinstance(context, dict) and context.get("product_id") == product_id) else {}
    same_model = not active.get("model_id") or active.get("model_id") == model_id
    carried: dict[str, Any] = {}
    raw_params = active.get("parameters") if same_model else None
    if isinstance(raw_params, dict):
        for k, v in raw_params.items():
            if k in defaults or k in bounds:
                carried[k] = v
    merged_params = {**defaults, **carried, **extracted_params}

    comp = None
    if schema.get("supports_composition"):
        raw_comp = active.get("composition") if same_model else None
        if isinstance(raw_comp, dict) and raw_comp:
            comp = dict(raw_comp)
        elif schema.get("default_composition"):
            comp = dict(schema["default_composition"])
    return merged_params, comp


def _select_design_spec_variable(
    lower: str,
    bounds: dict[str, Any],
    extracted_params: dict[str, Any],
) -> str | None:
    """Choose the manipulated variable for Design Spec while respecting fixed parameters."""
    var_candidates = [
        (r"온도|도여야|몇\s*도|(?<![a-z])cot(?![a-z])|(?<![a-z])temp(?:erature)?(?![a-z])", ("cot_c", "temperature_c", "outlet_temperature_c", "inlet_temperature_c")),
        (r"압력|(?<![a-z])bar(?![a-z])|기압|pressure", ("pressure_bar",)),
        (r"배치\s*시간|체류\s*시간|반응\s*시간|시간|몇\s*분|몇\s*초|\bmin(?:utes?)?\b|(?<![가-힣])초(?![가-힣])|\d\s*초(?![가-힣])", ("batch_time_min", "residence_time_min", "residence_time_s")),
        (r"ghsv|공간\s*속도", ("ghsv_per_h",)),
        (r"whsv", ("whsv_per_h",)),
        (r"불활성|아르곤|inert", ("inert_mole_pct",)),
        (r"스팀비|steam|s/c|sor", ("steam_ratio", "steam_to_carbon_ratio", "steam_to_eb_molar_ratio")),
        (r"물/eo|h2o/eo|수분비|물비", ("water_to_eo_ratio",)),
        (r"에탄올비|에탄올/초산|몰비", ("ethanol_to_acid_ratio", "water_to_eo_ratio", "h2_to_n2_ratio")),
        (r"촉매", ("catalyst_wt_pct", "catalyst_to_feed_ratio")),
        (r"유량|공급량|(?<![a-z])feed(?![a-z])", ("feed_rate_kg_h", "eo_feed_kg_h")),
    ]
    fix_re = re.compile(r"고정|유지|조건에서|fixed|hold|keep")
    query_re = re.compile(r"역산|찾|구해|구하|몇|얼마|필요|조절|바꿔|맞추|adjust|solve|find|need|required|what\s+should")

    fixed_keys = set(extracted_params.keys())
    scored: list[tuple[int, int, str]] = []
    for order_idx, (pat, keys) in enumerate(var_candidates):
        resolved_key = next((k for k in keys if k in bounds), None)
        if not resolved_key:
            continue
        matches = list(re.finditer(pat, lower))
        if not matches:
            continue
        queried = False
        explicitly_fixed = resolved_key in fixed_keys
        for m in matches:
            win_before = lower[max(0, m.start() - 18):m.start()]
            win_after = lower[m.end():min(len(lower), m.end() + 20)]
            if query_re.search(win_before) or query_re.search(win_after):
                queried = True
            if fix_re.search(win_after) or (fix_re.search(win_before) and not query_re.search(win_after)):
                explicitly_fixed = True
        # Priority tiers (higher is better):
        # 4: explicitly queried AND not fixed
        # 3: mentioned AND not fixed
        # 2: explicitly queried even if also mentioned as value
        # 1: mentioned fallback
        if queried and not explicitly_fixed:
            tier = 4
        elif not explicitly_fixed:
            tier = 3
        elif queried:
            tier = 2
        else:
            tier = 1
        scored.append((tier, -order_idx, resolved_key))

    if scored:
        scored.sort(reverse=True)
        return scored[0][2]

    for k in ("cot_c", "temperature_c", "outlet_temperature_c", "pressure_bar", "residence_time_min", "batch_time_min"):
        if k in bounds and k not in fixed_keys:
            return k
    for k in ("cot_c", "temperature_c", "outlet_temperature_c", "pressure_bar", "residence_time_min", "batch_time_min"):
        if k in bounds:
            return k
    return None


def execute_prompt(
    prompt: str,
    *,
    service,
    context: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Parse and execute a natural-language user command against the chemical yield platform."""
    if not isinstance(prompt, str) or not prompt.strip():
        raise ValueError("실행할 자연어 명령을 입력해 주세요.")

    text = prompt.strip()
    lower = text.lower()
    library = service.library
    actions: list[str] = []

    product_id, product_source = _extract_product(text, context)
    reactors = _extract_reactors(text)

    # ------------------------------------------------------------------
    # Intent 0: Compute Accelerator (GPU / CPU) Detection, Toggle & Benchmark
    # ------------------------------------------------------------------
    if re.search(r"gpu|그래픽\s*카드|연산\s*장치|가속기|cuda|rtx|cpu\s*모드|하드웨어\s*(?:감지|상태)", lower):
        from .compute_device import (
            resolve_active_backend,
            run_compute_benchmark,
            update_compute_settings,
        )

        if re.search(r"벤치마크|속도\s*(?:측정|비교|테스트)|benchmark", lower):
            bench = run_compute_benchmark(library)
            actions.append("run_compute_benchmark()")
            return {
                "intent": "compute_benchmark",
                "prompt": text,
                "understood": {"action": "연산장치 속도 벤치마크"},
                "actions_taken": actions,
                "reply_ko": bench["summary_ko"],
                "data": {"benchmark": bench, "compute": resolve_active_backend(library)},
                "ui_action": None,
            }
        gpu_query_only = _read_only(lower) or _is_question(lower) or bool(re.search(
            r"상태|현황|조회|보여|알려|확인|가능|어떻게|감지|\b(?:status|check|show|info|detect|available|list)\b",
            lower,
        ))
        if not gpu_query_only and re.search(r"cpu\s*(?:모드|만|전용|로)|gpu\s*(?:꺼|끄|비활성|해제|off)|\b(?:disable|turn\s+off)\b", lower):
            update_compute_settings(library, {"mode": "cpu", "gpu_enabled": False})
            st = resolve_active_backend(library)
            actions.append("update_compute_settings(mode=cpu, gpu_enabled=False)")
            return {
                "intent": "compute_settings",
                "prompt": text,
                "understood": {"gpu_enabled": False, "mode": "cpu"},
                "actions_taken": actions,
                "reply_ko": f"연산 모드를 CPU 전용으로 전환했습니다. 현재 활성 장치: {st['active_label']}.",
                "data": {"compute": st},
                "ui_action": None,
            }
        if not gpu_query_only and re.search(r"켜|활성화|활성\s*해|사용\s*해|활용\s*해|gpu\s*로\s*(?:전환|변경|바꿔)|\b(?:turn\s+on|enable|activate)\b", lower):
            update_compute_settings(library, {"mode": "auto", "gpu_enabled": True})
            st = resolve_active_backend(library, force_refresh=True)
            actions.append("update_compute_settings(mode=auto, gpu_enabled=True)")
            return {
                "intent": "compute_settings",
                "prompt": text,
                "understood": {"gpu_enabled": True, "mode": "auto"},
                "actions_taken": actions,
                "reply_ko": f"GPU 자동 가속을 켰습니다. 현재 활성 장치: {st['active_label']}\n▶ {st['status_note']}",
                "data": {"compute": st},
                "ui_action": None,
            }
        st = resolve_active_backend(library, force_refresh=True)
        actions.append("detect_compute_devices(force_refresh=True)")
        hw = st["hardware"]
        gpu_line = (
            ", ".join(f"{g['name']} ({g.get('vram_total_mb') or '?'} MB)" for g in hw["gpus"])
            if hw["gpus"] else "감지된 전용 GPU 없음"
        )
        return {
            "intent": "compute_status",
            "prompt": text,
            "understood": {"action": "연산장치(GPU/CPU) 자동 감지 및 상태 조회"},
            "actions_taken": actions,
            "reply_ko": (
                f"연산장치 감지 완료 — 현재 활성 장치: {st['active_label']}\n"
                f"▶ CPU: {hw['cpu']['name']} ({hw['cpu']['logical_cores']}스레드)\n"
                f"▶ GPU: {gpu_line}\n"
                f"▶ 안내: {st['status_note']}"
            ),
            "data": {"compute": st},
            "ui_action": None,
        }

    # Optional localhost GPU LLM hint assistant (strictly opt-in; never fabricates physics yields)
    if not product_id:
        from .compute_device import get_compute_settings, query_local_llm_for_prompt_hints
        llm_hints = query_local_llm_for_prompt_hints(text, get_compute_settings(library))
        if llm_hints and llm_hints.get("product_id"):
            try:
                spec_hint = resolve_product(str(llm_hints["product_id"]))
                product_id = spec_hint.id
                product_source = "local_gpu_llm"
                actions.append(f"local_gpu_llm_hint(product_id={product_id})")
                if not reactors and llm_hints.get("reactor_type"):
                    reactors = [str(llm_hints["reactor_type"]).upper()]
            except ValueError:
                pass

    # ------------------------------------------------------------------
    # Intent 1: Help / Product Catalog
    # ------------------------------------------------------------------
    if re.search(r"도움말|사용법|명령\s*예시|뭐\s*할\s*수|무슨\s*물질|지원\s*물질|지원\s*제품|help|list\s*products", lower) and not product_id:
        products = list_products(library=library)
        actions.append("list_products()")
        names = ", ".join(f"{p['name_ko']}({p['recommended_reactor']})" for p in products)
        return {
            "intent": "help",
            "prompt": text,
            "understood": {"action": "도움말 및 지원 제품 조회"},
            "actions_taken": actions,
            "reply_ko": (
                f"현재 지원 중인 화학 물질은 총 {len(products)}종입니다: {names}.\n"
                "자연어로 수율 예측, PFR/CSTR/BR 반응기 비교, 변수 민감도 스윕, 생산 환경 추천, 실측 데이터 등록 및 지속 재학습, 공개 문헌·라이브러리 조회를 바로 명령할 수 있습니다."
            ),
            "data": {"products": products, "examples": EXAMPLE_PROMPTS},
            "ui_action": None,
        }

    # ------------------------------------------------------------------
    # Intent 2: Record Measurement + Continual Self-Learning
    # ------------------------------------------------------------------
    has_meas_kw = bool(re.search(r"실측|측정\s*(?:수율|값|데이터)|실험값|관측값|데이터\s*(?:등록|추가|저장)|\b(?:observed|measured|measurement)\b", lower))
    if has_meas_kw:
        if re.search(r"<[^>]+>", text):
            raise ValueError(
                "예시 양식의 <실측값>·<실험군ID> 항목을 실제 측정 데이터와 실험군 ID로 바꾼 뒤 실행해 주세요."
            )
        if not product_id:
            raise ValueError("실측 데이터를 등록할 화학 물질을 함께 말씀해 주세요 (예: '초산에틸 BR 75도 60분 실측 수율 <실측값>% 그룹 <실험군ID>로 등록하고 재학습해줘').")
        spec = resolve_product(product_id)
        write_requested = product_source != "local_gpu_llm" and _measurement_write_requested(lower)
        if write_requested and (
            (context or {}).get("train_unit_count", 1) != 1
            or re.search(
                r"병렬|직렬|다중\s*반응기|(?:[2-9]|\d{2,})\s*기(?!압)|"
                r"\b(?:parallel|series|multi[- ]?(?:reactor|unit)|\d+\s*reactors)\b", lower,
            )
        ):
            raise ValueError("다중 반응기 운전 실측은 단일 반응기 학습 자료로 등록할 수 없습니다. 1기 모드에서 등록하세요.")
        rec, chosen = _resolve_active_model(spec.id, reactors, context, library)
        actions.append(f"recommend_model({spec.id}, reactor_type={chosen['reactor_type']})")
        model = get_model(chosen["model_id"])
        target = measurement_target(spec.id, chosen["model_id"])
        obs_val, group_id = _extract_observed_measurement(text, target.unit)
        schema = chosen["schema"]
        extracted_params = _extract_parameters_for_schema(text, schema)
        merged_params, comp = _merge_context_inputs(context, spec.id, chosen["model_id"], schema, extracted_params)
        baseline = model.predict(merged_params, comp, product_id=spec.id)
        pm = baseline["primary_metric"]
        primary_key, primary_unit = pm["key"], pm["unit"]
        if (primary_key, primary_unit) != (target.key, target.unit):
            raise ValueError("실측 대상과 예측 지표가 일치하지 않습니다.")
        if not write_requested:
            delta = obs_val - pm["value"]
            return {
                "intent": "compare_measurement",
                "prompt": text,
                "understood": {"product_id": spec.id, "model_id": chosen["model_id"],
                               "parameters": baseline["parameters"], "unit": primary_unit},
                "actions_taken": [*actions, f"predict({chosen['model_id']})"],
                "reply_ko": (
                    f"[{spec.name_ko} · {chosen['short_name']}] 실측 {obs_val:g} {primary_unit}, "
                    f"물리 예측 {pm['value']:.2f} {primary_unit}, 차이(실측 − 예측) {delta:+.2f}%p. "
                    "저장하거나 학습하지 않았습니다."
                ),
                "data": {"observed_value": obs_val, "physics_baseline_value": pm["value"],
                         "difference_pct_points": delta, "unit": primary_unit},
                "ui_action": None,
            }

        row = {
            "product_id": spec.id,
            "model_id": chosen["model_id"],
            "parameters": merged_params,
            "composition": (baseline.get("composition") or {}) if schema.get("supports_composition") else {},
            "observed_yields": {primary_key: obs_val},
            "group_id": group_id,
            "source": f"prompt_user_measurement ({text[:80]})",
            "observed_date": date.today().isoformat(),
            "yield_basis": target.basis,
            "rights_confirmed": True,
            "use_for_training": True,
            "label": f"{spec.name_ko} · {chosen['short_name']} 프롬프트 실측 ({obs_val:.2f} {primary_unit})",
        }
        imp = library.import_process_measurements([row])
        actions.append(f"import_process_measurements({spec.id}, {chosen['model_id']}, {primary_key}={obs_val})")
        auto_train = bool(service.status()["settings"]["auto_train"])
        if auto_train:
            train_report = train_continual_model(library, spec.id, chosen["model_id"])
            actions.append(f"train_continual_model({spec.id}, {chosen['model_id']})")
            intent_name = "record_measurement_and_train"
            learn_line = f"▶ 지속 자체 학습 결과: {train_report['message']}"
        else:
            train_report = None
            intent_name = "record_measurement"
            learn_line = "▶ 자동 지속 학습 설정이 꺼져 있어 실측 데이터만 저장하고 재학습은 실행하지 않았습니다."

        return {
            "intent": intent_name,
            "prompt": text,
            "understood": {
                "product_id": spec.id,
                "model_id": chosen["model_id"],
                "reactor_type": chosen["reactor_type"],
                "parameters": extracted_params or "기본 조건",
                "observed_yield": {primary_key: obs_val, "unit": primary_unit},
                "group_id": group_id,
                "auto_train_enabled": auto_train,
            },
            "actions_taken": actions,
            "reply_ko": (
                f"[{spec.name_ko} · {chosen['short_name']} ({chosen['reactor_type']})] 실측 데이터 "
                f"{obs_val:.2f} {primary_unit} (그룹: {group_id})를 내부 라이브러리에 등록했습니다 "
                f"(신규 {imp['inserted']}건, 중복 {imp['duplicates']}건).\n"
                f"{learn_line}"
            ),
            "data": {
                "import_result": imp,
                "learning_report": train_report,
                "auto_train_enabled": auto_train,
                "physics_baseline_value": baseline["primary_metric"]["value"],
            },
            "ui_action": {"type": "open_workbench", "product_id": spec.id, "reactor_type": chosen["reactor_type"], "model_id": chosen["model_id"]},
        }

    # ------------------------------------------------------------------
    # Intent 2.5: Verified Peer-Reviewed Literature Import/Train & Accuracy Report
    # ------------------------------------------------------------------
    import_literature = re.search(
        r"(?:논문|문헌).*(?:불러|적재|가져|임포트|import).*(?:학습|훈련|train)|"
        r"(?:공개\s*논문|검증된\s*논문).*(?:학습|훈련)(?:해|시작|실행)|"
        r"\b(?:load|import)\b.*\bliterature\b.*\b(?:train|retrain)\b", lower,
    )
    if import_literature:
        if _read_only(lower) or _is_question(lower) or re.search(r"상태|현황|방법|\b(?:how|status)\b", lower):
            scoped_pid = product_id if product_source == "prompt" else None
            st = continual_learning_status(library, product_id=scoped_pid)
            actions.append(f"continual_learning_status(product_id={scoped_pid or 'all'})")
            return {
                "intent": "literature_guidance",
                "prompt": text,
                "understood": {"product_id": scoped_pid or "all", "action": "공개 논문 데이터 학습 안내 (읽기 전용)"},
                "actions_taken": actions,
                "reply_ko": (
                    "질문이나 읽기 전용 요청에서는 공개 논문 데이터를 자동으로 적재하거나 학습하지 않습니다. "
                    f"현재 누적 실측은 {st['total_process_measurements']}건, 활성 보정 모델은 {st['active_calibrated_models_count']}개입니다.\n"
                    "실제 적재 및 학습을 원하시면 '공개 논문 데이터 불러와서 학습해줘'처럼 명시적으로 명령해 주세요."
                ),
                "data": {"status": st},
                "ui_action": None,
            }
        from .literature_training import import_and_train_literature_dataset
        product_id = product_id if product_source == "prompt" else None
        res = import_and_train_literature_dataset(library, product_id=product_id)
        actions.append(f"import_and_train_literature_dataset(product_id={product_id or 'all'})")
        lines = []
        for r in res.get("results") or []:
            v = r.get("validation") or {}
            if r.get("decision") in ("promote", "already_current") and v:
                lines.append(
                    f"- [승인 v{r.get('active_version')}] {r['product_id']} ({r['model_id']}): "
                    f"MAE {v.get('baseline_mae')} → {v.get('candidate_mae')} ({v.get('relative_improvement_pct'):+.1f}%)"
                )
            elif r.get("active_model_id") is not None and v:
                lines.append(
                    f"- [기존 보정 유지 v{r.get('active_version')}] {r['product_id']} ({r['model_id']}): "
                    f"기존 활성 보정 모델 유지 (신규 후보 LOGO-CV MAE {v.get('candidate_mae')})"
                )
            elif v:
                lines.append(
                    f"- [물리기준 유지] {r['product_id']} ({r['model_id']}): "
                    f"물리 MAE {v.get('baseline_mae')} (LOGO-CV {v.get('candidate_mae')})"
                )
        return {
            "intent": "import_literature_and_train",
            "prompt": text,
            "understood": {"product_id": product_id or "all", "action": "검증된 공개 논문 데이터 적재 및 지속 학습"},
            "actions_taken": actions,
            "reply_ko": res["message"] + ("\n" + "\n".join(lines) if lines else ""),
            "data": res,
            "ui_action": None,
        }

    if re.search(r"정확도\s*(?:테스트|검증|평가|결과|리포트)|논문\s*(?:검증|정확도|평가)\s*결과|accuracy\s*(?:test|report)", lower):
        from .literature_training import load_literature_accuracy_report
        rep = load_literature_accuracy_report(recompute_if_missing=True)
        actions.append("load_literature_accuracy_report()")
        s = rep.get("summary") or {}
        lines = []
        for ev in rep.get("evaluations") or []:
            if product_id and ev.get("product_id") != product_id:
                continue
            status_tag = "승인(보정 적용)" if ev.get("promoted") else "물리기준 유지"
            in_cnt = ev.get("cv_in_domain_samples")
            tot_cnt = ev.get("cv_total_samples")
            in_grp = ev.get("cv_in_domain_groups")
            cov_str = (
                f", 도메인 내 {in_cnt}/{tot_cnt}건·{in_grp}/{ev['independent_groups']}군"
                if in_cnt is not None and tot_cnt is not None and in_grp is not None
                else ""
            )
            lines.append(
                f"- [{status_tag}] {ev['product_name_ko']} ({ev['model_short_name']}): "
                f"물리 MAE {ev['baseline_mae']:.2f} → 보정 LOGO-CV MAE {ev['calibrated_logo_cv_mae']:.2f} {ev['unit']} "
                f"({ev['relative_improvement_pct']:+.1f}%, {ev['distinct_conditions']}조건/{ev['independent_groups']}실험군{cov_str})"
            )
        return {
            "intent": "literature_accuracy_report",
            "prompt": text,
            "understood": {"product_id": product_id or "all", "action": "공개 논문 LOGO-CV 정확도 테스트 결과 조회"},
            "actions_taken": actions,
            "reply_ko": (
                f"검증된 공개 논문 실측 데이터 {s.get('total_experimental_rows', 0)}건({s.get('unique_literature_sources', 0)}편) 기준 "
                f"실험군별 교차검증(LOGO-CV) 정확도 테스트 결과입니다 "
                f"(승인 {s.get('promoted_model_pairs', 0)}개 / 물리기준 유지 {s.get('kept_physics_baseline_pairs', 0)}개):\n"
                + ("\n".join(lines) if lines else "해당 물질에 대한 논문 정확도 평가 결과가 없습니다.")
            ),
            "data": {"report": rep},
            "ui_action": None,
        }

    # ------------------------------------------------------------------
    # Intent 3: Continual Self-Learning Status / Manual Retrain
    # ------------------------------------------------------------------
    if re.search(r"재학습|지속\s*학습|자체\s*학습|학습\s*실행|학습\s*상태|보정\s*모델|retrain|continual\s*learn", lower):
        if (
            not _read_only(lower)
            and not _is_question(lower)
            and re.search(r"실행|돌려|해줘|시작|업데이트|갱신|retrain|train", lower)
            and not re.search(r"상태|현황|알려|보여|status", lower)
        ):
            if product_id:
                spec = resolve_product(product_id)
                req_rt = reactors[0] if reactors else None
                rec = recommend_model(spec.id, reactor_type=req_rt, library=library)
                mid = rec["recommended"]["model_id"]
                rep = train_continual_model(library, spec.id, mid)
                actions.append(f"train_continual_model({spec.id}, {mid})")
                return {
                    "intent": "train_learning",
                    "prompt": text,
                    "understood": {"product_id": spec.id, "model_id": mid},
                    "actions_taken": actions,
                    "reply_ko": f"[{spec.name_ko} · {rec['recommended']['short_name']}] 지속 자체 학습을 실행했습니다.\n▶ {rep['message']}",
                    "data": {"learning_report": rep, "status": continual_learning_status(library)},
                    "ui_action": None,
                }
            res = train_all_continual_models(library)
            actions.append("train_all_continual_models()")
            return {
                "intent": "train_learning",
                "prompt": text,
                "understood": {"scope": "all_models"},
                "actions_taken": actions,
                "reply_ko": (
                    f"내부 라이브러리에 축적된 전체 다물질 실측 데이터를 대상으로 지속 학습을 실행했습니다 "
                    f"(검사 모델 {res['updated_pairs']}개, 신규 승인 {res['promoted_count']}개, "
                    f"현재 활성 보정 모델 {res['summary']['active_calibrated_models_count']}개)."
                ),
                "data": res,
                "ui_action": None,
            }
        else:
            st = continual_learning_status(library, product_id=product_id)
            actions.append(f"continual_learning_status(product_id={product_id or 'all'})")
            return {
                "intent": "learning_status",
                "prompt": text,
                "understood": {"product_id": product_id or "all"},
                "actions_taken": actions,
                "reply_ko": (
                    f"현재 다물질 지속 학습 현황: 누적 실측 {st['total_process_measurements']}건, "
                    f"승인·활성 보정 모델 {st['active_calibrated_models_count']}개, "
                    f"자동 지속 학습 {'ON' if st['auto_continual_learning'] else 'OFF'} "
                    f"(최소 승인 요건: 독립 조건 {st['minimum_data']['distinct_conditions']}건 · 독립 실험군 {st['minimum_data']['independent_groups']}개)."
                ),
                "data": {"status": st},
                "ui_action": None,
            }

    # ------------------------------------------------------------------
    # Intent 4: Public Benchmarks Query
    # ------------------------------------------------------------------
    if re.search(r"문헌|벤치마크|논문|benchmark|reference|literature", lower):
        req_rt = reactors[0] if reactors else None
        rows = list_benchmarks(product_id=product_id, reactor_type=req_rt)
        actions.append(f"list_benchmarks(product_id={product_id or 'all'}, reactor_type={req_rt or 'all'})")
        lines = [
            f"- [{b['reactor_type']}] {b['title']}: {b['observed']['primary_label']} {b['observed']['primary_value']} {b['observed']['unit']} ({b['citation']})"
            for b in rows[:6]
        ]
        return {
            "intent": "benchmarks",
            "prompt": text,
            "understood": {"product_id": product_id or "all", "reactor_type": req_rt or "all"},
            "actions_taken": actions,
            "reply_ko": f"공개 문헌 벤치마크 {len(rows)}건을 조회했습니다:\n" + ("\n".join(lines) if lines else "조건에 맞는 공개 문헌이 없습니다."),
            "data": {"benchmarks": rows, "count": len(rows)},
            "ui_action": None,
        }

    # ------------------------------------------------------------------
    # Intent 5: Internal Library Query
    # ------------------------------------------------------------------
    if re.search(r"라이브러리|저장\s*현황|최근\s*기록|계산\s*이력|library", lower) and not _skip_library_save(lower):
        summary = library.summary()
        recent = library.list_records(limit=8, product_id=product_id)
        actions.append(f"library.summary() + list_records(product_id={product_id or 'all'})")
        c = summary["counts"]
        return {
            "intent": "library_query",
            "prompt": text,
            "understood": {"product_id": product_id or "all"},
            "actions_taken": actions,
            "reply_ko": (
                f"내부 데이터 라이브러리 현황: 총 {summary['total']}건 "
                f"(공정 계산 {c['simulation']}건 · 실측 {c['measured']}건 · 검산 {c['verification']}건 · 공개관측 {c['external_observation']}건). "
                f"최근 조회 기록 {len(recent)}건을 아래에 표시합니다."
            ),
            "data": {"summary": summary, "recent_records": recent},
            "ui_action": None,
        }

    # For all physics/engineering intents below, a product must be resolved
    if not product_id:
        raise ValueError(
            "명령에서 예측 대상 화학 물질을 찾지 못했습니다. 물질명이나 화학식을 함께 입력해 주세요 "
            "(예: '암모니아 200bar 450도 예측해줘', 'MEG PFR이랑 CSTR 비교해줘', '초산에틸 어떤 반응기가 좋아?')."
        )

    spec = resolve_product(product_id)

    # ------------------------------------------------------------------
    # Intent 6: Recommend Production Environment (Step 2)
    # ------------------------------------------------------------------
    if re.search(r"어떤\s*(?:반응기|환경|공정)|생산\s*환경|환경\s*추천|반응기\s*추천|뭐가\s*좋아|추천해줘|\b(?:best|which|recommend(?:ed)?)\s+(?:a\s+)?reactor\b", lower) and len(reactors) < 2:
        env_data = get_production_environments(spec.id, library=library)
        actions.append(f"get_production_environments({spec.id})")
        return {
            "intent": "recommend_environment",
            "prompt": text,
            "understood": {"product_id": spec.id, "product_source": product_source},
            "actions_taken": actions,
            "reply_ko": env_data["recommendation_summary"],
            "data": {"environments": env_data},
            "ui_action": {"type": "open_environment", "product_id": spec.id},
        }

    # ------------------------------------------------------------------
    # Intent 6a: Recycle + Purge Loop Tear-Stream Solver
    # ------------------------------------------------------------------
    if re.search(r"재순환|퍼지|리사이클|recycle|purge", lower):
        from .aspen_tools import solve_recycle_loop

        rec, chosen = _resolve_active_model(spec.id, reactors, context, library)
        schema = chosen["schema"]
        extracted_params = _extract_parameters_for_schema(text, schema)
        merged_params, comp = _merge_context_inputs(context, spec.id, chosen["model_id"], schema, extracted_params)

        pct_value = r"\s*[을를이가은는:=]?\s*([+\-−]?\s*\d+(?:\.\d+)?)\s*%?"
        m_purge = re.search(r"(?:퍼지|purge)\s*(?:율|비율|fraction)?" + pct_value, lower)
        m_sep = re.search(r"(?:분리\s*효율|회수율|sep(?:aration)?(?:\s*efficiency)?)" + pct_value, lower)
        purge_pct = _parse_signed_float(m_purge.group(1)) if m_purge else 5.0
        sep_pct = _parse_signed_float(m_sep.group(1)) if m_sep else 98.0

        loop_res = solve_recycle_loop(
            service=service,
            product_id=spec.id,
            model_id=chosen["model_id"],
            parameters=merged_params,
            composition=comp,
            separation_efficiency_pct=sep_pct,
            purge_fraction_pct=purge_pct,
        )
        actions.append(f"solve_recycle_loop({chosen['model_id']}, sep={sep_pct}%, purge={purge_pct}%)")
        inert_line = (
            f"\n▶ 불활성 누적({loop_res['inert_species']}): 신선 원료 대비 {loop_res['inert_buildup_factor']:.2f}배"
            if loop_res.get("inert_buildup_factor") is not None else ""
        )
        ui_action: dict[str, Any] = {
            "type": "open_workbench",
            "product_id": spec.id,
            "reactor_type": chosen["reactor_type"],
            "model_id": chosen["model_id"],
            "parameters": merged_params,
            "scroll_target": "#recycle-loop",
        }
        if comp is not None:
            ui_action["composition"] = comp
        return {
            "intent": "recycle_loop",
            "prompt": text,
            "understood": {
                "product_id": spec.id,
                "model_id": chosen["model_id"],
                "reactor_type": chosen["reactor_type"],
                "purge_fraction_pct": purge_pct,
                "separation_efficiency_pct": sep_pct,
            },
            "actions_taken": actions,
            "reply_ko": f"[{spec.name_ko} · {chosen['short_name']}] {loop_res['summary_ko']}{inert_line}",
            "data": {"recycle_loop": loop_res},
            "ui_action": ui_action,
        }

    # ------------------------------------------------------------------
    # Intent 6b: Design Spec / ADJUST (Goal-Seek Reverse Solver)
    # ------------------------------------------------------------------
    if re.search(r"만들려면|달성|맞추|역산|몇\s*도여야|압력.*찾|(?:체류|반응|배치)\s*시간.*찾|목표\s*(?:수율|전환율)|design\s*spec|adjust", lower):
        from .aspen_tools import solve_design_spec

        target_num_unit = r"([+\-−]?\d+(?:\.\d+)?)\s*((?:wt|mol|mass|mole|질량|중량|몰)?\s*[%％])"
        m_target = (
            re.search(
                r"(?:목표\s*(?:수율|전환율|치|값)?|수율|전환율|yield|conversion|target)\s*(?:을|를|이|가|은|는|[:=])?\s*"
                + target_num_unit,
                lower,
            )
            or re.search(target_num_unit + r"\s*(?:로|으로|까지)?\s*(?:만들|달성|맞추|목표)", lower)
        )
        if not m_target:
            masked_pct_scan = _CONDITION_PERCENT.sub(" ", lower)
            all_pcts = list(re.finditer(target_num_unit, masked_pct_scan))
            m_target = all_pcts[-1] if all_pcts else None
        if m_target:
            target_val = _parse_signed_float(m_target.group(1))
            if not 0.0 <= target_val <= 100.0:
                raise ValueError(f"목표 수율/전환율은 0~100% 범위여야 합니다 (입력값: {target_val:g}%).")
            raw_unit = re.sub(r"\s+", "", m_target.group(2)).replace("％", "%")
            norm_unit = {
                "질량%": "wt%",
                "중량%": "wt%",
                "mass%": "wt%",
                "몰%": "mol%",
                "mole%": "mol%",
            }.get(raw_unit, raw_unit)

            rec, chosen = _resolve_active_model(spec.id, reactors, context, library)
            schema = chosen["schema"]
            bounds = schema.get("bounds") or {}
            extracted_params = _extract_parameters_for_schema(text, schema)
            merged_params, comp = _merge_context_inputs(context, spec.id, chosen["model_id"], schema, extracted_params)

            is_conversion = bool(re.search(r"전환율|conversion", lower))
            target_metric = None
            if is_conversion:
                if norm_unit not in ("%", "mol%"):
                    raise ValueError(
                        f"목표 전환율 단위({norm_unit})가 호환되지 않습니다. 전환율은 % (또는 mol%) 기준으로 입력해 주세요."
                    )
                sample_res = get_model(chosen["model_id"]).predict(merged_params, comp, product_id=spec.id)
                conv_key = next((k for k in sample_res.get("metrics", {}) if "conversion" in k), None)
                target_metric = conv_key
            else:
                expected_unit = measurement_target(spec.id, chosen["model_id"]).unit
                if norm_unit not in ("%", expected_unit):
                    raise ValueError(
                        f"목표 수율 단위({norm_unit})가 '{chosen['short_name']}' 모델의 수율 단위({expected_unit})와 다릅니다. "
                        f"{expected_unit} 기준으로 환산해 다시 입력해 주세요."
                    )

            manip_var = _select_design_spec_variable(lower, bounds, extracted_params)
            if manip_var is not None:
                ds_res = solve_design_spec(
                    service=service,
                    product_id=spec.id,
                    model_id=chosen["model_id"],
                    parameters=merged_params,
                    composition=comp,
                    target_metric=target_metric,
                    target_value=target_val,
                    manipulated_variable=manip_var,
                )
                actions.append(f"solve_design_spec({chosen['model_id']}, {manip_var} -> {target_val:g})")
                sol_params = ds_res["prediction"]["parameters"] if ds_res.get("prediction") else merged_params
                ui_action_ds: dict[str, Any] = {
                    "type": "open_workbench",
                    "product_id": spec.id,
                    "reactor_type": chosen["reactor_type"],
                    "model_id": chosen["model_id"],
                    "parameters": sol_params,
                    "scroll_target": "#design-spec",
                }
                if comp is not None:
                    ui_action_ds["composition"] = comp
                return {
                    "intent": "design_spec",
                    "prompt": text,
                    "understood": {
                        "product_id": spec.id,
                        "model_id": chosen["model_id"],
                        "reactor_type": chosen["reactor_type"],
                        "target_value": target_val,
                        "target_unit": norm_unit,
                        "manipulated_variable": manip_var,
                        "fixed_parameters": extracted_params,
                    },
                    "actions_taken": actions,
                    "reply_ko": f"[{spec.name_ko} · {chosen['short_name']}] {ds_res['summary_ko']}",
                    "data": {"design_spec": ds_res},
                    "ui_action": ui_action_ds,
                }

    skip_save = _skip_library_save(lower)

    # ------------------------------------------------------------------
    # Intent 7: Compare Multiple Reactors (e.g., "MEG PFR이랑 CSTR 비교해줘")
    # ------------------------------------------------------------------
    wants_reactor_compare = (
        len(reactors) >= 2
        or bool(re.search(r"반응기(?:별|간)\s*비교|pfr\s*(?:vs|대|이랑|와)\s*cstr|cstr\s*(?:vs|대|이랑|와)\s*br", lower))
    )
    if wants_reactor_compare:
        env_data = get_production_environments(spec.id, library=library)
        available = [e["reactor_type"] for e in env_data["environments"]]
        target_rts = [rt for rt in reactors if rt in available]
        if len(target_rts) < 2:
            target_rts = available[:3]
        if len(target_rts) < 2:
            raise ValueError(f"'{spec.name_ko}'은(는) 현재 단일 생산 환경({', '.join(available)})만 지원합니다.")

        comparisons = []
        for rt in target_rts:
            rec = recommend_model(spec.id, reactor_type=rt, library=library)
            chosen = rec["recommended"]
            model = get_model(chosen["model_id"])
            extracted = _extract_parameters_for_schema(text, chosen["schema"])
            params = {**chosen["schema"]["defaults"], **extracted}
            res = model.predict(params, None, product_id=spec.id)
            res["benchmark_comparison"] = evaluate_against_benchmarks(res)
            res["learned_estimate"] = platform_estimate(service, res)
            if skip_save:
                saved_id = None
            else:
                saved = library.save_process_simulation(
                    res, label=f"{spec.name_ko} · {model.short_name} (프롬프트 비교)", source="prompt_reactor_comparison"
                )
                saved_id = saved["id"]
            res["library_record_id"] = saved_id
            actions.append(f"predict({chosen['model_id']}, rt={rt})")
            comparisons.append({
                "reactor_type": rt,
                "model_id": chosen["model_id"],
                "model_name": chosen["short_name"],
                "primary_metric": res["primary_metric"],
                "kpis": res["kpis"],
                "mass_balance_error_pct": res["balance"]["mass_balance_error_pct"],
                "benchmark_nearest": res["benchmark_comparison"].get("nearest"),
                "learned_estimate": res["learned_estimate"],
                "library_record_id": saved_id,
            })

        summary_bits = [
            f"{c['reactor_type']}({c['model_name']}): {c['primary_metric']['value']:.2f} {c['primary_metric']['unit']}"
            for c in comparisons
        ]
        best_cmp = max(comparisons, key=lambda c: c["primary_metric"]["value"])
        save_note = (
            "반응기별 비교 계산을 완료했습니다 (요청에 따라 라이브러리에 저장하지 않음)."
            if skip_save
            else "반응기별 비교 계산을 완료하고 내부 라이브러리에 저장했습니다."
        )
        return {
            "intent": "compare_reactors",
            "prompt": text,
            "understood": {"product_id": spec.id, "reactors": target_rts, "saved_to_library": not skip_save},
            "actions_taken": actions,
            "reply_ko": (
                f"[{spec.name_ko} ({spec.formula})] {save_note}\n"
                f"▶ 결과: {'  |  '.join(summary_bits)}\n"
                f"▶ 동일/표준 조건 기준 가장 높은 주 수율은 {best_cmp['reactor_type']} ({best_cmp['primary_metric']['value']:.2f} {best_cmp['primary_metric']['unit']})입니다."
            ),
            "data": {"product": env_data["product"], "comparisons": comparisons},
            "ui_action": {"type": "open_environment", "product_id": spec.id},
        }

    # ------------------------------------------------------------------
    # Intent 8: Sensitivity Sweep (e.g., "암모니아 압력 100, 150, 200 bar 비교해줘")
    # ------------------------------------------------------------------
    rec, chosen = _resolve_active_model(spec.id, reactors, context, library)
    schema = chosen["schema"]
    wants_sweep = bool(re.search(r"비교|민감도|스윕|sweep|compare|바꿔|변화|간격|단계|~|～|에서.*까지", lower))
    sweep_spec = _extract_sweep_spec_with_span(text, schema) if wants_sweep else None
    if sweep_spec:
        var_key, vals, sweep_span = sweep_spec
        low, high = schema["bounds"][var_key]["min"], schema["bounds"][var_key]["max"]
        for v in vals:
            if not math.isfinite(v) or not low <= v <= high:
                raise ValueError(f"{var_key} 허용 범위({low:g}~{high:g})를 벗어난 스윕 값이 있습니다: {v}")
        model = get_model(chosen["model_id"])
        masked_text = text[:sweep_span[0]] + (" " * (sweep_span[1] - sweep_span[0])) + text[sweep_span[1]:]
        masked_text = _SWEEP_STEP.sub(" ", masked_text.lower())
        base_params, comp = _merge_context_inputs(
            context, spec.id, chosen["model_id"], schema, _extract_parameters_for_schema(masked_text, schema)
        )
        # Validate the entire sweep, including cross-field constraints, before
        # persisting any individual simulation.
        predictions = [model.predict({**base_params, var_key: v}, comp, product_id=spec.id) for v in vals]
        rows = []
        for v, res in zip(vals, predictions):
            if skip_save:
                saved_id = None
            else:
                saved = library.save_process_simulation(
                    res, label=f"{spec.name_ko} · {model.short_name} ({var_key}={v:g})", source="prompt_sweep"
                )
                saved_id = saved["id"]
            rows.append({
                "value": v,
                "status": "completed",
                "primary_metric": res["primary_metric"],
                "metrics": res["metrics"],
                "library_record_id": saved_id,
            })
        actions.append(f"sweep({chosen['model_id']}, {var_key}={vals})")
        best_pt = max(rows, key=lambda r: r["primary_metric"]["value"])
        pts_str = ", ".join(f"{r['value']:g}→{r['primary_metric']['value']:.2f}" for r in rows)
        sweep_save_note = (
            f"민감도 분석({len(rows)}점)을 완료했습니다 (요청에 따라 라이브러리에 저장하지 않음)."
            if skip_save
            else f"민감도 분석({len(rows)}점)을 완료하고 모두 라이브러리에 저장했습니다."
        )
        return {
            "intent": "sweep",
            "prompt": text,
            "understood": {
                "product_id": spec.id,
                "model_id": chosen["model_id"],
                "reactor_type": chosen["reactor_type"],
                "variable": var_key,
                "values": vals,
                "saved_to_library": not skip_save,
            },
            "actions_taken": actions,
            "reply_ko": (
                f"[{spec.name_ko} · {chosen['short_name']} ({chosen['reactor_type']})] `{var_key}` {sweep_save_note}\n"
                f"▶ 추이 ({rows[0]['primary_metric']['unit']}): {pts_str}\n"
                f"▶ 최고 수율 조건: {var_key}={best_pt['value']:g} ({best_pt['primary_metric']['value']:.2f} {best_pt['primary_metric']['unit']})"
            ),
            "data": {
                "product_id": spec.id,
                "model_id": chosen["model_id"],
                "reactor_type": chosen["reactor_type"],
                "variable": var_key,
                "results": rows,
            },
            "ui_action": {"type": "open_workbench", "product_id": spec.id, "reactor_type": chosen["reactor_type"], "model_id": chosen["model_id"]},
        }

    # ------------------------------------------------------------------
    # Intent 9: Default -> Predict with Optimal Model for (Product, Reactor, Params)
    # ------------------------------------------------------------------
    model = get_model(chosen["model_id"])
    extracted_params = _extract_parameters_for_schema(text, schema)
    merged_params, comp = _merge_context_inputs(context, spec.id, chosen["model_id"], schema, extracted_params)
    result = model.predict(merged_params, comp, product_id=spec.id)
    result["benchmark_comparison"] = evaluate_against_benchmarks(result)
    result["learned_estimate"] = platform_estimate(service, result)
    from .aspen_tools import enrich_hmb_and_utilities
    result["hmb_analysis"] = enrich_hmb_and_utilities(result)
    actions.extend([
        f"recommend_model({spec.id}, reactor_type={chosen['reactor_type']})",
        f"predict({chosen['model_id']})",
        "evaluate_against_benchmarks()",
    ])
    if skip_save:
        result["library_record_id"] = None
    else:
        saved = library.save_process_simulation(
            result, label=f"{spec.name_ko} · {model.short_name} (프롬프트 실행)", source="prompt_prediction"
        )
        result["library_record_id"] = saved["id"]
        actions.append("save_process_simulation()")

    pm = result["primary_metric"]
    bc = result["benchmark_comparison"]
    le = result["learned_estimate"]
    cal_line = ""
    if le.get("status") == "applied" and le.get("estimated_yields"):
        cal_line = f"\n▶ 나프타 실측 보정 추정: {le['estimated_yields'][pm['key']]:.2f} {pm['unit']}"
    elif le.get("status") == "applied":
        cal_line = (
            f"\n▶ 지속 학습 보정 추정(v{le['version']}): {le['calibrated_value']:.2f} {le['unit']} "
            f"(물리 대비 잔차 보정 {le['residual_correction']:+.2f}, LOGO-CV MAE {le['validation']['candidate_mae']:.3f})"
        )
    bench_line = f"\n▶ 공개 문헌 대조: {bc['guidance']}" if bc.get("available") else ""

    ui_action_pred: dict[str, Any] = {
        "type": "open_workbench",
        "product_id": spec.id,
        "reactor_type": chosen["reactor_type"],
        "model_id": chosen["model_id"],
        "parameters": merged_params,
    }
    if comp is not None:
        ui_action_pred["composition"] = comp

    save_status_str = "요청에 따라 라이브러리 미저장" if skip_save else "라이브러리 저장 완료"
    return {
        "intent": "predict",
        "prompt": text,
        "understood": {
            "product_id": spec.id,
            "product_source": product_source,
            "reactor_type": chosen["reactor_type"],
            "model_id": chosen["model_id"],
            "extracted_parameters": extracted_params,
            "saved_to_library": not skip_save,
        },
        "actions_taken": actions,
        "reply_ko": (
            f"[{spec.name_ko} ({spec.formula}) · {chosen['short_name']} ({chosen['reactor_type']})] 예측을 완료했습니다.\n"
            f"★ {pm['label']}: {pm['value']:.2f} {pm['unit']} (질량수지 오차 {result['balance']['mass_balance_error_pct']:.2e}%, {save_status_str})"
            f"{cal_line}{bench_line}"
        ),
        "data": {"prediction": result, "recommendation": rec},
        "ui_action": ui_action_pred,
    }
