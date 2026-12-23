/**
 * Modern 21st-century chemical engineering workbench modules:
 * - Full HMB utilities & Excel UTF-8 BOM CSV export
 * - Design Spec / ADJUST reverse solver with feasibility envelope & diagnostics
 * - 2D Case Study operating-window heatmap (click-to-load cell into R-101)
 * - Recycle + Purge tear-stream loop studio with purge trade-off SVG chart
 * - Git-like Scenario Snapshot A/B Diff Board (localStorage persisted + Python/cURL snippets)
 * - Ctrl+K / Cmd+K Quick Command Palette (replaces legacy 200-node simulation trees)
 */

export type Json = Record<string, any>;

export type PinnedScenario = {
  id: string;
  label: string;
  pinned_at: string;
  product_id: string;
  product_name_ko: string;
  formula: string;
  model_id: string;
  model_short_name: string;
  reactor_type: string;
  parameters: Record<string, number | string>;
  composition: Record<string, number>;
  primary_key: string;
  primary_label: string;
  primary_value: number;
  primary_unit: string;
  conversion_value: number | null;
  conversion_label: string;
  heat_duty_mw: number | null;
  heat_duty_mj_batch: number | null;
  is_batch: boolean;
  specific_gj_per_t: number | null;
  feed_to_product_t_per_t: number | null;
  annual_kt_yr: number | null;
  direct_co2_kg_per_t: number | null;
  heat_duty_method: string;
  calibrated_value: number | null;
  calibrated_version: number | null;
};

const esc = (v: unknown) =>
  String(v ?? '').replace(/[&<>"']/g, ch => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[ch]!));
const fin = (v: unknown): v is number => typeof v === 'number' && Number.isFinite(v);
const fmt = (v: unknown, d = 2) =>
  fin(v) ? v.toLocaleString('en-US', { minimumFractionDigits: d, maximumFractionDigits: d }) : '—';
const sci = (v: unknown, d = 2) => (fin(v) ? (v === 0 ? '0' : v.toExponential(d)) : '—');

export function downloadCsv(
  filename: string,
  headers: string[],
  rows: (string | number | null | undefined)[][],
): void {
  const quote = (cell: string | number | null | undefined) => {
    const s = cell === null || cell === undefined ? '' : String(cell);
    return /[",\n\r]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s;
  };
  // UTF-8 BOM guarantees Korean characters open cleanly in Microsoft Excel without mojibake.
  const csv = '\uFEFF' + [headers.map(quote).join(','), ...rows.map(r => r.map(quote).join(','))].join('\r\n');
  const url = URL.createObjectURL(new Blob([csv], { type: 'text/csv;charset=utf-8;' }));
  const a = document.createElement('a');
  a.href = url;
  a.download = filename;
  a.click();
  window.setTimeout(() => URL.revokeObjectURL(url), 1000);
}

export async function copyToClipboard(text: string): Promise<boolean> {
  try {
    await navigator.clipboard.writeText(text);
    return true;
  } catch {
    const ta = document.createElement('textarea');
    ta.value = text;
    ta.style.position = 'fixed';
    ta.style.opacity = '0';
    document.body.appendChild(ta);
    ta.select();
    const ok = document.execCommand('copy');
    document.body.removeChild(ta);
    return ok;
  }
}

function _apiBaseUrl(): string {
  return typeof window !== 'undefined' && window.location?.origin ? window.location.origin : 'http://127.0.0.1:8000';
}

export function buildPythonSnippet(payload: Json): string {
  const body = JSON.stringify(payload, null, 4)
    .replace(/\btrue\b/g, 'True')
    .replace(/\bfalse\b/g, 'False')
    .replace(/\bnull\b/g, 'None');
  return [
    'import requests',
    '',
    `url = "${_apiBaseUrl()}/api/platform/predict"`,
    `payload = ${body}`,
    '',
    'res = requests.post(url, json=payload, timeout=60)',
    'res.raise_for_status()',
    'data = res.json()',
    'print(data["primary_metric"])',
    'print("Heat duty (MW):", data["hmb_analysis"]["heat_duty_mw"])',
    'print("GJ/t-product:", data["hmb_analysis"]["specific_heat_duty_gj_per_t"])',
  ].join('\n');
}

export function buildCurlSnippet(payload: Json): string {
  return `curl -sS -X POST ${_apiBaseUrl()}/api/platform/predict \\\n  -H "Content-Type: application/json" \\\n  -d '${JSON.stringify(payload)}' | jq '.primary_metric, .hmb_analysis.heat_duty_mw'`;
}

// ---------------------------------------------------------------------------
// 1. Enhanced HMB Energy / Carbon Utilities & Full Species Stream Table
// ---------------------------------------------------------------------------

export function renderHmbUtilities(hmb: Json | null | undefined, showAllSpecies: boolean): string {
  if (!hmb) return '';
  const isBatch = Boolean(hmb.is_batch);
  const dutyVal = isBatch ? hmb.heat_duty_mj_batch : hmb.heat_duty_mw;
  const dutyUnit = isBatch ? 'MJ/batch' : 'MW';
  const dutySub = isBatch
    ? (fin(hmb.heat_duty_mj_batch) ? `${fmt(hmb.heat_duty_mj_batch, 1)} MJ` : '')
    : (fin(hmb.heat_duty_kw) ? `${fmt(hmb.heat_duty_kw, 1)} kW` : '');
  const regimeClass =
    hmb.heat_duty_regime === 'endothermic'
      ? 'is-endo'
      : hmb.heat_duty_regime === 'exothermic'
        ? 'is-exo'
        : '';
  const methodBadge =
    hmb.heat_duty_method === 'exact_cantera_enthalpy'
      ? '<span class="eng-chip ok">Cantera 정밀 ΔH</span>'
      : '<span class="eng-chip warn">NIST ΔH_f,298° 추정</span>';

  const rows: Json[] = hmb.stream_table || [];
  const visibleRows = showAllSpecies ? rows : rows.slice(0, 6);

  return `
    <div class="hmb-utilities">
      <div class="hmb-head-row">
        <div>
          <strong style="font-size:12px;color:var(--ink)">에너지 · 유틸리티 · 탄소 원단위 요약</strong>
          <span class="hmb-method-wrap">${methodBadge}</span>
        </div>
        <div class="eng-btn-row">
          <button type="button" class="button sm" id="toggle-all-species-btn">${showAllSpecies ? '주요 성분만 보기' : `전체 성분표 펼치기 (${rows.length}종)`}</button>
          <button type="button" class="button sm" id="export-hmb-csv-btn">Excel CSV 내보내기</button>
        </div>
      </div>

      <div class="hmb-kpi-grid">
        <div class="hmb-kpi ${regimeClass}">
          <span>반응 열부하 (${esc(hmb.heat_duty_label_ko || '열부하')})</span>
          <strong>${fin(dutyVal) ? `${dutyVal >= 0 ? '+' : ''}${fmt(dutyVal, isBatch ? 1 : 3)}` : '—'}<small>${dutyUnit}</small></strong>
          <small>${esc(dutySub || '미산출')}</small>
        </div>
        <div class="hmb-kpi">
          <span>원단위 에너지 요구량</span>
          <strong>${fin(hmb.specific_heat_duty_gj_per_t) ? fmt(hmb.specific_heat_duty_gj_per_t, 2) : '—'}<small>GJ/t-제품</small></strong>
          <small>${hmb.heat_duty_regime === 'exothermic' ? '열회수 가능 크기' : '가열 공급 크기'}</small>
        </div>
        <div class="hmb-kpi">
          <span>원료 원단위 (Feed Intensity)</span>
          <strong>${fin(hmb.feed_to_product_t_per_t) ? fmt(hmb.feed_to_product_t_per_t, 2) : '—'}<small>t/t-제품</small></strong>
          <small>${esc(hmb.product_label || hmb.product_species || '')}</small>
        </div>
        <div class="hmb-kpi">
          <span>${isBatch ? '배치당 제품 생산량' : '연간 환산 생산량 (8,000 h/yr)'}</span>
          <strong>${isBatch ? fmt(hmb.product_rate_kg_h, 1) : (fin(hmb.product_capacity_kt_yr) ? fmt(hmb.product_capacity_kt_yr, 2) : '—')}<small>${isBatch ? 'kg/batch' : 'kt/yr'}</small></strong>
          <small>${isBatch ? '회분 기준' : `${fmt(hmb.product_rate_kg_h, 1)} kg/h`}</small>
        </div>
        ${fin(hmb.direct_co2_kg_per_t_product) ? `
          <div class="hmb-kpi is-co2">
            <span>직접 공정 CO₂ 원단위</span>
            <strong>${fmt(hmb.direct_co2_kg_per_t_product, 0)}<small>kg/t-제품</small></strong>
            <small>반응 순생성 CO₂ 기준</small>
          </div>` : ''}
      </div>
      <p class="eng-micro-note"><strong>열부하 근거:</strong> ${esc(hmb.heat_duty_basis_ko || '')}</p>

      ${rows.length ? `
        <div class="table-wrap" style="margin-top:10px">
          <table class="stream-table">
            <thead>
              <tr>
                <th>화학종 (Species)</th>
                <th class="num-col">MW (g/mol)</th>
                <th class="num-col">유입 (${esc(hmb.mass_unit || 'kg/h')})</th>
                <th class="num-col">출구 (${esc(hmb.mass_unit || 'kg/h')})</th>
                <th class="num-col">변화량 (Δ)</th>
                <th class="num-col">출구 wt%</th>
                <th class="num-col">출구 mol%</th>
              </tr>
            </thead>
            <tbody>
              ${visibleRows.map(r => `
                <tr>
                  <td><strong>${esc(r.label)}</strong> <code class="sp-code">${esc(r.species)}</code></td>
                  <td class="num-col">${fin(r.mw_g_mol) ? fmt(r.mw_g_mol, 2) : '—'}</td>
                  <td class="num-col">${fmt(r.inlet_kg_h, 2)}</td>
                  <td class="num-col"><strong>${fmt(r.outlet_kg_h, 2)}</strong></td>
                  <td class="num-col ${r.delta_kg_h > 0.01 ? 'delta-pos' : r.delta_kg_h < -0.01 ? 'delta-neg' : ''}">${r.delta_kg_h >= 0 ? '+' : ''}${fmt(r.delta_kg_h, 2)}</td>
                  <td class="num-col">${fmt(r.outlet_wt_pct, 2)}</td>
                  <td class="num-col">${fin(r.outlet_mol_pct) ? fmt(r.outlet_mol_pct, 2) : '—'}</td>
                </tr>`).join('')}
            </tbody>
          </table>
          ${!showAllSpecies && rows.length > 6 ? `<div class="eng-table-more">외 ${rows.length - 6}개 성분 숨김 · 「전체 성분표 펼치기」 클릭${hmb.truncated_species_count ? ` (미량 라디칼 ${hmb.truncated_species_count}종 생략)` : ''}</div>` : ''}
        </div>` : ''}
    </div>`;
}

// ---------------------------------------------------------------------------
// 2. Design Spec / ADJUST Reverse Solver + Feasibility Envelope
// ---------------------------------------------------------------------------

function renderResidualSparkline(trace: Json[]): string {
  if (!trace || trace.length < 2) return '';
  const w = 340, h = 74, pad = 10;
  const maxAbs = Math.max(...trace.map(t => Math.abs(Number(t.residual || 0))), 1e-6);
  const pts = trace.map((t, i) => {
    const x = pad + (i / (trace.length - 1)) * (w - pad * 2);
    const y = h - pad - (Math.abs(Number(t.residual || 0)) / maxAbs) * (h - pad * 2);
    return `${x.toFixed(1)},${y.toFixed(1)}`;
  }).join(' ');
  return `
    <div class="eng-spark-box">
      <div class="eng-spark-title">수렴 잔차 |예측값 − 목표값| 추이 (${trace.length}회 평가)</div>
      <svg viewBox="0 0 ${w} ${h}" class="eng-spark-svg" aria-label="Design Spec 수렴 잔차 그래프">
        <line x1="${pad}" y1="${h - pad}" x2="${w - pad}" y2="${h - pad}" stroke="#cbd5e1" stroke-dasharray="3 3"/>
        <polyline fill="none" stroke="#1b5e43" stroke-width="2" points="${pts}"/>
        ${trace.map((t, i) => {
          const x = pad + (i / (trace.length - 1)) * (w - pad * 2);
          const y = h - pad - (Math.abs(Number(t.residual || 0)) / maxAbs) * (h - pad * 2);
          const fill = t.phase === 'solution' ? '#16a34a' : t.phase === 'brentq' ? '#2563eb' : '#64748b';
          return `<circle cx="${x.toFixed(1)}" cy="${y.toFixed(1)}" r="3.2" fill="${fill}"><title>Step ${t.step} (${t.phase}): x=${fmt(t.x_value, 3)}, 잔차=${fmt(t.residual, 4)}</title></circle>`;
        }).join('')}
      </svg>
    </div>`;
}

export function renderDesignSpecPanel(opts: {
  schema: Json | null;
  availableMetrics: { key: string; label: string; unit: string }[];
  targetMetric: string;
  targetValue: string;
  manipVar: string;
  minBound: string;
  maxBound: string;
  tolerance: string;
  busy: boolean;
  error: string;
  result: Json | null;
  disabled: boolean;
}): string {
  const { schema, availableMetrics, busy, error, result, disabled } = opts;
  if (!schema) return '';
  const numFields = (schema.parameter_fields || []).filter((f: Json) => f.type === 'number' && schema.bounds?.[f.key]);
  const env = result?.achievable_range;
  const targetVal = Number(result?.target_value);
  let markerPct = 50;
  let markerOutClass = '';
  if (env && fin(env.min_value) && fin(env.max_value) && fin(targetVal)) {
    const span = Math.max(env.max_value - env.min_value, 1e-6);
    if (targetVal < env.min_value) { markerPct = 0; markerOutClass = 'is-out'; }
    else if (targetVal > env.max_value) { markerPct = 100; markerOutClass = 'is-out'; }
    else markerPct = ((targetVal - env.min_value) / span) * 100;
  }

  return `
    <section class="panel section" id="design-spec">
      <div class="panel-head">
        <div>
          <h2>목표 수율·전환율 역산기 (Design Spec / ADJUST)</h2>
          <small>BRACKETED ROOT-FINDING + FEASIBILITY ENVELOPE DIAGNOSTICS · 레거시 아스펜 불수렴 원인 즉시 진단</small>
        </div>
        <span class="panel-tag">${result ? (result.status === 'converged' ? 'CONVERGED' : result.status === 'unattainable_target' ? 'OUT OF ENVELOPE' : 'PARTIAL') : 'BRENTQ SOLVER'}</span>
      </div>
      <div class="section-body">
        <p class="eng-lead">
          원하는 목표 수율·전환율을 입력하면 전체 탐색 범위의 <strong>달성 가능 구간 [min, max]</strong>을 먼저 스캔한 뒤
          발산 없는 <code>brentq</code> 해법으로 최적 운전 조건을 역산합니다. 목표가 물리적으로 불가능하면 원인과 권장 대안값을 즉시 안내합니다.
        </p>
        <form id="design-spec-form" class="eng-form-grid">
          <div class="field">
            <label class="field-label" for="ds-target-metric">목표 지표 (Spec)</label>
            <select id="ds-target-metric" ${disabled ? 'disabled' : ''}>
              ${availableMetrics.map(m => `<option value="${esc(m.key)}" ${m.key === opts.targetMetric ? 'selected' : ''}>${esc(m.label)} (${esc(m.unit)})</option>`).join('')}
            </select>
          </div>
          <div class="field">
            <label class="field-label" for="ds-target-value">목표값 (Target)</label>
            <input id="ds-target-value" type="number" step="any" value="${esc(opts.targetValue)}" ${disabled ? 'disabled' : ''} required />
          </div>
          <div class="field">
            <label class="field-label" for="ds-manip-var">조작 변수 (Adjust)</label>
            <select id="ds-manip-var" ${disabled ? 'disabled' : ''}>
              ${numFields.map((f: Json) => `<option value="${esc(f.key)}" ${f.key === opts.manipVar ? 'selected' : ''}>${esc(f.label)} (${esc(f.unit)})</option>`).join('')}
            </select>
          </div>
          <div class="field">
            <label class="field-label" for="ds-min-bound">탐색 하한</label>
            <input id="ds-min-bound" type="number" step="any" value="${esc(opts.minBound)}" ${disabled ? 'disabled' : ''} />
          </div>
          <div class="field">
            <label class="field-label" for="ds-max-bound">탐색 상한</label>
            <input id="ds-max-bound" type="number" step="any" value="${esc(opts.maxBound)}" ${disabled ? 'disabled' : ''} />
          </div>
          <div class="field">
            <label class="field-label" for="ds-tolerance">허용 오차</label>
            <input id="ds-tolerance" type="number" step="any" min="0.001" value="${esc(opts.tolerance)}" ${disabled ? 'disabled' : ''} />
          </div>
          <div class="eng-form-action">
            <button type="submit" class="button primary" ${disabled ? 'disabled' : ''}>${busy ? '<span class="spin"></span>역산 중…' : '목표 역산 실행'}</button>
          </div>
        </form>
        ${error ? `<div class="error" role="alert" style="margin-top:10px">${esc(error)}</div>` : ''}
        ${result ? `
          <div class="eng-result-banner ${result.status === 'converged' ? 'ok' : 'warn'}">
            <div>
              <strong>${result.status === 'converged' ? '✓ 수렴 완료' : result.status === 'unattainable_target' ? '⚠ 달성 불가 (물리·범위 한계)' : '△ 부분 수렴'}</strong>
              <p>${esc(result.summary_ko)}</p>
            </div>
            <div class="eng-btn-row">
              ${result.status === 'unattainable_target' && fin(result.suggested_target) ? `<button type="button" class="button sm" id="ds-use-suggested-btn">권장값(${fmt(result.suggested_target, 2)})으로 재설정</button>` : ''}
              <button type="button" class="button sm primary" id="ds-apply-btn">이 조건을 R-101에 즉시 반영</button>
              <button type="button" class="button sm" id="ds-export-csv-btn">추적 CSV</button>
            </div>
          </div>

          <div class="eng-envelope-box">
            <div class="eng-envelope-labels">
              <span>최소 달성값: <strong>${fmt(env?.min_value, 2)} ${esc(result.target_unit)}</strong> (${esc(result.manipulated_label)}=${fmt(env?.min_at, 2)})</span>
              <span>목표값: <strong class="${markerOutClass}">${fmt(result.target_value, 2)} ${esc(result.target_unit)}</strong></span>
              <span>최대 달성값: <strong>${fmt(env?.max_value, 2)} ${esc(result.target_unit)}</strong> (${esc(result.manipulated_label)}=${fmt(env?.max_at, 2)})</span>
            </div>
            <div class="eng-envelope-track">
              <div class="eng-envelope-fill"></div>
              <div class="eng-envelope-marker ${markerOutClass}" style="left:${markerPct.toFixed(1)}%" title="목표값 ${fmt(result.target_value, 2)}"></div>
            </div>
          </div>

          <div class="eng-ds-split">
            ${renderResidualSparkline(result.trace || [])}
            <div class="table-wrap">
              <table class="stream-table">
                <thead><tr><th>#</th><th>단계</th><th class="num-col">${esc(result.manipulated_label)} (${esc(result.manipulated_unit)})</th><th class="num-col">계산값 (${esc(result.target_unit)})</th><th class="num-col">잔차</th></tr></thead>
                <tbody>
                  ${(result.trace || []).slice(0, 14).map((t: Json) => `
                    <tr>
                      <td>${t.step}</td>
                      <td><span class="eng-chip ${t.phase === 'solution' ? 'ok' : t.phase === 'brentq' ? 'info' : ''}">${esc(t.phase)}</span></td>
                      <td class="num-col">${fmt(t.x_value, 3)}</td>
                      <td class="num-col">${fmt(t.y_value, 3)}</td>
                      <td class="num-col">${t.residual >= 0 ? '+' : ''}${fmt(t.residual, 4)}</td>
                    </tr>`).join('')}
                </tbody>
              </table>
            </div>
          </div>` : ''}
      </div>
    </section>`;
}

// ---------------------------------------------------------------------------
// 3. 2D Case Study Operating Window Heatmap (Click-to-Load)
// ---------------------------------------------------------------------------

function heatColor(value: number, minV: number, maxV: number, objective: string): { bg: string; fg: string } {
  const span = Math.max(maxV - minV, 1e-9);
  const raw = (value - minV) / span;
  const t = objective === 'minimize' ? 1 - raw : raw;
  // Clean accessible emerald-blue gradient
  const r = Math.round(236 - t * 185);
  const g = Math.round(244 - t * 124);
  const b = Math.round(252 - t * 165);
  return { bg: `rgb(${r}, ${g}, ${b})`, fg: t > 0.56 ? '#ffffff' : '#0f172a' };
}

export function renderCaseStudyPanel(opts: {
  schema: Json | null;
  availableMetrics: { key: string; label: string; unit: string }[];
  varX: string;
  valuesX: string;
  varY: string;
  valuesY: string;
  targetMetric: string;
  objective: 'maximize' | 'minimize';
  busy: boolean;
  error: string;
  result: Json | null;
  disabled: boolean;
}): string {
  const { schema, availableMetrics, busy, error, result, disabled } = opts;
  if (!schema) return '';
  const numFields = (schema.parameter_fields || []).filter((f: Json) => f.type === 'number' && schema.bounds?.[f.key]);
  if (numFields.length < 2) return '';

  const opt = result?.optimal_cell;
  const stats = result?.stats;
  const matrix: Json[][] = result?.matrix || [];

  return `
    <section class="panel section" id="case-study">
      <div class="panel-head">
        <div>
          <h2>2D 운전 창 히트맵 · 최적점 탐색 (Case Study 2D)</h2>
          <small>CONSTRAINT-SAFE OPERATING WINDOW MATRIX · 셀 클릭 시 해당 조건을 R-101에 즉시 반영</small>
        </div>
        <span class="panel-tag">${result ? `${stats?.completed_cells ?? 0}/${stats?.total_cells ?? 0} CELLS` : 'INTERACTIVE HEATMAP'}</span>
      </div>
      <div class="section-body">
        <p class="eng-lead">
          레거시 Sensitivity 폼의 복잡한 스프레드시트 대신 두 운전 변수를 동시에 변화시켜 <strong>색상 히트맵과 최적 운전점(★)</strong>을 바로 확인합니다.
          <strong>히트맵의 아무 셀이나 클릭</strong>하면 해당 조건이 R-101에 즉시 적용됩니다.
        </p>
        <form id="case-study-form" class="eng-form-grid">
          <div class="field">
            <label class="field-label" for="cs-var-x">X축 변수</label>
            <select id="cs-var-x" ${disabled ? 'disabled' : ''}>
              ${numFields.map((f: Json) => `<option value="${esc(f.key)}" ${f.key === opts.varX ? 'selected' : ''}>${esc(f.label)} (${esc(f.unit)})</option>`).join('')}
            </select>
          </div>
          <div class="field">
            <label class="field-label" for="cs-values-x">X축 값 (쉼표, 2~5개)</label>
            <input id="cs-values-x" type="text" value="${esc(opts.valuesX)}" ${disabled ? 'disabled' : ''} required />
          </div>
          <div class="field">
            <label class="field-label" for="cs-var-y">Y축 변수</label>
            <select id="cs-var-y" ${disabled ? 'disabled' : ''}>
              ${numFields.map((f: Json) => `<option value="${esc(f.key)}" ${f.key === opts.varY ? 'selected' : ''}>${esc(f.label)} (${esc(f.unit)})</option>`).join('')}
            </select>
          </div>
          <div class="field">
            <label class="field-label" for="cs-values-y">Y축 값 (쉼표, 2~5개)</label>
            <input id="cs-values-y" type="text" value="${esc(opts.valuesY)}" ${disabled ? 'disabled' : ''} required />
          </div>
          <div class="field">
            <label class="field-label" for="cs-target-metric">평가 지표</label>
            <select id="cs-target-metric" ${disabled ? 'disabled' : ''}>
              ${availableMetrics.map(m => `<option value="${esc(m.key)}" ${m.key === opts.targetMetric ? 'selected' : ''}>${esc(m.label)} (${esc(m.unit)})</option>`).join('')}
            </select>
          </div>
          <div class="field">
            <label class="field-label" for="cs-objective">최적화 방향</label>
            <select id="cs-objective" ${disabled ? 'disabled' : ''}>
              <option value="maximize" ${opts.objective === 'maximize' ? 'selected' : ''}>최대화 (Maximize)</option>
              <option value="minimize" ${opts.objective === 'minimize' ? 'selected' : ''}>최소화 (Minimize)</option>
            </select>
          </div>
          <div class="eng-form-action">
            <button type="submit" class="button primary" ${disabled ? 'disabled' : ''}>${busy ? '<span class="spin"></span>계산 중…' : '2D 맵 계산'}</button>
          </div>
        </form>
        ${error ? `<div class="error" role="alert" style="margin-top:10px">${esc(error)}</div>` : ''}
        ${result ? `
          <div class="eng-result-banner ok">
            <div>
              <strong>★ ${esc(result.summary_ko)}</strong>
              <p>범위: ${fmt(stats?.min, 2)} ~ ${fmt(stats?.max, 2)} ${esc(result.target_unit)} · 평균 ${fmt(stats?.mean, 2)} ${stats?.invalid_cells ? `· 제약 위반 ${stats.invalid_cells}셀` : ''} · 소요 ${fmt(result.elapsed_s, 2)}s</p>
            </div>
            <div class="eng-btn-row">
              ${opt ? `<button type="button" class="button sm primary" id="cs-apply-opt-btn">최적점(★) R-101 적용</button>` : ''}
              <button type="button" class="button sm" id="cs-export-csv-btn">Excel CSV</button>
            </div>
          </div>
          <div class="table-wrap" style="margin-top:10px">
            <table class="heatmap-table">
              <thead>
                <tr>
                  <th class="hm-corner">${esc(result.var_y_label)} \\ ${esc(result.var_x_label)}</th>
                  ${(result.values_x || []).map((vx: number) => `<th class="num-col">${fmt(vx, 2)} <small>${esc(result.var_x_unit)}</small></th>`).join('')}
                </tr>
              </thead>
              <tbody>
                ${matrix.map((row, yi) => `
                  <tr>
                    <th class="hm-row-head">${fmt(result.values_y[yi], 2)} <small>${esc(result.var_y_unit)}</small></th>
                    ${row.map((cell, xi) => {
                      const isOpt = opt && opt.xi === xi && opt.yi === yi;
                      if (cell.status !== 'completed' || !fin(cell.value)) {
                        return `<td class="hm-cell is-invalid" title="${esc(cell.message || '제약 위반')}">제약 위반</td>`;
                      }
                      const c = heatColor(cell.value, stats.min, stats.max, result.objective);
                      return `<td class="hm-cell ${isOpt ? 'is-opt' : ''}" style="background:${c.bg};color:${c.fg}" data-cs-xi="${xi}" data-cs-yi="${yi}" title="클릭하여 R-101에 적용 (${esc(result.var_x)}=${cell.x_value}, ${esc(result.var_y)}=${cell.y_value})">${isOpt ? '★ ' : ''}${fmt(cell.value, 2)}</td>`;
                    }).join('')}
                  </tr>`).join('')}
              </tbody>
            </table>
          </div>` : ''}
      </div>
    </section>`;
}

// ---------------------------------------------------------------------------
// 4. Recycle + Purge Loop Studio + Purge Trade-off Chart
// ---------------------------------------------------------------------------

function renderPurgeTradeoffSvg(curve: Json[], currentPurge: number): string {
  if (!curve || curve.length < 2) return '';
  const w = 440, h = 148, padL = 42, padR = 44, padT = 18, padB = 28;
  const iw = w - padL - padR, ih = h - padT - padB;
  const xMap = (i: number) => padL + (i / (curve.length - 1)) * iw;
  const maxRf = Math.max(...curve.map(c => Number(c.recycle_to_fresh_ratio || 0)), 1);
  const yConv = (v: number) => padT + (1 - Math.max(0, Math.min(100, v)) / 100) * ih;
  const yRf = (v: number) => padT + (1 - Math.max(0, v) / maxRf) * ih;

  const convPts = curve.map((c, i) => `${xMap(i).toFixed(1)},${yConv(Number(c.overall_conversion_pct || 0)).toFixed(1)}`).join(' ');
  const rfPts = curve.map((c, i) => `${xMap(i).toFixed(1)},${yRf(Number(c.recycle_to_fresh_ratio || 0)).toFixed(1)}`).join(' ');

  return `
    <div class="eng-spark-box">
      <div class="eng-spark-title" style="display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap">
        <span>퍼지율(%) vs 총괄 전환율(%) · 재순환비(R/F) 트레이드오프</span>
        <span style="display:inline-flex;gap:10px;font-size:10px;font-weight:600">
          <span style="color:#15803d">━ 총괄 전환율 (%)</span>
          <span style="color:#b45309">┄ 재순환비 (R/F)</span>
        </span>
      </div>
      <svg viewBox="0 0 ${w} ${h}" class="eng-purge-svg" aria-label="퍼지율 트레이드오프 곡선">
        <line x1="${padL}" y1="${padT}" x2="${padL}" y2="${h - padB}" stroke="#cbd5e1"/>
        <line x1="${padL}" y1="${h - padB}" x2="${w - padR}" y2="${h - padB}" stroke="#cbd5e1"/>
        <line x1="${w - padR}" y1="${padT}" x2="${w - padR}" y2="${h - padB}" stroke="#cbd5e1"/>
        <text x="${padL - 6}" y="${padT + 4}" text-anchor="end" font-size="9" fill="#166534">100%</text>
        <text x="${padL - 6}" y="${h - padB}" text-anchor="end" font-size="9" fill="#166534">0%</text>
        <text x="${w - padR + 6}" y="${padT + 4}" text-anchor="start" font-size="9" fill="#b45309">${fmt(maxRf, 1)}</text>
        <text x="${w - padR + 6}" y="${h - padB}" text-anchor="start" font-size="9" fill="#b45309">0 R/F</text>
        <polyline fill="none" stroke="#15803d" stroke-width="2.2" points="${convPts}"/>
        <polyline fill="none" stroke="#d97706" stroke-width="2" stroke-dasharray="4 3" points="${rfPts}"/>
        ${curve.map((c, i) => {
          const isCur = Math.abs(Number(c.purge_fraction_pct) - currentPurge) < 0.05;
          const x = xMap(i);
          return `
            <text x="${x.toFixed(1)}" y="${h - padB + 13}" text-anchor="middle" font-size="8.5" font-weight="${isCur ? '700' : '400'}" fill="${isCur ? '#0f172a' : '#64748b'}">${c.purge_fraction_pct}%</text>
            <circle cx="${x.toFixed(1)}" cy="${yConv(c.overall_conversion_pct).toFixed(1)}" r="${isCur ? 4.5 : 2.8}" fill="#15803d"><title>퍼지 ${c.purge_fraction_pct}%: 총괄전환율 ${fmt(c.overall_conversion_pct, 1)}%, R/F=${fmt(c.recycle_to_fresh_ratio, 2)}</title></circle>
            <circle cx="${x.toFixed(1)}" cy="${yRf(c.recycle_to_fresh_ratio).toFixed(1)}" r="${isCur ? 4.5 : 2.6}" fill="#d97706"><title>퍼지 ${c.purge_fraction_pct}%: R/F=${fmt(c.recycle_to_fresh_ratio, 2)}</title></circle>`;
        }).join('')}
      </svg>
    </div>`;
}

export function renderRecycleLoopPanel(opts: {
  sepEff: string;
  purgeFrac: string;
  busy: boolean;
  error: string;
  result: Json | null;
  disabled: boolean;
}): string {
  const { busy, error, result, disabled } = opts;
  return `
    <section class="panel section" id="recycle-loop">
      <div class="panel-head">
        <div>
          <h2>재순환 · 퍼지 루프 수렴 스튜디오 (Recycle / Purge Loop)</h2>
          <small>TEAR-STREAM STEADY-STATE MASS BALANCE · 불활성 누적 및 R/F 트레이드오프 즉시 시각화</small>
        </div>
        <span class="panel-tag">${result ? `R/F ${fmt(result.recycle_to_fresh_ratio, 2)} · ${result.iterations} ITERS` : 'MIX-SEP-TEE'}</span>
      </div>
      <div class="section-body">
        <div class="recycle-pfd">
          <div class="rp-node"><strong>S-101</strong><span>Fresh Feed</span></div>
          <span class="rp-arrow">→</span>
          <div class="rp-unit">MIX-101</div>
          <span class="rp-arrow">→</span>
          <div class="rp-unit is-main">R-101</div>
          <span class="rp-arrow">→</span>
          <div class="rp-unit">SEP-101</div>
          <span class="rp-arrow">→</span>
          <div class="rp-branch">
            <div class="rp-node is-prod"><strong>S-104 Product</strong><span>회수 ${esc(opts.sepEff)}%</span></div>
            <div class="rp-node is-tee"><strong>TEE-101</strong><span>S-106 Purge ${esc(opts.purgeFrac)}% · S-107 Recycle</span></div>
          </div>
        </div>

        <form id="recycle-loop-form" class="eng-form-grid compact">
          <div class="field">
            <label class="field-label" for="rc-sep-eff">목적 생성물 분리 효율 (%)</label>
            <input id="rc-sep-eff" type="number" step="0.1" min="50" max="99.9" value="${esc(opts.sepEff)}" ${disabled ? 'disabled' : ''} required />
          </div>
          <div class="field">
            <label class="field-label" for="rc-purge-frac">퍼지율 / Purge Fraction (%)</label>
            <input id="rc-purge-frac" type="number" step="0.1" min="0.1" max="100" value="${esc(opts.purgeFrac)}" ${disabled ? 'disabled' : ''} required />
          </div>
          <div class="eng-form-action">
            <button type="submit" class="button primary" ${disabled ? 'disabled' : ''}>${busy ? '<span class="spin"></span>수렴 계산 중…' : '재순환 루프 계산'}</button>
            ${result ? '<button type="button" class="button" id="rc-export-csv-btn">스트림 CSV</button>' : ''}
          </div>
        </form>
        ${error ? `<div class="error" role="alert" style="margin-top:10px">${esc(error)}</div>` : ''}
        ${result ? `
          <div class="hmb-kpi-grid" style="margin-top:12px">
            <div class="hmb-kpi is-ok">
              <span>한계 반응물 (${esc(result.limiting_reactant)}) 전환율</span>
              <strong>${fmt(result.overall_conversion_pct, 1)}<small>%</small></strong>
              <small>단일 통과 ${fmt(result.single_pass_conversion_pct, 1)}% → 총괄</small>
            </div>
            <div class="hmb-kpi">
              <span>재순환비 (Recycle / Fresh)</span>
              <strong>${fmt(result.recycle_to_fresh_ratio, 2)}<small>kg/kg</small></strong>
              <small>퍼지 손실 ${fmt(result.purge_loss_kg_h, 1)} kg/h</small>
            </div>
            <div class="hmb-kpi ${fin(result.inert_buildup_factor) && result.inert_buildup_factor >= 3 ? 'is-endo' : ''}">
              <span>불활성 누적 배수</span>
              <strong>${fin(result.inert_buildup_factor) ? `${fmt(result.inert_buildup_factor, 2)}×` : '—'}</strong>
              <small>${result.inert_species ? `${esc(result.inert_species)} 기준` : '불활성 성분 없음'}</small>
            </div>
            <div class="hmb-kpi">
              <span>루프 질량수지 오차</span>
              <strong>${sci(result.loop_mass_balance_error_pct, 2)}<small>%</small></strong>
              <small>${result.iterations}회 반복 수렴</small>
            </div>
          </div>

          ${(result.warnings || []).map((w: string) => `<div class="eng-inline-warn">⚠ ${esc(w)}</div>`).join('')}

          <div class="eng-rc-split">
            ${renderPurgeTradeoffSvg(result.purge_curve || [], Number(result.purge_fraction_pct || 5))}
            <div class="table-wrap">
              <table class="stream-table">
                <thead><tr><th>스트림</th><th>설명</th><th class="num-col">총 유량 (kg/h)</th><th class="num-col">${esc(result.limiting_reactant)}</th><th class="num-col">${esc(result.product_species)}</th></tr></thead>
                <tbody>
                  ${(result.streams || []).map((st: Json) => `
                    <tr>
                      <td><code class="sp-code">${esc(st.stream_id)}</code></td>
                      <td><strong>${esc(st.name_ko)}</strong></td>
                      <td class="num-col">${fmt(st.total_mass_kg_h, 1)}</td>
                      <td class="num-col">${fmt(st.limiting_kg_h, 1)}</td>
                      <td class="num-col">${fmt(st.product_kg_h, 1)}</td>
                    </tr>`).join('')}
                </tbody>
              </table>
            </div>
          </div>
          <p class="eng-micro-note"><strong>가정 및 한계:</strong> ${esc(result.modeling_note || '')}</p>` : ''}
      </div>
    </section>`;
}

// ---------------------------------------------------------------------------
// 5. Git-like Scenario Snapshot A/B Diff Board + API Snippet Bridge
// ---------------------------------------------------------------------------

export function renderScenarioBoard(opts: {
  scenarios: PinnedScenario[];
  canPin: boolean;
  showCode: 'none' | 'python' | 'curl';
  snippetPayload: Json | null;
  notice: string;
}): string {
  const { scenarios, canPin, showCode, snippetPayload, notice } = opts;
  const base = scenarios[0] || null;
  const deltaStr = (cur: number | null, ref: number | null, digits = 2, unit = '') => {
    if (!fin(cur) || !fin(ref)) return '';
    const d = cur - ref;
    if (Math.abs(d) < 1e-6) return '<small class="sc-delta">±0</small>';
    const cls = d > 0 ? 'delta-pos' : 'delta-neg';
    return `<small class="sc-delta ${cls}">(${d > 0 ? '+' : ''}${fmt(d, digits)}${unit ? ' ' + unit : ''})</small>`;
  };

  return `
    <section class="panel section" id="scenario-board">
      <div class="panel-head">
        <div>
          <h2>시나리오 스냅샷 A/B 비교 · Python/API 연동 보드</h2>
          <small>GIT-LIKE CASE COMPARISON · 레거시 바이너리 .bkp · 엑셀 복붙 탈피 (브라우저 자동 보존)</small>
        </div>
        <span class="panel-tag">${scenarios.length}/4 PINNED</span>
      </div>
      <div class="section-body">
        <div class="eng-head-actions">
          <div class="eng-btn-row">
            <button type="button" class="button primary sm" id="pin-scenario-btn" ${canPin ? '' : 'disabled'}>📌 현재 조건 시나리오 고정</button>
            ${scenarios.length ? '<button type="button" class="button sm" id="export-scenarios-json-btn">비교 JSON 내보내기</button>' : ''}
            ${scenarios.length ? '<button type="button" class="button sm" id="clear-scenarios-btn">목록 비우기</button>' : ''}
          </div>
          <div class="eng-btn-row">
            <button type="button" class="button sm ${showCode === 'python' ? 'primary' : ''}" id="toggle-python-snippet-btn" ${snippetPayload ? '' : 'disabled'}>Python API 코드</button>
            <button type="button" class="button sm ${showCode === 'curl' ? 'primary' : ''}" id="toggle-curl-snippet-btn" ${snippetPayload ? '' : 'disabled'}>cURL 명령</button>
          </div>
        </div>
        ${notice ? `<p class="library-notice" role="status" style="margin-top:8px">${esc(notice)}</p>` : ''}

        ${showCode !== 'none' && snippetPayload ? `
          <div class="code-bridge-box">
            <div class="code-bridge-head">
              <strong>${showCode === 'python' ? 'Jupyter / Python 재현 코드' : '터미널 cURL 재현 명령'}</strong>
              <button type="button" class="button sm" id="copy-snippet-btn">복사</button>
            </div>
            <pre><code>${esc(showCode === 'python' ? buildPythonSnippet(snippetPayload) : buildCurlSnippet(snippetPayload))}</code></pre>
          </div>` : ''}

        ${scenarios.length ? `
          <div class="table-wrap" style="margin-top:10px">
            <table class="stream-table">
              <thead>
                <tr>
                  <th>지표</th>
                  ${scenarios.map((s, i) => `
                    <th class="num-col">
                      <div class="sc-col-head">
                        <span>${i === 0 ? '★ 기준 · ' : ''}${esc(s.label)}</span>
                        <span class="sc-col-sub">${esc(s.product_name_ko)} · ${esc(s.reactor_type)}</span>
                      </div>
                    </th>`).join('')}
                </tr>
              </thead>
              <tbody>
                <tr>
                  <td><strong>주 생성물 수율</strong></td>
                  ${scenarios.map((s, i) => `<td class="num-col"><strong>${fmt(s.primary_value, 2)}</strong> ${esc(s.primary_unit)} ${i > 0 && base && s.primary_unit === base.primary_unit ? deltaStr(s.primary_value, base.primary_value, 2) : ''}</td>`).join('')}
                </tr>
                <tr>
                  <td><strong>지속 학습 보정값</strong></td>
                  ${scenarios.map(s => `<td class="num-col">${fin(s.calibrated_value) ? `<span style="color:var(--ok);font-weight:600">${fmt(s.calibrated_value, 2)} ${esc(s.primary_unit)}</span> <small>(v${s.calibrated_version})</small>` : '<small style="color:var(--muted)">물리 기본값</small>'}</td>`).join('')}
                </tr>
                <tr>
                  <td><strong>전환율</strong></td>
                  ${scenarios.map((s, i) => `<td class="num-col">${fin(s.conversion_value) ? `${fmt(s.conversion_value, 1)}%` : '—'} ${i > 0 && base ? deltaStr(s.conversion_value, base.conversion_value, 1, '%') : ''}</td>`).join('')}
                </tr>
                <tr>
                  <td><strong>반응 열부하</strong></td>
                  ${scenarios.map((s, i) => {
                    const val = s.is_batch ? s.heat_duty_mj_batch : s.heat_duty_mw;
                    const ref = base ? (base.is_batch ? base.heat_duty_mj_batch : base.heat_duty_mw) : null;
                    const unit = s.is_batch ? 'MJ/batch' : 'MW';
                    return `<td class="num-col">${fin(val) ? `${val >= 0 ? '+' : ''}${fmt(val, s.is_batch ? 1 : 3)} ${unit}` : '—'} ${i > 0 && base && s.is_batch === base.is_batch ? deltaStr(val, ref, s.is_batch ? 1 : 3) : ''}</td>`;
                  }).join('')}
                </tr>
                <tr>
                  <td><strong>원단위 에너지 (GJ/t)</strong></td>
                  ${scenarios.map((s, i) => `<td class="num-col">${fin(s.specific_gj_per_t) ? fmt(s.specific_gj_per_t, 2) : '—'} ${i > 0 && base ? deltaStr(s.specific_gj_per_t, base.specific_gj_per_t, 2) : ''}</td>`).join('')}
                </tr>
                <tr>
                  <td><strong>원료 원단위 (t/t-제품)</strong></td>
                  ${scenarios.map((s, i) => `<td class="num-col">${fin(s.feed_to_product_t_per_t) ? fmt(s.feed_to_product_t_per_t, 2) : '—'} ${i > 0 && base ? deltaStr(s.feed_to_product_t_per_t, base.feed_to_product_t_per_t, 2) : ''}</td>`).join('')}
                </tr>
                <tr>
                  <td><strong>작업</strong></td>
                  ${scenarios.map((s, i) => `
                    <td class="num-col">
                      <button type="button" class="button sm" data-sc-load="${esc(s.id)}">복원</button>
                      <button type="button" class="button sm" data-sc-del="${esc(s.id)}" title="${i === 0 ? '기준 삭제' : '삭제'}">×</button>
                    </td>`).join('')}
                </tr>
              </tbody>
            </table>
          </div>` : `
          <p class="eng-micro-note" style="margin-top:8px">
            현재 계산 결과를 <strong>📌 시나리오 고정</strong> 버튼으로 최대 4개까지 저장하면, 기준(Base) 대비 수율·전환율·에너지(GJ/t)·원료 원단위(t/t) 차이를 자동으로 비교할 수 있습니다.
            <strong>Python API 코드</strong>를 열어 Jupyter 노트북으로 즉시 연결할 수도 있습니다.
          </p>`}
      </div>
    </section>`;
}

// ---------------------------------------------------------------------------
// 6. Ctrl+K / Cmd+K Quick Command Palette
// ---------------------------------------------------------------------------

export type PaletteItem = {
  id: string;
  group: string;
  label: string;
  hint: string;
  keywords: string;
};

export function renderCommandPalette(open: boolean, query: string, items: PaletteItem[]): string {
  if (!open) return '';
  const q = query.trim().toLowerCase();
  const filtered = q
    ? items.filter(it => `${it.label} ${it.hint} ${it.keywords} ${it.group}`.toLowerCase().includes(q))
    : items;

  return `
    <div class="cmd-backdrop" id="cmd-backdrop" role="dialog" aria-modal="true" aria-label="빠른 명령 팔레트">
      <div class="cmd-modal">
        <div class="cmd-input-wrap">
          <span class="cmd-kbd">⌘K</span>
          <input id="cmd-search-input" type="text" value="${esc(query)}" placeholder="물질·반응기·분석 도구·빠른 작업 검색 (예: 암모니아, Design Spec, CSV, 재순환)" autofocus />
          <button type="button" class="cmd-close" id="cmd-close-btn" aria-label="닫기">ESC</button>
        </div>
        <div class="cmd-list">
          ${filtered.length
            ? filtered.slice(0, 18).map(it => `
                <button type="button" class="cmd-item" data-cmd-id="${esc(it.id)}">
                  <span class="cmd-item-group">${esc(it.group)}</span>
                  <strong>${esc(it.label)}</strong>
                  <small>${esc(it.hint)}</small>
                </button>`).join('')
            : '<div class="cmd-empty">일치하는 명령이나 물질이 없습니다.</div>'}
        </div>
      </div>
    </div>`;
}
