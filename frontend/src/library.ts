import './library.css';
import { getPrefs, productLabelById, tr, tx } from './i18n';

type Json = Record<string, any>;
type LibraryRecord = { id: string; kind: string; label?: string; created_at?: string; training_eligible?: boolean; source?: string | Json; group_id?: string | null; payload?: Json; provenance?: Json };
export type LibraryHooks = { onLoadCase?: (payload: Json) => boolean | Promise<boolean> | void; onChange?: () => void };

const kindLabel = (k: string) => ({
  simulation: tr('공정 계산', 'Simulation'),
  measured: tr('실측', 'Measured'),
  verification: tr('수치 검산', 'Verification'),
  external_observation: tr('범위 밖 공개 관측', 'Out-of-Domain Public Obs.'),
} as Record<string, string>)[k] || k;
const productLabels: Record<string, string> = {
  ethylene: '에틸렌 (C₂H₄)', propylene: '프로필렌 (C₃H₆)', ammonia: '암모니아 (NH₃)',
  methanol: '메탄올 (CH₃OH)', hydrogen: '수소 · 합성가스 (H₂)', styrene: '스티렌 (C₈H₈)',
  butadiene: '1,3-부타디엔 (C₄H₆)', btx: 'BTX 방향족',
  ethyl_acetate: '초산에틸 (CH₃COOC₂H₅)', meg: '모노에틸렌 글리콜 (MEG)',
};
const state = {
  summary: null as Json | null, learning: null as Json | null, records: [] as LibraryRecord[], models: [] as Json[],
  filteredTotal: null as number | null,
  kind: '', productFilter: '', offset: 0, selectedId: '', busy: false, loading: false, loaded: false, error: '', notice: '',
  fileName: '', fileText: '', restoreName: '', restoreText: '', hooks: {} as LibraryHooks,
};
let timer: ReturnType<typeof window.setTimeout> | undefined;
let refreshInFlight: Promise<void> | null = null;
let refreshQueued = false;
let refreshVersion = 0;

const escape = (value: unknown) => String(value ?? '').replace(/[&<>"']/g, char => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[char]!));
const finite = (value: unknown): value is number => typeof value === 'number' && Number.isFinite(value);
const value = (input: unknown, digits = 3) => finite(input) ? input.toLocaleString('en-US', { maximumFractionDigits: digits }) : '—';
const object = (input: unknown): Json => typeof input === 'object' && input !== null && !Array.isArray(input) ? input as Json : {};

async function requestWithMeta(path: string, method = 'GET', body?: unknown): Promise<{ data: any; headers: Headers }> {
  const controller = new AbortController();
  const isSlow = path.includes('/import') || path.includes('/restore');
  const timeout = window.setTimeout(() => controller.abort(), isSlow ? 260000 : 30000);
  try {
    const response = await fetch(path, { method, signal: controller.signal,
      headers: body === undefined ? {} : { 'Content-Type': 'application/json' },
      body: body === undefined ? undefined : JSON.stringify(body) });
    const data = await response.json();
    if (!response.ok) throw new Error(typeof data.detail === 'string' ? data.detail : JSON.stringify(data.detail || data.message || `Request failed (${response.status})`));
    return { data, headers: response.headers };
  } catch (error) {
    if (error instanceof DOMException && error.name === 'AbortError') throw new Error(tr('자료 라이브러리 응답 시간이 초과됐습니다. 기존 자료와 선택한 파일은 유지됩니다.', 'Data library request timed out. Existing records and selected files are preserved.'));
    throw error;
  } finally { window.clearTimeout(timeout); }
}

async function request(path: string, method = 'GET', body?: unknown): Promise<any> {
  return (await requestWithMeta(path, method, body)).data;
}

function running() {
  const learning = state.learning;
  return Boolean(learning && (learning.running === true || learning.job?.running === true || ['running', 'queued', 'training', 'baseline_generation'].includes(learning.job?.status) || ['running', 'queued', 'training'].includes(learning.state) || ['running', 'queued', 'training', 'baseline_generation'].includes(learning.job?.state)));
}

function autoTrain() { return state.learning?.settings?.auto_train ?? state.learning?.auto_train ?? false; }

function stateLabel() {
  if (running()) return tr('독립 검증자료를 분리해 학습 중', 'Training with independent holdout split');
  const status = state.learning?.state || state.learning?.latest_result?.state;
  return ({
    insufficient_real_data: tr('학습 가능한 실측자료 부족', 'Insufficient measured data for training'),
    candidate_approved: tr('검증을 통과한 보정 모델', 'Validated calibration model approved'),
    candidate_rejected: tr('후보 모델 검증 미통과', 'Candidate model rejected'),
    idle: tr('다음 실측자료를 기다리는 중', 'Waiting for new measurements'),
    ready: tr('학습 준비', 'Ready to train'),
    failed: tr('학습 작업 오류', 'Training error'),
    error: tr('학습 작업 오류', 'Training error'),
  } as Record<string, string>)[status] || (state.learning ? tr('학습 상태 확인', 'Status checked') : tr('학습 정보를 불러오는 중', 'Loading status…'));
}

function summaryCards() {
  const counts = object(state.summary?.counts);
  return `<div class="library-counts">${[
    ['simulation', tr('보존한 공정 계산', 'Saved Simulations')],
    ['measured', tr('등록한 실측', 'Measured Rows')],
    ['verification', tr('수치 검산', 'Verifications')],
    ['external_observation', tr('범위 밖 관측', 'Public Obs.')],
  ].map(([key, label]) => `<div><span>${label}</span><strong>${state.summary ? value(counts[key] ?? 0, 0) : '—'}<small>${tr('건', '')}</small></strong></div>`).join('')}</div>`;
}

function sourceLabel(record: LibraryRecord) {
  const source = record.source ?? record.provenance?.source;
  return typeof source === 'string' ? source : source?.name || source?.citation || source?.url || tr('출처 정보 보존', 'Source preserved');
}

function storedValues(record: LibraryRecord) {
  const payload = object(record.payload), metrics = object(payload.metrics || payload.observed_yields);
  const primary = object(payload.primary_metric);
  if (finite(primary.value)) {
    return `<strong>${escape(tx(primary.label || tr('주 수율', 'Primary')))} ${value(primary.value, getPrefs().decimals)} ${escape(primary.unit || '')}</strong><small>${escape(tx(primary.basis || payload.model_name || ''))}</small>`;
  }
  if (finite(metrics.ethylene_yield_pct) || finite(metrics.propylene_yield_pct)) return `<strong>E ${value(metrics.ethylene_yield_pct)} / P ${value(metrics.propylene_yield_pct)}</strong><small>${tr('건조 원료 기준 wt%', 'wt% dry feed')}</small>`;
  if (record.kind === 'measured' && Object.keys(metrics).length) {
    const first = Object.entries(metrics)[0];
    return `<strong>${escape(first[0])} ${value(first[1], getPrefs().decimals)}</strong><small>${escape(payload.yield_basis || tr('실측', 'Measured'))}</small>`;
  }
  if (record.kind === 'verification') return `<strong>${value(payload.numerical_conversion_pct ?? payload.analytical_conversion_pct, 6)}%</strong><small>${tr('분리 반응 전환율', 'Isolated conversion')}</small>`;
  if (finite(payload.mole_fraction)) return `<strong>${escape(payload.species || payload.mechanism_species || '')} ${payload.mole_fraction.toExponential(4)}</strong><small>${tr('관측 몰분율', 'Observed mol frac')} · ${value(payload.temperature_k)} K</small>`;
  return `<span>${tr('원자료·계산 기록', 'Raw record')}</span>`;
}

function paramSummary(record: LibraryRecord) {
  const p = object(record.payload?.parameters);
  const rt = record.payload?.reactor_type ? `[${escape(record.payload.reactor_type)}] ` : '';
  if (p.cot_c !== undefined) return `${rt}${value(p.cot_c)} °C · ${value(p.steam_ratio)} kg/kg · ${value(p.feed_rate_kg_h, 0)} kg/h`;
  if (p.temperature_c !== undefined && p.batch_time_min !== undefined) return `${rt}${value(p.temperature_c)} °C · Batch ${value(p.batch_time_min)} min`;
  if (p.temperature_c !== undefined && p.residence_time_min !== undefined) return `${rt}${value(p.temperature_c)} °C · τ=${value(p.residence_time_min)} min`;
  if (p.temperature_c !== undefined && p.pressure_bar !== undefined) return `${rt}${value(p.temperature_c)} °C · ${value(p.pressure_bar)} bar · ${value(p.feed_rate_kg_h, 0)} kg/h`;
  if (p.outlet_temperature_c !== undefined && p.pressure_bar !== undefined) return `${rt}${value(p.inlet_temperature_c)}→${value(p.outlet_temperature_c)} °C · ${value(p.pressure_bar)} bar`;
  return `${rt}${escape(record.created_at?.slice(0, 10) || '')}`;
}

function table() {
  if (!state.loaded) return `<p class="note">${tr('보존된 자료를 불러오는 중입니다.', 'Loading stored records…')}</p>`;
  if (!state.records.length) return `<p class="library-empty">${tr('해당 조건의 자료가 아직 없습니다. 새 계산 결과는 내부 라이브러리에 자동 보존됩니다.', 'No records match this filter yet. New simulations are saved automatically.')}</p>`;
  return `<div class="table-wrap library-table"><table><thead><tr><th>${tr('자료 종류', 'Type')}</th><th>${tr('기록·조건', 'Record / Conditions')}</th><th>${tr('보존한 값', 'Stored Value')}</th><th>${tr('출처·학습 구분', 'Source / Eligibility')}</th><th>${tr('보기', 'Actions')}</th></tr></thead><tbody>${state.records.map(record => {
    const canLoad = (record.kind === 'simulation' || record.kind === 'measured') && record.payload?.parameters;
    return `<tr><td><span class="library-kind library-kind-${escape(record.kind)}">${escape(kindLabel(record.kind))}</span></td><td><strong>${escape(tx(record.label || record.id.slice(0, 12)))}</strong><small>${paramSummary(record)}</small></td><td>${storedValues(record)}</td><td><span class="library-source" title="${escape(sourceLabel(record))}">${escape(tx(sourceLabel(record)))}</span><small>${record.training_eligible ? tr('학습 사용 가능 · 실측', 'Eligible · Measured') : tr('실측 보정 학습에서 제외', 'Excluded from calibration')}</small></td><td><div class="library-row-actions"><button class="button" type="button" data-library-view="${escape(record.id)}">${tr('기록 보기', 'Inspect')}</button>${canLoad ? `<button class="button" type="button" data-library-load="${escape(record.id)}">${tr('조건 불러오기', 'Load Case')}</button>` : ''}</div></td></tr>`;
  }).join('')}</tbody></table></div>`;
}

function learningReport() {
  const learning = state.learning || {};
  const latest = object(learning.latest_result || learning.last_result || learning.result || learning);
  const candidate = object(latest.candidate || learning.candidate);
  const validation = object(candidate.validation);
  const counts = object(latest.counts || learning.counts);
  const reasons = Array.isArray(latest.reasons) ? latest.reasons : [];
  const active = learning.active_model || learning.active_model_id || learning.active_candidate;
  const activeLabel = typeof active === 'string' ? active : active?.id;
  const hasScores = validation.baseline_mae_pp && validation.candidate_mae_pp;
  return `<div class="library-learning-head"><div><span class="library-eyebrow">REAL DATA · INDEPENDENT HOLDOUT</span><h3>${escape(stateLabel())}</h3><p>${finite(counts.eligible_rows) ? tr(`학습 대상 실측 ${value(counts.eligible_rows, 0)}건 · 독립 실험군 ${value(counts.independent_groups, 0)}개`, `${value(counts.eligible_rows, 0)} eligible rows · ${value(counts.independent_groups, 0)} independent groups`) : tr(`학습 사용 가능 실측 ${value(state.summary?.training_eligible ?? 0, 0)}건`, `${value(state.summary?.training_eligible ?? 0, 0)} eligible measured rows`)}</p></div><span class="panel-tag">${running() ? 'RUNNING' : activeLabel ? 'APPROVED MODEL' : 'PFR BASELINE'}</span></div>
  <p class="note">${tr('실측과 PFR 예측의 차이를 학습합니다. 같은 실험군의 값이 학습·검증에 섞이지 않도록 분리하며, 검증에서 에틸렌·프로필렌 오차가 개선된 후보만 적용합니다.', 'Learns residual gaps between measured data and PFR predictions using strict group-level holdout validation.')}</p>
  ${activeLabel ? `<p class="library-active">${tr('보관된 승인 보정 모델', 'Approved calibration model')} <strong>${escape(activeLabel)}</strong></p>` : `<p class="library-active">${tr('현재 예측 기준: 원본 PFR · 검증된 보정 모델이 아직 적용되지 않았습니다.', 'Current basis: Physics PFR baseline (no approved calibration yet).')}</p>`}
  ${reasons.length ? `<ul class="library-reasons">${reasons.map(reason => `<li>${escape(reason)}</li>`).join('')}</ul>` : ''}
  ${hasScores ? `<div class="table-wrap"><table id="learning-validation"><caption>${tr('독립 검증자료의 MAE · 건조 원료 수율 %p', 'Holdout MAE (%p dry feed)')}</caption><thead><tr><th>${tr('생성물', 'Product')}</th><th>${tr('원본 PFR 오차', 'Baseline MAE')}</th><th>${tr('후보 보정 오차', 'Candidate MAE')}</th><th>${tr('판정', 'Decision')}</th></tr></thead><tbody>${[['ethylene_yield_pct', tr('에틸렌', 'Ethylene')], ['propylene_yield_pct', tr('프로필렌', 'Propylene')]].map(([key, label]) => `<tr><td>${label}</td><td>${value(validation.baseline_mae_pp[key], 5)}</td><td>${value(validation.candidate_mae_pp[key], 5)}</td><td>${candidate.status === 'approved' || latest.decision === 'promote' ? tr('후보 승인', 'Approved') : tr('후보 미적용', 'Rejected')}</td></tr>`).join('')}</tbody></table></div>` : `<p class="notice">${tr('실제 조건과 수율이 짝지어진 실측자료가 충분해지기 전에는 정확도 향상률을 표시하지 않습니다. 기존 시뮬레이션·분리 검산·범위 밖 관측은 보존하지만 실측 학습 목표로 사용하지 않습니다.', 'Accuracy gains are never reported until sufficient paired experimental data exist. Simulations and verifications are never treated as measured labels.')}</p>`}
  <div class="library-learning-actions"><label class="library-toggle"><input id="library-auto-train" type="checkbox" ${autoTrain() ? 'checked' : ''} ${state.busy || !state.learning ? 'disabled' : ''} /><span>${tr('실측자료 등록 시 자동 재학습', 'Auto-retrain on new measurements')}</span></label><button class="button primary" id="library-train" type="button" ${state.busy || running() || !state.learning ? 'disabled' : ''}>${running() ? tr('학습 진행 중…', 'Training…') : tr('학습·검증 실행', 'Run Training & CV')}</button></div>
  ${state.learning ? `<details class="library-report-details"><summary>${tr('학습 판정·모델 기록 보기', 'Inspect Training Report JSON')}</summary><pre>${escape(JSON.stringify(state.learning, null, 2))}</pre></details>` : ''}`;
}

function modelRegistry() {
  if (!state.models.length) return '';
  return `<div class="library-models"><h3>${tr('보존한 학습 모델 버전', 'Archived Model Versions')}</h3><div class="table-wrap"><table><thead><tr><th>${tr('모델 ID', 'Model ID')}</th><th>${tr('학습 시점', 'Trained At')}</th><th>${tr('판정', 'Status')}</th><th>${tr('원본 MAE · E / P', 'Base MAE · E / P')}</th><th>${tr('후보 MAE · E / P', 'Cand. MAE · E / P')}</th></tr></thead><tbody>${state.models.map(stored => {
    const model = object(stored.payload || stored.model || stored), validation = object(model.validation);
    const baseline = object(validation.baseline_mae_pp), candidate = object(validation.candidate_mae_pp);
    return `<tr><td>${escape(model.id || stored.id || '—')}</td><td>${escape((model.trained_at || stored.created_at || '').slice(0, 19))}</td><td>${escape(({ approved: tr('승인', 'Approved'), rejected: tr('미적용', 'Rejected'), active: tr('승인·사용 가능', 'Active') } as Record<string, string>)[model.status || stored.status] || model.status || stored.status || tr('기록', 'Recorded'))}</td><td>${value(baseline.ethylene_yield_pct, 5)} / ${value(baseline.propylene_yield_pct, 5)}</td><td>${value(candidate.ethylene_yield_pct, 5)} / ${value(candidate.propylene_yield_pct, 5)}</td></tr>`;
  }).join('')}</tbody></table></div><p class="note">${tr('오차 단위는 수율 %p입니다. 후보가 미승인되어도 판정과 버전 기록을 남깁니다.', 'Errors in yield percentage points (%p). Rejected candidates remain archived.')}</p></div>`;
}

function pagination() {
  const total = state.productFilter
    ? state.filteredTotal
    : (finite(state.filteredTotal) ? state.filteredTotal : (state.kind ? state.summary?.counts?.[state.kind] : state.summary?.total));
  const more = finite(total) ? state.offset + state.records.length < total : state.records.length === 100;
  return `<div class="library-pagination"><span>${state.records.length ? `${state.offset + 1}–${state.offset + state.records.length}` : '0'}${tr('건 표시', ' shown')}${finite(total) ? tr(` / 총 ${value(total, 0)}건`, ` / ${value(total, 0)} total`) : ''}</span><div><button class="button" id="library-prev" type="button" ${state.loading || state.offset === 0 ? 'disabled' : ''}>${tr('이전100건', 'Prev 100')}</button><button class="button" id="library-next" type="button" ${state.loading || !more ? 'disabled' : ''}>${tr('다음100건', 'Next 100')}</button></div></div>`;
}

export function renderLibrarySection() {
  const selected = state.records.find(record => record.id === state.selectedId);
  return `<section class="panel section library-panel" id="data-library"><div class="panel-head"><div><h2>${tr('테스트·실측 데이터 라이브러리', 'Simulation & Experimental Data Library')}</h2><small>PRESERVED RUNS · MEASUREMENT LEARNING</small></div><span class="panel-tag">${state.summary ? `${value(state.summary.total, 0)} RECORDS` : 'LIBRARY'}</span></div><div class="section-body">
  <p class="note library-intro">${tr('기존 테스트값과 새 계산 결과를 조건·출처와 함께 보존합니다. 실측값은 별도로 등록하며 시뮬레이션 결과를 실제 관측값으로 바꾸지 않습니다.', 'Preserves simulations and measurements with full provenance. Simulations are never promoted as measured labels.')}</p>
  ${state.error ? `<p class="error" role="alert" id="library-error">${escape(state.error)}</p>` : ''}${state.notice ? `<p class="library-notice" role="status">${escape(state.notice)}</p>` : ''}
  ${summaryCards()}
  <div class="library-toolbar"><div class="field"><label class="field-label" for="library-kind">${tr('자료 종류', 'Record Type')}</label><select id="library-kind" ${state.loading ? 'disabled' : ''}><option value="">${tr('전체 자료', 'All Records')}</option>${['simulation', 'measured', 'verification', 'external_observation'].map(key => `<option value="${key}" ${state.kind === key ? 'selected' : ''}>${kindLabel(key)}</option>`).join('')}</select></div><div class="field"><label class="field-label" for="library-product">${tr('화학 물질 필터', 'Product Filter')}</label><select id="library-product" ${state.loading ? 'disabled' : ''}><option value="">${tr('전체 물질', 'All Products')}</option>${Object.entries(productLabels).map(([key, label]) => `<option value="${key}" ${state.productFilter === key ? 'selected' : ''}>${productLabelById(key, label)}</option>`).join('')}</select></div><button class="button" id="library-refresh" type="button" ${state.loading ? 'disabled' : ''}>${state.loading ? tr('불러오는 중…', 'Loading…') : tr('목록 새로고침', 'Refresh')}</button><a class="button" id="library-export" href="/api/library/export" download="chemical-data-library.json">${tr('전체 라이브러리 백업', 'Export Backup JSON')}</a></div>
  ${table()}${pagination()}
  ${selected ? `<details class="library-record-detail" open><summary>${tr('보존된 원본 기록', 'Stored Record')} · ${escape(selected.id)}</summary><pre>${escape(JSON.stringify(selected, null, 2))}</pre></details>` : ''}
  <div class="library-bottom-grid"><section class="library-subpanel"><h3>${tr('실제 측정자료 등록', 'Import Experimental Measurements')}</h3><p class="note">${tr('나프타 스팀 크래킹뿐 아니라 암모니아·메탄올·수소·스티렌·PDH 등 다른 화학 공정 실측자료도 JSON으로 등록해 내부 라이브러리에 보존할 수 있습니다.', 'Import measured plant or literature records as JSON for naphtha cracking or any supported chemical process.')}</p><div class="library-file-actions"><button class="button" id="library-template" type="button">${tr('나프타 실측 양식', 'Naphtha Template')}</button><button class="button" id="library-process-template" type="button">${tr('다물질 실측 양식', 'Multi-Chem Template')}</button><label class="button library-file-label" for="library-import-file">${tr('실측 JSON 파일 선택', 'Choose JSON File')}<input id="library-import-file" type="file" accept=".json,application/json" ${state.busy ? 'disabled' : ''} /></label></div><div class="library-file-state">${state.fileName ? `${tr('선택한 파일:', 'Selected:')} <strong>${escape(state.fileName)}</strong>` : tr('파일 최대2MB · {"records": [...]} 또는 행 배열', 'Max 2 MB · {"records": [...]} or array')}</div><button class="button primary" id="library-import" type="button" ${state.busy || !state.fileText ? 'disabled' : ''}>${state.busy ? tr('처리 중…', 'Importing…') : tr('실측자료 검토·등록', 'Validate & Import')}</button><p class="note">${tr('전체 백업에는 등록한 자료와 학습 기록이 포함됩니다. 백업 파일은 보관 목적이며, 실측 등록 양식과 구분합니다.', 'Full backups include history and models and are separate from measurement import templates.')}</p></section><section class="library-subpanel" id="autonomous-learning">${learningReport()}</section></div>
  ${modelRegistry()}<details class="library-report-details library-restore"><summary>${tr('다른 환경에 보관한 전체 라이브러리 복원', 'Restore Full Library Backup')}</summary><p class="note">${tr('이 프로그램에서 내보낸 전체 백업을 등록합니다. 실측자료 양식과 구분하며 원본 기록·출처·모델 이력의 무결성을 검토합니다.', 'Restores an integrity-checked backup exported by FLOWLAB without overwriting existing rows.')}</p><div class="library-file-actions"><label class="button library-file-label" for="library-restore-file">${tr('전체 백업 JSON 선택', 'Choose Backup JSON')}<input id="library-restore-file" type="file" accept=".json,application/json" ${state.busy ? 'disabled' : ''} /></label><button class="button" id="library-restore" type="button" ${state.busy || !state.restoreText ? 'disabled' : ''}>${tr('라이브러리 복원', 'Restore Library')}</button></div><p class="library-file-state">${state.restoreName ? `${tr('선택한 백업:', 'Selected:')} ${escape(state.restoreName)}` : tr('전체 백업 파일 최대 200MiB', 'Max backup size 200 MiB')}</p></details>
  </div></section>`;
}

function repaint() {
  const section = document.querySelector('#data-library');
  if (!section) return;
  section.outerHTML = renderLibrarySection();
  bindLibrarySection(state.hooks);
}

function schedulePoll() {
  if (timer !== undefined) window.clearTimeout(timer);
  timer = undefined;
  if (running()) timer = window.setTimeout(() => { timer = undefined; void refreshLibrary(); }, 3000);
}

export function refreshLibrary(force = false): Promise<void> {
  if (refreshInFlight && !force) {
    refreshQueued = true;
    return refreshInFlight;
  }
  const version = ++refreshVersion;
  state.loading = true;
  repaint();
  const params = new URLSearchParams({ limit: '100', offset: String(state.offset) });
  if (state.kind) params.set('kind', state.kind);
  if (state.productFilter) params.set('product_id', state.productFilter);
  const operation = (async () => {
    const results = await Promise.allSettled([
      request('/api/library/summary'),
      requestWithMeta(`/api/library/records?${params.toString()}`),
      request('/api/learning/status'),
      request('/api/learning/models'),
    ]);
    // Discard stale responses if a mutation or newer refresh superseded this fetch.
    if (version !== refreshVersion) return;
    const failures: string[] = [];
    if (results[0].status === 'fulfilled') state.summary = results[0].value;
    else failures.push(results[0].reason instanceof Error ? results[0].reason.message : tr('자료 요약을 읽지 못했습니다.', 'Failed to load library summary.'));
    if (results[1].status === 'fulfilled') {
      const { data, headers } = results[1].value;
      state.records = Array.isArray(data) ? data : Array.isArray(data.records) ? data.records : [];
      const headerTotal = headers.get('x-total-count');
      const parsedTotal = headerTotal !== null && headerTotal.trim() !== '' ? Number(headerTotal) : Number.NaN;
      state.filteredTotal = Number.isFinite(parsedTotal) && parsedTotal >= 0 ? parsedTotal : null;
      state.loaded = true;
    } else failures.push(results[1].reason instanceof Error ? results[1].reason.message : tr('자료 목록을 읽지 못했습니다.', 'Failed to load library records.'));
    if (results[2].status === 'fulfilled') state.learning = results[2].value;
    else failures.push(results[2].reason instanceof Error ? results[2].reason.message : tr('학습 상태를 읽지 못했습니다.', 'Failed to load learning status.'));
    if (results[3].status === 'fulfilled') state.models = Array.isArray(results[3].value) ? results[3].value : results[3].value.models || [];
    else failures.push(results[3].reason instanceof Error ? results[3].reason.message : tr('모델 버전을 읽지 못했습니다.', 'Failed to load model versions.'));
    state.error = failures.join(' ');
    state.loading = false;
    repaint();
    schedulePoll();
  })();
  const tracked = operation.finally(() => {
    if (refreshInFlight === tracked) {
      refreshInFlight = null;
      if (refreshQueued) {
        refreshQueued = false;
        void refreshLibrary();
      }
    }
  });
  refreshInFlight = tracked;
  return tracked;
}

function downloadTemplate() {
  const parameters = Object.fromEntries(['inlet_temperature_c', 'cot_c', 'pressure_bar', 'pressure_drop_bar', 'steam_ratio', 'residence_time_s', 'feed_rate_kg_h', 'tube_diameter_m'].map(name => [name, null]));
  const payload = {
    _instructions: tr(
      '모든 빈 값을 실제 측정 조건으로 채우세요. 고정 코일은 reactor_basis=fixed_geometry, residence_time_s 대신 coil_length_m가 필요합니다. 시뮬레이션 값을 실측 수율로 등록하지 마세요. rights_confirmed와 use_for_training은 실제 사용 가능 여부를 확인한 경우에만 true로 바꾸세요.',
      'Fill every blank field with real measured conditions. For fixed coils, set reactor_basis=fixed_geometry and provide coil_length_m instead of residence_time_s. Never register simulated values as measured yields. Set rights_confirmed and use_for_training to true only after verifying usage rights.',
    ),
    records: [{ parameters: { ...parameters, reactor_basis: 'residence_time' }, composition: {}, observed_yields: { ethylene_yield_pct: null, propylene_yield_pct: null },
      group_id: '', source: '', observed_date: '', yield_basis: 'dryfeed_wt_pct', rights_confirmed: false, use_for_training: false, citation: '', uncertainty: null }],
  };
  const url = URL.createObjectURL(new Blob([JSON.stringify(payload, null, 2)], { type: 'application/json' }));
  const link = document.createElement('a'); link.href = url; link.download = 'naphtha-measured-data-template.json'; link.click();
  window.setTimeout(() => URL.revokeObjectURL(url), 1000);
}

function downloadProcessTemplate() {
  const payload = {
    _instructions: tr(
      '암모니아·메탄올·수소·스티렌·PDH 등 화학 공정 실측 등록 양식입니다. product_id와 model_id를 지정하고 실제 측정된 parameters와 observed_yields를 입력하세요.',
      'Measured data import template for ammonia, methanol, hydrogen, styrene, PDH, and other chemical processes. Specify product_id, model_id, measured parameters, and observed_yields.',
    ),
    records: [{
      product_id: 'ammonia',
      model_id: 'haber_bosch_kinetics_pfr',
      parameters: { inlet_temperature_c: 400, outlet_temperature_c: 465, pressure_bar: 150, h2_to_n2_ratio: 3.0, inert_mole_pct: 2.0, ghsv_per_h: 12000, feed_rate_kg_h: 1000 },
      composition: {},
      observed_yields: { ammonia_yield_pct: null },
      group_id: '',
      source: '',
      observed_date: '',
      yield_basis: 'feed_wt_pct',
      rights_confirmed: false,
      use_for_training: false,
      citation: '',
      uncertainty: null,
      label: tr('실측 자료 예시', 'Measured sample record'),
    }],
  };
  const url = URL.createObjectURL(new Blob([JSON.stringify(payload, null, 2)], { type: 'application/json' }));
  const link = document.createElement('a'); link.href = url; link.download = 'chemical-process-measured-template.json'; link.click();
  window.setTimeout(() => URL.revokeObjectURL(url), 1000);
}

async function perform(action: () => Promise<any>, success: (result: Json) => string) {
  if (state.busy) return;
  state.busy = true; state.error = ''; state.notice = ''; repaint();
  try {
    // Invalidate any pre-mutation GET so it can never revert the UI after action() succeeds.
    refreshVersion += 1;
    const result = await action();
    state.notice = success(result);
    state.hooks.onChange?.();
    await refreshLibrary(true);
  } catch (error) { state.error = error instanceof Error ? error.message : String(error); }
  finally { state.busy = false; repaint(); }
}

export function bindLibrarySection(hooks: LibraryHooks = {}) {
  state.hooks = hooks;
  const section = document.querySelector('#data-library');
  if (!section || section.getAttribute('data-library-bound') === 'true') return;
  section.setAttribute('data-library-bound', 'true');
  section.querySelector<HTMLSelectElement>('#library-kind')?.addEventListener('change', event => {
    state.kind = (event.target as HTMLSelectElement).value; state.offset = 0; state.selectedId = ''; state.error = ''; void refreshLibrary();
  });
  section.querySelector<HTMLSelectElement>('#library-product')?.addEventListener('change', event => {
    state.productFilter = (event.target as HTMLSelectElement).value; state.offset = 0; state.selectedId = ''; state.error = ''; void refreshLibrary();
  });
  section.querySelector('#library-refresh')?.addEventListener('click', () => { state.error = ''; void refreshLibrary(); });
  section.querySelector('#library-prev')?.addEventListener('click', () => { state.offset = Math.max(0, state.offset - 100); state.selectedId = ''; void refreshLibrary(); });
  section.querySelector('#library-next')?.addEventListener('click', () => { state.offset += 100; state.selectedId = ''; void refreshLibrary(); });
  section.querySelector('#library-template')?.addEventListener('click', downloadTemplate);
  section.querySelector('#library-process-template')?.addEventListener('click', downloadProcessTemplate);
  section.querySelector<HTMLInputElement>('#library-import-file')?.addEventListener('change', async event => {
    const file = (event.target as HTMLInputElement).files?.[0];
    if (!file) return;
    state.error = ''; state.notice = '';
    if (file.size > 2 * 1024 * 1024) { state.error = tr('실측 JSON 파일은2MB 이하여야 합니다. 기존에 선택한 파일은 유지됩니다.', 'Measured JSON file must be ≤ 2 MB. Previously selected file is kept.'); repaint(); return; }
    try { state.fileText = await file.text(); state.fileName = file.name; }
    catch { state.error = tr('선택한 파일을 읽지 못했습니다.', 'Failed to read selected file.'); }
    repaint();
  });
  section.querySelector('#library-import')?.addEventListener('click', () => {
    void perform(async () => {
      let data: unknown;
      try { data = JSON.parse(state.fileText); } catch { throw new Error(tr('올바른 JSON 파일이 아닙니다. 선택한 파일을 확인하세요.', 'Invalid JSON file. Check the selected file.')); }
      const rows = Array.isArray(data) ? data : object(data).records;
      if (!Array.isArray(rows) || rows.length === 0) throw new Error(tr('비어 있지 않은 실측 행 배열 또는 {"records": [...]} 형식이 필요합니다.', 'Expected a non-empty array of measured rows or {"records": [...]}.'));
      const isMultiChemical = rows.some(row => row && typeof row === 'object' && ('product_id' in row || 'model_id' in row));
      return request(isMultiChemical ? '/api/platform/library/import' : '/api/library/import', 'POST', { records: rows });
    }, result => {
      state.fileText = ''; state.fileName = '';
      const inserted = value(result.inserted ?? result.result?.inserted ?? 0, 0);
      const dupes = value(result.duplicates ?? result.result?.duplicates ?? 0, 0);
      return tr(
        `실측 등록 완료: 새 자료 ${inserted}건, 중복 ${dupes}건. 자료와 모델 추천 근거가 갱신됐습니다.`,
        `Import complete: ${inserted} inserted, ${dupes} duplicates. Library and model recommendations refreshed.`,
      );
    });
  });
  section.querySelector<HTMLInputElement>('#library-restore-file')?.addEventListener('change', async event => {
    const file = (event.target as HTMLInputElement).files?.[0];
    if (!file) return;
    state.error = ''; state.notice = '';
    if (file.size > 200 * 1024 * 1024) { state.error = tr('전체 라이브러리 백업은 200MiB 이하여야 합니다.', 'Full library backup must be ≤ 200 MiB.'); repaint(); return; }
    try { state.restoreText = await file.text(); state.restoreName = file.name; }
    catch { state.error = tr('선택한 백업을 읽지 못했습니다.', 'Failed to read selected backup file.'); }
    repaint();
    document.querySelector<HTMLDetailsElement>('.library-restore')?.setAttribute('open', '');
  });
  section.querySelector('#library-restore')?.addEventListener('click', () => {
    void perform(async () => {
      let backup: unknown;
      try { backup = JSON.parse(state.restoreText); } catch { throw new Error(tr('전체 백업 JSON을 읽지 못했습니다.', 'Failed to parse backup JSON.')); }
      if (typeof backup !== 'object' || backup === null || Array.isArray(backup)) throw new Error(tr('이 프로그램에서 내보낸 전체 백업 객체가 필요합니다.', 'Expected a full backup JSON object exported by this app.'));
      return request('/api/library/restore', 'POST', { backup });
    }, result => {
      state.restoreText = ''; state.restoreName = ''; state.offset = 0;
      const insertedText = finite(result.inserted) ? tr(` 새 기록 ${value(result.inserted, 0)}건.`, ` ${value(result.inserted, 0)} new records.`) : '';
      return tr(
        `라이브러리 복원 검토를 마쳤습니다.${insertedText} 기존 자료와 최신 상태를 목록에서 확인하세요.`,
        `Backup restore complete.${insertedText} Review updated records below.`,
      );
    });
  });
  section.querySelector<HTMLInputElement>('#library-auto-train')?.addEventListener('change', event => {
    const checked = (event.target as HTMLInputElement).checked;
    void perform(
      () => request('/api/learning/settings', 'PATCH', { auto_train: checked }),
      () => checked
        ? tr('실측자료 등록 후 자동 재학습이 켜졌습니다.', 'Auto-retraining enabled for newly imported measurements.')
        : tr('자동 재학습이 꺼졌습니다. 자료 보존은 계속됩니다.', 'Auto-retraining disabled. Records are still preserved.'),
    );
  });
  section.querySelector('#library-train')?.addEventListener('click', () => {
    void perform(
      () => request('/api/learning/train', 'POST', {}),
      result => result.state === 'insufficient_real_data'
        ? tr('학습 가능한 실측자료가 아직 부족합니다. 기존 계산과 등록 자료는 보존됐습니다.', 'Insufficient eligible measured data to train yet. Existing records remain preserved.')
        : tr('학습·독립 검증을 요청했습니다. 진행 상태와 적용 판정을 확인하세요.', 'Training and LOGO-CV verification requested. Check progress and promotion status below.'),
    );
  });
  section.querySelectorAll<HTMLButtonElement>('[data-library-view]').forEach(button => button.addEventListener('click', () => { state.selectedId = state.selectedId === button.dataset.libraryView ? '' : button.dataset.libraryView || ''; repaint(); }));
  section.querySelectorAll<HTMLButtonElement>('[data-library-load]').forEach(button => button.addEventListener('click', () => {
    const record = state.records.find(item => item.id === button.dataset.libraryLoad);
    if (record?.payload?.parameters) {
      const payload = structuredClone(record.payload);
      if (!payload.product_id && record.provenance?.product_id) payload.product_id = record.provenance.product_id;
      if (!payload.model_id && record.provenance?.model_id) payload.model_id = record.provenance.model_id;
      const accepted = state.hooks.onLoadCase?.(payload);
      if (accepted === false) {
        state.notice = '';
        repaint();
        return;
      }
      const finish = (ok: boolean | void) => {
        if (ok === false) {
          state.notice = '';
          repaint();
          return;
        }
        state.notice = tr('보존한 조건을 운전 조건 입력에 불러왔습니다. 새 수율은 계산을 실행해 확인하세요.', 'Loaded saved conditions into inputs. Run the model to compute updated yields.');
        repaint();
        document.querySelector('#conditions')?.scrollIntoView({ behavior: 'smooth', block: 'start' });
      };
      if (accepted && typeof (accepted as Promise<boolean>).then === 'function') {
        void (accepted as Promise<boolean>).then(finish);
      } else {
        finish(accepted as boolean | void);
      }
    }
  }));
  schedulePoll();
}
