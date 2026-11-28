# Lab Process RAG — 외부 검증 데이터 및 시뮬레이션 자료

최종 조사·수집: 2026-11-28

## 목적과 데이터 분리 원칙

이 문서는 앱 내부 데모와 분리된 외부 검증 자료의 등록부다. 출처가 있는 공개 데이터, 문헌에서 추출한 레시피, 물리 모델 회귀 사례, 합성 데모는 서로 다른 역할이다. 공개 데이터라고 해서 곧바로 독립적인 과학 정답이 되는 것은 아니다. 출처 DOI/샘플 ID/파일 체크섬을 유지하고, 문헌 데이터 분할은 가능하면 논문 단위로 한다. 데이터셋 수집만으로 모델 정확도나 시뮬레이터 타당성을 검증 완료 처리하지 않는다.

`data/validation/downloads/`는 크기가 큰 원본 저장용이며 Git에서 제외한다. 재현 가능한 재수집 정보, 출처, 라이선스와 체크섬은 이 문서에 기록한다. 작은 파일은 개별 라이선스가 명시되고 출처를 보존하는 경우에만 저장소에 포함한다. 기존 앱 DB, 백업, `demo-*` 파일은 검증 정답 데이터가 아니다.

## 전체 파이프라인 검증 매트릭스

| 파이프라인 단계 | 외부 기준 자료 | 확보 상태·위치 | 가능한 검증 | 할 수 없는 검증 / 제한 |
|---|---|---|---|---|
| 실험 과정·재료·조건 입력 / 문헌 레시피 검색 | Solution-based inorganic synthesis dataset, 35,675개(수열 20,037 + 침전 15,638) | 원본 JSON 로컬 다운로드: `data/validation/downloads/solution_synthesis_recipes.json`; CC BY 4.0로 배포된 Figshare record, 175,426,178 bytes | 레시피 필드/화학종/재료량/공정 단계 추출, 검색 회수율, 논문 DOI 연결 | 문헌 추출 값이며 실험 재현 성공, 실패 원인, 형상/입자 크기 ground truth 아님. 라이선스는 원 논문 데이터 availability/저장소 메타데이터를 함께 확인 |
| 수열합성 조건에서 제품/의사결정 | ZeoSyn 23,961개 문헌 기반 제올라이트 합성 경로 | `data/validation/experimental/zeosyn/ZEOSYN.xlsx` + upstream MIT LICENSE; 10.7 MiB | hydrothermal route 구조화, 문헌 내 조건/제품 프레임워크 탐색, 추천 후보의 과거 경로 근접성 | 제올라이트 전용. 다른 물질계에 일반화할 수 없고, 실제 성공률/수율·형상 레이블 아님. train/test는 DOI/paper 단위로 분할 |
| 입력 과정 → 여러 측정치 → 통합 분석 | University of Bath solvothermal CeO₂ | 7개 원본 파일 in `data/validation/experimental/bath-ceria/`; 개별 데이터 CC BY 4.0; 총 약 14 MiB | 출처 샘플 키를 유지한 XRD, SAXS, N₂ sorption, SEM/EDX, XPS, TPR, CO oxidation file ingestion과 cross-modal 연결 | 세리아/깊은 공융용매 연구로 ZnO 및 임의 수열 조건의 정답이 아님. 논문에 보고된 측정/샘플만 포함 |
| 과학 주장·인용 근거 검색 | SciFact expert evidence annotations + abstract corpus | `data/validation/evidence/scifact/data.tar.gz`; 3.0 MiB | SUPPORTED / REFUTED / NOT ENOUGH INFO 라우팅, 근거 문장 회수와 인용 연결의 plumbing 평가 | 생의학 초록 중심이라 재료/공정 과학 지식의 정확도 평가는 아님. claim annotation CC BY 4.0, abstract corpus ODC-By 1.0이라는 상이한 조건 보존 |
| JEV action 선택 / 도구 보류 | ZeoSyn, 솔루션 레시피의 출처·조건 필드 + SciFact evidence labels | 자료 확보됨. JEV action gold label은 미작성 | 입력 부족 시 보류/자료요청, 공정군별 retrieval/도구 선택 후보를 전문가 검토할 수 있음 | 공개 데이터에는 본 앱의 action schema(실행·요청·검토·보류)에 대한 검증된 정답 라벨이 없음. 별도 전문가 라벨셋 필요 |
| 실험 결과·공정 변수 및 Bayesian optimization / 다음 실험 제안 | `docs/research-data/cross-domain-process-outcomes.csv`: 7개 문헌 기반 campaign, 총 125행 (ZnO/Co ciprofloxacin, CuFeO₂ BBD, PMMA Taguchi, 수열액화/공침 사례 등) | 저장소 내 source-linked reference CSV. 원본 공개 논문 URL/표·SI 위치와 데이터 품질 메모는 각 행에 기록 | 입력/출력 정규화, 같은 campaign의 factor→reported outcome 회고, paper/campaign-grouped holdout, BO 후보 비교 | 서로 다른 반응·단위·측정치의 행을 한 데이터셋처럼 섞어 하나의 모델 정답으로 쓰면 안 됨. 한 편·한 재료계의 작은 campaign은 범용 BO를 검증하지 않음. DOI/campaign 무작위 행 분할 금지. 각 원문의 조건·통계 품질 메모 확인 |
| spin coating / 막 두께 | Polystyrene/glass, 18행 실험표(농도·rpm·두께) | 논문은 확인; CC BY-NC-ND이므로 표를 복제·가공하여 프로젝트 데이터로 배포하지 않음 | 외부 논문 기준으로 EBP 모델의 정성적 방향 및 문헌 기반 학습 분리 절차를 설계 | polystyrene/toluene 조건은 sol-gel zinc acetate 코팅에 바로 적용 불가. 18행은 작은 데이터이며 실험 반복/프로토콜의 차이를 고려해야 함 |
| 교반 유동장 / CFD | HZDR CFD-grade stirred tank PIV/PSV | 원본 ZIP 로컬: `data/validation/downloads/stirred_tank_piv.zip`; 161,890,899 bytes; CC BY 4.0; MD5 검증 | 난류 교반 탱크 수치장 대 실측 속도장 비교, CFD 경계조건/출력 점검 | Rushton 임펠러·baffled tank이지 마그네틱 stir bar가 아님. 이를 stir-bar 정답으로 사용하지 말 것 |
| AFM 전처리·표면 계량 | Southampton AFM topography/friction dataset (289 MB); afMLevel masks (약 3 GB) | Southampton: 출처상 CC Attribution, 자동 다운로드 시 401 보안 차단으로 미수집. afMLevel: CC BY 4.0이지만 약 3 GB라 이번엔 미수집. MDSB OSF 항목별 라이선스 불명 | 표면 높이 원본과 AFM leveling/mask 정답을 갖춘 후보 | Southampton의 friction/2D material domain과 앱의 거칠기 파이프라인에 차이가 있음. afMLevel은 생체분자 AFM이며 재료 표면 정량의 대체 ground truth가 아님 |
| SEM segmentation / TEM morphology | MDSB SEM/AFM segmentation masks; Bath SEM/EDX | MDSB component 라이선스가 확인되지 않아 미수집. Bath SEM/EDX 확보됨 | Bath EDX file parsing/측정 결과와 sample-key 매핑 | Bath data에 일반적인 pixel-wise segmentation ground truth가 없음. MDSB SEM은 라이선스 확인 뒤 별도 취득 필요; 공개된 1–10 GB SEM 분류집합은 masks/계량값이 아님 |
| PHREEQC 수용액 평형 | USGS PHREEQC v3 official Example problems, `phreeqc.dat` | 모델/공식 DB는 현재 앱 의존성/구현에 포함; USGS Example 2 회귀테스트 있음 | speciation, equilibrium, mixing 등에 대한 코드 회귀 | PHREEQC 예제 통과는 실제 수열합성 침전·핵생성·크기·형태·수율·속도 예측 검증이 아님. SI > 0은 실제 침전 증거가 아님 |
| 건조·코팅·물성 보완 시뮬레이션 | SciPy ODE, IAPWS-IF97, `thermo` | 프로젝트 종속성으로 설치/연결된 상태; 각 모델의 현재 범위는 `docs/SIMULATION_ENGINES.md`, `docs/COATING_DRYING_THERMAL_MODELS.md` | 낮은 비용으로 ODE/수증기압/순수 성분 물성 계산 | 실제 혼합물/막의 증발, 열질량전달 계수/용매-용질 상호작용은 해당 조성 데이터 없이는 예측 검증 불가 |

## 취득한 원본·검증 결과

| 파일 | 크기 | SHA-256 또는 무결성 | Git 포함 여부 |
|---|---:|---|---|
| `data/validation/experimental/bath-ceria/XRD_paper.zip` | 245,549 B | `4cf021b05dc023d9201a89189b657b12c5f8ac8350a40c8ce6c5c8d0b5899cdf` | 포함 |
| `data/validation/experimental/bath-ceria/SEM_EDX_paper.zip` | 11,730,565 B | `ec6ff825559a27d3167e4d819477acba4c195cf57ab034a06ad0c5d05eef0d88` | 포함 |
| Bath `SAXS_paper.zip`, `N2sorption_paper.zip`, `CO_oxidation_paper.zip`, `XPS_CeOx_Data.xlsx`, `TPR_data_paper.zip` | 합계 약 4 MiB | 이 저장 시점 이후 해시 표 생성 | 포함 |
| `data/validation/experimental/zeosyn/ZEOSYN.xlsx` | 11,284,987 B | `95f9b8f5d1464fc3d577d93f9551e40cc984b5b475a49ddc8177f598c3c1987c` | 포함, MIT LICENSE 동봉 |
| `data/validation/evidence/scifact/data.tar.gz` | 3,115,079 B | `11c621288d41ac144d29b13b0f8503b3820b7d6e8b1f6ff24dff335c196d76be` | 포함, 원본 `LICENSE.md`와 data schema 동봉 |
| `data/validation/downloads/solution_synthesis_recipes.json` | 175,426,178 B | `0f6df92072c4529388a6a904bee2c7563886dede9f8739f12a81d00b8b2958a3` | Git 제외, 로컬 원본 |
| `data/validation/downloads/stirred_tank_piv.zip` | 161,890,899 B | MD5 `676fde2581f5f406e47aae8e707dff32` 일치 | Git 제외, 로컬 원본 |

## 경량 로컬 실행 도구 평가

| 도구 | 역할·실제 연결 | 이 Mac에서의 현실성 | 이 도구가 해결하지 않는 문제 |
|---|---|---|---|
| PHREEQC 3 + `phreeqc.dat` | aqueous speciation/equilibrium. 기존 App 시뮬레이션 | 이미 프로젝트에서 실행 가능한 경량 계산 | 침전 발생/핵생성/나노구조 성장·수율·반응속도 보장하지 않음 |
| SciPy `solve_ivp` | 공정 단계 ODE(건조/증발, 모델 파라미터가 확보된 경우) | 이미 dependency로 사용. 소형 0D/1D ODE는 노트북에서 매우 가벼움; 별도 거대 solver 설치 불필요 | 계수/기작/혼합물 데이터가 틀리면 수치 해가 나와도 과학적으로 맞는 것은 아님 |
| IAPWS-IF97 (`iapws`) | 물/수증기 상태량, 포화압력 | 이미 dependency; 순수 물 상태 계산에 적합 | 용액 활동도/다성분 혼합물 증기압으로 자동 확장되지 않음 |
| `thermo` | 물질/혼합물 물성 추정 | Python CPU 계산으로 가벼움; 현재는 추정 범위와 순수 성분 한계를 명시해야 함 | 전구체 반응·가수분해·복합체 형성의 실측 검증된 모델 아님 |
| OpenFOAM 14 (Multipass Ubuntu) | CFD / 현재 구현은 RANS/MRF 예제 기반 | 이미 게스트에 설치. VM 6 vCPU / 약 7.7 GiB이며, 낮은 mesh의 작은 benchmark는 가능하나 162 MB PIV 전체비교 및 격자수렴까지는 별도 성능측정 필요 | 현재 예제 Rushton turbine은 magnetic stir bar 해석이 아님; 사용자 Mac의 일반 브라우저 응답시간과 동일하게 단정하지 않음 |
| Gwyddion | AFM/SPM height-field 분석 및 파일 호환 | 가벼운 데스크톱 오픈소스 후보; 현재 앱에 자동 연결되었다고 간주하지 않음 | 설치 여부·headless 연동·실제 파일 검증은 미실행 |

이 단계에서는 새 무거운 시뮬레이션 프레임워크를 더 설치하지 않았다. PHREEQC, SciPy, IAPWS, `thermo`, OpenFOAM은 이미 프로젝트/로컬 환경에서 사용 가능한 도구를 우선 검증대상으로 삼는다. 공개 수열합성 레시피 데이터가 있어도 모든 재료에 사용할 수 있는 범용 물리적 성장 solver가 존재한다고 간주하지 않는다.

## 수집·검증 목표 등록부

상태값은 로드맵 상태와 같다. `ACQUIRED`는 다운로드 및 라이선스 정보를 정리했다는 뜻일 뿐 모델 검증 완료가 아니다.

| ID | 목표 | 우선순위 | 현재 상태 | 다음 완료 조건 / 의존성 |
|---|---|---:|---|---|
| DATA-01 | 수열/침전 문헌 레시피 corpus 보존 및 원문 DOI provenance 연결 | P0 | ACQUIRED_LOCAL | 샘플 JSON schema 점검, 원문 링크 검증, 논문 단위 split |
| DATA-02 | 실험 공정과 다중 장비 데이터의 동일 샘플 통합 benchmark | P0 | ACQUIRED | Bath sample key↔XRD/SAXS/SEM-EDX 등 연결 파서 및 source row 감사 |
| DATA-03 | 과학 근거 검색·SUPPORT/REFUTE/UNKNOWN citation benchmark | P0 | ACQUIRED | SciFact 원본 라이선스 구획을 준수한 parser/evaluator, 자료형별 지표 |
| DATA-04 | 기기 데이터의 정량 정확도 benchmark (XRD/AFM/SEM/TEM) | P0 | PARTIAL | Bath XRD/EDX 확보; diffraction wavelength/reference phase labels, AFM height+traceable calibration, microscopy masks 필요 |
| DATA-05 | 교반 시뮬레이션을 PIV 실측과 비교 | P1 | ACQUIRED_LOCAL | zip hash 확인, 변수/단위 파싱, 본 CFD case geometry를 PIV geometry와 맞춘 후 작은 mesh로 검증 |
| DATA-06 | 실제 마그네틱 stir bar geometry·RPM·vessel 조건에서 유동 데이터 확보 | P0 | NOT_STARTED | 검증된 공개 PIV 자료 또는 연구자 실측과 stir-bar/용기·점도 메타데이터 필요 |
| DATA-07 | spin coating/drying 예측 benchmark | P1 | PARTIAL | PS spin-coating 논문 표는 CC BY-NC-ND라 데이터 파일로 복사 금지. 허용 가능한 CC BY/open measurements와 조성·단계 계측 확보 |
| DATA-08 | 수열 합성 조건→상/형상/수율/실패의 실측 ground truth | P0 | PARTIAL | Bath·ZeoSyn은 도메인 제한/문헌 데이터. 동일 캠페인의 실험별 조건 및 실패 포함 실제 측정자료 필요 |
| DATA-09 | 물성·ODE·열/물질전달 시뮬레이터 검증 | P1 | IN_PROGRESS | PHREEQC USGS examples 외에 water/solvent pure-property regression 및 공개 열전달 benchmark 별도 추가 |
| DATA-10 | JEV action / ask/abstain / tool-selection gold labels | P0 | NOT_STARTED | 독립 연구자 검토, action taxonomy, 논문 단위 leakage 방지 split, uncertainty/calibration 평가 |
| DATA-11 | BO / candidate recommendation의 공개 실험 회고 검증 | P0 | PARTIAL | 기존 BBD 자료와 다수 campaign, 동일 초기 budget, paper/campaign split, random/LHS/GP 기준선 비교 |
| DATA-12 | 외부 데이터의 출처·라이선스·sha256 자동 무결성 등록 | P1 | IN_PROGRESS | download manifest script 또는 검증 명령, 라이선스 파생/재배포 한계 확인 |
| DATA-13 | Gemma explanation factuality / claim-evidence alignment | P1 | NOT_STARTED | SciFact 일반 benchmark + 재료과학 전문가 검토셋 및 model/prompt version 고정 |
| DATA-14 | 사용자 입력 → 도구 실행 → JEV → LLM 설명 → 다음 실험 통합 E2E | P0 | NOT_STARTED | 위 데이터셋별 evaluator와 연결된 고정 test set, 실데이터 API 경로와 provenance snapshot |

## 지금 당장 가능한 다음 검증 작업

1. ZeoSyn, Bath, SciFact 원본의 압축 무결성·레코드 수·필수 필드 점검.
2. Bath XRD `.xyd`를 현재 XRD parser로 읽고 파장/2θ 메타데이터와 샘플 키를 보존할 수 있는지 확인.
3. Bath EDX spreadsheet/report 및 TPR/XPS/SAXS 등 현재 분석 도구와 맞지 않는 포맷을 목록화.
4. PHREEQC 공식 예제 regression과 앱 API 입력·결과 provenance 연결 상태를 확인.
5. PIV 데이터의 geometry/coordinate/units를 조사한 뒤에만 OpenFOAM 결과와 비교. Rushton 데이터로 magnetic bar 모델을 “검증”하지 않는다.
6. JEV, Gemma, BO의 외부 ground-truth는 아직 없다. 현재 데이터가 있다고 정확도 점수를 주장하지 말고, 다음 단계에서 별도 전문가 판정 라벨을 마련한다.
