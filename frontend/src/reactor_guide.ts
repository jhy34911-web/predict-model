/**
 * Beginner-friendly visual reactor & PFD equipment guide (KO default / EN switch).
 * Explains what PFR, CSTR, BR, Equilibrium, E-101 Feed Preheater, and Q-101 Quench
 * Skids actually are, how they work in plain language, and which industrial processes
 * (e.g., steam cracking, Haber-Bosch, SMR, LPMEOH, esterification) use each one.
 */

import { tr } from './i18n';

export type ReactorGuideCode = 'PFR' | 'CSTR' | 'BR' | 'EQUILIBRIUM';
export type GuideFocusCode = ReactorGuideCode | 'FEED' | 'QUENCH' | 'ALL';

type ProcessChip = {
  productId: string;
  labelKo: string;
  labelEn: string;
  noteKo: string;
  noteEn: string;
};

type ReactorGuideItem = {
  code: ReactorGuideCode;
  img: string;
  titleKo: string;
  titleEn: string;
  nicknameKo: string;
  nicknameEn: string;
  summaryKo: string;
  summaryEn: string;
  analogyKo: string;
  analogyEn: string;
  whenToPickKo: string[];
  whenToPickEn: string[];
  prosKo: string;
  prosEn: string;
  consKo: string;
  consEn: string;
  processes: ProcessChip[];
};

export const REACTOR_GUIDE_ITEMS: ReactorGuideItem[] = [
  {
    code: 'PFR',
    img: '/assets/equipment/pfr.jpg',
    titleKo: '관형·고정층 반응기 (PFR)',
    titleEn: 'Plug-Flow / Fixed-Bed Reactor (PFR)',
    nicknameKo: '일렬로 흐르는 파이프 공장',
    nicknameEn: 'Single-file tubular flow line',
    summaryKo: '원료가 긴 파이프(열분해 코일)나 촉매가 채워진 탑을 순서대로 통과하며 반응합니다. 앞뒤로 섞이지 않아(역혼합 없음) 전환율과 선택도가 가장 높습니다.',
    summaryEn: 'Feed flows sequentially through heated tubes or packed catalyst beds without back-mixing, maximizing conversion and intermediate selectivity.',
    analogyKo: '컨베이어 벨트처럼 먼저 들어간 원료가 먼저 반응해 나오는 연속 공정',
    analogyEn: 'Like a conveyor belt: first in, first reacted, first out.',
    whenToPickKo: [
      '대량 연속 생산이 필요한 석유화학·합성가스 주력 공정',
      '0.2~0.5초의 짧은 체류시간으로 과분해·부반응을 막아야 할 때',
      '고체 촉매를 고정층에 채워 단일 통과 수율을 높이고 싶을 때',
    ],
    whenToPickEn: [
      'Large-scale continuous petrochemical and syngas plants',
      'Short residence times (0.2–0.5 s) to prevent over-cracking or byproducts',
      'Packed solid-catalyst beds aiming for highest single-pass yield',
    ],
    prosKo: '동일 부피·촉매량에서 수율·선택도가 가장 우수',
    prosEn: 'Highest yield and selectivity per unit volume / catalyst',
    consKo: '발열·흡열이 크면 냉각/재가열 설비와 주기적 디코킹 필요',
    consEn: 'Requires inter-stage cooling/reheating and periodic decoking',
    processes: [
      { productId: 'ethylene', labelKo: '스팀 크래킹 (에틸렌)', labelEn: 'Steam Cracking (Ethylene)', noteKo: '초단 체류시간 관형로', noteEn: 'Ultra-short tube coil' },
      { productId: 'butadiene', labelKo: '1,3-부타디엔', labelEn: '1,3-Butadiene', noteKo: '나프타 크래킹 C4', noteEn: 'Naphtha C4 cut' },
      { productId: 'btx', labelKo: 'BTX 방향족', labelEn: 'BTX Aromatics', noteKo: 'Pygas 열분해', noteEn: 'Pygas aromatics' },
      { productId: 'ammonia', labelKo: '암모니아 (하버-보슈)', labelEn: 'Ammonia (Haber-Bosch)', noteKo: '고압 철 촉매 고정층', noteEn: 'HP Fe fixed bed' },
      { productId: 'hydrogen', labelKo: '수소 (SMR 개질)', labelEn: 'Hydrogen (SMR)', noteKo: 'Ni 촉매 관형 개질로', noteEn: 'Ni reformer tubes' },
      { productId: 'methanol', labelKo: '메탄올 (Lurgi 고정층)', labelEn: 'Methanol (Lurgi)', noteKo: '다관형 촉매층', noteEn: 'Multi-tubular bed' },
      { productId: 'propylene', labelKo: '프로필렌 (PDH 고정층)', labelEn: 'Propylene (PDH)', noteKo: 'Oleflex·Catofin', noteEn: 'Oleflex / Catofin' },
      { productId: 'styrene', labelKo: '스티렌 탈수소화', labelEn: 'Styrene (EB→SM)', noteKo: '진공 고정층', noteEn: 'Vacuum fixed bed' },
      { productId: 'meg', labelKo: 'MEG 열수화', labelEn: 'MEG Hydration', noteKo: 'DEG 부생 최소화', noteEn: 'Minimizes DEG' },
    ],
  },
  {
    code: 'CSTR',
    img: '/assets/equipment/cstr.jpg',
    titleKo: '연속 교반·유동층 반응기 (CSTR)',
    titleEn: 'Mixed Tank / Fluidized-Bed (CSTR)',
    nicknameKo: '계속 저어주는 균일 탱크',
    nicknameEn: 'Continuously stirred uniform vessel',
    summaryKo: '원료를 계속 넣고 빼면서 내부를 강하게 섞어, 탱크 안 어디든 온도와 농도가 출구와 똑같게 유지됩니다. 액상 교반조나 촉매가 떠다니는 유동층 공정에 씁니다.',
    summaryEn: 'Intense mixing keeps temperature and composition uniform everywhere inside (equal to the outlet), ideal for exothermic control and fluidized beds.',
    analogyKo: '큰 믹서기나 냄비를 계속 저어 온도를 일정하게 맞추는 연속 공정',
    analogyEn: 'Like a continuously stirred pot held at one uniform temperature.',
    whenToPickKo: [
      '강한 발열·흡열 때문에 내부 온도를 일정하게(등온) 잡아야 할 때',
      '촉매를 반응기 밖으로 순환시키며 연속 재생(유동층)해야 할 때',
      'PFR 대비 역혼합으로 인한 수율·선택도 손실을 비교하고 싶을 때',
    ],
    whenToPickEn: [
      'Strongly exothermic/endothermic reactions needing tight isothermal control',
      'Fluidized beds with continuous catalyst circulation & regeneration',
      'Benchmarking back-mixing yield/selectivity loss against PFR',
    ],
    prosKo: '온도 제어와 연속 촉매 재생이 쉽고 핫스팟(과열점) 방지',
    prosEn: 'Easy thermal control, avoids hot spots, allows catalyst regen',
    consKo: '역혼합 때문에 동일 촉매량 기준 PFR보다 전환율이 낮음',
    consEn: 'Back-mixing lowers conversion vs. PFR at equal catalyst mass',
    processes: [
      { productId: 'methanol', labelKo: '메탄올 슬러리 (LPMEOH)', labelEn: 'Methanol Slurry (LPMEOH)', noteKo: '발열 제어 기포탑', noteEn: 'Exothermic slurry' },
      { productId: 'propylene', labelKo: '유동층 PDH (FCDh)', labelEn: 'Fluidized PDH (FCDh)', noteKo: '연속 촉매 재생', noteEn: 'Continuous regen' },
      { productId: 'ethyl_acetate', labelKo: '초산에틸 연속 교반', labelEn: 'Ethyl Acetate CSTR', noteKo: '액상 혼합 공정', noteEn: 'Liquid mixed tank' },
      { productId: 'ammonia', labelKo: '암모니아 Berty 평가', labelEn: 'Ammonia Berty Test', noteKo: '무구배 촉매 시험', noteEn: 'Gradientless lab' },
    ],
  },
  {
    code: 'BR',
    img: '/assets/equipment/br.jpg',
    titleKo: '회분식 반응기 (BR · 배치)',
    titleEn: 'Batch Reactor / Autoclave (BR)',
    nicknameKo: '한 번에 넣고 끓이는 압력솥',
    nicknameEn: 'Charge, react, discharge autoclave',
    summaryKo: '원료를 한꺼번에 채우고 밀폐한 뒤, 일정 시간(분·시간) 동안 반응시키고 결과를 꺼내는 방식입니다. 시간 경과에 따른 수율 변화를 추적할 수 있습니다.',
    summaryEn: 'Reactants are charged all at once, held for a set reaction time, and then discharged — standard for time-course kinetics and small-batch production.',
    analogyKo: '요리할 재료를 압력솥에 넣고 타이머를 맞춰 완성한 뒤 꺼내는 방식',
    analogyEn: 'Like a pressure cooker: load, set the timer, unload when done.',
    whenToPickKo: [
      '초산에틸·정밀화학·의약 중간체 같은 소량 다품종 배치 생산',
      '실험실 오토클레이브에서 촉매 성능과 반응 시간을 시험할 때',
      '시간(t = 0 → 60분)에 따라 전환율이 어떻게 오르는지 보고 싶을 때',
    ],
    whenToPickEn: [
      'Multi-product, small-volume fine chemicals or esterifications',
      'Lab autoclave catalyst activity screening and kinetics studies',
      'Tracking conversion and byproduct buildup over reaction time',
    ],
    prosKo: '운전이 유연하고 설비가 단순하며 실험실 데이터 해석이 직관적',
    prosEn: 'Flexible, simple vessel, intuitive time-course lab kinetics',
    consKo: '장입·세척 대기 시간이 생겨 초대형 연속 공장 대비 생산량 한계',
    consEn: 'Charge/discharge/clean downtime limits massive throughput',
    processes: [
      { productId: 'ethyl_acetate', labelKo: '초산에틸 에스터화 (표준)', labelEn: 'Ethyl Acetate (Standard)', noteKo: '액상 산촉매 배치', noteEn: 'Acid liquid batch' },
      { productId: 'meg', labelKo: 'MEG 가압 회분 시험', labelEn: 'MEG Batch Test', noteKo: '시간별 EO→MEG', noteEn: 'Time-course EO→MEG' },
      { productId: 'methanol', labelKo: '메탄올 오토클레이브', labelEn: 'Methanol Autoclave', noteKo: '촉매 스크리닝', noteEn: 'Catalyst screening' },
      { productId: 'propylene', labelKo: 'PDH 회분 촉매 평가', labelEn: 'PDH Batch Eval', noteKo: '실험실 활성 비교', noteEn: 'Lab activity check' },
    ],
  },
  {
    code: 'EQUILIBRIUM',
    img: '/assets/equipment/equilibrium.jpg',
    titleKo: '열역학 평형 계산 (Equilibrium)',
    titleEn: 'Thermodynamic Equilibrium Limit',
    nicknameKo: '이론상 최대치 계산기 (설비 아님)',
    nicknameEn: 'Theoretical ceiling check (virtual)',
    summaryKo: '실제 탱크 모양이 아니라 “시간을 무한히 주면 물리적으로 최대 몇 %까지 나올까?”를 구하는 기준선입니다. 실제 반응기 수율은 항상 이 값 아래에서 결정됩니다.',
    summaryEn: 'Not a physical tank — computes the thermodynamic ceiling (infinite time, ΔG = 0). Real kinetic single-pass yields always sit below this bound.',
    analogyKo: '자동차의 실제 주행 속도(속도론) 전에 엔진의 이론상 최고 속도를 먼저 확인하는 것',
    analogyEn: 'Checking a car’s theoretical top speed before modeling real traffic.',
    whenToPickKo: [
      '공정 설계 초기, 온도·압력 조건의 가능 범위(창)를 0.1초 만에 볼 때',
      '현재 PFR/CSTR 수율이 열역학 한계에 얼마나 가까운지 비교할 때',
      '“목표 수율 70%가 물리적으로 가능한가?” 먼저 걸러내고 싶을 때',
    ],
    whenToPickEn: [
      'Fast (<0.1 s) early-stage T–P operating window feasibility checks',
      'Comparing how closely a real PFR/CSTR approaches equilibrium',
      'Ruling out physically impossible target yields before sizing equipment',
    ],
    prosKo: '계산이 매우 빠르고 촉매·형상과 무관한 절대 기준선 제공',
    prosEn: 'Ultra-fast upper bound independent of vessel geometry or catalyst',
    consKo: '촉매 속도·체류시간을 무시하므로 실제 설비 설계 값으로 직접 사용 불가',
    consEn: 'Ignores finite residence time and catalyst kinetics — not a sizing yield',
    processes: [
      { productId: 'ammonia', labelKo: '암모니아 평형 상한', labelEn: 'Ammonia Ceiling', noteKo: '압력·온도별 한계', noteEn: 'P–T limit' },
      { productId: 'methanol', labelKo: '메탄올 평형 상한', labelEn: 'Methanol Ceiling', noteKo: 'CO/CO₂ 동시평형', noteEn: 'CO/CO₂ eq.' },
      { productId: 'hydrogen', labelKo: 'SMR 수소 평형 (Gibbs)', labelEn: 'SMR H₂ (Gibbs)', noteKo: 'Cantera 최소화', noteEn: 'Cantera Gibbs' },
      { productId: 'styrene', labelKo: '스티렌 평형 상한', labelEn: 'Styrene Ceiling', noteKo: '진공·스팀 효과', noteEn: 'Vacuum/steam' },
    ],
  },
];

export const AUX_SKID_ITEMS = [
  {
    code: 'FEED' as const,
    tag: 'E-101 / V-101 · FEED',
    img: '/assets/equipment/feed_preheater.jpg',
    titleKo: '원료 예열·공급 스키드',
    titleEn: 'Feed Pump & Preheater Skid',
    descKo: '반응기에 들어가기 전 원료 유량, 입구 온도(T_in), 운전 압력(P), 스팀·수소 희석비를 맞춰 주는 앞단 설비입니다. PFD에서 클릭하면 운전 조건 입력창으로 이동합니다.',
    descEn: 'Conditions feed flow rate, inlet temperature (T_in), pressure (P), and steam/H₂ dilution ratios upstream of the reactor. Click on the PFD to jump to Operating Specs.',
  },
  {
    code: 'QUENCH' as const,
    tag: 'Q-101 · S-102',
    img: '/assets/equipment/quench_analyzer.jpg',
    titleKo: '급냉·분리·분석 스키드',
    titleEn: 'Quench, Separator & Analyzer Skid',
    descKo: '반응기 출구 생성물을 빠르게 식혀(급냉) 추가 부반응을 막고, 기체·액체를 분리하며 최종 수율과 질량수지 오차(%)를 계측하는 뒷단 설비입니다.',
    descEn: 'Rapidly quenches reactor effluent to stop side reactions, separates phases, and measures product yield and overall mass-balance closure error (%).',
  },
];

const QUICK_PICK_ROWS = [
  {
    qKo: '스팀 크래킹(에틸렌), 암모니아, 수소 SMR처럼 대량 연속 생산',
    qEn: 'Large continuous plants (steam cracking, NH₃, SMR H₂)',
    rec: 'PFR' as ReactorGuideCode,
    whyKo: '역혼합 없이 높은 전환율·선택도 확보',
    whyEn: 'No back-mixing → highest yield & selectivity',
  },
  {
    qKo: '발열이 매우 강해 온도를 일정하게 잡거나 촉매를 계속 재생',
    qEn: 'Strongly exothermic or continuous catalyst regen (fluidized bed)',
    rec: 'CSTR' as ReactorGuideCode,
    whyKo: '완전혼합으로 등온 제어 및 과열 방지',
    whyEn: 'Uniform temperature prevents hot spots',
  },
  {
    qKo: '초산에틸 등 액상 소량 생산, 시간(분)별 실험실 반응 추적',
    qEn: 'Small-batch liquid synthesis or lab time-course testing',
    rec: 'BR' as ReactorGuideCode,
    whyKo: '한 번에 넣고 시간에 따른 수율 변화 확인',
    whyEn: 'Tracks dynamic yield over batch time',
  },
  {
    qKo: '설비 설계 전에 “이 조건에서 최대 몇 %까지 가능하지?” 확인',
    qEn: 'Quick check: “What is the max theoretical yield at T, P?”',
    rec: 'EQUILIBRIUM' as ReactorGuideCode,
    whyKo: '무한 체류시간 기준 이론 상한값 계산',
    whyEn: 'Instant ΔG = 0 thermodynamic upper bound',
  },
];

const _esc = (v: unknown) =>
  String(v ?? '').replace(/[&<>"']/g, ch => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[ch]!));

/**
 * Product-specific one-line beginner explanation shown inside Step 2 reactor cards
 * and the contextual guide modal.
 */
export function getContextualReactorHint(reactorType: string, productId?: string): string {
  const rt = (reactorType || 'PFR').toUpperCase();
  const key = `${productId || ''}:${rt}`;
  const specific: Record<string, [string, string]> = {
    'ethylene:PFR': [
      '스팀 크래킹은 800~860°C에서 0.2~0.5초 만에 반응을 끝내야 과분해·코킹을 막기 때문에 관형로(PFR)가 표준입니다.',
      'Steam cracking finishes in 0.2–0.5 s at 800–860°C to avoid over-cracking and coke — making tubular PFR the industry standard.',
    ],
    'propylene:PFR': [
      '상용 PDH(Oleflex·Catofin)는 역혼합이 없는 고정층 PFR로 높은 프로필렌 선택도를 얻습니다.',
      'Commercial PDH (Oleflex/Catofin) relies on packed-bed PFRs to avoid back-mixing and maximize selectivity.',
    ],
    'propylene:CSTR': [
      '유동층 PDH(FCDh)처럼 촉매를 계속 순환·재생하며 등온으로 운전하는 공정을 모사합니다.',
      'Models fluidized-bed PDH (FCDh) with isothermal operation and continuous catalyst regeneration.',
    ],
    'propylene:BR': [
      '실험실 오토클레이브에서 시간에 따른 PDH 촉매 성능을 시험할 때 씁니다.',
      'Used for lab autoclave time-course PDH catalyst activity screening.',
    ],
    'ammonia:PFR': [
      '하버-보슈 합성탑은 고압(150~250 bar) 철 촉매 고정층(PFR)으로 운전하는 것이 세계 표준입니다.',
      'Commercial Haber-Bosch converters use high-pressure (150–250 bar) multi-bed iron PFRs.',
    ],
    'ammonia:CSTR': [
      'Berty 무구배 실험기처럼 완전혼합 조건을 모사하며, 암모니아 저해 때문에 PFR보다 수율이 낮게 나옵니다.',
      'Models gradientless Berty lab CSTRs; strong NH₃ product inhibition lowers yield vs. PFR.',
    ],
    'methanol:PFR': [
      'Lurgi/ICI 상용 메탄올 공장은 발열을 식히는 다관형 고정층(PFR)을 표준으로 사용합니다.',
      'Commercial Lurgi/ICI plants use cooled multi-tubular fixed-bed PFRs.',
    ],
    'methanol:CSTR': [
      'CO가 많은 합성가스의 강한 발열을 오일 슬러리로 안정 제어하는 LPMEOH™ 기포탑을 모사합니다.',
      'Models the LPMEOH™ slurry bubble column where mineral oil tightly controls syngas exotherm.',
    ],
    'hydrogen:PFR': [
      '상용 SMR 수소 생산은 복사 열을 받는 Ni 촉매 관형 개질로(PFR)에서 수행됩니다.',
      'Commercial SMR hydrogen plants run inside fired Ni-catalyst tubular reformer PFRs.',
    ],
    'styrene:PFR': [
      '에틸벤젠 탈수소화는 진공·스팀 희석 조건의 고정층 촉매 반응기(PFR)가 표준입니다.',
      'Ethylbenzene dehydrogenation runs commercially in vacuum steam-diluted fixed-bed PFRs.',
    ],
    'ethyl_acetate:BR': [
      '초산에틸 에스터화는 산촉매와 액상 원료를 넣고 끓이는 회분식(BR)이 실험실·소량 생산의 대표 공정입니다.',
      'Acid-catalyzed Fischer esterification in a batch vessel (BR) is the classic lab and small-batch route.',
    ],
    'ethyl_acetate:CSTR': [
      '연속 생산 시 다단 교반 탱크(CSTR)로 운전할 때의 정상상태 수율을 비교합니다.',
      'Evaluates steady-state yield when operating continuous stirred esterification tanks (CSTR).',
    ],
    'ethyl_acetate:PFR': [
      '고체산 촉매를 채운 관형 반응기(PFR)로 역혼합 없이 통과시킬 때의 수율입니다.',
      'Predicts single-pass yield in a solid-acid packed tubular reactor (PFR) with no back-mixing.',
    ],
    'meg:PFR': [
      'EO 수화는 PFR에서 진행해야 중간 생성물(MEG)이 다시 EO와 반응해 DEG 부생이 늘어나는 것을 막을 수 있습니다.',
      'PFR prevents back-mixing so MEG doesn’t react further with EO into unwanted DEG byproduct.',
    ],
    'meg:CSTR': [
      'CSTR에서는 역혼합 때문에 MEG가 DEG로 더 많이 넘어가므로 PFR 대비 선택도가 떨어집니다.',
      'Back-mixing in CSTR promotes secondary MEG→DEG formation, lowering MEG selectivity vs. PFR.',
    ],
    'meg:BR': [
      '가압 회분식 오토클레이브에서 시간에 따른 EO→MEG→DEG 전환 추이를 보여줍니다.',
      'Tracks time-dependent EO → MEG → DEG conversion in a pressurized batch autoclave.',
    ],
  };
  if (specific[key]) return tr(specific[key][0], specific[key][1]);
  const fallback: Record<string, [string, string]> = {
    PFR: ['일렬로 흐르며 섞이지 않아 수율과 선택도가 높은 대표 연속 반응기입니다.', 'Sequential plug-flow reactor minimizing back-mixing for high yield.'],
    CSTR: ['계속 저어주는 균일 혼합 방식으로 온도 제어와 유동층 재생에 유리합니다.', 'Well-mixed continuous vessel ideal for thermal control and fluidized beds.'],
    BR: ['원료를 한꺼번에 넣고 시간별로 반응시키는 배치(압력솥) 방식입니다.', 'Batch autoclave charging everything once and tracking yield over time.'],
    EQUILIBRIUM: ['실제 설비가 아니라 물리적으로 도달 가능한 이론 최대 수율(상한)을 계산합니다.', 'Not a physical vessel — computes the theoretical thermodynamic ceiling (ΔG = 0).'],
  };
  const pair = fallback[rt] || fallback.PFR;
  return tr(pair[0], pair[1]);
}

/** Compact beginner callout strip placed inside each Step 2 environment card. */
export function renderReactorQuickTip(reactorType: string, productId?: string): string {
  const code = (reactorType || 'PFR').toUpperCase();
  const item = REACTOR_GUIDE_ITEMS.find(i => i.code === code);
  const nickname = item ? tr(item.nicknameKo, item.nicknameEn) : '';
  const hint = getContextualReactorHint(code, productId);
  return `
    <div class="rg-inline-tip">
      <div class="rg-inline-tip-head">
        <strong>💡 ${tr('쉽게 이해하기', 'In Plain English')}${nickname ? ` · ${_esc(nickname)}` : ''}</strong>
        <button type="button" class="rg-mini-link" data-open-guide="${_esc(code)}">${tr('자세히 →', 'Details →')}</button>
      </div>
      <p>${_esc(hint)}</p>
    </div>`;
}

/** Full visual Reactor Field Guide section rendered in Step 1 (Launcher). */
export function renderReactorGuideSection(): string {
  return `
    <section class="panel section rg-section" id="reactor-guide">
      <div class="panel-head">
        <div>
          <h2>${tr('반응기 · 설비 도감 — 어떤 반응기를 골라야 할까요?', 'Reactor & Equipment Guide — Which One Should I Pick?')}</h2>
          <small>${tr('BEGINNER FIELD GUIDE · 이미지별 원리 · 실제 상용 공정 예시 (칩 클릭 시 바로 이동)', 'BEGINNER FIELD GUIDE · HOW EACH VESSEL WORKS & REAL-WORLD EXAMPLES')}</small>
        </div>
        <button type="button" class="button sm" data-open-guide="ALL">${tr('팝업으로 비교 보기', 'Open Guide Modal')}</button>
      </div>
      <div class="section-body">
        <div class="rg-quick-table-wrap">
          <div class="rg-quick-title">${tr('30초 선택 치트시트', '30-Second Selector Cheat Sheet')}</div>
          <table class="rg-quick-table">
            <thead>
              <tr>
                <th>${tr('어떤 상황 / 공정인가요?', 'Your Process Goal')}</th>
                <th>${tr('추천 유형', 'Recommended')}</th>
                <th>${tr('핵심 이유', 'Why It Works')}</th>
              </tr>
            </thead>
            <tbody>
              ${QUICK_PICK_ROWS.map(row => `
                <tr>
                  <td>${tr(row.qKo, row.qEn)}</td>
                  <td><button type="button" class="reactor-tag reactor-${row.rec} rg-tag-btn" data-open-guide="${row.rec}">${row.rec === 'EQUILIBRIUM' ? tr('평형', 'Equilibrium') : row.rec}</button></td>
                  <td>${tr(row.whyKo, row.whyEn)}</td>
                </tr>`).join('')}
            </tbody>
          </table>
        </div>

        <div class="rg-card-grid">
          ${REACTOR_GUIDE_ITEMS.map(item => `
            <article class="rg-card rg-card-${item.code.toLowerCase()}">
              <div class="rg-card-media">
                <img src="${item.img}" alt="${_esc(tr(item.titleKo, item.titleEn))}" loading="lazy" />
                <span class="reactor-tag reactor-${item.code} rg-media-badge">${item.code === 'EQUILIBRIUM' ? tr('평형 (가상)', 'Equilibrium') : item.code}</span>
              </div>
              <div class="rg-card-body">
                <h3>${_esc(tr(item.titleKo, item.titleEn))}</h3>
                <div class="rg-nickname">“${_esc(tr(item.nicknameKo, item.nicknameEn))}”</div>
                <p class="rg-summary">${_esc(tr(item.summaryKo, item.summaryEn))}</p>
                <div class="rg-analogy"><span>${tr('쉬운 비유', 'Analogy')}</span> ${_esc(tr(item.analogyKo, item.analogyEn))}</div>
                <ul class="rg-list">
                  ${(tr('ko', 'en') === 'en' ? item.whenToPickEn : item.whenToPickKo).map(pt => `<li>${_esc(pt)}</li>`).join('')}
                </ul>
                <div class="rg-procon">
                  <div class="rg-pro"><strong>${tr('장점', 'Pro')}</strong> ${_esc(tr(item.prosKo, item.prosEn))}</div>
                  <div class="rg-con"><strong>${tr('주의', 'Watch out')}</strong> ${_esc(tr(item.consKo, item.consEn))}</div>
                </div>
                <div class="rg-process-chips">
                  <span class="rg-chips-label">${tr('이 반응기를 쓰는 대표 공정 (클릭 시 이동)', 'Common processes (click to open)')}</span>
                  <div class="rg-chips-row">
                    ${item.processes.map(pc => `
                      <button type="button" class="rg-proc-chip" data-guide-product="${_esc(pc.productId)}" title="${_esc(tr(pc.noteKo, pc.noteEn))}">
                        ${_esc(tr(pc.labelKo, pc.labelEn))}
                      </button>`).join('')}
                  </div>
                </div>
              </div>
            </article>
          `).join('')}
        </div>

        <div class="rg-aux-strip">
          <div class="rg-aux-head">${tr('흐름도(PFD) 앞뒤에 보이는 보조 설비 안내', 'Upstream & Downstream Equipment Shown on the PFD')}</div>
          <div class="rg-aux-grid">
            ${AUX_SKID_ITEMS.map(sk => `
              <div class="rg-aux-card">
                <img src="${sk.img}" alt="${_esc(tr(sk.titleKo, sk.titleEn))}" loading="lazy" />
                <div>
                  <span class="rg-aux-tag">${_esc(sk.tag)}</span>
                  <strong>${_esc(tr(sk.titleKo, sk.titleEn))}</strong>
                  <p>${_esc(tr(sk.descKo, sk.descEn))}</p>
                </div>
              </div>
            `).join('')}
          </div>
        </div>
      </div>
    </section>`;
}

/** Interactive modal usable from ANY step (especially Step 3 PFD). */
export function renderReactorGuideModal(
  open: boolean,
  focusCode: GuideFocusCode,
  activeProductId?: string,
  activeProductLabel?: string,
): string {
  if (!open) return '';
  const tabs: { code: GuideFocusCode; label: string }[] = [
    { code: 'ALL', label: tr('전체 비교', 'Compare All') },
    { code: 'PFR', label: 'PFR' },
    { code: 'CSTR', label: 'CSTR' },
    { code: 'BR', label: 'BR' },
    { code: 'EQUILIBRIUM', label: tr('평형 (Equilibrium)', 'Equilibrium') },
    { code: 'FEED', label: 'E-101 Feed' },
    { code: 'QUENCH', label: 'Q-101 Quench' },
  ];

  const renderFocusBody = () => {
    if (focusCode === 'FEED' || focusCode === 'QUENCH') {
      const sk = AUX_SKID_ITEMS.find(s => s.code === focusCode)!;
      return `
        <div class="rg-modal-detail">
          <img class="rg-modal-hero-img" src="${sk.img}" alt="${_esc(tr(sk.titleKo, sk.titleEn))}" />
          <div>
            <span class="rg-aux-tag">${_esc(sk.tag)}</span>
            <h4>${_esc(tr(sk.titleKo, sk.titleEn))}</h4>
            <p class="rg-summary">${_esc(tr(sk.descKo, sk.descEn))}</p>
          </div>
        </div>`;
    }

    if (focusCode !== 'ALL') {
      const item = REACTOR_GUIDE_ITEMS.find(i => i.code === focusCode) || REACTOR_GUIDE_ITEMS[0];
      const ctxHint = activeProductId ? getContextualReactorHint(item.code, activeProductId) : '';
      return `
        <div class="rg-modal-detail">
          <img class="rg-modal-hero-img" src="${item.img}" alt="${_esc(tr(item.titleKo, item.titleEn))}" />
          <div>
            <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;margin-bottom:6px">
              <span class="reactor-tag reactor-${item.code}">${item.code === 'EQUILIBRIUM' ? tr('평형', 'Equilibrium') : item.code}</span>
              <span class="rg-nickname">“${_esc(tr(item.nicknameKo, item.nicknameEn))}”</span>
            </div>
            <h4>${_esc(tr(item.titleKo, item.titleEn))}</h4>
            ${ctxHint && activeProductLabel ? `<div class="rg-context-banner"><strong>${_esc(activeProductLabel)} ${tr('기준 설명', 'Context')}:</strong> ${_esc(ctxHint)}</div>` : ''}
            <p class="rg-summary">${_esc(tr(item.summaryKo, item.summaryEn))}</p>
            <div class="rg-analogy"><span>${tr('쉬운 비유', 'Analogy')}</span> ${_esc(tr(item.analogyKo, item.analogyEn))}</div>
            <ul class="rg-list">
              ${(tr('ko', 'en') === 'en' ? item.whenToPickEn : item.whenToPickKo).map(pt => `<li>${_esc(pt)}</li>`).join('')}
            </ul>
            <div class="rg-procon" style="margin-top:8px">
              <div class="rg-pro"><strong>${tr('장점', 'Pro')}</strong> ${_esc(tr(item.prosKo, item.prosEn))}</div>
              <div class="rg-con"><strong>${tr('주의', 'Watch out')}</strong> ${_esc(tr(item.consKo, item.consEn))}</div>
            </div>
            <div class="rg-process-chips" style="margin-top:10px">
              <span class="rg-chips-label">${tr('대표 사용 공정 (클릭 시 이동)', 'Typical processes (click to open)')}</span>
              <div class="rg-chips-row">
                ${item.processes.map(pc => `
                  <button type="button" class="rg-proc-chip" data-guide-product="${_esc(pc.productId)}" title="${_esc(tr(pc.noteKo, pc.noteEn))}">
                    ${_esc(tr(pc.labelKo, pc.labelEn))}
                  </button>`).join('')}
              </div>
            </div>
          </div>
        </div>`;
    }

    return `
      <div class="rg-quick-table-wrap" style="margin-bottom:14px">
        <table class="rg-quick-table">
          <thead>
            <tr>
              <th>${tr('어떤 상황 / 공정인가요?', 'Your Process Goal')}</th>
              <th>${tr('추천 유형', 'Recommended')}</th>
              <th>${tr('핵심 이유', 'Why It Works')}</th>
            </tr>
          </thead>
          <tbody>
            ${QUICK_PICK_ROWS.map(row => `
              <tr>
                <td>${tr(row.qKo, row.qEn)}</td>
                <td><button type="button" class="reactor-tag reactor-${row.rec} rg-tag-btn" data-guide-tab="${row.rec}">${row.rec === 'EQUILIBRIUM' ? tr('평형', 'Equilibrium') : row.rec}</button></td>
                <td>${tr(row.whyKo, row.whyEn)}</td>
              </tr>`).join('')}
          </tbody>
        </table>
      </div>
      <div class="rg-modal-grid">
        ${REACTOR_GUIDE_ITEMS.map(item => `
          <button type="button" class="rg-modal-mini" data-guide-tab="${item.code}">
            <img src="${item.img}" alt="${_esc(tr(item.titleKo, item.titleEn))}" />
            <div>
              <span class="reactor-tag reactor-${item.code}">${item.code === 'EQUILIBRIUM' ? tr('평형', 'Equilibrium') : item.code}</span>
              <strong>${_esc(tr(item.nicknameKo, item.nicknameEn))}</strong>
              <small>${_esc(item.processes.slice(0, 3).map(pc => tr(pc.labelKo, pc.labelEn)).join(' · '))}</small>
            </div>
          </button>
        `).join('')}
      </div>`;
  };

  return `
    <div class="cmd-backdrop" id="guide-backdrop" role="dialog" aria-modal="true" aria-label="${tr('반응기 및 공정 설비 가이드', 'Reactor and equipment guide')}">
      <div class="rg-modal">
        <div class="settings-head">
          <div>
            <h3>${tr('반응기 · 설비 알기 쉬운 가이드', 'Plain-Language Reactor & Equipment Guide')}</h3>
            <small>${tr('스팀 크래킹·암모니아·메탄올·초산에틸 등 실제 공정 기준으로 설명합니다', 'Explains which reactor vessel matches real chemical processes')}</small>
          </div>
          <button type="button" class="cmd-close" id="guide-close-btn" aria-label="${tr('닫기', 'Close')}">ESC</button>
        </div>
        <div class="rg-tabs" role="tablist">
          ${tabs.map(t => `<button type="button" class="rg-tab-btn ${focusCode === t.code ? 'active' : ''}" role="tab" aria-selected="${focusCode === t.code}" data-guide-tab="${t.code}">${_esc(t.label)}</button>`).join('')}
        </div>
        <div class="rg-modal-body">
          ${renderFocusBody()}
        </div>
        <div class="settings-foot">
          <span class="eng-micro-note" style="margin-right:auto">${tr('팁: 잘 모르겠으면 1단계에서 물질을 고르세요 — 추천 1순위 반응기가 자동으로 선택됩니다.', 'Tip: Not sure? Pick your chemical in Step 1 and the #1 reactor is ranked automatically.')}</span>
          <button type="button" class="button primary sm" id="guide-done-btn">${tr('닫기', 'Done')}</button>
        </div>
      </div>
    </div>`;
}
