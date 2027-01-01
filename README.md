# FLOWLAB · 다물질 화학 공정 수율 예측 · PFR/CSTR/BR · 공개 문헌 대조 · 데이터 라이브러리

초기 실행 시 **1단계: 예측할 화학 물질을 물어보고**, **2단계: 해당 제품이 생산되는 반응기/공정 환경(PFR · CSTR · BR · 열역학 평형)을 추천 순위와 공개 문헌 벤치마크와 함께 제시**한 뒤, **3단계: 선택 환경에 가장 적합한 물리·반응속도론 모델을 자동 로드**하여 수율을 계산·공개 문헌과 대조하고 모든 이력을 내부 데이터 라이브러리(SQLite)에 보존하는 공정 워크벤치입니다.

### 지원 화학 물질 (10종) · 반응기/물리 모델 (24종: PFR · CSTR · BR · 열역학 평형)
| 대상 화학 물질 | 1순위 추천 환경 | 지원 반응기 환경 | 대표 물리·속도론 모델 및 공개 문헌 기준 |
| --- | --- | --- | --- |
| **에틸렌 (C₂H₄)** | **PFR** | PFR | 나프타 스팀 크래킹(JetSurF 2.0, 348성분), 에탄 크래킹(GRI-Mech 3.0) |
| **프로필렌 (C₃H₆)** | **PFR** | PFR · CSTR · BR | 고정층 PDH(PFR), 유동층 PDH(CSTR), 오토클레이브 PDH(BR), 나프타 병산 |
| **암모니아 (NH₃)** | **PFR** | PFR · CSTR · 평형 | 하버-보슈 고정층(PFR), Berty 무구배(CSTR), Gillespie-Beattie 평형 |
| **메탄올 (CH₃OH)** | **PFR** | PFR · CSTR · BR · 평형 | Lurgi 고정층(PFR), Air Products LPMEOH™ 슬러리(CSTR), 고압 배치(BR), 동시 평형 |
| **수소 · 합성가스 (H₂)** | **PFR** | PFR · CSTR · 평형 | Xu-Froment Ni 촉매 개질관(PFR), 유동층/완전혼합(CSTR), Cantera Gibbs 평형 |
| **스티렌 (C₈H₈)** | **PFR** | PFR · CSTR · 평형 | Sheel-Crowe/Lee Fe₂O₃-K₂O 고정층(PFR), 유동층(CSTR), 탈수소화 평형 |
| **1,3-부타디엔 (C₄H₆)** | **PFR** | PFR | 나프타 스팀 크래킹 C4 유분 상세 PFR (에탄 분해 모델에는 C4 반응이 없음) |
| **BTX 방향족 (C₆H₆/C₇H₈)** | **PFR** | PFR · CSTR | 나프타 열분해 가솔린 PFR, EB 탈수소화 PFR/CSTR 방향족 부생 분석 |
| **초산에틸 (CH₃COOC₂H₅)** | **BR** | BR · CSTR · PFR | 액상 산촉매 피셔 에스터화 회분식(BR, Calvar 문헌 대조), 연속 교반(CSTR), 관형(PFR) |
| **모노에틸렌 글리콜 (MEG)** | **PFR** | PFR · CSTR · BR | EO 액상 열수화(EO→MEG→DEG 연속 반응) 고선택도 관형(PFR), 교반(CSTR), 회분식(BR) |

> - 모든 반응기 모델은 실제 지배 방정식(PFR: `dF_i/dW = r_i'`, CSTR: `F_{i,0} - F_i + W·r_i'(F_out) = 0`, BR: `dN_i/dt = W·r_i'(N)`, 열역학 평형: `ΔG = 0`)을 SciPy BDF/Hybr 및 Cantera 3.2로 직접 풉니다.
> - 모든 예측은 **질량 및 원소(C, H, O, N, Ar) 수지 오차 `< 10⁻⁴%`** 검증을 통과해야 반환·저장되며, 10개 제품군 **21건의 공개 피어리뷰·산업 문헌 벤치마크**(`data/public_benchmarks/chemical_benchmarks.json`)와 운전 환경 일치도(%)·문헌 범위를 자동 대조합니다.

## 계산 결과와 실측값을 해석하는 방법

- MEG는 원료 EO 대비 몰 수율(`mol%`)과 실제 MEG 생산 질량을 구분합니다. 수소 생산량은 공급된 수소를 뺀 순생산량입니다. BTX는 나프타 모델에서 벤젠, 에틸벤젠 탈수소화 모델에서 벤젠과 톨루엔의 합계입니다. 연속식은 시간당 질량, 회분식은 배치당 질량을 표시합니다.
- 직렬 운전은 부하 비율로 반응 시간이나 반응기 크기를 나누고 앞 단의 출구 조성을 다음 단에 전달합니다. 단간 분리 없는 평형 계산에서는 보존되는 원소량과 마지막 단 조건이 최종 상태를 결정합니다. 여러 단을 연결하면 단일 반응기용 실측 보정을 적용하지 않습니다.
- 에탄·나프타 직렬 분해의 열부하는 첫 운전 단의 입구부터 마지막 운전 단의 출구까지의 순 엔탈피 차입니다. 단간 가열은 양수, 냉각은 음수로 합산합니다. 트레인 요약의 `interstage_heat_duty_kw`는 총 열부하에 이미 포함되어 있습니다. 표준 생성엔탈피만 사용하는 모델에는 이 항목을 적용하지 않습니다.
- 메탄올 평형 수율은 CO₂ 수소화와 역수성가스전환의 두 평형식을 동시에 풉니다. 두 반응 모두 반응지수와 평형상수의 상대 오차가 10⁻⁷ 이내일 때만 결과를 제공합니다.
- 다중 반응기 화면에서 기준 결과와 JSON·CSV는 트레인 전체 기준입니다. 성분별 상세표와 반응 프로파일은 1기 모드에서 확인하세요. 다중 반응기의 실측값은 단일 반응기 학습 자료로 등록할 수 없습니다.
- 재순환 계산은 단일 통과 모델에서 구한 성분별 반응량 비율을 유지하는 정상상태 근사입니다. 함께 반응하는 원료 중 하나가 소진되면 전환율이 제한됩니다. 목표 수율 역산은 지정한 변수만 변경하고 고정 조건에서 목표에 도달할 수 없는 경우 이를 표시합니다.
- 실측값 비교 요청은 저장이나 학습을 실행하지 않습니다. 등록할 때는 실측값 하나와 모델에 맞는 단위, 실험군 ID를 명시하세요. 물질·모델·수율 기준이 맞지 않는 기존 기록은 보존하며 학습에서 제외합니다. 이전 버전에서 승인된 보정 모델은 새 기준으로 재학습하고 검증을 통과해야 다시 적용됩니다.

## 설치와 실행

Python 3.12, Node.js 24 환경에서:

```bash
bash scripts/install.sh
bash scripts/start.sh   # 웹 UI 시작 화면 (1단계 물질 → 2단계 생산 환경 추천·선택 → 3단계 예측·문헌 대조)
bash scripts/cli.sh     # 터미널 대화형 3단계 CLI 실행기
```

CLI는 비대화형 자동 실행과 **자연어 프롬프트 실행**도 지원합니다:

```bash
bash scripts/cli.sh --list
bash scripts/cli.sh --product "초산에틸" --reactor BR --param temperature_c=75
bash scripts/cli.sh --product "메탄올" --reactor CSTR --param pressure_bar=60
bash scripts/cli.sh --prompt "MEG PFR이랑 CSTR 비교해줘"
bash scripts/cli.sh --prompt "암모니아 200bar 450도에서 수율 예측해줘"
bash scripts/cli.sh --prompt "초산에틸 BR 75도 60분 실측 수율 52.8 wt%와 예측값을 비교해줘. 저장하지 마"
```

서버는 기본적으로 내부 포트 8000에서 실행됩니다. `YIELD_HOST`, `YIELD_PORT`로 변경할 수 있습니다. 개발 화면은 `cd frontend` 후 `npm run dev`로 실행합니다. 설치는 정확한 Python 패키지 버전과 npm lockfile을 사용합니다. 원본 반응 파일과 변환 결과는 이미 포함돼 있어 시작할 때 외부 메커니즘 다운로드를 하지 않습니다.

```bash
bash scripts/check.sh
.venv/bin/python scripts/evaluate_experiments.py
python scripts/browser_regression.py
```

브라우저 검증에는 실행 환경의 Python Playwright와 Chromium이 필요합니다. 원본 CTI는 실행하지 않으며, `prepare_mechanism.py --verify`가 보관한 원본 체크섬·정적 변환·열역학·속도계수를 검증합니다. 재변환은 명시적 `--build`로만 수행합니다.

## 다물질 플랫폼 · 자연어 프롬프트 · 지속 자체 학습 API
| 경로 | 용도 |
| --- | --- |
| `GET /api/platform/products` | 지원 화학 물질 10종, 지원 반응기(PFR/CSTR/BR) 및 추천 모델 목록 |
| `GET /api/platform/products/{product_id}/environments` | 2단계: 제품별 생산 환경(PFR/CSTR/BR/평형) 추천 순위, 지배식, 트레이드오프, 공개 문헌 벤치마크 |
| `GET /api/platform/benchmarks` | 21건의 공개 문헌 벤치마크 조회 (`product_id`, `reactor_type`, `model_id` 필터) |
| `POST /api/platform/recommend` | 자연어·화학식·반응기 유형(`reactor_type`) 기반 최적 모델 점수화·추천 |
| `GET /api/platform/models/{model_id}/schema` | 선택 모델의 반응기 유형·입력 변수·범위·기본값·반응식 조회 |
| `POST /api/platform/predict` | 선택(또는 자동 추천) 모델 실행, **HMB 열부하·원단위(`hmb_analysis`)**, 공개 문헌 대조, 지속 학습 보정 추정(`learned_estimate`) 및 라이브러리 저장 |
| `POST /api/platform/design-spec` | **Design Spec / ADJUST 목표 역산** (`brentq` + 탐색 가능 구간 `[min, max]` 사전 진단 + 반복 추적) |
| `POST /api/platform/case-study` | **2D 운전 창 히트맵 · 최적점 탐색** (2~5 × 2~5 제약 안전 격자 + 셀 클릭 R-101 적용) |
| `POST /api/platform/recycle-loop` | **재순환 · 퍼지 루프 수렴 계산** (`MIX→R-101→SEP→TEE`, 불활성 누적, 퍼지율 트레이드오프 곡선) |
| `POST /api/platform/sweep` | 단일 운전 변수 민감도 비교 (2~7점) 및 라이브러리 저장 |
| `POST /api/platform/measurements` | 단건 실측 데이터 즉시 등록 및 기존+신규 데이터 자동 지속 재학습 |
| `POST /api/platform/library/import` | 다물질 공정 실측자료 일괄 등록 및 자동 지속 재학습 트리거 |
| `GET /api/platform/learning/status` | 다물질 지속 자체 학습 현황, 활성 보정 모델 버전(v1→v2…) 및 검증 MAE 이력 조회 |
| `POST /api/platform/learning/train` | 수동 재학습. `product_id`와 `model_id`를 모두 생략하면 전체를 학습합니다. 빈 문자열은 거부합니다. |
| `POST /api/platform/prompt` | **자연어 프롬프트 명령 실행** (예측·역산·재순환 루프·반응기 비교·민감도 스윕·환경 추천·실측 등록 및 재학습·GPU 제어) |
| `GET /api/platform/prompt/examples` | 실행 가능한 자연어 프롬프트 예시 목록 |
| `GET /api/platform/compute/status` | 현재 PC의 GPU(NVIDIA CUDA/Apple MPS)·CPU 감지 결과 및 활성 연산 백엔드 조회 |
| `POST /api/platform/compute/detect` | 연산장치(GPU/CPU) 즉시 재감지 |
| `PATCH /api/platform/compute/settings` | GPU 가속 활용 ON/OFF 토글 및 선택형 로컬 GPU LLM(Ollama) 설정 저장 |
| `POST /api/platform/compute/benchmark` | 활성 연산장치 Ridge 행렬 연산 속도 벤치마크 측정 |

> **21세기형 엔지니어링 UX 개선 사항 (레거시 Aspen Plus / HYSYS의 불편 사항 해소):**
> - **불수렴 블랙박스 해소**: `Design Spec / ADJUST` 실행 시 달성 가능 구간 `[min, max]`을 먼저 스캔·시각화하고, 목표가 평형·범위 한계를 벗어나면 원인과 대안값을 즉시 안내합니다.
> - **엑셀 복붙·바이너리 `.bkp` 탈피**: 최대 4개 시나리오를 브라우저에 고정해 기준 대비 수율·에너지(GJ/t)·원료 원단위(t/t) 차이를 비교하는 **A/B Diff 보드**, **UTF-8 BOM Excel CSV 내보내기**, **Python/cURL 재현 코드 복사**를 제공합니다.
> - **복잡한 200노드 트리 대신 `Ctrl+K` / `⌘K` 빠른 명령 팔레트**: 물질 전환, 분석 도구 이동, 실행·내보내기를 키보드 한 번으로 처리합니다.
> - **에너지·탄소 가시성 내장**: 나프타 PFR은 Cantera 정밀 엔탈피 차, 기타 반응기 모델은 NIST 표준 생성엔탈피 `ΔH_f,298°` 추정(명시적 구분)으로 반응 열부하(`kW`/`MW` 또는 `MJ/batch`)와 `GJ/t-제품`, `kt/yr`, 순생성 시 직접 `CO₂` 원단위를 바로 계산합니다.

## 나프타 스팀 크래킹 계산 범위

- `dF/dt = Q·ω`, `dz/dt = Q/A_c` 또는 `dF/dz = A_c·ω`, `dt/dz = A_c/Q`를 풉니다. `Q=ΣF·RT/P`는 반응에 따라 다시 계산합니다.
- `residence_time` 기준에서는 실제 시간이 입력이고 길이는 결과입니다. 같은 시간에서 유량을 바꾸면 수율이 같고 길이가 달라질 수 있습니다.
- `fixed_geometry` 기준에서는 코일 길이·내경이 고정됩니다. 유량이 바뀌면 체류시간과 반응 결과가 달라집니다.
- 온도·압력은 선택한 적분 좌표에 대해 지정한 선형 프로파일입니다. 벽 열전달·에너지수지·운동량수지를 연립해 풀지 않습니다. 압력차도 입력값입니다.
- 수율은 출구 성분 질량유량/건조 원료 유입 질량유량×100입니다. 습식 질량·원소 수지에는 유입 스팀도 포함합니다. 합계를100%로 강제 정규화하지 않습니다.
- 공급 대리성분은 n-C5~n-C8, 사이클로헥산, 톨루엔, 벤젠, 1-헥센입니다. C5+ 이소파라핀·전체 PIONA 대체는 지원하지 않습니다.
- 상세 반응에는 2차·역반응·라디칼 반응이 포함됩니다. 별도 1차 검산만 정반응을 분리하고 일정T·Q에서 `X=1−exp(−kτ)`와 대조합니다.

원본 속도 자료의 기준 압력은 약1atm이며 입력 허용 범위는 실험 검증 범위가 아닙니다. 제품 수율은 공정 검토용 예측으로, 독립 나프타 실측자료에 대한 공장 정확도나 MAE가 입증되지 않았습니다.

이전v0.9의2026-11-18 검증: 테스트56개, TypeScript/Vite 빌드 및 실제 Chromium의 기본 입력·온도/유량 변경·조건 비교·검산·JSON 다운로드·390px 모바일 검증이 통과했습니다. 수정 내용과 적용 범위는 [코드 검토 기록](docs/CODE_REVIEW_20261118.md)에 있습니다.


2026-11-22 v1.0 검증: 전체 테스트108개와 TypeScript/Vite 빌드, 실제 Chromium의 등록·백업·복원·학습 설정·모바일 검증이 통과했습니다. 마지막 저장 보강에는 API 회귀 검증도 추가 실행했습니다.

## 데이터 보존과 자동 학습

기존 테스트 기록61건을 고정 원본으로 보존합니다. 계산3건에는 전체 입력·수율·61점 프로파일을, 검산1건에는 실제 계수와 해석해를, 공개 관측57건에는 출처와 범위를 보존합니다. `data/library_seeds/`와 고정 체크섬이 있으므로 새 테스트가 `artifacts/`를 갱신해도 이전 값이 사라지지 않습니다.

화면 하단 **자료 라이브러리 · 학습**에서 기록 조회·조건 재사용·실측 JSON 등록·전체 백업·복원을 제공합니다. 새 예측·조건 비교·분리 검산도 자동 저장됩니다. 개인 자료는 `NAPHTHA_DATA_DIR`(기본 `/workspace/.local/share/predict-model`)의 `library.sqlite3`에 저장합니다. 앱 ZIP에는 개인 DB를 넣지 않으며, 라이브러리 백업 JSON으로 별도로 보관할 수 있습니다. 백업은 전체 내용 체크섬을 검증하고 기존 자료를 덮어쓰지 않습니다. 복원한 모델은 검토용으로 보존하며 즉시 적용하지 않습니다.

실측 등록 뒤 자동 재학습은 기본으로 켜져 있습니다. 충분한 자료가 있으면 백그라운드에서 같은 조건의 실제 PFR 기준값을 계산·캐시하고, 실측과의 차이를 고정 ridge 모델로 학습합니다. 최소24개 서로 다른 조건·6개 독립 실험군이 필요하며, 학습12개·검증6개 이상의 조건을 확보해야 합니다. 실험군 단위의 고정 분할로 학습과 검증을 나눕니다. 실제 분할에서 이 수가 부족하면 자료를 더 기다립니다.

에틸렌·프로필렌 **각각** 검증 MAE가 원본보다5% 이상이면서0.01%p 이상 줄고, 기존 승인 모델보다 나빠지지 않은 후보만 적용합니다. 학습에 쓰지 않은 검증값으로 이 기준을 확인합니다. 원본 PFR 결과와 보정 추정은 화면·JSON에서 분리하며 원본 성분 프로파일·질량수지를 보정 결과인 것처럼 표시하지 않습니다. 적용은 동일 원료 조성·반응기 기준과 개별 입력 변수의 학습 범위 안으로 제한합니다. 변수 조합 전체의 실험 검증을 뜻하지 않습니다.

현재 포함된 자료에는 이 학습에 맞는 실측값이0건이므로, 기본 상태는 **실측자료 부족·원본 PFR 유지**입니다. 기존 시뮬레이션을 실제 관측 목표로 바꿔 학습하거나 정확도가 높아졌다고 표시하지 않습니다. 실제 자료가 쌓이면 자동으로 학습·검증·판정·모델 버전 보존이 진행됩니다. 테스트에서 쓰는 합성값은 임시 DB에만 저장되며 배포용 실측 데이터로 등록하지 않습니다.

자세한 JSON 양식·API·검증 제한은 [데이터 라이브러리와 학습](docs/DATA_LIBRARY_LEARNING.md)을 참고하세요.

| 경로 | 용도 |
| --- | --- |
| `GET /api/library/summary` | 자료 종류별 건수·학습 가능 여부 |
| `GET /api/library/records` | 종류·페이지별 원본 기록 |
| `GET /api/library/records/{id}` | 전체 조건·출처·보존한 값 |
| `POST /api/library/import` | 실제 측정자료의 일괄 검토·원자적 등록 |
| `GET /api/library/export` | 기록·모델·이력 전체 JSON 백업 |
| `POST /api/library/restore` | 무결성 확인 후 중복 없이 복원 |
| `GET /api/learning/status` | 학습 진행·자료 부족·후보 판정 |
| `PATCH /api/learning/settings` | 자동 재학습 설정 |
| `POST /api/learning/train` | 학습·독립 검증 실행/재시도 |
| `GET /api/learning/models` | 승인·기각·보관 모델 버전 |

## PFR API

`POST /api/cracking/predict`:

```json
{
  "parameters": {
    "cot_c": 850,
    "pressure_bar": 1.01325,
    "steam_ratio": 0.6,
    "reactor_basis": "fixed_geometry",
    "coil_length_m": 65.2441,
    "feed_rate_kg_h": 1000
  },
  "composition": {"NC5H12": 10, "NC6H14": 30, "NC7H16": 35, "cC6H12": 15, "C6H5CH3": 10}
}
```

조성은 명시한 성분 질량% 합계100이어야 합니다. 생략하면 예시 조성을 사용합니다. kg/h, s, m, °C, bar(a)를 입력하며 내부 유량은kmol/s입니다. 상세 범위·단위는 `GET /api/cracking/catalog`에 있습니다.

| 경로 | 용도 |
| --- | --- |
| `GET /api/health` | 실행 버전과 기능 |
| `GET /api/cracking/catalog` | 입력 기본값·범위·메커니즘 출처 |
| `POST /api/cracking/predict` | 완전한 수율·61점 프로파일·수지·정의 |
| `POST /api/cracking/sweep` | 동일 기준 조건에서2~7값 비교 |
| `GET /api/cracking/verification/first-order/catalog` | 실제 계수와 분리 검산 가능한 반응 |
| `POST /api/cracking/verification/first-order` | 해석해와 수치 적분 비교 |
| `GET /api/cracking/experimental-validation` | 출처가 검토된 공개 실험 진단 |
| `GET /api/cracking/experimental-validation/report.json` | 진단 보고서 다운로드 |
| `GET /api/cracking/validation` | 이번 버전 검증 기록 |

계산은20초 제한을 사용하며 미완료 예측값은 반환하지 않습니다. 조건 비교는40초 이후 새 계산을 시작하지 않습니다. 미실행·시간 초과 점의 수율은0이 아닌null입니다. 하나의 계산이 진행 중이면 다른 계산 요청은429를 반환합니다.

## 공개 실험 자료와 버전 이력

공식 CRECK SciExpeM_API의 고정 커밋에서 Yuan et al.(2015)의 톨루엔/Ar 디지타이징 자료를 검토했습니다.57개 양의 관측 중 실제 공간 온도 프로파일과 정확히 대응하는4점(반응성3점)만 비교합니다. 이 자료는40mbar·톨루엔5mol%/Ar95mol%로 나프타/스팀과 다르며, 미량 에틸렌 한 점의 큰 과소예측을 숨기지 않습니다. 결측·0을 만들거나 온도 사례를 반올림하지 않습니다. 보고서는 자료·메커니즘·계산 코드가 바뀌면 무효화됩니다. 이 범위 밖 톨루엔 자료로 계수 피팅·자동 학습·기본 모델 교체는 하지 않습니다.

핵심 나프타 프로그램은 이전 작업공간에서v0.8 소스·ZIP이 제공되지 않아 기록과 다시 확보한 원본으로v0.9에 재구성했습니다. v1.0은 여기에 영구 데이터 라이브러리와 실측 기반 자동 학습을 추가합니다. 이전 360개 테스트 결과를 이번 버전의 결과로 재사용하지 않습니다. 이전 EVA·밀도·일반수율 화면과 응용 PLOG 압력 보강 모델은 포함하지 않습니다. 기존에 첨부한 원본 과제 파일도 이 배포본에 포함하지 않습니다.

출처와 재사용 조건은 [메커니즘 자료](docs/MECHANISM_SOURCES.md), [공개 실험 검토](docs/PUBLIC_DATA_REVIEW.md)를 참고하세요. 연구 자료 검색 접근 한계는 [추가 조사 기록](docs/NEW_DATA_SEARCH_20261113.md)에 기록했습니다. 코드·입력 파일·수치 검증 통과가 실험 예측 정확도 향상을 의미하지 않습니다.

## 검증된 공개 학술논문 실측 데이터 & 지속 학습 정확도 테스트

기본 상태의 24개 공정 모델은 1차 원리 반응속도·열역학 모델이며, 별도의 머신러닝 가중치가 사전 적용되지 않습니다(`measured = 0`). 추가로 CC-BY 4.0 오픈액세스 학술논문(MDPI *Catalysts*/*Molecules*/*ChemEngineering*/*Processes*, PMC *Nat. Commun.*/*Ind. Eng. Chem. Res.*/*J. CO2 Util.*/*ACS Omega*/*Topics in Catalysis*) 및 산업 플랜트 공개 실측 데이터 **89건(26편 문헌 출처, 8개 물질·모델 쌍)**을 [`data/public_benchmarks/literature_experimental_dataset.json`](data/public_benchmarks/literature_experimental_dataset.json)에 정리하고(진단 벤치마크 21건 별도), **유량·장입량 스케일 불변 도메인 가드 + 원료 조성(나프텐·방향족·C7+) 기술자 + 캠페인 균형 중첩-CV** 기반의 실험군별 교차검증(**Domain-guarded Leave-One-Group-Out CV**)으로 정확도를 검증했습니다(`.venv/bin/python scripts/evaluate_literature_learning.py`).

교차검증은 매번 한 실험군(`group_id`)을 통째로 빼고 나머지 실험군으로 학습합니다. 같은 문헌도 실험군이 다르면 학습과 검증에 함께 쓰일 수 있습니다. 예를 들어 나프타의 벤젠 수율 10건 중 9건은 같은 문헌에서 나온 3개 실험군입니다. 아래 수치만으로 새로운 논문이나 독립된 공장의 예측 정확도를 판단하기는 어렵습니다.

| 물질 · 모델 | 조건 / 실험군 | 도메인 내 검증 | 원본 물리 MAE | 보정 후 LOGO-CV MAE | 개선율 | 검증 게이트 판정 |
|---|---:|---:|---:|---:|---:|---|
| 1,3-부타디엔 (나프타 스팀 크래킹 PFR) | 12건 / 5군 | **11/12건 (4/5군)** | 2.29 wt% | **0.81 wt%** | **+64.8%** | 승인 (`PROMOTE`) |
| BTX 방향족·벤젠 (나프타 스팀 크래킹 PFR) | 10건 / 4군 | **9/10건 (3/4군)** | 3.78 wt% | **1.72 wt%** | **+54.4%** | 승인 (`PROMOTE`) |
| 프로필렌 (나프타 스팀 크래킹 PFR) | 12건 / 5군 | **11/12건 (4/5군)** | 3.96 wt% | **1.90 wt%** | **+52.0%** | 승인 (`PROMOTE`) |
| 에틸렌 (나프타 스팀 크래킹 PFR) | 12건 / 5군 | **11/12건 (4/5군)** | 6.31 wt% | **3.21 wt%** | **+49.2%** | 승인 (`PROMOTE`) |
| 프로필렌 (프로판 탈수소화 PDH PFR) | 8건 / 6군 | **2/8건 (2/6군)** | 5.38 wt% | **4.41 wt%** | **+18.0%** | 승인 (`PROMOTE`) |
| 수소 · 합성가스 (SMR PFR) | 10건 / 5군 | 3/10건 (3/5군) | **4.24 wt%** | 4.12 wt% | +2.7% | 물리기준 유지 (보수적 게이트 <5%) |
| 메탄올 (메탄올 합성 촉매 PFR) | 18건 / 9군 | 8/18건 (4/9군) | **2.32 wt%** | 2.51 wt% | -8.2% | 물리기준 유지 (보정 후 오차 증가) |
| 스티렌 (에틸벤젠 탈수소화 PFR) | 7건 / 3군 | 0/7건 (0/3군) | 20.35 wt% | 20.35 wt% | 0.0% | 물리기준 유지 (검증 7건 모두 도메인 외) |

공개 논문 데이터는 기본 라이브러리에 자동 적재되지 않으며, 원할 때 Web UI의 **「검증된 공개 논문 데이터 불러와 지속 학습」** 버튼, 자연어 프롬프트(`"공개 논문 데이터 불러와서 학습해줘"`), API(`POST /api/platform/learning/import-literature`), 또는 CLI(`--import-literature`)로 선택 적용할 수 있습니다.

## Google Antigravity 및 OpenAI Codex에서 편집하기

Python 3.12와 Node.js 22/24가 설치된 Linux 또는 macOS에서 저장소를 복제하고 프로젝트 폴더 전체(`predict-model`)를 엽니다. Windows에서는 WSL의 Bash 터미널에서 아래 명령을 사용하세요.

### Google Antigravity / VS Code
명령 팔레트에서 `Tasks: Run Task`를 선택합니다.
1. 처음에는 **환경 설치**(`bash scripts/install.sh`)로 가상환경을 만들고 프런트엔드를 빌드합니다.
2. **모델 서버 실행**(`bash scripts/start.sh`) 후 `http://127.0.0.1:8000`에 접속합니다.
3. `backend` 또는 `frontend/src`를 수정한 뒤 **테스트 및 빌드**(`bash scripts/check.sh`)를 실행합니다. 백엔드 변경 후에는 서버를 종료하고 다시 실행합니다.

Python 인터프리터를 직접 선택할 때는 프로젝트의 `.venv/bin/python`을 지정하세요.

### OpenAI Codex (Codex CLI · IDE 확장 · Codex Cloud)
저장소 루트에 Codex 표준 지침 파일인 [`AGENTS.md`](AGENTS.md)가 포함되어 있어, Codex가 저장소를 열면 구조·설치 명령·테스트 명령·과학적 검증 규칙을 자동으로 인식합니다.
1. **환경 설치**: `bash scripts/install.sh`
2. **전체 검증 (메커니즘 무결성 + pytest 전체 테스트 + 프런트엔드 빌드)**: `bash scripts/check.sh`
3. **공개 논문 정확도 재평가**: `.venv/bin/python scripts/evaluate_literature_learning.py`
4. **CLI / 자연어 프롬프트 테스트**: `bash scripts/cli.sh --prompt "공개 논문 정확도 테스트 결과 보여줘"`
