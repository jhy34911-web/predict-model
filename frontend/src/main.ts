import './styles.css';
import './platform.css';
import './studio.css';
import { renderLibrarySection, bindLibrarySection, refreshLibrary } from './library';
import {
  applyPrefsToDom,
  DEFAULT_PREFS,
  envRationale,
  envRecSummary,
  envTradeoff,
  loadPrefs,
  productGroup,
  productName,
  productSummary,
  renderSettingsModal,
  setPrefs,
  tr,
  translateFieldLabel,
  tx,
  type Decimals,
  type Density,
  type Lang,
  type Theme,
  type UserPrefs,
} from './i18n';
import {
  buildCurlSnippet,
  buildPythonSnippet,
  copyToClipboard,
  downloadCsv,
  renderCaseStudyPanel,
  renderCommandPalette,
  renderDesignSpecPanel,
  renderHmbUtilities,
  renderRecycleLoopPanel,
  renderScenarioBoard,
  type PaletteItem,
  type PinnedScenario,
  type PinnedTrainMeta,
} from './engineering';
import {
  renderReactorGuideModal,
  renderReactorGuideSection,
  renderReactorQuickTip,
  type GuideFocusCode,
} from './reactor_guide';

type Json = Record<string, any>;
type ProductSummary = {
  id: string; name_ko: string; name_en: string; formula: string; group: string; summary: string;
  aliases: string[]; recommended_reactor: string; reactor_types: string[]; benchmark_count: number;
  candidate_count: number; recommended_model_id: string; recommended_model_name: string;
  recommended_score: number; library_records: number;
};
type EnvironmentBenchmark = {
  id: string; title: string; model_id: string; data_type: string; citation: string;
  doi_or_url: string; environment_summary: string; observed_label: string;
  observed_value: number; observed_range: number[]; unit: string;
};
type ProductionEnvironment = {
  reactor_type: string; is_recommended: boolean; name_ko: string; short_ko: string; name_en: string;
  equation_form: string; mixing_regime: string; why_choose: string; tradeoffs: string;
  typical_processes: string; best_model_id: string; best_model_name: string; best_score: number;
  candidate_models: { model_id: string; short_name: string; score: number; solver_summary: string; best_for: string }[];
  benchmark_count: number; public_benchmarks: EnvironmentBenchmark[];
};
type EnvironmentCatalog = {
  product: { id: string; name_ko: string; name_en: string; formula: string; group: string; summary: string };
  recommended_reactor: string; total_benchmarks: number; recommendation_summary: string;
  environments: ProductionEnvironment[];
};
type ParameterField = { key: string; label: string; unit: string; type: 'number' | 'select'; options?: { value: string; label: string }[] };
type ModelSchema = {
  model_id: string; reactor_type?: string; name: string; short_name: string; category: string; supported_products: string[];
  solver_summary: string; reference: string; equation_summary: string; supports_composition: boolean;
  uses_legacy_naphtha_workbench?: boolean; defaults: Record<string, number | string>;
  default_composition: Record<string, number>; bounds: Record<string, { min: number; max: number }>;
  feed_components: { id: string; label: string; molecular_weight_kg_kmol: number }[];
  parameter_fields: ParameterField[]; limitations: string[];
};
type CandidateModel = {
  model_id: string; reactor_type: string; reactor_label?: string; name: string; short_name: string; category: string;
  solver_summary: string; reference: string; equation_summary: string; score: number;
  score_breakdown: Record<string, number>; reasons: string[];
  benchmark_stats?: { exact_model_count: number; same_reactor_count: number; product_total_count: number };
  library_stats: Json; schema: ModelSchema;
};
type Recommendation = {
  product: { id: string; name_ko: string; name_en: string; formula: string; group: string; summary: string };
  preference: string; reactor_type: string; recommended_reactor: string; available_reactors: string[];
  recommended: CandidateModel; candidates: CandidateModel[]; selection_summary: string;
};

const PREFERENCE_OPTIONS = [
  { value: 'auto', label: '자동 최적 추천 (권장)' },
  { value: 'kinetics', label: '상세·촉매·액상 속도론 우선' },
  { value: 'equilibrium', label: '열역학 평형 상한 빠른 탐색' },
  { value: 'naphtha', label: '나프타 크래킹 원료 환경' },
  { value: 'gas_feed', label: '에탄/LPG 가스 원료 환경' },
];

const state = {
  view: 'launcher' as 'launcher' | 'environment' | 'workbench',
  products: [] as ProductSummary[],
  queryInput: '',
  preference: 'auto',
  launcherError: '',
  launcherBusy: false,

  // Step 2: Production environment selection
  envData: null as EnvironmentCatalog | null,
  selectedReactorType: '' as string,

  // Step 3: Workbench
  recommendation: null as Recommendation | null,
  activeModelId: '',
  activeSchema: null as ModelSchema | null,
  params: {} as Record<string, number | string>,
  composition: {} as Record<string, number>,
  result: null as Json | null,
  baseline: null as Json | null,
  lastCalculated: '',
  error: '',
  busy: false,

  sweepVariable: '',
  sweepValues: '',
  sweep: null as Json | null,
  sweepSignature: '',
  sweepError: '',
  sweepBusy: false,

  // Natural-language prompt command console
  promptInput: '',
  promptBusy: false,
  promptError: '',
  promptNotice: '',
  promptHistory: [] as Json[],
  promptExamples: [
    { label: '단일 수율 예측', label_en: 'Single Yield Predict', prompt: '암모니아 200bar 450도에서 수율 예측해줘', prompt_en: 'Ammonia 200 bar 450 C yield' },
    { label: 'CSTR 슬러리 예측', label_en: 'CSTR Slurry Yield', prompt: '메탄올 CSTR로 60bar 250도 수율 계산해줘', prompt_en: 'Methanol CSTR 60 bar 250 C yield' },
    { label: 'PFR vs CSTR 비교', label_en: 'Compare PFR vs CSTR', prompt: 'MEG PFR이랑 CSTR 비교해줘', prompt_en: 'Compare MEG PFR and CSTR' },
    { label: '압력 민감도 스윕', label_en: 'Pressure Sweep', prompt: '암모니아 압력 100, 150, 200 bar로 민감도 비교해줘', prompt_en: 'Ammonia pressure 100, 150, 200 bar sweep' },
    { label: '생산 환경 추천', label_en: 'Recommend Reactor', prompt: '초산에틸은 어떤 반응기 환경에서 생산하는게 좋아?', prompt_en: 'Best reactor for ethyl acetate?' },
    {
      label: '실측 등록 + 지속 학습 (양식)',
      label_en: 'Log Measurement + Retrain (Template)',
      prompt: '초산에틸 BR 75도 60분 실측 수율 <실측값>% 그룹 <실험군ID>로 등록하고 재학습해줘',
      prompt_en: 'Record ethyl acetate BR 75°C 60 min measured yield <value> wt% group <group_id> and retrain',
      fillOnly: true,
      hint: '실측 등록 양식을 입력창에 채웠습니다. <실측값>과 <실험군ID>를 실제 측정값으로 수정한 뒤 「명령 실행」을 누르세요 (예시 버튼 클릭만으로는 DB에 저장되지 않습니다).',
      hint_en: 'Template filled without mutating the DB. Replace <value> and <group_id> with real measurements before clicking Execute.',
    },
    { label: '논문 정확도 테스트 결과', label_en: 'Literature CV Report', prompt: '공개 논문 정확도 테스트 결과 보여줘', prompt_en: 'Show literature accuracy report' },
    {
      label: '공개 논문 데이터 학습 (입력)',
      label_en: 'Train on Literature Data (Template)',
      prompt: '공개 논문 데이터 불러와서 학습해줘',
      prompt_en: 'Load literature dataset and train',
      fillOnly: true,
      hint: '공개 논문 데이터 학습 명령을 입력창에 채웠습니다. 실제 라이브러리에 검증된 논문 실측 89건을 적재·학습하려면 「명령 실행」을 누르세요.',
      hint_en: 'Command filled. Click Execute to import verified peer-reviewed experimental records and run LOGO-CV continual learning.',
    },
    { label: '지속 학습 현황', label_en: 'Continual Learning Status', prompt: '지속 학습 상태랑 보정 모델 현황 알려줘', prompt_en: 'Continual learning status' },
  ] as { label: string; label_en?: string; prompt: string; prompt_en?: string; fillOnly?: boolean; hint?: string; hint_en?: string }[],

  // Multi-model continual self-learning panel
  continualStatus: null as Json | null,
  literatureReport: null as Json | null,
  quickMeasYield: '',
  quickMeasGroup: 'plant_campaign_1',
  quickMeasSource: 'workbench_plant_measurement',
  quickMeasBusy: false,
  quickMeasNotice: '',
  quickMeasError: '',

  // Compute accelerator (GPU / CPU) settings & detection
  computeStatus: null as Json | null,
  computeBusy: false,
  computeError: '',
  computeNotice: '',
  computeBenchmark: null as Json | null,
  llmEnabledInput: false,
  llmUrlInput: 'http://127.0.0.1:11434',
  llmModelInput: 'qwen2.5:7b',

  // Multi-reactor Plant Train Builder (1–12 units, Parallel or Series)
  trainTopology: 'parallel' as 'parallel' | 'series',
  trainFeedMode: 'per_unit_base' as 'per_unit_base' | 'split_total',
  trainUnits: [{ tag: 'R-101A', status: 'online' as 'online' | 'standby', temp_delta_c: 0, load_pct: 100 }],
  selectedUnitIndex: 0,
  trainResult: null as Json | null,
  trainResultSignature: '',
  trainBusy: false,
  trainError: '',

  // Modern 21st-century engineering analysis state
  showAllSpecies: false,
  designSpecTargetMetric: '',
  designSpecTargetValue: '',
  designSpecManipVar: '',
  designSpecMin: '',
  designSpecMax: '',
  designSpecTol: '0.05',
  designSpecResult: null as Json | null,
  designSpecSignature: '',
  designSpecBusy: false,
  designSpecError: '',

  caseStudyVarX: '',
  caseStudyValuesX: '',
  caseStudyVarY: '',
  caseStudyValuesY: '',
  caseStudyTargetMetric: '',
  caseStudyObjective: 'maximize' as 'maximize' | 'minimize',
  caseStudyResult: null as Json | null,
  caseStudySignature: '',
  caseStudyBusy: false,
  caseStudyError: '',

  recycleSepEff: '98',
  recyclePurgeFrac: '5',
  recycleResult: null as Json | null,
  recycleSignature: '',
  recycleBusy: false,
  recycleError: '',

  scenarios: [] as PinnedScenario[],
  scenarioNotice: '',
  snippetMode: 'none' as 'none' | 'python' | 'curl',

  paletteOpen: false,
  paletteQuery: '',
  settingsOpen: false,
  guideOpen: false,
  guideFocus: 'ALL' as GuideFocusCode,
  prefs: { ...DEFAULT_PREFS } as UserPrefs,

  // Naphtha-specific verification & experimental diagnostic
  firstCatalog: null as Json | null,
  firstResult: null as Json | null,
  firstError: '',
  firstBusy: false,
  firstParams: { temperature_c: 850, volume_m3: 0.1, volumetric_flow_m3_s: 0.5 } as Json,
  report: null as Json | null,
  reportError: '',
};

const app = document.querySelector<HTMLDivElement>('#app')!;
const escape = (value: unknown) => String(value ?? '').replace(/[&<>"']/g, ch => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[ch]!));
const finite = (value: unknown): value is number => typeof value === 'number' && Number.isFinite(value);
const fixed = (value: unknown, digits?: number) => {
  const d = digits ?? state.prefs.decimals;
  return finite(value) ? value.toLocaleString('en-US', { minimumFractionDigits: d, maximumFractionDigits: d }) : '—';
};
const scientific = (value: unknown, digits = 3) => finite(value) ? (value === 0 ? '0' : value.toExponential(digits)) : '—';
function equipmentImageFor(rt: string): string {
  const code = (rt || 'PFR').toUpperCase();
  if (code === 'CSTR') return '/assets/equipment/cstr.jpg';
  if (code === 'BR') return '/assets/equipment/br.jpg';
  if (code === 'EQUILIBRIUM') return '/assets/equipment/equilibrium.jpg';
  return '/assets/equipment/pfr.jpg';
}
const icon = (name: string) => {
  const paths: Record<string, string> = {
    download: '<path d="M12 3v12m-4-4 4 4 4-4M5 16v4h14v-4"/>',
    play: '<path d="m8 5 11 7-11 7z"/>',
    compare: '<path d="M5 5h5v14H5zM14 10h5v9h-5z"/>',
    info: '<circle cx="12" cy="12" r="9"/><path d="M12 11v6m0-10v.1"/>',
    check: '<path d="m5 12 4 4L19 6"/>',
    flask: '<path d="M9 3h6m-5 0v7L4 20h16l-6-10V3M7 15h10"/>',
    search: '<circle cx="11" cy="11" r="7"/><path d="m20 20-3.5-3.5"/>',
    back: '<path d="M19 12H5m6-6-6 6 6 6"/>',
    spark: '<path d="m12 3 2.2 6.8L21 12l-6.8 2.2L12 21l-2.2-6.8L3 12l6.8-2.2z"/>',
    sliders: '<path d="M4 21v-7M4 10V3M12 21v-9M12 8V3M20 21v-5M20 12V3M2 14h4M10 8h4M18 16h4"/>',
    cpu: '<rect x="6" y="6" width="12" height="12" rx="2"/><path d="M9 2v4m6-4v4M9 18v4m6-4v4M2 9h4m-4 6h4m12-6h4m-4 6h4"/>',
    settings: '<circle cx="12" cy="12" r="3"/><path d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 1 1-2.83 2.83l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 1 1-4 0v-.09a1.65 1.65 0 0 0-1-1.51 1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 1 1-2.83-2.83l.06-.06a1.65 1.65 0 0 0 .33-1.82 1.65 1.65 0 0 0-1.51-1H3a2 2 0 1 1 0-4h.09a1.65 1.65 0 0 0 1.51-1 1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 1 1 2.83-2.83l.06.06a1.65 1.65 0 0 0 1.82.33h.09a1.65 1.65 0 0 0 1-1.51V3a2 2 0 1 1 4 0v.09a1.65 1.65 0 0 0 1 1.51 1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 1 1 2.83 2.83l-.06.06a1.65 1.65 0 0 0-.33 1.82v.09a1.65 1.65 0 0 0 1.51 1H21a2 2 0 1 1 0 4h-.09a1.65 1.65 0 0 0-1.51 1z"/>',
  };
  return `<svg class="icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${paths[name] || paths.info}</svg>`;
};

async function request(path: string, body?: unknown, method?: 'GET' | 'POST' | 'PATCH'): Promise<Json> {
  const controller = new AbortController();
  const slowPaths = ['/api/platform/plant-train', '/api/platform/learning/import-literature', '/api/platform/learning/train', '/api/platform/case-study'];
  const timeout = window.setTimeout(() => controller.abort(), slowPaths.includes(path) ? 260000 : 70000);
  try {
    const httpMethod = method || (body === undefined ? 'GET' : 'POST');
    const response = await fetch(path, {
      method: httpMethod,
      headers: body === undefined ? {} : { 'Content-Type': 'application/json' },
      body: body === undefined ? undefined : JSON.stringify(body),
      signal: controller.signal,
    });
    let payload: Json;
    try { payload = await response.json(); } catch { throw new Error(tr(`서버 응답을 읽지 못했습니다 (${response.status}).`, `Failed to parse server response (${response.status}).`)); }
    if (!response.ok) {
      const detail = payload.detail || payload.message || tr(`요청 실패 (${response.status})`, `Request failed (${response.status})`);
      throw new Error(typeof detail === 'string' ? detail : JSON.stringify(detail));
    }
    return payload;
  } catch (error) {
    if (error instanceof DOMException && error.name === 'AbortError') throw new Error(tr('서버 응답 시간이 초과됐습니다. 이전 계산 결과는 유지됩니다.', 'Server request timed out. Previous results remain intact.'));
    throw error;
  } finally { window.clearTimeout(timeout); }
}

const calculationBusy = () => state.busy || state.firstBusy || state.sweepBusy || state.launcherBusy || state.promptBusy || state.quickMeasBusy || state.computeBusy || state.trainBusy || state.designSpecBusy || state.caseStudyBusy || state.recycleBusy;

function shortSpecies(name: string) {
  return ({
    NC5H12: 'n-C5', NC6H14: 'n-C6', NC7H16: 'n-C7', NC8H18: 'n-C8',
    cC6H12: 'cyclo-C6', C6H5CH3: 'Toluene', C6H6: 'Benzene', C6H12: '1-Hexene',
    C2H6: 'Ethane', C3H8: 'Propane', CH4: 'Methane',
  } as Record<string, string>)[name] || name;
}

function reactorBadge(rt: string, isRec = false) {
  const code = (rt || 'PFR').toUpperCase();
  const label = ({ PFR: 'PFR', CSTR: 'CSTR', BR: 'BR', EQUILIBRIUM: tr('평형', 'Equilibrium') } as Record<string, string>)[code] || code;
  return `<span class="reactor-tag reactor-${escape(code)} ${isRec ? 'is-rec' : ''}">${isRec ? '★ ' : ''}${escape(label)}</span>`;
}

function defaultSweepFor(schema: ModelSchema): { variable: string; values: string } {
  const numericFields = schema.parameter_fields.filter(f => f.type === 'number' && schema.bounds[f.key]);
  const preferred = numericFields.find(f => ['cot_c', 'temperature_c', 'outlet_temperature_c'].includes(f.key)) || numericFields[0];
  if (!preferred) return { variable: '', values: '' };
  return { variable: preferred.key, values: suggestedSweepValues(schema, preferred.key) };
}

function suggestedSweepValues(schema: ModelSchema, key: string): string {
  const current = Number(state.params[key] ?? schema.defaults[key]);
  const bound = schema.bounds[key];
  if (!bound || !Number.isFinite(current)) return '';
  const span = Math.min((bound.max - bound.min) * 0.25, Math.max(Math.abs(current) * 0.15, (bound.max - bound.min) * 0.08));
  const lo = Math.max(bound.min, current - span);
  const hi = Math.min(bound.max, current + span);
  const pts = [0, 0.25, 0.5, 0.75, 1].map(t => Number((lo + (hi - lo) * t).toPrecision(4)));
  const unique = Array.from(new Set(pts));
  return unique.join(', ');
}

function inputSignature(
  params: Record<string, number | string>, composition: Record<string, number>,
  model = state.activeModelId, product = state.recommendation?.product.id,
) {
  // Fixed-feed models report the calculated feed but do not accept composition as an input.
  return JSON.stringify({
    model, product,
    parameters: Object.fromEntries(Object.entries(params).sort(([a], [b]) => a.localeCompare(b))),
    composition: state.activeSchema?.supports_composition
      ? Object.fromEntries(Object.entries(composition).filter(([, value]) => value > 0).sort(([a], [b]) => a.localeCompare(b)))
      : {},
  });
}

function resultIsStale() {
  const saved = state.result;
  return Boolean(saved && inputSignature(state.params, state.composition) !==
    inputSignature(saved.parameters || {}, saved.composition || {}, saved.model_id, saved.product_id));
}

function trainUnitInputs() {
  return state.trainUnits.map((u, idx) => ({
    ...u,
    tag: u.tag.trim() || _defaultUnitTag(idx, state.trainTopology),
    load_pct: u.status === 'standby' && !Number.isFinite(u.load_pct) ? 0 : u.load_pct,
  }));
}

function trainSignature() {
  return JSON.stringify({
    base: inputSignature(state.params, state.composition),
    topology: state.trainTopology,
    feed_scaling_mode: state.trainFeedMode,
    units: trainUnitInputs(),
  });
}

function trainResultIsStale() {
  if (state.trainUnits.length <= 1) return false;
  if (!state.trainResult) return true;
  return trainSignature() !== state.trainResultSignature;
}

function canPinScenario() {
  if (calculationBusy() || !state.recommendation || !state.activeSchema) return false;
  if (state.trainUnits.length > 1) {
    return Boolean(state.trainResult?.summary) && !trainResultIsStale();
  }
  return Boolean(state.result) && !resultIsStale();
}

function canExportResult() {
  return canPinScenario();
}

function sweepSignature() {
  return JSON.stringify([inputSignature(state.params, state.composition), state.sweepVariable, state.sweepValues.trim()]);
}

function updateSweepStatus() {
  const stale = Boolean(state.sweep && state.sweepSignature !== sweepSignature());
  const note = document.querySelector<HTMLElement>('#sweep-stale-note');
  const table = document.querySelector<HTMLElement>('#sweep-results');
  if (note) note.hidden = !stale;
  if (table) table.hidden = stale;
}

function currentDesignSpecSignature() {
  return JSON.stringify({
    base: inputSignature(state.params, state.composition),
    target_metric: state.designSpecTargetMetric || _availableMetrics()[0]?.key || '',
    target_value: state.designSpecTargetValue.trim(),
    manip_var: state.designSpecManipVar,
    min_bound: state.designSpecMin.trim(),
    max_bound: state.designSpecMax.trim(),
    tolerance: state.designSpecTol.trim() || '0.05',
  });
}

function designSpecIsStale() {
  if (!state.designSpecResult) return false;
  return currentDesignSpecSignature() !== state.designSpecSignature;
}

function updateDesignSpecStatus() {
  const res = state.designSpecResult;
  const stale = designSpecIsStale();
  const applyBtn = document.querySelector<HTMLButtonElement>('#ds-apply-btn');
  if (applyBtn) {
    applyBtn.disabled = !res || res.status !== 'converged' || stale || calculationBusy();
    applyBtn.title = stale
      ? tr('목표값 또는 조건이 변경되었습니다. 다시 역산한 뒤 반영하세요.', 'Target or inputs changed. Re-run Design Spec before applying.')
      : '';
  }
  const csvBtn = document.querySelector<HTMLButtonElement>('#ds-export-csv-btn');
  if (csvBtn) {
    csvBtn.disabled = !res || stale || calculationBusy();
    csvBtn.title = stale
      ? tr('조건이 변경되었습니다. 다시 역산한 뒤 CSV를 내보내세요.', 'Inputs changed. Re-run Design Spec before exporting CSV.')
      : '';
  }
  const tag = document.querySelector<HTMLElement>('#ds-status-tag');
  if (tag && res) {
    tag.textContent = stale
      ? 'INPUT MODIFIED'
      : res.status === 'converged'
        ? 'CONVERGED'
        : res.status === 'unattainable_target'
          ? 'OUT OF ENVELOPE'
          : 'PARTIAL';
  }
  const warn = document.querySelector<HTMLElement>('#ds-stale-note');
  if (warn) {
    warn.style.display = stale ? '' : 'none';
  }
}

function currentCaseStudySignature() {
  const normList = (raw: string) => raw.split(',').map(s => s.trim()).filter(Boolean).join(',');
  return JSON.stringify({
    base: inputSignature(state.params, state.composition),
    var_x: state.caseStudyVarX,
    values_x: normList(state.caseStudyValuesX),
    var_y: state.caseStudyVarY,
    values_y: normList(state.caseStudyValuesY),
    target_metric: state.caseStudyTargetMetric || _availableMetrics()[0]?.key || '',
    objective: state.caseStudyObjective,
  });
}

function caseStudyIsStale() {
  if (!state.caseStudyResult) return false;
  return currentCaseStudySignature() !== state.caseStudySignature;
}

function updateCaseStudyStatus() {
  const res = state.caseStudyResult;
  const stale = caseStudyIsStale();
  const applyBtn = document.querySelector<HTMLButtonElement>('#cs-apply-opt-btn');
  if (applyBtn) {
    applyBtn.disabled = !res?.optimal_cell?.parameters || stale || calculationBusy();
    applyBtn.title = stale
      ? tr('2D 탐색 조건이 변경되었습니다. 다시 계산한 뒤 적용하세요.', '2D Case Study inputs changed. Re-run before applying.')
      : '';
  }
  const csvBtn = document.querySelector<HTMLButtonElement>('#cs-export-csv-btn');
  if (csvBtn) {
    csvBtn.disabled = !res?.flat_rows?.length || stale || calculationBusy();
    csvBtn.title = stale
      ? tr('2D 탐색 조건이 변경되었습니다. 다시 계산한 뒤 CSV를 내보내세요.', '2D Case Study inputs changed. Re-run before exporting CSV.')
      : '';
  }
  const tag = document.querySelector<HTMLElement>('#cs-status-tag');
  if (tag && res) {
    const stats = res.stats || {};
    tag.textContent = stale ? 'INPUT MODIFIED' : `${stats.completed_cells ?? 0}/${stats.total_cells ?? 0} CELLS`;
  }
  const warn = document.querySelector<HTMLElement>('#cs-stale-note');
  if (warn) {
    warn.style.display = stale ? '' : 'none';
  }
  document.querySelectorAll<HTMLElement>('[data-cs-xi]').forEach(td => {
    td.classList.toggle('is-stale', stale);
    td.setAttribute('aria-disabled', stale ? 'true' : 'false');
    td.style.opacity = stale ? '0.55' : '';
    td.style.cursor = stale ? 'not-allowed' : '';
  });
}

function currentRecycleSignature() {
  return JSON.stringify({
    base: inputSignature(state.params, state.composition),
    sep_eff: state.recycleSepEff.trim(),
    purge_frac: state.recyclePurgeFrac.trim(),
  });
}

function recycleIsStale() {
  if (!state.recycleResult) return false;
  return currentRecycleSignature() !== state.recycleSignature;
}

function updateRecycleStatus() {
  const res = state.recycleResult;
  const stale = recycleIsStale();
  const csvBtn = document.querySelector<HTMLButtonElement>('#rc-export-csv-btn');
  if (csvBtn) {
    csvBtn.disabled = !res?.streams?.length || stale || calculationBusy();
    csvBtn.title = stale
      ? tr('재순환 조건이 변경되었습니다. 다시 계산한 뒤 CSV를 내보내세요.', 'Recycle Loop inputs changed. Re-run before exporting CSV.')
      : '';
  }
  const tag = document.querySelector<HTMLElement>('#rc-status-tag');
  if (tag && res) {
    tag.textContent = stale
      ? 'INPUT MODIFIED'
      : `R/F ${fixed(res.recycle_to_fresh_ratio, 2)} · ${res.status === 'converged' ? 'BALANCED' : 'CHECK BALANCE'}`;
  }
  const warn = document.querySelector<HTMLElement>('#rc-stale-note');
  if (warn) {
    warn.style.display = stale ? '' : 'none';
  }
}

function clearQuickMeasurementDraft() {
  if (state.quickMeasYield || state.quickMeasError) {
    state.quickMeasYield = '';
    state.quickMeasError = '';
  }
  const inp = document.querySelector<HTMLInputElement>('#quick-meas-yield');
  if (inp && inp.value) inp.value = '';
}

function resultStatus() {
  if (state.trainUnits.length > 1) {
    if (state.busy || state.trainBusy) return tr('트레인 계산 중', 'Solving train…');
    if (trainResultIsStale()) return tr('현재 조건으로 트레인을 다시 계산하세요.', 'Solve the train for the current inputs.');
    return tr('트레인 계산 완료 · 전체 설비 기준', 'Train solved · Plant totals');
  }
  return state.busy
    ? tr('선택한 최적 모델로 수치 적분/계산 중', 'Solving kinetics with selected model…')
    : resultIsStale()
      ? tr('입력이 바뀌었습니다 · 아래는 이전 계산 결과', 'Inputs modified · showing previous results')
      : state.result
        ? tr('계산 완료 · 질량·원소 수지 검증 · 공개 문헌 대조 · 라이브러리 저장됨', 'Solved · Mass/Elemental balance verified · Literature checked · Saved')
        : tr('운전 조건 입력 후 계산', 'Enter operating specs and run');
}

function updateResultStatus() {
  const node = document.querySelector('#result-status');
  const singleStale = !state.result || state.busy || resultIsStale();
  const multiActive = state.trainUnits.length > 1;
  const pfdStale = multiActive ? (state.trainBusy || trainResultIsStale()) : singleStale;
  const pinDisabled = !canPinScenario();
  const exportDisabled = !canExportResult();
  document.querySelectorAll<HTMLButtonElement>('#heading-pin-scenario, #pin-scenario-btn').forEach(button => {
    button.disabled = pinDisabled;
    button.title = pinDisabled ? tr('현재 조건·트레인을 다시 계산한 뒤 고정하세요.', 'Solve the updated conditions/train before pinning.') : '';
  });
  const exportBtn = document.querySelector<HTMLButtonElement>('#export-result');
  if (exportBtn) {
    exportBtn.disabled = exportDisabled;
    exportBtn.title = exportDisabled ? tr('현재 조건·트레인을 다시 계산한 뒤 내보내세요.', 'Solve the updated conditions/train before exporting.') : '';
  }
  const baselineBtn = document.querySelector<HTMLButtonElement>('#set-baseline');
  if (baselineBtn) {
    baselineBtn.disabled = exportDisabled;
    baselineBtn.title = pfdStale ? tr('운전 조건을 다시 계산한 뒤 저장하세요.', 'Run the updated conditions before saving.') : '';
  }
  const hmbButton = document.querySelector<HTMLButtonElement>('#export-hmb-csv-btn');
  if (hmbButton) hmbButton.disabled = exportDisabled;
  const trainTotals = document.querySelector<HTMLElement>('#train-totals');
  if (trainTotals) trainTotals.hidden = pfdStale;
  const quickMeasSubmit = document.querySelector<HTMLButtonElement>('#quick-measurement-form button[type="submit"]');
  if (quickMeasSubmit) {
    quickMeasSubmit.disabled = multiActive || singleStale || calculationBusy();
    quickMeasSubmit.title = multiActive
      ? tr('다중 반응기 트레인 모드에서는 단일 반응기 실측 등록이 비활성화됩니다. 1기 모드로 전환하세요.', 'Disabled in multi-reactor train mode. Switch to 1-unit mode first.')
      : singleStale
        ? tr('운전 조건을 다시 계산한 뒤 저장하세요.', 'Run the updated conditions before saving.')
        : '';
  }
  if (node) {
    node.classList.toggle('pending', pfdStale);
    node.innerHTML = `<i></i>${escape(resultStatus())}`;
  }
  const solving = state.busy || state.trainBusy;
  const led = document.querySelector('#ribbon-sim-led');
  if (led) {
    led.classList.toggle('is-busy', solving);
    led.classList.toggle('is-stale', !solving && pfdStale);
    led.innerHTML = `<i></i>${solving ? 'SOLVING…' : !pfdStale ? 'CONVERGED' : (state.result || state.trainResult) ? 'MODIFIED' : 'READY'}`;
  }
  const pfdTag = document.querySelector<HTMLElement>('#pfd-led-tag');
  if (pfdTag) {
    const pfdConverged = !solving && !pfdStale && !state.trainError;
    const pfdColor = solving ? '#0f4c81' : pfdConverged ? '#16a34a' : '#d97706';
    const pfdLabel = solving ? 'SOLVING' : pfdConverged ? 'CONVERGED' : state.trainError ? 'ERROR' : (state.result || state.trainResult) ? 'INPUT MODIFIED' : 'READY';
    pfdTag.textContent = `● ${pfdLabel}`;
    pfdTag.style.color = pfdColor;
    pfdTag.style.borderColor = `${pfdColor}44`;
    pfdTag.style.background = `${pfdColor}12`;
  }
  updateSweepStatus();
  updateDesignSpecStatus();
  updateCaseStudyStatus();
  updateRecycleStatus();
}

function categoryLabel(category: string) {
  return ({
    detailed_kinetics: tr('상세 라디칼 속도론', 'Detailed Radical Kinetics'),
    catalytic_kinetics: tr('촉매 반응속도론', 'Catalytic Kinetics'),
    liquid_phase_kinetics: tr('액상 반응속도론', 'Liquid-Phase Kinetics'),
    thermodynamic_equilibrium: tr('열역학 평형 모델', 'Thermodynamic Equilibrium'),
  } as Record<string, string>)[category] || category;
}

function renderStepBar() {
  const s1 = state.view === 'launcher' ? 'active' : 'done';
  const s2 = state.view === 'environment' ? 'active' : state.view === 'workbench' ? 'done' : '';
  const s3 = state.view === 'workbench' ? 'active' : '';
  return `
    <div class="step-bar" aria-label="${tr('예측 진행 단계', 'Workflow Steps')}">
      <span class="step-pill ${s1}"><b>1</b>${tr('예측 물질 선택', 'Select Component')}</span>
      <span class="step-arrow">→</span>
      <span class="step-pill ${s2}"><b>2</b>${tr('생산 환경 (PFR · CSTR · BR) 선택', 'Select Reactor Environment')}</span>
      <span class="step-arrow">→</span>
      <span class="step-pill ${s3}"><b>3</b>${tr('최적 모델 수율 예측 · 문헌 대조', 'Predict Yield & Validate')}</span>
    </div>`;
}

function renderPromptConsole() {
  const ctxProd = state.view === 'workbench' ? state.recommendation?.product : state.envData?.product;
  return `
    <section class="prompt-console" id="prompt-console">
      <div class="prompt-console-head">
        <div>
          <h2>${icon('spark')} ${tr('자연어 프롬프트 명령 실행기', 'Natural-Language Command Console')}</h2>
          <small>${tr('채팅하듯 자연어로 명령하면 예측·반응기 비교·민감도 스윕·실측 등록 및 지속 학습·공개 문헌 조회를 자동 실행합니다', 'Run predictions, reactor comparisons, sensitivity sweeps, Design Spec goal-seek, and recycle loops via Korean or English prompts')}${ctxProd ? ` (${tr('현재 컨텍스트:', 'Context:')} ${escape(productName(ctxProd))})` : ''}.</small>
        </div>
        <span class="panel-tag">NATURAL-LANGUAGE AGENT</span>
      </div>
      <form id="prompt-command-form" class="prompt-form">
        <input id="prompt-command-input" type="text" value="${escape(state.promptInput)}" placeholder="${tr('예: 암모니아 200bar 450도에서 수율 예측해줘 / MEG PFR이랑 CSTR 비교해줘', 'e.g., Ammonia 200bar 450C yield / Compare MEG PFR vs CSTR / Recycle purge 5%')}" aria-label="${tr('자연어 명령 프롬프트 입력', 'Natural language command input')}" ${calculationBusy() ? 'disabled' : ''} />
        <button class="button primary" type="submit" ${calculationBusy() ? 'disabled' : ''}>${state.promptBusy ? `<span class="spin"></span>${tr('프롬프트 수행 중…', 'Running…')}` : icon('play') + tr('명령 실행', 'Execute')}</button>
      </form>
      <div class="prompt-examples">
        ${state.promptExamples.map((ex, idx) => `<button type="button" class="prompt-chip${ex.fillOnly ? ' is-template' : ''}" data-prompt-example-idx="${idx}" title="${escape(ex.fillOnly ? tr('클릭 시 실행하지 않고 입력창에만 양식을 채웁니다', 'Fills template without mutating DB') : tr('클릭 시 즉시 조회/예측을 실행합니다', 'Runs read-only query/prediction immediately'))}" ${calculationBusy() ? 'disabled' : ''}>${escape(state.prefs.lang === 'en' ? (ex.label_en || ex.label) : ex.label)}</button>`).join('')}
      </div>
      ${state.promptNotice ? `<p class="library-notice" role="status" style="margin-top:10px">${escape(state.promptNotice)}</p>` : ''}
      ${state.promptError ? `<div class="error" role="alert" style="margin-top:10px">${escape(state.promptError)}</div>` : ''}
      ${state.promptHistory.length ? `
        <div class="prompt-feed">
          ${state.promptHistory.map((item, idx) => {
            const cmpRows: Json[] = item.data?.comparisons || [];
            const sweepRows: Json[] = item.intent === 'sweep' && Array.isArray(item.data?.results) ? item.data.results : [];
            const uiAct = item.ui_action;
            return `
              <div class="prompt-entry">
                <div class="prompt-user-line">› ${escape(item.prompt)}</div>
                <div class="prompt-reply">${escape(item.reply_ko)}</div>
                ${cmpRows.length ? `
                  <div class="table-wrap" style="margin-top:8px">
                    <table>
                      <thead><tr><th>${tr('반응기', 'Reactor')}</th><th>${tr('모델', 'Model')}</th><th>${tr('주 수율', 'Primary Yield')}</th><th>${tr('질량수지 오차', 'Mass Bal. Err')}</th></tr></thead>
                      <tbody>
                        ${cmpRows.map(c => `<tr><td>${reactorBadge(c.reactor_type)}</td><td>${escape(tx(c.model_name))}</td><td><strong>${fixed(c.primary_metric?.value, 2)} ${escape(c.primary_metric?.unit || '')}</strong></td><td>${scientific(c.mass_balance_error_pct, 2)}%</td></tr>`).join('')}
                      </tbody>
                    </table>
                  </div>` : ''}
                ${sweepRows.length ? `
                  <div class="table-wrap" style="margin-top:8px">
                    <table>
                      <thead><tr><th>${escape(item.data?.variable || tr('변수', 'Var'))}</th><th>${escape(tx(sweepRows[0]?.primary_metric?.label || tr('수율', 'Yield')))}</th><th>${tr('단위', 'Unit')}</th></tr></thead>
                      <tbody>
                        ${sweepRows.map(r => `<tr><td>${fixed(r.value, 3)}</td><td><strong>${fixed(r.primary_metric?.value, 2)}</strong></td><td>${escape(r.primary_metric?.unit || '')}</td></tr>`).join('')}
                      </tbody>
                    </table>
                  </div>` : ''}
                <div class="prompt-meta-chips">
                  <span class="prompt-meta-chip">intent=${escape(item.intent)}</span>
                  ${(item.actions_taken || []).map((a: string) => `<span class="prompt-meta-chip">${escape(a)}</span>`).join('')}
                </div>
                ${uiAct ? `
                  <div class="prompt-entry-actions">
                    <button type="button" class="button" data-prompt-open-idx="${idx}" ${calculationBusy() ? 'disabled' : ''}>
                      ${uiAct.type === 'open_environment' ? tr('2단계 생산 환경 화면으로 이동', 'Open Step 2 Environments') : tr('이 조건으로 워크벤치 열기', 'Open in Workbench')}
                    </button>
                  </div>` : ''}
              </div>`;
          }).join('')}
        </div>` : ''}
    </section>`;
}

// ---------------------------------------------------------------------------
// Step 1: Substance Launcher ("어떤 물질의 수율을 예측할까요?")
// ---------------------------------------------------------------------------

function renderLauncher() {
  const quickChips = state.prefs.lang === 'en'
    ? ['Ethyl Acetate', 'MEG', 'Methanol', 'Propylene', 'Ammonia', 'Hydrogen', 'Styrene', 'Ethylene', 'Butadiene', 'BTX']
    : ['초산에틸', 'MEG', '메탄올', '프로필렌', '암모니아', '수소', '스티렌', '에틸렌', '1,3-부타디엔', 'BTX'];
  const prefLabels: Record<string, string> = {
    auto: tr('자동 최적 추천 (권장)', 'Auto Best Match (Recommended)'),
    kinetics: tr('상세·촉매·액상 속도론 우선', 'Prefer Detailed Kinetics'),
    equilibrium: tr('열역학 평형 상한 빠른 탐색', 'Thermodynamic Equilibrium Limit'),
    naphtha: tr('나프타 크래킹 원료 환경', 'Naphtha Cracking Feed'),
    gas_feed: tr('에탄/LPG 가스 원료 환경', 'Ethane / LPG Gas Feed'),
  };
  return `
    ${renderStepBar()}
    <section class="launcher-hero" id="substance-launcher">
      <span class="eyebrow">STEP 1 · MULTI-CHEMICAL PROCESS YIELD PLATFORM</span>
      <h1>${tr('어떤 화학 물질의 수율을 예측할까요?', 'Which chemical process yield would you like to simulate?')}</h1>
      <p>${tr(
        '예측하고 싶은 화학 물질을 자연어·물질명·화학식으로 입력하거나 아래에서 선택하세요. 먼저 해당 물질이 생산되는 <strong>최적 반응기 환경(PFR · CSTR · BR · 열역학 평형)을 추천 순위로 제시</strong>하고, 공개 문헌 벤치마크와 내부 데이터 라이브러리를 반영한 최적 모델을 불러옵니다.',
        'Search by chemical name or formula, or pick a card below. FLOWLAB ranks the best <strong>reactor environments (PFR · CSTR · BR · Equilibrium)</strong> with literature benchmarks before loading the optimal kinetics solver.',
      )}</p>
      <form id="launcher-form" class="launcher-search-form">
        <input id="product-query-input" type="text" value="${escape(state.queryInput)}" placeholder="${tr('예: 초산에틸, MEG, 암모니아, NH3, 메탄올, 수소, 스티렌, 프로필렌, 에틸렌...', 'e.g., Ammonia, NH3, Methanol, Ethylene, MEG, Ethyl Acetate...')}" aria-label="${tr('예측할 화학 물질 입력', 'Search chemical product')}" ${calculationBusy() ? 'disabled' : ''} />
        <select id="launcher-preference" aria-label="${tr('선호 모델 환경', 'Model preference')}" ${calculationBusy() ? 'disabled' : ''}>
          ${PREFERENCE_OPTIONS.map(opt => `<option value="${opt.value}" ${state.preference === opt.value ? 'selected' : ''}>${escape(prefLabels[opt.value] || opt.label)}</option>`).join('')}
        </select>
        <button class="button" type="submit" ${calculationBusy() ? 'disabled' : ''}>${state.launcherBusy ? `<span class="spin"></span>${tr('생산 환경 분석 중…', 'Analyzing…')}` : icon('search') + tr('생산 환경 추천 보기', 'Explore Reactors')}</button>
      </form>
      <div class="quick-chips">
        <span>${tr('빠른 선택:', 'Quick pick:')}</span>
        ${quickChips.map(label => `<button type="button" class="chip-btn" data-quick-query="${escape(label)}" ${calculationBusy() ? 'disabled' : ''}>${escape(label)}</button>`).join('')}
      </div>
    </section>
    ${state.launcherError ? `<div class="error" role="alert" style="margin-top:16px">${escape(state.launcherError)}</div>` : ''}
    ${renderPromptConsole()}
    <div class="product-grid-head">
      <div><h2>${tr('지원 화학 제품 · 상용 공정 카탈로그', 'Supported Chemicals & Commercial Process Catalog')}</h2><small>${tr('물질을 클릭하면 2단계에서 PFR·CSTR·BR 생산 환경 추천과 공개 문헌 데이터를 먼저 확인한 뒤 최적 모델을 불러옵니다.', 'Click any product to review ranked PFR/CSTR/BR environments and public literature benchmarks.')}</small></div>
      <span class="panel-tag">${state.products.length} PRODUCTS · 24 MODELS · PFR / CSTR / BR</span>
    </div>
    <div class="product-grid" id="product-cards">
      ${state.products.map(p => `
        <button type="button" class="product-card" data-select-product="${escape(p.id)}" ${calculationBusy() ? 'disabled' : ''}>
          <div class="product-card-top">
            <span class="product-group">${escape(productGroup(p.group))}</span>
            <span class="product-formula">${escape(p.formula)}</span>
          </div>
          <h3>${escape(productName(p))}<small>${escape(state.prefs.lang === 'en' ? `${p.candidate_count} solver${p.candidate_count > 1 ? 's' : ''} · ${p.reactor_types?.length || 1} reactor${(p.reactor_types?.length || 1) > 1 ? 's' : ''}` : p.name_en)}</small></h3>
          <p>${escape(productSummary(p.id, p.summary))}</p>
          <div class="reactor-pills">
            ${(p.reactor_types || [p.recommended_reactor]).map(rt => reactorBadge(rt, rt === p.recommended_reactor)).join('')}
          </div>
          <div class="product-card-meta">
            <span>${tr('1순위 추천 모델', 'Top Recommended Model')}</span>
            <strong>${escape(tx(p.recommended_model_name))}</strong>
          </div>
          <div class="product-card-foot">
            <span>${tr(`공개 문헌 ${p.benchmark_count ?? 0}건 · 라이브러리 ${p.library_records}건`, `${p.benchmark_count ?? 0} benchmarks · ${p.library_records} records`)}</span>
            <span class="score-pill">${fixed(p.recommended_score, 1)}${tr('점', ' pts')}</span>
          </div>
          <div class="product-fit-bar" aria-hidden="true"><div class="product-fit-fill" style="width:${Math.max(8, Math.min(100, Number(p.recommended_score) || 0))}%"></div></div>
        </button>
      `).join('')}
    </div>
    <div class="cli-hint">
      <span>${tr('<strong>터미널 대화형 CLI 실행기</strong>로도 1단계 물질 선택 → 2단계 생산 환경(PFR/CSTR/BR) 추천 선택 → 3단계 계산·문헌 대조·저장을 바로 실행할 수 있습니다.', 'Run the same 3-step workflow and natural-language commands from the <strong>interactive CLI</strong>.')}</span>
      <code>bash scripts/cli.sh</code>
    </div>
    ${renderReactorGuideSection()}
    ${renderComputeSection()}
    ${renderLibrarySection()}
  `;
}

// ---------------------------------------------------------------------------
// Step 2: Production Environment Selection (Recommended First + Public Benchmarks)
// ---------------------------------------------------------------------------

function renderEnvironmentStep() {
  const env = state.envData;
  if (!env) return renderLauncher();
  const prod = env.product;
  const recEnv = env.environments[0];

  return `
    ${renderStepBar()}
    <section class="env-hero" id="environment-selector">
      <div class="env-hero-head">
        <div>
          <span class="eyebrow" style="color:#7dd3fc">STEP 2 · PRODUCTION ENVIRONMENT SELECTION · ${escape(prod.formula)}</span>
          <h1>${escape(productName(prod))} ${tr('생산 환경(반응기 유형) 선택', 'Reactor Environment Selection')}</h1>
          <p>${escape(envRecSummary(prod, recEnv, env.total_benchmarks, env.recommendation_summary))}</p>
        </div>
        <div class="env-hero-actions">
          <button type="button" class="button primary-light" data-choose-env="${escape(recEnv.reactor_type)}" ${calculationBusy() ? 'disabled' : ''}>
            ${state.launcherBusy ? `<span class="spin"></span>${tr('최적 모델 불러오는 중…', 'Loading…')}` : icon('play') + tr(`추천 환경(${recEnv.reactor_type})으로 바로 시작`, `Start with ${recEnv.reactor_type}`)}
          </button>
          <button type="button" class="button ghost-light" id="back-to-launcher-btn" ${calculationBusy() ? 'disabled' : ''}>${icon('back')}${tr('다른 물질 선택', 'Change Product')}</button>
        </div>
      </div>
    </section>
    ${state.launcherError ? `<div class="error" role="alert" style="margin-top:16px">${escape(state.launcherError)}</div>` : ''}
    <div class="product-grid-head">
      <div>
        <h2>${tr(`지원 생산 환경 (${env.environments.length}개) · 추천 순위 우선 제시`, `Available Environments (${env.environments.length}) · Ranked`)}</h2>
        <small>${tr('각 반응기의 지배 방정식, 공정 장단점, 그리고 해당 환경에서 측정된 공개 문헌 벤치마크 데이터를 확인하고 환경을 선택하세요.', 'Review governing equations, process trade-offs, and literature benchmarks for each reactor type.')}</small>
      </div>
      <span class="panel-tag">PUBLIC BENCHMARKS: ${env.total_benchmarks}</span>
    </div>
    <div class="env-grid" id="environment-cards">
      ${env.environments.map(item => `
        <article class="env-card ${item.is_recommended ? 'recommended' : ''}">
          <div class="env-card-top">
            <div>${reactorBadge(item.reactor_type, item.is_recommended)}</div>
            ${item.is_recommended
              ? `<span class="env-rec-badge">${tr('★ 1순위 추천 생산 환경', '★ #1 Recommended')}</span>`
              : `<span class="score-pill" style="background:var(--primary-soft);color:var(--primary)">${tr(`적합도 ${fixed(item.best_score, 1)}점`, `Score ${fixed(item.best_score, 1)}`)}</span>`}
          </div>
          <div style="display:flex;align-items:center;gap:12px">
            <img class="env-equip-thumb" src="${equipmentImageFor(item.reactor_type)}" alt="${escape(item.reactor_type)} equipment illustration" />
            <h3>${escape(state.prefs.lang === 'en' ? item.name_en : item.name_ko)}${state.prefs.lang === 'en' ? '' : `<small>${escape(item.name_en)}</small>`}</h3>
          </div>
          <div class="env-equation">${escape(tx(item.equation_form))}</div>
          ${renderReactorQuickTip(item.reactor_type, prod.id)}
          <p class="env-rationale"><strong>${tr('선정 근거 · 적용 공정:', 'Selection rationale:')}</strong> ${escape(envRationale(item.reactor_type, item.why_choose))}</p>
          ${item.tradeoffs ? `<div class="env-tradeoff"><strong>${tr('공정 트레이드오프:', 'Trade-offs:')}</strong> ${escape(envTradeoff(item.reactor_type, item.tradeoffs))}</div>` : ''}
          <div class="env-rationale" style="font-size:11px;color:var(--muted)"><strong>${tr('대표 공정:', 'Typical processes:')}</strong> ${escape(tx(item.typical_processes))}</div>
          <div class="env-bench-box">
            <span class="env-bench-title">${tr(`이 환경의 공개 문헌 벤치마크 (${item.benchmark_count}건)`, `Literature Benchmarks (${item.benchmark_count})`)}</span>
            ${item.public_benchmarks.length ? item.public_benchmarks.map(b => `
              <div class="env-bench-item">
                <strong>${escape(tx(b.title))} · ${escape(tx(b.observed_label))} ${fixed(b.observed_value, 1)} ${escape(b.unit)}${b.observed_range.length === 2 ? ` (${b.observed_range[0]}~${b.observed_range[1]})` : ''}</strong>
                <span>${escape(tx(b.environment_summary))}</span>
                <small>${tr('출처:', 'Source:')} ${escape(b.citation)}</small>
              </div>
            `).join('') : `<div class="env-bench-item"><small>${tr('이 반응기 유형에 직접 매칭된 공개 벤치마크가 없어 예측 시 동일 물질의 대표 문헌과 반응기 차이를 함께 안내합니다.', 'No direct benchmark for this reactor type; representative product literature will be shown during prediction.')}</small></div>`}
          </div>
          <div class="env-card-footer">
            <div class="env-model-info">
              <span>${tr(`자동 연동 모델 · 적합도 ${fixed(item.best_score, 1)}점`, `Matched Model · Score ${fixed(item.best_score, 1)}`)}</span>
              <strong>${escape(tx(item.best_model_name))}</strong>
            </div>
            <button type="button" class="button ${item.is_recommended ? 'primary' : ''}" data-choose-env="${escape(item.reactor_type)}" ${calculationBusy() ? 'disabled' : ''}>
              ${icon('play')}${tr('이 환경으로 모델 열기', 'Open Workbench')}
            </button>
          </div>
        </article>
      `).join('')}
    </div>
  `;
}

// ---------------------------------------------------------------------------
// Step 3: Workbench View (Selected Substance + Environment + Optimal Model + Results)
// ---------------------------------------------------------------------------

function renderSelectorBanner() {
  const rec = state.recommendation;
  if (!rec) return '';
  const activeCandidate = rec.candidates.find(c => c.model_id === state.activeModelId) || rec.recommended;
  const bd = activeCandidate.score_breakdown || {};
  const isRecommended = activeCandidate.model_id === rec.recommended.model_id;
  const rt = activeCandidate.reactor_type || rec.reactor_type || 'PFR';

  return `
    <section class="selector-banner" id="model-selector-banner">
      <div class="selector-banner-head">
        <div>
          <div class="selector-banner-title">
            ${reactorBadge(rt, rt === rec.recommended_reactor)}
            <span class="candidate-badge">${isRecommended ? 'AUTO RECOMMENDED' : 'MANUAL MODEL'}</span>
            <h2>${escape(tx(activeCandidate.name))}</h2>
            <span class="score-pill">${tr(`적합도 ${fixed(activeCandidate.score, 1)} / 100`, `Score ${fixed(activeCandidate.score, 1)} / 100`)}</span>
          </div>
          <p class="note" style="margin-top:6px">${escape(tx(rec.selection_summary))} · <strong>${escape(tx(activeCandidate.solver_summary))}</strong></p>
        </div>
        <div class="pref-bar">
          <button type="button" class="button" id="change-environment-btn" ${calculationBusy() ? 'disabled' : ''}>${icon('sliders')}${tr(`생산 환경 변경 (${(rec.available_reactors || []).join('/')})`, `Change Reactor (${(rec.available_reactors || []).join('/')})`)}</button>
          <button type="button" class="button" id="change-substance-btn" ${calculationBusy() ? 'disabled' : ''}>${icon('back')}${tr('다른 물질 선택', 'Change Product')}</button>
        </div>
      </div>
      <div class="score-breakdown">
        <span class="score-chip">${tr('물질 적합도', 'Product Fit')}<b>${fixed(bd.product_specificity, 1)}</b></span>
        <span class="score-chip">${tr('물리·속도론 충실도', 'Physics Fidelity')}<b>${fixed(bd.physics_fidelity, 1)}</b></span>
        <span class="score-chip">${tr('생산 환경 적합', 'Environment Fit')}<b>${fixed(bd.environment_fit, 1)}</b></span>
        <span class="score-chip">${tr('공개 문헌 근거', 'Literature Evidence')}<b>${fixed(bd.public_benchmark_evidence, 1)}</b></span>
        <span class="score-chip">${tr('라이브러리 이력', 'Library History')}<b>${fixed(bd.library_evidence, 1)}</b></span>
        <span class="score-chip">${tr('유형', 'Type')}<b>${escape(categoryLabel(activeCandidate.category))}</b></span>
      </div>
      <ul class="selector-reasons">
        ${activeCandidate.reasons.map(r => `<li>${escape(tx(r))}</li>`).join('')}
      </ul>
      ${rec.candidates.length > 1 ? `
        <div class="candidate-tabs">
          ${rec.candidates.map(c => `
            <button type="button" class="candidate-tab ${c.model_id === state.activeModelId ? 'active' : ''}" data-switch-model="${escape(c.model_id)}" ${calculationBusy() ? 'disabled' : ''}>
              <div class="candidate-tab-top">
                <span>${escape(tx(c.short_name))}</span>
                <span>${c.model_id === rec.recommended.model_id ? `<span class="candidate-badge">${tr('추천', 'Rec')}</span> ` : ''}${fixed(c.score, 1)}${tr('점', ' pts')}</span>
              </div>
              <small>${escape(tx(c.solver_summary))}</small>
              <small>${tr(`공개 문헌 ${c.benchmark_stats?.exact_model_count ?? 0}건 · 라이브러리: 계산 ${c.library_stats.simulation_count}건 · 실측 ${c.library_stats.measured_count}건`, `${c.benchmark_stats?.exact_model_count ?? 0} lit. benchmarks · Library: ${c.library_stats.simulation_count} sim · ${c.library_stats.measured_count} meas`)}</small>
            </button>
          `).join('')}
        </div>` : ''}
    </section>
  `;
}

function renderDynamicControls() {
  const schema = state.activeSchema;
  if (!schema) return '';
  const isNaphtha = schema.model_id === 'naphtha_steam_cracking_pfr';

  const fieldHtml = schema.parameter_fields.map(field => {
    if (field.type === 'select' && field.options) {
      return `
        <div class="field">
          <label class="field-label" for="${field.key}">${escape(translateFieldLabel(field.label))}</label>
          <select id="${field.key}" data-param="${field.key}" ${calculationBusy() ? 'disabled' : ''}>
            ${field.options.map(opt => `<option value="${escape(opt.value)}" ${state.params[field.key] === opt.value ? 'selected' : ''}>${escape(tx(opt.label))}</option>`).join('')}
          </select>
        </div>`;
    }
    const range = schema.bounds[field.key];
    const disabled = calculationBusy()
      || (isNaphtha && field.key === 'residence_time_s' && state.params.reactor_basis === 'fixed_geometry')
      || (isNaphtha && field.key === 'coil_length_m' && state.params.reactor_basis !== 'fixed_geometry');
    return `
      <div class="field">
        <label class="field-label" for="${field.key}">${escape(translateFieldLabel(field.label))}<small>${escape(field.unit)}</small></label>
        <input id="${field.key}" name="${field.key}" data-param="${field.key}" type="number" value="${escape(state.params[field.key])}" step="any" ${range ? `min="${range.min}" max="${range.max}"` : ''} ${disabled ? 'disabled' : ''} required />
      </div>`;
  }).join('');

  let compHtml = '';
  if (schema.supports_composition && schema.feed_components.length) {
    const total = Object.values(state.composition).reduce((sum, val) => sum + Number(val || 0), 0);
    compHtml = `
      <div class="form-divider"></div>
      <div class="form-label"><span>${tr('원료 조성', 'Feed Composition')}</span><span>${tr('건조 질량 %', 'Dry wt%')}</span></div>
      <div class="composition-grid">
        ${schema.feed_components.map(c => `
          <label class="composition-field" title="${escape(tx(c.label))}">
            <span>${escape(shortSpecies(c.id))}</span>
            <input data-species="${escape(c.id)}" aria-label="${escape(tx(c.label))} ${tr('질량 백분율', 'wt%')}" type="number" min="0" max="100" step="any" value="${escape(state.composition[c.id] ?? 0)}" ${calculationBusy() ? 'disabled' : ''} required />
          </label>
        `).join('')}
      </div>
      <div id="composition-total" class="composition-total ${Math.abs(total - 100) > 1e-6 ? 'invalid' : ''}">
        <span>${tr('합계 · 자동 정규화 없음', 'Total · No auto-normalization')}</span><strong>${fixed(total, 1)}%</strong>
      </div>`;
  }

  return `
    <section class="panel" id="conditions">
      <div class="panel-head"><div><h2>${tr('운전 조건 입력', 'Operating Specifications')}</h2><small>${escape(tx(schema.short_name))}</small></div><span class="panel-tag">${escape(schema.reactor_type || 'INPUT')}</span></div>
      <form id="conditions-form" class="conditions">
        <div class="conditions-fields">${fieldHtml}</div>
        ${compHtml}
        <button class="button primary submit" type="submit" ${calculationBusy() ? 'disabled' : ''}>
          ${state.busy ? `<span class="spin"></span>${tr('모델 계산 · 문헌 대조 · 저장 중…', 'Solving · Checking Lit. · Saving…')}` : icon('play') + tr('수율 예측 실행', 'Run Yield Prediction')}
        </button>
        <p class="form-note">${escape(tx(schema.solver_summary))}</p>
      </form>
    </section>`;
}

function renderDynamicKpis() {
  const kpis: Json[] = state.result?.kpis || [];
  if (!kpis.length) {
    return `<div class="kpis">${[1, 2, 3, 4].map(() => `<div class="kpi"><span class="kpi-title">${tr('계산 대기', 'Awaiting Run')}</span><div class="kpi-value">—</div><div class="kpi-sub">${tr('조건을 입력하고 실행하세요', 'Enter conditions and run')}</div></div>`).join('')}</div>`;
  }
  return `<div class="kpis">${kpis.map(item => {
    const base = item.key && (item.key === state.baseline?.primary_metric?.key
      ? state.baseline?.primary_metric?.value : state.baseline?.metrics?.[item.key]);
    const diff = finite(item.value) && finite(base) ? item.value - base : null;
    return `
      <div class="kpi">
        <span class="kpi-title">${escape(tx(item.title))}</span>
        <div class="kpi-value">${fixed(item.value)}<small>${escape(item.unit || '')}</small></div>
        <div class="kpi-sub">${diff !== null ? `<span class="delta ${diff < 0 ? 'negative' : ''}">${tr('기준 대비', 'vs Base')} ${diff > 0 ? '+' : ''}${fixed(diff)}</span>` : escape(tx(item.sub || ''))}</div>
      </div>`;
  }).join('')}</div>`;
}

function renderProductBars() {
  const products: Json[] = state.result?.products || [];
  if (!products.length) return `<div class="empty-chart">${tr('수율 예측을 실행하면 출구 생성물 분포가 표시됩니다.', 'Run the prediction to display outlet product distribution.')}</div>`;
  const rows = products.filter(row => finite(row.yield_pct)).slice(0, 7);
  const maximum = Math.max(1, ...rows.map(row => row.yield_pct));
  return rows.map(row => `
    <div class="bar-row">
      <div class="bar-label">
        <span>${escape(tx(row.label || row.species))}</span>
        <b>${fixed(row.yield_pct)} <small>wt%</small>${finite(row.mole_fraction_pct) ? ` · ${fixed(row.mole_fraction_pct, 1)} mol%` : ''}</b>
      </div>
      <div class="bar-track"><div class="bar-fill" style="width:${Math.max(0, row.yield_pct) / maximum * 100}%"></div></div>
    </div>
  `).join('') + `<p class="chart-caption">${escape(tx(state.result?.primary_metric?.basis || tr('공급 원료 질량 기준 수율', 'Yield on feed mass basis')))}</p>`;
}

function renderChartProfile() {
  const chart = state.result?.chart_profile;
  const points: Json[] = chart?.points || [];
  const series: Json[] = chart?.series || [];
  if (points.length < 2 || !series.length) return `<div class="empty-chart">${tr('계산 후 반응기·시간·온도 프로파일이 표시됩니다.', 'Reactor, time, or temperature profile appears after solving.')}</div>`;

  const width = 450, height = 225, left = 42, top = 16, right = 18, bottom = 36;
  const plotW = width - left - right, plotH = height - top - bottom;
  const xs = points.map(p => Number(p.x)).filter(finite);
  const xMin = Math.min(...xs), xMax = Math.max(...xs);
  const xSpan = xMax - xMin || 1;
  const allY = points.flatMap(pt => series.map(s => Number(pt[s.key]))).filter(finite);
  const maxY = Math.max(10, ...allY);
  const yMax = Math.ceil(maxY / 10) * 10;

  const px = (v: number) => left + ((v - xMin) / xSpan) * plotW;
  const py = (v: number) => top + (1 - v / yMax) * plotH;
  const horizontal = [0, 0.25, 0.5, 0.75, 1].map(f => `<line x1="${left}" y1="${py(yMax * f)}" x2="${width - right}" y2="${py(yMax * f)}" stroke="#dce4ee" stroke-dasharray="3 3"/><text x="${left - 8}" y="${py(yMax * f) + 3}" text-anchor="end">${fixed(yMax * f, 0)}</text>`).join('');
  const vertical = [0, 0.25, 0.5, 0.75, 1].map(f => {
    const xv = xMin + xSpan * f;
    return `<line x1="${px(xv)}" y1="${top}" x2="${px(xv)}" y2="${height - bottom}" stroke="#edf2f7"/><text x="${px(xv)}" y="${height - 16}" text-anchor="middle">${fixed(xv, xSpan < 5 ? 2 : 0)}</text>`;
  }).join('');
  const palette = ['#0f4c81', '#0e7490', '#d97706', '#2563eb'];
  const polylines = series.map((s, idx) => {
    const pts = points.filter(pt => finite(Number(pt.x)) && finite(Number(pt[s.key]))).map(pt => `${px(Number(pt.x)).toFixed(2)},${py(Number(pt[s.key])).toFixed(2)}`).join(' ');
    return `<polyline data-series="${escape(s.key)}" points="${pts}" fill="none" stroke="${escape(palette[idx % palette.length])}" stroke-width="2.3" stroke-linejoin="round"/>`;
  }).join('');

  return `
    <svg class="chart-svg" viewBox="0 0 ${width} ${height}" role="img" aria-label="${escape(tx(chart.title || tr('프로파일 차트', 'Profile chart')))}">
      <rect x="${left}" y="${top}" width="${plotW}" height="${plotH}" fill="#fcfdff" stroke="#cfd8e3" stroke-width="1"/>
      <text x="${left}" y="9">${escape(tx(chart.y_label || '%'))}</text>
      ${horizontal}${vertical}${polylines}
      <text x="${width - right}" y="${height - 1}" text-anchor="end">${escape(tx(chart.x_label || ''))}</text>
    </svg>
    <div class="chart-legend">${series.map((s, idx) => `<span><i style="background:${escape(palette[idx % palette.length])}"></i>${escape(tx(s.label))}</span>`).join('')}</div>
  `;
}

function _extractOperatingSnapshot() {
  const p = ((!resultIsStale() && state.result?.parameters) ? state.result.parameters : state.params || {}) as Record<string, unknown>;
  const num = (keys: string[]): number | null => {
    for (const k of keys) {
      const raw = p[k];
      if (raw === '' || raw === null || raw === undefined) continue;
      const v = Number(raw);
      if (Number.isFinite(v)) return v;
    }
    return null;
  };
  let tIn = num(['inlet_temperature_c', 'temperature_c']);
  let tOut = num(['cot_c', 'outlet_temperature_c', 'temperature_c']);
  let outletRange = '';
  if (state.trainUnits.length > 1) {
    const units: Json[] = state.trainResult?.units || [];
    const online = units.filter(u => u.status === 'online');
    const temps = online.map(u => u.operating_temperature_c).filter(finite);
    if (trainResultIsStale() || !temps.length) {
      tIn = tOut = null;
    } else if (state.trainTopology === 'series') {
      // A series train discharges through its last running unit, not the nominal setpoint.
      tOut = temps.at(-1)!;
      if (tIn !== null && (online.length > 1 || num(['inlet_temperature_c']) === null)) {
        tIn += online[0].temp_delta_c;
      }
    } else {
      const lo = Math.min(...temps), hi = Math.max(...temps);
      // The API reports unit temperatures, not a temperature after blending.
      if (lo !== hi) outletRange = `${fixed(lo, 1)}–${fixed(hi, 1)}`;
      tOut = lo === hi ? lo : null;
      if (num(['inlet_temperature_c']) === null) tIn = tOut;
    }
  }
  const press = num(['pressure_bar']);
  const inletPress = press === null ? null : press + (num(['pressure_drop_bar']) ?? 0);
  const feed = num(['feed_rate_kg_h', 'eo_feed_kg_h', 'initial_charge_kg', 'initial_eo_kg', 'initial_syngas_kg', 'initial_propane_kg']);
  const isBatch = (state.result?.reactor_type || state.activeSchema?.reactor_type || '').toUpperCase() === 'BR';
  const ratioEntries: [string, string][] = [
    ['steam_ratio', 'S/O'],
    ['steam_to_carbon_ratio', 'S/C'],
    ['steam_to_eb_molar_ratio', 'S/EB'],
    ['h2_to_propane_ratio', 'H2/C3'],
    ['water_to_eo_ratio', 'H2O/EO'],
    ['ethanol_to_acid_ratio', 'EtOH/AcOH'],
    ['h2_to_n2_ratio', 'H2/N2'],
  ];
  let ratioText = '';
  for (const [key, label] of ratioEntries) {
    const raw = p[key];
    if (raw === '' || raw === null || raw === undefined) continue;
    const v = Number(raw);
    if (Number.isFinite(v)) { ratioText = `${label} ${fixed(v, 2)}`; break; }
  }
  const timeOrWhsv = num(['residence_time_s']) !== null
    ? `τ = ${fixed(num(['residence_time_s']), 2)} s`
    : num(['batch_time_min']) !== null
      ? `t = ${fixed(num(['batch_time_min']), 0)} min`
      : num(['whsv_per_h']) !== null
        ? `WHSV = ${fixed(num(['whsv_per_h']), 2)} h⁻¹`
        : '';
  return { tIn, tOut, outletRange, press, inletPress, feed, isBatch, ratioText, timeOrWhsv };
}

function _defaultUnitTag(idx: number, topo: 'parallel' | 'series') {
  return topo === 'parallel' ? `R-101${String.fromCharCode(65 + idx)}` : `R-${101 + idx}`;
}

function renderProcessFlowsheet() {
  const schema = state.activeSchema;
  const prod = state.recommendation?.product;
  if (!schema || !prod) return '';
  const rt = (state.result?.reactor_type || schema.reactor_type || 'PFR').toUpperCase();
  const snap = _extractOperatingSnapshot();
  const pm = state.result?.primary_metric;
  const balance = state.result?.balance || {};
  const train = state.trainResult;
  const trainSummary = train?.summary;
  const isMulti = state.trainUnits.length > 1;
  const trainStale = isMulti && trainResultIsStale();
  const singleStale = !isMulti && (!state.result || resultIsStale());
  const useTrain = Boolean(trainSummary) && isMulti && !trainStale;
  const useSingle = Boolean(state.result) && !isMulti && !singleStale;

  const displayInMass = useTrain
    ? trainSummary.total_inlet_mass_kg_h
    : (useSingle ? (balance.inlet_mass_kg_h ?? balance.wet_inlet_mass_kg_h ?? snap.feed) : snap.feed);
  const displayOutMass = useTrain
    ? trainSummary.total_outlet_mass_kg_h
    : (useSingle ? (balance.outlet_mass_kg_h ?? balance.wet_outlet_mass_kg_h) : null);
  const displayYield = useTrain ? trainSummary.blended_primary_yield : (useSingle ? pm?.value : null);
  const displayUnit = (useTrain ? trainSummary.unit : (trainSummary?.unit || pm?.unit)) || 'wt%';
  const displayMassErr = useTrain ? trainSummary.plant_mass_balance_error_pct : (useSingle ? balance.mass_balance_error_pct : null);
  const singleHmb = useSingle ? state.result?.hmb_analysis : null;
  const annualKt = useTrain ? trainSummary.annual_capacity_kt_yr : singleHmb?.product_capacity_kt_yr;
  const totalProdKgH = useTrain ? trainSummary.total_primary_product_kg_h : singleHmb?.product_rate_kg_h;

  const converged = isMulti
    ? (useTrain && !state.trainError && !state.busy && !state.trainBusy)
    : (useSingle && !state.trainError && !state.busy && !state.trainBusy);
  const ledColor = (state.busy || state.trainBusy) ? '#0f4c81' : converged ? '#16a34a' : '#d97706';
  const ledLabel = (state.busy || state.trainBusy) ? 'SOLVING' : converged ? 'CONVERGED' : state.trainError ? 'ERROR' : (state.result || state.trainResult) ? 'INPUT MODIFIED' : 'READY';

  const equipImg = equipmentImageFor(rt);
  const onlineCount = state.trainUnits.filter(u => u.status === 'online').length;
  const standbyCount = state.trainUnits.length - onlineCount;
  const unitResults: Json[] = (useTrain && train && train.units && train.units.length === state.trainUnits.length) ? train.units : [];

  const selIdx = Math.min(state.selectedUnitIndex, state.trainUnits.length - 1);
  const selUnit = state.trainUnits[selIdx] || state.trainUnits[0];

  const gridClass = state.trainUnits.length === 1
    ? 'count-1'
    : state.trainUnits.length === 2
      ? 'count-2'
      : state.trainUnits.length === 3
        ? 'count-3'
        : 'count-many';

  const renderUnitCard = (u: typeof state.trainUnits[number], idx: number) => {
    const ur = unitResults[idx];
    const singleYield = (useSingle && pm && finite(pm.value)) ? pm.value : null;
    const unitYield = u.status === 'standby' ? null : (ur && finite(ur.primary_yield) ? ur.primary_yield : singleYield);
    const unitTemp = ur && finite(ur.operating_temperature_c)
      ? ur.operating_temperature_c
      : (snap.tOut !== null && Number.isFinite(u.temp_delta_c) ? snap.tOut + u.temp_delta_c : snap.tOut);
    const stageGain = (state.trainTopology === 'series' && ur && finite(ur.stage_gain)) ? ur.stage_gain : null;
    const unitFeed = u.status === 'standby'
      ? 0
      : (ur && finite(ur.feed_rate_kg_h) ? ur.feed_rate_kg_h : (useSingle ? displayInMass : null));
    const isSel = idx === selIdx && state.trainUnits.length > 1;
    const deltaStr = Number.isFinite(u.temp_delta_c) && u.temp_delta_c !== 0 ? ` (${u.temp_delta_c > 0 ? '+' : ''}${u.temp_delta_c}°C)` : '';

    return `
      <button type="button" class="pfd-unit-card ${u.status === 'standby' ? 'standby' : ''} ${isSel ? 'selected' : ''}" data-select-unit="${idx}" title="${escape(tr(`클릭해 ${u.tag} 개별 운전 조건 편집`, `Click to edit ${u.tag} operating conditions`))}">
        <div class="pfd-unit-top">
          <span class="pfd-unit-tag">${escape(u.tag)}</span>
          <span class="pfd-unit-status ${u.status === 'standby' ? 'standby' : ''}">${u.status === 'online' ? tr('● 운전', '● Online') : tr('○ 대기', '○ Standby')}</span>
        </div>
        <div class="pfd-unit-img-wrap">
          <img class="pfd-equip-img" src="${equipImg}" alt="${escape(rt)} ${tr('반응기', 'reactor')} ${escape(u.tag)}" />
        </div>
        <div class="pfd-unit-yield">
          <span>${u.status === 'standby' ? 'STANDBY' : finite(unitYield) ? `${fixed(unitYield, 2)} ${escape(displayUnit)}` : '—'}</span>
          ${stageGain !== null ? `<small>${stageGain >= 0 ? '+' : ''}${fixed(stageGain, 1)}</small>` : ''}
        </div>
        <div class="pfd-unit-meta">
          <span>${unitTemp !== null ? `${fixed(unitTemp, 0)}°C${escape(deltaStr)}` : escape(rt)}</span>
          <span>${finite(unitFeed) ? `${fixed(unitFeed, 0)} ${snap.isBatch ? 'kg' : 'kg/h'}` : `${fixed(u.load_pct, 0)}%`}</span>
        </div>
      </button>`;
  };

  const reactorBayBody = state.trainTopology === 'series' && state.trainUnits.length > 1
    ? `<div class="pfd-series-track">
        ${state.trainUnits.map((u, idx) => `
          ${renderUnitCard(u, idx)}
          ${idx < state.trainUnits.length - 1 ? `
            <div class="pfd-series-arrow" aria-hidden="true">
              <span>E-${102 + idx}</span>
              <svg width="26" height="14" viewBox="0 0 26 14"><line x1="0" y1="7" x2="20" y2="7" stroke="#0e7490" stroke-width="2"/><polygon points="18,3 26,7 18,11" fill="#0e7490"/></svg>
            </div>` : ''}
        `).join('')}
      </div>`
    : `<div class="pfd-reactor-grid ${gridClass}">
        ${state.trainUnits.map((u, idx) => renderUnitCard(u, idx)).join('')}
      </div>`;

  const pipeSvg = (color: string, active: boolean) => `
    <svg width="48" height="16" viewBox="0 0 48 16" aria-hidden="true">
      <line x1="0" y1="8" x2="38" y2="8" stroke="${color}" stroke-opacity="0.22" stroke-width="5" stroke-linecap="round"/>
      <line class="pipe-flow-line ${active ? '' : 'is-paused'}" x1="0" y1="8" x2="38" y2="8" stroke="${color}" stroke-width="2.4" stroke-linecap="round"/>
      <polygon points="36,3 48,8 36,13" fill="${color}"/>
    </svg>`;

  return `
    <section class="panel pfd-panel" id="process-flowsheet">
      <div class="panel-head">
        <div>
          <h2>${tr('실제 공정 플랜트 P&amp;ID · 다중 리액터 트레인 (Process Flowsheet)', 'Plant P&amp;ID · Multi-Reactor Train (Process Flowsheet)')}</h2>
          <small>INDUSTRIAL PLANT MIMIC · ${escape(rt)} EQUIPMENT · MULTI-REACTOR PARALLEL / SERIES TRAIN (1–12 UNITS)</small>
        </div>
        <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap">
          <button type="button" class="button sm rg-pfd-btn" data-open-guide="${escape(rt)}" title="${tr('현재 반응기 및 앞뒤 설비 설명 보기', 'Explain active reactor and PFD skids')}">${icon('info')}${tr('반응기 · 설비 설명', 'Equipment Guide')}</button>
          <span class="panel-tag" id="pfd-led-tag" style="color:${ledColor};border-color:${ledColor}44;background:${ledColor}12">● ${ledLabel}</span>
        </div>
      </div>

      <div class="pfd-toolbar">
        <div class="pfd-toolbar-group">
          <div class="pfd-seg" role="group" aria-label="${tr('리액터 배치 방식', 'Reactor train topology')}">
            <button type="button" class="pfd-seg-btn ${state.trainTopology === 'parallel' ? 'active' : ''}" data-train-topo="parallel" ${calculationBusy() ? 'disabled' : ''}>${tr('병렬 트레인 (Parallel)', 'Parallel Train')}</button>
            <button type="button" class="pfd-seg-btn ${state.trainTopology === 'series' ? 'active' : ''}" data-train-topo="series" ${calculationBusy() ? 'disabled' : ''}>${tr('직렬 다단 (Series)', 'Series Cascade')}</button>
          </div>
          <div class="pfd-stepper" aria-label="${tr('리액터 수량 조절', 'Adjust reactor count')}">
            <button type="button" class="pfd-stepper-btn" id="train-remove-unit" title="${tr('리액터 1기 제거', 'Remove 1 reactor')}" ${state.trainUnits.length <= 1 || calculationBusy() ? 'disabled' : ''}>−</button>
            <span class="pfd-stepper-val">${tr(`리액터 ${state.trainUnits.length}기 (${onlineCount} 운전${standbyCount ? ` · ${standbyCount} 대기` : ''})`, `${state.trainUnits.length} unit${state.trainUnits.length > 1 ? 's' : ''} (${onlineCount} on${standbyCount ? ` · ${standbyCount} stby` : ''})`)}</span>
            <button type="button" class="pfd-stepper-btn" id="train-add-unit" title="${tr('리액터 1기 추가 (최대 12기)', 'Add 1 reactor (max 12)')}" ${state.trainUnits.length >= 12 || calculationBusy() ? 'disabled' : ''}>+</button>
          </div>
          ${state.trainTopology === 'parallel' && state.trainUnits.length > 1 ? `
            <select id="train-feed-mode" class="pfd-feed-select" aria-label="${tr('유량 스케일링 기준', 'Feed scaling mode')}" ${calculationBusy() ? 'disabled' : ''}>
              <option value="per_unit_base" ${state.trainFeedMode === 'per_unit_base' ? 'selected' : ''}>${tr('유닛당 동일 부하 (증설 Scale-up)', 'Equal Load / Unit (Scale-up)')}</option>
              <option value="split_total" ${state.trainFeedMode === 'split_total' ? 'selected' : ''}>${tr('총 유량 분배 (Feed Split)', 'Split Total Feed')}</option>
            </select>` : ''}
        </div>
        <div class="pfd-toolbar-group">
          <button type="button" class="pfd-preset-btn" data-train-preset="single" ${calculationBusy() ? 'disabled' : ''}>${tr('단일 1기', 'Single 1')}</button>
          <button type="button" class="pfd-preset-btn" data-train-preset="parallel4" ${calculationBusy() ? 'disabled' : ''}>${tr('병렬 4기', 'Parallel 4')}</button>
          <button type="button" class="pfd-preset-btn" data-train-preset="plant6" ${calculationBusy() ? 'disabled' : ''}>${tr('상용 6기 (5운전·1대기)', 'Plant 6 (5+1)')}</button>
          <button type="button" class="pfd-preset-btn" data-train-preset="series3" ${calculationBusy() ? 'disabled' : ''}>${tr('직렬 3단', 'Series 3')}</button>
          ${state.trainUnits.length > 1 ? `
            <button type="button" class="button primary sim-run-btn" id="train-run-btn" ${calculationBusy() ? 'disabled' : ''}>
              ${state.trainBusy ? `<span class="spin"></span>${tr('트레인 해석 중…', 'Solving Train…')}` : icon('play') + tr('트레인 계산', 'Solve Train')}
            </button>` : ''}
        </div>
      </div>

      <div class="pfd-canvas">
        ${state.trainError ? `<div class="error" role="alert">${escape(state.trainError)}</div>` : ''}
        <div class="pfd-mimic-stage">
          <!-- Zone 1: Feed Charging & Preheater Skid -->
          <div class="pfd-skid-card feed-skid" data-scroll-target="#conditions" title="${tr('클릭 시 운전 조건 스펙으로 이동', 'Click to jump to operating specs')}">
            <div class="pfd-skid-head" style="gap:4px;white-space:nowrap">
              <span class="pfd-skid-tag" style="white-space:nowrap">${snap.isBatch ? 'V-101 · FEED' : 'E-101 · FEED'}</span>
              <span class="pfd-skid-sub" style="display:inline-flex;align-items:center;gap:4px;white-space:nowrap">${snap.isBatch ? tr('원료 투입', 'Feed Pump') : tr('예열·공급', 'Preheater')}<button type="button" class="rg-info-dot" data-open-guide="FEED" aria-label="${tr('원료 예열 설비 설명', 'About feed preheater skid')}">?</button></span>
            </div>
            <div class="pfd-equip-img-wrap">
              <img class="pfd-equip-img" src="/assets/equipment/feed_preheater.jpg" alt="${tr('원료 공급 펌프 및 예열 열교환기 스키드', 'Feed pump and preheater heat exchanger skid')}" />
            </div>
            <div class="pfd-readout-list">
              <div class="pfd-readout-row"><span>${tr('유입 온도 T_in', 'Inlet T_in')}</span><strong>${snap.tIn !== null ? `${fixed(snap.tIn, 1)} °C` : '—'}</strong></div>
              <div class="pfd-readout-row"><span>${tr('유입 압력', 'Inlet Pressure')}</span><strong>${snap.inletPress !== null ? `${fixed(snap.inletPress, 2)} bar` : '1.01 bar'}</strong></div>
              <div class="pfd-readout-row"><span>${useTrain ? tr('플랜트 총 유입', 'Plant Total Feed') : (snap.isBatch ? tr('1배치 장입량', 'Batch Charge') : tr('원료 유량', 'Feed Rate'))}</span><strong>${finite(displayInMass) ? `${fixed(displayInMass, 0)} ${snap.isBatch ? 'kg' : 'kg/h'}` : '—'}</strong></div>
              <div class="pfd-readout-row"><span>${tr('공급비 / 조건', 'Ratio / Basis')}</span><strong style="color:var(--accent)">${escape(snap.ratioText || snap.timeOrWhsv || 'Standard')}</strong></div>
            </div>
          </div>

          <!-- Pipe S-101 -->
          <div class="pfd-pipe">
            <span class="stream-flag">S-101</span>
            ${pipeSvg('#0f4f8a', converged)}
            <span class="stream-submeta">${state.trainUnits.length > 1 && state.trainTopology === 'parallel' ? `1→${onlineCount}` : (snap.tIn !== null ? `${fixed(snap.tIn, 0)}°C` : 'FEED')}</span>
          </div>

          <!-- Zone 2: Multi-Reactor Array -->
          <div class="pfd-reactor-bay">
            <div class="pfd-bay-head">
              <span><strong>${escape(tx(schema.short_name))}</strong> · ${state.trainTopology === 'parallel' ? tr(`병렬 헤더 분배 (${state.trainUnits.length}기 구성)`, `Parallel Header (${state.trainUnits.length} unit${state.trainUnits.length > 1 ? 's' : ''})`) : tr(`직렬 다단 캐스케이드 (${state.trainUnits.length}단)`, `Series Cascade (${state.trainUnits.length} stage${state.trainUnits.length > 1 ? 's' : ''})`)} <button type="button" class="rg-info-dot" data-open-guide="${escape(rt)}" title="${tr('이 반응기가 왜 쓰이는지 보기', 'Why this reactor is used')}" aria-label="${tr('반응기 설명 보기', 'About this reactor')}">?</button></span>
              <span>${state.trainUnits.length > 1 ? tr('각 리액터를 클릭해 개별 ΔT·부하·대기(디코킹) 설정', 'Click any unit to edit ΔT, load, or standby/decoking') : tr('상단 + 버튼으로 실제 공장처럼 5~12기까지 리액터 증설 가능', 'Use + above to scale up to 12 commercial reactors')}</span>
            </div>
            ${reactorBayBody}
          </div>

          <!-- Pipe S-102 -->
          <div class="pfd-pipe effluent">
            <span class="stream-flag">S-102</span>
            ${pipeSvg('#0b7285', converged)}
            <span class="stream-submeta">${state.trainUnits.length > 1 && state.trainTopology === 'parallel' ? `${onlineCount}→1` : (snap.tOut !== null ? `${fixed(snap.tOut, 0)}°C` : 'OUT')}</span>
          </div>

          <!-- Zone 3: Quench, Separator & Mass Balance Analyzer Skid -->
          <div class="pfd-skid-card product-skid" data-scroll-target="#stream-results" title="${tr('클릭 시 스트림 결과표로 이동', 'Click to jump to stream results')}">
            <div class="pfd-skid-head" style="gap:4px;white-space:nowrap">
              <span class="pfd-skid-tag" style="white-space:nowrap">Q-101 · S-102</span>
              <span class="pfd-skid-sub" style="display:inline-flex;align-items:center;gap:4px;white-space:nowrap">${tr('급냉·분리', 'Quench·Sep')}<button type="button" class="rg-info-dot" data-open-guide="QUENCH" aria-label="${tr('급냉 분리 설비 설명', 'About quench separator skid')}">?</button></span>
            </div>
            <div class="pfd-equip-img-wrap">
              <img class="pfd-equip-img" src="/assets/equipment/quench_analyzer.jpg" alt="${tr('출구 급냉 분리 드럼 및 온라인 분석 스키드', 'Quench separator drum and online analyzer skid')}" />
            </div>
            <div>
              <div style="font-size:10px;color:var(--muted)">${useTrain ? tr('플랜트 통합 수율', 'Plant Blended Yield') : `${escape(productName(prod))} (${escape(prod.formula)})`}</div>
              <div class="pfd-product-hero">${finite(displayYield) ? fixed(displayYield, 2) : '—'}<small>${escape(displayUnit)}</small></div>
            </div>
            <div class="pfd-readout-list">
              <div class="pfd-readout-row"><span>${tr('총 출구 유량', 'Total Effluent')}</span><strong>${finite(displayOutMass) ? `${fixed(displayOutMass, 0)} ${snap.isBatch ? 'kg' : 'kg/h'}` : '—'}</strong></div>
              ${finite(totalProdKgH) ? `<div class="pfd-readout-row"><span>${tr('제품 생산량', 'Product Output')}</span><strong style="color:var(--primary)">${fixed(totalProdKgH, 0)} ${snap.isBatch ? 'kg/batch' : 'kg/h'}${finite(annualKt) ? ` (${fixed(annualKt, 1)} kt/y)` : ''}</strong></div>` : ''}
              <div class="pfd-readout-row"><span>${tr('질량수지 오차', 'Mass Bal. Err')}</span><strong style="color:var(--ok)">${finite(displayMassErr) ? `${scientific(displayMassErr, 1)}% OK` : '—'}</strong></div>
            </div>
          </div>
        </div>

        ${state.trainUnits.length > 1 && selUnit ? `
          <div class="pfd-inspector" id="pfd-unit-inspector">
            <span class="pfd-inspector-title">${tr('선택 설비 설정', 'Unit Inspector')} · ${escape(selUnit.tag)}</span>
            <div class="pfd-inspector-fields">
              <div class="field">
                <label class="field-label" for="unit-tag-input">${tr('설비 태그', 'Unit Tag')}</label>
                <input id="unit-tag-input" type="text" value="${escape(selUnit.tag)}" maxlength="24" ${calculationBusy() ? 'disabled' : ''} />
              </div>
              <div class="field">
                <label class="field-label" for="unit-status-select">${tr('운전 상태', 'Status')}</label>
                <select id="unit-status-select" ${calculationBusy() ? 'disabled' : ''}>
                  <option value="online" ${selUnit.status === 'online' ? 'selected' : ''}>${tr('운전 중 (Online)', 'Online')}</option>
                  <option value="standby" ${selUnit.status === 'standby' ? 'selected' : ''}>${tr('대기 · 디코킹 (Standby)', 'Standby / Decoking')}</option>
                </select>
              </div>
              <div class="field">
                <label class="field-label" for="unit-temp-delta">${tr('개별 온도 편차 ΔT (°C)', 'Temp. Offset ΔT (°C)')}</label>
                <input id="unit-temp-delta" type="number" step="1" min="-150" max="150" value="${Number.isFinite(selUnit.temp_delta_c) ? escape(selUnit.temp_delta_c) : ''}" ${calculationBusy() ? 'disabled' : ''} />
              </div>
              <div class="field">
                <label class="field-label" for="unit-load-pct">${state.trainTopology === 'parallel' ? tr('부하율 (%)', 'Load Share (%)') : tr('단 비중 (%)', 'Stage Weight (%)')}</label>
                <input id="unit-load-pct" type="number" step="5" min="10" max="300" value="${Number.isFinite(selUnit.load_pct) ? escape(selUnit.load_pct) : ''}" ${calculationBusy() ? 'disabled' : ''} />
              </div>
            </div>
            <button type="button" class="button primary sim-run-btn" id="unit-apply-run-btn" ${calculationBusy() ? 'disabled' : ''}>${tr('적용 및 트레인 재계산', 'Apply & Re-solve Train')}</button>
          </div>` : ''}

        ${useTrain && unitResults.length ? `
          <div class="table-wrap" style="margin-top:12px">
            <table class="stream-table">
              <thead>
                <tr>
                  <th>${tr('설비 태그', 'Tag')}</th>
                  <th>${tr('운전 상태', 'Status')}</th>
                  <th class="num-col">${tr('운전 온도 (°C)', 'Temp (°C)')}</th>
                  <th class="num-col">${tr(`유입 유량 (${snap.isBatch ? 'kg' : 'kg/h'})`, `Feed (${snap.isBatch ? 'kg' : 'kg/h'})`)}</th>
                  <th class="num-col">${state.trainTopology === 'series' ? tr('누적 수율', 'Cum. Yield') : tr('유닛 수율', 'Unit Yield')} (${escape(displayUnit)})</th>
                  <th class="num-col">${state.trainTopology === 'series' ? tr('단별 증가 (+Δ)', 'Stage Gain (+Δ)') : tr(`제품 생산량 (${snap.isBatch ? 'kg' : 'kg/h'})`, `Output (${snap.isBatch ? 'kg' : 'kg/h'})`)}</th>
                  <th class="num-col">${tr('질량수지 오차 (%)', 'Mass Err (%)')}</th>
                </tr>
              </thead>
              <tbody>
                ${unitResults.map(ur => `
                  <tr>
                    <td><strong>${escape(ur.tag)}</strong></td>
                    <td><span class="bench-badge ${ur.status === 'online' ? 'ok' : 'neutral'}">${ur.status === 'online' ? tr('운전 중', 'Online') : tr('대기/정비', 'Standby')}</span></td>
                    <td class="num-col">${finite(ur.operating_temperature_c) ? fixed(ur.operating_temperature_c, 1) : '—'}${ur.temp_delta_c ? ` (${ur.temp_delta_c > 0 ? '+' : ''}${ur.temp_delta_c})` : ''}</td>
                    <td class="num-col">${fixed(ur.feed_rate_kg_h, 1)}</td>
                    <td class="num-col"><strong>${finite(ur.primary_yield) ? fixed(ur.primary_yield, 2) : '—'}</strong></td>
                    <td class="num-col">${state.trainTopology === 'series' ? (finite(ur.stage_gain) ? `${ur.stage_gain >= 0 ? '+' : ''}${fixed(ur.stage_gain, 2)}` : '—') : fixed(ur.product_mass_kg_h, 1)}</td>
                    <td class="num-col">${scientific(ur.mass_balance_error_pct, 2)}</td>
                  </tr>`).join('')}
              </tbody>
            </table>
          </div>` : ''}
      </div>
      <div class="pfd-meta-bar">
        <span>${useTrain && train?.modeling_note ? escape(tx(train.modeling_note)) : `<strong>Unit Op:</strong> R-101 (${escape(rt)}) · <strong>Solver:</strong> ${escape(tx(schema.solver_summary))}`}</span>
        <span><code>${escape(tx(schema.equation_summary))}</code></span>
      </div>
    </section>`;
}

function renderStreamSummaryTable() {
  if (!state.result) return '';
  const snap = _extractOperatingSnapshot();
  const balance = state.result.balance || {};
  const pm = state.result.primary_metric || {};
  const est = state.result.learned_estimate;
  const inMass = balance.inlet_mass_kg_h ?? balance.wet_inlet_mass_kg_h ?? snap.feed;
  const outMass = balance.outlet_mass_kg_h ?? balance.wet_outlet_mass_kg_h;
  const massErr = balance.mass_balance_error_pct;
  const rt = (state.result.reactor_type || state.activeSchema?.reactor_type || 'PFR').toUpperCase();

  return `
    <section class="panel" id="stream-results">
      <div class="panel-head">
        <div>
          <h2>${tr('스트림 물성 · 물질수지 요약 (Stream Results)', 'Stream Results & Material Balance')}</h2>
          <small>MATERIAL STREAM SUMMARY · S-101 FEED VS S-102 EFFLUENT</small>
        </div>
        <span class="panel-tag">${escape(rt)} · MASS BAL ${finite(massErr) && Math.abs(massErr) < 1e-4 ? 'PASS' : 'CHECK'}</span>
      </div>
      <div class="section-body" style="padding-top:8px">
        <div class="table-wrap" style="margin-top:4px">
          <table class="stream-table">
            <thead>
              <tr>
                <th>${tr('항목 (Property)', 'Property')}</th>
                <th class="num-col"><span class="stream-tag feed">S-101</span> ${tr('유입 (Feed)', 'Feed')}</th>
                <th class="num-col"><span class="stream-tag effluent">S-102</span> ${tr('출구 (Effluent)', 'Effluent')}</th>
                <th>${tr('단위 (Unit)', 'Unit')}</th>
              </tr>
            </thead>
            <tbody>
              <tr>
                <td><strong>${tr('온도 (Temperature)', 'Temperature')}</strong></td>
                <td class="num-col">${snap.tIn !== null ? fixed(snap.tIn, 2) : '—'}</td>
                <td class="num-col">${snap.tOut !== null ? fixed(snap.tOut, 2) : '—'}</td>
                <td>°C</td>
              </tr>
              <tr>
                <td><strong>${tr('압력 (Pressure)', 'Pressure')}</strong></td>
                <td class="num-col">${snap.inletPress !== null ? fixed(snap.inletPress, 3) : '1.013'}</td>
                <td class="num-col">${snap.press !== null ? fixed(snap.press, 3) : '1.013'}</td>
                <td>bar(a)</td>
              </tr>
              <tr>
                <td><strong>${snap.isBatch ? tr('배치당 질량', 'Mass per Batch') : tr('총 질량유량 (Total Mass Flow)', 'Total Mass Flow')}</strong></td>
                <td class="num-col">${fixed(inMass, 2)}</td>
                <td class="num-col">${fixed(outMass, 2)}</td>
                <td>${snap.isBatch ? 'kg/batch' : 'kg/h'}</td>
              </tr>
              <tr>
                <td><strong>${escape(tx(pm.label || tr('주 생성물 수율', 'Primary Yield')))} (${tr('원본 물리', 'Physics')})</strong></td>
                <td class="num-col">0.00</td>
                <td class="num-col"><strong>${fixed(pm.value)}</strong></td>
                <td>${escape(pm.unit || 'wt%')}</td>
              </tr>
              ${est?.status === 'applied' && finite(est.calibrated_value) ? `
                <tr>
                  <td><strong>${tr('지속 학습 보정 추정', 'Calibrated Estimate')} (v${escape(est.version)})</strong></td>
                  <td class="num-col">—</td>
                  <td class="num-col"><strong style="color:var(--ok)">${fixed(est.calibrated_value)}</strong></td>
                  <td>${escape(est.unit || pm.unit || 'wt%')}</td>
                </tr>` : ''}
              <tr>
                <td><strong>${tr('질량수지 상대 오차 (Mass Balance Error)', 'Mass Balance Error')}</strong></td>
                <td class="num-col">—</td>
                <td class="num-col">${scientific(massErr, 2)}</td>
                <td>%</td>
              </tr>
            </tbody>
          </table>
        </div>
        ${renderHmbUtilities(state.result?.hmb_analysis, state.showAllSpecies)}
      </div>
    </section>`;
}

function renderBenchmarkComparison() {
  const bc = state.result?.benchmark_comparison;
  if (!bc) return '';
  const nearest = bc.nearest;
  const rows: Json[] = bc.comparisons || [];
  return `
    <section class="panel" id="public-benchmarks">
      <div class="panel-head">
        <div><h2>${tr('공개 문헌 벤치마크 대조 · 운전 환경 일치도', 'Literature Benchmark Comparison · Condition Match')}</h2><small>PUBLIC LITERATURE BENCHMARK DIAGNOSTICS</small></div>
        <span class="panel-tag">${bc.available ? `${bc.count} REFERENCES` : 'NO DATA'}</span>
      </div>
      <div class="section-body">
        <div class="bench-guidance">${escape(tx(bc.guidance))}</div>
        ${nearest ? `
          <div class="bench-summary-grid">
            <div class="bench-stat">
              <span>${tr('최인접 문헌 환경 일치도', 'Nearest Lit. Match')}</span>
              <strong>${fixed(nearest.environment_match_pct, 1)}%</strong>
              <small>${escape(nearest.reactor_type)} · ${nearest.same_reactor ? tr('동일 반응기', 'Same reactor') : tr('다른 반응기 참고', 'Different reactor ref.')}</small>
            </div>
            <div class="bench-stat">
              <span>${tr('현재 모델 예측값', 'Predicted Value')}</span>
              <strong>${fixed(nearest.predicted_value, 2)} <small>${escape(nearest.unit)}</small></strong>
              <small>${escape(tx(nearest.observed_label))}</small>
            </div>
            <div class="bench-stat">
              <span>${tr('문헌 기준값 (보고 범위)', 'Literature Ref. (Range)')}</span>
              <strong>${fixed(nearest.observed_value, 2)} <small>${escape(nearest.unit)}</small></strong>
              <small>${nearest.observed_range ? `${nearest.observed_range[0]} ~ ${nearest.observed_range[1]} ${escape(nearest.unit)}` : ''}</small>
            </div>
            <div class="bench-stat">
              <span>${tr('문헌 범위 대조 판정', 'Range Check')}</span>
              <strong>${nearest.within_observed_range === true ? `<span class="bench-badge ok">${tr('문헌 범위 내', 'Within Range')}</span>` : nearest.within_observed_range === false ? `<span class="bench-badge warn">${tr('범위 외 편차', 'Out of Range')}</span>` : `<span class="bench-badge neutral">${tr('참고 비교', 'Reference')}</span>`}</strong>
              <small>${finite(nearest.delta_from_benchmark) ? `${tr('기준 대비', 'Δ vs Ref.')} ${nearest.delta_from_benchmark > 0 ? '+' : ''}${fixed(nearest.delta_from_benchmark, 2)} ${escape(nearest.unit)}` : ''}</small>
            </div>
          </div>
          <div class="table-wrap" style="margin-top:12px">
            <table>
              <thead>
                <tr><th>${tr('반응기', 'Reactor')}</th><th>${tr('문헌 / 운전 환경', 'Study / Conditions')}</th><th>${tr('환경 일치도', 'Match')}</th><th>${tr('예측값', 'Predicted')}</th><th>${tr('문헌 보고 범위', 'Reported Range')}</th><th>${tr('출처', 'Source')}</th></tr>
              </thead>
              <tbody>
                ${rows.map(r => `
                  <tr>
                    <td>${reactorBadge(r.reactor_type, r.same_reactor)}</td>
                    <td>
                      <strong>${escape(tx(r.title))}</strong>
                      <div style="font-size:10px;color:#5c7087;margin-top:2px">${escape(tx(r.environment_summary))}</div>
                    </td>
                    <td><strong>${fixed(r.environment_match_pct, 0)}%</strong></td>
                    <td><strong>${fixed(r.predicted_value, 2)}</strong> <small>${escape(r.unit)}</small></td>
                    <td>${fixed(r.observed_value, 1)} (${r.observed_range?.[0]}~${r.observed_range?.[1]} ${escape(r.unit)})</td>
                    <td>
                      <div style="font-size:10px;color:#3b4f66">${escape(r.citation)}</div>
                      ${r.doi_or_url ? `<a class="bench-link" href="${escape(r.doi_or_url)}" target="_blank" rel="noopener noreferrer">${tr('문헌 링크', 'DOI / Link')}</a>` : ''}
                    </td>
                  </tr>
                `).join('')}
              </tbody>
            </table>
          </div>
        ` : ''}
      </div>
    </section>`;
}

function trainBalanceRows(train: Json): [string, number, string][] {
  const s = train.summary;
  const massUnit = s.is_batch ? 'kg/batch' : 'kg/h';
  const rows: [string, number, string][] = [
    [tr('전체 유입 질량', 'Total inlet mass'), s.total_inlet_mass_kg_h, massUnit],
    [tr('전체 출구 질량', 'Total outlet mass'), s.total_outlet_mass_kg_h, massUnit],
    [tr('주 생성물 생산량', 'Primary product output'), s.total_primary_product_kg_h, massUnit],
    [tr('주 생성물 수율', 'Primary yield'), s.blended_primary_yield, s.unit],
    [tr('보정 수율', 'Calibrated yield'), s.blended_calibrated_yield, s.unit],
    [tr('전환율', 'Conversion'), s.blended_conversion_pct, '%'],
    [tr('질량수지 오차', 'Mass balance error'), s.plant_mass_balance_error_pct, '%'],
    [tr('열부하', 'Heat duty'), s.is_batch ? s.heat_duty_mj_batch : s.heat_duty_mw, s.is_batch ? 'MJ/batch' : 'MW'],
    [tr('총 열부하 중 단간 가열·냉각', 'Interstage contribution to total duty'), s.interstage_heat_duty_kw, 'kW'],
    [tr('열 원단위', 'Specific heat duty'), s.specific_heat_duty_gj_per_t, 'GJ/t'],
    [tr('원료 원단위', 'Feed to product ratio'), s.feed_to_product_t_per_t, 't/t'],
    [tr('연간 생산량', 'Annual capacity'), s.annual_capacity_kt_yr, 'kt/y'],
    [tr('직접 CO₂ 배출량', 'Direct CO₂'), s.direct_co2_kg_per_t_product, 'kg/t'],
  ];
  return rows.filter(([, value]) => finite(value));
}

function renderTrainResults() {
  const train = state.trainResult;
  const s = train?.summary;
  const rt = state.activeSchema?.reactor_type;
  const baseline = state.baseline?.primary_metric;
  const diff = s && finite(baseline?.value) && train?.primary_metric.key === baseline.key
    ? s.blended_primary_yield - baseline.value : null;
  const massUnit = s?.is_batch ? 'kg/batch' : 'kg/h';
  return `
    <div class="results" id="results">
      <div class="result-header">
        <span id="result-status" class="status"><i></i>${escape(resultStatus())}</span>
        ${s ? `<span>${fixed(s.runtime_s, 3)} s</span>` : ''}
      </div>
      <section class="panel" id="stream-results">
        <div class="panel-head">
          <div>
            <h2>${tr('트레인 전체 물질수지 · 열부하', 'Train material balance and duty')}</h2>
            <small>${escape(rt)} · ${state.trainTopology === 'series' ? 'SERIES' : 'PARALLEL'} · ${state.trainUnits.length} UNITS</small>
          </div>
          <button type="button" class="button sm" id="export-hmb-csv-btn">${tr('트레인 요약 CSV', 'Train summary CSV')}</button>
        </div>
        ${train && s ? `<div class="section-body" id="train-totals">
          <div class="balances">
            <div class="balance"><span>${s.is_batch ? tr('배치당 장입 질량', 'Batch charge') : tr('전체 유입 질량유량', 'Total inlet mass flow')}</span><strong>${fixed(s.total_inlet_mass_kg_h, 2)}<small>${massUnit}</small></strong></div>
            <div class="balance"><span>${s.is_batch ? tr('배치당 출구 질량', 'Batch outlet mass') : tr('전체 출구 질량유량', 'Total outlet mass flow')}</span><strong>${fixed(s.total_outlet_mass_kg_h, 2)}<small>${massUnit}</small></strong></div>
            <div class="balance"><span>${tr('주 생성물 생산량', 'Primary product output')}</span><strong>${fixed(s.total_primary_product_kg_h, 2)}<small>${massUnit}</small></strong></div>
            <div class="balance"><span>${tr('주 생성물 수율', 'Primary yield')}</span><strong>${fixed(s.blended_primary_yield)}<small>${escape(s.unit)}</small></strong></div>
          </div>
          ${diff !== null ? `<p class="note">${tr('기준 수율 대비', 'Yield vs baseline')} ${diff > 0 ? '+' : ''}${fixed(diff)} %p</p>` : ''}
          <div class="table-wrap">
            <table class="stream-table">
              <thead><tr><th>${tr('항목', 'Metric')}</th><th class="num-col">${tr('트레인 전체', 'Plant total')}</th><th>${tr('단위', 'Unit')}</th></tr></thead>
              <tbody>${trainBalanceRows(train).map(([label, value, unit]) => `
                <tr><td>${escape(label)}</td><td class="num-col">${value && Math.abs(value) < 0.001 ? scientific(value) : fixed(value, 4)}</td><td>${escape(unit)}</td></tr>`).join('')}</tbody>
            </table>
          </div>
          <p class="note">${escape(tx(train.modeling_note))}</p>
          <p class="note">${tr('성분별 물질수지와 반응 프로파일은 1기 모드에서 확인할 수 있습니다.', 'Species balances and reaction profiles are available in single-unit mode.')}</p>
        </div>` : ''}
      </section>
    </div>`;
}

function renderResults() {
  if (state.trainUnits.length > 1) return renderTrainResults();
  const balance = state.result?.balance || {};
  const solver = state.result?.solver || {};
  const inMass = balance.inlet_mass_kg_h ?? balance.wet_inlet_mass_kg_h;
  const outMass = balance.outlet_mass_kg_h ?? balance.wet_outlet_mass_kg_h;
  const schema = state.activeSchema;
  const rt = state.result?.reactor_type || schema?.reactor_type || 'PFR';

  return `
    <div class="results" id="results">
      <div class="result-header">
        <span id="result-status" class="status ${!state.result || state.busy || resultIsStale() ? 'pending' : ''}"><i></i>${escape(resultStatus())}</span>
        <span style="font-family:var(--font-mono);font-size:10px">${state.lastCalculated ? `${escape(state.lastCalculated)} · ${fixed(solver.runtime_s, 3)} s` : 'REAL KINETICS & THERMODYNAMICS'}</span>
      </div>
      ${renderDynamicKpis()}
      <div class="charts">
        <section class="panel"><div class="panel-head"><div><h2>${tr('출구 생성물 분포', 'Outlet Product Distribution')}</h2><small>PRODUCT DISTRIBUTION</small></div><span class="panel-tag">wt% / mol%</span></div><div class="chart-body">${renderProductBars()}</div></section>
        <section class="panel"><div class="panel-head"><div><h2>${escape(tx(state.result?.chart_profile?.title || tr('반응 프로파일', 'Reaction Profile')))}</h2><small>CALCULATED PROFILE</small></div><span class="panel-tag">${escape(rt)}</span></div><div class="chart-body">${renderChartProfile()}</div></section>
      </div>
      ${renderStreamSummaryTable()}
      <div class="balances">
        <div class="balance"><span>${rt === 'BR' ? tr('배치당 장입 질량', 'Batch Charge') : tr('전체 유입 질량유량', 'Total Inlet Mass Flow')}</span><strong>${fixed(inMass, 1)}<small>${rt === 'BR' ? 'kg/batch' : 'kg/h'}</small></strong></div>
        <div class="balance"><span>${rt === 'BR' ? tr('배치당 출구 질량', 'Batch Outlet Mass') : tr('전체 출구 질량유량', 'Total Outlet Mass Flow')}</span><strong>${fixed(outMass, 1)}<small>${rt === 'BR' ? 'kg/batch' : 'kg/h'}</small></strong></div>
        <div class="balance"><span>${tr('질량수지 오차', 'Mass Balance Error')}</span><strong>${scientific(balance.mass_balance_error_pct, 2)}<small>%</small></strong></div>
        <div class="balance"><span>${tr('내부 라이브러리 저장', 'Data Library Save')}</span><strong>${state.result?.library_record_id ? tr('자동 보존됨', 'Auto-saved') : tr('대기', 'Pending')}<small>${state.result?.library_record_id ? state.result.library_record_id.slice(0, 14) : ''}</small></strong></div>
      </div>
      ${renderBenchmarkComparison()}
      <section class="panel">
        <div class="panel-head"><div><h2>${tr('적용 반응식 · 문헌 근거 · 계산 한계', 'Equations · Literature · Model Limitations')}</h2><small>MODEL PROVENANCE & ASSUMPTIONS</small></div>${icon('info')}</div>
        <div class="section-body">
          <div class="equation">${escape(tx(state.result?.equations || schema?.equation_summary || ''))}<br/><span style="opacity:.85">${tr('출처:', 'Reference:')} ${escape(tx(state.result?.reference || schema?.reference || ''))}</span></div>
          <ul class="warning-list" style="margin-top:12px">
            ${(state.result?.limitations || schema?.limitations || []).map((msg: string) => `<li>${escape(tx(msg))}</li>`).join('')}
            ${(state.result?.warnings || []).map((msg: string) => `<li>${escape(tx(msg))}</li>`).join('')}
          </ul>
        </div>
      </section>
    </div>`;
}

function renderLearnedEstimate() {
  if (!state.result) return '';
  const estimate = state.trainUnits.length > 1 ? null : state.result?.learned_estimate;
  const prod = state.recommendation?.product;

  // Legacy Naphtha residual model card (preserves strict separation)
  if (state.activeModelId === 'naphtha_steam_cracking_pfr' && estimate?.status === 'applied' && estimate.estimated_yields) {
    const learned = estimate.estimated_yields;
    return `<section class="panel section" id="learned-estimate"><div class="panel-head"><div><h2>${tr('실측 학습 보정 수율 (나프타)', 'Measured Residual Estimate (Naphtha)')}</h2><small>${tr('MEASURED RESIDUAL ESTIMATE · 별도 결과', 'MEASURED RESIDUAL ESTIMATE · SEPARATE OUTPUT')}</small></div><span class="panel-tag">${escape(estimate.model_id)}</span></div><div class="section-body"><div class="first-order-grid"><div class="first-order-value"><span>${tr('에틸렌 보정 추정 · wt%', 'Ethylene Calibrated · wt%')}</span><strong>${fixed(learned.ethylene_yield_pct)}</strong></div><div class="first-order-value"><span>${tr('프로필렌 보정 추정 · wt%', 'Propylene Calibrated · wt%')}</span><strong>${fixed(learned.propylene_yield_pct)}</strong></div></div><p class="note">${tr('위 PFR 수율·성분 프로파일·질량수지는 원본 계산입니다.', 'The PFR yields, profiles, and balances above remain pure physics calculations.')}</p></div></section>`;
  }

  // Multi-chemical continual self-learning panel (existing + new data -> LOGO-CV promotion)
  const pm = state.result.primary_metric || {};
  const activeModels: Json[] = state.continualStatus?.active_models || [];
  const currentActive = activeModels.find(m => m.product_id === prod?.id && m.model_id === state.activeModelId);
  const currentReport = (state.continualStatus?.latest_reports || []).find((r: Json) => r.product_id === prod?.id && r.model_id === state.activeModelId);

  return `
    <section class="panel section" id="continual-learning">
      <div class="panel-head">
        <div>
          <h2>${tr('지속 자체 학습 · 실측 보정 추정 (기존 + 신규 데이터)', 'Continual Residual Self-Learning (Existing + New Data)')}</h2>
          <small>CONTINUAL RESIDUAL SELF-LEARNING · LOGO-CV VERIFIED</small>
        </div>
        <span class="panel-tag">${state.trainUnits.length > 1 ? 'TRAIN' : estimate?.status === 'applied' ? `ACTIVE v${escape(estimate.version)}` : currentActive ? `v${escape(currentActive.version)} (${tr('도메인 외', 'OUT OF DOMAIN')})` : 'COLLECTING DATA'}</span>
      </div>
      <div class="section-body">
        ${state.trainUnits.length > 1 ? '' : estimate?.status === 'applied' ? `
          <div class="continual-grid">
            <div class="bench-stat"><span>${tr('원본 물리 예측값', 'Raw Physics Prediction')}</span><strong>${fixed(estimate.physics_value, 2)} <small>${escape(estimate.unit)}</small></strong><small>${tr('1차 원리 반응기 계산', 'First-principles solver')}</small></div>
            <div class="bench-stat"><span>${tr(`지속 학습 보정 추정 (v${escape(estimate.version)})`, `Calibrated Estimate (v${escape(estimate.version)})`)}</span><strong>${fixed(estimate.calibrated_value, 2)} <small>${escape(estimate.unit)}</small></strong><small>${tr('잔차 보정', 'Residual')} ${estimate.residual_correction >= 0 ? '+' : ''}${fixed(estimate.residual_correction, 2)}</small></div>
            <div class="bench-stat"><span>${tr('독립 실험군 교차검증 MAE', 'LOGO-CV MAE')}</span><strong>${fixed(estimate.validation?.candidate_mae, 3)} <small>${escape(estimate.unit)}</small></strong><small>${tr(`원본 ${fixed(estimate.validation?.baseline_mae, 3)} 대비 ${fixed(estimate.validation?.relative_improvement_pct, 1)}% 개선`, `${fixed(estimate.validation?.relative_improvement_pct, 1)}% better than ${fixed(estimate.validation?.baseline_mae, 3)}`)}</small></div>
            <div class="bench-stat"><span>${tr('누적 학습 데이터', 'Training Dataset')}</span><strong>${escape(estimate.counts?.distinct_conditions ?? '—')}${tr('건', ' pts')}</strong><small>${tr(`독립 실험군 ${estimate.counts?.independent_groups ?? '—'}개`, `${estimate.counts?.independent_groups ?? '—'} independent groups`)}</small></div>
          </div>` : `
          <p class="note" style="margin-top:0">
            ${estimate?.status === 'out_of_domain'
              ? tr(`승인된 지속 학습 모델 v${escape(estimate.version)}이 있으나, 현재 운전 조건이 학습 데이터 범위를 벗어나 원본 물리 모델을 그대로 표시합니다.`, `Approved calibrated model v${escape(estimate.version)} exists, but current conditions lie outside its training domain; showing raw physics baseline.`)
              : currentReport?.message
                ? escape(tx(currentReport.message))
                : tr('새 실측 데이터가 들어오면 기존 누적 데이터와 함께 독립 실험군 교차검증(LOGO-CV)으로 자동 재학습하며, 물리 기준 대비 오차가 5% 이상 개선될 때만 새 보정 버전(v1→v2→…)으로 승격됩니다 (최소 조건 6건 · 독립 실험군 3개).', 'New measurements trigger leak-free LOGO-CV retraining alongside historical data; models promote (v1→v2→…) only when out-of-group MAE improves by ≥5% (min 6 distinct conditions across 3 independent groups).')}
          </p>`}
        ${state.trainUnits.length > 1 ? `
          <div class="eng-inline-warn" id="quick-meas-multi-warn" style="margin-bottom:10px">
            ⚠ ${tr(`다중 반응기 트레인(${state.trainUnits.length}기) 모드에서는 단일 반응기 기준 실측 데이터를 등록할 수 없습니다. 1기(단일 반응기) 모드로 전환하고 재계산한 뒤 실측값을 등록하세요.`, `Single-reactor measurement registration is disabled in multi-reactor train (${state.trainUnits.length}u) mode. Switch back to 1-unit mode and solve before logging measurements.`)}
          </div>` : ''}
        <form id="quick-measurement-form" class="quick-meas-form">
          <div class="field">
            <label class="field-label" for="quick-meas-yield">${tr('현재 조건 실측 수율', 'Measured Yield')} (${escape(pm.unit || 'wt%')})</label>
            <input id="quick-meas-yield" type="number" step="any" min="0" max="100" value="${escape(state.quickMeasYield)}" placeholder="${tr('예:', 'e.g.,')} ${fixed(pm.value, 1)}" ${calculationBusy() || state.trainUnits.length > 1 ? 'disabled' : ''} required />
          </div>
          <div class="field">
            <label class="field-label" for="quick-meas-group">${tr('독립 실험군 · 캠페인 ID', 'Campaign / Group ID')}</label>
            <input id="quick-meas-group" type="text" value="${escape(state.quickMeasGroup)}" placeholder="${tr('예: campaign_A', 'e.g., campaign_A')}" ${calculationBusy() || state.trainUnits.length > 1 ? 'disabled' : ''} required />
          </div>
          <div class="field">
            <label class="field-label" for="quick-meas-source">${tr('데이터 출처', 'Data Source')}</label>
            <input id="quick-meas-source" type="text" value="${escape(state.quickMeasSource)}" placeholder="${tr('예: pilot_run_2026', 'e.g., pilot_run_2026')}" ${calculationBusy() || state.trainUnits.length > 1 ? 'disabled' : ''} required />
          </div>
          <div style="display:flex;gap:8px;flex-wrap:wrap">
            <button class="button primary" type="submit" ${calculationBusy() || state.trainUnits.length > 1 || !state.result || resultIsStale() ? 'disabled' : ''}>${state.quickMeasBusy ? `<span class="spin"></span>${tr('등록·재학습 중…', 'Saving & Retraining…')}` : tr('실측 등록 · 지속 학습', 'Log & Retrain')}</button>
            <button class="button" type="button" id="manual-continual-train-btn" ${calculationBusy() ? 'disabled' : ''}>${tr('전체 재학습', 'Retrain All')}</button>
            <button class="button" type="button" id="import-literature-train-btn" ${calculationBusy() ? 'disabled' : ''}>${tr('검증된 공개 논문 데이터 불러와 지속 학습', 'Import Verified Literature & Train')}</button>
          </div>
        </form>
        ${state.quickMeasNotice ? `<p class="library-notice" role="status" style="margin-top:10px">${escape(tx(state.quickMeasNotice))}</p>` : ''}
        ${state.quickMeasError ? `<p class="error" role="alert" style="margin-top:10px">${escape(tx(state.quickMeasError))}</p>` : ''}
        ${activeModels.length ? `
          <div class="table-wrap" style="margin-top:12px">
            <table>
              <thead><tr><th>${tr('물질 · 모델', 'Product · Model')}</th><th>${tr('활성 버전', 'Version')}</th><th>${tr('누적 조건 / 실험군', 'Conditions / Groups')}</th><th>${tr('원본 MAE → 보정 MAE', 'Physics MAE → Cal. MAE')}</th><th>${tr('개선율', 'Gain')}</th></tr></thead>
              <tbody>
                ${activeModels.map(m => `<tr><td><strong>${escape(m.product_id)}</strong> · ${escape(m.model_id)}</td><td><span class="bench-badge ok">v${escape(m.version)}</span></td><td>${escape(m.counts?.distinct_conditions)}${tr('건', '')} / ${escape(m.counts?.independent_groups)}${tr('군', ' grp')}</td><td>${fixed(m.validation?.baseline_mae, 3)} → <strong>${fixed(m.validation?.candidate_mae, 3)}</strong> ${escape(m.target_unit)}</td><td>+${fixed(m.validation?.relative_improvement_pct, 1)}%</td></tr>`).join('')}
              </tbody>
            </table>
          </div>` : ''}
        ${state.literatureReport?.evaluations?.length ? `
          <div style="margin-top:16px;padding-top:14px;border-top:1px solid var(--line-soft)">
            <div style="display:flex;justify-content:space-between;align-items:baseline;gap:8px;flex-wrap:wrap;margin-bottom:8px">
              <strong style="font-size:12px;color:var(--ink)">${tr('검증된 공개 학술논문 실측 데이터 · 도메인 제한 실험군별 교차검증(LOGO-CV) 정확도 테스트', 'Verified Peer-Reviewed Dataset · Domain-Gated LOGO-CV Accuracy Report')}</strong>
              <small style="font-size:11px;color:var(--muted)">${tr(`총 ${escape(state.literatureReport.summary?.total_experimental_rows)}건 · ${escape(state.literatureReport.summary?.unique_literature_sources)}편 문헌 · 승인 ${escape(state.literatureReport.summary?.promoted_model_pairs)}개 / 물리기준 유지 ${escape(state.literatureReport.summary?.kept_physics_baseline_pairs)}개`, `${escape(state.literatureReport.summary?.total_experimental_rows)} rows · ${escape(state.literatureReport.summary?.unique_literature_sources)} sources · ${escape(state.literatureReport.summary?.promoted_model_pairs)} promoted / ${escape(state.literatureReport.summary?.kept_physics_baseline_pairs)} kept baseline`)}</small>
            </div>
            <div class="table-wrap">
              <table>
                <thead><tr><th>${tr('물질 · 모델', 'Product · Model')}</th><th>${tr('조건 / 실험군', 'Cond / Campaigns')}</th><th>${tr('도메인 내 검증', 'In-Domain CV')}</th><th>${tr('원본 물리 MAE', 'Physics MAE')}</th><th>${tr('보정 LOGO-CV MAE', 'LOGO-CV MAE')}</th><th>${tr('개선율', 'Gain')}</th><th>${tr('검증 판정', 'Decision')}</th></tr></thead>
                <tbody>
                  ${(state.literatureReport.evaluations as Json[]).map(ev => `
                    <tr>
                      <td><strong>${escape(state.prefs.lang === 'en' ? (ev.product_name_en || tx(ev.product_name_ko)) : ev.product_name_ko)}</strong> · ${escape(tx(ev.model_short_name))}</td>
                      <td>${escape(ev.distinct_conditions)}${tr('건', '')} / ${escape(ev.independent_groups)}${tr('군', ' grp')}</td>
                      <td>${ev.cv_in_domain_samples != null && ev.cv_total_samples != null ? `${escape(ev.cv_in_domain_samples)}/${escape(ev.cv_total_samples)}${tr('건', '')} (${escape(ev.cv_in_domain_groups ?? 0)}${tr('군', ' grp')})` : '—'}</td>
                      <td>${fixed(ev.baseline_mae, 2)} ${escape(ev.unit)}</td>
                      <td><strong>${finite(ev.calibrated_logo_cv_mae) ? fixed(ev.calibrated_logo_cv_mae, 2) : '—'}</strong> ${escape(ev.unit)}</td>
                      <td>${finite(ev.relative_improvement_pct) ? `${ev.relative_improvement_pct >= 0 ? '+' : ''}${fixed(ev.relative_improvement_pct, 1)}%` : '—'}</td>
                      <td><span class="bench-badge ${ev.promoted ? 'ok' : ''}">${ev.promoted ? tr('승인 (보정 적용)', 'Promoted') : tr('물리기준 유지', 'Physics Baseline')}</span></td>
                    </tr>`).join('')}
                </tbody>
              </table>
            </div>
          </div>` : ''}
      </div>
    </section>`;
}

function isInactiveParamKey(modelId: string, params: Record<string, any>, key: string): boolean {
  if (modelId !== 'naphtha_steam_cracking_pfr') return false;
  if (key === 'residence_time_s' && params.reactor_basis === 'fixed_geometry') return true;
  if (key === 'coil_length_m' && params.reactor_basis !== 'fixed_geometry') return true;
  return false;
}

function renderSweepSection() {
  const schema = state.activeSchema;
  if (!schema) return '';
  const numericFields = schema.parameter_fields.filter(
    f => f.type === 'number' && schema.bounds[f.key] && !isInactiveParamKey(state.activeModelId, state.params, f.key),
  );
  const rows: Json[] = state.sweep?.results || [];
  const activeField = numericFields.find(f => f.key === (state.sweep?.variable || state.sweepVariable));

  return `
    <section class="panel section" id="sensitivity">
      <div class="panel-head"><div><h2>${tr('운전 변수 민감도 비교', 'Operating Variable Sensitivity (1D)')}</h2><small>${tr('ONE VARIABLE AT A TIME · 자동 라이브러리 저장', 'ONE VARIABLE AT A TIME · AUTO-SAVED TO LIBRARY')}</small></div><span class="panel-tag">SENSITIVITY</span></div>
      <div class="section-body">
        <form id="sweep-form" class="inline-form">
          <div class="field">
            <label class="field-label" for="sweep-variable">${tr('비교할 변수', 'Sweep Variable')}</label>
            <select id="sweep-variable" ${calculationBusy() ? 'disabled' : ''}>
              ${numericFields.map(f => `<option value="${escape(f.key)}" ${state.sweepVariable === f.key ? 'selected' : ''}>${escape(translateFieldLabel(f.label))}${f.unit ? ` (${escape(f.unit)})` : ''}</option>`).join('')}
            </select>
          </div>
          <div class="field">
            <label class="field-label" for="sweep-values">${tr('비교값 · 쉼표로 구분 (2~7개)', 'Values · Comma-separated (2–7)')}</label>
            <input id="sweep-values" value="${escape(state.sweepValues)}" ${calculationBusy() ? 'disabled' : ''} required />
          </div>
          <button class="button primary" type="submit" ${calculationBusy() ? 'disabled' : ''}>${state.sweepBusy ? `<span class="spin"></span>${tr('조건별 계산 중…', 'Sweeping…')}` : tr('민감도 비교 실행', 'Run Sensitivity Sweep')}</button>
        </form>
        <p class="note">${tr('나머지 입력 조건을 고정하고 선택한 변수만 바꾸며 수율 변화를 비교합니다. 완료된 모든 계산점은 내부 라이브러리에 자동 저장됩니다.', 'Holds all other inputs fixed while sweeping the selected variable. Completed points auto-save to the internal SQLite library.')}</p>
        ${state.sweepError ? `<p class="error" role="alert">${escape(tx(state.sweepError))}</p>` : ''}
        ${rows.length ? `
          <p id="sweep-stale-note" hidden>${tr('조건이나 비교값이 변경되었습니다. 민감도 비교를 다시 실행하세요.', 'Inputs or sweep values changed. Run the sensitivity sweep again.')}</p>
          <div class="table-wrap" id="sweep-results">
            <table>
              <thead><tr><th>${escape(activeField ? `${translateFieldLabel(activeField.label)} (${activeField.unit})` : state.sweepVariable)}</th><th>${escape(tx(rows.find(r => r.primary_metric)?.primary_metric?.label || tr('목표 수율', 'Target Yield')))}</th><th>${tr('단위', 'Unit')}</th><th>${tr('상태', 'Status')}</th></tr></thead>
              <tbody>
                ${rows.map(row => `<tr><td>${fixed(row.value, 3)}</td><td><strong>${fixed(row.primary_metric?.value, 2)}</strong></td><td>${escape(row.primary_metric?.unit || 'wt%')}</td><td>${escape(tx(row.message || (row.status === 'completed' ? tr('완료 · 저장됨', 'Completed · Saved') : row.status)))}</td></tr>`).join('')}
              </tbody>
            </table>
          </div>` : ''}
      </div>
    </section>`;
}

function renderNaphthaExtraSections() {
  if (state.activeModelId !== 'naphtha_steam_cracking_pfr') return '';
  const result = state.firstResult;
  const numerical = result?.numerical_conversion_pct ?? result?.conversion_numeric_pct;
  const analytic = result?.analytical_conversion_pct ?? result?.conversion_analytic_pct;
  const error = result?.absolute_error_pp ?? result?.conversion_error_pp;
  const rate = result?.rate_constant_per_s;
  const reaction = result?.reaction?.equation ?? state.firstCatalog?.default_reaction?.equation;
  const fields = [
    ['temperature_c', tr('반응 온도', 'Temperature'), '°C'],
    ['volume_m3', tr('반응기 부피', 'Reactor Volume'), 'm³'],
    ['volumetric_flow_m3_s', tr('일정 부피유량', 'Volumetric Flow'), 'm³/s'],
  ].map(([key, label, unit]) => {
    const range = state.firstCatalog?.bounds?.[key];
    return `<div class="field"><label class="field-label" for="fo-${key}">${label}<small>${unit}</small></label><input id="fo-${key}" data-first-param="${key}" type="number" value="${escape(state.firstParams[key])}" step="any" ${range ? `min="${range.min}" max="${range.max}"` : ''} ${calculationBusy() || !state.firstCatalog ? 'disabled' : ''} required /></div>`;
  }).join('');

  const report = state.report;
  const completed = report?.status === 'completed_out_of_domain_diagnostic';
  const rows: Json[] = completed ? (report.results || []).filter((row: Json) => row.mechanism_variant === 'original' && row.used_for_reactive_error_summary) : [];

  return `
    <section class="panel section" id="first-order"><div class="panel-head"><div><h2>${tr('일차 반응 해석해로 계산 검산', 'First-Order Analytical Verification')}</h2><small>ISOLATED ANALYTICAL VERIFICATION</small></div><span class="panel-tag">${result ? (result.passed ? 'PASSED' : 'CHECK') : 'VERIFICATION'}</span></div><div class="section-body"><p class="note" style="margin-top:0">${tr('문헌의 단일 정반응만 분리해 온도와 부피유량을 일정하게 두고 수치적분 오차를 검산합니다.', 'Isolates a single forward reaction at constant T and volumetric flow to verify ODE solver accuracy.')}</p><form id="first-order-form" class="inline-form" style="margin-top:15px">${fields}<button class="button" type="submit" ${calculationBusy() || !state.firstCatalog ? 'disabled' : ''}>${state.firstBusy ? `<span class="spin"></span>${tr('검산 중…', 'Verifying…')}` : icon('check') + tr('해석해 대조', 'Verify')}</button></form>${state.firstError ? `<p class="error" role="alert" style="margin-top:15px">${escape(tx(state.firstError))}</p>` : ''}<div class="equation">k(T) = A · Tᵇ · exp(−Eₐ / RT)　 &nbsp; τ = V / Q　 &nbsp; X = 1 − exp(−kτ)${reaction ? `<br/>${escape(reaction)}` : ''}</div>${result ? `<div class="first-order-grid"><div class="first-order-value"><span>${tr('속도상수 k(T) · s⁻¹', 'Rate Const. k(T) · s⁻¹')}</span><strong>${scientific(rate, 5)}</strong></div><div class="first-order-value"><span>${tr('수치적분 전환율 · %', 'Numerical Conv. · %')}</span><strong>${fixed(numerical, 8)}</strong></div><div class="first-order-value"><span>${tr('해석해 전환율 · %', 'Analytical Conv. · %')}</span><strong>${fixed(analytic, 8)}</strong></div><div class="first-order-value"><span>${tr('절대 차이 · %p', 'Abs. Error · pp')}</span><strong>${scientific(error, 3)}</strong></div></div>` : ''}</div></section>
    <section class="panel section" id="experimental"><div class="panel-head"><div><h2>${tr('공개 실험과 예측값 비교', 'Public Experimental Comparison')}</h2><small>MEASURED DATA · DOMAIN CHECK</small></div><span class="panel-tag">${completed ? 'REVIEWED' : 'PENDING'}</span></div><div class="section-body"><p class="note" style="margin-top:0"><strong>${tr('톨루엔 / Ar 열분해 (Yuan et al., 2015) · 실제 나프타/스팀과 다른 조건', 'Toluene / Ar pyrolysis (Yuan et al., 2015) · out-of-domain vs steam cracking')}</strong></p>${completed ? `<div class="table-wrap"><table><thead><tr><th>${tr('최고 온도', 'Peak Temp')}</th><th>${tr('성분', 'Species')}</th><th>${tr('관측 몰분율', 'Observed mol frac')}</th><th>${tr('원본 예측 몰분율', 'Predicted mol frac')}</th><th>${tr('절대 오차', 'Abs. Error')}</th></tr></thead><tbody>${rows.map(row => `<tr><td>${row.temperature_k} K</td><td>${escape(row.species)}</td><td>${scientific(row.mole_fraction)}</td><td>${scientific(row.predicted_mole_fraction)}</td><td>${scientific(row.absolute_error_mole_fraction)}</td></tr>`).join('')}</tbody></table></div>` : `<p class="notice">${escape(tx(state.reportError || tr('실험 비교 보고서를 불러오는 중입니다.', 'Loading experimental comparison report…')))}</p>`}</div></section>
  `;
}

function renderComputePill() {
  const st = state.computeStatus;
  if (!st) return `<a class="compute-pill" href="#compute-settings" id="topbar-compute-pill"><span class="compute-pill-dot"></span>${tr('연산장치 확인 중…', 'Checking Device…')}</a>`;
  const hw = st.hardware || {};
  const cls = st.using_gpu ? 'gpu-active' : (hw.gpu_detected ? 'gpu-warn' : '');
  const shortLabel = st.using_gpu
    ? `GPU · ${hw.primary_gpu?.name || st.active_device}`
    : hw.gpu_detected
      ? tr(`GPU 감지됨 (${hw.primary_gpu?.name || 'GPU'})`, `GPU (${hw.primary_gpu?.name || 'GPU'})`)
      : tr(`CPU 모드 (${hw.cpu?.logical_cores ?? '?'}스레드)`, `CPU (${hw.cpu?.logical_cores ?? '?'}t)`);
  return `<a class="compute-pill ${cls}" href="#compute-settings" id="topbar-compute-pill" title="${escape(tx(st.status_note || ''))}"><span class="compute-pill-dot"></span>${escape(shortLabel)}</a>`;
}

function renderComputeSection() {
  const st = state.computeStatus;
  const hw = st?.hardware || {};
  const settings = st?.settings || {};
  const gpus: Json[] = hw.gpus || [];
  const scope = hw.acceleration_scope || {};
  const gpuEnabled = settings.gpu_enabled !== false && settings.mode !== 'cpu';

  return `
    <section class="panel section" id="compute-settings">
      <div class="panel-head">
        <div>
          <h2>${icon('cpu')} ${tr('연산장치 (GPU · CPU) 자동 감지 및 가속 설정', 'Compute Accelerator (GPU / CPU) Detection & Settings')}</h2>
          <small>NVIDIA CUDA (RTX 5070 / BLACKWELL) · APPLE MPS · CPU HYBRID COMPUTE</small>
        </div>
        <span class="panel-tag">${st?.using_gpu ? 'GPU ACTIVE' : hw.gpu_detected ? 'GPU DETECTED' : 'CPU MODE'}</span>
      </div>
      <div class="section-body">
        <div class="compute-controls-bar">
          <div>
            <strong style="font-size:13px;color:var(--ink)">${escape(tx(st?.active_label || tr('연산장치 상태를 불러오는 중입니다…', 'Detecting compute device…')))}</strong>
            <div style="font-size:11px;color:var(--muted);margin-top:3px">${escape(tx(st?.status_note || ''))}</div>
          </div>
          <div class="compute-btn-group">
            <button type="button" class="button ${gpuEnabled ? 'gpu-on' : ''}" id="toggle-gpu-btn" ${calculationBusy() ? 'disabled' : ''}>
              ${gpuEnabled ? tr('⚡ GPU 가속 활용: ON (클릭 시 CPU 전용)', '⚡ GPU Acceleration: ON (Switch to CPU)') : tr('GPU 가속 활용: OFF (클릭 시 자동 활성화)', 'GPU Acceleration: OFF (Enable Auto)')}
            </button>
            <button type="button" class="button" id="detect-compute-btn" ${calculationBusy() ? 'disabled' : ''}>
              ${state.computeBusy ? `<span class="spin"></span>${tr('감지 중…', 'Detecting…')}` : tr('연산장치 다시 감지', 'Re-detect Devices')}
            </button>
            <button type="button" class="button" id="run-compute-bench-btn" ${calculationBusy() ? 'disabled' : ''}>
              ${tr('연산 속도 벤치마크', 'Run Compute Benchmark')}
            </button>
          </div>
        </div>
        ${state.computeNotice ? `<p class="library-notice" role="status" style="margin-top:10px">${escape(tx(state.computeNotice))}</p>` : ''}
        ${state.computeError ? `<p class="error" role="alert" style="margin-top:10px">${escape(tx(state.computeError))}</p>` : ''}
        ${state.computeBenchmark ? `<p class="library-notice" style="margin-top:10px"><strong>${tr('벤치마크 결과:', 'Benchmark:')}</strong> ${escape(tx(state.computeBenchmark.summary_ko))}</p>` : ''}

        <div class="compute-cards">
          <div class="compute-card">
            <h3>CPU · ${escape(hw.cpu?.name || tr('감지 중', 'Detecting'))}</h3>
            <p>${tr('논리 스레드:', 'Logical threads:')} <strong>${escape(hw.cpu?.logical_cores ?? '—')}${tr('개', '')}</strong> (${escape(hw.cpu?.architecture || '')})<br/>${tr('Cantera 3.2 · SciPy BDF · NumPy/BLAS 기본 실행', 'Default engine: Cantera 3.2 · SciPy BDF · NumPy/BLAS')}</p>
          </div>
          ${gpus.length ? gpus.map(g => `
            <div class="compute-card gpu-detected">
              <h3>⚡ GPU · ${escape(g.name)} (${escape(g.id)})</h3>
              <p>VRAM: <strong>${g.vram_total_mb ? `${fixed(g.vram_total_mb, 0)} MB` : tr('확인', 'N/A')}</strong> · Compute Cap: ${escape(g.compute_capability || '—')} · ${tr('드라이버:', 'Driver:')} ${escape(g.driver_version || '—')}<br/>
              ${tr('연산 런타임:', 'Runtime:')} <strong>${g.compute_ready ? tr(`준비 완료 (${escape(g.backend)})`, `Ready (${escape(g.backend)})`) : tr('드라이버 감지됨 · PyTorch/CuPy 설치 필요', 'Driver detected · Install PyTorch/CuPy')}</strong></p>
            </div>
          `).join('') : `
            <div class="compute-card">
              <h3>${tr('전용 GPU (NVIDIA CUDA / Apple MPS)', 'Dedicated GPU (NVIDIA CUDA / Apple MPS)')}</h3>
              <p>${tr('현재 PC에서는 전용 GPU가 감지되지 않았습니다.<br/>RTX 5070 등이 장착된 PC에서 실행 후 <strong>연산장치 다시 감지</strong>를 누르면 자동으로 인식·활성화됩니다.', 'No dedicated GPU detected on this machine.<br/>On a workstation with an RTX 5070 or Apple Silicon GPU, click <strong>Re-detect Devices</strong> to enable acceleration.')}</p>
            </div>
          `}
        </div>

        ${hw.install_hint ? `<p class="note" style="margin-top:10px"><strong>${tr('안내:', 'Hint:')}</strong> ${escape(tx(hw.install_hint))}</p>` : ''}

        <div class="table-wrap" style="margin-top:12px">
          <table>
            <thead><tr><th>${tr('연산 영역', 'Compute Domain')}</th><th>${tr('현재 적용 백엔드 · 가속 범위', 'Active Backend & Acceleration Scope')}</th></tr></thead>
            <tbody>
              <tr><td><strong>${tr('지속 자체 학습 (Ridge · LOGO-CV 행렬)', 'Continual Learning (Ridge · LOGO-CV)')}</strong></td><td>${escape(tx(scope.continual_learning_ridge || 'CPU (NumPy/BLAS)'))}</td></tr>
              <tr><td><strong>${tr('자연어 프롬프트 해석 (선택형 로컬 GPU LLM)', 'Natural-Language Prompt Parser (Optional LLM)')}</strong></td><td>${escape(tx(scope.prompt_local_llm || tr('기본 내장 한국어/영어 NLU + 선택형 Ollama 연동', 'Built-in KO/EN NLU + Optional Local Ollama')))}</td></tr>
              <tr><td><strong>${tr('단일 반응기 강성 ODE 적분 (PFR·CSTR·BR)', 'Stiff Reactor ODE Integration (PFR/CSTR/BR)')}</strong></td><td>${escape(tx(scope.reactor_kinetics_ode || tr('CPU 네이티브 (Cantera 3.2 · SciPy BDF)', 'CPU Native (Cantera 3.2 · SciPy BDF)')))}</td></tr>
            </tbody>
          </table>
        </div>

        <form id="local-llm-form" class="llm-config-form">
          <label class="library-toggle" style="margin-bottom:8px">
            <input id="llm-enabled-checkbox" type="checkbox" ${state.llmEnabledInput ? 'checked' : ''} ${calculationBusy() ? 'disabled' : ''} />
            <span>${tr('로컬 GPU LLM 프롬프트 보조 (Ollama)', 'Local GPU LLM Prompt Assist (Ollama)')}</span>
          </label>
          <div class="field">
            <label class="field-label" for="llm-url-input">${tr('로컬 LLM 엔드포인트 (localhost 전용)', 'Local LLM Endpoint (localhost only)')}</label>
            <input id="llm-url-input" type="text" value="${escape(state.llmUrlInput)}" placeholder="http://127.0.0.1:11434" ${calculationBusy() ? 'disabled' : ''} />
          </div>
          <div class="field">
            <label class="field-label" for="llm-model-input">${tr('로컬 모델 이름', 'Local Model Name')}</label>
            <input id="llm-model-input" type="text" value="${escape(state.llmModelInput)}" placeholder="qwen2.5:7b" ${calculationBusy() ? 'disabled' : ''} />
          </div>
          <button class="button" type="submit" ${calculationBusy() ? 'disabled' : ''}>${tr('로컬 LLM 설정 저장', 'Save Local LLM Settings')}</button>
        </form>
      </div>
    </section>`;
}

function _availableMetrics(): { key: string; label: string; unit: string }[] {
  const fromHmb = state.result?.hmb_analysis?.available_target_metrics;
  if (Array.isArray(fromHmb) && fromHmb.length) return fromHmb;
  const pm = state.result?.primary_metric;
  if (pm?.key) return [{ key: String(pm.key), label: String(pm.label || pm.key), unit: String(pm.unit || '') }];
  return [{ key: 'yield_pct', label: tr('주 생성물 수율', 'Primary Yield'), unit: 'wt%' }];
}

function _currentPredictPayload(): Json | null {
  if (!state.recommendation || !state.activeSchema) return null;
  const body: Json = {
    product_id: state.recommendation.product.id,
    model_id: state.activeModelId,
    reactor_type: state.activeSchema.reactor_type || state.selectedReactorType || undefined,
    parameters: state.params,
  };
  if (state.activeSchema.supports_composition) {
    body.composition = Object.entries(state.composition).map(([species, weight_pct]) => ({ species, weight_pct }));
  }
  return body;
}

function _currentSnippetRequest(): { endpoint: string; payload: Json } | null {
  const base = _currentPredictPayload();
  if (!base) return null;
  if (state.trainUnits.length > 1) {
    return {
      endpoint: '/api/platform/plant-train',
      payload: {
        ...base,
        preference: state.preference,
        topology: state.trainTopology,
        feed_scaling_mode: state.trainFeedMode,
        units: trainUnitInputs(),
      },
    };
  }
  return { endpoint: '/api/platform/predict', payload: base };
}

function _buildPaletteItems(): PaletteItem[] {
  const items: PaletteItem[] = [
    { id: 'action:settings', group: tr('설정', 'Prefs'), label: tr('언어 · 테마 · 화면 밀도 설정 열기', 'Open Preferences (Language / Theme)'), hint: '⚙', keywords: 'settings prefs language english korean dark theme 설정 언어 영어 다크' },
    { id: 'action:lang_toggle', group: tr('설정', 'Prefs'), label: state.prefs.lang === 'en' ? 'Switch Language to 한국어' : 'Switch Language to English', hint: state.prefs.lang === 'en' ? 'KO' : 'EN', keywords: 'language english korean 한글 영어' },
    { id: 'action:guide', group: tr('도움말', 'Guide'), label: tr('반응기 · 설비 도감 열기 (PFR/CSTR/BR 설명)', 'Open Reactor & Equipment Guide'), hint: '?', keywords: 'reactor guide help pfr cstr br equilibrium 반응기 설비 설명 도감 가이드' },
    { id: 'action:run', group: tr('빠른 실행', 'Run'), label: tr('현재 조건 시뮬레이션 실행 (Run)', 'Run Current Simulation'), hint: 'R-101', keywords: 'run 실행 계산 solve' },
    { id: 'action:pin', group: tr('빠른 실행', 'Run'), label: tr('현재 결과 시나리오 고정 (📌)', 'Pin Current Scenario (📌)'), hint: 'A/B Diff', keywords: 'pin snapshot scenario 비교 고정' },
    { id: 'action:hmb_csv', group: tr('내보내기', 'Export'), label: state.trainUnits.length > 1 ? tr('트레인 요약 CSV', 'Train summary CSV') : tr('HMB 전체 성분표 Excel CSV 다운로드', 'Download HMB Stream Table CSV'), hint: 'UTF-8 BOM', keywords: 'csv excel hmb export 다운로드' },
    { id: 'action:python', group: tr('내보내기', 'Export'), label: tr('Python API 재현 코드 보기', 'Show Python API Snippet'), hint: 'Jupyter', keywords: 'python api code jupyter' },
    { id: 'nav:#process-flowsheet', group: tr('이동', 'Jump'), label: tr('PFD 공정 흐름도 · 멀티 리액터', 'PFD Flowsheet & Multi-Reactor Train'), hint: '#process-flowsheet', keywords: 'pfd 흐름도 반응기' },
    { id: 'nav:#stream-results', group: tr('이동', 'Jump'), label: tr('HMB 스트림 · 에너지 · 탄소 원단위', 'HMB Stream · Energy · CO₂'), hint: '#stream-results', keywords: 'stream hmb 열부하 에너지 co2' },
    { id: 'nav:#scenario-board', group: tr('이동', 'Jump'), label: tr('시나리오 스냅샷 A/B 비교 보드', 'Scenario Snapshot A/B Diff Board'), hint: '#scenario-board', keywords: 'scenario diff compare 비교' },
    { id: 'nav:#design-spec', group: tr('이동', 'Jump'), label: tr('목표 수율 역산기 (Design Spec / ADJUST)', 'Design Spec / ADJUST Solver'), hint: '#design-spec', keywords: 'design spec adjust 역산 목표' },
    { id: 'nav:#case-study', group: tr('이동', 'Jump'), label: tr('2D 운전 창 히트맵 (Case Study 2D)', 'Case Study 2D Heatmap'), hint: '#case-study', keywords: 'case study 2d heatmap 히트맵 최적' },
    { id: 'nav:#recycle-loop', group: tr('이동', 'Jump'), label: tr('재순환 · 퍼지 루프 스튜디오', 'Recycle & Purge Loop Studio'), hint: '#recycle-loop', keywords: 'recycle purge 재순환 퍼지' },
    { id: 'nav:#prompt-console', group: tr('이동', 'Jump'), label: tr('AI 자연어 프롬프트 콘솔', 'Natural-Language Prompt Console'), hint: '#prompt-console', keywords: 'ai prompt 자연어' },
    { id: 'nav:#continual-learning', group: tr('이동', 'Jump'), label: tr('지속 학습 · LOGO-CV 검증', 'Continual Learning & LOGO-CV'), hint: '#continual-learning', keywords: 'learning cv 학습' },
    { id: 'nav:#data-library', group: tr('이동', 'Jump'), label: tr('내부 데이터 라이브러리 (SQLite)', 'Internal Data Library (SQLite)'), hint: '#data-library', keywords: 'library db 데이터' },
  ];
  for (const p of state.products) {
    items.push({
      id: `product:${p.id}`,
      group: tr('화학 물질', 'Product'),
      label: `${productName(p)} (${p.formula})`,
      hint: `${tr('권장:', 'Rec:')} ${p.recommended_reactor}`,
      keywords: `${p.name_ko} ${p.name_en} ${p.id} ${(p.aliases || []).join(' ')}`,
    });
  }
  return items;
}

function renderWorkbench() {
  const prod = state.recommendation?.product;
  const availMetrics = _availableMetrics();
  const snap = _extractOperatingSnapshot();
  const isMulti = state.trainUnits.length > 1;
  const useTrain = isMulti && Boolean(state.trainResult?.summary) && !trainResultIsStale();
  const pm = state.result?.primary_metric;
  const bal = state.result?.balance || {};
  const heroYield = isMulti ? (useTrain ? state.trainResult!.summary.blended_primary_yield : null) : (!resultIsStale() ? pm?.value : null);
  const heroUnit = (useTrain ? state.trainResult!.summary.unit : pm?.unit) || 'wt%';
  const inMass = isMulti ? (useTrain ? state.trainResult!.summary.total_inlet_mass_kg_h : null) : (bal.inlet_mass_kg_h ?? bal.wet_inlet_mass_kg_h ?? snap.feed);
  const massErr = isMulti ? (useTrain ? state.trainResult!.summary.plant_mass_balance_error_pct : null) : (!resultIsStale() ? bal.mass_balance_error_pct : null);
  const snippetReq = _currentSnippetRequest();
  return `
    ${renderStepBar()}
    <header class="heading">
      <div>
        <span class="eyebrow">${escape(prod?.group ? productGroup(prod.group) : 'CHEMICAL PROCESS')} · ${escape(prod?.formula || '')} · ${escape(state.activeSchema?.reactor_type || 'PFR')}</span>
        <h1>${escape(productName(prod) || tr('수율 예측', 'Yield Prediction'))} ${tr('공정 시뮬레이션 워크벤치', 'Process Workbench')}</h1>
        <p>${escape(productSummary(prod?.id, prod?.summary))}</p>
      </div>
      <div class="heading-actions">
        <button class="button primary" id="heading-pin-scenario" ${canPinScenario() ? '' : 'disabled'}>${tr('📌 시나리오 고정', '📌 Pin Scenario')}</button>
        <button class="button" id="set-baseline" ${canExportResult() ? '' : 'disabled'}>${icon('compare')}${state.baseline ? tr('기준 결과 다시 저장', 'Update Baseline') : tr('현재 결과를 기준으로', 'Set as Baseline')}</button>
        <button class="button" id="export-result" ${canExportResult() ? '' : 'disabled'}>${icon('download')}${tr('결과 JSON 내보내기', 'Export JSON')}</button>
      </div>
    </header>
    <div class="telemetry-strip" aria-label="${tr('핵심 운전 텔레메트리', 'Live process telemetry')}">
      <div class="tel-cell is-hero">
        <span>${useTrain ? tr(`트레인 혼합 수율 (${state.trainUnits.length}기)`, `Blended Yield (${state.trainUnits.length}u)`) : tr('주 생성물 수율', 'Primary Yield')}</span>
        <strong>${finite(heroYield) ? fixed(heroYield, 2) : '—'}<small>${escape(heroUnit)}</small></strong>
      </div>
      <div class="tel-cell">
        <span>${snap.outletRange ? tr('설비별 출구 온도 범위', 'Unit outlet range') : tr('반응 온도 (OUT)', 'Temp (OUT)')}</span>
        <strong>${snap.outletRange || fixed(snap.tOut, 1)}<small>°C</small></strong>
      </div>
      <div class="tel-cell">
        <span>${tr('운전 압력', 'Pressure')}</span>
        <strong>${snap.press !== null ? fixed(snap.press, 2) : '1.01'}<small>bar(a)</small></strong>
      </div>
      <div class="tel-cell">
        <span>${snap.isBatch ? tr('배치 장입량', 'Batch Charge') : tr('원료 유량', 'Feed Flow')}</span>
        <strong>${finite(inMass) ? fixed(inMass, 0) : '—'}<small>${snap.isBatch ? 'kg' : 'kg/h'}</small></strong>
      </div>
      <div class="tel-cell ${finite(massErr) && Math.abs(massErr) < 1e-4 ? 'is-ok' : ''}">
        <span>${tr('질량수지 오차', 'Mass Bal. Err')}</span>
        <strong>${finite(massErr) ? scientific(massErr, 1) : '—'}<small>${finite(massErr) ? '% PASS' : ''}</small></strong>
      </div>
    </div>
    ${renderProcessFlowsheet()}
    ${renderSelectorBanner()}
    ${state.error ? `<div class="error" role="alert">${escape(state.error)}</div>` : ''}
    ${state.launcherError && state.launcherError !== state.error ? `<div class="error" role="alert">${escape(state.launcherError)}</div>` : ''}
    <div class="workspace">${renderDynamicControls()}${renderResults()}</div>
    ${renderLearnedEstimate()}
    ${renderScenarioBoard({
      scenarios: state.scenarios,
      canPin: canPinScenario(),
      showCode: state.snippetMode,
      snippetPayload: snippetReq?.payload || null,
      snippetEndpoint: snippetReq?.endpoint,
      notice: state.scenarioNotice,
    })}
    ${renderDesignSpecPanel({
      schema: state.activeSchema,
      reactorBasis: String(state.params.reactor_basis || ''),
      availableMetrics: availMetrics,
      targetMetric: state.designSpecTargetMetric || availMetrics[0]?.key || '',
      targetValue: state.designSpecTargetValue,
      manipVar: state.designSpecManipVar,
      minBound: state.designSpecMin,
      maxBound: state.designSpecMax,
      tolerance: state.designSpecTol,
      busy: state.designSpecBusy,
      error: state.designSpecError,
      result: state.designSpecResult,
      stale: designSpecIsStale(),
      disabled: calculationBusy(),
    })}
    ${renderCaseStudyPanel({
      schema: state.activeSchema,
      reactorBasis: String(state.params.reactor_basis || ''),
      availableMetrics: availMetrics,
      varX: state.caseStudyVarX,
      valuesX: state.caseStudyValuesX,
      varY: state.caseStudyVarY,
      valuesY: state.caseStudyValuesY,
      targetMetric: state.caseStudyTargetMetric || availMetrics[0]?.key || '',
      objective: state.caseStudyObjective,
      busy: state.caseStudyBusy,
      error: state.caseStudyError,
      result: state.caseStudyResult,
      stale: caseStudyIsStale(),
      disabled: calculationBusy(),
    })}
    ${renderRecycleLoopPanel({
      sepEff: state.recycleSepEff,
      purgeFrac: state.recyclePurgeFrac,
      busy: state.recycleBusy,
      error: state.recycleError,
      result: state.recycleResult,
      stale: recycleIsStale(),
      disabled: calculationBusy(),
    })}
    ${renderSweepSection()}
    ${renderPromptConsole()}
    ${renderNaphthaExtraSections()}
    ${renderComputeSection()}
    ${renderLibrarySection()}
  `;
}

// ---------------------------------------------------------------------------
// Shell & Render
// ---------------------------------------------------------------------------

function render() {
  document.title = tr(
    'FLOWLAB · 화학 공정 시뮬레이션 · 수율 예측 워크벤치',
    'FLOWLAB · Chemical Process Simulation & Yield Workbench',
  );
  const activeProd = state.view === 'workbench' ? state.recommendation?.product : state.envData?.product;
  const solving = state.busy || state.trainBusy;
  const isSolved = state.view === 'workbench' && !solving && (
    state.trainUnits.length > 1
      ? (Boolean(state.trainResult) && !trainResultIsStale() && !state.trainError)
      : (Boolean(state.result) && !resultIsStale())
  );
  const ledClass = solving ? 'is-busy' : isSolved ? '' : 'is-stale';
  const ledText = solving ? 'SOLVING…' : isSolved ? 'CONVERGED' : (state.result || state.trainResult) ? 'MODIFIED' : 'READY';
  const massErr = state.result?.balance?.mass_balance_error_pct;
  const activeRt = state.result?.reactor_type || state.activeSchema?.reactor_type || '';

  app.innerHTML = `
    <div class="shell">
      <aside class="sidebar">
        <a class="brand" href="#" id="brand-home" style="text-decoration:none">
          <span class="brand-mark">∿</span>
          <span>FLOWLAB<small>PROCESS SIMULATOR</small></span>
        </a>
        <div class="nav-label">SIMULATION TREE</div>
        <nav>
          <a class="nav-link ${state.view === 'launcher' ? 'active' : ''}" href="#substance-launcher" id="nav-launcher"><span class="nav-dot ${state.view !== 'launcher' ? 'is-ok' : ''}"></span>${tr('1. Components (물질)', '1. Components')}</a>
          ${state.envData ? `<a class="nav-link ${state.view === 'environment' ? 'active' : ''}" href="#environment-selector" id="nav-environment"><span class="nav-dot ${state.view === 'workbench' ? 'is-ok' : ''}"></span>${tr(`2. Flowsheet (${productName(state.envData.product)})`, `2. Flowsheet (${productName(state.envData.product)})`)}</a>` : ''}
          ${state.view === 'workbench' ? `
            <a class="nav-link is-sub active" href="#process-flowsheet"><span class="nav-dot ${isSolved ? 'is-ok' : ''}"></span>${tr('3. PFD 공정 흐름도', '3. PFD Flowsheet')}</a>
            <a class="nav-link is-sub" href="#conditions"><span class="nav-dot"></span>${tr('R-101 운전 조건 스펙', 'R-101 Specs')}</a>
            <a class="nav-link is-sub" href="#stream-results"><span class="nav-dot ${isSolved ? 'is-ok' : ''}"></span>${tr('HMB · 열부하 · 원단위', 'HMB & Utilities')}</a>
            <a class="nav-link is-sub" href="#scenario-board"><span class="nav-dot ${state.scenarios.length ? 'is-ok' : ''}"></span>${tr(`시나리오 A/B 비교 (${state.scenarios.length})`, `Scenario Diff (${state.scenarios.length})`)}</a>
            <a class="nav-link is-sub" href="#design-spec"><span class="nav-dot ${state.designSpecResult ? 'is-ok' : ''}"></span>${tr('Design Spec (역산)', 'Design Spec')}</a>
            <a class="nav-link is-sub" href="#case-study"><span class="nav-dot ${state.caseStudyResult ? 'is-ok' : ''}"></span>${tr('Case Study 2D (히트맵)', 'Case Study 2D')}</a>
            <a class="nav-link is-sub" href="#recycle-loop"><span class="nav-dot ${state.recycleResult ? 'is-ok' : ''}"></span>${tr('Recycle · Purge 루프', 'Recycle & Purge')}</a>
            <a class="nav-link is-sub" href="#sensitivity"><span class="nav-dot"></span>${tr('Sensitivity (1D 민감도)', 'Sensitivity (1D)')}</a>
            <a class="nav-link is-sub" href="#public-benchmarks"><span class="nav-dot"></span>${tr('공개 문헌 벤치마크', 'Benchmarks')}</a>
            <a class="nav-link is-sub" href="#continual-learning"><span class="nav-dot"></span>${tr('지속 학습 · LOGO-CV', 'Continual Learning')}</a>
          ` : ''}
          <a class="nav-link" href="#prompt-console"><span class="nav-dot"></span>${tr('AI 프롬프트 콘솔', 'Prompt Console')}</a>
          <a class="nav-link" href="#reactor-guide" id="nav-reactor-guide"><span class="nav-dot"></span>${tr('반응기 설비 가이드', 'Reactor Guide')}</a>
          <a class="nav-link" href="#compute-settings"><span class="nav-dot"></span>${tr('연산장치 (GPU/CPU)', 'Compute (GPU/CPU)')}</a>
          <a class="nav-link" href="#data-library"><span class="nav-dot"></span>${tr('데이터 라이브러리', 'Data Library')}</a>
        </nav>
        <div class="nav-label" style="margin-top:16px">COMPONENTS (${state.products.length})</div>
        <div class="sidebar-product-list">
          ${state.products.map(p => `
            <button type="button" class="sidebar-product-btn ${activeProd?.id === p.id ? 'active' : ''}" data-select-product="${escape(p.id)}" ${calculationBusy() ? 'disabled' : ''}>
              <span>${escape(productName(p))}</span><small>${escape(p.formula)} · ${escape(p.recommended_reactor)}</small>
            </button>
          `).join('')}
        </div>
        <div class="sidebar-kernel-card">
          <strong><span class="sidebar-kernel-dot"></span>THERMO &amp; KINETICS</strong>
          Cantera 3.2 · SciPy BDF / Hybr<br/>
          Mass Bal &lt; 10⁻⁴% · SQLite DB
        </div>
      </aside>
      <main>
        <div class="topbar">
          <div class="breadcrumb">
            <span>FLOWLAB Simulator</span><span>/</span>
            ${state.view === 'workbench' && activeProd
              ? `<span>${escape(productName(activeProd))}</span><span>/</span><span>${escape(activeRt)}</span><span>/</span><strong>${escape(tx(state.activeSchema?.short_name || ''))}</strong>`
              : state.view === 'environment' && activeProd
                ? `<span>${escape(productName(activeProd))}</span><span>/</span><strong>${tr('2단계 · 반응기 환경 선택', 'Step 2 · Reactor Selection')}</strong>`
                : `<strong>${tr('1단계 · 성분 · 물질 선택', 'Step 1 · Select Component')}</strong>`}
          </div>
          <div class="sim-ribbon-actions">
            <button type="button" class="cmd-trigger-btn" id="open-palette-btn" title="${tr('빠른 명령 팔레트 (Ctrl+K / ⌘K)', 'Quick Command Palette (Ctrl+K / ⌘K)')}">${icon('search')}<span>${tr('빠른 이동', 'Quick Jump')}</span><kbd>Ctrl+K</kbd></button>
            ${state.view === 'workbench' ? `
              <span class="sim-led ${ledClass}" id="ribbon-sim-led"><i></i>${ledText}</span>
              <button type="button" class="button primary sim-run-btn" id="ribbon-run-btn" ${calculationBusy() ? 'disabled' : ''}>${state.busy ? `<span class="spin"></span>${tr('계산 중', 'Solving')}` : icon('play') + 'Run'}</button>
            ` : ''}
            ${renderComputePill()}
            <button type="button" class="settings-trigger-btn" id="open-settings-btn" title="${tr('사용자 환경 설정 (언어·테마·밀도)', 'Preferences (Language · Theme · Density)')}" aria-label="${tr('사용자 환경 설정', 'Preferences')}">${icon('settings')}<span>${state.prefs.lang.toUpperCase()}</span></button>
            <span class="version">FLOWLAB v2.3</span>
          </div>
        </div>
        ${state.view === 'workbench' ? `
          <nav class="ws-tabs" aria-label="${tr('워크벤치 시트 탭', 'Workbench sheets')}">
            <a class="ws-tab active" href="#process-flowsheet"><span class="ws-tab-code">PFD</span>${tr('공정 흐름도', 'Flowsheet')}</a>
            <a class="ws-tab" href="#conditions"><span class="ws-tab-code">R-101</span>${tr('운전 조건', 'Specs')}</a>
            <a class="ws-tab" href="#stream-results"><span class="ws-tab-code">HMB</span>${tr('스트림 · 열부하', 'Streams & Duty')}</a>
            <a class="ws-tab" href="#scenario-board"><span class="ws-tab-code">A/B</span>${tr(`시나리오 (${state.scenarios.length})`, `Scenarios (${state.scenarios.length})`)}</a>
            <a class="ws-tab" href="#design-spec"><span class="ws-tab-code">DS</span>${tr('목표 역산', 'Design Spec')}</a>
            <a class="ws-tab" href="#case-study"><span class="ws-tab-code">2D</span>${tr('히트맵', 'Case Study')}</a>
            <a class="ws-tab" href="#recycle-loop"><span class="ws-tab-code">REC</span>${tr('재순환 루프', 'Recycle')}</a>
            <a class="ws-tab" href="#public-benchmarks"><span class="ws-tab-code">LIT</span>${tr('문헌 · AI 학습', 'Benchmarks & AI')}</a>
          </nav>` : ''}
        ${state.view === 'launcher' ? renderLauncher() : state.view === 'environment' ? renderEnvironmentStep() : renderWorkbench()}
        <div class="sim-statusbar" role="status" aria-label="${tr('시뮬레이션 상태 표시줄', 'Simulation status bar')}">
          <div class="sim-statusbar-group">
            <span class="sim-statusbar-item"><i class="sim-statusbar-dot ${state.view === 'workbench' && !isSolved ? 'pending' : ''}"></i>${state.view === 'workbench' ? (isSolved ? 'Results Available' : state.busy ? 'Solving Equations…' : 'Input Modified / Ready') : 'Simulator Ready'}</span>
            ${state.view === 'workbench' && activeRt ? `<span class="sim-statusbar-item">Unit: R-101 (${escape(activeRt)})</span>` : ''}
            ${state.view === 'workbench' && finite(massErr) ? `<span class="sim-statusbar-item">Mass Bal Err: ${scientific(massErr, 1)}%</span>` : ''}
          </div>
          <div class="sim-statusbar-group">
            <span class="sim-statusbar-item">Kernel: Cantera 3.2 / SciPy BDF</span>
            <span class="sim-statusbar-item">${state.computeStatus?.using_gpu ? `Device: ${escape(state.computeStatus.active_device)}` : 'Device: CPU'}</span>
            <span class="sim-statusbar-item">${state.prefs.theme === 'dark' ? 'Dark' : 'Light'} · ${state.prefs.lang.toUpperCase()}</span>
          </div>
        </div>
        <footer class="footer">
          <span>${tr('Cantera 3.2 · SciPy BDF/Hybr · PFR / CSTR / BR / Gibbs Equilibrium<br/>모든 모델은 질량·원소 수지 검증(&lt;10⁻⁴%)을 통과한 결과와 공개 문헌 대조를 함께 제공합니다.', 'Cantera 3.2 · SciPy BDF/Hybr · PFR / CSTR / BR / Gibbs Equilibrium<br/>All models enforce strict mass & elemental balance (&lt;10⁻⁴%) with public literature checks.')}</span>
          <span>${tr('내부 데이터 라이브러리(SQLite) 자동 저장 · 백업/복원 지원<br/>터미널 실행기: bash scripts/cli.sh', 'Local SQLite Data Library auto-save · Backup/Restore supported<br/>CLI launcher: bash scripts/cli.sh')}</span>
        </footer>
      </main>
    </div>
    ${renderCommandPalette(state.paletteOpen, state.paletteQuery, _buildPaletteItems())}
    ${renderSettingsModal(state.settingsOpen, state.prefs)}
    ${renderReactorGuideModal(state.guideOpen, state.guideFocus, activeProd?.id, productName(activeProd))}`;
  bind();
  updateResultStatus();
}

function download(value: unknown, name: string) {
  const url = URL.createObjectURL(new Blob([JSON.stringify(value, null, 2)], { type: 'application/json' }));
  const link = document.createElement('a'); link.href = url; link.download = name; link.click();
  window.setTimeout(() => URL.revokeObjectURL(url), 1000);
}

// ---------------------------------------------------------------------------
// Actions (Step 1 -> Step 2 -> Step 3)
// ---------------------------------------------------------------------------

async function openEnvironmentStep(query: string) {
  if (calculationBusy()) return;
  state.launcherBusy = true;
  state.launcherError = '';
  state.error = '';
  render();
  try {
    const env = await request(`/api/platform/products/${encodeURIComponent(query)}/environments`) as EnvironmentCatalog;
    state.envData = env;
    state.selectedReactorType = env.recommended_reactor;
    state.view = 'environment';
    state.launcherBusy = false;
    render();
  } catch (err) {
    state.launcherError = err instanceof Error ? err.message : String(err);
    state.launcherBusy = false;
    render();
  }
}

async function selectEnvironmentAndModel(
  query: string,
  reactorType?: string,
  preference = state.preference,
  explicitModelId?: string,
  overrideParams?: Record<string, any>,
  overrideComp?: Record<string, number>,
  onMounted?: () => void,
) {
  if (calculationBusy()) return false;
  state.launcherBusy = true;
  state.launcherError = '';
  state.error = '';
  state.preference = preference;
  render();
  try {
    const payload: Json = { query, preference };
    if (reactorType) payload.reactor_type = reactorType;
    const rec = await request('/api/platform/recommend', payload) as Recommendation;
    state.recommendation = rec;
    state.selectedReactorType = rec.reactor_type;
    // Also populate envData if jumping directly via URL or library load
    if (!state.envData || state.envData.product.id !== rec.product.id) {
      try {
        state.envData = await request(`/api/platform/products/${encodeURIComponent(rec.product.id)}/environments`) as EnvironmentCatalog;
      } catch { /* non-blocking */ }
    }
    const chosen = (explicitModelId && rec.candidates.find(c => c.model_id === explicitModelId)) || rec.recommended;
    applyCandidateModel(chosen, overrideParams, overrideComp);
    state.view = 'workbench';
    state.launcherBusy = false;
    if (chosen.model_id === 'naphtha_steam_cracking_pfr' && !state.firstCatalog) {
      void loadNaphthaExtras();
    }
    render();
    onMounted?.();
    await runPrediction();
    return true;
  } catch (err) {
    state.launcherError = err instanceof Error ? err.message : String(err);
    state.launcherBusy = false;
    render();
    return false;
  }
}

function normalizeCompositionOverride(overrideComp: unknown): Record<string, number> | null {
  if (!overrideComp) return null;
  if (Array.isArray(overrideComp)) {
    const mapped: Record<string, number> = {};
    for (const entry of overrideComp) {
      if (entry && typeof entry === 'object' && typeof entry.species === 'string') {
        mapped[entry.species] = Number(entry.weight_pct ?? 0);
      }
    }
    return Object.values(mapped).some(v => Number.isFinite(v) && v > 0) ? mapped : null;
  }
  if (typeof overrideComp === 'object') {
    const mapped: Record<string, number> = {};
    for (const [k, v] of Object.entries(overrideComp as Record<string, unknown>)) mapped[k] = Number(v ?? 0);
    return Object.values(mapped).some(v => Number.isFinite(v) && v > 0) ? mapped : null;
  }
  return null;
}

function syncActiveToolVariables() {
  const schema = state.activeSchema;
  if (!schema) return;
  const activeFields = schema.parameter_fields.filter(
    f => f.type === 'number' && schema.bounds[f.key] && !isInactiveParamKey(state.activeModelId, state.params, f.key),
  );
  if (!activeFields.length) return;
  const fallbackA = activeFields.find(f => ['cot_c', 'temperature_c', 'outlet_temperature_c'].includes(f.key)) || activeFields[0];
  const fallbackB = activeFields.find(f => f.key !== fallbackA.key) || activeFields[0];
  const activeKeys = new Set(activeFields.map(f => f.key));
  if (!activeKeys.has(state.sweepVariable)) {
    state.sweepVariable = fallbackA.key;
    state.sweepValues = suggestedSweepValues(schema, fallbackA.key);
  }
  if (!activeKeys.has(state.designSpecManipVar)) {
    state.designSpecManipVar = fallbackA.key;
    const b = schema.bounds[fallbackA.key];
    state.designSpecMin = String(b.min);
    state.designSpecMax = String(b.max);
  }
  if (!activeKeys.has(state.caseStudyVarX)) {
    state.caseStudyVarX = fallbackA.key;
    const ptsX = suggestedSweepValues(schema, fallbackA.key).split(',').map(v => v.trim()).filter(Boolean);
    state.caseStudyValuesX = [ptsX[0], ptsX[Math.floor(ptsX.length / 2)], ptsX[ptsX.length - 1]].filter((v, i, arr) => v && arr.indexOf(v) === i).join(', ');
  }
  if (!activeKeys.has(state.caseStudyVarY) || state.caseStudyVarY === state.caseStudyVarX) {
    const nextY = activeFields.find(f => f.key !== state.caseStudyVarX) || fallbackB;
    state.caseStudyVarY = nextY.key;
    const ptsY = suggestedSweepValues(schema, nextY.key).split(',').map(v => v.trim()).filter(Boolean);
    state.caseStudyValuesY = [ptsY[0], ptsY[Math.floor(ptsY.length / 2)], ptsY[ptsY.length - 1]].filter((v, i, arr) => v && arr.indexOf(v) === i).join(', ');
  }
}

function applyCandidateModel(candidate: CandidateModel, overrideParams?: Record<string, any>, overrideComp?: Record<string, number>) {
  state.activeModelId = candidate.model_id;
  state.activeSchema = candidate.schema;
  state.params = { ...candidate.schema.defaults, ...(overrideParams || {}) };
  const parsedComp = normalizeCompositionOverride(overrideComp);
  state.composition = candidate.schema.supports_composition
    ? {
        ...Object.fromEntries(candidate.schema.feed_components.map(c => [c.id, 0])),
        ...(parsedComp ?? candidate.schema.default_composition),
      }
    : {};
  state.result = null;
  state.baseline = null;
  state.sweep = null;
  state.sweepError = '';
  state.error = '';
  state.launcherError = '';
  state.trainTopology = 'parallel';
  state.trainFeedMode = 'per_unit_base';
  state.trainUnits = [{ tag: 'R-101A', status: 'online', temp_delta_c: 0, load_pct: 100 }];
  state.selectedUnitIndex = 0;
  state.trainResult = null;
  state.trainResultSignature = '';
  state.trainError = '';
  state.quickMeasYield = '';
  state.quickMeasNotice = '';
  state.quickMeasError = '';
  const defSweep = defaultSweepFor(candidate.schema);
  state.sweepVariable = defSweep.variable;
  state.sweepValues = defSweep.values;

  // Reset & initialize modern engineering suite defaults
  state.showAllSpecies = false;
  state.designSpecResult = null;
  state.designSpecSignature = '';
  state.designSpecError = '';
  state.caseStudyResult = null;
  state.caseStudySignature = '';
  state.caseStudyError = '';
  state.recycleResult = null;
  state.recycleSignature = '';
  state.recycleError = '';

  const numFields = candidate.schema.parameter_fields.filter(
    f => f.type === 'number' && candidate.schema.bounds[f.key] && !isInactiveParamKey(candidate.model_id, state.params, f.key),
  );
  const primaryField = numFields.find(f => ['cot_c', 'temperature_c', 'outlet_temperature_c'].includes(f.key)) || numFields[0];
  const secondaryField = numFields.find(f => f.key !== primaryField?.key && ['pressure_bar', 'residence_time_min', 'batch_time_min', 'steam_ratio', 'water_to_eo_ratio', 'ethanol_to_acid_ratio', 'whsv_per_h'].includes(f.key)) || numFields[1];

  if (primaryField) {
    state.designSpecManipVar = primaryField.key;
    const b = candidate.schema.bounds[primaryField.key];
    state.designSpecMin = String(b.min);
    state.designSpecMax = String(b.max);
    state.caseStudyVarX = primaryField.key;
    const ptsX = suggestedSweepValues(candidate.schema, primaryField.key).split(',').map(v => v.trim()).filter(Boolean);
    state.caseStudyValuesX = [ptsX[0], ptsX[Math.floor(ptsX.length / 2)], ptsX[ptsX.length - 1]].filter((v, i, arr) => v && arr.indexOf(v) === i).join(', ');
  }
  if (secondaryField) {
    state.caseStudyVarY = secondaryField.key;
    const ptsY = suggestedSweepValues(candidate.schema, secondaryField.key).split(',').map(v => v.trim()).filter(Boolean);
    state.caseStudyValuesY = [ptsY[0], ptsY[Math.floor(ptsY.length / 2)], ptsY[ptsY.length - 1]].filter((v, i, arr) => v && arr.indexOf(v) === i).join(', ');
  }
  syncActiveToolVariables();
  state.designSpecTargetMetric = '';
  state.designSpecTargetValue = '';
  state.caseStudyTargetMetric = '';
}

function foldSingleUnitOffsetsIntoParams() {
  if (state.trainUnits.length !== 1 || !state.activeSchema) return;
  const u0 = state.trainUnits[0];
  const bounds = state.activeSchema.bounds || {};
  const tempKey = ['cot_c', 'outlet_temperature_c', 'temperature_c'].find(
    k => k in bounds && finite(Number(state.params[k])),
  );
  if (tempKey && Number.isFinite(u0.temp_delta_c) && u0.temp_delta_c !== 0) {
    const b = bounds[tempKey];
    const nextTemp = Number((Number(state.params[tempKey]) + u0.temp_delta_c).toFixed(4));
    if (nextTemp >= b.min && nextTemp <= b.max) {
      state.params[tempKey] = nextTemp;
    }
  }
  const feedKey = ['feed_rate_kg_h', 'eo_feed_kg_h', 'initial_charge_kg', 'initial_eo_kg', 'initial_syngas_kg', 'initial_propane_kg']
    .find(k => k in bounds && finite(Number(state.params[k])));
  if (
    feedKey
    && state.trainTopology === 'parallel'
    && state.trainFeedMode === 'per_unit_base'
    && Number.isFinite(u0.load_pct)
    && u0.load_pct > 0
    && Math.abs(u0.load_pct - 100) > 1e-6
  ) {
    const b = bounds[feedKey];
    const nextFeed = Number((Number(state.params[feedKey]) * (u0.load_pct / 100)).toFixed(4));
    if (nextFeed >= b.min && nextFeed <= b.max) {
      state.params[feedKey] = nextFeed;
    }
  }
  u0.temp_delta_c = 0;
  u0.load_pct = 100;
  u0.status = 'online';
}

async function runPlantTrain() {
  if (calculationBusy() || !state.recommendation || !state.activeSchema) return;
  if (state.trainUnits.length <= 1) {
    state.trainResult = null;
    state.trainResultSignature = '';
    state.trainError = '';
    render();
    return;
  }
  for (const u of state.trainUnits) {
    if (!Number.isFinite(u.temp_delta_c) || u.temp_delta_c < -150 || u.temp_delta_c > 150) {
      state.trainError = tr(
        `${u.tag || '리액터'}의 개별 온도 편차 ΔT는 -150~150 °C 범위의 숫자여야 합니다.`,
        `Temperature offset ΔT for ${u.tag || 'unit'} must be between -150 and 150 °C.`,
      );
      render();
      return;
    }
    if (u.status === 'online' && (!Number.isFinite(u.load_pct) || u.load_pct <= 0 || u.load_pct > 300)) {
      state.trainError = tr(
        `${u.tag || '리액터'}의 부하율은 0보다 큰 값(최대 300%)이어야 합니다. 정지하려면 대기(Standby)를 선택하세요.`,
        `Load share for online unit ${u.tag || 'unit'} must be > 0 and <= 300%. Select Standby to idle a unit.`,
      );
      render();
      return;
    }
  }
  if (state.activeSchema.supports_composition) {
    const total = Object.values(state.composition).reduce((sum, val) => sum + Number(val || 0), 0);
    if (!Number.isFinite(total) || Math.abs(total - 100) > 1e-6) {
      state.trainError = tr(`원료 질량 조성 합계가 100%여야 합니다. 현재 합계: ${fixed(total, 3)}%.`, `Feed mass composition must sum to 100%. Current sum: ${fixed(total, 3)}%.`);
      render();
      return;
    }
  }
  const sig = trainSignature();
  state.trainResult = null;
  state.trainResultSignature = '';
  state.trainBusy = true;
  state.trainError = '';
  render();
  try {
    const body: Json = {
      product_id: state.recommendation.product.id,
      model_id: state.activeModelId,
      preference: state.preference,
      reactor_type: state.activeSchema.reactor_type || state.selectedReactorType || undefined,
      parameters: state.params,
      topology: state.trainTopology,
      feed_scaling_mode: state.trainFeedMode,
      units: trainUnitInputs(),
    };
    if (state.activeSchema.supports_composition) {
      body.composition = Object.entries(state.composition).map(([species, weight_pct]) => ({ species, weight_pct }));
    }
    state.trainResult = await request('/api/platform/plant-train', body);
    state.trainResultSignature = sig;
  } catch (err) {
    state.trainError = err instanceof Error ? err.message : String(err);
  } finally {
    state.trainBusy = false;
    render();
  }
}

function applyTrainPreset(preset: string) {
  if (calculationBusy()) return;
  if (preset === 'single') {
    state.trainTopology = 'parallel';
    state.trainUnits = [{ tag: 'R-101A', status: 'online', temp_delta_c: 0, load_pct: 100 }];
    state.selectedUnitIndex = 0;
    state.trainResult = null;
    state.trainResultSignature = '';
    state.trainError = '';
    render();
    if (!state.result || resultIsStale()) {
      void runPrediction();
    }
    return;
  }
  if (preset === 'parallel4') {
    state.trainTopology = 'parallel';
    state.trainUnits = [0, 1, 2, 3].map(i => ({
      tag: _defaultUnitTag(i, 'parallel'),
      status: 'online' as const,
      temp_delta_c: 0,
      load_pct: 100,
    }));
    state.selectedUnitIndex = 0;
  } else if (preset === 'plant6') {
    state.trainTopology = 'parallel';
    state.trainUnits = [0, 1, 2, 3, 4, 5].map(i => ({
      tag: _defaultUnitTag(i, 'parallel'),
      status: i === 5 ? ('standby' as const) : ('online' as const),
      temp_delta_c: i === 1 ? 5 : i === 2 ? -5 : 0,
      load_pct: 100,
    }));
    state.selectedUnitIndex = 0;
  } else if (preset === 'series3') {
    state.trainTopology = 'series';
    state.trainUnits = [0, 1, 2].map(i => ({
      tag: _defaultUnitTag(i, 'series'),
      status: 'online' as const,
      temp_delta_c: 0,
      load_pct: 100,
    }));
    state.selectedUnitIndex = 0;
  }
  state.trainResult = null;
  state.trainResultSignature = '';
  render();
  void runPlantTrain();
}

async function runPrediction() {
  if (calculationBusy() || !state.recommendation || !state.activeSchema) return;
  if (state.activeSchema.supports_composition) {
    const total = Object.values(state.composition).reduce((sum, val) => sum + Number(val || 0), 0);
    if (!Number.isFinite(total) || Math.abs(total - 100) > 1e-6) {
      state.error = tr(`원료 질량 조성 합계가 100%여야 합니다. 현재 합계: ${fixed(total, 3)}%.`, `Feed mass composition must sum to 100%. Current sum: ${fixed(total, 3)}%.`);
      render();
      return;
    }
  }
  if (resultIsStale()) {
    clearQuickMeasurementDraft();
  }
  state.trainResult = null;
  state.trainResultSignature = '';
  state.busy = true;
  state.error = '';
  state.launcherError = '';
  render();
  try {
    const body: Json = {
      product_id: state.recommendation.product.id,
      model_id: state.activeModelId,
      preference: state.preference,
      reactor_type: state.activeSchema.reactor_type || state.selectedReactorType || undefined,
      parameters: state.params,
    };
    if (state.activeSchema.supports_composition) {
      body.composition = Object.entries(state.composition).map(([species, weight_pct]) => ({ species, weight_pct }));
    }
    state.result = await request('/api/platform/predict', body);
    state.lastCalculated = new Date().toLocaleTimeString('ko-KR', { hour: '2-digit', minute: '2-digit', second: '2-digit', hour12: false });
    if (!state.designSpecTargetMetric && state.result?.primary_metric?.key) {
      state.designSpecTargetMetric = String(state.result.primary_metric.key);
    }
    if (!state.designSpecTargetValue && finite(state.result?.primary_metric?.value)) {
      state.designSpecTargetValue = fixed(state.result.primary_metric.value, 1).replace(/,/g, '');
    }
    if (!state.caseStudyTargetMetric && state.result?.primary_metric?.key) {
      state.caseStudyTargetMetric = String(state.result.primary_metric.key);
    }
  } catch (err) {
    state.error = err instanceof Error ? err.message : String(err);
  } finally {
    state.busy = false;
    render();
    if (state.trainUnits.length > 1 && !state.error) {
      void runPlantTrain();
    }
    void refreshLibrary();
    void loadProducts();
  }
}

async function runSweep() {
  if (calculationBusy() || !state.recommendation || !state.activeSchema) return;
  const tokens = state.sweepValues.split(',').map(v => v.trim());
  const values = tokens.map(Number);
  if (tokens.some(v => v === '') || values.some(v => !Number.isFinite(v)) || values.length < 2 || values.length > 7) {
    state.sweepError = tr('유효한 숫자를 쉼표로 구분해 2~7개 입력해 주세요.', 'Enter 2–7 comma-separated valid numbers.');
    render();
    return;
  }
  const signature = sweepSignature();
  state.sweepBusy = true;
  state.sweepError = '';
  render();
  try {
    const body: Json = {
      product_id: state.recommendation.product.id,
      model_id: state.activeModelId,
      reactor_type: state.activeSchema.reactor_type || state.selectedReactorType || undefined,
      parameters: state.params,
      variable: state.sweepVariable,
      values,
    };
    if (state.activeSchema.supports_composition) {
      body.composition = Object.entries(state.composition).map(([species, weight_pct]) => ({ species, weight_pct }));
    }
    state.sweep = await request('/api/platform/sweep', body);
    state.sweepSignature = signature;
  } catch (err) {
    state.sweepError = err instanceof Error ? err.message : String(err);
  } finally {
    state.sweepBusy = false;
    render();
    void refreshLibrary();
  }
}

async function runFirstOrder() {
  if (calculationBusy() || !state.firstCatalog) return;
  state.firstBusy = true;
  state.firstError = '';
  render();
  try { state.firstResult = await request('/api/cracking/verification/first-order', { parameters: state.firstParams }); }
  catch (err) { state.firstError = err instanceof Error ? err.message : String(err); }
  finally { state.firstBusy = false; render(); void refreshLibrary(); }
}

async function loadNaphthaExtras() {
  const responses = await Promise.allSettled([
    request('/api/cracking/verification/first-order/catalog'),
    request('/api/cracking/experimental-validation'),
  ]);
  if (responses[0].status === 'fulfilled') {
    state.firstCatalog = responses[0].value;
    state.firstParams = { ...state.firstParams, ...responses[0].value.defaults };
  }
  if (responses[1].status === 'fulfilled') state.report = responses[1].value;
  else state.reportError = tr('공개 실험 비교 보고서를 불러오지 못했습니다.', 'Failed to load public experimental comparison report.');
  render();
}

async function loadProducts() {
  try {
    const data = await request('/api/platform/products');
    if (Array.isArray(data.products)) state.products = data.products;
  } catch (err) {
    state.launcherError = err instanceof Error ? err.message : tr('지원 물질 목록을 불러오지 못했습니다.', 'Failed to load supported chemical catalog.');
  }
}

async function loadContinualStatus() {
  try {
    state.continualStatus = await request('/api/platform/learning/status');
  } catch { /* non-blocking */ }
}

async function runPromptCommand(rawPrompt?: string) {
  const promptText = (rawPrompt ?? state.promptInput).trim();
  if (!promptText || calculationBusy()) {
    if (!promptText) { state.promptError = tr('실행할 자연어 명령을 입력해 주세요.', 'Enter a natural-language command to execute.'); render(); }
    return;
  }
  state.promptInput = promptText;
  state.promptBusy = true;
  state.promptError = '';
  state.promptNotice = '';
  render();
  try {
    const ctx = state.view === 'workbench' && state.recommendation
      ? { product_id: state.recommendation.product.id, reactor_type: state.activeSchema?.reactor_type || state.selectedReactorType, model_id: state.activeModelId, parameters: state.params, composition: state.composition, train_unit_count: state.trainUnits.length }
      : state.envData ? { product_id: state.envData.product.id } : undefined;
    const response = await request('/api/platform/prompt', { prompt: promptText, context: ctx });
    state.promptHistory = [response, ...state.promptHistory].slice(0, 12);
    state.promptInput = '';
  } catch (err) {
    state.promptError = err instanceof Error ? err.message : String(err);
  } finally {
    state.promptBusy = false;
    await loadContinualStatus();
    render();
    void refreshLibrary();
    void loadProducts();
  }
}

async function submitQuickMeasurement() {
  if (calculationBusy() || !state.recommendation || !state.activeSchema) return;
  if (state.trainUnits.length > 1) {
    state.quickMeasError = tr(
      '다중 반응기 트레인 모드에서는 단일 반응기 기준 실측 데이터를 등록할 수 없습니다. 1기 모드로 전환 후 다시 시도하세요.',
      'Single-reactor measurement registration is disabled in multi-reactor train mode. Switch to 1-unit mode first.',
    );
    render();
    return;
  }
  if (!state.result || resultIsStale()) return;
  const val = Number(state.quickMeasYield);
  if (!state.quickMeasYield.trim() || !Number.isFinite(val) || val < 0 || val > 100) {
    state.quickMeasError = tr('실측 수율은 0~100 사이의 유효한 숫자여야 합니다.', 'Measured yield must be a valid number between 0 and 100.');
    render();
    return;
  }
  state.quickMeasBusy = true;
  state.quickMeasError = '';
  state.quickMeasNotice = '';
  render();
  try {
    const body: Json = {
      product_id: state.recommendation.product.id,
      model_id: state.activeModelId,
      reactor_type: state.activeSchema.reactor_type || state.selectedReactorType || undefined,
      parameters: state.params,
      composition: state.composition,
      observed_yield: val,
      group_id: state.quickMeasGroup.trim() || 'plant_campaign_1',
      source: state.quickMeasSource.trim() || 'workbench_plant_measurement',
      rights_confirmed: true,
      use_for_training: true,
    };
    const res = await request('/api/platform/measurements', body);
    const cl = res.continual_learning;
    state.quickMeasNotice = cl?.message || tr('실측 데이터를 내부 라이브러리에 등록했습니다.', 'Measured record saved to internal data library.');
    state.quickMeasYield = '';
    await loadContinualStatus();
    state.quickMeasBusy = false;
    render();
    await runPrediction();
  } catch (err) {
    state.quickMeasError = err instanceof Error ? err.message : String(err);
    state.quickMeasBusy = false;
    render();
  }
}

async function loadLiteratureReport() {
  try {
    state.literatureReport = await request('/api/platform/learning/literature-report');
  } catch { /* non-blocking */ }
}

async function runImportLiteratureTrain() {
  if (calculationBusy()) return;
  state.quickMeasBusy = true;
  state.quickMeasError = '';
  state.quickMeasNotice = '';
  render();
  try {
    const res = await request('/api/platform/learning/import-literature', {});
    state.quickMeasNotice = res.message || tr('검증된 공개 논문 데이터 지속 학습을 완료했습니다.', 'Verified peer-reviewed literature continual training completed.');
    await Promise.all([loadContinualStatus(), loadLiteratureReport()]);
    state.quickMeasBusy = false;
    render();
    void refreshLibrary();
    void loadProducts();
    if (state.view === 'workbench' && state.result) await runPrediction();
  } catch (err) {
    state.quickMeasError = err instanceof Error ? err.message : String(err);
    state.quickMeasBusy = false;
    render();
  }
}

async function runManualContinualTrain() {
  if (calculationBusy()) return;
  state.quickMeasBusy = true;
  state.quickMeasError = '';
  state.quickMeasNotice = '';
  render();
  try {
    const res = await request('/api/platform/learning/train', {});
    state.quickMeasNotice = tr(`전체 다물질 지속 재학습 완료 (검사 ${res.updated_pairs ?? 0}개 모델, 신규 승인 ${res.promoted_count ?? 0}개).`, `Multi-chemical continual retrain completed (${res.updated_pairs ?? 0} models checked, ${res.promoted_count ?? 0} newly promoted).`);
    await loadContinualStatus();
    state.quickMeasBusy = false;
    render();
    if (state.view === 'workbench' && state.result) await runPrediction();
  } catch (err) {
    state.quickMeasError = err instanceof Error ? err.message : String(err);
    state.quickMeasBusy = false;
    render();
  }
}

function syncComputeInputs(status: Json) {
  state.computeStatus = status;
  const s = status?.settings || {};
  state.llmEnabledInput = Boolean(s.local_llm_enabled);
  state.llmUrlInput = s.local_llm_url || 'http://127.0.0.1:11434';
  state.llmModelInput = s.local_llm_model || 'qwen2.5:7b';
}

async function loadComputeStatus() {
  try {
    const st = await request('/api/platform/compute/status');
    syncComputeInputs(st);
  } catch { /* non-blocking */ }
}

async function detectComputeNow() {
  if (calculationBusy()) return;
  state.computeBusy = true;
  state.computeError = '';
  state.computeNotice = '';
  render();
  try {
    const st = await request('/api/platform/compute/detect', {});
    syncComputeInputs(st);
    state.computeNotice = tr(`연산장치 재감지 완료: ${st.active_label}`, `Compute device refreshed: ${tx(st.active_label)}`);
  } catch (err) {
    state.computeError = err instanceof Error ? err.message : String(err);
  } finally {
    state.computeBusy = false;
    render();
  }
}

async function toggleGpuAcceleration() {
  if (calculationBusy()) return;
  const currentlyOn = state.computeStatus?.settings?.gpu_enabled !== false && state.computeStatus?.settings?.mode !== 'cpu';
  const nextOn = !currentlyOn;
  state.computeBusy = true;
  state.computeError = '';
  state.computeNotice = '';
  render();
  try {
    const st = await request('/api/platform/compute/settings', { gpu_enabled: nextOn, mode: nextOn ? 'auto' : 'cpu' }, 'PATCH');
    syncComputeInputs(st);
    state.computeNotice = nextOn
      ? tr(`GPU 가속 활용을 켰습니다 — ${st.active_label}`, `GPU acceleration enabled — ${tx(st.active_label)}`)
      : tr(`CPU 전용 모드로 전환했습니다 — ${st.active_label}`, `Switched to CPU-only mode — ${tx(st.active_label)}`);
  } catch (err) {
    state.computeError = err instanceof Error ? err.message : String(err);
  } finally {
    state.computeBusy = false;
    render();
  }
}

async function saveLocalLlmSettings() {
  if (calculationBusy()) return;
  state.computeBusy = true;
  state.computeError = '';
  state.computeNotice = '';
  render();
  try {
    const st = await request(
      '/api/platform/compute/settings',
      {
        local_llm_enabled: state.llmEnabledInput,
        local_llm_url: state.llmUrlInput.trim(),
        local_llm_model: state.llmModelInput.trim(),
      },
      'PATCH',
    );
    syncComputeInputs(st);
    state.computeNotice = state.llmEnabledInput
      ? tr(`로컬 GPU LLM 보조 설정을 저장했습니다 (${state.llmModelInput} @ ${state.llmUrlInput}).`, `Saved local GPU LLM assist settings (${state.llmModelInput} @ ${state.llmUrlInput}).`)
      : tr('로컬 GPU LLM 보조를 껐습니다 (내장 규칙 NLU 사용).', 'Disabled local GPU LLM assist (using built-in NLU).');
  } catch (err) {
    state.computeError = err instanceof Error ? err.message : String(err);
  } finally {
    state.computeBusy = false;
    render();
  }
}

async function runComputeBenchmarkNow() {
  if (calculationBusy()) return;
  state.computeBusy = true;
  state.computeError = '';
  state.computeNotice = '';
  render();
  try {
    state.computeBenchmark = await request('/api/platform/compute/benchmark', {});
  } catch (err) {
    state.computeError = err instanceof Error ? err.message : String(err);
  } finally {
    state.computeBusy = false;
    render();
  }
}

// ---------------------------------------------------------------------------
// Modern Engineering Suite Actions
// ---------------------------------------------------------------------------

const SCENARIO_STORAGE_KEY = 'flowlab_scenarios_v1';

function sanitizeStoredScenario(raw: unknown): PinnedScenario | null {
  if (!raw || typeof raw !== 'object' || Array.isArray(raw)) return null;
  const r = raw as Record<string, unknown>;
  const str = (k: string, fallback = '') => (typeof r[k] === 'string' ? r[k] as string : fallback);
  const optNum = (k: string): number | null => (typeof r[k] === 'number' && Number.isFinite(r[k] as number) ? (r[k] as number) : null);
  const id = str('id').trim();
  const label = str('label').trim();
  const product_id = str('product_id').trim();
  const model_id = str('model_id').trim();
  const reactor_type = str('reactor_type').trim();
  const primary_value = optNum('primary_value');
  if (!id || !label || !product_id || !model_id || !reactor_type || primary_value === null) return null;

  const rawParams = r.parameters && typeof r.parameters === 'object' && !Array.isArray(r.parameters) ? (r.parameters as Record<string, unknown>) : {};
  const parameters: Record<string, number | string> = {};
  for (const [k, v] of Object.entries(rawParams)) {
    if (typeof v === 'string' || (typeof v === 'number' && Number.isFinite(v))) parameters[k] = v;
  }
  const rawComp = r.composition && typeof r.composition === 'object' && !Array.isArray(r.composition) ? (r.composition as Record<string, unknown>) : {};
  const composition: Record<string, number> = {};
  for (const [k, v] of Object.entries(rawComp)) {
    if (typeof v === 'number' && Number.isFinite(v)) composition[k] = v;
  }
  const rawCalVer = optNum('calibrated_version');
  let train: PinnedTrainMeta | null = null;
  if (r.train && typeof r.train === 'object' && !Array.isArray(r.train)) {
    const trObj = r.train as Record<string, unknown>;
    const topo = trObj.topology === 'series' ? 'series' : trObj.topology === 'parallel' ? 'parallel' : null;
    const mode = trObj.feed_scaling_mode === 'split_total' ? 'split_total' : trObj.feed_scaling_mode === 'per_unit_base' ? 'per_unit_base' : null;
    const rawUnits = Array.isArray(trObj.units) ? trObj.units : [];
    const units = rawUnits
      .map((u, idx) => {
        if (!u || typeof u !== 'object' || Array.isArray(u)) return null;
        const uo = u as Record<string, unknown>;
        const tag = typeof uo.tag === 'string' && uo.tag.trim()
          ? uo.tag.trim()
          : (topo ? _defaultUnitTag(idx, topo) : `R-${101 + idx}`);
        const status = uo.status === 'standby' ? 'standby' as const : uo.status === 'online' ? 'online' as const : null;
        const temp_delta_c = typeof uo.temp_delta_c === 'number' && Number.isFinite(uo.temp_delta_c) ? uo.temp_delta_c : null;
        const load_pct = typeof uo.load_pct === 'number' && Number.isFinite(uo.load_pct)
          ? uo.load_pct : status === 'standby' && uo.load_pct == null ? 0 : null;
        if (!status || temp_delta_c === null || load_pct === null) return null;
        return { tag, status, temp_delta_c, load_pct };
      })
      .filter((u): u is PinnedTrainMeta['units'][number] => u !== null);
    if (topo && mode && units.length > 1) {
      const online = units.filter(u => u.status === 'online').length;
      train = {
        topology: topo,
        feed_scaling_mode: mode,
        total_units: units.length,
        online_units: online,
        standby_units: units.length - online,
        units,
      };
    }
  }
  return {
    id,
    label,
    pinned_at: str('pinned_at'),
    product_id,
    product_name_ko: str('product_name_ko', product_id),
    product_name_en: typeof r.product_name_en === 'string' ? r.product_name_en : undefined,
    formula: str('formula'),
    model_id,
    model_short_name: str('model_short_name', model_id),
    reactor_type,
    parameters,
    composition,
    primary_key: str('primary_key'),
    primary_label: str('primary_label'),
    primary_value,
    primary_unit: str('primary_unit'),
    conversion_value: optNum('conversion_value'),
    conversion_label: str('conversion_label'),
    heat_duty_mw: optNum('heat_duty_mw'),
    heat_duty_mj_batch: optNum('heat_duty_mj_batch'),
    is_batch: Boolean(r.is_batch),
    specific_gj_per_t: optNum('specific_gj_per_t'),
    feed_to_product_t_per_t: optNum('feed_to_product_t_per_t'),
    annual_kt_yr: optNum('annual_kt_yr'),
    direct_co2_kg_per_t: optNum('direct_co2_kg_per_t'),
    heat_duty_method: str('heat_duty_method'),
    calibrated_value: optNum('calibrated_value'),
    calibrated_version: rawCalVer !== null ? Math.trunc(rawCalVer) : null,
    train,
  };
}

function loadScenariosFromStorage() {
  try {
    const raw = window.localStorage.getItem(SCENARIO_STORAGE_KEY);
    if (!raw) return;
    const parsed = JSON.parse(raw);
    if (!Array.isArray(parsed)) {
      window.localStorage.removeItem(SCENARIO_STORAGE_KEY);
      return;
    }
    const clean = parsed.map(sanitizeStoredScenario).filter((s): s is PinnedScenario => s !== null).slice(0, 4);
    state.scenarios = clean;
    if (clean.length !== parsed.length) {
      saveScenariosToStorage();
    }
  } catch {
    state.scenarios = [];
    try { window.localStorage.removeItem(SCENARIO_STORAGE_KEY); } catch { /* ignore */ }
  }
}

function saveScenariosToStorage() {
  try {
    window.localStorage.setItem(SCENARIO_STORAGE_KEY, JSON.stringify(state.scenarios.slice(0, 4)));
  } catch { /* ignore quota issues */ }
}

function pinCurrentScenario() {
  if (state.view !== 'workbench' || !state.recommendation || !state.activeSchema || !canPinScenario()) {
    render();
    return;
  }
  const prod = state.recommendation.product;
  const isTrainSnap = state.trainUnits.length > 1 && Boolean(state.trainResult?.summary) && !trainResultIsStale();
  const nextIdx = state.scenarios.length + 1;

  let snap: PinnedScenario;
  if (isTrainSnap) {
    const trRes = state.trainResult!;
    const trSum = trRes.summary || {};
    const trPm = trRes.primary_metric || state.result?.primary_metric || {};
    const parameters = { ...state.params };
    const composition = { ...state.composition };
    const keyTemp = parameters.cot_c ?? parameters.outlet_temperature_c ?? parameters.temperature_c;
    const keyP = parameters.pressure_bar;
    const trainBadge = `${state.trainUnits.length}${tr('기', 'u')} ${state.trainTopology === 'series' ? tr('직렬', 'Series') : tr('병렬', 'Parallel')}`;
    const autoTag = [
      `Case ${String.fromCharCode(64 + Math.min(nextIdx, 26))}`,
      keyTemp !== undefined ? `${keyTemp}°C` : '',
      keyP !== undefined ? `${keyP}bar` : '',
      trainBadge,
    ].filter(Boolean).join(' · ');

    const trainMeta: PinnedTrainMeta = {
      topology: state.trainTopology,
      feed_scaling_mode: state.trainFeedMode,
      total_units: state.trainUnits.length,
      online_units: Number(trSum.online_units ?? state.trainUnits.filter(u => u.status === 'online').length),
      standby_units: Number(trSum.standby_units ?? state.trainUnits.filter(u => u.status === 'standby').length),
      units: trainUnitInputs(),
    };

    snap = {
      id: `sc-${Date.now()}-${Math.random().toString(36).slice(2, 6)}`,
      label: autoTag,
      pinned_at: new Date().toLocaleTimeString('ko-KR', { hour: '2-digit', minute: '2-digit', second: '2-digit', hour12: false }),
      product_id: prod.id,
      product_name_ko: prod.name_ko,
      product_name_en: prod.name_en,
      formula: prod.formula,
      model_id: state.activeModelId,
      model_short_name: state.activeSchema.short_name,
      reactor_type: trRes.reactor_type || state.activeSchema.reactor_type || 'PFR',
      parameters,
      composition,
      primary_key: String(trPm.key || ''),
      primary_label: String(trPm.label || ''),
      primary_value: Number(trSum.blended_primary_yield ?? trPm.value ?? 0),
      primary_unit: String(trSum.unit || trPm.unit || 'wt%'),
      conversion_value: finite(trSum.blended_conversion_pct) ? trSum.blended_conversion_pct : null,
      conversion_label: String(trSum.conversion_label || ''),
      heat_duty_mw: finite(trSum.heat_duty_mw) ? trSum.heat_duty_mw : null,
      heat_duty_mj_batch: finite(trSum.heat_duty_mj_batch) ? trSum.heat_duty_mj_batch : null,
      is_batch: Boolean(trSum.is_batch),
      specific_gj_per_t: finite(trSum.specific_heat_duty_gj_per_t) ? trSum.specific_heat_duty_gj_per_t : null,
      feed_to_product_t_per_t: finite(trSum.feed_to_product_t_per_t) ? trSum.feed_to_product_t_per_t : null,
      annual_kt_yr: finite(trSum.annual_capacity_kt_yr) ? trSum.annual_capacity_kt_yr : null,
      direct_co2_kg_per_t: finite(trSum.direct_co2_kg_per_t_product) ? trSum.direct_co2_kg_per_t_product : null,
      heat_duty_method: String(trSum.heat_duty_method || ''),
      calibrated_value: finite(trSum.blended_calibrated_yield) ? trSum.blended_calibrated_yield : null,
      calibrated_version: null,
      train: trainMeta,
    };
  } else {
    if (!state.result) {
      render();
      return;
    }
    const hmb = state.result.hmb_analysis || {};
    const pm = state.result.primary_metric || {};
    const est = state.result.learned_estimate;
    const convKey = Object.keys(state.result.metrics || {}).find(k => k.includes('conversion') && finite(state.result?.metrics[k]));
    // Snapshot inputs and outputs from the same successful solver response.
    const { parameters, composition } = state.result;
    const keyTemp = parameters.cot_c ?? parameters.outlet_temperature_c ?? parameters.temperature_c;
    const keyP = parameters.pressure_bar;
    const autoTag = [
      `Case ${String.fromCharCode(64 + Math.min(nextIdx, 26))}`,
      keyTemp !== undefined ? `${keyTemp}°C` : '',
      keyP !== undefined ? `${keyP}bar` : '',
    ].filter(Boolean).join(' · ');

    snap = {
      id: `sc-${Date.now()}-${Math.random().toString(36).slice(2, 6)}`,
      label: autoTag,
      pinned_at: new Date().toLocaleTimeString('ko-KR', { hour: '2-digit', minute: '2-digit', second: '2-digit', hour12: false }),
      product_id: prod.id,
      product_name_ko: prod.name_ko,
      product_name_en: prod.name_en,
      formula: prod.formula,
      model_id: state.activeModelId,
      model_short_name: state.activeSchema.short_name,
      reactor_type: state.result.reactor_type || state.activeSchema.reactor_type || 'PFR',
      parameters: { ...parameters },
      composition: { ...composition },
      primary_key: String(pm.key || ''),
      primary_label: String(pm.label || ''),
      primary_value: Number(pm.value || 0),
      primary_unit: String(pm.unit || 'wt%'),
      conversion_value: convKey ? Number(state.result.metrics[convKey]) : null,
      conversion_label: convKey || '',
      heat_duty_mw: finite(hmb.heat_duty_mw) ? hmb.heat_duty_mw : null,
      heat_duty_mj_batch: finite(hmb.heat_duty_mj_batch) ? hmb.heat_duty_mj_batch : null,
      is_batch: Boolean(hmb.is_batch),
      specific_gj_per_t: finite(hmb.specific_heat_duty_gj_per_t) ? hmb.specific_heat_duty_gj_per_t : null,
      feed_to_product_t_per_t: finite(hmb.feed_to_product_t_per_t) ? hmb.feed_to_product_t_per_t : null,
      annual_kt_yr: finite(hmb.product_capacity_kt_yr) ? hmb.product_capacity_kt_yr : null,
      direct_co2_kg_per_t: finite(hmb.direct_co2_kg_per_t_product) ? hmb.direct_co2_kg_per_t_product : null,
      heat_duty_method: String(hmb.heat_duty_method || ''),
      calibrated_value: est?.status === 'applied' && finite(est.calibrated_value) ? est.calibrated_value : null,
      calibrated_version: est?.status === 'applied' ? Number(est.version || 0) : null,
      train: null,
    };
  }

  if (state.scenarios.length >= 4) {
    state.scenarios = [state.scenarios[0], ...state.scenarios.slice(2), snap];
    state.scenarioNotice = tr(`최대 4개까지 비교하므로 가장 오래된 비교안 대신 「${snap.label}」을 추가했습니다 (기준안은 유지).`, `Max 4 scenarios; replaced oldest comparison with “${snap.label}” (baseline kept).`);
  } else {
    state.scenarios = [...state.scenarios, snap];
    state.scenarioNotice = tr(`시나리오 「${snap.label}」을 비교 보드에 고정했습니다.`, `Pinned scenario “${snap.label}” to comparison board.`);
  }
  saveScenariosToStorage();
  render();
  document.querySelector('#scenario-board')?.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
}

function exportHmbCsv() {
  if (!canExportResult()) return;
  if (state.trainUnits.length > 1) {
    const train = state.trainResult!;
    downloadCsv(
      `${train.product_id}-${train.topology}-${train.summary.total_units}u-hmb.csv`,
      [tr('항목', 'Metric'), tr('트레인 전체', 'Plant total'), tr('단위', 'Unit')],
      trainBalanceRows(train),
    );
    return;
  }
  const hmb = state.result?.hmb_analysis;
  if (!hmb?.stream_table?.length) return;
  const mu = hmb.mass_unit || 'kg/h';
  const rows = (hmb.stream_table as Json[]).map(r => [
    r.species, r.label, r.mw_g_mol, r.inlet_kg_h, r.outlet_kg_h, r.delta_kg_h, r.outlet_wt_pct, r.outlet_mol_pct,
  ]);
  downloadCsv(
    `${state.recommendation?.product.id || 'process'}-hmb-stream-table.csv`,
    [tr('화학식', 'Formula'), tr('성분명', 'Species'), tr('분자량(g/mol)', 'MW (g/mol)'), tr(`유입(${mu})`, `In (${mu})`), tr(`출구(${mu})`, `Out (${mu})`), tr(`변화량(${mu})`, `Delta (${mu})`), tr('출구 wt%', 'Out wt%'), tr('출구 mol%', 'Out mol%')],
    rows,
  );
}

async function runDesignSpec() {
  if (calculationBusy() || !state.recommendation || !state.activeSchema) return;
  const tv = Number(state.designSpecTargetValue);
  if (!Number.isFinite(tv)) {
    state.designSpecError = tr('목표값은 유효한 숫자여야 합니다.', 'Target value must be a valid number.');
    render();
    return;
  }
  const tol = Number(state.designSpecTol || '0.05');
  const minB = state.designSpecMin.trim() ? Number(state.designSpecMin) : null;
  const maxB = state.designSpecMax.trim() ? Number(state.designSpecMax) : null;
  const sig = currentDesignSpecSignature();
  state.designSpecResult = null;
  state.designSpecSignature = '';
  state.designSpecBusy = true;
  state.designSpecError = '';
  render();
  try {
    const body: Json = {
      ...(_currentPredictPayload() || {}),
      target_metric: state.designSpecTargetMetric || undefined,
      target_value: tv,
      manipulated_variable: state.designSpecManipVar,
      min_bound: minB,
      max_bound: maxB,
      tolerance: Number.isFinite(tol) && tol > 0 ? tol : 0.05,
    };
    state.designSpecResult = await request('/api/platform/design-spec', body);
    state.designSpecSignature = sig;
  } catch (err) {
    state.designSpecError = err instanceof Error ? err.message : String(err);
  } finally {
    state.designSpecBusy = false;
    render();
  }
}

async function runCaseStudy2D() {
  if (calculationBusy() || !state.recommendation || !state.activeSchema) return;
  const parseVals = (raw: string) => raw.split(',').map(s => s.trim()).filter(Boolean).map(Number);
  const vx = parseVals(state.caseStudyValuesX);
  const vy = parseVals(state.caseStudyValuesY);
  if (vx.length < 2 || vx.length > 5 || vx.some(v => !Number.isFinite(v)) || vy.length < 2 || vy.length > 5 || vy.some(v => !Number.isFinite(v))) {
    state.caseStudyError = tr('X축과 Y축 모두 쉼표로 구분된 유효한 숫자 2~5개를 입력해 주세요.', 'Enter 2–5 comma-separated valid numbers for both X and Y axes.');
    render();
    return;
  }
  const sig = currentCaseStudySignature();
  state.caseStudyResult = null;
  state.caseStudySignature = '';
  state.caseStudyBusy = true;
  state.caseStudyError = '';
  render();
  try {
    const body: Json = {
      ...(_currentPredictPayload() || {}),
      var_x: state.caseStudyVarX,
      values_x: vx,
      var_y: state.caseStudyVarY,
      values_y: vy,
      target_metric: state.caseStudyTargetMetric || undefined,
      objective: state.caseStudyObjective,
    };
    state.caseStudyResult = await request('/api/platform/case-study', body);
    state.caseStudySignature = sig;
  } catch (err) {
    state.caseStudyError = err instanceof Error ? err.message : String(err);
  } finally {
    state.caseStudyBusy = false;
    render();
  }
}

async function runRecycleLoop() {
  if (calculationBusy() || !state.recommendation || !state.activeSchema) return;
  const sep = Number(state.recycleSepEff);
  const purge = Number(state.recyclePurgeFrac);
  if (!Number.isFinite(sep) || sep < 50 || sep > 99.9) {
    state.recycleError = tr('분리 효율은 50~99.9% 범위여야 합니다.', 'Separation efficiency must be between 50% and 99.9%.');
    render();
    return;
  }
  if (!Number.isFinite(purge) || purge < 0.1 || purge > 100) {
    state.recycleError = tr('퍼지율은 0.1~100% 범위여야 합니다.', 'Purge fraction must be between 0.1% and 100%.');
    render();
    return;
  }
  const sig = currentRecycleSignature();
  state.recycleResult = null;
  state.recycleSignature = '';
  state.recycleBusy = true;
  state.recycleError = '';
  render();
  try {
    const body: Json = {
      ...(_currentPredictPayload() || {}),
      separation_efficiency_pct: sep,
      purge_fraction_pct: purge,
    };
    state.recycleResult = await request('/api/platform/recycle-loop', body);
    state.recycleSignature = sig;
  } catch (err) {
    state.recycleError = err instanceof Error ? err.message : String(err);
  } finally {
    state.recycleBusy = false;
    render();
  }
}

function executePaletteItem(id: string) {
  state.paletteOpen = false;
  state.paletteQuery = '';
  if (id === 'action:settings') {
    state.settingsOpen = true;
    render();
    return;
  }
  if (id === 'action:guide') {
    const rt = (state.result?.reactor_type || state.activeSchema?.reactor_type || 'ALL').toUpperCase();
    state.guideFocus = (state.view === 'workbench' && ['PFR', 'CSTR', 'BR', 'EQUILIBRIUM'].includes(rt) ? rt : 'ALL') as GuideFocusCode;
    state.guideOpen = true;
    render();
    return;
  }
  if (id === 'action:lang_toggle') {
    state.prefs = { ...state.prefs, lang: state.prefs.lang === 'en' ? 'ko' : 'en' };
    setPrefs(state.prefs);
    render();
    return;
  }
  if (id === 'action:run') {
    if (state.view === 'workbench' && !calculationBusy()) void runPrediction();
    else render();
    return;
  }
  if (id === 'action:pin') {
    pinCurrentScenario();
    return;
  }
  if (id === 'action:hmb_csv') {
    exportHmbCsv();
    render();
    return;
  }
  if (id === 'action:python') {
    state.snippetMode = 'python';
    render();
    document.querySelector('#scenario-board')?.scrollIntoView({ behavior: 'smooth', block: 'start' });
    return;
  }
  if (id.startsWith('nav:')) {
    const sel = id.slice(4);
    render();
    document.querySelector(sel)?.scrollIntoView({ behavior: 'smooth', block: 'start' });
    return;
  }
  if (id.startsWith('product:')) {
    const pid = id.slice(8);
    if (!calculationBusy()) void openEnvironmentStep(pid);
    else render();
    return;
  }
  render();
}

// ---------------------------------------------------------------------------
// Bind Events
// ---------------------------------------------------------------------------

function bind() {
  // Aspen-style Workspace Sheet Tab active highlight
  const wsTabs = Array.from(document.querySelectorAll<HTMLAnchorElement>('.ws-tab'));
  wsTabs.forEach(tab => tab.addEventListener('click', () => {
    wsTabs.forEach(t => t.classList.remove('active'));
    tab.classList.add('active');
  }));

  // Reactor & Equipment Field Guide events (available on all steps)
  document.querySelector('#nav-reactor-guide')?.addEventListener('click', e => {
    if (state.view !== 'launcher') {
      e.preventDefault();
      const rt = (state.result?.reactor_type || state.activeSchema?.reactor_type || 'ALL').toUpperCase();
      state.guideFocus = (state.view === 'workbench' && ['PFR', 'CSTR', 'BR', 'EQUILIBRIUM'].includes(rt) ? rt : 'ALL') as GuideFocusCode;
      state.guideOpen = true;
      render();
    }
  });
  document.querySelectorAll<HTMLElement>('[data-open-guide]').forEach(btn => btn.addEventListener('click', e => {
    e.stopPropagation();
    const code = (btn.dataset.openGuide || 'ALL').toUpperCase() as GuideFocusCode;
    state.guideFocus = code;
    state.guideOpen = true;
    render();
  }));
  document.querySelectorAll<HTMLElement>('[data-guide-tab]').forEach(btn => btn.addEventListener('click', () => {
    state.guideFocus = (btn.dataset.guideTab || 'ALL').toUpperCase() as GuideFocusCode;
    render();
  }));
  document.querySelectorAll<HTMLElement>('[data-guide-product]').forEach(btn => btn.addEventListener('click', () => {
    const pid = btn.dataset.guideProduct;
    if (!pid || calculationBusy()) return;
    state.guideOpen = false;
    void openEnvironmentStep(pid);
  }));
  document.querySelector('#guide-close-btn')?.addEventListener('click', () => { state.guideOpen = false; render(); });
  document.querySelector('#guide-done-btn')?.addEventListener('click', () => { state.guideOpen = false; render(); });
  document.querySelector('#guide-backdrop')?.addEventListener('click', e => {
    if (e.target === e.currentTarget) { state.guideOpen = false; render(); }
  });

  // User Preferences / Settings Modal events
  document.querySelector('#open-settings-btn')?.addEventListener('click', () => {
    state.settingsOpen = true;
    render();
  });
  document.querySelector('#settings-close-btn')?.addEventListener('click', () => {
    state.settingsOpen = false;
    render();
  });
  document.querySelector('#settings-done-btn')?.addEventListener('click', () => {
    state.settingsOpen = false;
    render();
  });
  document.querySelector('#settings-backdrop')?.addEventListener('click', e => {
    if (e.target === e.currentTarget) { state.settingsOpen = false; render(); }
  });
  document.querySelector('#settings-reset-btn')?.addEventListener('click', () => {
    state.prefs = { ...DEFAULT_PREFS };
    setPrefs(state.prefs);
    render();
  });
  document.querySelectorAll<HTMLButtonElement>('[data-pref-lang]').forEach(btn => btn.addEventListener('click', () => {
    const lang = btn.dataset.prefLang as Lang;
    if (lang === 'ko' || lang === 'en') { state.prefs = { ...state.prefs, lang }; setPrefs(state.prefs); render(); }
  }));
  document.querySelectorAll<HTMLButtonElement>('[data-pref-theme]').forEach(btn => btn.addEventListener('click', () => {
    const theme = btn.dataset.prefTheme as Theme;
    if (theme === 'light' || theme === 'dark') { state.prefs = { ...state.prefs, theme }; setPrefs(state.prefs); render(); }
  }));
  document.querySelectorAll<HTMLButtonElement>('[data-pref-density]').forEach(btn => btn.addEventListener('click', () => {
    const density = btn.dataset.prefDensity as Density;
    if (density === 'comfortable' || density === 'compact') { state.prefs = { ...state.prefs, density }; setPrefs(state.prefs); render(); }
  }));
  document.querySelectorAll<HTMLButtonElement>('[data-pref-decimals]').forEach(btn => btn.addEventListener('click', () => {
    const d = Number(btn.dataset.prefDecimals) as Decimals;
    if (d === 2 || d === 3 || d === 4) { state.prefs = { ...state.prefs, decimals: d }; setPrefs(state.prefs); render(); }
  }));

  // Modern Engineering Suite events
  document.querySelector('#open-palette-btn')?.addEventListener('click', () => {
    state.paletteOpen = true;
    render();
    window.setTimeout(() => document.querySelector<HTMLInputElement>('#cmd-search-input')?.focus(), 10);
  });
  document.querySelector('#cmd-close-btn')?.addEventListener('click', () => {
    state.paletteOpen = false; state.paletteQuery = ''; render();
  });
  document.querySelector('#cmd-backdrop')?.addEventListener('click', e => {
    if (e.target === e.currentTarget) { state.paletteOpen = false; state.paletteQuery = ''; render(); }
  });
  document.querySelector<HTMLInputElement>('#cmd-search-input')?.addEventListener('input', e => {
    state.paletteQuery = (e.target as HTMLInputElement).value;
    const listWrap = document.querySelector('.cmd-list');
    if (listWrap) {
      const q = state.paletteQuery.trim().toLowerCase();
      const filtered = q
        ? _buildPaletteItems().filter(it => `${it.label} ${it.hint} ${it.keywords} ${it.group}`.toLowerCase().includes(q))
        : _buildPaletteItems();
      listWrap.innerHTML = filtered.length
        ? filtered.slice(0, 18).map(it => `<button type="button" class="cmd-item" data-cmd-id="${escape(it.id)}"><span class="cmd-item-group">${escape(it.group)}</span><strong>${escape(it.label)}</strong><small>${escape(it.hint)}</small></button>`).join('')
        : `<div class="cmd-empty">${tr('일치하는 명령이나 물질이 없습니다.', 'No matching commands or products.')}</div>`;
      listWrap.querySelectorAll<HTMLButtonElement>('[data-cmd-id]').forEach(btn => btn.addEventListener('click', () => {
        if (btn.dataset.cmdId) executePaletteItem(btn.dataset.cmdId);
      }));
    }
  });
  document.querySelectorAll<HTMLButtonElement>('[data-cmd-id]').forEach(btn => btn.addEventListener('click', () => {
    if (btn.dataset.cmdId) executePaletteItem(btn.dataset.cmdId);
  }));

  document.querySelector('#toggle-all-species-btn')?.addEventListener('click', () => {
    state.showAllSpecies = !state.showAllSpecies;
    render();
  });
  document.querySelector('#export-hmb-csv-btn')?.addEventListener('click', () => exportHmbCsv());

  document.querySelector('#heading-pin-scenario')?.addEventListener('click', () => pinCurrentScenario());
  document.querySelector('#pin-scenario-btn')?.addEventListener('click', () => pinCurrentScenario());
  document.querySelector('#clear-scenarios-btn')?.addEventListener('click', () => {
    state.scenarios = [];
    state.scenarioNotice = tr('고정된 시나리오 목록을 비웠습니다.', 'Cleared all pinned scenarios.');
    saveScenariosToStorage();
    render();
  });
  document.querySelector('#export-scenarios-json-btn')?.addEventListener('click', () => {
    if (state.scenarios.length) download(state.scenarios, 'flowlab-scenarios-comparison.json');
  });
  document.querySelector('#toggle-python-snippet-btn')?.addEventListener('click', () => {
    state.snippetMode = state.snippetMode === 'python' ? 'none' : 'python';
    render();
  });
  document.querySelector('#toggle-curl-snippet-btn')?.addEventListener('click', () => {
    state.snippetMode = state.snippetMode === 'curl' ? 'none' : 'curl';
    render();
  });
  document.querySelector('#copy-snippet-btn')?.addEventListener('click', async () => {
    const req = _currentSnippetRequest();
    if (!req) return;
    const text = state.snippetMode === 'curl' ? buildCurlSnippet(req.payload, req.endpoint) : buildPythonSnippet(req.payload, req.endpoint);
    const ok = await copyToClipboard(text);
    state.scenarioNotice = ok ? tr('재현 코드를 클립보드에 복사했습니다.', 'Copied snippet to clipboard.') : tr('복사 권한이 없습니다. 코드 영역을 직접 선택해 복사해 주세요.', 'Clipboard denied. Select and copy the code block manually.');
    render();
  });
  document.querySelectorAll<HTMLButtonElement>('[data-sc-del]').forEach(btn => btn.addEventListener('click', () => {
    const id = btn.dataset.scDel;
    state.scenarios = state.scenarios.filter(s => s.id !== id);
    saveScenariosToStorage();
    render();
  }));
  document.querySelectorAll<HTMLButtonElement>('[data-sc-load]').forEach(btn => btn.addEventListener('click', () => {
    const sc = state.scenarios.find(s => s.id === btn.dataset.scLoad);
    if (sc && !calculationBusy()) {
      const savedTrain = sc.train && sc.train.units.length > 1 ? sc.train : null;
      void selectEnvironmentAndModel(
        sc.product_id,
        sc.reactor_type,
        state.preference,
        sc.model_id,
        sc.parameters,
        sc.composition,
        savedTrain
          ? () => {
              state.trainTopology = savedTrain.topology;
              state.trainFeedMode = savedTrain.feed_scaling_mode;
              state.trainUnits = savedTrain.units.map(u => ({ ...u }));
              state.selectedUnitIndex = 0;
              state.trainResult = null;
              state.trainResultSignature = '';
            }
          : undefined,
      );
    }
  }));

  // Design Spec / ADJUST events
  document.querySelector<HTMLSelectElement>('#ds-target-metric')?.addEventListener('change', e => {
    state.designSpecTargetMetric = (e.target as HTMLSelectElement).value;
    updateDesignSpecStatus();
  });
  document.querySelector<HTMLInputElement>('#ds-target-value')?.addEventListener('input', e => {
    state.designSpecTargetValue = (e.target as HTMLInputElement).value;
    updateDesignSpecStatus();
  });
  document.querySelector<HTMLSelectElement>('#ds-manip-var')?.addEventListener('change', e => {
    state.designSpecManipVar = (e.target as HTMLSelectElement).value;
    const b = state.activeSchema?.bounds?.[state.designSpecManipVar];
    if (b) {
      state.designSpecMin = String(b.min);
      state.designSpecMax = String(b.max);
      const minEl = document.querySelector<HTMLInputElement>('#ds-min-bound');
      const maxEl = document.querySelector<HTMLInputElement>('#ds-max-bound');
      if (minEl) minEl.value = state.designSpecMin;
      if (maxEl) maxEl.value = state.designSpecMax;
    }
    updateDesignSpecStatus();
  });
  document.querySelector<HTMLInputElement>('#ds-min-bound')?.addEventListener('input', e => {
    state.designSpecMin = (e.target as HTMLInputElement).value;
    updateDesignSpecStatus();
  });
  document.querySelector<HTMLInputElement>('#ds-max-bound')?.addEventListener('input', e => {
    state.designSpecMax = (e.target as HTMLInputElement).value;
    updateDesignSpecStatus();
  });
  document.querySelector<HTMLInputElement>('#ds-tolerance')?.addEventListener('input', e => {
    state.designSpecTol = (e.target as HTMLInputElement).value;
    updateDesignSpecStatus();
  });
  document.querySelector('#design-spec-form')?.addEventListener('submit', e => {
    e.preventDefault();
    void runDesignSpec();
  });
  document.querySelector('#ds-use-suggested-btn')?.addEventListener('click', () => {
    if (finite(state.designSpecResult?.suggested_target)) {
      state.designSpecTargetValue = String(state.designSpecResult.suggested_target);
      render();
      void runDesignSpec();
    }
  });
  document.querySelector('#ds-apply-btn')?.addEventListener('click', () => {
    const solParams = state.designSpecResult?.prediction?.parameters;
    if (solParams && !calculationBusy() && !designSpecIsStale() && state.designSpecResult?.status === 'converged') {
      state.params = { ...solParams };
      clearQuickMeasurementDraft();
      syncActiveToolVariables();
      render();
      void runPrediction();
      document.querySelector('#process-flowsheet')?.scrollIntoView({ behavior: 'smooth', block: 'start' });
    }
  });
  document.querySelector('#ds-export-csv-btn')?.addEventListener('click', () => {
    const ds = state.designSpecResult;
    if (!ds?.trace?.length || designSpecIsStale() || calculationBusy()) return;
    downloadCsv(
      `${ds.product_id}-design-spec-trace.csv`,
      ['Step', 'Phase', `${ds.manipulated_label} (${ds.manipulated_unit})`, `${ds.target_label} (${ds.target_unit})`, 'Residual'],
      (ds.trace as Json[]).map(t => [t.step, t.phase, t.x_value, t.y_value, t.residual]),
    );
  });

  // Case Study 2D events
  document.querySelector<HTMLSelectElement>('#cs-var-x')?.addEventListener('change', e => {
    state.caseStudyVarX = (e.target as HTMLSelectElement).value;
    if (state.activeSchema) {
      const pts = suggestedSweepValues(state.activeSchema, state.caseStudyVarX).split(',').map(v => v.trim()).filter(Boolean);
      state.caseStudyValuesX = [pts[0], pts[Math.floor(pts.length / 2)], pts[pts.length - 1]].filter((v, i, arr) => v && arr.indexOf(v) === i).join(', ');
      const el = document.querySelector<HTMLInputElement>('#cs-values-x');
      if (el) el.value = state.caseStudyValuesX;
    }
    updateCaseStudyStatus();
  });
  document.querySelector<HTMLInputElement>('#cs-values-x')?.addEventListener('input', e => {
    state.caseStudyValuesX = (e.target as HTMLInputElement).value;
    updateCaseStudyStatus();
  });
  document.querySelector<HTMLSelectElement>('#cs-var-y')?.addEventListener('change', e => {
    state.caseStudyVarY = (e.target as HTMLSelectElement).value;
    if (state.activeSchema) {
      const pts = suggestedSweepValues(state.activeSchema, state.caseStudyVarY).split(',').map(v => v.trim()).filter(Boolean);
      state.caseStudyValuesY = [pts[0], pts[Math.floor(pts.length / 2)], pts[pts.length - 1]].filter((v, i, arr) => v && arr.indexOf(v) === i).join(', ');
      const el = document.querySelector<HTMLInputElement>('#cs-values-y');
      if (el) el.value = state.caseStudyValuesY;
    }
    updateCaseStudyStatus();
  });
  document.querySelector<HTMLInputElement>('#cs-values-y')?.addEventListener('input', e => {
    state.caseStudyValuesY = (e.target as HTMLInputElement).value;
    updateCaseStudyStatus();
  });
  document.querySelector<HTMLSelectElement>('#cs-target-metric')?.addEventListener('change', e => {
    state.caseStudyTargetMetric = (e.target as HTMLSelectElement).value;
    updateCaseStudyStatus();
  });
  document.querySelector<HTMLSelectElement>('#cs-objective')?.addEventListener('change', e => {
    state.caseStudyObjective = (e.target as HTMLSelectElement).value as 'maximize' | 'minimize';
    updateCaseStudyStatus();
  });
  document.querySelector('#case-study-form')?.addEventListener('submit', e => {
    e.preventDefault();
    void runCaseStudy2D();
  });
  document.querySelector('#cs-apply-opt-btn')?.addEventListener('click', () => {
    const optParams = state.caseStudyResult?.optimal_cell?.parameters;
    if (optParams && !calculationBusy() && !caseStudyIsStale()) {
      state.params = { ...optParams };
      clearQuickMeasurementDraft();
      syncActiveToolVariables();
      render();
      void runPrediction();
      document.querySelector('#process-flowsheet')?.scrollIntoView({ behavior: 'smooth', block: 'start' });
    }
  });
  document.querySelectorAll<HTMLElement>('[data-cs-xi]').forEach(td => td.addEventListener('click', () => {
    if (calculationBusy() || caseStudyIsStale()) return;
    const xi = Number(td.dataset.csXi);
    const yi = Number(td.dataset.csYi);
    const cell = state.caseStudyResult?.matrix?.[yi]?.[xi];
    if (cell?.parameters) {
      state.params = { ...cell.parameters };
      clearQuickMeasurementDraft();
      syncActiveToolVariables();
      render();
      void runPrediction();
      document.querySelector('#process-flowsheet')?.scrollIntoView({ behavior: 'smooth', block: 'start' });
    }
  }));
  document.querySelector('#cs-export-csv-btn')?.addEventListener('click', () => {
    const cs = state.caseStudyResult;
    if (!cs?.flat_rows?.length || caseStudyIsStale() || calculationBusy()) return;
    downloadCsv(
      `${cs.product_id}-case-study-2d.csv`,
      [`${cs.var_x_label} (${cs.var_x_unit})`, `${cs.var_y_label} (${cs.var_y_unit})`, `${cs.target_label} (${cs.target_unit})`, 'Status'],
      (cs.flat_rows as Json[]).map(r => [r.x_value, r.y_value, r.value, r.status]),
    );
  });

  // Recycle + Purge Loop events
  document.querySelector<HTMLInputElement>('#rc-sep-eff')?.addEventListener('input', e => {
    state.recycleSepEff = (e.target as HTMLInputElement).value;
    updateRecycleStatus();
  });
  document.querySelector<HTMLInputElement>('#rc-purge-frac')?.addEventListener('input', e => {
    state.recyclePurgeFrac = (e.target as HTMLInputElement).value;
    updateRecycleStatus();
  });
  document.querySelector('#recycle-loop-form')?.addEventListener('submit', e => {
    e.preventDefault();
    void runRecycleLoop();
  });
  document.querySelector('#rc-export-csv-btn')?.addEventListener('click', () => {
    const rc = state.recycleResult;
    if (!rc?.streams?.length || recycleIsStale() || calculationBusy()) return;
    downloadCsv(
      `${rc.product_id}-recycle-loop-streams.csv`,
      [tr('스트림ID', 'Stream ID'), tr('설명', 'Description'), tr('총질량유량(kg/h)', 'Total Mass Flow (kg/h)'), `${rc.limiting_reactant}(kg/h)`, `${rc.product_species}(kg/h)`],
      (rc.streams as Json[]).map(s => [s.stream_id, s.name_ko, s.total_mass_kg_h, s.limiting_kg_h, s.product_kg_h]),
    );
  });

  document.querySelector('#brand-home')?.addEventListener('click', e => {
    e.preventDefault();
    if (!calculationBusy()) { state.view = 'launcher'; render(); }
  });
  document.querySelector('#nav-launcher')?.addEventListener('click', e => {
    e.preventDefault();
    if (!calculationBusy()) { state.view = 'launcher'; render(); }
  });
  document.querySelector('#nav-environment')?.addEventListener('click', e => {
    e.preventDefault();
    if (!calculationBusy() && state.envData) { state.view = 'environment'; render(); }
  });
  document.querySelector('#back-to-launcher-btn')?.addEventListener('click', () => {
    if (!calculationBusy()) { state.view = 'launcher'; render(); }
  });
  document.querySelector('#change-substance-btn')?.addEventListener('click', () => {
    if (!calculationBusy()) { state.view = 'launcher'; render(); }
  });
  document.querySelector('#change-environment-btn')?.addEventListener('click', () => {
    if (!calculationBusy() && state.recommendation) {
      void openEnvironmentStep(state.recommendation.product.id);
    }
  });
  document.querySelector('#ribbon-run-btn')?.addEventListener('click', () => {
    if (!calculationBusy() && state.view === 'workbench') {
      void runPrediction();
    }
  });
  document.querySelectorAll<HTMLElement | SVGElement>('[data-scroll-target]').forEach(el => el.addEventListener('click', () => {
    const sel = el.dataset.scrollTarget;
    if (sel) document.querySelector(sel)?.scrollIntoView({ behavior: 'smooth', block: 'start' });
  }));

  // Multi-reactor Plant Train Builder events
  document.querySelectorAll<HTMLButtonElement>('[data-train-topo]').forEach(btn => btn.addEventListener('click', () => {
    if (calculationBusy()) return;
    const next = btn.dataset.trainTopo as 'parallel' | 'series';
    if (!next || next === state.trainTopology) return;
    state.trainTopology = next;
    state.trainUnits = state.trainUnits.map((u, idx) => ({ ...u, tag: _defaultUnitTag(idx, next) }));
    if (next === 'series' && state.trainUnits.length < 2) {
      state.trainUnits.push({ tag: _defaultUnitTag(1, 'series'), status: 'online', temp_delta_c: 0, load_pct: 100 });
    }
    state.trainResult = null;
    state.trainResultSignature = '';
    render();
    if (state.trainUnits.length > 1) void runPlantTrain();
  }));
  document.querySelector('#train-add-unit')?.addEventListener('click', () => {
    if (calculationBusy() || state.trainUnits.length >= 12) return;
    const idx = state.trainUnits.length;
    state.trainUnits = [
      ...state.trainUnits,
      { tag: _defaultUnitTag(idx, state.trainTopology), status: 'online', temp_delta_c: 0, load_pct: 100 },
    ];
    state.selectedUnitIndex = idx;
    state.trainResult = null;
    state.trainResultSignature = '';
    render();
    void runPlantTrain();
  });
  document.querySelector('#train-remove-unit')?.addEventListener('click', () => {
    if (calculationBusy() || state.trainUnits.length <= 1) return;
    state.trainUnits = state.trainUnits.slice(0, -1);
    if (state.trainUnits.every(u => u.status === 'standby')) {
      state.trainUnits[0].status = 'online';
    }
    state.selectedUnitIndex = Math.min(state.selectedUnitIndex, state.trainUnits.length - 1);
    state.trainResult = null;
    state.trainResultSignature = '';
    if (state.trainUnits.length === 1) {
      const prevSig = inputSignature(state.params, state.composition);
      foldSingleUnitOffsetsIntoParams();
      if (inputSignature(state.params, state.composition) !== prevSig) {
        clearQuickMeasurementDraft();
      }
      render();
      if (!state.result || resultIsStale()) {
        void runPrediction();
      }
      return;
    }
    render();
    void runPlantTrain();
  });
  document.querySelector<HTMLSelectElement>('#train-feed-mode')?.addEventListener('change', e => {
    state.trainFeedMode = (e.target as HTMLSelectElement).value as 'per_unit_base' | 'split_total';
    state.trainResult = null;
    state.trainResultSignature = '';
    render();
    if (state.trainUnits.length > 1) void runPlantTrain();
  });
  document.querySelectorAll<HTMLButtonElement>('[data-train-preset]').forEach(btn => btn.addEventListener('click', () => {
    const preset = btn.dataset.trainPreset;
    if (preset) applyTrainPreset(preset);
  }));
  document.querySelector('#train-run-btn')?.addEventListener('click', () => {
    void runPlantTrain();
  });
  document.querySelectorAll<HTMLButtonElement>('[data-select-unit]').forEach(btn => btn.addEventListener('click', () => {
    const idx = Number(btn.dataset.selectUnit);
    if (Number.isFinite(idx) && idx >= 0 && idx < state.trainUnits.length) {
      if (state.trainUnits.length === 1) {
        document.querySelector('#conditions')?.scrollIntoView({ behavior: 'smooth', block: 'start' });
        return;
      }
      state.selectedUnitIndex = idx;
      render();
    }
  }));
  document.querySelector<HTMLInputElement>('#unit-tag-input')?.addEventListener('input', e => {
    const u = state.trainUnits[state.selectedUnitIndex];
    if (u) {
      u.tag = (e.target as HTMLInputElement).value;
      updateResultStatus();
    }
  });
  document.querySelector<HTMLSelectElement>('#unit-status-select')?.addEventListener('change', e => {
    const u = state.trainUnits[state.selectedUnitIndex];
    if (u) {
      u.status = (e.target as HTMLSelectElement).value as 'online' | 'standby';
      state.trainError = '';
      render();
    }
  });
  document.querySelector<HTMLInputElement>('#unit-temp-delta')?.addEventListener('input', e => {
    const u = state.trainUnits[state.selectedUnitIndex];
    const raw = (e.target as HTMLInputElement).value.trim();
    if (u) {
      u.temp_delta_c = raw === '' ? Number.NaN : Number(raw);
      updateResultStatus();
    }
  });
  document.querySelector<HTMLInputElement>('#unit-load-pct')?.addEventListener('input', e => {
    const u = state.trainUnits[state.selectedUnitIndex];
    const raw = (e.target as HTMLInputElement).value.trim();
    if (u) {
      u.load_pct = raw === '' ? Number.NaN : Number(raw);
      updateResultStatus();
    }
  });
  document.querySelector('#unit-apply-run-btn')?.addEventListener('click', () => {
    void runPlantTrain();
  });

  // Compute Accelerator (GPU / CPU) events
  document.querySelector('#toggle-gpu-btn')?.addEventListener('click', () => {
    void toggleGpuAcceleration();
  });
  document.querySelector('#detect-compute-btn')?.addEventListener('click', () => {
    void detectComputeNow();
  });
  document.querySelector('#run-compute-bench-btn')?.addEventListener('click', () => {
    void runComputeBenchmarkNow();
  });
  document.querySelector<HTMLInputElement>('#llm-enabled-checkbox')?.addEventListener('change', e => {
    state.llmEnabledInput = (e.target as HTMLInputElement).checked;
  });
  document.querySelector<HTMLInputElement>('#llm-url-input')?.addEventListener('input', e => {
    state.llmUrlInput = (e.target as HTMLInputElement).value;
  });
  document.querySelector<HTMLInputElement>('#llm-model-input')?.addEventListener('input', e => {
    state.llmModelInput = (e.target as HTMLInputElement).value;
  });
  document.querySelector('#local-llm-form')?.addEventListener('submit', e => {
    e.preventDefault();
    void saveLocalLlmSettings();
  });

  // Natural-language Prompt Console events
  document.querySelector<HTMLInputElement>('#prompt-command-input')?.addEventListener('input', e => {
    state.promptInput = (e.target as HTMLInputElement).value;
  });
  document.querySelector('#prompt-command-form')?.addEventListener('submit', e => {
    e.preventDefault();
    void runPromptCommand();
  });
  document.querySelectorAll<HTMLButtonElement>('[data-prompt-example-idx]').forEach(btn => btn.addEventListener('click', () => {
    const idx = Number(btn.dataset.promptExampleIdx);
    const ex = state.promptExamples[idx];
    if (!ex || calculationBusy()) return;
    if (ex.fillOnly) {
      state.promptInput = state.prefs.lang === 'en' ? (ex.prompt_en || ex.prompt) : ex.prompt;
      state.promptError = '';
      state.promptNotice = (state.prefs.lang === 'en' ? (ex.hint_en || ex.hint) : ex.hint) || tr('명령 양식을 입력창에 채웠습니다. 내용을 확인·수정한 뒤 「명령 실행」을 누르세요.', 'Template filled. Review or edit values and click Execute.');
      render();
      const input = document.querySelector<HTMLInputElement>('#prompt-command-input');
      if (input) {
        input.focus();
        const phStart = input.value.indexOf('<');
        const phEnd = phStart >= 0 ? input.value.indexOf('>', phStart) : -1;
        if (phStart >= 0 && phEnd > phStart) {
          input.setSelectionRange(phStart, phEnd + 1);
        }
      }
      return;
    }
    void runPromptCommand(state.prefs.lang === 'en' ? (ex.prompt_en || ex.prompt) : ex.prompt);
  }));
  document.querySelectorAll<HTMLButtonElement>('[data-prompt-open-idx]').forEach(btn => btn.addEventListener('click', () => {
    const idx = Number(btn.dataset.promptOpenIdx);
    const entry = state.promptHistory[idx];
    const act = entry?.ui_action;
    if (!act || calculationBusy()) return;
    if (act.type === 'open_environment' && act.product_id) {
      void openEnvironmentStep(act.product_id);
    } else if (act.type === 'open_workbench' && act.product_id) {
      void selectEnvironmentAndModel(act.product_id, act.reactor_type, state.preference, act.model_id, act.parameters, act.composition).then(() => {
        if (act.scroll_target) {
          window.setTimeout(() => document.querySelector(act.scroll_target)?.scrollIntoView({ behavior: 'smooth', block: 'start' }), 150);
        }
      });
    }
  }));

  // Continual self-learning quick measurement events
  document.querySelector<HTMLInputElement>('#quick-meas-yield')?.addEventListener('input', e => {
    state.quickMeasYield = (e.target as HTMLInputElement).value;
  });
  document.querySelector<HTMLInputElement>('#quick-meas-group')?.addEventListener('input', e => {
    state.quickMeasGroup = (e.target as HTMLInputElement).value;
  });
  document.querySelector<HTMLInputElement>('#quick-meas-source')?.addEventListener('input', e => {
    state.quickMeasSource = (e.target as HTMLInputElement).value;
  });
  document.querySelector('#quick-measurement-form')?.addEventListener('submit', e => {
    e.preventDefault();
    void submitQuickMeasurement();
  });
  document.querySelector('#manual-continual-train-btn')?.addEventListener('click', () => {
    void runManualContinualTrain();
  });
  document.querySelector('#import-literature-train-btn')?.addEventListener('click', () => {
    void runImportLiteratureTrain();
  });

  // Step 1: Launcher events
  document.querySelector<HTMLInputElement>('#product-query-input')?.addEventListener('input', e => {
    state.queryInput = (e.target as HTMLInputElement).value;
  });
  document.querySelector<HTMLSelectElement>('#launcher-preference')?.addEventListener('change', e => {
    state.preference = (e.target as HTMLSelectElement).value;
  });
  document.querySelector('#launcher-form')?.addEventListener('submit', e => {
    e.preventDefault();
    const q = state.queryInput.trim();
    if (!q) { state.launcherError = tr('예측할 화학 물질 이름이나 화학식을 입력해 주세요 (예: 초산에틸, MEG, 암모니아, 메탄올, 에틸렌).', 'Enter a chemical name or formula (e.g., Ammonia, Methanol, Ethylene, MEG, Ethyl Acetate).'); render(); return; }
    void openEnvironmentStep(q);
  });
  document.querySelectorAll<HTMLButtonElement>('[data-quick-query]').forEach(btn => btn.addEventListener('click', () => {
    state.queryInput = btn.dataset.quickQuery || '';
    void openEnvironmentStep(state.queryInput);
  }));
  document.querySelectorAll<HTMLButtonElement>('[data-select-product]').forEach(btn => btn.addEventListener('click', () => {
    const pid = btn.dataset.selectProduct || '';
    if (pid) void openEnvironmentStep(pid);
  }));

  // Step 2: Environment choice events
  document.querySelectorAll<HTMLButtonElement>('[data-choose-env]').forEach(btn => btn.addEventListener('click', () => {
    const rt = btn.dataset.chooseEnv || '';
    if (rt && state.envData) {
      void selectEnvironmentAndModel(state.envData.product.id, rt, state.preference);
    }
  }));

  // Step 3: Workbench events
  document.querySelectorAll<HTMLButtonElement>('[data-switch-model]').forEach(btn => btn.addEventListener('click', () => {
    const targetId = btn.dataset.switchModel;
    const candidate = state.recommendation?.candidates.find(c => c.model_id === targetId);
    if (candidate && targetId !== state.activeModelId && !calculationBusy()) {
      applyCandidateModel(candidate);
      if (candidate.model_id === 'naphtha_steam_cracking_pfr' && !state.firstCatalog) void loadNaphthaExtras();
      render();
      void runPrediction();
    }
  }));

  document.querySelector<HTMLFormElement>('#conditions-form')?.addEventListener('submit', e => {
    e.preventDefault();
    void runPrediction();
  });
  document.querySelectorAll<HTMLInputElement | HTMLSelectElement>('[data-param]').forEach(input => input.addEventListener(input instanceof HTMLSelectElement ? 'change' : 'input', () => {
    const key = input.dataset.param!;
    state.params[key] = input instanceof HTMLSelectElement || !input.value ? input.value : Number(input.value);
    clearQuickMeasurementDraft();
    if (key === 'reactor_basis') {
      syncActiveToolVariables();
      render();
    } else {
      updateResultStatus();
    }
  }));
  document.querySelectorAll<HTMLInputElement>('[data-species]').forEach(input => input.addEventListener('input', () => {
    state.composition[input.dataset.species!] = Number(input.value);
    clearQuickMeasurementDraft();
    const total = Object.values(state.composition).reduce((sum, val) => sum + Number(val || 0), 0);
    const totalNode = document.querySelector('#composition-total');
    if (totalNode) {
      totalNode.classList.toggle('invalid', Math.abs(total - 100) > 1e-6);
      const strong = totalNode.querySelector('strong');
      if (strong) strong.textContent = `${fixed(total, 1)}%`;
    }
    updateResultStatus();
  }));

  document.querySelector('#set-baseline')?.addEventListener('click', () => {
    if (!canExportResult()) return;
    state.baseline = structuredClone(state.trainUnits.length > 1 ? state.trainResult : state.result);
    render();
  });
  document.querySelector('#export-result')?.addEventListener('click', () => {
    if (!canExportResult()) return;
    const multi = state.trainUnits.length > 1;
    const result = multi ? state.trainResult : state.result;
    const suffix = multi ? `-${state.trainTopology}-${state.trainUnits.length}u` : '';
    const name = `${state.recommendation?.product.id || 'chemical'}-${state.activeModelId || 'result'}${suffix}.json`;
    download({ ...result, ...(state.baseline ? { comparison_baseline: state.baseline } : {}) }, name);
  });

  document.querySelector<HTMLSelectElement>('#sweep-variable')?.addEventListener('change', e => {
    state.sweepVariable = (e.target as HTMLSelectElement).value;
    if (state.activeSchema) state.sweepValues = suggestedSweepValues(state.activeSchema, state.sweepVariable);
    const input = document.querySelector<HTMLInputElement>('#sweep-values');
    if (input) input.value = state.sweepValues;
    updateSweepStatus();
  });
  document.querySelector<HTMLInputElement>('#sweep-values')?.addEventListener('input', e => {
    state.sweepValues = (e.target as HTMLInputElement).value;
    updateSweepStatus();
  });
  document.querySelector('#sweep-form')?.addEventListener('submit', e => {
    e.preventDefault();
    void runSweep();
  });

  document.querySelectorAll<HTMLInputElement>('[data-first-param]').forEach(input => input.addEventListener('change', () => {
    state.firstParams[input.dataset.firstParam!] = Number(input.value);
  }));
  document.querySelector('#first-order-form')?.addEventListener('submit', e => {
    e.preventDefault();
    void runFirstOrder();
  });

  bindLibrarySection({
    onLoadCase(payload) {
      if (calculationBusy()) {
        state.error = tr('현재 계산이 끝난 뒤 보존한 조건을 불러오세요.', 'Wait for the current calculation to finish before loading saved conditions.');
        render();
        return false;
      }
      const pid = payload.product_id || 'ethylene';
      const mid = payload.model_id || 'naphtha_steam_cracking_pfr';
      const rt = payload.reactor_type || undefined;
      return new Promise<boolean>(resolve => {
        let settled = false;
        const done = (ok: boolean) => {
          if (settled) return;
          settled = true;
          resolve(ok);
        };
        void selectEnvironmentAndModel(pid, rt, state.preference, mid, payload.parameters, payload.composition, () => done(true))
          .then(ok => done(ok));
      });
    },
    onChange() {
      void loadContinualStatus();
    },
  });
}

window.addEventListener('keydown', e => {
  if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'k') {
    e.preventDefault();
    state.paletteOpen = !state.paletteOpen;
    state.paletteQuery = '';
    render();
    if (state.paletteOpen) {
      window.setTimeout(() => document.querySelector<HTMLInputElement>('#cmd-search-input')?.focus(), 10);
    }
  } else if (e.key === 'Escape' && state.guideOpen) {
    state.guideOpen = false;
    render();
  } else if (e.key === 'Escape' && state.settingsOpen) {
    state.settingsOpen = false;
    render();
  } else if (e.key === 'Escape' && state.paletteOpen) {
    state.paletteOpen = false;
    state.paletteQuery = '';
    render();
  }
});

async function start() {
  state.prefs = loadPrefs();
  applyPrefsToDom(state.prefs);
  loadScenariosFromStorage();
  render();
  void refreshLibrary();
  await Promise.all([loadProducts(), loadContinualStatus(), loadComputeStatus(), loadLiteratureReport()]);
  render();

  const urlParams = new URLSearchParams(window.location.search);
  const initialProduct = urlParams.get('product');
  const initialReactor = urlParams.get('reactor') || undefined;
  const initialModel = urlParams.get('model') || undefined;
  if (initialProduct) {
    if (initialReactor || initialModel) {
      await selectEnvironmentAndModel(initialProduct, initialReactor, state.preference, initialModel);
    } else {
      await openEnvironmentStep(initialProduct);
    }
  }
}

void start();
