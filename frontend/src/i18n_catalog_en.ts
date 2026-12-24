/**
 * Complete exact English translations and dynamic sentence templates for all
 * backend-originated Korean catalog entries:
 *   - 24 model solver summaries, limitations, and feed options
 *   - 21 literature benchmark titles, observed labels, and condition summaries
 *   - 26 typical commercial process descriptions
 *   - Dynamic pattern formatters for model_selector, public_benchmarks,
 *     compute_device, continual_learning, and aspen_tools messages.
 */

export const EXACT_CATALOG_EN: Record<string, string> = {
  // === Field labels (supplements i18n.ts _FIELD_LABELS_EN) ===
  '개질 압력': 'Reforming Pressure',
  '개질관 입구 온도': 'Reformer Inlet Temperature',
  '개질관 출구 온도': 'Reformer Outlet Temperature',
  '공간속도 (GHSV)': 'Space Velocity (GHSV)',
  '공간속도 (WHSV)': 'Space Velocity (WHSV)',
  '기체 공간속도 (GHSV)': 'Gas Hourly Space Velocity (GHSV)',
  '메탄 공급 유량': 'Methane Feed Rate',
  '메탄 기준 공간속도 (WHSV)': 'Methane-Basis WHSV',
  '반응 절대압력': 'Reaction Abs. Pressure',
  '반응기 온도': 'Reactor Temperature',
  '불활성 가스(Ar) 함량': 'Inert Gas (Ar) Content',
  '스팀 / 메탄 몰비 (S/C)': 'Steam / Methane Molar Ratio (S/C)',
  '스팀 / 에틸벤젠 몰비': 'Steam / Ethylbenzene Molar Ratio',
  '스팀 / 원료 질량비': 'Steam / Feed Mass Ratio',
  '슬러리 온도': 'Slurry Temperature',
  '운전 압력 (정압 유지)': 'Operating Pressure (Constant)',
  '유동층 개질 온도': 'Fluidized-Bed Reforming Temperature',
  '유동층 온도': 'Fluidized-Bed Temperature',
  '유입 CO 몰분율': 'Inlet CO Mole Fraction',
  '유입 CO₂ 몰분율': 'Inlet CO₂ Mole Fraction',
  '유입 H₂ 몰분율': 'Inlet H₂ Mole Fraction',
  '초기 CO 몰분율': 'Initial CO Mole Fraction',
  '초기 CO₂ 몰분율': 'Initial CO₂ Mole Fraction',
  '초기 H₂ / 프로판 몰비': 'Initial H₂ / Propane Molar Ratio',
  '초기 H₂ 몰분율': 'Initial H₂ Mole Fraction',
  '촉매 / 초기 가스 질량비': 'Catalyst / Initial Gas Mass Ratio',
  '촉매 / 초기 프로판 질량비': 'Catalyst / Initial Propane Mass Ratio',
  '촉매층 입구 온도': 'Catalyst Bed Inlet Temperature',
  '촉매층 출구 온도': 'Catalyst Bed Outlet Temperature',
  '평형 온도': 'Equilibrium Temperature',

  // === Feed components ===
  '1-헥센': '1-Hexene',
  'n-옥탄': 'n-Octane',
  'n-펜탄': 'n-Pentane',
  'n-헥산': 'n-Hexane',
  'n-헵탄': 'n-Heptane',
  '사이클로헥산': 'Cyclohexane',

  // === Benchmark observed_label ===
  '1,3-부타디엔 수율': '1,3-Butadiene Yield',
  'MEG 몰 선택도': 'MEG Molar Selectivity',
  '메탄올 단일통과 수율': 'Methanol Single-Pass Yield',
  '벤젠 수율': 'Benzene Yield',
  '수소 질량 수율 (CH₄ 기준)': 'Hydrogen Mass Yield (CH₄ basis)',
  '스티렌 1단 출구 질량 수율': 'Styrene 1st-Stage Outlet Mass Yield',
  '스티렌 질량 수율': 'Styrene Mass Yield',
  '슬러리 CSTR 메탄올 수율': 'Slurry CSTR Methanol Yield',
  '암모니아 단일통과 수율': 'Ammonia Single-Pass Yield',
  '에틸렌 단일통과 수율': 'Ethylene Single-Pass Yield',
  '에틸렌 수율': 'Ethylene Yield',
  '초산에틸 질량 수율': 'Ethyl Acetate Mass Yield',
  '프로필렌 병산 수율': 'Propylene Co-product Yield',
  '프로필렌 질량 수율': 'Propylene Mass Yield',

  // === Benchmark titles ===
  'Air Products / U.S. DOE LaPorte LPMEOH™ 액상 슬러리 기포탑 (CSTR, 250°C, 52 bar)':
    'Air Products / U.S. DOE LaPorte LPMEOH™ Slurry Bubble Column (CSTR, 250°C, 52 bar)',
  'Fe₂O₃-K₂O 촉매 에틸벤젠 탈수소화 고정층 기준 (620°C, 1.1 bar)':
    'Fe₂O₃-K₂O Fixed-Bed Ethylbenzene Dehydrogenation Ref. (620°C, 1.1 bar)',
  'Lurgi / ICI 51-2 고정층 메탄올 합성 기준 (250°C, 50 bar)':
    'Lurgi / ICI 51-2 Fixed-Bed Methanol Synthesis Ref. (250°C, 50 bar)',
  'Pt-Sn/Al₂O₃ 고정층 PDH 실험 기준 (610°C)':
    'Pt-Sn/Al₂O₃ Fixed-Bed PDH Experimental Ref. (610°C)',
  'Pt-Sn/θ-Al₂O₃ 고정층 고온 PDH 실험 기준 (620°C, WHSV 6 h⁻¹)':
    'Pt-Sn/θ-Al₂O₃ High-Temp Fixed-Bed PDH Ref. (620°C, WHSV 6 h⁻¹)',
  'Xu & Froment 상용 스팀 메탄 개질관 기준 (550→850°C, 20 bar, S/C 3.0)':
    'Xu & Froment Commercial SMR Tube Ref. (550→850°C, 20 bar, S/C 3.0)',
  '겐트대 LCT 파라핀계 FT 나프타 스팀 크래킹 실험 기준 (COT 850°C)':
    'Ghent Univ. LCT Paraffinic FT Naphtha Cracking Ref. (COT 850°C)',
  '고압 하버-보슈 3단 합성탑 기준 (200 bar)':
    'High-Pressure Haber-Bosch 3-Bed Converter Ref. (200 bar)',
  '나프타 스팀 크래킹 C4 유분 1,3-부타디엔 기준 (COT 835°C)':
    'Naphtha Steam Cracking C4 1,3-Butadiene Ref. (COT 835°C)',
  '나프타 열분해 가솔린(Pygas) 벤젠·방향족 기준 (COT 845°C)':
    'Naphtha Pygas Benzene & Aromatics Ref. (COT 845°C)',
  '상용 35만톤/년 스티렌 공정 1단 단열 고정층 출구 실측 기준 (620°C, 0.5 bar)':
    'Commercial 350 kt/y Styrene 1st-Stage Adiabatic Bed Ref. (620°C, 0.5 bar)',
  '상용 Cu/ZnO/Al₂O₃ 직접 CO₂ 수소화 고정층 실험 기준 (240°C, 50 bar)':
    'Commercial Cu/ZnO/Al₂O₃ Direct CO₂ Hydrogenation Fixed-Bed Ref. (240°C, 50 bar)',
  '상용 나프타 스팀 크래킹 코일 기준 (COT 850°C)':
    'Commercial Naphtha Steam Cracking Coil Ref. (COT 850°C)',
  '상용 무촉매 관형(PFR) 에틸렌옥사이드 수화 공정 기준 (170°C, H₂O/EO 15:1)':
    'Commercial Non-Catalytic EO Hydration PFR Ref. (170°C, H₂O/EO 15:1)',
  '상용 에탄 가스 크래커 코일 기준 (COT 840°C)':
    'Commercial Ethane Gas Cracker Coil Ref. (COT 840°C)',
  '액상 회분식(BR) 초산+에탄올 에스터화 실험 기준 (75°C, 1:1 몰비)':
    'Liquid-Phase Batch (BR) Acetic Acid + Ethanol Esterification Ref. (75°C, 1:1)',
  '연속 교반탱크(CSTR) EO 수화 반응기 비교 기준 (170°C, H₂O/EO 12:1)':
    'CSTR EO Hydration Reactor Comparison Ref. (170°C, H₂O/EO 12:1)',
  '연속 교반탱크(CSTR) 초산에틸 에스터화 비교 기준 (75°C, τ 60분)':
    'CSTR Ethyl Acetate Esterification Comparison Ref. (75°C, τ 60 min)',
  '유동층/완전혼합 PDH 반응기 기준 (610°C)':
    'Fluidized-Bed / Well-Mixed PDH Reactor Ref. (610°C)',
  '저가혹도 나프타 스팀 크래킹 프로필렌 병산 기준 (COT 805°C)':
    'Low-Severity Naphtha Cracking Propylene Co-product Ref. (COT 805°C)',
  '하버-보슈 상용 촉매 합성탑 기준 (150 bar, 400→465°C)':
    'Haber-Bosch Commercial Synthesis Converter Ref. (150 bar, 400→465°C)',

  // === Benchmark environment_summary ===
  '고압 액상 관형 반응기(PFR), 170°C, 20 bar(액상 유지), 물/EO 몰비 15:1, 체류시간 30분':
    'High-pressure liquid PFR, 170°C, 20 bar (liquid phase), H₂O/EO = 15:1, τ = 30 min',
  '고정층 다관형 PFR, ICI 51-2 Cu/ZnO/Al₂O₃ 촉매, 180–280°C, 15–51 bar(상용 Lurgi ~50–67 bar)':
    'Multi-tubular fixed-bed PFR, ICI 51-2 Cu/ZnO/Al₂O₃, 180–280°C, 15–51 bar (Lurgi ~50–67 bar)',
  '고정층 다단 PFR, 200 bar, 400→465°C, H₂/N₂ = 3.0, 평형 접근도 ~80–90%':
    'Multi-bed fixed-bed PFR, 200 bar, 400→465°C, H₂/N₂ = 3.0, ~80–90% equilibrium approach',
  '고정층 촉매 PFR, Fe₂O₃-K₂O 촉매, 600–640°C, 0.8–1.2 bar, 스팀/EB 몰비 10, WHSV 0.3–0.6 h⁻¹':
    'Fixed-bed catalytic PFR, Fe₂O₃-K₂O, 600–640°C, 0.8–1.2 bar, Steam/EB = 10, WHSV 0.3–0.6 h⁻¹',
  '고정층 촉매 PFR, Pt-Sn/Al₂O₃ 촉매, 600–620°C, 1.0–1.2 bar, H₂/C₃H₈ = 0.4–1.0, WHSV 2–4 h⁻¹':
    'Fixed-bed catalytic PFR, Pt-Sn/Al₂O₃, 600–620°C, 1.0–1.2 bar, H₂/C₃H₈ = 0.4–1.0, WHSV 2–4 h⁻¹',
  '고정층 촉매 개질관(PFR), Ni/MgAl₂O₄ 촉매, 550→850°C, 20 bar, S/C = 3.0, WHSV 2.0 h⁻¹':
    'Fixed-bed catalytic reformer (PFR), Ni/MgAl₂O₄, 550→850°C, 20 bar, S/C = 3.0, WHSV 2.0 h⁻¹',
  '고정층 촉매 합성탑(PFR), 촉진 철(Fe) 촉매, 150 bar, 400→465°C, H₂/N₂ = 3.0, Ar 2 mol%, GHSV 12,000 h⁻¹':
    'Fixed-bed converter (PFR), promoted Fe catalyst, 150 bar, 400→465°C, H₂/N₂ = 3.0, 2 mol% Ar, GHSV 12,000 h⁻¹',
  '관형 가스 크래커(PFR), 에탄 주성분 가스 원료, COT 840°C, 1.7 bar, 스팀비 0.35 kg/kg, τ 0.35 s':
    'Tubular gas cracker (PFR), ethane-rich feed, COT 840°C, 1.7 bar, steam ratio 0.35 kg/kg, τ 0.35 s',
  '관형 열분해로(PFR), 나프텐/방향족 함량 높은 나프타 원료, COT 845°C, τ 0.28 s':
    'Tubular furnace (PFR), naphthenic/aromatic-rich naphtha, COT 845°C, τ 0.28 s',
  '관형 열분해로(PFR), 사이클로알칸·C6/C7 리치 나프타, COT 835°C, 스팀비 0.55 kg/kg':
    'Tubular furnace (PFR), cycloalkane / C6–C7-rich naphtha, COT 835°C, steam ratio 0.55 kg/kg',
  '관형 열분해로(PFR), 액상 나프타 원료, COT 850°C, 스팀/원료 0.6 kg/kg, 체류시간 0.25 s, 1.0–1.7 bar':
    'Tubular furnace (PFR), liquid naphtha feed, COT 850°C, steam/feed 0.6 kg/kg, τ 0.25 s, 1.0–1.7 bar',
  '관형 열분해로(PFR), 저가혹도 나프타 운전(COT 800–810°C, 스팀비 0.5, τ 0.22 s)':
    'Tubular furnace (PFR), low-severity naphtha (COT 800–810°C, steam ratio 0.5, τ 0.22 s)',
  '벤치스케일 고정층 PFR(촉매 160 g), H₂:CO₂ = 3:1(CO 무첨가), 240°C, 50 bar, WHSV 0.63 h⁻¹':
    'Bench-scale fixed-bed PFR (160 g catalyst), H₂:CO₂ = 3:1 (CO-free), 240°C, 50 bar, WHSV 0.63 h⁻¹',
  '벤치스케일 관형 열분해로(PFR), 수소화처리 FT 파라핀 나프타, COT 850°C, 1.7 bar, S/HC 0.5, τ 0.25 s':
    'Bench-scale tubular furnace (PFR), hydrotreated FT paraffinic naphtha, COT 850°C, 1.7 bar, S/HC 0.5, τ 0.25 s',
  '상용 진공 고정층 PFR(1단 반응기 단독), MacroCat-201S(K-Fe₂O₃), 620°C, 0.50 bar, S/EB 6.78, WHSV 0.42 h⁻¹':
    'Commercial vacuum fixed-bed PFR (1st stage only), MacroCat-201S (K-Fe₂O₃), 620°C, 0.50 bar, S/EB 6.78, WHSV 0.42 h⁻¹',
  '석영 고정층 촉매 PFR, Pt-Sn/θ-Al₂O₃, 620°C, 유효압력 0.921 bar(C₃H₈:N₂=10:1), WHSV 6.0 h⁻¹':
    'Quartz fixed-bed PFR, Pt-Sn/θ-Al₂O₃, 620°C, P_eff 0.921 bar (C₃H₈:N₂ = 10:1), WHSV 6.0 h⁻¹',
  '액상 슬러리 기포탑(완전혼합 CSTR 근사), 미네랄오일 내 Cu/ZnO/Al₂O₃ 현탁, 250–257°C(530 K), 50–55 bar':
    'Liquid slurry bubble column (CSTR approx.), Cu/ZnO/Al₂O₃ in mineral oil, 250–257°C (530 K), 50–55 bar',
  '액상 회분식 반응기(BR), 산 촉매(Amberlyst-15 / H₂SO₄ 5 wt%), 75°C, 1 atm, EtOH/AcOH = 1.0–1.5, 60분':
    'Liquid-phase batch reactor (BR), acid catalyst (Amberlyst-15 / H₂SO₄ 5 wt%), 75°C, 1 atm, EtOH/AcOH = 1.0–1.5, 60 min',
  '연속 교반탱크 반응기(CSTR), 170°C, 물/EO 몰비 12:1, 체류시간 30분':
    'Continuous stirred-tank reactor (CSTR), 170°C, H₂O/EO = 12:1, τ = 30 min',
  '연속 교반탱크 반응기(CSTR), 액상 75°C, 체류시간 60분, EtOH/AcOH = 1.5, 촉매 5 wt%':
    'Continuous stirred-tank reactor (CSTR), liquid 75°C, τ = 60 min, EtOH/AcOH = 1.5, 5 wt% catalyst',
  '유동층 완전혼합(CSTR 근사), 연속 촉매 재생·등온 열공급, 610°C, 1.2 bar, H₂/C₃H₈ = 0.4':
    'Fluidized-bed well-mixed (CSTR approx.), continuous regen & isothermal heating, 610°C, 1.2 bar, H₂/C₃H₈ = 0.4',

  // === Typical commercial processes ===
  'Air Products LPMEOH™ 슬러리 CSTR (LaPorte 실증 공정)': 'Air Products LPMEOH™ Slurry CSTR (LaPorte Demo)',
  'Berty 내부 순환식 촉매 평가기 / 완전 혼합 합성조': 'Berty Internal-Recycle Reactor / Well-Mixed Converter',
  'CSTR 선택도 비교 분석 / 저온 산촉매 교반 반응기': 'CSTR Selectivity Study / Stirred Acid-Catalyzed Reactor',
  'CSTR 에틸벤젠 탈수소화 부생 방향족 평가': 'CSTR EB Dehydrogenation Byproduct Aromatics Evaluation',
  'Fe₂O₃-K₂O 촉매 진공/저압 고정층 탈수소화(PFR)': 'Fe₂O₃-K₂O Vacuum / Low-Pressure Fixed-Bed Dehydrogenation (PFR)',
  'Lurgi 관형 고정층(50~80 bar, 220~270°C), Haldor Topsøe 고정층': 'Lurgi Multi-Tubular Fixed Bed (50–80 bar, 220–270°C), Haldor Topsøe',
  'UOP Oleflex / Lummus Catofin 고정층 PDH, 저가혹도 나프타 크래킹': 'UOP Oleflex / Lummus Catofin Fixed-Bed PDH, Low-Severity Cracking',
  '가압 회분식 오토클레이브 EO 수화 시험 (BR)': 'Pressurized Batch Autoclave EO Hydration Test (BR)',
  '개질 온도·압력·S/C 비별 평형 상한 탐색': 'Equilibrium Ceiling Screening vs. T, P & S/C Ratio',
  '고압 철계 촉매 다단 고정층 합성탑 (150~250 bar, 400~480°C)': 'High-Pressure Fe-Catalyst Multi-Bed Converter (150–250 bar, 400–480°C)',
  '고압 회분식 슬러리 오토클레이브 촉매 시험': 'High-Pressure Batch Slurry Autoclave Catalyst Screening',
  '고체산 촉매 충전 관형 에스터화 반응기 (PFR)': 'Solid-Acid Packed Tubular Esterification Reactor (PFR)',
  '공정 설계 초기 온도-압력 평형 창 탐색': 'Early-Stage T–P Thermodynamic Equilibrium Window Screening',
  '나프타 스팀 크래킹 Pygas 회수(PFR), 방향족 탈알킬 부생 분석': 'Naphtha Cracker Pygas Recovery (PFR), Dealkylation Aromatics Analysis',
  '나프타 스팀 크래킹 코일(JetSurF 2.0), 에탄 가스 크래킹 코일(GRI-Mech 3.0)': 'Naphtha Cracking Coil (JetSurF 2.0), Ethane Gas Coil (GRI-Mech 3.0)',
  '나프타 스팀 크래킹 코일(PFR) → C4 추출증류 회수': 'Naphtha Cracking Coil (PFR) → C4 Extractive Distillation',
  '산촉매 회분식 교반 에스터화 반응기 (60~85°C, 1~3시간)': 'Acid-Catalyzed Batch Stirred Esterification (60–85°C, 1–3 h)',
  '상용 Top-fired/Side-fired Ni 촉매 SMR 관형 개질로': 'Commercial Top-/Side-Fired Ni-Catalyst SMR Tubular Reformer',
  '상용 무촉매 고온·고압 관형 EO 열수화 반응기 (150~200°C, PFR)': 'Commercial Non-Catalytic HP/HT Tubular EO Hydration (150–200°C, PFR)',
  '연속 교반 탱크 에스터화 공정 (CSTR / 다단 CSTR)': 'Continuous Stirred-Tank Esterification (CSTR / Cascade)',
  '유동층 개질기 / 무구배 촉매 평가 CSTR': 'Fluidized-Bed Reformer / Gradientless Catalyst Evaluation CSTR',
  '유동층 촉매 탈수소화(Fluidized-Bed PDH, FCDh)': 'Fluidized-Bed Catalytic Dehydrogenation (PDH, FCDh)',
  '유동층/무구배 등온 탈수소화 CSTR': 'Fluidized-Bed / Gradientless Isothermal Dehydrogenation CSTR',
  '진공도 및 스팀 희석비에 따른 평형 전환율 탐색': 'Equilibrium Conversion Screening vs. Vacuum & Steam Ratio',
  '합성가스 모듈(SN) 및 압력-온도 평형 한계 스크리닝': 'Syngas Module (SN) & P–T Equilibrium Limit Screening',
  '회분식 오토클레이브 촉매 활성 평가': 'Batch Autoclave Catalyst Activity Evaluation',

  // === Solver summaries (all 21 distinct) ===
  'CO₂ 수소화 + RWGS 동시 평형 해법 (Graaf 상수)': 'CO₂ Hydrogenation + RWGS Simultaneous Equilibrium (Graaf)',
  'CSTR 대수 정상상태 해법 (Bussche-Froment LHHW)': 'CSTR Steady-State Algebraic Solver (Bussche-Froment LHHW)',
  'CSTR 대수 정상상태 해법 (Dyson-Simon 속도식)': 'CSTR Steady-State Algebraic Solver (Dyson-Simon Kinetics)',
  'CSTR 대수 정상상태 해법 (F₀ − F + W·r(F) = 0)': 'CSTR Steady-State Algebraic Solver (F₀ − F + W·r(F) = 0)',
  'CSTR 대수 정상상태 해법 (Sheel-Crowe / Lee 3반응)': 'CSTR Steady-State Algebraic Solver (Sheel-Crowe / Lee 3-rxn)',
  'CSTR 대수 정상상태 해법 (Xu-Froment 3반응 LHHW)': 'CSTR Steady-State Algebraic Solver (Xu-Froment 3-rxn LHHW)',
  'CSTR 정상상태 대수 해법 (C₀ − C + τ·r(C) = 0)': 'CSTR Steady-State Algebraic Solver (C₀ − C + τ·r(C) = 0)',
  'Cantera 3.2 + SciPy BDF (348성분 · 2,163반응)': 'Cantera 3.2 + SciPy BDF (348 species · 2,163 reactions)',
  'Cantera 3.2 + SciPy BDF (GRI-Mech 3.0 · 53성분 · 325반응)': 'Cantera 3.2 + SciPy BDF (GRI-Mech 3.0 · 53 species · 325 reactions)',
  'Cantera 3.2 Gibbs 자유에너지 최소화 (GRI-Mech 3.0 NASA 열역학)': 'Cantera 3.2 Gibbs Free-Energy Minimization (GRI-Mech 3.0 NASA)',
  'SciPy BDF 액상 관형 PFR ODE (dC/dτ = r(C))': 'SciPy BDF Liquid Tubular PFR ODE (dC/dτ = r(C))',
  'SciPy BDF 액상 관형 PFR ODE (축차 수화 반응)': 'SciPy BDF Liquid Tubular PFR ODE (Series Hydration)',
  'SciPy BDF 액상 회분식 ODE (dC/dt = r(C))': 'SciPy BDF Liquid Batch ODE (dC/dt = r(C))',
  'SciPy BDF 촉매층 PFR 적분 (CO₂ 수소화 + RWGS LHHW)': 'SciPy BDF Catalytic PFR Integration (CO₂ Hydr. + RWGS LHHW)',
  'SciPy BDF 촉매층 PFR 적분 (Dyson-Simon fugacity 보정)': 'SciPy BDF Catalytic PFR Integration (Dyson-Simon + fugacity)',
  'SciPy BDF 촉매층 PFR 적분 (LHHW 가역 + 부반응)': 'SciPy BDF Catalytic PFR Integration (LHHW reversible + side rxns)',
  'SciPy BDF 촉매층 PFR 적분 (Sheel-Crowe / Lee 3반응 속도식)': 'SciPy BDF Catalytic PFR Integration (Sheel-Crowe / Lee 3-rxn)',
  'SciPy BDF 촉매층 PFR 적분 (Xu-Froment 3반응 LHHW)': 'SciPy BDF Catalytic PFR Integration (Xu-Froment 3-rxn LHHW)',
  'SciPy BDF 회분식 ODE 적분 (dN/dt = W_cat · r(N))': 'SciPy BDF Batch ODE Integration (dN/dt = W_cat · r(N))',
  'SciPy Brentq 가역 평형 해법': 'SciPy Brentq Reversible Equilibrium Solver',
  'SciPy Brentq 비이상 퓨개시티 평형 해법': 'SciPy Brentq Non-Ideal Fugacity Equilibrium Solver',

  // === Model limitations (all 47 distinct) ===
  'C4+ 중질 방향족 및 코킹·벽 열전달 에너지수지는 포함하지 않으며, 선형 온도·압력 프로파일을 사용합니다.':
    'Excludes C4+ heavy aromatics, coking, and wall heat-transfer energy balance; assumes linear T and P profiles.',
  'Cantera 내장 GRI-Mech 3.0(53성분·325반응) 상세 라디칼 메커니즘을 에탄/프로판 가스 크래킹 PFR에 직접 적분합니다.':
    'Integrates Cantera built-in GRI-Mech 3.0 (53 species, 325 reactions) directly across the ethane/propane cracking PFR.',
  'Cantera의 Gibbs 자유에너지 최소화로 이상기체 열역학 평형 상한을 계산합니다.':
    'Computes the ideal-gas thermodynamic equilibrium ceiling via Cantera Gibbs free-energy minimization.',
  'Dyson & Simon (1968) 촉진 철 촉매 Temkin-Pyzhev 속도식과 비이상 기체 퓨개시티 보정을 사용합니다.':
    'Uses Dyson & Simon (1968) promoted-iron Temkin-Pyzhev kinetics with non-ideal gas fugacity corrections.',
  'Fe₂O₃-K₂O 촉매 기반 등온 플러그흐름(PFR) 3반응 속도식으로 스티렌 및 벤젠·톨루엔 부생을 계산합니다.':
    'Uses a 3-reaction isothermal PFR kinetic model on Fe₂O₃-K₂O to predict styrene plus benzene/toluene byproducts.',
  'JetSurF 2.0 상세 반응에는 2차·라디칼·역반응이 포함됩니다. 일차 분해만의 모델이 아닙니다.':
    'JetSurF 2.0 includes secondary, radical, and reverse reactions; it is not a simple first-order cracking model.',
  'Pt-Sn/Al₂O₃ 촉매 기반 등온 플러그흐름(PFR) LHHW 가역 속도식과 부반응(열분해·수소화분해)을 연립 적분합니다.':
    'Integrates reversible LHHW kinetics on Pt-Sn/Al₂O₃ together with thermal cracking and hydrogenolysis side reactions.',
  'Vanden Bussche & Froment (1996) Cu/ZnO/Al₂O₃ 촉매 속도식을 등온 이상기체 플러그흐름 반응기에 적용합니다.':
    'Applies Vanden Bussche & Froment (1996) Cu/ZnO/Al₂O₃ kinetics to an isothermal ideal-gas plug-flow reactor.',
  'Xu & Froment (1989) Ni/MgAl₂O₄ 촉매 LHHW 3반응 속도식을 선형 온도 프로파일 PFR에 적용합니다.':
    'Applies Xu & Froment (1989) Ni/MgAl₂O₄ 3-reaction LHHW kinetics to a PFR with linear temperature profile.',
  '고발열 CO-리치 합성가스(석탄·바이오매스 가스화) 처리 시 등온 제어가 우수한 대신, 역혼합으로 인해 동일 촉매량 기준 PFR보다 단일 통과 전환율이 낮습니다.':
    'Offers superior isothermal control for highly exothermic CO-rich syngas, but back-mixing reduces single-pass conversion vs. PFR at equal catalyst loading.',
  '고압 비이상성 퓨개시티 보정과 발열 냉각 열수지는 포함하지 않으며, 잔여 몰분율은 불활성 메탄(CH₄)으로 처리합니다.':
    'Excludes high-pressure fugacity non-ideality and cooling heat balances; remaining mole fraction is treated as inert CH₄.',
  '고압 액상 무촉매 EO 수화(EO+H₂O→MEG, EO+MEG→DEG)의 축차 2차 속도식(k₂/k₁=2.1)을 등온 조건에서 계산합니다.':
    'Solves isothermal series second-order kinetics (k₂/k₁ = 2.1) for non-catalytic liquid-phase EO hydration (EO→MEG→DEG).',
  '고차 글리콜(TEG 이상)과 단열 발열 온도 상승은 포함하지 않으며, PFR/BR과 CSTR 간의 MEG 선택도 차이를 명확히 비교할 수 있습니다.':
    'Excludes higher glycols (TEG+) and adiabatic exotherm, cleanly highlighting MEG selectivity differences between PFR/BR and CSTR.',
  '고체 탄소(코크) 석출상과 촉매 속도 제한은 포함하지 않습니다.':
    'Excludes solid carbon (coke) formation and catalytic kinetic limitations.',
  '공정 운전 조건 탐색 및 최대 이론 수율 한계 확인용으로 적합합니다.':
    'Intended for operating-window screening and upper-bound theoretical yield checks.',
  '기포상/에멀전상 물질전달 저항과 촉매 순환 재생 속도는 포함하지 않으며, 동일 촉매량 기준 PFR 대비 역혼합 효과를 정량 비교할 수 있습니다.':
    'Excludes bubble/emulsion mass-transfer resistance and catalyst circulation rate; quantifies back-mixing vs. PFR at equal catalyst load.',
  '나프타를 지원되는 8개 실제 분자의 질량 조성으로 근사합니다. C5+ 이소파라핀과 전체 PIONA 매핑은 지원하지 않습니다.':
    'Approximates naphtha using an 8-species surrogate mixture; full C5+ isoparaffin and complete PIONA mapping are not supported.',
  '내부 확산 유효인자(η=0.1)를 고정 적용하며, 복사 열전달·에너지수지는 연립하지 않습니다.':
    'Uses a fixed internal effectiveness factor (η = 0.1) and does not couple radiant heat transfer or energy balances.',
  '단열 온도 강하(실제 공정에서는 다단 재가열 필요)와 스팀 개질 부반응은 포함하지 않습니다.':
    'Excludes adiabatic temperature drop (commercial units use inter-stage reheating) and steam-reforming side reactions.',
  '단일 통과 수율이며 미반응 합성가스 재순환 공정 전체 수율과 구분됩니다.':
    'Reports single-pass yield, distinct from overall yield with unreacted syngas recycle.',
  '단일 통과(once-through) 수율이며, 미반응 가스 재순환 루프 전체 수율과 구분됩니다.':
    'Reports once-through yield, distinct from overall recycle-loop yield.',
  '독립 나프타 실측자료로 검증하거나 계수를 학습한 모델이 아닙니다. 공장 정확도·MAE는 확인되지 않았습니다.':
    'Not validated or fitted against independent commercial naphtha plant logs; plant-level MAE is unverified.',
  '동일 촉매량에서 역혼합으로 인해 고정층 PFR보다 에틸벤젠 전환율이 낮아지는 거동을 보여줍니다.':
    'Captures lower ethylbenzene conversion relative to fixed-bed PFR at equal catalyst loading due to back-mixing.',
  '등온·일정 밀도 액상 가역 2차 속도식(CH₃COOH + C₂H₅OH ⇌ CH₃COOC₂H₅ + H₂O)을 사용합니다.':
    'Uses isothermal, constant-density reversible second-order liquid-phase kinetics (AcOH + EtOH ⇌ EtOAc + H₂O).',
  '메탄올 합성과 역수성가스전환(RWGS)이 완전 평형에 도달했을 때의 이론 상한값을 계산합니다.':
    'Computes theoretical upper-bound yields when methanol synthesis and RWGS reach full thermodynamic equilibrium.',
  '비이상 액상 활동도계수(UNIQUAC/NRTL) 및 반응증류(물 연속 제거) 효과는 포함하지 않으므로 단일 반응기 평형 한계(~66% at 1:1)를 따릅니다.':
    'Excludes UNIQUAC/NRTL liquid activity coefficients and reactive distillation; follows the single-reactor equilibrium ceiling (~66% at 1:1).',
  '상용 LPMEOH™ 액상 슬러리 기포탑을 등온 완전혼합 CSTR(기액 평형 저항 무시)로 근사합니다.':
    'Approximates the commercial LPMEOH™ slurry bubble column as an isothermal well-mixed CSTR (neglecting G–L transfer resistance).',
  '생성물 NH₃의 강한 억제 효과로 인해 동일 공간속도에서 고정층 PFR보다 수율이 낮아지며, 상용 암모니아 생산에는 고정층 PFR이 표준입니다.':
    'Strong NH₃ product inhibition yields lower conversion than PFR at equal GHSV; multi-bed fixed-bed PFR is commercial standard.',
  '수율은 생성 성분 출구 질량유량/건조 원료 유입 질량유량입니다. 유입 스팀을 포함한 합계를 100%로 정규화하지 않습니다.':
    'Yield is outlet species mass flow divided by dry feed mass flow (steam dilution is not normalized into the denominator).',
  '실제 가스 크래커 공장 실측으로 보정되지 않은 공정 검토용 계산 결과입니다.':
    'First-principles engineering calculation not calibrated to commercial gas-cracker plant measurements.',
  '실제 개질기 관행에 맞춰 촉매 환원 유지용 미량 수소(CH₄ 대비 2 mol%)를 입구에 포함합니다.':
    'Includes trace inlet H₂ (2 mol% relative to CH₄) per industrial practice to keep the Ni catalyst reduced.',
  '실제 상용 PDH 공정(Oleflex/CATOFIN)의 현장 실측으로 보정되지 않은 검토용 모델입니다.':
    'Screening physics model not calibrated against commercial Oleflex/Catofin plant logs.',
  '실제 스티렌 공장 운전 데이터로 보정되지 않은 검토용 물리 모델입니다.':
    'Screening physics model not calibrated against commercial styrene plant operating data.',
  '실험실 무구배(Berty) 재순환 CSTR 또는 완전혼합 촉매층을 가정합니다.':
    'Assumes a lab gradientless (Berty) internal-recycle CSTR or well-mixed catalyst bed.',
  '열역학 평형 상한값(무한 체류시간)을 계산하므로, 반응속도 제한이 있는 실제 촉매층 출구 수율보다 높게 나옵니다.':
    'Computes thermodynamic equilibrium (infinite residence time), exceeding real rate-limited catalytic reactor outlets.',
  '온도·압력은 입력한 선형 프로파일입니다. 벽 열전달·에너지수지·압력강하 운동량수지를 연립해 풀지 않습니다.':
    'Uses user-specified linear T/P profiles without solving coupled wall heat transfer, energy, or momentum pressure-drop balances.',
  '원본 메커니즘의 기준 압력은 약 1 atm입니다. 입력 허용 범위가 검증된 압력 범위는 아닙니다.':
    'Original mechanism reference pressure is ~1 atm; allowed input bounds do not imply experimental validation at high pressure.',
  '유동층 개질기를 등온 완전혼합 CSTR로 모델링하며, 기포-에멀전 물질전달 제한은 포함하지 않습니다.':
    'Models the fluidized-bed reformer as an isothermal well-mixed CSTR without bubble–emulsion mass-transfer limits.',
  '유동층 에틸벤젠 탈수소화 반응기를 등온 완전혼합 CSTR로 모델링합니다.':
    'Models the fluidized-bed ethylbenzene dehydrogenation reactor as an isothermal well-mixed CSTR.',
  '유동층 촉매층을 등온 완전혼합 CSTR(F₀ − F + W·r = 0)로 모델링합니다.':
    'Models the fluidized catalyst bed as an isothermal well-mixed CSTR (F₀ − F + W·r = 0).',
  '장시간 회분 운전 시 촉매 코킹 비활성화는 반영하지 않습니다.':
    'Excludes catalyst coking deactivation during extended batch operation.',
  '정온·정압 조건의 실험실 회분식 오토클레이브 촉매 활성 평가용 모델입니다.':
    'Designed for isothermal, isobaric lab batch autoclave catalyst activity screening.',
  '정온·정압 회분식 촉매 오토클레이브(dN/dt = W_cat · r)로 실험실·파일럿 촉매 스크리닝 거동을 계산합니다.':
    'Models lab/pilot catalyst screening in an isothermal, isobaric batch autoclave (dN/dt = W_cat · r).',
  '주반응(EB ⇌ SM + H₂)의 이론 평형 상한만 계산하며, 벤젠·톨루엔 부반응과 반응속도 제한은 반영하지 않습니다.':
    'Computes only the main reaction equilibrium ceiling (EB ⇌ SM + H₂), excluding benzene/toluene side reactions and kinetics.',
  '촉매 반응속도 및 체류시간 제한은 반영하지 않습니다.':
    'Does not account for catalytic kinetics or finite residence-time limits.',
  '촉매 비활성화(코킹)와 단열 냉각 온도 강하는 포함하지 않으며, 등온 촉매층 기준으로 계산합니다.':
    'Assumes isothermal catalyst bed without coking deactivation or adiabatic cooling drop.',
  '촉매층 온도는 입구~출구 선형 프로파일을 사용하며, 단열 열수지·압력강하 및 내부 확산 저항 계수(η)는 고정값(η=0.65)으로 근사합니다.':
    'Uses a linear inlet-to-outlet bed temperature profile with fixed effectiveness factor (η = 0.65), excluding adiabatic heat balance and ΔP.',

  // === Compute device static strings ===
  '로컬 GPU LLM (Ollama 등) 선택 연동 가능 — 복합 자연어 해석 가속, 물리 수율 계산은 항상 실제 반응기 엔진이 수행':
    'Optional local GPU LLM (e.g., Ollama) — accelerates complex NL parsing while physics calculations always run in the reactor kernel',
  'CPU 네이티브 (Cantera 3.2 · SciPy SUNDIALS BDF — 단일 궤적 강성 ODE 적분은 CPU 전용)':
    'CPU Native (Cantera 3.2 · SciPy SUNDIALS BDF — single-trajectory stiff ODEs stay on CPU)',
  '현재 PC에서는 전용 GPU(NVIDIA CUDA / Apple MPS)가 감지되지 않아 CPU 최적 모드로 실행 중입니다. RTX 5070 등이 장착된 PC에서 실행하면 \'연산장치 다시 감지\' 버튼으로 GPU를 자동 인식해 활용할 수 있습니다.':
    'No dedicated GPU (NVIDIA CUDA / Apple MPS) detected; running in optimized CPU mode. On an RTX 5070 or Apple Silicon workstation, click Re-detect Devices to enable GPU acceleration.',
  '현재 PC에 GPU가 없어 CPU로 안전하게 실행 중입니다. RTX 5070 등이 있는 PC에서 실행하면 GPU가 자동 활성화됩니다.':
    'No dedicated GPU on this host; running safely on CPU. GPU acceleration auto-enables on CUDA/MPS workstations.',
  '사용자가 CPU 전용 모드를 선택했습니다.': 'CPU-only mode selected by user.',
  'CPU 모드로 동작 중입니다.': 'Running in CPU mode.',
  'GPU 하드웨어 감지됨 (PyTorch CUDA 설치 시 GPU 가속)': 'GPU detected (install PyTorch CUDA for acceleration)',
  '이 물질에 등록된 공개 문헌 벤치마크가 아직 없습니다. 내부 라이브러리에 실측 자료를 등록해 비교할 수 있습니다.':
    'No public literature benchmarks registered for this product yet. Import measured records into the Data Library to compare.',
  '기본 상용 운전 환경에서 가장 높은 반응기 재현성을 제공합니다.':
    'Offers the highest commercial reactor fidelity under standard operating conditions.',
  '반응속도론 기반 적분/대수 모델로 체류시간·공간속도 효과를 직접 반영합니다.':
    'Kinetics-based ODE/algebraic solver explicitly captures residence-time and space-velocity effects.',
  '열역학 평형 상한 탐색 모드에 최적화된 빠른 평형 해법입니다.':
    'Fast equilibrium solver optimized for thermodynamic ceiling screening.',
  '에탄/가스 원료 환경에 직접 대응하는 모델입니다.': 'Directly matches ethane / light-gas cracking feed conditions.',
  '나프타 원료 환경에 직접 대응하는 모델입니다.': 'Directly matches liquid naphtha cracking feed conditions.',
  '선택한 반응기 유형과 직접 일치하는 공개 벤치마크가 적어 참고 기준으로 표시합니다.':
    'Few direct benchmarks exist for this reactor type; showing closest reference study.',

  // === Governing equations (Step 2 cards) ===
  "dF_i/dW = r_i'(F)  또는  dF_i/dV = r_i(C)": "dF_i/dW = r_i'(F)  or  dF_i/dV = r_i(C)",
  "F_{i,0} - F_i + W·r_i'(F_out) = 0  (정상상태 대수 물질수지)": "F_{i,0} - F_i + W·r_i'(F_out) = 0  (steady-state algebraic balance)",
  "dN_i/dt = W_cat·r_i'(N(t))  또는  dC_i/dt = r_i(C(t))": "dN_i/dt = W_cat·r_i'(N(t))  or  dC_i/dt = r_i(C(t))",
  'ΔG = 0  또는  Π a_i^{ν_i} = K_eq(T)': 'ΔG = 0  or  Π a_i^{ν_i} = K_eq(T)',

  // === Literature report & seeded library record labels ===
  'BTX 방향족 (벤젠·톨루엔)': 'BTX Aromatics (Benzene / Toluene)',
  '기존 기본 조건 계산': 'Legacy baseline simulation',
  '기존 고정 코일 higher': 'Legacy fixed-coil (higher)',
  '기존 고정 코일 lower': 'Legacy fixed-coil (lower)',
  '기존 1차 반응 해석해 검산': 'Legacy 1st-order analytical verification',

  // === Model best_for (selector reasons[0]) ===
  '액상 나프타 원료 기반 에틸렌·프로필렌·부타디엔·BTX 병산 설계': 'Co-production design of ethylene, propylene, butadiene & BTX from liquid naphtha',
  '에탄/LPG 가스 원료 기반 고선택도 에틸렌 생산': 'High-selectivity ethylene production from ethane / LPG gas feed',
  '프로판 전용 고정층/이동층 고선택도 프로필렌(PDH PFR) 생산 환경': 'On-purpose fixed-/moving-bed high-selectivity PDH (PFR) propylene',
  '유동층 등온 연속재생 PDH(FCDh) 공정의 완전혼합 CSTR 환경': 'Fluidized-bed isothermal continuous-regen PDH (FCDh) CSTR',
  '회분식 오토클레이브에서 시간 경과에 따른 PDH 촉매 활성·선택도 평가': 'Batch autoclave time-course PDH catalyst activity & selectivity testing',
  '나프타 스팀 크래킹에서 에틸렌과 병산하는 복합 공정 환경': 'Co-product propylene alongside ethylene in naphtha steam cracking',
  '상용 다단 고정층 합성탑의 공간속도(GHSV)·온도 기반 단일 통과 수율 예측': 'Single-pass yield prediction by GHSV & T for commercial multi-bed converters',
  'Berty 무구배 반응기 및 완전혼합 촉매 합성 환경(NH₃ 저해 효과 포함)': 'Berty gradientless CSTR catalytic synthesis (incl. NH₃ inhibition)',
  '압력·온도·불활성 가스 변화에 따른 이론 열역학 평형 상한 빠른 탐색': 'Fast thermodynamic equilibrium ceiling screening vs. P, T & inerts',
  'Lurgi 관형 Cu/ZnO/Al₂O₃ 고정층 촉매의 CO₂ 수소화·RWGS 동시 적분': 'Coupled CO₂ hydrogenation & RWGS integration in Lurgi Cu/ZnO/Al₂O₃ fixed bed',
  'Air Products LPMEOH™ 액상 슬러리 CSTR의 등온 완전혼합 합성 모사': 'Isothermal well-mixed simulation of Air Products LPMEOH™ slurry CSTR',
  '고압 회분식 오토클레이브에서 시간에 따른 메탄올·수분 생성 추적': 'Batch autoclave time-course methanol & water formation tracking',
  '합성가스 조성·온도·압력에 따른 동시 열역학 평형 상한 탐색': 'Simultaneous equilibrium ceiling screening vs. syngas composition, T & P',
  'Ni 촉매 개질관(PFR)의 Xu-Froment 3반응 속도식 기반 출구 수율·H₂/CO 비 예측': 'Outlet yield & H₂/CO prediction via Xu-Froment 3-reaction Ni reformer PFR',
  '유동층/완전혼합 개질 CSTR 환경에서의 Xu-Froment 정상상태 해석': 'Steady-state Xu-Froment analysis in fluidized / well-mixed reforming CSTR',
  'Cantera Gibbs 자유에너지 최소화 기반 열역학 평형 상한 계산': 'Thermodynamic equilibrium ceiling via Cantera Gibbs minimization',
  'Fe₂O₃-K₂O 촉매 고정층(PFR)에서 스티렌 수율과 벤젠·톨루엔 부생 동시 예측': 'Styrene & benzene/toluene byproduct prediction in Fe₂O₃-K₂O fixed bed',
  '등온 유동층/완전혼합 CSTR 환경의 에틸벤젠 탈수소화 및 부생 비교': 'Isothermal fluidized-bed / well-mixed CSTR EB dehydrogenation comparison',
  '진공/저압·스팀 희석비에 따른 주반응 열역학 평형 상한 확인': 'Main-reaction equilibrium ceiling vs. vacuum & steam dilution ratio',
  '사이클로알칸·C6/C7 나프타 크래킹의 상세 C₄H₆ 수율 예측': 'Detailed C₄H₆ yield prediction from cycloalkane / C6–C7 naphtha cracking',
  '가스 크래킹(에탄/LPG) 대비 나프타 원료의 부타디엔 생성 차이 비교': 'Compare butadiene formation between gas cracking and naphtha feeds',
  '나프텐/방향족 리치 나프타 스팀 크래킹의 열분해 벤젠 수율 예측': 'Pyrolysis benzene yield prediction from naphthenic / aromatic-rich naphtha',
  '에틸벤젠 탈수소화 고정층(PFR) 중 탈알킬·수소화분해 벤젠/톨루엔 부생 평가': 'Benzene/toluene dealkylation byproducts in fixed-bed EB dehydrogenation',
  '에틸벤젠 탈수소화 완전혼합(CSTR) 환경의 방향족 부생 평가': 'Aromatics byproduct evaluation in well-mixed CSTR EB dehydrogenation',
  '산촉매 액상 피셔 에스터화의 표준 회분식(BR) 시간별 전환율·수율 예측': 'Time-course conversion & yield for acid-catalyzed liquid Fischer esterification (BR)',
  '연속 교반 탱크(CSTR) 액상 에스터화의 체류시간별 정상상태 수율 예측': 'Steady-state liquid esterification yield vs. τ in CSTR',
  '역혼합 없는 관형(PFR) 연속 액상 에스터화 단일 통과 수율 예측': 'Single-pass liquid esterification yield without back-mixing (PFR)',
  '연속 부반응(DEG)을 최소화하는 상용 고선택도 관형(PFR) EO 열수화 공정': 'Commercial high-selectivity tubular (PFR) EO hydration minimizing DEG',
  '완전혼합 CSTR 환경의 EO 수화 전환율 및 DEG 부생 증가 정량 비교': 'Quantify EO conversion & elevated DEG byproduct in well-mixed CSTR',
  '가압 회분식(BR) 오토클레이브의 시간별 EO→MEG→DEG 연속 반응 추적': 'Time-course EO → MEG → DEG series reaction tracking in pressurized BR',

  // === Model provenance references ===
  'Calvar et al. (2007), Chem. Eng. J. 129, 129–137 · Fogler/MDPI (2023) 액상 에스터화 속도식':
    'Calvar et al. (2007), Chem. Eng. J. 129, 129–137 · Fogler / MDPI (2023) liquid esterification kinetics',
  "Cantera 3.2 equilibrate('TP') · GRI-Mech 3.0 NASA7 열역학 데이터":
    "Cantera 3.2 equilibrate('TP') · GRI-Mech 3.0 NASA7 thermodynamics",
  'Dyson & Simon (1968) / Nielsen (1995) — 무구배(Berty) 완전혼합 CSTR 촉매 평가':
    'Dyson & Simon (1968) / Nielsen (1995) — Gradientless (Berty) CSTR catalyst evaluation',
  'Dyson & Simon (1968), Ind. Eng. Chem. Fundam. 7, 605–610 · Gillespie-Beattie 평형':
    'Dyson & Simon (1968), Ind. Eng. Chem. Fundam. 7, 605–610 · Gillespie-Beattie equilibrium',
  'GRI-Mech 3.0 (Smith et al., UC Berkeley) — C1–C3 가스 크래킹 상세 PFR':
    'GRI-Mech 3.0 (Smith et al., UC Berkeley) — Detailed C1–C3 gas-cracking PFR',
  'Gillespie & Beattie (1930) + Dyson-Simon (1968) 비이상 퓨개시티 평형':
    'Gillespie & Beattie (1930) + Dyson-Simon (1968) non-ideal fugacity equilibrium',
  'Graaf et al. (1986) / Vanden Bussche & Froment (1996) 동시 화학 평형':
    'Graaf et al. (1986) / Vanden Bussche & Froment (1996) simultaneous equilibrium',
  'JetSurF 2.0 (Caltech, Wang et al., 2010) — 이상기체 PFR 물질수지':
    'JetSurF 2.0 (Caltech, Wang et al., 2010) — Ideal-gas PFR material balance',
  'Lobera et al. (2008) / Bhasin et al. (2001) Pt-Sn/Al₂O₃ PDH LHHW 속도식':
    'Lobera et al. (2008) / Bhasin et al. (2001) Pt-Sn/Al₂O₃ PDH LHHW kinetics',
  'Lobera et al. (2008) / Bhasin et al. (2001) Pt-Sn/Al₂O₃ 회분식 촉매 스크리닝 모델':
    'Lobera et al. (2008) / Bhasin et al. (2001) Pt-Sn/Al₂O₃ batch catalyst screening',
  'Lobera et al. (2008), Ind. Eng. Chem. Res. 47, 9314 — Fluidized-Bed PDH CSTR 근사':
    'Lobera et al. (2008), Ind. Eng. Chem. Res. 47, 9314 — Fluidized-bed PDH CSTR approx.',
  "Rebsdat & Mayer (Ullmann's) · Fogler Elements of Chemical Reaction Engineering — EO 수화 축차 반응":
    "Rebsdat & Mayer (Ullmann's) · Fogler — EO series hydration kinetics",
  'Sheel & Crowe (1969) / Elnashaie et al. (1993) C₈H₁₀ ⇌ C₈H₈ + H₂ 열역학 평형':
    'Sheel & Crowe (1969) / Elnashaie et al. (1993) C₈H₁₀ ⇌ C₈H₈ + H₂ equilibrium',
  'Sheel & Crowe (1969) / Elnashaie et al. (1993) — 유동층 완전혼합 CSTR 비교':
    'Sheel & Crowe (1969) / Elnashaie et al. (1993) — Fluidized well-mixed CSTR comparison',
  'Sheel & Crowe (1969) / Lee (1974) / Elnashaie et al. (1993) Fe₂O₃-K₂O 촉매 속도식':
    'Sheel & Crowe (1969) / Lee (1974) / Elnashaie et al. (1993) Fe₂O₃-K₂O kinetics',
  'Vanden Bussche & Froment (1996) — 실험실 고압 회분 오토클레이브 적용':
    'Vanden Bussche & Froment (1996) — Lab high-pressure batch autoclave',
  'Vanden Bussche & Froment (1996), J. Catal. 161, 1–10 · Graaf 평형 상수':
    'Vanden Bussche & Froment (1996), J. Catal. 161, 1–10 · Graaf equilibrium constants',
  'Xu & Froment (1989) — 유동층/완전혼합 개질기 CSTR 해석':
    'Xu & Froment (1989) — Fluidized / well-mixed reformer CSTR',
  'Xu & Froment (1989), AIChE J. 35(1), 88–96 — Ni/MgAl₂O₄ SMR 속도식':
    'Xu & Froment (1989), AIChE J. 35(1), 88–96 — Ni/MgAl₂O₄ SMR kinetics',

  // === KPI titles, subtitles & chart series legends ===
  '암모니아 · NH₃': 'Ammonia · NH₃',
  '암모니아 · NH₃ (CSTR)': 'Ammonia · NH₃ (CSTR)',
  '평형 암모니아 · NH₃': 'Eq. Ammonia · NH₃',
  '평형 메탄올 · CH₃OH': 'Eq. Methanol · CH₃OH',
  '평형 수소 · H₂': 'Eq. Hydrogen · H₂',
  '평형 스티렌 · C₈H₈': 'Eq. Styrene · C₈H₈',
  '에틸렌 · C₂H₄': 'Ethylene · C₂H₄',
  '프로필렌 · C₃H₆': 'Propylene · C₃H₆',
  '프로필렌 · C₃H₆ (CSTR)': 'Propylene · C₃H₆ (CSTR)',
  '프로필렌 · C₃H₆ (BR)': 'Propylene · C₃H₆ (BR)',
  '톨루엔 · C₇H₈': 'Toluene · C₇H₈',
  '주생성물 스티렌': 'Primary Styrene',
  '에틸렌 부생': 'Ethylene Byproduct',
  '에틸렌 선택도': 'Ethylene Selectivity',
  '프로필렌 선택도': 'Propylene Selectivity',
  '출구 열역학 평형 한계': 'Outlet Eq. Ceiling',
  '출구 가스 조성': 'Outlet gas composition',
  '출구 평형 조성': 'Outlet equilibrium comp.',
  '회분 종료 조성': 'End-of-batch composition',
  '단일 통과 기준': 'Single-pass basis',
  'CSTR 단일 통과': 'CSTR single-pass',
  '완전혼합 정상상태': 'Well-mixed steady-state',
  '이론 최대 전환율': 'Theoretical max conversion',
  'Gibbs 최소화 결과': 'Gibbs minimization',
  '몰 기준 전환율': 'Molar conversion',
  '전환 에탄 대비 몰비': 'Molar ratio on converted C₂H₆',
  '전환 프로판 대비 몰비': 'Molar ratio on converted C₃H₈',
  '회분 최종 전환율': 'Final batch conversion',
  '유입 CH₄ 질량 기준': 'Inlet CH₄ mass basis',
  '병산 에틸렌': 'Co-product ethylene',
  '병산 프로필렌': 'Co-product propylene',
  '주생성물': 'Primary product',
  '열분해·수소화분해 부생': 'Cracking / hydrogenolysis byproduct',
  '크래킹 부생': 'Cracking byproduct',
  '수소화분해 부생': 'Hydrogenolysis byproduct',
  '스티렌 수율': 'Styrene yield',
  '합성가스 H₂ / CO 비': 'Syngas H₂ / CO Ratio',
  '출구 몰비': 'Outlet molar ratio',
  '평형 출구 몰비': 'Eq. outlet molar ratio',
  '최종 CH₃OH 몰분율': 'Final CH₃OH Mole %',
  '출구 CH₃OH 몰분율': 'Outlet CH₃OH Mole %',
  '평형 CH₃OH 몰분율': 'Eq. CH₃OH Mole %',
  '평형 NH₃ 몰분율': 'Eq. NH₃ Mole %',
  '평형 CO+CO₂ 전환율': 'Eq. CO+CO₂ Conversion',
  '평형 EB 전환율': 'Eq. EB Conversion',
  '평형 N₂ 전환율': 'Eq. N₂ Conversion',
  '평형 메탄 전환율': 'Eq. CH₄ Conversion',
  '운전 압력': 'Operating Pressure',
  'GRI-Mech 3.0(C1–C3) 가스 원료는 C4 부생 미포함': 'GRI-Mech 3.0 (C1–C3) gas feed omits C4 byproducts',
  '아세트산 전환율 (%)': 'Acetic Acid Conv. (%)',
  '암모니아 몰분율 (mol%)': 'Ammonia Mole % (mol%)',
  '평형 NH₃ 몰분율 (mol%)': 'Eq. NH₃ Mole % (mol%)',
  '암모니아 질량 수율 (wt%)': 'Ammonia Mass Yield (wt%)',
  '평형 NH₃ 질량 수율 (wt%)': 'Eq. NH₃ Mass Yield (wt%)',
  'BTX 부생 (wt%)': 'BTX Byproduct (wt%)',
  'CO+CO₂ 전환율 (%)': 'CO+CO₂ Conv. (%)',
  '평형 COx 전환율 (%)': 'Eq. COx Conv. (%)',
  'DEG 부생 (mol%)': 'DEG Byproduct (mol%)',
  '에틸벤젠 전환율 (%)': 'EB Conv. (%)',
  '평형 EB 전환율 (%)': 'Eq. EB Conv. (%)',
  'EO 전환율 (%)': 'EO Conv. (%)',
  '초산에틸 질량 수율 (wt%)': 'Ethyl Acetate Yield (wt%)',
  '에틸렌 부생 (wt%)': 'Ethylene Byproduct (wt%)',
  '수소 수율 (wt% of CH₄)': 'H₂ Yield (wt% of CH₄)',
  '평형 수소 수율 (wt% of CH₄)': 'Eq. H₂ Yield (wt% of CH₄)',
  'MEG 몰 수율 (mol%)': 'MEG Molar Yield (mol%)',
  '메탄 전환율 (%)': 'CH₄ Conv. (%)',
  '평형 메탄 전환율 (%)': 'Eq. CH₄ Conv. (%)',
  '메탄올 수율 (wt%)': 'Methanol Yield (wt%)',
  '메탄올 질량 수율 (wt%)': 'Methanol Mass Yield (wt%)',
  '평형 메탄올 수율 (wt%)': 'Eq. Methanol Yield (wt%)',
  '프로판 전환율 (%)': 'Propane Conv. (%)',
  '프로필렌 수율 (wt%)': 'Propylene Yield (wt%)',
  '스티렌 수율 (wt%)': 'Styrene Yield (wt%)',
  '평형 스티렌 수율 (wt%)': 'Eq. Styrene Yield (wt%)',
  '벤젠·톨루엔 CSTR 부생 수율': 'Benzene/Toluene CSTR Byproduct Yield',
  '벤젠·톨루엔 (BTX) 부생 수율': 'Benzene/Toluene (BTX) Byproduct Yield',
  'BTX 부생 합계': 'Total BTX Byproducts',
  'CH₄ 몰 전환율': 'CH₄ Molar Conversion',
  'CO+CO₂ 전환율': 'CO+CO₂ Conversion',
  '건조 가스 H₂ 농도': 'Dry Gas H₂ Conc.',
  '단일 통과 전환율': 'Single-Pass Conversion',
  '디에틸렌 글리콜 손실': 'Diethylene Glycol Loss',
  '메탄올 · CH₃OH': 'Methanol · CH₃OH',
  '메탄올 · CH₃OH (BR)': 'Methanol · CH₃OH (BR)',
  '메탄올 · CH₃OH (CSTR)': 'Methanol · CH₃OH (CSTR)',
  '벤젠 · C₆H₆': 'Benzene · C₆H₆',
  '벤젠+톨루엔 부생': 'Benzene + Toluene Byproduct',
  '벤젠·톨루엔 부생': 'Benzene / Toluene Byproduct',
  '병산 부타디엔': 'Co-product Butadiene',
  '부타디엔 · C₄H₆': 'Butadiene · C₄H₆',
  '분압 희석 효과': 'Partial-Pressure Dilution',
  '수분 제거 기준': 'Dry Basis',
  '수소 · H₂': 'Hydrogen · H₂',
  '수소 · H₂ (CSTR)': 'Hydrogen · H₂ (CSTR)',
  '수소 · H₂ 수율': 'Hydrogen · H₂ Yield',
  '스티렌 · C₈H₈': 'Styrene · C₈H₈',
  '스티렌 · C₈H₈ (CSTR)': 'Styrene · C₈H₈ (CSTR)',
  '스티렌 선택도': 'Styrene Selectivity',
  '스팀 / EB 몰비': 'Steam / EB Molar Ratio',
  '슬러리 완전혼합 정상상태': 'Slurry Mixed Steady-State',
  '에틸렌 옥사이드 전환율': 'Ethylene Oxide Conversion',
  '에틸벤젠 전환율': 'Ethylbenzene Conversion',
  '유입 CH₄ 질량 기준 (최대 50.3)': 'Inlet CH₄ Mass Basis (max 50.3)',
  '전환 EB 대비 몰비': 'Molar Ratio on Converted EB',
  '축차 부반응 억제 지표': 'Series Side-Rxn Suppression',
  '탄소산화물 단일 통과': 'Single-Pass COx Basis',
  '탈수소 부생 수율': 'Dehydrogenation Byproduct',
  '탈알킬 부생': 'Dealkylation Byproduct',
  '회분 반응 시간': 'Batch Reaction Time',
  '체류시간 고정 기준에서는 유량을 바꿔도 수율이 같을 수 있습니다. 코일 길이가 대신 변합니다.':
    'In fixed residence-time mode, changing feed flow rate keeps yield constant while coil length adjusts automatically.',
  'C₃H₈ ⇌ C₃H₆ + H₂ (주반응), C₃H₈ → C₂H₄ + CH₄, C₃H₆ + H₂ → C₂H₄ + CH₄':
    'C₃H₈ ⇌ C₃H₆ + H₂ (main), C₃H₈ → C₂H₄ + CH₄, C₃H₆ + H₂ → C₂H₄ + CH₄',
  'C₈H₁₀ ⇌ C₈H₈ + H₂ (스티렌), C₈H₁₀ → C₆H₆ + C₂H₄ (벤젠), C₈H₁₀ + H₂ → C₇H₈ + CH₄ (톨루엔)':
    'C₈H₁₀ ⇌ C₈H₈ + H₂ (styrene), C₈H₁₀ → C₆H₆ + C₂H₄ (benzene), C₈H₁₀ + H₂ → C₇H₈ + CH₄ (toluene)',
  'F_i,0 − F_i + W_cat · r_i(F_out) = 0  (C₃H₈ ⇌ C₃H₆ + H₂ 및 부반응)':
    'F_i,0 − F_i + W_cat · r_i(F_out) = 0  (C₃H₈ ⇌ C₃H₆ + H₂ & side reactions)',
  'F_i,0 − F_i + W_cat · r_i(F_out) = 0  (EB ⇌ SM + H₂ 및 벤젠/톨루엔 부반응)':
    'F_i,0 − F_i + W_cat · r_i(F_out) = 0  (EB ⇌ SM + H₂ & benzene/toluene side reactions)',
  'F_i,0 − F_i + W_cat · r_i(F_out) = 0  (SMR + WGS 3반응)':
    'F_i,0 − F_i + W_cat · r_i(F_out) = 0  (SMR + WGS 3 reactions)',
  'dF/dt = Q·ω (또는 dF/dz = A_c·ω), Q = ΣF·RT/P, 348성분 상세 라디칼 메커니즘':
    'dF/dt = Q·ω (or dF/dz = A_c·ω), Q = ΣF·RT/P, 348-species detailed radical mechanism',
  'dF/dt = Q·ω, dz/dt = Q/A_c (C₂H₆ → C₂H₄ + H₂ 및 325개 연쇄 라디칼 반응)':
    'dF/dt = Q·ω, dz/dt = Q/A_c (C₂H₆ → C₂H₄ + H₂ & 325 chain-radical reactions)',
  'min G(T, P, n) subject to C, H, O 원소 보존 (CH₄, H₂O, CO, CO₂, H₂)':
    'min G(T, P, n) subject to C, H, O elemental conservation (CH₄, H₂O, CO, CO₂, H₂)',
};

const REACTOR_SHORT_MAP: Record<string, string> = {
  'PFR (관형/고정층)': 'PFR (Tubular / Fixed-Bed)',
  'CSTR (연속 교반/유동층)': 'CSTR (Mixed / Fluidized-Bed)',
  'BR (회분식 배치)': 'BR (Batch Reactor)',
  '열역학 평형 (상한 탐색)': 'Equilibrium (Ceiling Screening)',
};

export function translateDynamicBackendEn(s: string, exactLookup: (t: string) => string): string | null {
  let m: RegExpMatchArray | null;

  // plant_train.py parallel & series modeling_note
  m = s.match(/^병렬 (\d+)기 운전\((\d+)기 대기\) 기준 각 유닛별 실제 1차 원리 모델을 풀어 유량 가중 평균 수율과 합산 생산량을 계산했습니다 \(고유 물리 해석 (\d+)회 실행\)\.$/);
  if (m) return `Solved first-principles kinetics across ${m[1]} online parallel unit(s) (${m[2]} standby) for flow-weighted blended yield and total output (${m[3]} unique solve(s)).`;

  m = s.match(/^병렬 (\d+)기 운전\((\d+)기 대기\) 기준 원료량 가중 평균 수율과 제품 질량 합계를 계산했습니다 \(고유 물리 해석 (\d+)회\)\.$/);
  if (m) return `Solved physics models across ${m[1]} online parallel unit(s) (${m[2]} standby) for feed-weighted average yield and total product mass (${m[3]} unique solve(s)).`;

  m = s.match(/^직렬 (\d+)단 반응기\((.+?)\) 누적 구간별 실제 지배 방정식 해를 계산해 단별 수율 상승\(\+Δ\)과 최종 출구 수율을 산출했습니다 \(물리 해석 (\d+)회 실행\)\.$/);
  if (m) return `Integrated governing equations across ${m[1]} series stage(s) (${m[2]}) for stage-by-stage Δ yield and final outlet (${m[3]} solve(s)).`;

  if (s === '단간 분리 없이 동일한 원소량으로 단계별 평형을 계산합니다. 최종 평형은 마지막 단의 조건으로 결정됩니다.') {
    return 'Computes stage-by-stage equilibrium with conserved elemental inventory and no inter-stage separation; final equilibrium is set by the last stage conditions.';
  }

  m = s.match(/^직렬 (\d+)단에 부하 비율로 전체 반응 시간 또는 반응기 크기를 배분했습니다\. 각 단의 출구 조성을 다음 단으로 전달하며 수율은 최초 원료 기준입니다\.$/);
  if (m) return `Allocated total residence time or reactor size across ${m[1]} series stage(s) by load share, propagating each stage outlet to the next stage (yield on initial feed).`;

  // Dynamic KPI subtitles
  m = s.match(/^열역학 평형 한계 ([\d.]+)%$/);
  if (m) return `Eq. limit ${m[1]}%`;
  m = s.match(/^([\d.]+|[\d]+(?:e[+-]?\d+)?)°C 평형 상한$/i);
  if (m) return `Eq. limit @ ${m[1]}°C`;
  m = s.match(/^([\d.]+)°C 평형 한계$/);
  if (m) return `Eq. limit @ ${m[1]}°C`;
  m = s.match(/^([\d.]+)°C 액상 평형$/);
  if (m) return `Liquid eq. @ ${m[1]}°C`;
  m = s.match(/^([\d.]+)°C 기준$/);
  if (m) return `at ${m[1]}°C`;
  m = s.match(/^([\d.]+)°C 평형$/);
  if (m) return `Eq. @ ${m[1]}°C`;
  m = s.match(/^([\d.]+)분 회분 종료$/);
  if (m) return `Batch end (${m[1]} min)`;
  m = s.match(/^촉매비 ([\d.]+) kg\/kg$/);
  if (m) return `Cat/feed ${m[1]} kg/kg`;

  // model_selector.py selection_summary
  m = s.match(/^'(.+?) \(([^()]+)\)' · \[(.+?)\] 환경에서 \[(.+?)\] 모델을 최적 모델로 선택했습니다 \(적합도 ([\d.]+)\/100, 공개 문헌 (\d+)건\)\.$/);
  if (m) {
    const [, prodKo, formula, envShort, modelShort, score, cnt] = m;
    return `Selected [${exactLookup(modelShort)}] for ${exactLookup(prodKo)} (${formula}) in [${REACTOR_SHORT_MAP[envShort] || exactLookup(envShort)}] (score ${score}/100, ${cnt} lit. benchmarks).`;
  }

  // model_selector.py reasons
  m = s.match(/^선택하신 생산 환경\((.+?)\)의 지배 방정식을 직접 해석합니다\.$/);
  if (m) return `Directly solves the governing equations of [${REACTOR_SHORT_MAP[m[1]] || exactLookup(m[1])}].`;

  m = s.match(/^동일 반응기\((.+?)\) 공개 문헌 벤치마크 (\d+)건 확보 \(예: (.+?)\)\.$/);
  if (m) return `${m[2]} direct literature benchmark(s) for ${m[1]} (e.g., ${exactLookup(m[3])}).`;

  m = s.match(/^동일 반응기 유형\((.+?)\) 참고 문헌 (\d+)건과 교차 대조 가능합니다\.$/);
  if (m) return `Cross-checkable against ${m[2]} reference literature record(s) for ${m[1]}.`;

  m = s.match(/^내부 라이브러리 검증을 통과한 실측 보정 모델\((.+?)\)이 연동되어 있습니다\.$/);
  if (m) return `Linked to approved continual-learning residual model (${m[1]}).`;

  m = s.match(/^내부 라이브러리에 관련 실측 자료 (\d+)건이 축적되어 있습니다\.$/);
  if (m) return `${m[1]} measured record(s) stored in internal Data Library.`;

  m = s.match(/^내부 라이브러리에 기존 계산 이력 (\d+)건이 보존되어 재사용할 수 있습니다\.$/);
  if (m) return `${m[1]} prior simulation run(s) preserved in internal Data Library.`;

  // compute_device.py active_label & status_note
  m = s.match(/^CPU \((\d+)코어 · NumPy\/Cantera\)$/);
  if (m) return `CPU (${m[1]} threads · NumPy/Cantera)`;
  m = s.match(/^CPU 자동 폴백 \((\d+)코어 · GPU 미감지\)$/);
  if (m) return `CPU Auto-Fallback (${m[1]} threads · No GPU)`;
  m = s.match(/^CPU 폴백 \((.+?) 감지됨 · CUDA 런타임 미설치\)$/);
  if (m) return `CPU Fallback (${m[1]} detected · CUDA runtime missing)`;
  m = s.match(/^GPU 활성: (.+)$/);
  if (m) return `GPU Active: ${m[1]}`;
  m = s.match(/^2,500×32 Ridge 행렬 연산 5회 측정 결과: \[(.+?)\] ([\d.]+) ms \(CPU 기준 ([\d.]+) ms, 속도비 ([\d.]+)x\)\.$/);
  if (m) return `2,500×32 Ridge benchmark (5×): [${m[1]}] ${m[2]} ms (CPU baseline ${m[3]} ms, ${m[4]}× speedup).`;

  // public_benchmarks.py guidance
  m = s.match(/^현재 운전 조건은 공개 문헌 기준\('(.+?)', (.+?)\)과 환경 일치도 (\d+)%로 매우 유사하며, 예측값\(([\d.]+) (.+?)\)이 문헌 보고 범위\((.+?) (.+?)\) 안에 있습니다\.$/);
  if (m) return `Current conditions closely match '${exactLookup(m[1])}' (${m[2]}, ${m[3]}% match); prediction (${m[4]} ${m[5]}) lies within the reported literature range (${m[6]} ${m[7]}).`;

  m = s.match(/^현재 조건은 '(.+?)'\((.+?)\)와 환경 일치도 (\d+)%이며, 예측값\(([\d.]+)\)과 문헌 기준값\(([\d.]+) (.+?)\)의 차이는 ([+-]?[\d.]+)입니다\.(.+)$/);
  if (m) return `Condition match with '${exactLookup(m[1])}' (${m[2]}) is ${m[3]}%; prediction (${m[4]}) differs from reference (${m[5]} ${m[6]}) by ${m[7]}. Check feed composition, catalyst activity, and heat balance.`;

  m = s.match(/^선택한 반응기 유형\((.+?)\)과 직접 일치하는 공개 벤치마크가 적어 '(.+?)'\((.+?)\)을 참고 기준으로 표시합니다\..*$/);
  if (m) return `Few direct benchmarks exist for ${m[1]}; displaying '${exactLookup(m[2])}' (${m[3]}) as a reference. Account for mixing differences (PFR vs CSTR vs BR).`;

  m = s.match(/^현재 입력 조건이 가장 가까운 공개 문헌 조건\('(.+?)'\)과 다소 떨어져 있습니다\(환경 일치도 (\d+)%\)\..*$/);
  if (m) return `Inputs lie far from the nearest benchmark ('${exactLookup(m[1])}', ${m[2]}% match). Treat as extrapolation and validate with plant data if available.`;

  // continual_learning.py messages
  m = s.match(/^지속 학습 대기 중: 현재 독립 조건 (\d+)\/(\d+)건, 독립 실험군 (\d+)\/(\d+)개 확보 \(추가 필요: 조건 (\d+)건, 실험군 (\d+)개\)\. 기준 물리 모델을 유지합니다\.$/);
  if (m) return `Awaiting data: ${m[1]}/${m[2]} distinct conditions and ${m[3]}/${m[4]} independent groups collected (need +${m[5]} conditions, +${m[6]} groups). Keeping physics baseline.`;

  m = s.match(/^지속 학습 v(\d+) 승인·적용 완료! \(누적 (\d+)개 조건·(\d+)개 독립 실험군, 도메인 내 검증 (\d+)\/(\d+)건, 교차검증 MAE ([\d.]+) → ([\d.]+) (.+?), ([\d.]+)% 개선, 연산: (.+?)\)$/);
  if (m) return `Continual learning v${m[1]} promoted! (${m[2]} conditions · ${m[3]} groups, in-domain CV ${m[4]}/${m[5]}, MAE ${m[6]} → ${m[7]} ${m[8]}, +${m[9]}%, backend: ${m[10]})`;

  m = s.match(/^현재 승인 모델 v(\d+)이 이미 최신 누적 데이터\((\d+)개 조건\)를 반영하고 있습니다.*$/);
  if (m) return `Approved model v${m[1]} already reflects the latest dataset (${m[2]} conditions).`;

  // aspen_tools.py recycle summary
  m = s.match(/^재순환 루프 계산 완료 \(분리효율 ([\d.]+)%, 퍼지율 ([\d.]+)%\): 단일 통과 전환율 ([\d.]+)% → 총괄 전환율 ([\d.]+)% \(R\/F=([\d.]+), 루프 질량수지 오차 ([^)]+)%\)\.$/);
  if (m) return `Recycle loop solved (sep. eff. ${m[1]}%, purge ${m[2]}%): single-pass ${m[3]}% → overall ${m[4]}% (R/F = ${m[5]}, mass bal. err ${m[6]}%).`;

  m = s.match(/^불활성 성분\((.+?)\)이 신선 원료 대비 ([\d.]+)배 누적됩니다\..*$/);
  if (m) return `Inert species (${m[1]}) builds up ${m[2]}× vs. fresh feed. Raising purge fraction or feed purity lowers compressor recycle load (R/F).`;

  m = s.match(/^재순환비\(R\/F\)가 ([\d.]+)으로 매우 높습니다\..*$/);
  if (m) return `Recycle ratio (R/F = ${m[1]}) is very high. Check compressor duty and reactor sizing limits.`;

  m = s.match(/^(.+?) 공급량이 반응량을 제한합니다\. 표시된 전환율은 해당 성분을 전량 소비하는 경우의 상한입니다\.$/);
  if (m) return `${m[1]} feed limits reaction extent; displayed conversion represents the upper bound at complete consumption of ${m[1]}.`;

  if (s.startsWith('선택한 모델은 회분식(BR) 반응기입니다.')) {
    return 'Selected model is a batch reactor (BR); recycle/purge figures represent a steady-state continuous equivalent mass balance.';
  }
  if (s.startsWith('반복 한도 내 완전 수렴하지 않아')) {
    return 'Loop did not fully converge within the iteration limit; showing final approximation. Try increasing purge slightly.';
  }

  return null;
}
