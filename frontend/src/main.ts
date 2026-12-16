import './styles.css';
import { renderLibrarySection, bindLibrarySection, refreshLibrary } from './library';

type Json = Record<string, any>;
type Component = { id: string; label: string; molecular_weight_kg_kmol: number };
type Parameters = Record<string, number | string>;
type ProfilePoint = { position_m: number; time_s: number; temperature_c: number; pressure_bar: number; ethylene_yield_pct: number; propylene_yield_pct: number };
type Prediction = { parameters: Parameters; composition: Json; metrics: Json; products: { species: string; label: string; yield_pct: number }[]; profile: ProfilePoint[]; balance: Json; solver: Json; warnings: string[]; [key: string]: any };
type Catalog = { defaults: Parameters; default_composition: Record<string, number>; bounds: Record<string, { min: number; max: number }>; feed_components: Component[]; mechanism: Json; limitations: string[] };

const defaults: Parameters = { inlet_temperature_c: 700, cot_c: 850, pressure_bar: 1.01325, pressure_drop_bar: 0, steam_ratio: .6, residence_time_s: .25, feed_rate_kg_h: 1000, tube_diameter_m: .08, coil_length_m: 65.2441, reactor_basis: 'residence_time' };
const initialComposition: Record<string, number> = { NC5H12: 10, NC6H14: 30, NC7H16: 35, NC8H18: 0, cC6H12: 15, C6H5CH3: 10, C6H6: 0, C6H12: 0 };
const state = {
  params: { ...defaults }, composition: { ...initialComposition }, catalog: null as Catalog | null,
  result: null as Prediction | null, baseline: null as Prediction | null, report: null as Json | null,
  firstCatalog: null as Json | null, firstResult: null as Json | null,
  error: '', firstError: '', sweepError: '', reportError: '', busy: false, firstBusy: false, sweepBusy: false,
  sweepVariable: 'cot_c', sweepValues: '800, 825, 850, 875, 900', sweep: null as Json | null,
  lastCalculated: '', firstParams: { temperature_c: 850, volume_m3: .1, volumetric_flow_m3_s: .5 } as Json,
};

const app = document.querySelector<HTMLDivElement>('#app')!;
const escape = (value: unknown) => String(value ?? '').replace(/[&<>"']/g, ch => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[ch]!));
const finite = (value: unknown): value is number => typeof value === 'number' && Number.isFinite(value);
const fixed = (value: unknown, digits = 2) => finite(value) ? value.toLocaleString('en-US', { minimumFractionDigits: digits, maximumFractionDigits: digits }) : '—';
const scientific = (value: unknown, digits = 4) => finite(value) ? value === 0 ? '0' : value.toExponential(digits) : '—';
const icon = (name: string) => {
  const paths: Record<string, string> = {
    download: '<path d="M12 3v12m-4-4 4 4 4-4M5 16v4h14v-4"/>',
    play: '<path d="m8 5 11 7-11 7z"/>',
    compare: '<path d="M5 5h5v14H5zM14 10h5v9h-5zM5 3v0M14 3v0"/>',
    info: '<circle cx="12" cy="12" r="9"/><path d="M12 11v6m0-10v.1"/>',
    check: '<path d="m5 12 4 4L19 6"/>',
    reset: '<path d="M4 10a8 8 0 1 1 1 8M4 4v6h6"/>',
    flask: '<path d="M9 3h6m-5 0v7L4 20h16l-6-10V3M7 15h10"/>',
  };
  return `<svg class="icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${paths[name] || paths.info}</svg>`;
};

async function request(path: string, body?: unknown): Promise<Json> {
  const controller = new AbortController();
  const timeout = window.setTimeout(() => controller.abort(), 70000);
  try {
    const response = await fetch(path, { method: body === undefined ? 'GET' : 'POST', headers: body === undefined ? {} : { 'Content-Type': 'application/json' }, body: body === undefined ? undefined : JSON.stringify(body), signal: controller.signal });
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

const calculationBusy = () => state.busy || state.firstBusy || state.sweepBusy;

function inputSignature(params: Parameters, composition: Record<string, number>) {
  return JSON.stringify({
    parameters: Object.fromEntries(Object.entries(params).sort(([a], [b]) => a.localeCompare(b))),
    composition: Object.fromEntries(Object.entries(composition).filter(([, value]) => value > 0).sort(([a], [b]) => a.localeCompare(b))),
  });
}

function resultIsStale() {
  return state.result !== null && inputSignature(state.params, state.composition) !== inputSignature(state.result.parameters, state.result.composition);
}

function resultStatus() {
  return state.busy ? '실제 반응 메커니즘으로 적분 중' : resultIsStale() ? '입력이 바뀌었습니다 · 아래는 이전 계산 결과' : state.result ? '계산 완료 · 질량수지 확인' : '운전 조건 입력 후 계산';
}

function updateResultStatus() {
  const node = document.querySelector('#result-status');
  if (node) {
    node.classList.toggle('pending', !state.result || state.busy || resultIsStale());
    node.innerHTML = `<i></i>${escape(resultStatus())}`;
  }
}

function parameterField(key: string, label: string, unit: string, help = '') {
  const range = state.catalog?.bounds[key];
  const disabled = calculationBusy() || !state.catalog || key === 'residence_time_s' && state.params.reactor_basis === 'fixed_geometry' || key === 'coil_length_m' && state.params.reactor_basis !== 'fixed_geometry';
  return `<div class="field"><label class="field-label" for="${key}">${label}<small>${unit}</small></label><input id="${key}" name="${key}" data-param="${key}" type="number" value="${escape(state.params[key])}" step="any" ${range ? `min="${range.min}" max="${range.max}"` : ''} ${disabled ? 'disabled' : ''} required />${help ? `<p class="field-help">${help}</p>` : ''}</div>`;
}

function controls() {
  const components = state.catalog?.feed_components || Object.keys(initialComposition).map(id => ({ id, label: id }));
  const total = Object.values(state.composition).reduce((sum, value) => sum + value, 0);
  return `<section class="panel" id="conditions"><div class="panel-head"><div><h2>운전 조건</h2><small>OPERATING CONDITIONS</small></div><span class="panel-tag">INPUT</span></div>
  <form id="conditions-form" class="conditions"><div class="conditions-fields">
    <div class="field"><label class="field-label" for="reactor_basis">반응기 계산 기준</label><select id="reactor_basis" data-param="reactor_basis" ${calculationBusy() || !state.catalog ? 'disabled' : ''}><option value="residence_time" ${state.params.reactor_basis === 'residence_time' ? 'selected' : ''}>체류시간 고정 · 코일 길이 계산</option><option value="fixed_geometry" ${state.params.reactor_basis === 'fixed_geometry' ? 'selected' : ''}>코일 형상 고정 · 체류시간 계산</option></select><p class="field-help">${state.params.reactor_basis === 'fixed_geometry' ? '같은 코일에서 유량을 바꾸면 실제 체류시간과 수율이 달라집니다.' : '시간을 고정하면 유량 변경 시 수율이 같고, 필요한 길이가 달라질 수 있습니다.'}</p></div>
    <div class="field-pair">${parameterField('inlet_temperature_c', '입구 온도', '°C')}${parameterField('cot_c', '출구 온도 · COT', '°C')}</div>
    <div class="field-pair">${parameterField('pressure_bar', '출구 절대압력', 'bar(a)')}${parameterField('pressure_drop_bar', '입구 → 출구 압력차', 'bar')}</div>
    <div class="field-pair">${parameterField('steam_ratio', '스팀 / 건조 원료', 'kg/kg')}${parameterField('residence_time_s', '실제 체류시간', 's')}</div>
    ${parameterField('feed_rate_kg_h', '건조 원료 유량', 'kg/h')}
    <div class="field-pair">${parameterField('tube_diameter_m', '관 내경', 'm')}${parameterField('coil_length_m', '코일 길이', 'm')}</div>
  </div><div class="form-divider"></div><div class="form-label"><span>원료 대리성분 조성</span><span>건조 질량 %</span></div><div class="composition-grid">${components.map(component => `<label class="composition-field" title="${escape(component.label)}"><span>${escape(shortSpecies(component.id))}</span><input data-species="${escape(component.id)}" aria-label="${escape(component.label)} 질량 백분율" type="number" min="0" max="100" step="any" value="${escape(state.composition[component.id] || 0)}" ${calculationBusy() || !state.catalog ? 'disabled' : ''} required /></label>`).join('')}</div>
  <div id="composition-total" class="composition-total ${Math.abs(total - 100) > 1e-6 ? 'invalid' : ''}"><span>합계 · 자동 정규화 없음</span><strong>${fixed(total, 1)}%</strong></div>
  <button class="button primary submit" type="submit" ${calculationBusy() || !state.catalog ? 'disabled' : ''}>${state.busy ? '<span class="spin"></span>반응기 수치 적분 중…' : icon('play') + '수율 계산하기'}</button><p class="form-note">Cantera 상세 반응속도 · PFR 물질수지</p></form></section>`;
}

function shortSpecies(name: string) {
  return ({ NC5H12: 'n-C5', NC6H14: 'n-C6', NC7H16: 'n-C7', NC8H18: 'n-C8', cC6H12: 'cyclo-C6', C6H5CH3: 'Toluene', C6H6: 'Benzene', C6H12: '1-Hexene' } as Record<string, string>)[name] || name;
}

function kpi(title: string, value: unknown, unit: string, sub: string, key?: string) {
  const base = key && state.baseline?.metrics[key];
  const diff = finite(value) && finite(base) ? value - base : null;
  return `<div class="kpi"><span class="kpi-title">${title}</span><div class="kpi-value">${fixed(value)}<small>${unit}</small></div><div class="kpi-sub">${diff !== null ? `<span class="delta ${diff < 0 ? 'negative' : ''}">기준 대비 ${diff > 0 ? '+' : ''}${fixed(diff)} ${key === 'pe_ratio' ? '' : '%p'}</span>` : sub}</div></div>`;
}

function profileChart() {
  const points = state.result?.profile || [];
  if (points.length < 2) return '<div class="empty-chart">계산 후 코일 내부 수율이 표시됩니다.</div>';
  const width = 450, height = 225, left = 40, top = 15, right = 17, bottom = 35;
  const plotW = width - left - right, plotH = height - top - bottom;
  const last = points[points.length - 1].position_m;
  const maxYield = Math.max(10, ...points.flatMap(point => [point.ethylene_yield_pct, point.propylene_yield_pct]).filter(finite));
  const yMax = Math.ceil(maxYield / 10) * 10;
  const x = (value: number) => left + value / (last || 1) * plotW;
  const y = (value: number) => top + (1 - value / yMax) * plotH;
  const line = (key: 'ethylene_yield_pct' | 'propylene_yield_pct') => points.filter(point => finite(point.position_m) && finite(point[key])).map(point => `${x(point.position_m).toFixed(2)},${y(point[key]).toFixed(2)}`).join(' ');
  const horizontal = [0, .25, .5, .75, 1].map(fraction => `<line x1="${left}" y1="${y(yMax * fraction)}" x2="${width - right}" y2="${y(yMax * fraction)}" stroke="#e9eee1" stroke-dasharray="3 4"/><text x="${left - 9}" y="${y(yMax * fraction) + 3}" text-anchor="end">${fixed(yMax * fraction, 0)}</text>`).join('');
  const vertical = [0, .25, .5, .75, 1].map(fraction => `<text x="${x(last * fraction)}" y="${height - 16}" text-anchor="middle">${fixed(last * fraction, last < 1 ? 2 : 1)}</text>`).join('');
  return `<svg class="chart-svg" viewBox="0 0 ${width} ${height}" role="img" aria-label="코일 위치에 따른 계산 에틸렌과 프로필렌 질량 수율"><text x="${left}" y="8">wt%</text>${horizontal}${vertical}<polyline data-series="ethylene" points="${line('ethylene_yield_pct')}" fill="none" stroke="#214e38" stroke-width="2.5" stroke-linejoin="round"/><polyline data-series="propylene" points="${line('propylene_yield_pct')}" fill="none" stroke="#a9bc74" stroke-width="2.5" stroke-linejoin="round"/><text x="${width - right}" y="${height - 1}" text-anchor="end">코일 위치 (m)</text></svg><div class="chart-legend"><span><i></i>에틸렌</span><span><i></i>프로필렌</span></div>`;
}

function productBars() {
  const products = state.result?.products || [];
  if (!products.length) return '<div class="empty-chart">생성물 질량 수율을 계산해 보세요.</div>';
  const rows = products.filter(row => finite(row.yield_pct)).slice(0, 6);
  const maximum = Math.max(1, ...rows.map(row => row.yield_pct));
  return rows.map(row => `<div class="bar-row"><div class="bar-label"><span>${escape(row.label || row.species)}</span><b>${fixed(row.yield_pct)} <small>wt%</small></b></div><div class="bar-track"><div class="bar-fill" style="width:${Math.max(0, row.yield_pct) / maximum * 100}%"></div></div></div>`).join('') + '<p class="chart-caption">생성 성분 질량 / 건조 원료 유입 질량 × 100</p>';
}

function results() {
  const metrics = state.result?.metrics || {};
  const balance = state.result?.balance || {};
  return `<div class="results" id="results"><div class="result-header"><span id="result-status" class="status ${!state.result || state.busy || resultIsStale() ? 'pending' : ''}"><i></i>${resultStatus()}</span><span>${state.lastCalculated ? `${escape(state.lastCalculated)} · ${fixed(state.result?.solver.runtime_s, 2)} s` : 'DRY FEED MASS BASIS'}</span></div>
  <div class="kpis">${kpi('에틸렌 · C₂H₄', metrics.ethylene_yield_pct, 'wt%', '건조 원료 기준', 'ethylene_yield_pct')}${kpi('프로필렌 · C₃H₆', metrics.propylene_yield_pct, 'wt%', '건조 원료 기준', 'propylene_yield_pct')}${kpi('원료 성분 소실률', metrics.conversion_pct, '%', '유입 대리성분 합계 기준', 'conversion_pct')}${kpi('P / E 비', metrics.pe_ratio, '', '프로필렌 / 에틸렌 질량비', 'pe_ratio')}</div>
  <div class="charts"><section class="panel"><div class="panel-head"><div><h2>생성물 수율</h2><small>PRODUCT DISTRIBUTION</small></div><span class="panel-tag">wt%</span></div><div class="chart-body">${productBars()}</div></section><section class="panel"><div class="panel-head"><div><h2>코일 내부 수율 변화</h2><small>CALCULATED AXIAL PROFILE</small></div><span class="panel-tag">PFR</span></div><div class="chart-body">${profileChart()}</div></section></div>
  <div class="balances"><div class="balance"><span>실제 체류시간</span><strong>${fixed(metrics.actual_residence_time_s, 4)}<small>s</small></strong></div><div class="balance"><span>계산 코일 길이</span><strong>${fixed(metrics.coil_length_m, 3)}<small>m</small></strong></div><div class="balance"><span>습식 질량수지 오차</span><strong>${scientific(balance.mass_balance_error_pct ?? metrics.mass_balance_error_pct, 2)}<small>%</small></strong></div><div class="balance"><span>전체 습식 출구 유량</span><strong>${fixed(balance.wet_outlet_mass_kg_h, 1)}<small>kg/h</small></strong></div></div>
  <section class="panel"><div class="panel-head"><div><h2>계산 범위와 해석</h2><small>MODEL ASSUMPTIONS</small></div>${icon('info')}</div><div class="section-body"><ul class="warning-list"><li>JetSurF 상세 반응에는 일차 분해·이차 반응·라디칼·역반응이 포함됩니다.</li><li>이상기체로 스팀을 포함한 농도와 반응 중 부피 팽창을 계산합니다. 온도·압력은 지정 프로파일이며 벽 열전달·운동량 수지의 연립해가 아닙니다.</li><li>원본 반응속도 자료의 기준 압력은 약 1 atm입니다. 압력을 바꾼 결과가 해당 조건에서 실험 검증됐다는 뜻은 아닙니다.</li><li>실제 나프타 공정과 짝지어진 검증 자료가 없어 현장 정확도·MAE를 제시하지 않습니다.</li>${(state.result?.warnings || []).map(message => `<li>${escape(message)}</li>`).join('')}</ul></div></section>
  </div>`;
}

function learnedEstimatePanel() {
  const estimate = state.result?.learned_estimate;
  if (!state.result) return '';
  if (estimate?.status !== 'applied') return `<p class="note" id="learned-estimate-status">현재 표시 수율은 원본 PFR 계산입니다. 실측 학습 모델이 없거나 현재 조건에 적용되지 않습니다. 아래 라이브러리에서 실측자료와 학습 상태를 확인할 수 있습니다.</p>`;
  const learned = estimate.estimated_yields;
  return `<section class="panel section" id="learned-estimate"><div class="panel-head"><div><h2>실측 학습 보정 수율</h2><small>MEASURED RESIDUAL ESTIMATE · 별도 결과</small></div><span class="panel-tag">${escape(estimate.model_id)}</span></div><div class="section-body"><div class="first-order-grid"><div class="first-order-value"><span>에틸렌 보정 추정 · wt%</span><strong>${fixed(learned.ethylene_yield_pct)}</strong></div><div class="first-order-value"><span>프로필렌 보정 추정 · wt%</span><strong>${fixed(learned.propylene_yield_pct)}</strong></div></div><p class="note">위 PFR 수율·성분 프로파일·질량수지는 원본 계산입니다. 이 두 생성물의 실측 보정 추정은 별도이며, 실측 캠페인 검증을 통과하고 학습 조건 범위에 맞을 때 표시합니다. 전체 성분의 보정 질량수지를 계산한 결과는 아닙니다.</p></div></section>`;
}

const sweepLabels: Record<string, string> = { cot_c: '출구 온도 · °C', steam_ratio: '스팀 비 · kg/kg', pressure_bar: '출구 절대압력 · bar(a)', feed_rate_kg_h: '건조 원료 유량 · kg/h', residence_time_s: '체류시간 · s' };

function sweepSection() {
  const rows = state.sweep?.results || state.sweep?.points || [];
  return `<section class="panel section" id="sensitivity"><div class="panel-head"><div><h2>조건을 바꾸며 비교하기</h2><small>ONE VARIABLE AT A TIME</small></div><span class="panel-tag">SENSITIVITY</span></div><div class="section-body"><form id="sweep-form" class="inline-form"><div class="field"><label class="field-label" for="sweep-variable">비교할 변수</label><select id="sweep-variable" ${calculationBusy() || !state.catalog ? 'disabled' : ''}>${Object.entries(sweepLabels).map(([key, label]) => `<option value="${key}" ${state.sweepVariable === key ? 'selected' : ''}>${label}</option>`).join('')}</select></div><div class="field"><label class="field-label" for="sweep-values">비교값 · 쉼표로 구분</label><input id="sweep-values" value="${escape(state.sweepValues)}" ${calculationBusy() || !state.catalog ? 'disabled' : ''} required /></div><button class="button primary" type="submit" ${calculationBusy() || !state.catalog ? 'disabled' : ''}>${state.sweepBusy ? '<span class="spin"></span>조건별 계산 중…' : '조건 비교 실행'}</button></form><p class="note">현재 입력한 조성과 나머지 조건을 고정합니다. 유량의 영향을 보려면 <strong>코일 형상 고정</strong> 기준을 선택하세요. 실행하지 못한 지점은 0 수율로 표시하지 않습니다.</p>${state.sweepError ? `<p class="error" role="alert">${escape(state.sweepError)}</p>` : ''}${rows.length ? `<div class="table-wrap"><table><thead><tr><th>${escape(sweepLabels[state.sweep?.variable || state.sweepVariable] || state.sweepVariable)}</th><th>에틸렌 · wt%</th><th>프로필렌 · wt%</th><th>체류시간 · s</th><th>상태</th></tr></thead><tbody>${rows.map((row: Json) => { const metrics = row.metrics || row.result?.metrics || row; return `<tr><td>${fixed(row.value ?? row.parameter_value ?? row[state.sweepVariable], 3)}</td><td>${fixed(metrics.ethylene_yield_pct)}</td><td>${fixed(metrics.propylene_yield_pct)}</td><td>${fixed(metrics.actual_residence_time_s, 4)}</td><td>${escape(row.error || row.message || row.status || (finite(metrics.ethylene_yield_pct) ? '완료' : '미계산'))}</td></tr>`; }).join('')}</tbody></table></div>` : ''}</div></section>`;
}

function firstOrderSection() {
  const result = state.firstResult;
  const numerical = result?.numerical_conversion_pct ?? result?.conversion_numeric_pct ?? result?.conversion?.numerical_pct;
  const analytic = result?.analytical_conversion_pct ?? result?.conversion_analytic_pct ?? result?.conversion?.analytical_pct;
  const error = result?.absolute_error_pp ?? result?.conversion_error_pp ?? result?.comparison?.absolute_error_pp;
  const rate = result?.rate_constant_per_s;
  const reaction = result?.reaction?.equation ?? state.firstCatalog?.default_reaction?.equation ?? state.firstCatalog?.reaction?.equation;
  const fields = [['temperature_c', '반응 온도', '°C'], ['volume_m3', '반응기 부피', 'm³'], ['volumetric_flow_m3_s', '일정 부피유량', 'm³/s']].map(([key, label, unit]) => {
    const range = state.firstCatalog?.bounds?.[key];
    return `<div class="field"><label class="field-label" for="fo-${key}">${label}<small>${unit}</small></label><input id="fo-${key}" data-first-param="${key}" type="number" value="${escape(state.firstParams[key])}" step="any" ${range ? `min="${range.min}" max="${range.max}"` : ''} ${calculationBusy() || !state.firstCatalog ? 'disabled' : ''} required /></div>`;
  }).join('');

  return `<section class="panel section" id="first-order"><div class="panel-head"><div><h2>일차 반응 해석해로 계산 검산</h2><small>ISOLATED ANALYTICAL VERIFICATION</small></div><span class="panel-tag">${result ? result.passed ? 'PASSED' : 'CHECK' : 'VERIFICATION'}</span></div><div class="section-body"><p class="note" style="margin-top:0">문헌의 단일 정반응만 분리해 온도와 부피유량을 일정하게 둡니다. 전체 나프타 생성물 수율 모델의 정확도 검증과 구분합니다.</p><form id="first-order-form" class="inline-form" style="margin-top:15px">${fields}<button class="button" type="submit" ${calculationBusy() || !state.firstCatalog ? 'disabled' : ''}>${state.firstBusy ? '<span class="spin"></span>검산 중…' : icon('check') + '해석해 대조'}</button></form>${state.firstError ? `<p class="error" role="alert" style="margin-top:15px">${escape(state.firstError)}</p>` : ''}<div class="equation">k(T) = A · Tᵇ · exp(−Eₐ / RT)　 &nbsp; τ = V / Q　 &nbsp; X = 1 − exp(−kτ)${reaction ? `<br/>${escape(reaction)}` : ''}</div>${result ? `<p id="first-result-context" class="note">표시된 검산: ${fixed(result.parameters?.temperature_c)} °C · V = ${fixed(result.parameters?.volume_m3, 6)} m³ · Q = ${fixed(result.parameters?.volumetric_flow_m3_s, 6)} m³/s</p><div class="first-order-grid"><div class="first-order-value"><span>속도상수 k(T) · s⁻¹</span><strong>${scientific(rate, 5)}</strong></div><div class="first-order-value"><span>수치적분 전환율 · %</span><strong>${fixed(numerical, 8)}</strong></div><div class="first-order-value"><span>해석해 전환율 · %</span><strong>${fixed(analytic, 8)}</strong></div><div class="first-order-value"><span>절대 차이 · %p</span><strong>${scientific(error, 3)}</strong></div></div><div class="source-line"><span>원문 계수: A = ${scientific(result.reaction?.A_per_s)} s⁻¹·K⁻ᵇ, b = ${fixed(result.reaction?.b, 2)}, Eₐ = ${fixed(result.reaction?.Ea_j_mol, 3)} J/mol</span><button class="button" id="first-export" type="button">${icon('download')}검산 JSON</button></div>` : ''}</div></section>`;
}

function experimentalSection() {
  const report = state.report;
  const completed = report?.status === 'completed_out_of_domain_diagnostic';
  const rows: Json[] = completed ? (report.results || []).filter((row: Json) => row.mechanism_variant === 'original' && row.used_for_reactive_error_summary) : [];
  return `<section class="panel section" id="experimental"><div class="panel-head"><div><h2>공개 실험과 예측값 비교</h2><small>MEASURED DATA · DOMAIN CHECK</small></div><span class="panel-tag">${completed ? 'REVIEWED' : 'PENDING'}</span></div><div class="section-body"><p class="note" style="margin-top:0"><strong>톨루엔 / Ar 열분해 · 실제 나프타 / 스팀과 다른 조건</strong><br/>40 mbar, 톨루엔 5 mol% / Ar 95 mol% 실험의 2차 디지타이징 자료입니다. 원문의 최고 온도는 출구 COT와 다르며, 실제 공간 온도 프로파일을 사용합니다.</p>${completed ? `<div class="first-order-grid"><div class="first-order-value"><span>검토한 양수 관측</span><strong>${report.source_review?.verified_positive_points ?? '—'} 점</strong></div><div class="first-order-value"><span>온도 프로파일 정확히 일치</span><strong>${report.matched_observations} 점</strong></div><div class="first-order-value"><span>반응성 성분 비교</span><strong>${report.reactive_observations} 점</strong></div><div class="first-order-value"><span>온도 미일치로 제외</span><strong>${report.unmatched_observations_excluded} 점</strong></div></div><div class="table-wrap"><table><thead><tr><th>최고 온도</th><th>성분</th><th>관측 몰분율</th><th>원본 예측 몰분율</th><th>절대 오차</th></tr></thead><tbody>${rows.map(row => `<tr><td>${row.temperature_k} K</td><td>${escape(row.species)}</td><td>${scientific(row.mole_fraction)}</td><td>${scientific(row.predicted_mole_fraction)}</td><td>${scientific(row.absolute_error_mole_fraction)}</td></tr>`).join('')}</tbody></table></div>${rows.some(row => row.species === 'C2H4' && row.predicted_mole_fraction < row.mole_fraction / 10) ? '<p class="notice">이 조건의 미량 에틸렌 한 점에서 큰 과소예측이 확인됐습니다. 관측값과의 차이를 공개하고 추가 검증이 필요한 범위를 표시합니다.</p>' : ''}<p class="note">Ar는 반응 오차에서 제외합니다. 불명확한 0·결측 ${report.ambiguous_zero_or_missing_excluded}개를 가상 수율로 채우지 않았습니다. <strong>계수 피팅·자동 모델 교체를 수행하지 않았으며, 이 자료로 현장 정확도를 주장하지 않습니다.</strong></p><div class="source-line"><button class="button" id="experimental-export" type="button">${icon('download')}실험 비교 JSON</button><a href="https://doi.org/10.1016/j.combustflame.2014.07.009" target="_blank" rel="noreferrer">Yuan et al. (2015) ↗</a></div>` : `<p class="notice">${escape(state.reportError || report?.message || '검토된 실험 비교 보고서를 아직 불러오지 못했습니다. 실제 비교를 완료하기 전 정확도 점수를 표시하지 않습니다.')}</p>`}</div></section>`;
}

function render() {
  const mechanism = state.catalog?.mechanism;
  app.innerHTML = `<div class="shell"><aside class="sidebar"><a class="brand" href="#" style="text-decoration:none"><span class="brand-mark">∿</span><span>FLOWLAB<small>REACTION WORKBENCH</small></span></a><div class="nav-label">WORKSPACE</div><nav><a class="nav-link active" href="#conditions"><span class="nav-dot"></span>나프타 스팀 크래킹</a><a class="nav-link" href="#sensitivity"><span class="nav-dot"></span>조건별 비교</a><a class="nav-link" href="#first-order"><span class="nav-dot"></span>계산식 검산</a><a class="nav-link" href="#experimental"><span class="nav-dot"></span>공개 실험 비교</a><a class="nav-link" href="#data-library"><span class="nav-dot"></span>자료 라이브러리 · 학습</a></nav><div class="sidebar-bottom"><strong>DETAILED KINETICS</strong>${mechanism ? `${escape(mechanism.species)} species · ${escape(mechanism.reactions)} reactions` : 'JetSurF 2.0 · Cantera'}<br/>수치 계산과 실측 검증을 구분합니다.</div></aside><main><div class="topbar"><div class="breadcrumb"><span>공정 모델링</span><span>/</span><strong>나프타 수율 예측</strong></div><span class="version">PFR WORKBENCH · v1.0</span></div><header class="heading"><div><span class="eyebrow">NAPHTHA STEAM CRACKING</span><h1>운전 조건에서, 생성물 수율까지.</h1><p>원료 조성과 분해 조건을 바꾸며 에틸렌·프로필렌 수율을 살펴보세요.</p></div><div class="heading-actions"><button class="button" id="set-baseline" ${!state.result || calculationBusy() ? 'disabled' : ''}>${icon('compare')}${state.baseline ? '기준 결과 다시 저장' : '현재 결과를 기준으로'}</button><button class="button" id="export-result" ${!state.result ? 'disabled' : ''}>${icon('download')}결과 내보내기</button></div></header><div class="scope-note">${icon('flask')}<span><b>공정 검토용 계산 모델</b> · 실험으로 검증된 공장 수율 예측기는 아닙니다. 실제 반응속도와 성분별 물질수지를 수치 적분합니다.</span></div>${state.error ? `<div class="error" role="alert">${escape(state.error)}</div>` : ''}<div class="workspace">${controls()}${results()}</div>${learnedEstimatePanel()}${sweepSection()}${firstOrderSection()}${experimentalSection()}${renderLibrarySection()}<footer class="footer"><span>JetSurF 2.0 · Cantera · 이상기체 PFR<br/>온도·압력 지정 프로파일 / 건조 원료 질량 수율</span><span>새 작업공간에 핵심 나프타 계산을 재구성한 버전입니다.<br/>이전 EVA·밀도·일반 수율 보관 화면은 포함되지 않습니다.</span></footer></main></div>`;
  bind();
}

function compositionPayload() { return Object.entries(state.composition).map(([species, weight_pct]) => ({ species, weight_pct })); }

function bind() {
  document.querySelector<HTMLFormElement>('#conditions-form')!.addEventListener('submit', event => { event.preventDefault(); void predict(); });
  document.querySelectorAll<HTMLInputElement | HTMLSelectElement>('[data-param]').forEach(input => input.addEventListener('change', () => {
    const key = input.dataset.param!;
    state.params[key] = input instanceof HTMLSelectElement ? input.value : Number(input.value);
    if (key === 'reactor_basis') render(); else updateResultStatus();
  }));
  document.querySelectorAll<HTMLInputElement>('[data-species]').forEach(input => input.addEventListener('input', () => {
    state.composition[input.dataset.species!] = Number(input.value);
    const total = Object.values(state.composition).reduce((sum, value) => sum + value, 0);
    const totalNode = document.querySelector('#composition-total')!;
    totalNode.classList.toggle('invalid', Math.abs(total - 100) > 1e-6);
    totalNode.querySelector('strong')!.textContent = `${fixed(total, 1)}%`;
    updateResultStatus();
  }));
  document.querySelector('#set-baseline')!.addEventListener('click', () => { if (state.result) { state.baseline = structuredClone(state.result); render(); } });
  document.querySelector('#export-result')!.addEventListener('click', () => { if (state.result) download({ ...state.result, ...(state.baseline ? { comparison_baseline: state.baseline } : {}) }, 'naphtha-pfr-result.json'); });
  document.querySelector<HTMLSelectElement>('#sweep-variable')!.addEventListener('change', event => {
    state.sweepVariable = (event.target as HTMLSelectElement).value;
    state.sweepValues = ({ cot_c: '800, 825, 850, 875, 900', steam_ratio: '0.3, 0.45, 0.6, 0.75, 0.9', pressure_bar: '1.01325, 1.5, 2', feed_rate_kg_h: '750, 1000, 1250, 1500', residence_time_s: '0.1, 0.2, 0.3, 0.4' } as Record<string, string>)[state.sweepVariable];
    document.querySelector<HTMLInputElement>('#sweep-values')!.value = state.sweepValues;
  });
  document.querySelector<HTMLInputElement>('#sweep-values')!.addEventListener('input', event => { state.sweepValues = (event.target as HTMLInputElement).value; });
  document.querySelector('#sweep-form')!.addEventListener('submit', event => { event.preventDefault(); void sweep(); });
  document.querySelectorAll<HTMLInputElement>('[data-first-param]').forEach(input => input.addEventListener('change', () => { state.firstParams[input.dataset.firstParam!] = Number(input.value); const notice = document.querySelector('#first-result-context'); if (notice && state.firstResult) notice.textContent = '입력이 바뀌었습니다. 아래는 이전 검산 결과입니다. 다시 검산해 주세요.'; }));
  document.querySelector('#first-order-form')!.addEventListener('submit', event => { event.preventDefault(); void firstOrder(); });
  document.querySelector('#first-export')?.addEventListener('click', () => download(state.firstResult, 'first-order-verification.json'));
  document.querySelector('#experimental-export')?.addEventListener('click', () => download(state.report, 'experimental-comparison.json'));
  bindLibrarySection({ onLoadCase(payload) {
    if (calculationBusy()) { state.error = '현재 계산이 끝난 뒤 보존한 조건을 불러오세요.'; render(); return; }
    state.params = { ...defaults, ...payload.parameters };
    state.composition = { ...Object.fromEntries(Object.keys(initialComposition).map(name => [name, 0])), ...payload.composition };
    state.error = ''; render(); document.querySelector('#conditions')?.scrollIntoView({ behavior: 'smooth' });
  } });
}

function download(value: unknown, name: string) {
  const url = URL.createObjectURL(new Blob([JSON.stringify(value, null, 2)], { type: 'application/json' }));
  const link = document.createElement('a'); link.href = url; link.download = name; link.click(); window.setTimeout(() => URL.revokeObjectURL(url), 1000);
}

async function predict() {
  if (calculationBusy() || !state.catalog) return;
  const total = Object.values(state.composition).reduce((sum, value) => sum + value, 0);
  if (!Number.isFinite(total) || Math.abs(total - 100) > 1e-6) { state.error = `원료 질량 조성 합계가 100%여야 합니다. 현재 합계: ${fixed(total, 3)}%.`; render(); return; }
  state.busy = true; state.error = ''; render();
  try { state.result = await request('/api/cracking/predict', { parameters: state.params, composition: compositionPayload() }) as Prediction; state.lastCalculated = new Date().toLocaleTimeString('ko-KR', { hour: '2-digit', minute: '2-digit', second: '2-digit', hour12: false }); }
  catch (error) { state.error = error instanceof Error ? error.message : String(error); }
  finally { state.busy = false; render(); void refreshLibrary(); }
}

async function sweep() {
  if (calculationBusy() || !state.catalog) return;
  const tokens = state.sweepValues.split(',').map(value => value.trim());
  const values = tokens.map(Number);
  if (tokens.some(value => value === '') || values.some(value => !Number.isFinite(value)) || values.length < 2 || values.length > 7) { state.sweepError = '유효한 숫자를 쉼표로 구분해 2~7개 입력해 주세요. 빈 값은 허용되지 않습니다.'; render(); return; }
  state.sweepBusy = true; state.sweepError = ''; render();
  try { state.sweep = await request('/api/cracking/sweep', { parameters: state.params, composition: compositionPayload(), variable: state.sweepVariable, values }); }
  catch (error) { state.sweepError = error instanceof Error ? error.message : String(error); }
  finally { state.sweepBusy = false; render(); void refreshLibrary(); }
}

async function firstOrder() {
  if (calculationBusy() || !state.firstCatalog) return;
  state.firstBusy = true; state.firstError = ''; render();
  try { state.firstResult = await request('/api/cracking/verification/first-order', { parameters: state.firstParams }); }
  catch (error) { state.firstError = error instanceof Error ? error.message : String(error); }
  finally { state.firstBusy = false; render(); void refreshLibrary(); }
}

async function start() {
  render();
  void refreshLibrary();
  const responses = await Promise.allSettled([request('/api/cracking/catalog'), request('/api/cracking/verification/first-order/catalog'), request('/api/cracking/experimental-validation')]);
  if (responses[0].status === 'fulfilled') {
    state.catalog = responses[0].value as Catalog;
    state.params = { ...defaults, ...state.catalog.defaults };
    state.composition = { ...state.catalog.default_composition };
  } else state.error = responses[0].reason instanceof Error ? responses[0].reason.message : '모델 정보를 읽지 못했습니다.';
  if (responses[1].status === 'fulfilled') { state.firstCatalog = responses[1].value; state.firstParams = { ...state.firstParams, ...responses[1].value.defaults }; }
  if (responses[2].status === 'fulfilled') state.report = responses[2].value;
  else state.reportError = '공개 실험 비교 보고서를 불러오지 못했습니다.';
  render();
  if (state.catalog) await predict();
}
void start();
