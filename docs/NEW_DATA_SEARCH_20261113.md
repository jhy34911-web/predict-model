# 공개 스팀 크래킹 자료 재조사 · 2026-11-13

이번 조사에서 **원료·스팀 비·압력·온도/시간 이력과 에틸렌·프로필렌 실측 질량수율이 함께 확인된 추가 검증행은 확보하지 못했습니다.** 아래 결과는 실제 접근한 자료에 한정합니다. 공개 실험이 존재하지 않는다는 뜻은 아닙니다.

## 접속 결과

Crossref(`api.crossref.org`), OpenAlex(`api.openalex.org`), Google 검색, MDPI(`www.mdpi.com`), ScienceDirect(`www.sciencedirect.com`), Zenodo(`zenodo.org`), Figshare API(`api.figshare.com`), ACS(`pubs.acs.org`)를 실제 요청했습니다. 현재 실행 환경에서는 모두 HTTPS 프록시의 `Tunnel connection failed: 403 Forbidden`으로 응답해 원문·수치표를 읽지 못했습니다. 저장된 허용 도메인 설정만으로 해당 접속이 성공했다고 판단하지 않았습니다.

`github.com`의 공개 HTML과 `raw.githubusercontent.com`의 공개 파일은 접근됐습니다. GitHub API(`api.github.com`)는 같은 CONNECT403이었고, 공개 HTML 검색은 여러 요청 후 HTTP429를 반환했습니다. 우회나 TLS 검증 해제는 하지 않았습니다.

실제 GitHub 검색어에는 `naphtha steam cracking`, `n-heptane pyrolysis data`, `steam cracking dataset`, `naphtha yield`, `pyrolysis experimental data`, `kinetic naphtha` 등이 포함됐습니다. 게임 DRM 관련 검색 결과는 화학공정 자료에서 제외했습니다.

## 새로 읽은 후보와 제외 이유

| 후보 | 직접 읽은 내용 | 실측 검증 제외 이유 |
| --- | --- | --- |
| [RagabLabs/NaphthaCracking-Lab](https://github.com/RagabLabs/NaphthaCracking-Lab), [README 원문](https://raw.githubusercontent.com/RagabLabs/NaphthaCracking-Lab/main/README.md) | `Scientific scope`는 산업 수율·반응속도를 예측하지 않는다고 설명하고, `Examples are synthetic teaching cases`라고 명시합니다. 예제의 헥산/헵탄 반응망은 가상 반응입니다. | 교육용 합성 예제를 실험 관측이나 학습 목표로 사용할 수 없습니다. |
| [JeslinJacobJoseph/ML-Driven-Naphtha-Yield-Prediction](https://github.com/JeslinJacobJoseph/ML-Driven-Naphtha-Yield-Prediction), [README 원문](https://raw.githubusercontent.com/JeslinJacobJoseph/ML-Driven-Naphtha-Yield-Prediction/main/README.md) | 대기압 증류장치(ADU)에서 원유로부터 얻는 나프타 수율 모델입니다. 실제 공장자료가 없어 `physics-informed synthetic data` 1,500행을 생성했다고 명시합니다. | 나프타를 분해하는 스팀 크래킹과 대상 공정이 다르고, 목표값도 실측이 아닙니다. 제시된 ML 정확도를 본 모델 정확도로 전용하지 않습니다. |
| [vvkozlov/SteamCracking](https://github.com/vvkozlov/SteamCracking), [README 원문](https://raw.githubusercontent.com/vvkozlov/SteamCracking/master/README.md) | `Attempt to create rigorous Steam Cracker model`로 설명되는 계산 코드입니다. | 기존 조사와 동일하게 계산 코드를 실측 수율표로 보지 않습니다. |

해당 저장소의 계산식·데이터·코드를 앱으로 복사하거나 실제 실험행으로 등록하지 않았습니다.

## 공식 SciExpeM 예제 재확인

[CRECKMODELING/SciExpeM_API](https://github.com/CRECKMODELING/SciExpeM_API)의 현재 공개 체크아웃을 실제로 받아 `19f21090a82de041e7f3357b8c6de9e1f57d967c` 커밋임을 확인했습니다. 이는 앞서 검토한 커밋과 같습니다.

`Examples/scripts/data`의 입력 사전을 직접 읽었습니다.

- `PFR_profiles_inputOS.dic`: 기존 톨루엔/Ar 프로파일 자료입니다. 길이210mm, 내경6.8mm, 압력4,000Pa이며 새 나프타/스팀 자료가 아닙니다.
- `JSR_inputOS.dic`: 자일렌0.005/O₂0.105/He0.89, 체류시간2s, 압력1.066bar인 산화 JSR입니다.
- `PF_inputOS.dic`: cyclopentene/O₂/Ar 공급의 화염입니다. 별도 H₂O/Ar 고온 흐름이 있어도 스팀 크래킹 실험으로 분류하지 않습니다.
- `Flowtime_inputOS.dic`: phenol0.000533/O₂0.005830/N₂0.993637, 1atm, 1169K 조건의 산화 자료입니다.
- `CF_inputOS.dic`: allene/Ar과 O₂/Ar을 공급하는 대향류 화염입니다.

따라서 추가 예제들을 실제 나프타·대리원료 스팀 크래킹 검증행으로 승인하지 않았습니다. 기존 톨루엔/Ar 자료가 보여주는 범위 밖 진단과 실제 나프타 수율 검증을 계속 구분해야 합니다.

## 다음 자료의 승인 조건

새 자료는 최소한 실제 측정과 시뮬레이션의 구분, 원료 성분·분율 기준, 건조 원료 대비 스팀 질량비, 절대압력, 온도 이력과 체류시간 정의 또는 형상/유량, 생성물 수율의 질량·몰 기준, 원문 표/실험 식별자가 필요합니다. 누락 조건을 UI 기본값으로 채운 결과나 다른 모델의 예측을 실제 측정값으로 채점하지 않습니다.

이번 조사로 새 실측 학습·검증행이나 정확도 향상률을 생성하지 않았습니다.
