/**
 * User preferences & bilingual (Korean default / English) localization module.
 * Persists language, theme, UI density, and numeric decimal precision in localStorage.
 */

export type Lang = 'ko' | 'en';
export type Theme = 'light' | 'dark';
export type Density = 'comfortable' | 'compact';
export type Decimals = 2 | 3 | 4;

export type UserPrefs = {
  lang: Lang;
  theme: Theme;
  density: Density;
  decimals: Decimals;
};

export const DEFAULT_PREFS: UserPrefs = {
  lang: 'ko',
  theme: 'light',
  density: 'comfortable',
  decimals: 2,
};

const PREFS_STORAGE_KEY = 'flowlab_prefs_v1';

let _currentPrefs: UserPrefs = { ...DEFAULT_PREFS };

export function loadPrefs(): UserPrefs {
  try {
    const raw = window.localStorage.getItem(PREFS_STORAGE_KEY);
    if (!raw) return { ...DEFAULT_PREFS };
    const parsed = JSON.parse(raw);
    const lang: Lang = parsed?.lang === 'en' ? 'en' : 'ko';
    const theme: Theme = parsed?.theme === 'dark' ? 'dark' : 'light';
    const density: Density = parsed?.density === 'compact' ? 'compact' : 'comfortable';
    const d = Number(parsed?.decimals);
    const decimals: Decimals = d === 3 || d === 4 ? d : 2;
    _currentPrefs = { lang, theme, density, decimals };
    return { ..._currentPrefs };
  } catch {
    return { ...DEFAULT_PREFS };
  }
}

export function getPrefs(): UserPrefs {
  return _currentPrefs;
}

export function setPrefs(next: UserPrefs): void {
  _currentPrefs = { ...next };
  try {
    window.localStorage.setItem(PREFS_STORAGE_KEY, JSON.stringify(_currentPrefs));
  } catch {
    /* ignore storage quota errors */
  }
  applyPrefsToDom(_currentPrefs);
}

export function applyPrefsToDom(prefs: UserPrefs): void {
  if (typeof document === 'undefined') return;
  const root = document.documentElement;
  root.lang = prefs.lang;
  root.dataset.theme = prefs.theme;
  root.dataset.density = prefs.density;
}

export function tr(ko: string, en: string, lang: Lang = _currentPrefs.lang): string {
  return lang === 'en' ? en : ko;
}

export function isEn(lang: Lang = _currentPrefs.lang): boolean {
  return lang === 'en';
}

export function productName(prod: { name_ko?: string; name_en?: string; id?: string } | null | undefined, lang: Lang = _currentPrefs.lang): string {
  if (!prod) return '';
  return lang === 'en' ? (prod.name_en || prod.name_ko || prod.id || '') : (prod.name_ko || prod.name_en || prod.id || '');
}

const _PRODUCT_EN_BY_ID: Record<string, string> = {
  ethylene: 'Ethylene (C₂H₄)',
  propylene: 'Propylene (C₃H₆)',
  ammonia: 'Ammonia (NH₃)',
  methanol: 'Methanol (CH₃OH)',
  hydrogen: 'Hydrogen / Syngas (H₂)',
  styrene: 'Styrene (C₈H₈)',
  butadiene: '1,3-Butadiene (C₄H₆)',
  btx: 'BTX Aromatics',
  ethyl_acetate: 'Ethyl Acetate (CH₃COOC₂H₅)',
  meg: 'Monoethylene Glycol (MEG)',
};

export function productLabelById(id: string, koFallback: string, lang: Lang = _currentPrefs.lang): string {
  return lang === 'en' ? (_PRODUCT_EN_BY_ID[id] || koFallback) : koFallback;
}

const _FIELD_LABELS_EN: Record<string, string> = {
  '반응기 계산 기준': 'Reactor Calculation Basis',
  '입구 온도': 'Inlet Temperature',
  '출구 온도 · COT': 'Outlet Temperature (COT)',
  '출구 온도': 'Outlet Temperature',
  '반응 온도': 'Reaction Temperature',
  '액상 반응 온도': 'Liquid-Phase Temperature',
  '반응 온도 (고압 액상)': 'Reaction Temperature (HP Liquid)',
  '출구 절대압력': 'Outlet Abs. Pressure',
  '합성 압력': 'Synthesis Pressure',
  '반응 압력': 'Reaction Pressure',
  '압력': 'Pressure',
  '압력차': 'Pressure Drop',
  '스팀 / 건조 원료': 'Steam / Dry Feed Ratio',
  '스팀 / 탄소 몰비 (S/C)': 'Steam / Carbon Ratio (S/C)',
  '스팀 / EB 몰비': 'Steam / EB Molar Ratio',
  '물 / EO 몰비': 'Water / EO Molar Ratio',
  '에탄올 / 아세트산 몰비': 'Ethanol / Acid Molar Ratio',
  '수소 / 질소 몰비': 'H₂ / N₂ Molar Ratio',
  '수소 / 프로판 몰비': 'H₂ / Propane Molar Ratio',
  '불활성 가스 (Ar) 몰분율': 'Inert Gas (Ar) Mole Fraction',
  '체류시간': 'Residence Time',
  '체류시간 (τ)': 'Residence Time (τ)',
  '평균 체류시간 (τ)': 'Mean Residence Time (τ)',
  '공간 시간 (τ)': 'Space Time (τ)',
  '회분 반응 시간': 'Batch Reaction Time',
  '건조 원료 유량': 'Dry Feed Rate',
  '원료 공급 유량': 'Feed Mass Flow Rate',
  '합성가스 공급 유량': 'Syngas Feed Rate',
  '에틸벤젠 공급 유량': 'Ethylbenzene Feed Rate',
  '프로판 공급 유량': 'Propane Feed Rate',
  'EO 공급 유량': 'EO Feed Rate',
  '에틸렌 옥사이드(EO) 공급 유량': 'EO Feed Rate',
  '액상 총 공급 유량': 'Liquid Total Feed Rate',
  '초기 액상 총 투입량': 'Initial Liquid Charge',
  '초기 EO 투입량': 'Initial EO Charge',
  '초기 프로판 투입량': 'Initial Propane Charge',
  '초기 합성가스 투입량': 'Initial Syngas Charge',
  '관 내경': 'Tube Inner Diameter',
  '코일 길이': 'Coil Length',
  '공간 속도 (GHSV)': 'Space Velocity (GHSV)',
  '중량 공간 속도 (WHSV)': 'Weight Hourly Space Velocity (WHSV)',
  '촉매 충전량': 'Catalyst Loading',
  '촉매 / 원료 질량비': 'Catalyst / Feed Ratio',
  '산 촉매 투입비 (Amberlyst-15)': 'Acid Catalyst Loading (Amberlyst-15)',
  'H₂ 몰분율': 'H₂ Mole Fraction',
  'CO 몰분율': 'CO Mole Fraction',
  'CO₂ 몰분율': 'CO₂ Mole Fraction',
};

export function translateFieldLabel(label: string, lang: Lang = _currentPrefs.lang): string {
  if (lang !== 'en') return label;
  return _FIELD_LABELS_EN[label] || label;
}

const _EXACT_TEXT_EN: Record<string, string> = {
  '체류시간 고정 · 코일 길이 계산': 'Fixed Residence Time · Solve Coil Length',
  '코일 형상 고정 · 체류시간 계산': 'Fixed Coil Geometry · Solve Residence Time',
  '흡열 (가열 필요)': 'Endothermic (Heating)',
  '발열 (냉각·열회수)': 'Exothermic (Cooling / Heat Recovery)',
  '열적 중립': 'Thermally Neutral',
  '미산출': 'N/A',
  'Cantera 정밀 부분몰 엔탈피 차 (입구 T_in, P_in → 출구 T_out, P_out 현열+반응열 포함)':
    'Exact Cantera partial molar enthalpy delta (T_in, P_in → T_out, P_out incl. sensible + reaction heat)',
  'NIST 표준 생성엔탈피 ΔH_f,298°(기상) 기반 등온 반응열 추정 (현열·열손실 제외)':
    'Estimated isothermal reaction heat via NIST ΔH_f,298° (gas phase; excl. sensible heat & loss)',
  'NIST 표준 생성엔탈피 ΔH_f,298°(액상) 기반 등온 반응열 추정 (현열·열손실 제외)':
    'Estimated isothermal reaction heat via NIST ΔH_f,298° (liquid phase; excl. sensible heat & loss)',
  '단일 통과 반응기의 한계 반응물 전환율·화학량론 선택도를 일정하게 유지한 정상상태 성분별 질량수지 근사(Tear-Stream 수렴)입니다. 불활성 누적이나 조성 변화에 따른 반응속도식 재적분 및 기액평형 분리탑(Flash/Distillation) 에너지수지는 포함하지 않습니다.':
    'Steady-state component mass-balance tear-stream approximation holding single-pass conversion and stoichiometry constant. Does not re-integrate kinetics for shifted recycle composition or model VLE flash/distillation energy duties.',
  '신선 원료 (Fresh Feed)': 'Fresh Feed',
  '반응기 유입 (Fresh+Recycle)': 'Reactor Inlet (Fresh+Recycle)',
  '반응기 출구 (Effluent)': 'Reactor Effluent',
  '제품 회수 (Product)': 'Product Recovery',
  '미반응 분리탑 상부': 'Unconverted Overhead',
  '퍼지 배출 (Purge)': 'Purge Vent',
  '재순환 복귀 (Recycle)': 'Recycle Return',
};

export function translateExact(text: string | undefined | null, lang: Lang = _currentPrefs.lang): string {
  if (!text) return '';
  if (lang !== 'en') return text;
  return _EXACT_TEXT_EN[text] || text;
}

const _ESC = (v: unknown) =>
  String(v ?? '').replace(/[&<>"']/g, ch => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[ch]!));

export function renderSettingsModal(open: boolean, prefs: UserPrefs): string {
  if (!open) return '';
  const en = prefs.lang === 'en';
  return `
    <div class="cmd-backdrop" id="settings-backdrop" role="dialog" aria-modal="true" aria-label="${en ? 'Preferences' : '사용자 환경 설정'}">
      <div class="settings-modal">
        <div class="settings-head">
          <div>
            <h3>${en ? 'Workspace Preferences' : '사용자 환경 설정'}</h3>
            <small>${en ? 'LANGUAGE · THEME · DENSITY · PRECISION' : '언어 · 화면 테마 · 정보 밀도 · 소수점 자릿수'}</small>
          </div>
          <button type="button" class="cmd-close" id="settings-close-btn" aria-label="${en ? 'Close' : '닫기'}">ESC</button>
        </div>

        <div class="settings-body">
          <div class="settings-row">
            <div>
              <strong>${en ? 'Language' : '언어 (Language)'}</strong>
              <small>${en ? 'Switch interface text between Korean and English.' : '화면 메뉴·도구·안내 문구를 한국어/영어로 즉시 전환합니다.'}</small>
            </div>
            <div class="settings-seg" role="group" aria-label="${en ? 'Language selection' : '언어 선택'}">
              <button type="button" class="settings-seg-btn ${prefs.lang === 'ko' ? 'active' : ''}" data-pref-lang="ko">한국어 (기본)</button>
              <button type="button" class="settings-seg-btn ${prefs.lang === 'en' ? 'active' : ''}" data-pref-lang="en">English</button>
            </div>
          </div>

          <div class="settings-row">
            <div>
              <strong>${en ? 'Appearance Theme' : '화면 테마 (Theme)'}</strong>
              <small>${en ? 'Choose crisp light mode or low-glare dark mode.' : '밝은 공학 표준 테마 또는 눈의 피로가 적은 다크 모드.'}</small>
            </div>
            <div class="settings-seg" role="group" aria-label="${en ? 'Theme selection' : '테마 선택'}">
              <button type="button" class="settings-seg-btn ${prefs.theme === 'light' ? 'active' : ''}" data-pref-theme="light">${en ? '☀ Light' : '☀ 라이트'}</button>
              <button type="button" class="settings-seg-btn ${prefs.theme === 'dark' ? 'active' : ''}" data-pref-theme="dark">${en ? '☾ Dark' : '☾ 다크'}</button>
            </div>
          </div>

          <div class="settings-row">
            <div>
              <strong>${en ? 'Table & Layout Density' : '화면 정보 밀도 (Density)'}</strong>
              <small>${en ? 'Compact mode fits more stream & matrix data on screen.' : '컴팩트 모드는 스트림표와 히트맵을 한 화면에 더 많이 표시합니다.'}</small>
            </div>
            <div class="settings-seg" role="group" aria-label="${en ? 'Density selection' : '밀도 선택'}">
              <button type="button" class="settings-seg-btn ${prefs.density === 'comfortable' ? 'active' : ''}" data-pref-density="comfortable">${en ? 'Comfortable' : '표준'}</button>
              <button type="button" class="settings-seg-btn ${prefs.density === 'compact' ? 'active' : ''}" data-pref-density="compact">${en ? 'Compact' : '컴팩트'}</button>
            </div>
          </div>

          <div class="settings-row">
            <div>
              <strong>${en ? 'Default Decimal Precision' : '기본 숫자 소수점 (Precision)'}</strong>
              <small>${en ? 'Controls displayed digits for KPI & stream readouts.' : 'KPI·스트림표 등 주요 공학 수치의 기본 표시 자릿수입니다.'}</small>
            </div>
            <div class="settings-seg" role="group" aria-label="${en ? 'Decimal precision' : '소수점 자릿수'}">
              ${([2, 3, 4] as Decimals[]).map(d => `<button type="button" class="settings-seg-btn ${prefs.decimals === d ? 'active' : ''}" data-pref-decimals="${d}">${en ? `${d} dp` : `${d}자리`}</button>`).join('')}
            </div>
          </div>

          <p class="eng-micro-note" style="margin-top:4px">
            ${_ESC(
              en
                ? 'Preferences save automatically in your browser (localStorage). Scientific citations, raw server diagnostics, and natural-language prompt replies stay in their original source language.'
                : '설정은 브라우저(localStorage)에 자동 저장됩니다. 학술 문헌 원문 출처, 서버 진단 원문, 한국어/영어 자연어 응답은 원문 그대로 보존됩니다.'
            )}
          </p>
        </div>

        <div class="settings-foot">
          <button type="button" class="button sm" id="settings-reset-btn">${en ? 'Reset Defaults' : '기본값 초기화'}</button>
          <button type="button" class="button primary sm" id="settings-done-btn">${en ? 'Done' : '완료'}</button>
        </div>
      </div>
    </div>`;
}
