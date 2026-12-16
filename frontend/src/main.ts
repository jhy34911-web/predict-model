import './styles.css';
import './platform.css';
import { renderLibrarySection, bindLibrarySection, refreshLibrary } from './library';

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
  sweepError: '',
  sweepBusy: false,

  // Natural-language prompt command console
  promptInput: '',
  promptBusy: false,
  promptError: '',
  promptHistory: [] as Json[],
  promptExamples: [
    { label: '단일 수율 예측', prompt: '암모니아 200bar 450도에서 수율 예측해줘' },
    { label: 'CSTR 슬러리 예측', prompt: '메탄올 CSTR로 60bar 250도 수율 계산해줘' },
    { label: 'PFR vs CSTR 비교', prompt: 'MEG PFR이랑 CSTR 비교해줘' },
    { label: '압력 민감도 스윕', prompt: '암모니아 압력 100, 150, 200 bar로 민감도 비교해줘' },
    { label: '생산 환경 추천', prompt: '초산에틸은 어떤 반응기 환경에서 생산하는게 좋아?' },
    { label: '실측 등록 + 지속 학습', prompt: '초산에틸 BR 75도 60분 실측 수율 52.8% 그룹 exp_A로 등록하고 재학습해줘' },
    { label: '논문 정확도 테스트 결과', prompt: '공개 논문 정확도 테스트 결과 보여줘' },
    { label: '공개 논문 데이터 학습', prompt: '공개 논문 데이터 불러와서 학습해줘' },
    { label: '지속 학습 현황', prompt: '지속 학습 상태랑 보정 모델 현황 알려줘' },
  ] as { label: string; prompt: string }[],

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
const fixed = (value: unknown, digits = 2) => finite(value) ? value.toLocaleString('en-US', { minimumFractionDigits: digits, maximumFractionDigits: digits }) : '—';
const scientific = (value: unknown, digits = 3) => finite(value) ? (value === 0 ? '0' : value.toExponential(digits)) : '—';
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
  };
  return `<svg class="icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${paths[name] || paths.info}</svg>`;
};

async function request(path: string, body?: unknown, method?: 'GET' | 'POST' | 'PATCH'): Promise<Json> {
  const controller = new AbortController();
  const timeout = window.setTimeout(() => controller.abort(), 70000);
  try {
    const httpMethod = method || (body === undefined ? 'GET' : 'POST');
    const response = await fetch(path, {
      method: httpMethod,
      headers: body === undefined ? {} : { 'Content-Type': 'application/json' },
      body: body === undefined ? undefined : JSON.stringify(body),
      signal: controller.signal,
    });
    let payload: Json;
    try { payload = await response.json(); } catch { throw new Error(`서버 응답을 읽지 못했습니다 (${response.status}).`); }
    if (!response.ok) {
      const detail = payload.detail || payload.message || `요청 실패 (${response.status})`;
      throw new Error(typeof detail === 'string' ? detail : JSON.stringify(detail));
    }
    return payload;
  } catch (error) {
    if (error instanceof DOMException && error.name === 'AbortError') throw new Error('서버 응답 시간이 초과됐습니다. 이전 계산 결과는 유지됩니다.');
    throw error;
  } finally { window.clearTimeout(timeout); }
}

const calculationBusy = () => state.busy || state.firstBusy || state.sweepBusy || state.launcherBusy || state.promptBusy || state.quickMeasBusy || state.computeBusy;

function shortSpecies(name: string) {
  return ({
    NC5H12: 'n-C5', NC6H14: 'n-C6', NC7H16: 'n-C7', NC8H18: 'n-C8',
    cC6H12: 'cyclo-C6', C6H5CH3: 'Toluene', C6H6: 'Benzene', C6H12: '1-Hexene',
    C2H6: 'Ethane', C3H8: 'Propane', CH4: 'Methane',
  } as Record<string, string>)[name] || name;
}

function reactorBadge(rt: string, isRec = false) {
  const code = (rt || 'PFR').toUpperCase();
  const label = ({ PFR: 'PFR', CSTR: 'CSTR', BR: 'BR', EQUILIBRIUM: '평형' } as Record<string, string>)[code] || code;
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

function inputSignature(params: Record<string, number | string>, composition: Record<string, number>) {
  return JSON.stringify({
    model: state.activeModelId,
    product: state.recommendation?.product.id,
    parameters: Object.fromEntries(Object.entries(params).sort(([a], [b]) => a.localeCompare(b))),
    composition: Object.fromEntries(Object.entries(composition).filter(([, value]) => value > 0).sort(([a], [b]) => a.localeCompare(b))),
  });
}

function resultIsStale() {
  if (!state.result) return false;
  return inputSignature(state.params, state.composition) !== JSON.stringify({
    model: state.result.model_id,
    product: state.result.product_id,
    parameters: Object.fromEntries(Object.entries(state.result.parameters || {}).sort(([a], [b]) => a.localeCompare(b))),
    composition: Object.fromEntries(Object.entries(state.result.composition || {}).filter(([, value]) => Number(value) > 0).sort(([a], [b]) => a.localeCompare(b))),
  });
}

function resultStatus() {
  return state.busy ? '선택한 최적 모델로 수치 적분/계산 중' : resultIsStale() ? '입력이 바뀌었습니다 · 아래는 이전 계산 결과' : state.result ? '계산 완료 · 질량·원소 수지 검증 · 공개 문헌 대조 · 라이브러리 저장됨' : '운전 조건 입력 후 계산';
}

function updateResultStatus() {
  const node = document.querySelector('#result-status');
  if (node) {
    node.classList.toggle('pending', !state.result || state.busy || resultIsStale());
    node.innerHTML = `<i></i>${escape(resultStatus())}`;
  }
}

function categoryLabel(category: string) {
  return ({
    detailed_kinetics: '상세 라디칼 속도론',
    catalytic_kinetics: '촉매 반응속도론',
    liquid_phase_kinetics: '액상 반응속도론',
    thermodynamic_equilibrium: '열역학 평형 모델',
  } as Record<string, string>)[category] || category;
}

function renderStepBar() {
  const s1 = state.view === 'launcher' ? 'active' : 'done';
  const s2 = state.view === 'environment' ? 'active' : state.view === 'workbench' ? 'done' : '';
  const s3 = state.view === 'workbench' ? 'active' : '';
  return `
    <div class="step-bar" aria-label="예측 진행 단계">
      <span class="step-pill ${s1}"><b>1</b>예측 물질 선택</span>
      <span class="step-arrow">→</span>
      <span class="step-pill ${s2}"><b>2</b>생산 환경 (PFR · CSTR · BR) 선택</span>
      <span class="step-arrow">→</span>
      <span class="step-pill ${s3}"><b>3</b>최적 모델 수율 예측 · 문헌 대조</span>
    </div>`;
}

function renderPromptConsole() {
  const ctxProd = state.view === 'workbench' ? state.recommendation?.product : state.envData?.product;
  return `
    <section class="prompt-console" id="prompt-console">
      <div class="prompt-console-head">
        <div>
          <h2>${icon('spark')} 자연어 프롬프트 명령 실행기</h2>
          <small>채팅하듯 자연어로 명령하면 예측·반응기 비교·민감도 스윕·실측 등록 및 지속 학습·공개 문헌 조회를 자동 실행합니다${ctxProd ? ` (현재 컨텍스트: ${escape(ctxProd.name_ko)})` : ''}.</small>
        </div>
        <span class="panel-tag">NATURAL-LANGUAGE AGENT</span>
      </div>
      <form id="prompt-command-form" class="prompt-form">
        <input id="prompt-command-input" type="text" value="${escape(state.promptInput)}" placeholder="예: 암모니아 200bar 450도에서 수율 예측해줘 / MEG PFR이랑 CSTR 비교해줘 / 초산에틸 BR 75도 실측 52.8% 그룹 exp1 등록하고 재학습해줘" aria-label="자연어 명령 프롬프트 입력" ${calculationBusy() ? 'disabled' : ''} />
        <button class="button primary" type="submit" ${calculationBusy() ? 'disabled' : ''}>${state.promptBusy ? '<span class="spin"></span>프롬프트 수행 중…' : icon('play') + '명령 실행'}</button>
      </form>
      <div class="prompt-examples">
        ${state.promptExamples.map(ex => `<button type="button" class="prompt-chip" data-prompt-example="${escape(ex.prompt)}" ${calculationBusy() ? 'disabled' : ''}>${escape(ex.label)}</button>`).join('')}
      </div>
      ${state.promptError ? `<div class="error" role="alert" style="margin-top:10px">${escape(state.promptError)}</div>` : ''}
      ${state.promptHistory.length ? `
        <div class="prompt-feed">
          ${state.promptHistory.map((item, idx) => {
            const cmpRows: Json[] = item.data?.comparisons || [];
            const sweepRows: Json[] = item.data?.results || [];
            const uiAct = item.ui_action;
            return `
              <div class="prompt-entry">
                <div class="prompt-user-line">› ${escape(item.prompt)}</div>
                <div class="prompt-reply">${escape(item.reply_ko)}</div>
                ${cmpRows.length ? `
                  <div class="table-wrap" style="margin-top:8px">
                    <table>
                      <thead><tr><th>반응기</th><th>모델</th><th>주 수율</th><th>질량수지 오차</th></tr></thead>
                      <tbody>
                        ${cmpRows.map(c => `<tr><td>${reactorBadge(c.reactor_type)}</td><td>${escape(c.model_name)}</td><td><strong>${fixed(c.primary_metric?.value, 2)} ${escape(c.primary_metric?.unit || '')}</strong></td><td>${scientific(c.mass_balance_error_pct, 2)}%</td></tr>`).join('')}
                      </tbody>
                    </table>
                  </div>` : ''}
                ${sweepRows.length ? `
                  <div class="table-wrap" style="margin-top:8px">
                    <table>
                      <thead><tr><th>${escape(item.data?.variable || '변수')}</th><th>${escape(sweepRows[0]?.primary_metric?.label || '수율')}</th><th>단위</th></tr></thead>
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
                      ${uiAct.type === 'open_environment' ? '2단계 생산 환경 화면으로 이동' : '이 조건으로 워크벤치 열기'}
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
  const quickChips = ['초산에틸', 'MEG', '메탄올', '프로필렌', '암모니아', '수소', '스티렌', '에틸렌', '1,3-부타디엔', 'BTX'];
  return `
    ${renderStepBar()}
    <section class="launcher-hero" id="substance-launcher">
      <span class="eyebrow">STEP 1 · MULTI-CHEMICAL PROCESS YIELD PLATFORM</span>
      <h1>어떤 화학 물질의 수율을 예측할까요?</h1>
      <p>예측하고 싶은 화학 물질을 자연어·물질명·화학식으로 입력하거나 아래에서 선택하세요. 먼저 해당 물질이 생산되는 <strong>최적 반응기 환경(PFR · CSTR · BR · 열역학 평형)을 추천 순위로 제시</strong>하고, 공개 문헌 벤치마크와 내부 데이터 라이브러리를 반영한 최적 모델을 불러옵니다.</p>
      <form id="launcher-form" class="launcher-search-form">
        <input id="product-query-input" type="text" value="${escape(state.queryInput)}" placeholder="예: 초산에틸, MEG, 암모니아, NH3, 메탄올, 수소, 스티렌, 프로필렌, 에틸렌..." aria-label="예측할 화학 물질 입력" ${calculationBusy() ? 'disabled' : ''} />
        <select id="launcher-preference" aria-label="선호 모델 환경" ${calculationBusy() ? 'disabled' : ''}>
          ${PREFERENCE_OPTIONS.map(opt => `<option value="${opt.value}" ${state.preference === opt.value ? 'selected' : ''}>${escape(opt.label)}</option>`).join('')}
        </select>
        <button class="button" type="submit" ${calculationBusy() ? 'disabled' : ''}>${state.launcherBusy ? '<span class="spin"></span>생산 환경 분석 중…' : icon('search') + '생산 환경 추천 보기'}</button>
      </form>
      <div class="quick-chips">
        <span>빠른 선택:</span>
        ${quickChips.map(label => `<button type="button" class="chip-btn" data-quick-query="${escape(label)}" ${calculationBusy() ? 'disabled' : ''}>${escape(label)}</button>`).join('')}
      </div>
    </section>
    ${state.launcherError ? `<div class="error" role="alert" style="margin-top:16px">${escape(state.launcherError)}</div>` : ''}
    ${renderPromptConsole()}
    <div class="product-grid-head">
      <div><h2>지원 화학 제품 · 상용 공정 카탈로그</h2><small>물질을 클릭하면 2단계에서 PFR·CSTR·BR 생산 환경 추천과 공개 문헌 데이터를 먼저 확인한 뒤 최적 모델을 불러옵니다.</small></div>
      <span class="panel-tag">${state.products.length} PRODUCTS · 24 MODELS · PFR / CSTR / BR</span>
    </div>
    <div class="product-grid" id="product-cards">
      ${state.products.map(p => `
        <button type="button" class="product-card" data-select-product="${escape(p.id)}" ${calculationBusy() ? 'disabled' : ''}>
          <div class="product-card-top">
            <span class="product-group">${escape(p.group)}</span>
            <span class="product-formula">${escape(p.formula)}</span>
          </div>
          <h3>${escape(p.name_ko)}<small>${escape(p.name_en)}</small></h3>
          <p>${escape(p.summary)}</p>
          <div class="reactor-pills">
            ${(p.reactor_types || [p.recommended_reactor]).map(rt => reactorBadge(rt, rt === p.recommended_reactor)).join('')}
          </div>
          <div class="product-card-meta">
            <span>1순위 추천 모델</span>
            <strong>${escape(p.recommended_model_name)}</strong>
          </div>
          <div class="product-card-foot">
            <span>공개 문헌 ${p.benchmark_count ?? 0}건 · 라이브러리 ${p.library_records}건</span>
            <span class="score-pill">${fixed(p.recommended_score, 1)}점</span>
          </div>
        </button>
      `).join('')}
    </div>
    <div class="cli-hint">
      <span><strong>터미널 대화형 CLI 실행기</strong>로도 1단계 물질 선택 → 2단계 생산 환경(PFR/CSTR/BR) 추천 선택 → 3단계 계산·문헌 대조·저장을 바로 실행할 수 있습니다.</span>
      <code>bash scripts/cli.sh</code>
    </div>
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
          <span class="eyebrow" style="color:#c7e28a">STEP 2 · PRODUCTION ENVIRONMENT SELECTION · ${escape(prod.formula)}</span>
          <h1>${escape(prod.name_ko)} 생산 환경(반응기 유형) 선택</h1>
          <p>${escape(env.recommendation_summary)}</p>
        </div>
        <div class="env-hero-actions">
          <button type="button" class="button primary-light" data-choose-env="${escape(recEnv.reactor_type)}" ${calculationBusy() ? 'disabled' : ''}>
            ${state.launcherBusy ? '<span class="spin"></span>최적 모델 불러오는 중…' : icon('play') + `추천 환경(${escape(recEnv.reactor_type)})으로 바로 시작`}
          </button>
          <button type="button" class="button ghost-light" id="back-to-launcher-btn" ${calculationBusy() ? 'disabled' : ''}>${icon('back')}다른 물질 선택</button>
        </div>
      </div>
    </section>
    ${state.launcherError ? `<div class="error" role="alert" style="margin-top:16px">${escape(state.launcherError)}</div>` : ''}
    <div class="product-grid-head">
      <div>
        <h2>지원 생산 환경 (${env.environments.length}개) · 추천 순위 우선 제시</h2>
        <small>각 반응기의 지배 방정식, 공정 장단점, 그리고 해당 환경에서 측정된 공개 문헌 벤치마크 데이터를 확인하고 환경을 선택하세요.</small>
      </div>
      <span class="panel-tag">PUBLIC BENCHMARKS: ${env.total_benchmarks}건</span>
    </div>
    <div class="env-grid" id="environment-cards">
      ${env.environments.map(item => `
        <article class="env-card ${item.is_recommended ? 'recommended' : ''}">
          <div class="env-card-top">
            <div>${reactorBadge(item.reactor_type, item.is_recommended)}</div>
            ${item.is_recommended
              ? '<span class="env-rec-badge">★ 1순위 추천 생산 환경</span>'
              : `<span class="score-pill" style="background:#eef3e7;color:#2b513b">적합도 ${fixed(item.best_score, 1)}점</span>`}
          </div>
          <h3>${escape(item.name_ko)}<small>${escape(item.name_en)}</small></h3>
          <div class="env-equation">${escape(item.equation_form)}</div>
          <p class="env-rationale"><strong>선정 근거 · 적용 공정:</strong> ${escape(item.why_choose)}</p>
          ${item.tradeoffs ? `<div class="env-tradeoff"><strong>공정 트레이드오프:</strong> ${escape(item.tradeoffs)}</div>` : ''}
          <div class="env-rationale" style="font-size:11px;color:#5a6d5c"><strong>대표 공정:</strong> ${escape(item.typical_processes)}</div>
          <div class="env-bench-box">
            <span class="env-bench-title">이 환경의 공개 문헌 벤치마크 (${item.benchmark_count}건)</span>
            ${item.public_benchmarks.length ? item.public_benchmarks.map(b => `
              <div class="env-bench-item">
                <strong>${escape(b.title)} · ${escape(b.observed_label)} ${fixed(b.observed_value, 1)} ${escape(b.unit)}${b.observed_range.length === 2 ? ` (범위 ${b.observed_range[0]}~${b.observed_range[1]})` : ''}</strong>
                <span>${escape(b.environment_summary)}</span>
                <small>출처: ${escape(b.citation)}</small>
              </div>
            `).join('') : '<div class="env-bench-item"><small>이 반응기 유형에 직접 매칭된 공개 벤치마크가 없어 예측 시 동일 물질의 대표 문헌과 반응기 차이를 함께 안내합니다.</small></div>'}
          </div>
          <div class="env-card-footer">
            <div class="env-model-info">
              <span>자동 연동 모델 · 적합도 ${fixed(item.best_score, 1)}점</span>
              <strong>${escape(item.best_model_name)}</strong>
            </div>
            <button type="button" class="button ${item.is_recommended ? 'primary' : ''}" data-choose-env="${escape(item.reactor_type)}" ${calculationBusy() ? 'disabled' : ''}>
              ${icon('play')}이 환경으로 모델 열기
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
            <h2>${escape(activeCandidate.name)}</h2>
            <span class="score-pill">적합도 ${fixed(activeCandidate.score, 1)} / 100</span>
          </div>
          <p class="note" style="margin-top:6px">${escape(rec.selection_summary)} · <strong>${escape(activeCandidate.solver_summary)}</strong></p>
        </div>
        <div class="pref-bar">
          <button type="button" class="button" id="change-environment-btn" ${calculationBusy() ? 'disabled' : ''}>${icon('sliders')}생산 환경 변경 (${(rec.available_reactors || []).join('/')})</button>
          <button type="button" class="button" id="change-substance-btn" ${calculationBusy() ? 'disabled' : ''}>${icon('back')}다른 물질 선택</button>
        </div>
      </div>
      <div class="score-breakdown">
        <span class="score-chip">물질 적합도<b>${fixed(bd.product_specificity, 1)}</b></span>
        <span class="score-chip">물리·속도론 충실도<b>${fixed(bd.physics_fidelity, 1)}</b></span>
        <span class="score-chip">생산 환경 적합<b>${fixed(bd.environment_fit, 1)}</b></span>
        <span class="score-chip">공개 문헌 근거<b>${fixed(bd.public_benchmark_evidence, 1)}</b></span>
        <span class="score-chip">라이브러리 이력<b>${fixed(bd.library_evidence, 1)}</b></span>
        <span class="score-chip">유형<b>${escape(categoryLabel(activeCandidate.category))}</b></span>
      </div>
      <ul class="selector-reasons">
        ${activeCandidate.reasons.map(r => `<li>${escape(r)}</li>`).join('')}
      </ul>
      ${rec.candidates.length > 1 ? `
        <div class="candidate-tabs">
          ${rec.candidates.map(c => `
            <button type="button" class="candidate-tab ${c.model_id === state.activeModelId ? 'active' : ''}" data-switch-model="${escape(c.model_id)}" ${calculationBusy() ? 'disabled' : ''}>
              <div class="candidate-tab-top">
                <span>${escape(c.short_name)}</span>
                <span>${c.model_id === rec.recommended.model_id ? '<span class="candidate-badge">추천</span> ' : ''}${fixed(c.score, 1)}점</span>
              </div>
              <small>${escape(c.solver_summary)}</small>
              <small>공개 문헌 ${c.benchmark_stats?.exact_model_count ?? 0}건 · 라이브러리: 계산 ${c.library_stats.simulation_count}건 · 실측 ${c.library_stats.measured_count}건</small>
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
          <label class="field-label" for="${field.key}">${escape(field.label)}</label>
          <select id="${field.key}" data-param="${field.key}" ${calculationBusy() ? 'disabled' : ''}>
            ${field.options.map(opt => `<option value="${escape(opt.value)}" ${state.params[field.key] === opt.value ? 'selected' : ''}>${escape(opt.label)}</option>`).join('')}
          </select>
        </div>`;
    }
    const range = schema.bounds[field.key];
    const disabled = calculationBusy()
      || (isNaphtha && field.key === 'residence_time_s' && state.params.reactor_basis === 'fixed_geometry')
      || (isNaphtha && field.key === 'coil_length_m' && state.params.reactor_basis !== 'fixed_geometry');
    return `
      <div class="field">
        <label class="field-label" for="${field.key}">${escape(field.label)}<small>${escape(field.unit)}</small></label>
        <input id="${field.key}" name="${field.key}" data-param="${field.key}" type="number" value="${escape(state.params[field.key])}" step="any" ${range ? `min="${range.min}" max="${range.max}"` : ''} ${disabled ? 'disabled' : ''} required />
      </div>`;
  }).join('');

  let compHtml = '';
  if (schema.supports_composition && schema.feed_components.length) {
    const total = Object.values(state.composition).reduce((sum, val) => sum + Number(val || 0), 0);
    compHtml = `
      <div class="form-divider"></div>
      <div class="form-label"><span>원료 조성</span><span>건조 질량 %</span></div>
      <div class="composition-grid">
        ${schema.feed_components.map(c => `
          <label class="composition-field" title="${escape(c.label)}">
            <span>${escape(shortSpecies(c.id))}</span>
            <input data-species="${escape(c.id)}" aria-label="${escape(c.label)} 질량 백분율" type="number" min="0" max="100" step="any" value="${escape(state.composition[c.id] ?? 0)}" ${calculationBusy() ? 'disabled' : ''} required />
          </label>
        `).join('')}
      </div>
      <div id="composition-total" class="composition-total ${Math.abs(total - 100) > 1e-6 ? 'invalid' : ''}">
        <span>합계 · 자동 정규화 없음</span><strong>${fixed(total, 1)}%</strong>
      </div>`;
  }

  return `
    <section class="panel" id="conditions">
      <div class="panel-head"><div><h2>운전 조건 입력</h2><small>${escape(schema.short_name)}</small></div><span class="panel-tag">${escape(schema.reactor_type || 'INPUT')}</span></div>
      <form id="conditions-form" class="conditions">
        <div class="conditions-fields">${fieldHtml}</div>
        ${compHtml}
        <button class="button primary submit" type="submit" ${calculationBusy() ? 'disabled' : ''}>
          ${state.busy ? '<span class="spin"></span>모델 계산 · 문헌 대조 · 저장 중…' : icon('play') + '수율 예측 실행'}
        </button>
        <p class="form-note">${escape(schema.solver_summary)}</p>
      </form>
    </section>`;
}

function renderDynamicKpis() {
  const kpis: Json[] = state.result?.kpis || [];
  if (!kpis.length) {
    return `<div class="kpis">${[1, 2, 3, 4].map(() => `<div class="kpi"><span class="kpi-title">계산 대기</span><div class="kpi-value">—</div><div class="kpi-sub">조건을 입력하고 실행하세요</div></div>`).join('')}</div>`;
  }
  return `<div class="kpis">${kpis.map(item => {
    const base = item.key && state.baseline?.metrics?.[item.key];
    const diff = finite(item.value) && finite(base) ? item.value - base : null;
    return `
      <div class="kpi">
        <span class="kpi-title">${escape(item.title)}</span>
        <div class="kpi-value">${fixed(item.value)}<small>${escape(item.unit || '')}</small></div>
        <div class="kpi-sub">${diff !== null ? `<span class="delta ${diff < 0 ? 'negative' : ''}">기준 대비 ${diff > 0 ? '+' : ''}${fixed(diff)}</span>` : escape(item.sub || '')}</div>
      </div>`;
  }).join('')}</div>`;
}

function renderProductBars() {
  const products: Json[] = state.result?.products || [];
  if (!products.length) return '<div class="empty-chart">수율 예측을 실행하면 출구 생성물 분포가 표시됩니다.</div>';
  const rows = products.filter(row => finite(row.yield_pct)).slice(0, 7);
  const maximum = Math.max(1, ...rows.map(row => row.yield_pct));
  return rows.map(row => `
    <div class="bar-row">
      <div class="bar-label">
        <span>${escape(row.label || row.species)}</span>
        <b>${fixed(row.yield_pct)} <small>wt%</small>${finite(row.mole_fraction_pct) ? ` · ${fixed(row.mole_fraction_pct, 1)} mol%` : ''}</b>
      </div>
      <div class="bar-track"><div class="bar-fill" style="width:${Math.max(0, row.yield_pct) / maximum * 100}%"></div></div>
    </div>
  `).join('') + `<p class="chart-caption">${escape(state.result?.primary_metric?.basis || '공급 원료 질량 기준 수율')}</p>`;
}

function renderChartProfile() {
  const chart = state.result?.chart_profile;
  const points: Json[] = chart?.points || [];
  const series: Json[] = chart?.series || [];
  if (points.length < 2 || !series.length) return '<div class="empty-chart">계산 후 반응기·시간·온도 프로파일이 표시됩니다.</div>';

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
  const horizontal = [0, 0.25, 0.5, 0.75, 1].map(f => `<line x1="${left}" y1="${py(yMax * f)}" x2="${width - right}" y2="${py(yMax * f)}" stroke="#e9eee1" stroke-dasharray="3 4"/><text x="${left - 8}" y="${py(yMax * f) + 3}" text-anchor="end">${fixed(yMax * f, 0)}</text>`).join('');
  const vertical = [0, 0.25, 0.5, 0.75, 1].map(f => {
    const xv = xMin + xSpan * f;
    return `<text x="${px(xv)}" y="${height - 16}" text-anchor="middle">${fixed(xv, xSpan < 5 ? 2 : 0)}</text>`;
  }).join('');
  const polylines = series.map((s, idx) => {
    const pts = points.filter(pt => finite(Number(pt.x)) && finite(Number(pt[s.key]))).map(pt => `${px(Number(pt.x)).toFixed(2)},${py(Number(pt[s.key])).toFixed(2)}`).join(' ');
    return `<polyline data-series="${escape(s.key)}" points="${pts}" fill="none" stroke="${escape(s.color || (idx === 0 ? '#214e38' : idx === 1 ? '#a9bc74' : '#c9964a'))}" stroke-width="2.4" stroke-linejoin="round"/>`;
  }).join('');

  return `
    <svg class="chart-svg" viewBox="0 0 ${width} ${height}" role="img" aria-label="${escape(chart.title || '프로파일 차트')}">
      <text x="${left}" y="9">${escape(chart.y_label || '%')}</text>
      ${horizontal}${vertical}${polylines}
      <text x="${width - right}" y="${height - 1}" text-anchor="end">${escape(chart.x_label || '')}</text>
    </svg>
    <div class="chart-legend">${series.map(s => `<span><i style="background:${escape(s.color || '#214e38')}"></i>${escape(s.label)}</span>`).join('')}</div>
  `;
}

function renderBenchmarkComparison() {
  const bc = state.result?.benchmark_comparison;
  if (!bc) return '';
  const nearest = bc.nearest;
  const rows: Json[] = bc.comparisons || [];
  return `
    <section class="panel" id="public-benchmarks">
      <div class="panel-head">
        <div><h2>공개 문헌 벤치마크 대조 · 운전 환경 일치도</h2><small>PUBLIC LITERATURE BENCHMARK DIAGNOSTICS</small></div>
        <span class="panel-tag">${bc.available ? `${bc.count} REFERENCES` : 'NO DATA'}</span>
      </div>
      <div class="section-body">
        <div class="bench-guidance">${escape(bc.guidance)}</div>
        ${nearest ? `
          <div class="bench-summary-grid">
            <div class="bench-stat">
              <span>최인접 문헌 환경 일치도</span>
              <strong>${fixed(nearest.environment_match_pct, 1)}%</strong>
              <small>${escape(nearest.reactor_type)} · ${nearest.same_reactor ? '동일 반응기' : '다른 반응기 참고'}</small>
            </div>
            <div class="bench-stat">
              <span>현재 모델 예측값</span>
              <strong>${fixed(nearest.predicted_value, 2)} <small>${escape(nearest.unit)}</small></strong>
              <small>${escape(nearest.observed_label)}</small>
            </div>
            <div class="bench-stat">
              <span>문헌 기준값 (보고 범위)</span>
              <strong>${fixed(nearest.observed_value, 2)} <small>${escape(nearest.unit)}</small></strong>
              <small>${nearest.observed_range ? `${nearest.observed_range[0]} ~ ${nearest.observed_range[1]} ${escape(nearest.unit)}` : ''}</small>
            </div>
            <div class="bench-stat">
              <span>문헌 범위 대조 판정</span>
              <strong>${nearest.within_observed_range === true ? '<span class="bench-badge ok">문헌 범위 내</span>' : nearest.within_observed_range === false ? '<span class="bench-badge warn">범위 외 편차</span>' : '<span class="bench-badge neutral">참고 비교</span>'}</strong>
              <small>${finite(nearest.delta_from_benchmark) ? `기준 대비 ${nearest.delta_from_benchmark > 0 ? '+' : ''}${fixed(nearest.delta_from_benchmark, 2)} ${escape(nearest.unit)}` : ''}</small>
            </div>
          </div>
          <div class="table-wrap" style="margin-top:12px">
            <table>
              <thead>
                <tr><th>반응기</th><th>문헌 / 운전 환경</th><th>환경 일치도</th><th>예측값</th><th>문헌 보고 범위</th><th>출처</th></tr>
              </thead>
              <tbody>
                ${rows.map(r => `
                  <tr>
                    <td>${reactorBadge(r.reactor_type, r.same_reactor)}</td>
                    <td>
                      <strong>${escape(r.title)}</strong>
                      <div style="font-size:10px;color:#687a68;margin-top:2px">${escape(r.environment_summary)}</div>
                    </td>
                    <td><strong>${fixed(r.environment_match_pct, 0)}%</strong></td>
                    <td><strong>${fixed(r.predicted_value, 2)}</strong> <small>${escape(r.unit)}</small></td>
                    <td>${fixed(r.observed_value, 1)} (${r.observed_range?.[0]}~${r.observed_range?.[1]} ${escape(r.unit)})</td>
                    <td>
                      <div style="font-size:10px;color:#4a5e4c">${escape(r.citation)}</div>
                      ${r.doi_or_url ? `<a class="bench-link" href="${escape(r.doi_or_url)}" target="_blank" rel="noopener noreferrer">문헌 링크</a>` : ''}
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

function renderResults() {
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
        <span>${state.lastCalculated ? `${escape(state.lastCalculated)} · ${fixed(solver.runtime_s, 3)} s` : 'REAL KINETICS & THERMODYNAMICS'}</span>
      </div>
      ${renderDynamicKpis()}
      <div class="charts">
        <section class="panel"><div class="panel-head"><div><h2>출구 생성물 분포</h2><small>PRODUCT DISTRIBUTION</small></div><span class="panel-tag">wt% / mol%</span></div><div class="chart-body">${renderProductBars()}</div></section>
        <section class="panel"><div class="panel-head"><div><h2>${escape(state.result?.chart_profile?.title || '반응 프로파일')}</h2><small>CALCULATED PROFILE</small></div><span class="panel-tag">${escape(rt)}</span></div><div class="chart-body">${renderChartProfile()}</div></section>
      </div>
      <div class="balances">
        <div class="balance"><span>전체 유입 질량유량</span><strong>${fixed(inMass, 1)}<small>kg/h</small></strong></div>
        <div class="balance"><span>전체 출구 질량유량</span><strong>${fixed(outMass, 1)}<small>kg/h</small></strong></div>
        <div class="balance"><span>질량수지 오차</span><strong>${scientific(balance.mass_balance_error_pct, 2)}<small>%</small></strong></div>
        <div class="balance"><span>내부 라이브러리 저장</span><strong>${state.result?.library_record_id ? '자동 보존됨' : '대기'}<small>${state.result?.library_record_id ? state.result.library_record_id.slice(0, 14) : ''}</small></strong></div>
      </div>
      ${renderBenchmarkComparison()}
      <section class="panel">
        <div class="panel-head"><div><h2>적용 반응식 · 문헌 근거 · 계산 한계</h2><small>MODEL PROVENANCE & ASSUMPTIONS</small></div>${icon('info')}</div>
        <div class="section-body">
          <div class="equation">${escape(state.result?.equations || schema?.equation_summary || '')}<br/><span style="opacity:.85">출처: ${escape(state.result?.reference || schema?.reference || '')}</span></div>
          <ul class="warning-list" style="margin-top:12px">
            ${(state.result?.limitations || schema?.limitations || []).map((msg: string) => `<li>${escape(msg)}</li>`).join('')}
            ${(state.result?.warnings || []).map((msg: string) => `<li>${escape(msg)}</li>`).join('')}
          </ul>
        </div>
      </section>
    </div>`;
}

function renderLearnedEstimate() {
  if (!state.result) return '';
  const estimate = state.result?.learned_estimate;
  const prod = state.recommendation?.product;

  // Legacy Naphtha residual model card (preserves strict separation)
  if (state.activeModelId === 'naphtha_steam_cracking_pfr') {
    if (estimate?.status !== 'applied') {
      return `<p class="note" id="learned-estimate-status">현재 표시 수율은 원본 PFR 계산입니다. 나프타 실측 학습 모델이 없거나 현재 조건에 적용되지 않습니다. 아래 라이브러리에서 실측자료와 학습 상태를 확인할 수 있습니다.</p>`;
    }
    const learned = estimate.estimated_yields;
    return `<section class="panel section" id="learned-estimate"><div class="panel-head"><div><h2>실측 학습 보정 수율 (나프타)</h2><small>MEASURED RESIDUAL ESTIMATE · 별도 결과</small></div><span class="panel-tag">${escape(estimate.model_id)}</span></div><div class="section-body"><div class="first-order-grid"><div class="first-order-value"><span>에틸렌 보정 추정 · wt%</span><strong>${fixed(learned.ethylene_yield_pct)}</strong></div><div class="first-order-value"><span>프로필렌 보정 추정 · wt%</span><strong>${fixed(learned.propylene_yield_pct)}</strong></div></div><p class="note">위 PFR 수율·성분 프로파일·질량수지는 원본 계산입니다.</p></div></section>`;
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
          <h2>지속 자체 학습 · 실측 보정 추정 (기존 + 신규 데이터)</h2>
          <small>CONTINUAL RESIDUAL SELF-LEARNING · LOGO-CV VERIFIED</small>
        </div>
        <span class="panel-tag">${estimate?.status === 'applied' ? `ACTIVE v${escape(estimate.version)}` : currentActive ? `v${escape(currentActive.version)} (도메인 외)` : 'COLLECTING DATA'}</span>
      </div>
      <div class="section-body">
        ${estimate?.status === 'applied' ? `
          <div class="continual-grid">
            <div class="bench-stat"><span>원본 물리 예측값</span><strong>${fixed(estimate.physics_value, 2)} <small>${escape(estimate.unit)}</small></strong><small>1차 원리 반응기 계산</small></div>
            <div class="bench-stat"><span>지속 학습 보정 추정 (v${escape(estimate.version)})</span><strong>${fixed(estimate.calibrated_value, 2)} <small>${escape(estimate.unit)}</small></strong><small>잔차 보정 ${estimate.residual_correction >= 0 ? '+' : ''}${fixed(estimate.residual_correction, 2)}</small></div>
            <div class="bench-stat"><span>독립 실험군 교차검증 MAE</span><strong>${fixed(estimate.validation?.candidate_mae, 3)} <small>${escape(estimate.unit)}</small></strong><small>원본 ${fixed(estimate.validation?.baseline_mae, 3)} 대비 ${fixed(estimate.validation?.relative_improvement_pct, 1)}% 개선</small></div>
            <div class="bench-stat"><span>누적 학습 데이터</span><strong>${escape(estimate.counts?.distinct_conditions ?? '—')}건</strong><small>독립 실험군 ${escape(estimate.counts?.independent_groups ?? '—')}개</small></div>
          </div>` : `
          <p class="note" style="margin-top:0">
            ${estimate?.status === 'out_of_domain'
              ? `승인된 지속 학습 모델 v${escape(estimate.version)}이 있으나, 현재 운전 조건이 학습 데이터 범위를 벗어나 원본 물리 모델을 그대로 표시합니다.`
              : currentReport?.message
                ? escape(currentReport.message)
                : '새 실측 데이터가 들어오면 기존 누적 데이터와 함께 독립 실험군 교차검증(LOGO-CV)으로 자동 재학습하며, 물리 기준 대비 오차가 5% 이상 개선될 때만 새 보정 버전(v1→v2→…)으로 승격됩니다 (최소 조건 6건 · 독립 실험군 3개).'}
          </p>`}
        <form id="quick-measurement-form" class="quick-meas-form">
          <div class="field">
            <label class="field-label" for="quick-meas-yield">현재 조건 실측 수율 (${escape(pm.unit || 'wt%')})</label>
            <input id="quick-meas-yield" type="number" step="any" min="0" max="100" value="${escape(state.quickMeasYield)}" placeholder="예: ${fixed(pm.value, 1)}" ${calculationBusy() ? 'disabled' : ''} required />
          </div>
          <div class="field">
            <label class="field-label" for="quick-meas-group">독립 실험군 · 캠페인 ID</label>
            <input id="quick-meas-group" type="text" value="${escape(state.quickMeasGroup)}" placeholder="예: campaign_A" ${calculationBusy() ? 'disabled' : ''} required />
          </div>
          <div class="field">
            <label class="field-label" for="quick-meas-source">데이터 출처</label>
            <input id="quick-meas-source" type="text" value="${escape(state.quickMeasSource)}" placeholder="예: pilot_run_2026" ${calculationBusy() ? 'disabled' : ''} required />
          </div>
          <div style="display:flex;gap:8px;flex-wrap:wrap">
            <button class="button primary" type="submit" ${calculationBusy() ? 'disabled' : ''}>${state.quickMeasBusy ? '<span class="spin"></span>등록·재학습 중…' : '실측 등록 · 지속 학습'}</button>
            <button class="button" type="button" id="manual-continual-train-btn" ${calculationBusy() ? 'disabled' : ''}>전체 재학습</button>
            <button class="button" type="button" id="import-literature-train-btn" ${calculationBusy() ? 'disabled' : ''}>검증된 공개 논문 데이터 불러와 지속 학습</button>
          </div>
        </form>
        ${state.quickMeasNotice ? `<p class="library-notice" role="status" style="margin-top:10px">${escape(state.quickMeasNotice)}</p>` : ''}
        ${state.quickMeasError ? `<p class="error" role="alert" style="margin-top:10px">${escape(state.quickMeasError)}</p>` : ''}
        ${activeModels.length ? `
          <div class="table-wrap" style="margin-top:12px">
            <table>
              <thead><tr><th>물질 · 모델</th><th>활성 버전</th><th>누적 조건 / 실험군</th><th>원본 MAE → 보정 MAE</th><th>개선율</th></tr></thead>
              <tbody>
                ${activeModels.map(m => `<tr><td><strong>${escape(m.product_id)}</strong> · ${escape(m.model_id)}</td><td><span class="bench-badge ok">v${escape(m.version)}</span></td><td>${escape(m.counts?.distinct_conditions)}건 / ${escape(m.counts?.independent_groups)}군</td><td>${fixed(m.validation?.baseline_mae, 3)} → <strong>${fixed(m.validation?.candidate_mae, 3)}</strong> ${escape(m.target_unit)}</td><td>+${fixed(m.validation?.relative_improvement_pct, 1)}%</td></tr>`).join('')}
              </tbody>
            </table>
          </div>` : ''}
        ${state.literatureReport?.evaluations?.length ? `
          <div style="margin-top:16px;padding-top:14px;border-top:1px solid #e6ece0">
            <div style="display:flex;justify-content:space-between;align-items:baseline;gap:8px;flex-wrap:wrap;margin-bottom:8px">
              <strong style="font-size:12px;color:#14392e">검증된 공개 학술논문 실측 데이터 · 독립 논문 교차검증(LOGO-CV) 정확도 테스트</strong>
              <small style="font-size:11px;color:#5f7061">총 ${escape(state.literatureReport.summary?.total_experimental_rows)}건 · ${escape(state.literatureReport.summary?.unique_literature_sources)}편 문헌 · 승인 ${escape(state.literatureReport.summary?.promoted_model_pairs)}개 / 물리기준 유지 ${escape(state.literatureReport.summary?.kept_physics_baseline_pairs)}개</small>
            </div>
            <div class="table-wrap">
              <table>
                <thead><tr><th>물질 · 모델</th><th>조건 / 논문군</th><th>원본 물리 MAE</th><th>보정 LOGO-CV MAE</th><th>개선율</th><th>검증 판정</th></tr></thead>
                <tbody>
                  ${(state.literatureReport.evaluations as Json[]).map(ev => `
                    <tr>
                      <td><strong>${escape(ev.product_name_ko)}</strong> · ${escape(ev.model_short_name)}</td>
                      <td>${escape(ev.distinct_conditions)}건 / ${escape(ev.independent_groups)}군</td>
                      <td>${fixed(ev.baseline_mae, 2)} ${escape(ev.unit)}</td>
                      <td><strong>${finite(ev.calibrated_logo_cv_mae) ? fixed(ev.calibrated_logo_cv_mae, 2) : '—'}</strong> ${escape(ev.unit)}</td>
                      <td>${finite(ev.relative_improvement_pct) ? `${ev.relative_improvement_pct >= 0 ? '+' : ''}${fixed(ev.relative_improvement_pct, 1)}%` : '—'}</td>
                      <td><span class="bench-badge ${ev.promoted ? 'ok' : ''}">${ev.promoted ? '승인 (보정 적용)' : '물리기준 유지'}</span></td>
                    </tr>`).join('')}
                </tbody>
              </table>
            </div>
          </div>` : ''}
      </div>
    </section>`;
}

function renderSweepSection() {
  const schema = state.activeSchema;
  if (!schema) return '';
  const numericFields = schema.parameter_fields.filter(f => f.type === 'number' && schema.bounds[f.key]);
  const rows: Json[] = state.sweep?.results || [];
  const activeField = numericFields.find(f => f.key === (state.sweep?.variable || state.sweepVariable));

  return `
    <section class="panel section" id="sensitivity">
      <div class="panel-head"><div><h2>운전 변수 민감도 비교</h2><small>ONE VARIABLE AT A TIME · 자동 라이브러리 저장</small></div><span class="panel-tag">SENSITIVITY</span></div>
      <div class="section-body">
        <form id="sweep-form" class="inline-form">
          <div class="field">
            <label class="field-label" for="sweep-variable">비교할 변수</label>
            <select id="sweep-variable" ${calculationBusy() ? 'disabled' : ''}>
              ${numericFields.map(f => `<option value="${escape(f.key)}" ${state.sweepVariable === f.key ? 'selected' : ''}>${escape(f.label)}${f.unit ? ` (${escape(f.unit)})` : ''}</option>`).join('')}
            </select>
          </div>
          <div class="field">
            <label class="field-label" for="sweep-values">비교값 · 쉼표로 구분 (2~7개)</label>
            <input id="sweep-values" value="${escape(state.sweepValues)}" ${calculationBusy() ? 'disabled' : ''} required />
          </div>
          <button class="button primary" type="submit" ${calculationBusy() ? 'disabled' : ''}>${state.sweepBusy ? '<span class="spin"></span>조건별 계산 중…' : '민감도 비교 실행'}</button>
        </form>
        <p class="note">나머지 입력 조건을 고정하고 선택한 변수만 바꾸며 수율 변화를 비교합니다. 완료된 모든 계산점은 내부 라이브러리에 자동 저장됩니다.</p>
        ${state.sweepError ? `<p class="error" role="alert">${escape(state.sweepError)}</p>` : ''}
        ${rows.length ? `
          <div class="table-wrap">
            <table>
              <thead><tr><th>${escape(activeField ? `${activeField.label} (${activeField.unit})` : state.sweepVariable)}</th><th>${escape(rows.find(r => r.primary_metric)?.primary_metric?.label || '목표 수율')}</th><th>단위</th><th>상태</th></tr></thead>
              <tbody>
                ${rows.map(row => `<tr><td>${fixed(row.value, 3)}</td><td><strong>${fixed(row.primary_metric?.value, 2)}</strong></td><td>${escape(row.primary_metric?.unit || 'wt%')}</td><td>${escape(row.message || (row.status === 'completed' ? '완료 · 저장됨' : row.status))}</td></tr>`).join('')}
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
  const fields = [['temperature_c', '반응 온도', '°C'], ['volume_m3', '반응기 부피', 'm³'], ['volumetric_flow_m3_s', '일정 부피유량', 'm³/s']].map(([key, label, unit]) => {
    const range = state.firstCatalog?.bounds?.[key];
    return `<div class="field"><label class="field-label" for="fo-${key}">${label}<small>${unit}</small></label><input id="fo-${key}" data-first-param="${key}" type="number" value="${escape(state.firstParams[key])}" step="any" ${range ? `min="${range.min}" max="${range.max}"` : ''} ${calculationBusy() || !state.firstCatalog ? 'disabled' : ''} required /></div>`;
  }).join('');

  const report = state.report;
  const completed = report?.status === 'completed_out_of_domain_diagnostic';
  const rows: Json[] = completed ? (report.results || []).filter((row: Json) => row.mechanism_variant === 'original' && row.used_for_reactive_error_summary) : [];

  return `
    <section class="panel section" id="first-order"><div class="panel-head"><div><h2>일차 반응 해석해로 계산 검산</h2><small>ISOLATED ANALYTICAL VERIFICATION</small></div><span class="panel-tag">${result ? (result.passed ? 'PASSED' : 'CHECK') : 'VERIFICATION'}</span></div><div class="section-body"><p class="note" style="margin-top:0">문헌의 단일 정반응만 분리해 온도와 부피유량을 일정하게 두고 수치적분 오차를 검산합니다.</p><form id="first-order-form" class="inline-form" style="margin-top:15px">${fields}<button class="button" type="submit" ${calculationBusy() || !state.firstCatalog ? 'disabled' : ''}>${state.firstBusy ? '<span class="spin"></span>검산 중…' : icon('check') + '해석해 대조'}</button></form>${state.firstError ? `<p class="error" role="alert" style="margin-top:15px">${escape(state.firstError)}</p>` : ''}<div class="equation">k(T) = A · Tᵇ · exp(−Eₐ / RT)　 &nbsp; τ = V / Q　 &nbsp; X = 1 − exp(−kτ)${reaction ? `<br/>${escape(reaction)}` : ''}</div>${result ? `<div class="first-order-grid"><div class="first-order-value"><span>속도상수 k(T) · s⁻¹</span><strong>${scientific(rate, 5)}</strong></div><div class="first-order-value"><span>수치적분 전환율 · %</span><strong>${fixed(numerical, 8)}</strong></div><div class="first-order-value"><span>해석해 전환율 · %</span><strong>${fixed(analytic, 8)}</strong></div><div class="first-order-value"><span>절대 차이 · %p</span><strong>${scientific(error, 3)}</strong></div></div>` : ''}</div></section>
    <section class="panel section" id="experimental"><div class="panel-head"><div><h2>공개 실험과 예측값 비교</h2><small>MEASURED DATA · DOMAIN CHECK</small></div><span class="panel-tag">${completed ? 'REVIEWED' : 'PENDING'}</span></div><div class="section-body"><p class="note" style="margin-top:0"><strong>톨루엔 / Ar 열분해 (Yuan et al., 2015) · 실제 나프타/스팀과 다른 조건</strong></p>${completed ? `<div class="table-wrap"><table><thead><tr><th>최고 온도</th><th>성분</th><th>관측 몰분율</th><th>원본 예측 몰분율</th><th>절대 오차</th></tr></thead><tbody>${rows.map(row => `<tr><td>${row.temperature_k} K</td><td>${escape(row.species)}</td><td>${scientific(row.mole_fraction)}</td><td>${scientific(row.predicted_mole_fraction)}</td><td>${scientific(row.absolute_error_mole_fraction)}</td></tr>`).join('')}</tbody></table></div>` : `<p class="notice">${escape(state.reportError || '실험 비교 보고서를 불러오는 중입니다.')}</p>`}</div></section>
  `;
}

function renderComputePill() {
  const st = state.computeStatus;
  if (!st) return '<a class="compute-pill" href="#compute-settings" id="topbar-compute-pill"><span class="compute-pill-dot"></span>연산장치 확인 중…</a>';
  const hw = st.hardware || {};
  const cls = st.using_gpu ? 'gpu-active' : (hw.gpu_detected ? 'gpu-warn' : '');
  const shortLabel = st.using_gpu
    ? `GPU 활성 · ${hw.primary_gpu?.name || st.active_device}`
    : hw.gpu_detected
      ? `GPU 감지됨 (${hw.primary_gpu?.name || 'GPU'}) · 런타임 확인`
      : `CPU 모드 (${hw.cpu?.logical_cores ?? '?'}스레드)`;
  return `<a class="compute-pill ${cls}" href="#compute-settings" id="topbar-compute-pill" title="${escape(st.status_note || '')}"><span class="compute-pill-dot"></span>${escape(shortLabel)}</a>`;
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
          <h2>${icon('cpu')} 연산장치 (GPU · CPU) 자동 감지 및 가속 설정</h2>
          <small>NVIDIA CUDA (RTX 5070 등) · APPLE MPS · CPU HYBRID COMPUTE</small>
        </div>
        <span class="panel-tag">${st?.using_gpu ? 'GPU ACTIVE' : hw.gpu_detected ? 'GPU DETECTED' : 'CPU MODE'}</span>
      </div>
      <div class="section-body">
        <div class="compute-controls-bar">
          <div>
            <strong style="font-size:13px;color:#143b2e">${escape(st?.active_label || '연산장치 상태를 불러오는 중입니다…')}</strong>
            <div style="font-size:11px;color:#586d5c;margin-top:3px">${escape(st?.status_note || '')}</div>
          </div>
          <div class="compute-btn-group">
            <button type="button" class="button ${gpuEnabled ? 'gpu-on' : ''}" id="toggle-gpu-btn" ${calculationBusy() ? 'disabled' : ''}>
              ${gpuEnabled ? '⚡ GPU 가속 활용: ON (클릭 시 CPU 전용)' : 'GPU 가속 활용: OFF (클릭 시 자동 활성화)'}
            </button>
            <button type="button" class="button" id="detect-compute-btn" ${calculationBusy() ? 'disabled' : ''}>
              ${state.computeBusy ? '<span class="spin"></span>감지 중…' : '연산장치 다시 감지'}
            </button>
            <button type="button" class="button" id="run-compute-bench-btn" ${calculationBusy() ? 'disabled' : ''}>
              연산 속도 벤치마크
            </button>
          </div>
        </div>
        ${state.computeNotice ? `<p class="library-notice" role="status" style="margin-top:10px">${escape(state.computeNotice)}</p>` : ''}
        ${state.computeError ? `<p class="error" role="alert" style="margin-top:10px">${escape(state.computeError)}</p>` : ''}
        ${state.computeBenchmark ? `<p class="library-notice" style="margin-top:10px"><strong>벤치마크 결과:</strong> ${escape(state.computeBenchmark.summary_ko)}</p>` : ''}

        <div class="compute-cards">
          <div class="compute-card">
            <h3>CPU · ${escape(hw.cpu?.name || '감지 중')}</h3>
            <p>논리 스레드: <strong>${escape(hw.cpu?.logical_cores ?? '—')}개</strong> (${escape(hw.cpu?.architecture || '')})<br/>Cantera 3.2 · SciPy BDF · NumPy/BLAS 기본 실행</p>
          </div>
          ${gpus.length ? gpus.map(g => `
            <div class="compute-card gpu-detected">
              <h3>⚡ GPU · ${escape(g.name)} (${escape(g.id)})</h3>
              <p>VRAM: <strong>${g.vram_total_mb ? `${fixed(g.vram_total_mb, 0)} MB` : '확인'}</strong> · Compute Cap: ${escape(g.compute_capability || '—')} · 드라이버: ${escape(g.driver_version || '—')}<br/>
              연산 런타임: <strong>${g.compute_ready ? `준비 완료 (${escape(g.backend)})` : '드라이버 감지됨 · PyTorch/CuPy 설치 필요'}</strong></p>
            </div>
          `).join('') : `
            <div class="compute-card">
              <h3>전용 GPU (NVIDIA CUDA / Apple MPS)</h3>
              <p>현재 PC에서는 전용 GPU가 감지되지 않았습니다.<br/>RTX 5070 등이 장착된 PC에서 실행 후 <strong>연산장치 다시 감지</strong>를 누르면 자동으로 인식·활성화됩니다.</p>
            </div>
          `}
        </div>

        ${hw.install_hint ? `<p class="note" style="margin-top:10px"><strong>안내:</strong> ${escape(hw.install_hint)}</p>` : ''}

        <div class="table-wrap" style="margin-top:12px">
          <table>
            <thead><tr><th>연산 영역</th><th>현재 적용 백엔드 · 가속 범위</th></tr></thead>
            <tbody>
              <tr><td><strong>지속 자체 학습 (Ridge · LOGO-CV 행렬)</strong></td><td>${escape(scope.continual_learning_ridge || 'CPU (NumPy/BLAS)')}</td></tr>
              <tr><td><strong>자연어 프롬프트 해석 (선택형 로컬 GPU LLM)</strong></td><td>${escape(scope.prompt_local_llm || '기본 내장 한국어/영어 NLU + 선택형 Ollama 연동')}</td></tr>
              <tr><td><strong>단일 반응기 강성 ODE 적분 (PFR·CSTR·BR)</strong></td><td>${escape(scope.reactor_kinetics_ode || 'CPU 네이티브 (Cantera 3.2 · SciPy BDF)')}</td></tr>
            </tbody>
          </table>
        </div>

        <form id="local-llm-form" class="llm-config-form">
          <label class="library-toggle" style="margin-bottom:8px">
            <input id="llm-enabled-checkbox" type="checkbox" ${state.llmEnabledInput ? 'checked' : ''} ${calculationBusy() ? 'disabled' : ''} />
            <span>로컬 GPU LLM 프롬프트 보조 (Ollama)</span>
          </label>
          <div class="field">
            <label class="field-label" for="llm-url-input">로컬 LLM 엔드포인트 (localhost 전용)</label>
            <input id="llm-url-input" type="text" value="${escape(state.llmUrlInput)}" placeholder="http://127.0.0.1:11434" ${calculationBusy() ? 'disabled' : ''} />
          </div>
          <div class="field">
            <label class="field-label" for="llm-model-input">로컬 모델 이름</label>
            <input id="llm-model-input" type="text" value="${escape(state.llmModelInput)}" placeholder="qwen2.5:7b" ${calculationBusy() ? 'disabled' : ''} />
          </div>
          <button class="button" type="submit" ${calculationBusy() ? 'disabled' : ''}>로컬 LLM 설정 저장</button>
        </form>
      </div>
    </section>`;
}

function renderWorkbench() {
  const prod = state.recommendation?.product;
  return `
    ${renderStepBar()}
    <header class="heading">
      <div>
        <span class="eyebrow">${escape(prod?.group || 'CHEMICAL PROCESS')} · ${escape(prod?.formula || '')} · ${escape(state.activeSchema?.reactor_type || 'PFR')}</span>
        <h1>${escape(prod?.name_ko || '수율 예측')} 수율 예측 워크벤치</h1>
        <p>${escape(prod?.summary || '')}</p>
      </div>
      <div class="heading-actions">
        <button class="button" id="set-baseline" ${!state.result || calculationBusy() ? 'disabled' : ''}>${icon('compare')}${state.baseline ? '기준 결과 다시 저장' : '현재 결과를 기준으로'}</button>
        <button class="button" id="export-result" ${!state.result ? 'disabled' : ''}>${icon('download')}결과 JSON 내보내기</button>
      </div>
    </header>
    ${renderSelectorBanner()}
    ${renderPromptConsole()}
    ${state.error ? `<div class="error" role="alert">${escape(state.error)}</div>` : ''}
    <div class="workspace">${renderDynamicControls()}${renderResults()}</div>
    ${renderLearnedEstimate()}
    ${renderSweepSection()}
    ${renderNaphthaExtraSections()}
    ${renderComputeSection()}
    ${renderLibrarySection()}
  `;
}

// ---------------------------------------------------------------------------
// Shell & Render
// ---------------------------------------------------------------------------

function render() {
  const activeProd = state.view === 'workbench' ? state.recommendation?.product : state.envData?.product;
  app.innerHTML = `
    <div class="shell">
      <aside class="sidebar">
        <a class="brand" href="#" id="brand-home" style="text-decoration:none">
          <span class="brand-mark">∿</span>
          <span>FLOWLAB<small>CHEMICAL YIELD AI</small></span>
        </a>
        <div class="nav-label">WORKFLOW</div>
        <nav>
          <a class="nav-link ${state.view === 'launcher' ? 'active' : ''}" href="#substance-launcher" id="nav-launcher"><span class="nav-dot"></span>1. 물질 선택</a>
          <a class="nav-link" href="#prompt-console"><span class="nav-dot"></span>자연어 프롬프트 실행</a>
          ${state.envData ? `<a class="nav-link ${state.view === 'environment' ? 'active' : ''}" href="#environment-selector" id="nav-environment"><span class="nav-dot"></span>2. 생산 환경 (${escape(state.envData.product.name_ko)})</a>` : ''}
          ${state.view === 'workbench' ? `
            <a class="nav-link active" href="#conditions"><span class="nav-dot"></span>3. 수율 예측 · 문헌 대조</a>
            <a class="nav-link" href="#continual-learning"><span class="nav-dot"></span>지속 자체 학습</a>
            <a class="nav-link" href="#sensitivity"><span class="nav-dot"></span>변수 민감도 비교</a>
          ` : ''}
          <a class="nav-link" href="#compute-settings"><span class="nav-dot"></span>연산장치 (GPU/CPU) 설정</a>
          <a class="nav-link" href="#data-library"><span class="nav-dot"></span>내부 데이터 라이브러리</a>
        </nav>
        <div class="nav-label" style="margin-top:20px">PRODUCTS (${state.products.length})</div>
        <div class="sidebar-product-list">
          ${state.products.map(p => `
            <button type="button" class="sidebar-product-btn ${activeProd?.id === p.id ? 'active' : ''}" data-select-product="${escape(p.id)}" ${calculationBusy() ? 'disabled' : ''}>
              <span>${escape(p.name_ko)}</span><small>${escape(p.recommended_reactor)}</small>
            </button>
          `).join('')}
        </div>
        <div class="sidebar-bottom">
          <strong>PFR · CSTR · BR ENGINE</strong>
          Cantera 3.2 · SciPy BDF · Hybr<br/>
          공개 문헌 17건 대조 + 내부 SQLite 라이브러리 자동 보존
        </div>
      </aside>
      <main>
        <div class="topbar">
          <div class="breadcrumb">
            <span>화학 공정 플랫폼</span><span>/</span>
            ${state.view === 'workbench' && activeProd
              ? `<span>${escape(activeProd.name_ko)}</span><span>/</span><span>${escape(state.activeSchema?.reactor_type || '')}</span><span>/</span><strong>${escape(state.activeSchema?.short_name || '')}</strong>`
              : state.view === 'environment' && activeProd
                ? `<span>${escape(activeProd.name_ko)}</span><span>/</span><strong>2단계 · 생산 환경(반응기) 선택</strong>`
                : '<strong>1단계 · 예측 물질 선택</strong>'}
          </div>
          <div style="display:flex;align-items:center;gap:10px;flex-wrap:wrap">
            ${renderComputePill()}
            <span class="version">FLOWLAB v2.2</span>
          </div>
        </div>
        ${state.view === 'launcher' ? renderLauncher() : state.view === 'environment' ? renderEnvironmentStep() : renderWorkbench()}
        <footer class="footer">
          <span>Cantera 3.2 · SciPy BDF/Hybr · PFR / CSTR / BR / Gibbs Equilibrium<br/>모든 모델은 질량·원소 수지 검증(&lt;10⁻⁴%)을 통과한 결과와 공개 문헌 대조를 함께 제공합니다.</span>
          <span>내부 데이터 라이브러리(SQLite) 자동 저장 · 백업/복원 지원<br/>터미널 실행기: bash scripts/cli.sh</span>
        </footer>
      </main>
    </div>`;
  bind();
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
) {
  if (calculationBusy()) return;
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
    await runPrediction();
  } catch (err) {
    state.launcherError = err instanceof Error ? err.message : String(err);
    state.launcherBusy = false;
    render();
  }
}

function applyCandidateModel(candidate: CandidateModel, overrideParams?: Record<string, any>, overrideComp?: Record<string, number>) {
  state.activeModelId = candidate.model_id;
  state.activeSchema = candidate.schema;
  state.params = { ...candidate.schema.defaults, ...(overrideParams || {}) };
  state.composition = candidate.schema.supports_composition
    ? {
        ...Object.fromEntries(candidate.schema.feed_components.map(c => [c.id, 0])),
        ...candidate.schema.default_composition,
        ...(overrideComp || {}),
      }
    : {};
  state.result = null;
  state.baseline = null;
  state.sweep = null;
  state.sweepError = '';
  state.error = '';
  const defSweep = defaultSweepFor(candidate.schema);
  state.sweepVariable = defSweep.variable;
  state.sweepValues = defSweep.values;
}

async function runPrediction() {
  if (state.busy || !state.recommendation || !state.activeSchema) return;
  if (state.activeSchema.supports_composition) {
    const total = Object.values(state.composition).reduce((sum, val) => sum + Number(val || 0), 0);
    if (!Number.isFinite(total) || Math.abs(total - 100) > 1e-6) {
      state.error = `원료 질량 조성 합계가 100%여야 합니다. 현재 합계: ${fixed(total, 3)}%.`;
      render();
      return;
    }
  }
  state.busy = true;
  state.error = '';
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
  } catch (err) {
    state.error = err instanceof Error ? err.message : String(err);
  } finally {
    state.busy = false;
    render();
    void refreshLibrary();
    void loadProducts();
  }
}

async function runSweep() {
  if (calculationBusy() || !state.recommendation || !state.activeSchema) return;
  const tokens = state.sweepValues.split(',').map(v => v.trim());
  const values = tokens.map(Number);
  if (tokens.some(v => v === '') || values.some(v => !Number.isFinite(v)) || values.length < 2 || values.length > 7) {
    state.sweepError = '유효한 숫자를 쉼표로 구분해 2~7개 입력해 주세요.';
    render();
    return;
  }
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
  else state.reportError = '공개 실험 비교 보고서를 불러오지 못했습니다.';
  render();
}

async function loadProducts() {
  try {
    const data = await request('/api/platform/products');
    if (Array.isArray(data.products)) state.products = data.products;
  } catch (err) {
    state.launcherError = err instanceof Error ? err.message : '지원 물질 목록을 불러오지 못했습니다.';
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
    if (!promptText) { state.promptError = '실행할 자연어 명령을 입력해 주세요.'; render(); }
    return;
  }
  state.promptInput = promptText;
  state.promptBusy = true;
  state.promptError = '';
  render();
  try {
    const ctx = state.view === 'workbench' && state.recommendation
      ? { product_id: state.recommendation.product.id, reactor_type: state.activeSchema?.reactor_type || state.selectedReactorType, model_id: state.activeModelId }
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
  const val = Number(state.quickMeasYield);
  if (!Number.isFinite(val) || val < 0 || val > 100) {
    state.quickMeasError = '실측 수율은 0~100 사이의 유효한 숫자여야 합니다.';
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
    state.quickMeasNotice = cl?.message || '실측 데이터를 내부 라이브러리에 등록했습니다.';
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
    state.quickMeasNotice = res.message || '검증된 공개 논문 데이터 지속 학습을 완료했습니다.';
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
    state.quickMeasNotice = `전체 다물질 지속 재학습 완료 (검사 ${res.updated_pairs ?? 0}개 모델, 신규 승인 ${res.promoted_count ?? 0}개).`;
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
    state.computeNotice = `연산장치 재감지 완료: ${st.active_label}`;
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
      ? `GPU 가속 활용을 켰습니다 — ${st.active_label}`
      : `CPU 전용 모드로 전환했습니다 — ${st.active_label}`;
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
      ? `로컬 GPU LLM 보조 설정을 저장했습니다 (${state.llmModelInput} @ ${state.llmUrlInput}).`
      : '로컬 GPU LLM 보조를 껐습니다 (내장 규칙 NLU 사용).';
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
// Bind Events
// ---------------------------------------------------------------------------

function bind() {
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
  document.querySelectorAll<HTMLButtonElement>('[data-prompt-example]').forEach(btn => btn.addEventListener('click', () => {
    const ex = btn.dataset.promptExample || '';
    if (ex) void runPromptCommand(ex);
  }));
  document.querySelectorAll<HTMLButtonElement>('[data-prompt-open-idx]').forEach(btn => btn.addEventListener('click', () => {
    const idx = Number(btn.dataset.promptOpenIdx);
    const entry = state.promptHistory[idx];
    const act = entry?.ui_action;
    if (!act || calculationBusy()) return;
    if (act.type === 'open_environment' && act.product_id) {
      void openEnvironmentStep(act.product_id);
    } else if (act.type === 'open_workbench' && act.product_id) {
      void selectEnvironmentAndModel(act.product_id, act.reactor_type, state.preference, act.model_id, act.parameters);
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
    if (!q) { state.launcherError = '예측할 화학 물질 이름이나 화학식을 입력해 주세요 (예: 초산에틸, MEG, 암모니아, 메탄올, 에틸렌).'; render(); return; }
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
  document.querySelectorAll<HTMLInputElement | HTMLSelectElement>('[data-param]').forEach(input => input.addEventListener('change', () => {
    const key = input.dataset.param!;
    state.params[key] = input instanceof HTMLSelectElement ? input.value : Number(input.value);
    if (key === 'reactor_basis') render(); else updateResultStatus();
  }));
  document.querySelectorAll<HTMLInputElement>('[data-species]').forEach(input => input.addEventListener('input', () => {
    state.composition[input.dataset.species!] = Number(input.value);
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
    if (state.result) { state.baseline = structuredClone(state.result); render(); }
  });
  document.querySelector('#export-result')?.addEventListener('click', () => {
    if (state.result) {
      const name = `${state.recommendation?.product.id || 'chemical'}-${state.activeModelId || 'result'}.json`;
      download({ ...state.result, ...(state.baseline ? { comparison_baseline: state.baseline } : {}) }, name);
    }
  });

  document.querySelector<HTMLSelectElement>('#sweep-variable')?.addEventListener('change', e => {
    state.sweepVariable = (e.target as HTMLSelectElement).value;
    if (state.activeSchema) state.sweepValues = suggestedSweepValues(state.activeSchema, state.sweepVariable);
    const input = document.querySelector<HTMLInputElement>('#sweep-values');
    if (input) input.value = state.sweepValues;
  });
  document.querySelector<HTMLInputElement>('#sweep-values')?.addEventListener('input', e => {
    state.sweepValues = (e.target as HTMLInputElement).value;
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
      if (calculationBusy()) { state.error = '현재 계산이 끝난 뒤 보존한 조건을 불러오세요.'; render(); return; }
      const pid = payload.product_id || 'ethylene';
      const mid = payload.model_id || 'naphtha_steam_cracking_pfr';
      const rt = payload.reactor_type || undefined;
      void selectEnvironmentAndModel(pid, rt, state.preference, mid, payload.parameters, payload.composition);
    },
    onChange() {
      void loadContinualStatus();
    },
  });
}

async function start() {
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
