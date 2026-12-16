# 반응 메커니즘 출처와 변환 검증

검토일: 2026-11-13. 이전 작업공간의 소스 파일은 현재 환경에 남아 있지 않아, 공개 원본을 다시 받아 메커니즘을 재구성했습니다. 이전 ZIP 파일을 복원한 것은 아닙니다.

## 사용한 원본

- 저장소: [jiweiqi/CollectionOfMechanisms](https://github.com/jiweiqi/CollectionOfMechanisms)
- 고정 커밋: `202dd972cf83583570a1090864e3fa3c8ddb5be5`
- 기본 입력: [`JetSurf/2.0/JetSurf2.cti`](https://github.com/jiweiqi/CollectionOfMechanisms/blob/202dd972cf83583570a1090864e3fa3c8ddb5be5/JetSurf/2.0/JetSurf2.cti)
- 저자 인용: Wang et al., *A high-temperature chemical kinetic model of n-alkane (up to n-dodecane), cyclohexane, and methyl-, ethyl-, n-propyl and n-butyl-cyclohexane oxidation at high temperatures*, JetSurF version 2.0, September 19, 2010.
- 이 배포본은 CTI 머리말에 명시된 **JES/Caltech 2018-07-01 열역학 NASA 다항식 재피팅**을 포함합니다. 원래 CHEMKIN `Thermdat.txt`를 그대로 변환하면 이 재피팅을 보존하지 못하므로, 실행하지 않고 읽은 CTI의 수치를 사용했습니다.
- 종 348개, 반응 2,163개입니다. NASA7 종, 기본 Arrhenius 반응 1,765개, 3체 반응 11개, falloff 반응 387개(Troe 또는 Lindemann)를 포함합니다.

원문 `Mech_JetSurF2.0.txt`, `Thermdat.txt`, `Trandat.txt`, `JetSurf2.cti`, 저장소 README와 MIT LICENSE를 `data/mechanisms/source/`에 그대로 보존했습니다. 여섯 파일의 SHA-256은 변환 스크립트에 고정했고 `metadata.json`에도 기록했습니다. 원저자·연구 인용과 저장소 라이선스를 함께 보존하며, 저장소의 MIT 표시가 개별 원 논문 전체의 재배포 허가를 뜻한다고 해석하지 않습니다.

## CTI를 실행하지 않는 변환

`scripts/prepare_mechanism.py`는 CTI를 Python AST로만 읽습니다. 파일을 import하거나 `eval`, `exec`, `cti2yaml`로 실행하지 않습니다. 허용된 최상위 호출은 `units`, `ideal_gas`, `species`, `reaction`, `three_body_reaction`, `falloff_reaction`뿐입니다. 숫자·문자열은 `ast.literal_eval`로 읽고, NASA·Troe·기체 수송 정보도 정해진 필드만 변환합니다. 알 수 없는 실행문이나 인수는 거부합니다.

NASA7 온도 구간·계수, 원자 조성, 반응 순서, Arrhenius A/b/Ea, 압력 극한, Troe 계수, 충돌 효율과 duplicate 표시를 YAML로 옮겼습니다. 단위는 원본과 같은 `cm`, `mol`, `s`, `cal/mol`로 선언하고 Cantera가 내부 SI로 변환합니다. 원본 계수를 피팅하거나 변경하지 않았습니다.

## 독립적인 단위 검산

변환 후 실제 Cantera 객체를 읽어 모든 종의 NASA7 계수와 원자 조성을 원본 리터럴과 대조합니다. 2,550개 Arrhenius 식(기본·3체 반응 및 falloff의 고압/저압 극한)을 다음 식으로 별도 검산했습니다.

\[
A_{SI}=A_{source}\,1000^{1-n},\qquad E_{a,SI}=4184\,E_{a,source}
\]

여기서 n은 해당 속도식의 총 반응차수입니다. 원본 A의 농도 단위는 mol/cm³, Cantera 농도 단위는 kmol/m³입니다. 따라서 2차 반응 A는 10⁻³배, 3차 반응 A는 10⁻⁶배가 됩니다. 원본 Ea의 cal/mol은 Cantera의 J/kmol로 4,184배 변환됩니다. falloff의 저압 극한은 고압 극한보다 반응차수가 1 높습니다. b와 duplicate 표시도 대조합니다.

기본 1차 검산용 원본 반응은 0부터 세는 번호 1,896의 `cC6H12 <=> C6H12`입니다. A=5.01×10¹⁶ s⁻¹, b=0, Ea=88,232 cal/mol=369,162.688 J/mol입니다. 단독 해석해 검산에서는 이 반응의 순방향만 사용하며, 상세 메커니즘 전체는 역반응과 2차 반응도 계산합니다.

## 적용 범위

원문은 **약 1 atm에서의 계산용**이라고 명시합니다. 다른 압력의 일부 계수는 원문 주석이며, 현재 원본 모델에 활성화된 PLOG 표가 아닙니다. 압력 입력을 바꾸는 계산 자체와 압력 범위의 실험 검증을 구분해야 합니다. 이 재구성에서 이전의 선택적 압력 보강 모델은 복구했다고 주장하지 않습니다.

원본은 연소용 대리원료 상세 메커니즘입니다. 이를 무산소 스팀 크래킹 PFR의 연구 계산에 사용하며, 실제 나프타 공장의 검증된 수율 모델로 간주하지 않습니다. 지원되는 대표 원료는 `NC5H12`, `NC6H14`, `NC7H16`, `NC8H18`, `cC6H12`, `C6H5CH3`, `C6H6`, `C6H12`입니다. 마지막 종은 1-헥센이며, 사이클로헥산과 구별됩니다. C5 이상 이소파라핀을 포함한 전체 PIONA 대응은 지원하지 않습니다.

## 재현

```bash
.venv/bin/python scripts/prepare_mechanism.py --verify
```

확인 결과: 원본 여섯 파일의 해시, 결정적인 AST→YAML 재구성 결과, 348종/2,163반응, 348종 NASA7 및 2,550개 Arrhenius 식이 일치했습니다. 숫자 계산의 재현은 실제 수율 정확도의 검증과 다릅니다.

명시적으로 재생성할 때만 다음을 사용합니다.

```bash
.venv/bin/python scripts/prepare_mechanism.py --build
```

이 명령은 검증된 원본 리터럴로 YAML과 메타데이터를 다시 만듭니다. 일반 시작이나 설치에서는 `--verify`로 기존 파일의 무결성을 확인하면 됩니다.
