"""Chemical product catalog, production-environment recommender, and optimal model selector.

Implements the 3-step guided workflow:
  Step 1: Select a chemical product (10 products, natural-language Korean/English/formula search).
  Step 2: Select the production environment / reactor type (PFR, CSTR, BR, EQUILIBRIUM),
          presenting the industrially recommended environment first together with
          engineering rationale, trade-offs, and curated public literature benchmarks.
  Step 3: Auto-load the highest-scoring model for the chosen (product, environment) by
          combining:
            1. Target product specificity
            2. Physics & kinetics fidelity (elementary / LHHW / liquid-phase / equilibrium)
            3. Production environment & reactor fit (PFR / CSTR / BR / EQUILIBRIUM)
            4. Public literature benchmark evidence (curated peer-reviewed & industrial data)
            5. Internal data library evidence (saved simulations, admitted measurements,
               approved measured-data residual models)
"""
from __future__ import annotations

from dataclasses import dataclass
import re
from typing import Any

from .process_models import get_model
from .public_benchmarks import benchmark_evidence_for_model, list_benchmarks

VALID_REACTOR_TYPES = ("PFR", "CSTR", "BR", "EQUILIBRIUM")

REACTOR_ENVIRONMENT_META: dict[str, dict[str, str]] = {
    "PFR": {
        "code": "PFR",
        "name_ko": "관형 흐름 반응기 (PFR · 고정층 촉매관)",
        "short_ko": "PFR (관형/고정층)",
        "name_en": "Plug Flow / Fixed-Bed Tubular Reactor",
        "equation_form": "dF_i/dW = r_i'(F)  또는  dF_i/dV = r_i(C)",
        "mixing_regime": "축방향 역혼합 무시 (플러그 흐름), 반응물 농도 구배 유지 → 양차 반응 및 연속 부반응 억제에 유리",
    },
    "CSTR": {
        "code": "CSTR",
        "name_ko": "연속 교반 탱크 반응기 (CSTR · 슬러리/유동층)",
        "short_ko": "CSTR (연속 교반/유동층)",
        "name_en": "Continuous Stirred-Tank / Fluidized-Bed / Slurry Reactor",
        "equation_form": "F_{i,0} - F_i + W·r_i'(F_out) = 0  (정상상태 대수 물질수지)",
        "mixing_regime": "완전 혼합(출구 농도와 내부 농도 동일) → 강한 발열/흡열 온도 제어 및 촉매 연속 재생에 유리",
    },
    "BR": {
        "code": "BR",
        "name_ko": "회분식 반응기 (BR · 배치 오토클레이브/교반조)",
        "short_ko": "BR (회분식 배치)",
        "name_en": "Batch Reactor (Autoclave / Stirred Batch Vessel)",
        "equation_form": "dN_i/dt = W_cat·r_i'(N(t))  또는  dC_i/dt = r_i(C(t))",
        "mixing_regime": "시간 경과에 따른 조성 변화 (유출입 없음) → 다품종 소량·정밀화학·실험실 속도론 검증에 적합",
    },
    "EQUILIBRIUM": {
        "code": "EQUILIBRIUM",
        "name_ko": "열역학 평형 한계 (Equilibrium Screening)",
        "short_ko": "열역학 평형 (상한 탐색)",
        "name_en": "Thermodynamic Equilibrium Upper-Bound",
        "equation_form": "ΔG = 0  또는  Π a_i^{ν_i} = K_eq(T)",
        "mixing_regime": "반응기 형상·촉매량 무관 (체류시간 무한대 극한) → 이론 최대 전환율·온도/압력 운전 창 빠른 탐색",
    },
}


@dataclass(frozen=True)
class ProductSpec:
    id: str
    name_ko: str
    name_en: str
    formula: str
    group: str
    summary: str
    recommended_reactor: str
    aliases: tuple[str, ...]
    environment_profiles: dict[str, dict[str, Any]]
    candidate_models: tuple[dict[str, Any], ...]


PRODUCTS_CATALOG: tuple[ProductSpec, ...] = (
    ProductSpec(
        id="ethylene",
        name_ko="에틸렌",
        name_en="Ethylene",
        formula="C₂H₄",
        group="올레핀 · 석유화학 기초유분",
        summary="나프타 또는 에탄/LPG 스팀 크래킹으로 생산되는 핵심 기초 올레핀",
        recommended_reactor="PFR",
        aliases=("ethylene", "에틸렌", "c2h4", "c2", "올레핀", "나프타", "나프타 크래킹", "크래킹", "steam cracking", "naphtha"),
        environment_profiles={
            "PFR": {
                "why_choose": "초단 체류시간(0.15~0.5초)과 800~860°C 급속 승온으로 2차 코킹·중합을 억제해야 하므로 상용 에틸렌 공정은 전량 관형 분해로(PFR)로 운전됩니다.",
                "tradeoffs": "관벽 코킹에 따른 주기적 디코킹이 필요하며, CSTR/BR은 체류시간 분포가 넓어 에틸렌이 메탄·코크스로 과분해되므로 상용 생산에 부적합합니다.",
                "typical_processes": "나프타 스팀 크래킹 코일(JetSurF 2.0), 에탄 가스 크래킹 코일(GRI-Mech 3.0)",
            },
        },
        candidate_models=(
            {
                "model_id": "naphtha_steam_cracking_pfr",
                "specificity_score": 38,
                "fidelity_score": 40,
                "best_for": "액상 나프타 원료 기반 에틸렌·프로필렌·부타디엔·BTX 병산 설계",
                "environment_tags": ("auto", "kinetics", "naphtha", "liquid_feed", "pfr"),
            },
            {
                "model_id": "ethane_steam_cracking_pfr",
                "specificity_score": 40,
                "fidelity_score": 37,
                "best_for": "에탄/LPG 가스 원료 기반 고선택도 에틸렌 생산",
                "environment_tags": ("gas_feed", "ethane", "high_selectivity", "kinetics", "pfr"),
            },
        ),
    ),
    ProductSpec(
        id="propylene",
        name_ko="프로필렌",
        name_en="Propylene",
        formula="C₃H₆",
        group="올레핀 · 석유화학 기초유분",
        summary="전용 프로판 탈수소화(PDH: 고정층 PFR / 유동층 CSTR / 배치 BR) 또는 나프타 스팀 크래킹으로 생산",
        recommended_reactor="PFR",
        aliases=("propylene", "propene", "프로필렌", "프로펜", "c3h6", "pdh", "프로판 탈수소", "프로판"),
        environment_profiles={
            "PFR": {
                "why_choose": "고정층/이동층 관형 반응기(Oleflex·Catofin)는 역혼합이 없어 동일 촉매량 대비 프로판 전환율과 프로필렌 선택도가 가장 높습니다.",
                "tradeoffs": "강흡열 반응(ΔH ≈ +124 kJ/mol)으로 축방향 온도 강하가 커 다단 재가열 및 주기적 촉매 재생이 필요합니다.",
                "typical_processes": "UOP Oleflex / Lummus Catofin 고정층 PDH, 저가혹도 나프타 크래킹",
            },
            "CSTR": {
                "why_choose": "유동층 PDH(Dow FCDh, Snamprogetti FBD)처럼 기체·촉매가 강하게 혼합되어 등온 운전과 연속 촉매 재생이 가능한 상용 공정을 모사합니다.",
                "tradeoffs": "완전 혼합 특성으로 인해 동일 공간속도에서 PFR보다 전환율이 낮고, 생성된 프로필렌의 2차 분해가 다소 증가할 수 있습니다.",
                "typical_processes": "유동층 촉매 탈수소화(Fluidized-Bed PDH, FCDh)",
            },
            "BR": {
                "why_choose": "실험실 오토클레이브/회분식 촉매 스크리닝에서 시간에 따른 프로판 전환율과 선택도 추이를 분석할 때 적합합니다.",
                "tradeoffs": "대규모 연속 생산에는 부적합하며, 밀폐 회분식 조건에서 수소 축적에 의한 열역학 평형 제한이 나타납니다.",
                "typical_processes": "회분식 오토클레이브 촉매 활성 평가",
            },
        },
        candidate_models=(
            {
                "model_id": "propane_dehydrogenation_pfr",
                "specificity_score": 42,
                "fidelity_score": 36,
                "best_for": "프로판 전용 고정층/이동층 고선택도 프로필렌(PDH PFR) 생산 환경",
                "environment_tags": ("auto", "on_purpose", "kinetics", "catalytic", "pfr"),
            },
            {
                "model_id": "propane_dehydrogenation_cstr",
                "specificity_score": 40,
                "fidelity_score": 35,
                "best_for": "유동층 등온 연속재생 PDH(FCDh) 공정의 완전혼합 CSTR 환경",
                "environment_tags": ("on_purpose", "kinetics", "catalytic", "cstr"),
            },
            {
                "model_id": "propane_dehydrogenation_br",
                "specificity_score": 37,
                "fidelity_score": 34,
                "best_for": "회분식 오토클레이브에서 시간 경과에 따른 PDH 촉매 활성·선택도 평가",
                "environment_tags": ("on_purpose", "kinetics", "catalytic", "br"),
            },
            {
                "model_id": "naphtha_steam_cracking_pfr",
                "specificity_score": 31,
                "fidelity_score": 40,
                "best_for": "나프타 스팀 크래킹에서 에틸렌과 병산하는 복합 공정 환경",
                "environment_tags": ("naphtha", "coproduction", "kinetics", "pfr"),
            },
        ),
    ),
    ProductSpec(
        id="ammonia",
        name_ko="암모니아",
        name_en="Ammonia",
        formula="NH₃",
        group="합성가스 · 기초 무기화학",
        summary="질소와 수소의 고압 촉매 합성(하버-보슈 공정)으로 생산되는 비료·수소캐리어 원료",
        recommended_reactor="PFR",
        aliases=("ammonia", "암모니아", "nh3", "하버", "하버보슈", "haber", "질소", "비료"),
        environment_profiles={
            "PFR": {
                "why_choose": "상용 하버-보슈 합성탑(Kellogg, Haldor Topsøe)은 다단 고정층 촉매관(PFR)으로 운전되며, Dyson-Simon 속도식 기반 단일 통과 수율 재현성이 가장 우수합니다.",
                "tradeoffs": "강발열 반응으로 다단 급냉(quench) 또는 단간 냉각기가 필요합니다.",
                "typical_processes": "고압 철계 촉매 다단 고정층 합성탑 (150~250 bar, 400~480°C)",
            },
            "CSTR": {
                "why_choose": "Berty/Carberry 내부 순환식 무구배(gradientless) CSTR이나 완전 혼합 촉매 반응기에서 고유 속도식을 측정·비교할 때 적합합니다.",
                "tradeoffs": "암모니아 생성물 저해(NH₃⁻²ᵅ 항) 때문에 반응기 내부 전체가 출구 고농도 NH₃에 노출되어 PFR 대비 전환율이 뚜렷하게 낮아집니다.",
                "typical_processes": "Berty 내부 순환식 촉매 평가기 / 완전 혼합 합성조",
            },
            "EQUILIBRIUM": {
                "why_choose": "온도·압력·Ar 불활성 분율에 따른 이론 최대 암모니아 평형 수율을 0.1초 이내에 스크리닝할 수 있습니다.",
                "tradeoffs": "촉매량(GHSV)과 반응기 체류시간 효과를 반영하지 않는 이론 상한값입니다.",
                "typical_processes": "공정 설계 초기 온도-압력 평형 창 탐색",
            },
        },
        candidate_models=(
            {
                "model_id": "haber_bosch_kinetics_pfr",
                "specificity_score": 42,
                "fidelity_score": 38,
                "best_for": "상용 다단 고정층 합성탑의 공간속도(GHSV)·온도 기반 단일 통과 수율 예측",
                "environment_tags": ("auto", "kinetics", "catalytic", "reactor_design", "pfr"),
            },
            {
                "model_id": "haber_bosch_cstr",
                "specificity_score": 38,
                "fidelity_score": 36,
                "best_for": "Berty 무구배 반응기 및 완전혼합 촉매 합성 환경(NH₃ 저해 효과 포함)",
                "environment_tags": ("kinetics", "catalytic", "cstr"),
            },
            {
                "model_id": "haber_bosch_equilibrium",
                "specificity_score": 31,
                "fidelity_score": 28,
                "best_for": "압력·온도·불활성 가스 변화에 따른 이론 열역학 평형 상한 빠른 탐색",
                "environment_tags": ("equilibrium", "thermodynamic_limit", "fast"),
            },
        ),
    ),
    ProductSpec(
        id="methanol",
        name_ko="메탄올",
        name_en="Methanol",
        formula="CH₃OH",
        group="합성가스 · C1 화학",
        summary="합성가스(CO/CO₂ + H₂)로부터 Cu/ZnO/Al₂O₃ 촉매로 합성하는 핵심 C1 화학 중간체",
        recommended_reactor="PFR",
        aliases=("methanol", "메탄올", "ch3oh", "meoh", "c1", "이산화탄소 수소화", "co2"),
        environment_profiles={
            "PFR": {
                "why_choose": "Lurgi 스팀 발생 관형 반응기(고정층 PFR)가 전 세계 메탄올 생산의 주류이며, Bussche-Froment 속도식으로 단일 통과 수율을 정확히 계산합니다.",
                "tradeoffs": "강발열 반응으로 튜브 내 핫스팟 억제를 위한 보일러수 냉각 설계가 중요합니다.",
                "typical_processes": "Lurgi 관형 고정층(50~80 bar, 220~270°C), Haldor Topsøe 고정층",
            },
            "CSTR": {
                "why_choose": "Air Products LPMEOH™ 액상 슬러리 기포탑(LaPorte 실증 플랜트)처럼 불활성 오일에 촉매를 현탁시켜 완벽한 등온 제어를 구현하는 상용 공정을 모사합니다.",
                "tradeoffs": "완전 혼합으로 인해 동일 촉매 하중에서 고정층 PFR보다 전환율은 다소 낮으나 CO 리치 합성가스에서도 폭주 없이 안정 운전됩니다.",
                "typical_processes": "Air Products LPMEOH™ 슬러리 CSTR (LaPorte 실증 공정)",
            },
            "BR": {
                "why_choose": "고압 회분식 오토클레이브에서 CO₂ 수소화 신촉매(Cu/ZnO 등)의 시간별 생성 추이를 검증할 때 적합합니다.",
                "tradeoffs": "연속 대규모 생산보다 연구·촉매 스크리닝 단계에 활용됩니다.",
                "typical_processes": "고압 회분식 슬러리 오토클레이브 촉매 시험",
            },
            "EQUILIBRIUM": {
                "why_choose": "CO/CO₂/H₂ 조성과 온도·압력에 따른 메탄올 + RWGS 동시 열역학 평형 상한을 즉시 산출합니다.",
                "tradeoffs": "촉매량(GHSV) 및 반응속도 제한을 고려하지 않은 최대 이론치입니다.",
                "typical_processes": "합성가스 모듈(SN) 및 압력-온도 평형 한계 스크리닝",
            },
        },
        candidate_models=(
            {
                "model_id": "methanol_synthesis_pfr",
                "specificity_score": 42,
                "fidelity_score": 38,
                "best_for": "Lurgi 관형 Cu/ZnO/Al₂O₃ 고정층 촉매의 CO₂ 수소화·RWGS 동시 적분",
                "environment_tags": ("auto", "kinetics", "catalytic", "reactor_design", "pfr"),
            },
            {
                "model_id": "methanol_synthesis_cstr",
                "specificity_score": 40,
                "fidelity_score": 37,
                "best_for": "Air Products LPMEOH™ 액상 슬러리 CSTR의 등온 완전혼합 합성 모사",
                "environment_tags": ("kinetics", "catalytic", "slurry", "cstr"),
            },
            {
                "model_id": "methanol_synthesis_br",
                "specificity_score": 36,
                "fidelity_score": 35,
                "best_for": "고압 회분식 오토클레이브에서 시간에 따른 메탄올·수분 생성 추적",
                "environment_tags": ("kinetics", "catalytic", "br"),
            },
            {
                "model_id": "methanol_synthesis_equilibrium",
                "specificity_score": 31,
                "fidelity_score": 28,
                "best_for": "합성가스 조성·온도·압력에 따른 동시 열역학 평형 상한 탐색",
                "environment_tags": ("equilibrium", "thermodynamic_limit", "fast"),
            },
        ),
    ),
    ProductSpec(
        id="hydrogen",
        name_ko="수소 · 합성가스",
        name_en="Hydrogen / Syngas",
        formula="H₂ / CO",
        group="합성가스 · 에너지/수소",
        summary="천연가스(메탄)와 수증기의 촉매 개질(SMR)로 생산하는 산업용 수소 및 합성가스",
        recommended_reactor="PFR",
        aliases=("hydrogen", "syngas", "수소", "합성가스", "h2", "smr", "스팀 메탄 개질", "개질", "메탄 개질"),
        environment_profiles={
            "PFR": {
                "why_choose": "상용 스팀 메탄 개질기(SMR)는 외부가열 Ni 촉매 충전관(PFR)으로 운전되며, Xu-Froment 3반응 속도식으로 CH₄ 전환율과 H₂/CO 비를 정확히 예측합니다.",
                "tradeoffs": "고온(750~900°C) 강흡열 반응으로 개질관 열전달·촉매 확산 저항(유효인자)이 중요합니다.",
                "typical_processes": "상용 Top-fired/Side-fired Ni 촉매 SMR 관형 개질로",
            },
            "CSTR": {
                "why_choose": "유동층 멤브레인 개질기나 순환 무구배 촉매 평가 반응기(CSTR)의 완전 혼합 환경에서 SMR 속도식을 해석할 때 적합합니다.",
                "tradeoffs": "출구 고농도 H₂/CO가 반응기 전체에 존재하여 동일 촉매량 대비 CH₄ 전환율이 PFR보다 낮습니다.",
                "typical_processes": "유동층 개질기 / 무구배 촉매 평가 CSTR",
            },
            "EQUILIBRIUM": {
                "why_choose": "Cantera Gibbs 자유에너지 최소화로 고온 SMR의 이론 평형 H₂ 수율 및 H₂/CO 비를 빠르게 확인합니다.",
                "tradeoffs": "촉매량·공간속도 효과가 없는 열역학 극한값입니다.",
                "typical_processes": "개질 온도·압력·S/C 비별 평형 상한 탐색",
            },
        },
        candidate_models=(
            {
                "model_id": "smr_kinetics_pfr",
                "specificity_score": 42,
                "fidelity_score": 38,
                "best_for": "Ni 촉매 개질관(PFR)의 Xu-Froment 3반응 속도식 기반 출구 수율·H₂/CO 비 예측",
                "environment_tags": ("auto", "kinetics", "catalytic", "reactor_design", "pfr"),
            },
            {
                "model_id": "smr_cstr",
                "specificity_score": 38,
                "fidelity_score": 36,
                "best_for": "유동층/완전혼합 개질 CSTR 환경에서의 Xu-Froment 정상상태 해석",
                "environment_tags": ("kinetics", "catalytic", "cstr"),
            },
            {
                "model_id": "smr_equilibrium",
                "specificity_score": 33,
                "fidelity_score": 32,
                "best_for": "Cantera Gibbs 자유에너지 최소화 기반 열역학 평형 상한 계산",
                "environment_tags": ("equilibrium", "thermodynamic_limit", "fast"),
            },
        ),
    ),
    ProductSpec(
        id="styrene",
        name_ko="스티렌",
        name_en="Styrene Monomer",
        formula="C₈H₈",
        group="방향족 · 고분자 단량체",
        summary="에틸벤젠의 스팀 희석 촉매 탈수소화로 생산되는 폴리스티렌·ABS 핵심 단량체",
        recommended_reactor="PFR",
        aliases=("styrene", "스티렌", "스틸렌", "sm", "c8h8", "에틸벤젠", "ebdh", "단량체"),
        environment_profiles={
            "PFR": {
                "why_choose": "상용 에틸벤젠 탈수소화(Lummus/UOP, BASF)는 진공/저압 고정층 방사형·축방향 촉매관(PFR)으로 운전되어 높은 스티렌 선택도(90%+)를 유지합니다.",
                "tradeoffs": "흡열 온도 강하 보상을 위해 과열 스팀(SOR 1.5~2.5) 공급과 다단 재가열이 필요합니다.",
                "typical_processes": "Fe₂O₃-K₂O 촉매 진공/저압 고정층 탈수소화(PFR)",
            },
            "CSTR": {
                "why_choose": "유동층/순환층 등온 탈수소화 또는 촉매 활성 평가용 무구배 CSTR 환경에서 벤젠·톨루엔 부생 변화를 비교할 때 사용합니다.",
                "tradeoffs": "역혼합으로 스티렌이 수소화분해(톨루엔) 부반응에 더 오래 노출되어 PFR 대비 수율·선택도가 하락합니다.",
                "typical_processes": "유동층/무구배 등온 탈수소화 CSTR",
            },
            "EQUILIBRIUM": {
                "why_choose": "진공 압력·스팀 희석비(SOR)·온도 변화에 따른 에틸벤젠→스티렌 주반응 평형 상한을 즉시 확인합니다.",
                "tradeoffs": "벤젠·톨루엔 부반응과 촉매 공간속도(WHSV)를 포함하지 않습니다.",
                "typical_processes": "진공도 및 스팀 희석비에 따른 평형 전환율 탐색",
            },
        },
        candidate_models=(
            {
                "model_id": "ethylbenzene_dehydrogenation_pfr",
                "specificity_score": 42,
                "fidelity_score": 37,
                "best_for": "Fe₂O₃-K₂O 촉매 고정층(PFR)에서 스티렌 수율과 벤젠·톨루엔 부생 동시 예측",
                "environment_tags": ("auto", "kinetics", "catalytic", "reactor_design", "pfr"),
            },
            {
                "model_id": "ethylbenzene_dehydrogenation_cstr",
                "specificity_score": 38,
                "fidelity_score": 35,
                "best_for": "등온 유동층/완전혼합 CSTR 환경의 에틸벤젠 탈수소화 및 부생 비교",
                "environment_tags": ("kinetics", "catalytic", "cstr"),
            },
            {
                "model_id": "ethylbenzene_dehydrogenation_equilibrium",
                "specificity_score": 30,
                "fidelity_score": 27,
                "best_for": "진공/저압·스팀 희석비에 따른 주반응 열역학 평형 상한 확인",
                "environment_tags": ("equilibrium", "thermodynamic_limit", "fast"),
            },
        ),
    ),
    ProductSpec(
        id="butadiene",
        name_ko="1,3-부타디엔",
        name_en="1,3-Butadiene",
        formula="C₄H₆",
        group="올레핀 · 합성고무 단량체",
        summary="나프타 스팀 크래킹 C4 유분에서 회수되는 합성고무(SBR/BR)·ABS 핵심 원료",
        recommended_reactor="PFR",
        aliases=("butadiene", "부타디엔", "1,3-부타디엔", "c4h6", "c4", "합성고무"),
        environment_profiles={
            "PFR": {
                "why_choose": "1,3-부타디엔은 나프타 스팀 크래킹 관형 분해로(PFR)의 초단 체류시간 운전에서 중간체로 극대화되며, 체류시간이 길어지면 방향족·코크스로 급속 전환됩니다.",
                "tradeoffs": "에탄 원료에서는 부타디엔 수율이 매우 낮으므로 나프타(C6~C7·사이클로알칸 리치) 원료 기반 PFR 조건이 핵심입니다.",
                "typical_processes": "나프타 스팀 크래킹 코일(PFR) → C4 추출증류 회수",
            },
        },
        candidate_models=(
            {
                "model_id": "naphtha_steam_cracking_pfr",
                "specificity_score": 40,
                "fidelity_score": 40,
                "best_for": "사이클로알칸·C6/C7 나프타 크래킹의 상세 C₄H₆ 수율 예측",
                "environment_tags": ("auto", "kinetics", "naphtha", "pfr"),
            },
            {
                "model_id": "ethane_steam_cracking_pfr",
                "specificity_score": 22,
                "fidelity_score": 36,
                "best_for": "가스 크래킹(에탄/LPG) 대비 나프타 원료의 부타디엔 생성 차이 비교",
                "environment_tags": ("gas_feed", "ethane", "comparison", "pfr"),
            },
        ),
    ),
    ProductSpec(
        id="btx",
        name_ko="BTX 방향족 (벤젠·톨루엔)",
        name_en="BTX Aromatics (Benzene/Toluene)",
        formula="C₆H₆ / C₇H₈",
        group="방향족 · 석유화학 기초유분",
        summary="열분해 가솔린(Pygas) 및 방향족 공정에서 생산되는 벤젠·톨루엔 기초 방향족",
        recommended_reactor="PFR",
        aliases=("btx", "benzene", "toluene", "벤젠", "톨루엔", "방향족", "c6h6", "c7h8", "pygas", "아로마틱"),
        environment_profiles={
            "PFR": {
                "why_choose": "나프타 스팀 크래킹 관형 분해로(PFR)에서 열분해 가솔린(Pygas)으로 회수되는 벤젠·톨루엔을 JetSurF 2.0 상세 메커니즘으로 예측합니다.",
                "tradeoffs": "전용 접촉개질(CCR) 대비 크래킹 기반 방향족 유분에 초점이 맞춰져 있으며, EB 탈수소화 부생 경로와 비교할 수 있습니다.",
                "typical_processes": "나프타 스팀 크래킹 Pygas 회수(PFR), 방향족 탈알킬 부생 분석",
            },
            "CSTR": {
                "why_choose": "완전혼합(CSTR) 에틸벤젠 탈수소화 반응기에서 역혼합에 따른 벤젠·톨루엔 부생 증가 경향을 분석할 때 활용합니다.",
                "tradeoffs": "BTX 주생산 공정이 아닌 방향족 부생 분석 목적의 보조 환경입니다.",
                "typical_processes": "CSTR 에틸벤젠 탈수소화 부생 방향족 평가",
            },
        },
        candidate_models=(
            {
                "model_id": "naphtha_steam_cracking_pfr",
                "specificity_score": 38,
                "fidelity_score": 40,
                "best_for": "나프텐/방향족 리치 나프타 스팀 크래킹의 열분해 벤젠 수율 예측",
                "environment_tags": ("auto", "kinetics", "naphtha", "pfr"),
            },
            {
                "model_id": "ethylbenzene_dehydrogenation_pfr",
                "specificity_score": 28,
                "fidelity_score": 35,
                "best_for": "에틸벤젠 탈수소화 고정층(PFR) 중 탈알킬·수소화분해 벤젠/톨루엔 부생 평가",
                "environment_tags": ("catalytic", "byproduct", "pfr"),
            },
            {
                "model_id": "ethylbenzene_dehydrogenation_cstr",
                "specificity_score": 25,
                "fidelity_score": 34,
                "best_for": "에틸벤젠 탈수소화 완전혼합(CSTR) 환경의 방향족 부생 평가",
                "environment_tags": ("catalytic", "byproduct", "cstr"),
            },
        ),
    ),
    ProductSpec(
        id="ethyl_acetate",
        name_ko="초산에틸 (에틸아세테이트)",
        name_en="Ethyl Acetate",
        formula="CH₃COOC₂H₅",
        group="액상 에스터 · 정밀화학/용제",
        summary="아세트산과 에탄올의 산촉매 액상 피셔 에스터화(BR / CSTR / PFR)로 생산되는 대표 산업용 용제",
        recommended_reactor="BR",
        aliases=("ethyl_acetate", "ethylacetate", "etoac", "초산에틸", "에틸아세테이트", "아세트산에틸", "에스터화", "esterification", "ch3cooc2h5"),
        environment_profiles={
            "BR": {
                "why_choose": "액상 피셔 에스터화는 반응 속도가 수십~수백 분 규모이고 다품종 정밀화학·용제 공장에서 회분식 교반조(BR) 또는 회분식 반응증류로 가장 널리 생산됩니다. Calvar et al. 문헌과 직접 대조 가능합니다.",
                "tradeoffs": "대규모 연속 생산 시 배치 전환(충전·배출·세정) 비가동 시간이 발생합니다.",
                "typical_processes": "산촉매 회분식 교반 에스터화 반응기 (60~85°C, 1~3시간)",
            },
            "CSTR": {
                "why_choose": "대용량 연속 에스터화 설비(연속 교반 탱크 반응기)의 정상상태 운전과 체류시간(τ)별 전환율을 평가할 때 최적입니다.",
                "tradeoffs": "2차 가역 반응 특성상 단일 CSTR은 동일 체류시간에서 BR/PFR보다 전환율이 낮아 실공정에서는 다단 CSTR(cascade)을 구성하기도 합니다.",
                "typical_processes": "연속 교반 탱크 에스터화 공정 (CSTR / 다단 CSTR)",
            },
            "PFR": {
                "why_choose": "고체 산촉매(Amberlyst-15 등) 충전 관형 반응기나 연속 미세유로 반응기처럼 역혼합을 없애 단일 통과 전환율을 최대화할 때 적합합니다.",
                "tradeoffs": "액상 느린 반응에 긴 체류시간(수십~수백 분)을 관형으로 확보하려면 반응기 길이나 직경 설계 부담이 커집니다.",
                "typical_processes": "고체산 촉매 충전 관형 에스터화 반응기 (PFR)",
            },
        },
        candidate_models=(
            {
                "model_id": "ethyl_acetate_br",
                "specificity_score": 42,
                "fidelity_score": 37,
                "best_for": "산촉매 액상 피셔 에스터화의 표준 회분식(BR) 시간별 전환율·수율 예측",
                "environment_tags": ("auto", "kinetics", "liquid_phase", "br"),
            },
            {
                "model_id": "ethyl_acetate_cstr",
                "specificity_score": 40,
                "fidelity_score": 36,
                "best_for": "연속 교반 탱크(CSTR) 액상 에스터화의 체류시간별 정상상태 수율 예측",
                "environment_tags": ("kinetics", "liquid_phase", "cstr"),
            },
            {
                "model_id": "ethyl_acetate_pfr",
                "specificity_score": 39,
                "fidelity_score": 36,
                "best_for": "역혼합 없는 관형(PFR) 연속 액상 에스터화 단일 통과 수율 예측",
                "environment_tags": ("kinetics", "liquid_phase", "pfr"),
            },
        ),
    ),
    ProductSpec(
        id="meg",
        name_ko="모노에틸렌 글리콜 (MEG)",
        name_en="Monoethylene Glycol (MEG)",
        formula="HOCH₂CH₂OH",
        group="액상 글리콜 · PET/부동액 원료",
        summary="에틸렌 옥사이드(EO)의 액상 열수화(PFR / CSTR / BR)로 생산되는 폴리에스터(PET)·부동액 핵심 원료",
        recommended_reactor="PFR",
        aliases=("meg", "eg", "ethylene_glycol", "모노에틸렌글리콜", "에틸렌글리콜", "글리콜", "eo수화", "c2h6o2", "부동액", "pet"),
        environment_profiles={
            "PFR": {
                "why_choose": "MEG 생성 후 연속 부반응(EO + MEG → DEG)이 발생하므로, 역혼합이 없는 관형 반응기(PFR)를 사용해야 상용 수준(~88~90%)의 높은 MEG 선택도를 달성할 수 있습니다.",
                "tradeoffs": "고압(15~25 bar) 액상 유지와 높은 H₂O/EO 몰비(15~22)에 따른 후단 다중효용 증발 에너지가 필요합니다.",
                "typical_processes": "상용 무촉매 고온·고압 관형 EO 열수화 반응기 (150~200°C, PFR)",
            },
            "CSTR": {
                "why_choose": "연속 교반 탱크(CSTR)에서 완전 혼합으로 인해 발생하는 MEG 선택도 저하(DEG 부생 증가)와 발열 제어를 정량 비교할 때 핵심입니다(Fogler 대표 교과서 사례).",
                "tradeoffs": "생성된 MEG가 반응기 전체에서 미반응 EO와 재접촉하여 PFR 대비 MEG 선택도가 약 7~10%p 하락하고 DEG가 급증합니다.",
                "typical_processes": "CSTR 선택도 비교 분석 / 저온 산촉매 교반 반응기",
            },
            "BR": {
                "why_choose": "가압 회분식 오토클레이브에서 H₂O/EO 비율과 반응 시간에 따른 MEG·DEG 선택도 추이를 실험적으로 검증할 때 적합합니다.",
                "tradeoffs": "EO의 높은 반응성·발열과 대규모 PET 원료 수요 때문에 상용 대량 생산에는 연속 관형(PFR)이 표준입니다.",
                "typical_processes": "가압 회분식 오토클레이브 EO 수화 시험 (BR)",
            },
        },
        candidate_models=(
            {
                "model_id": "meg_hydration_pfr",
                "specificity_score": 42,
                "fidelity_score": 38,
                "best_for": "연속 부반응(DEG)을 최소화하는 상용 고선택도 관형(PFR) EO 열수화 공정",
                "environment_tags": ("auto", "kinetics", "liquid_phase", "pfr"),
            },
            {
                "model_id": "meg_hydration_cstr",
                "specificity_score": 39,
                "fidelity_score": 37,
                "best_for": "완전혼합 CSTR 환경의 EO 수화 전환율 및 DEG 부생 증가 정량 비교",
                "environment_tags": ("kinetics", "liquid_phase", "cstr"),
            },
            {
                "model_id": "meg_hydration_br",
                "specificity_score": 37,
                "fidelity_score": 36,
                "best_for": "가압 회분식(BR) 오토클레이브의 시간별 EO→MEG→DEG 연속 반응 추적",
                "environment_tags": ("kinetics", "liquid_phase", "br"),
            },
        ),
    ),
)

PRODUCTS_BY_ID: dict[str, ProductSpec] = {item.id: item for item in PRODUCTS_CATALOG}


def _normalize_query(text: str) -> str:
    return re.sub(r"[\s_\-·/(),]+", "", text.strip().lower())


def _normalize_reactor_type(reactor_type: str | None) -> str | None:
    if reactor_type is None or not str(reactor_type).strip():
        return None
    norm = str(reactor_type).strip().upper()
    aliases = {
        "PLUG_FLOW": "PFR",
        "FIXED_BED": "PFR",
        "TUBULAR": "PFR",
        "STIRRED": "CSTR",
        "FLUIDIZED": "CSTR",
        "SLURRY": "CSTR",
        "BATCH": "BR",
        "EQ": "EQUILIBRIUM",
        "THERMO": "EQUILIBRIUM",
    }
    norm = aliases.get(norm, norm)
    if norm not in VALID_REACTOR_TYPES:
        raise ValueError(f"reactor_type은 {', '.join(VALID_REACTOR_TYPES)} 중 하나여야 합니다.")
    return norm


def _ordered_reactor_types_for(spec: ProductSpec) -> list[str]:
    present: list[str] = []
    for entry in spec.candidate_models:
        rt = getattr(get_model(entry["model_id"]), "reactor_type", "PFR")
        if rt not in present:
            present.append(rt)
    order_priority = {"PFR": 0, "CSTR": 1, "BR": 2, "EQUILIBRIUM": 3}
    present.sort(key=lambda rt: (0 if rt == spec.recommended_reactor else 1, order_priority.get(rt, 9)))
    return present


def list_products(library=None) -> list[dict[str, Any]]:
    """Return catalog of all 10 supported chemical products with recommended reactor & model."""
    items = []
    for spec in PRODUCTS_CATALOG:
        rec = recommend_model(spec.id, library=library)
        best = rec["recommended"]
        reactor_types = _ordered_reactor_types_for(spec)
        bench_count = len(list_benchmarks(product_id=spec.id))
        items.append({
            "id": spec.id,
            "name_ko": spec.name_ko,
            "name_en": spec.name_en,
            "formula": spec.formula,
            "group": spec.group,
            "summary": spec.summary,
            "aliases": list(spec.aliases),
            "recommended_reactor": spec.recommended_reactor,
            "reactor_types": reactor_types,
            "benchmark_count": bench_count,
            "candidate_count": len(spec.candidate_models),
            "recommended_model_id": best["model_id"],
            "recommended_model_name": best["short_name"],
            "recommended_score": best["score"],
            "library_records": sum(c["library_stats"]["total_records"] for c in rec["candidates"]),
        })
    return items


def resolve_product(query: str) -> ProductSpec:
    """Resolve a product ID, Korean/English name, formula, or natural-language phrase."""
    if not isinstance(query, str) or not query.strip():
        raise ValueError("예측할 화학 물질 이름이나 ID를 입력해 주세요.")
    raw = query.strip().lower()
    norm = _normalize_query(query)
    if raw in PRODUCTS_BY_ID:
        return PRODUCTS_BY_ID[raw]

    # Exact alias match first
    for spec in PRODUCTS_CATALOG:
        for alias in spec.aliases:
            if _normalize_query(alias) == norm:
                return spec

    # Substring match in natural-language Korean/English input
    best_spec = None
    best_len = 0
    for spec in PRODUCTS_CATALOG:
        for alias in (spec.name_ko, spec.name_en, spec.formula, *spec.aliases):
            a_norm = _normalize_query(alias)
            if a_norm and a_norm in norm and len(a_norm) > best_len:
                best_spec = spec
                best_len = len(a_norm)
    if best_spec is not None:
        return best_spec

    supported = ", ".join(f"{s.name_ko}({s.id})" for s in PRODUCTS_CATALOG)
    raise ValueError(f"'{query}'에 해당하는 지원 물질을 찾지 못했습니다. 현재 지원 물질: {supported}")


def _library_evidence(library, product_id: str, model_id: str) -> dict[str, Any]:
    if library is None:
        return {
            "simulation_count": 0,
            "measured_count": 0,
            "training_eligible_count": 0,
            "total_records": 0,
            "has_approved_calibration": False,
            "approved_model_id": None,
            "holdout_mae_pp": None,
        }
    return library.model_evidence(model_id=model_id, product_id=product_id)


def get_production_environments(product_query: str, *, library=None) -> dict[str, Any]:
    """Step 2 recommender: return production environments (PFR/CSTR/BR/EQUILIBRIUM) for a product.

    Always places the industrially recommended environment first (`is_recommended: True`),
    along with engineering rationale, trade-offs, best model per environment, and
    curated public literature benchmarks measured in that environment.
    """
    spec = resolve_product(product_query)
    ordered_reactors = _ordered_reactor_types_for(spec)
    environments: list[dict[str, Any]] = []

    for rt in ordered_reactors:
        rec = recommend_model(spec.id, reactor_type=rt, library=library)
        best = rec["recommended"]
        meta = REACTOR_ENVIRONMENT_META[rt]
        profile = spec.environment_profiles.get(rt, {})
        benches = list_benchmarks(product_id=spec.id, reactor_type=rt)
        is_rec = rt == spec.recommended_reactor

        environments.append({
            "reactor_type": rt,
            "is_recommended": is_rec,
            "name_ko": meta["name_ko"],
            "short_ko": meta["short_ko"],
            "name_en": meta["name_en"],
            "equation_form": meta["equation_form"],
            "mixing_regime": meta["mixing_regime"],
            "why_choose": profile.get("why_choose", best["reasons"][0] if best["reasons"] else ""),
            "tradeoffs": profile.get("tradeoffs", ""),
            "typical_processes": profile.get("typical_processes", best["short_name"]),
            "best_model_id": best["model_id"],
            "best_model_name": best["short_name"],
            "best_score": best["score"],
            "candidate_models": [
                {
                    "model_id": c["model_id"],
                    "short_name": c["short_name"],
                    "score": c["score"],
                    "solver_summary": c["solver_summary"],
                    "best_for": c["reasons"][0] if c["reasons"] else "",
                }
                for c in rec["candidates"]
            ],
            "benchmark_count": len(benches),
            "public_benchmarks": [
                {
                    "id": b["id"],
                    "title": b["title"],
                    "model_id": b["model_id"],
                    "data_type": b["data_type"],
                    "citation": b["citation"],
                    "doi_or_url": b.get("doi_or_url", ""),
                    "environment_summary": b["environment_summary"],
                    "observed_label": b["observed"]["primary_label"],
                    "observed_value": b["observed"]["primary_value"],
                    "observed_range": b["observed"].get("primary_range", []),
                    "unit": b["observed"]["unit"],
                }
                for b in benches
            ],
        })

    order_priority = {"PFR": 0, "CSTR": 1, "BR": 2, "EQUILIBRIUM": 3}
    environments.sort(key=lambda item: (0 if item["is_recommended"] else 1, -item["best_score"], order_priority.get(item["reactor_type"], 9)))
    rec_env = environments[0]
    total_benchmarks = len(list_benchmarks(product_id=spec.id))
    rec_summary = (
        f"'{spec.name_ko} ({spec.formula})' 생산에는 [{rec_env['short_ko']}] 환경을 1순위로 추천합니다 "
        f"(최적 모델: {rec_env['best_model_name']}, 적합도 {rec_env['best_score']:.1f}/100, "
        f"공개 문헌 벤치마크 {rec_env['benchmark_count']}건 / 제품 전체 {total_benchmarks}건). "
        f"{rec_env['why_choose']}"
    )

    return {
        "product": {
            "id": spec.id,
            "name_ko": spec.name_ko,
            "name_en": spec.name_en,
            "formula": spec.formula,
            "group": spec.group,
            "summary": spec.summary,
        },
        "recommended_reactor": spec.recommended_reactor,
        "total_benchmarks": total_benchmarks,
        "recommendation_summary": rec_summary,
        "environments": environments,
    }


def recommend_model(
    product_query: str,
    *,
    preference: str = "auto",
    reactor_type: str | None = None,
    library=None,
) -> dict[str, Any]:
    """Select and rank the best physical/kinetic/learned model for a product & reactor environment.

    ``preference`` can be:
      - ``"auto"``: balanced industrial best-practice (kinetics + benchmarks + library evidence)
      - ``"kinetics"``: prioritize detailed/catalytic/liquid-phase reaction kinetics
      - ``"equilibrium"``: prioritize thermodynamic equilibrium upper-bound screening
      - ``"gas_feed"`` / ``"naphtha"``: feedstock-specific environment preference

    ``reactor_type`` (optional) filters to a specific production environment:
      - ``"PFR"`` | ``"CSTR"`` | ``"BR"`` | ``"EQUILIBRIUM"``
    """
    spec = resolve_product(product_query)
    pref = (preference or "auto").strip().lower()
    if pref not in ("auto", "kinetics", "equilibrium", "gas_feed", "naphtha"):
        raise ValueError("preference는 auto, kinetics, equilibrium, gas_feed, naphtha 중 하나여야 합니다.")

    req_reactor = _normalize_reactor_type(reactor_type)
    available_reactors = _ordered_reactor_types_for(spec)
    if req_reactor is not None and req_reactor not in available_reactors:
        raise ValueError(
            f"'{spec.name_ko}' 모델은 현재 {req_reactor} 환경을 지원하지 않습니다. "
            f"지원 생산 환경: {', '.join(available_reactors)}"
        )

    ranked = []
    for entry in spec.candidate_models:
        model_id = entry["model_id"]
        model = get_model(model_id)
        model_rt = getattr(model, "reactor_type", "PFR")
        if req_reactor is not None and model_rt != req_reactor:
            continue

        schema = model.schema(product_id=spec.id)
        evidence = _library_evidence(library, spec.id, model_id)
        bench_ev = benchmark_evidence_for_model(spec.id, model_id, reactor_type=model_rt)

        specificity = float(entry["specificity_score"])  # max ~42
        fidelity = float(entry["fidelity_score"])        # max ~40

        env_bonus = 0.0
        reasons: list[str] = [entry["best_for"]]
        tags = set(entry.get("environment_tags", ()))
        if req_reactor is not None:
            env_bonus += 10.0 if model_rt == spec.recommended_reactor else 7.0
            reasons.append(f"선택하신 생산 환경({REACTOR_ENVIRONMENT_META[model_rt]['short_ko']})의 지배 방정식을 직접 해석합니다.")
            if pref == "gas_feed" and "gas_feed" in tags:
                env_bonus += 12.0
                reasons.append("에탄/가스 원료 환경에 직접 대응하는 모델입니다.")
            elif pref == "naphtha" and "naphtha" in tags:
                env_bonus += 12.0
                reasons.append("나프타 원료 환경에 직접 대응하는 모델입니다.")
        elif pref == "auto":
            if "auto" in tags:
                env_bonus += 10.0
                reasons.append("기본 상용 운전 환경에서 가장 높은 반응기 재현성을 제공합니다.")
            if model_rt == spec.recommended_reactor:
                env_bonus += 2.0
        elif pref == "kinetics":
            if schema["category"] in ("detailed_kinetics", "catalytic_kinetics", "liquid_phase_kinetics"):
                env_bonus += 14.0
                reasons.append("반응속도론 기반 적분/대수 모델로 체류시간·공간속도 효과를 직접 반영합니다.")
            else:
                env_bonus -= 6.0
        elif pref == "equilibrium":
            if schema["category"] == "thermodynamic_equilibrium":
                env_bonus += 24.0
                reasons.append("열역학 평형 상한 탐색 모드에 최적화된 빠른 평형 해법입니다.")
            else:
                env_bonus -= 4.0
        elif pref in ("gas_feed", "naphtha"):
            if pref in tags:
                env_bonus += 16.0
                reasons.append(f"선택한 원료 환경({pref})에 직접 대응하는 모델입니다.")

        # Public literature benchmark evidence bonus (max +6)
        bench_bonus = 0.0
        if bench_ev["exact_model_count"] > 0:
            bench_bonus = min(6.0, 3.5 + bench_ev["exact_model_count"] * 1.25)
            first_b = bench_ev["benchmarks"][0]
            reasons.append(
                f"동일 반응기({model_rt}) 공개 문헌 벤치마크 {bench_ev['exact_model_count']}건 확보 "
                f"(예: {first_b['title']})."
            )
        elif bench_ev["same_reactor_count"] > 0:
            bench_bonus = min(3.0, 1.5 + bench_ev["same_reactor_count"] * 0.75)
            reasons.append(f"동일 반응기 유형({model_rt}) 참고 문헌 {bench_ev['same_reactor_count']}건과 교차 대조 가능합니다.")

        # Internal library evidence bonus (max +10)
        lib_bonus = 0.0
        if evidence["has_approved_calibration"]:
            lib_bonus += 8.0
            reasons.append(f"내부 라이브러리 검증을 통과한 실측 보정 모델({evidence['approved_model_id']})이 연동되어 있습니다.")
        elif evidence["measured_count"] > 0:
            lib_bonus += min(5.0, 1.5 + evidence["measured_count"] * 0.2)
            reasons.append(f"내부 라이브러리에 관련 실측 자료 {evidence['measured_count']}건이 축적되어 있습니다.")
        if evidence["simulation_count"] > 0:
            lib_bonus += min(2.0, 0.5 + evidence["simulation_count"] * 0.1)
            reasons.append(f"내부 라이브러리에 기존 계산 이력 {evidence['simulation_count']}건이 보존되어 재사용할 수 있습니다.")

        total_score = round(min(100.0, max(0.0, specificity + fidelity + env_bonus + bench_bonus + lib_bonus)), 1)
        ranked.append({
            "model_id": model_id,
            "reactor_type": model_rt,
            "reactor_label": REACTOR_ENVIRONMENT_META[model_rt]["short_ko"],
            "name": schema["name"],
            "short_name": schema["short_name"],
            "category": schema["category"],
            "solver_summary": schema["solver_summary"],
            "reference": schema["reference"],
            "equation_summary": schema["equation_summary"],
            "score": total_score,
            "score_breakdown": {
                "product_specificity": round(specificity, 1),
                "physics_fidelity": round(fidelity, 1),
                "environment_fit": round(env_bonus, 1),
                "public_benchmark_evidence": round(bench_bonus, 1),
                "library_evidence": round(lib_bonus, 1),
            },
            "reasons": reasons,
            "benchmark_stats": {
                "exact_model_count": bench_ev["exact_model_count"],
                "same_reactor_count": bench_ev["same_reactor_count"],
                "product_total_count": bench_ev["product_total_count"],
            },
            "library_stats": evidence,
            "schema": schema,
        })

    ranked.sort(key=lambda item: (-item["score"], item["model_id"]))
    recommended = ranked[0]
    env_label = REACTOR_ENVIRONMENT_META[recommended["reactor_type"]]["short_ko"]

    return {
        "product": {
            "id": spec.id,
            "name_ko": spec.name_ko,
            "name_en": spec.name_en,
            "formula": spec.formula,
            "group": spec.group,
            "summary": spec.summary,
        },
        "preference": pref,
        "reactor_type": req_reactor or recommended["reactor_type"],
        "recommended_reactor": spec.recommended_reactor,
        "available_reactors": available_reactors,
        "recommended": recommended,
        "candidates": ranked,
        "selection_summary": (
            f"'{spec.name_ko} ({spec.formula})' · [{env_label}] 환경에서 [{recommended['short_name']}] 모델을 "
            f"최적 모델로 선택했습니다 (적합도 {recommended['score']:.1f}/100, 공개 문헌 {recommended['benchmark_stats']['exact_model_count']}건)."
        ),
    }
