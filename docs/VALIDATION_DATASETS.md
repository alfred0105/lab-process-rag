# Lab Process RAG — 외부 검증 데이터 및 시뮬레이션 자료

최종 조사·수집: 2026-11-29

## 목적과 데이터 분리 원칙

이 문서는 앱 내부 데모와 분리된 외부 검증 자료의 등록부다. 출처가 있는 공개 데이터, 문헌에서 추출한 레시피, 물리 모델 회귀 사례, 합성 데모는 서로 다른 역할이다. 공개 데이터라고 해서 곧바로 독립적인 과학 정답이 되는 것은 아니다. 출처 DOI/샘플 ID/파일 체크섬을 유지하고, 문헌 데이터 분할은 가능하면 논문 단위로 한다. 데이터셋 수집만으로 모델 정확도나 시뮬레이터 타당성을 검증 완료 처리하지 않는다.

`data/validation/downloads/`는 크기가 큰 원본 저장용이며 Git에서 제외한다. 재현 가능한 재수집 정보, 출처, 라이선스와 체크섬은 이 문서에 기록한다. 작은 파일은 개별 라이선스가 명시되고 출처를 보존하는 경우에만 저장소에 포함한다. 기존 앱 DB, 백업, `demo-*` 파일은 검증 정답 데이터가 아니다.

## 전체 파이프라인 검증 매트릭스

| 파이프라인 단계 | 외부 기준 자료 | 확보 상태·위치 | 가능한 검증 | 할 수 없는 검증 / 제한 |
|---|---|---|---|---|
| 실험 과정·재료·조건 입력 / 문헌 레시피 corpus | Solution-based inorganic synthesis dataset, 35,675 records (hydrothermal 20,037 + precipitation 15,638), 27,031 DOI | 원본 JSON 로컬 다운로드: `data/validation/downloads/solution_synthesis_recipes.json`; CC BY 4.0 Figshare record, 175,426,178 bytes; checksum/audit in `backend/reports/solution_recipe_dataset_audit.json` | 구조화된 반응·재료·operation 정규화, DOI-grouped split 및 parser coverage 점검 | 모든 `paragraph_string`은 105자이며 `<...>` truncation marker 포함. 이를 원문 근거나 citation으로 색인하지 말 것. 수량 13.7%, 용매 30.1%, operation 1.7% 누락; 해당 누락을 이웃 행에서 채우지 말 것. 실제 수율·실패원인·형상 ground truth 없음. 라이선스와 원 논문 데이터 availability는 각 단계에서 유지 |
| 수열합성 조건에서 제품/의사결정 | ZeoSyn official README says 23,961 routes; downloaded workbook has 30,164 data rows, 3,122 DOI strings, 6,203 rows without DOI (count mismatch unresolved) | `data/validation/experimental/zeosyn/ZEOSYN.xlsx` + upstream MIT LICENSE; 10.7 MiB; count/DOI audit warning recorded in README | hydrothermal route 구조화, 문헌 내 조건/제품 프레임워크 탐색, 추천 후보의 과거 경로 근접성 (after record reconciliation and paper-wise holdout) | 제올라이트 전용. 다른 물질계에 일반화할 수 없고, 실제 성공률/수율·형상 레이블 아님. Workbook count mismatch와 DOI 결측을 정리하기 전에는 model validation corpus로 바로 쓰지 말 것. |
| 입력 과정 → 여러 측정치 → 통합 분석 | University of Bath solvothermal CeO₂ | 7개 원본 파일 in `data/validation/experimental/bath-ceria/`; 개별 데이터 CC BY 4.0; 총 약 16 MiB | 출처 샘플 키를 유지한 XRD, SAXS, N₂ sorption, SEM/EDX, XPS, TPR, CO oxidation file ingestion과 cross-modal 연결 | 세리아/깊은 공융용매 연구로 ZnO 및 임의 수열 조건의 정답이 아님. 논문에 보고된 측정/샘플만 포함 |
| 과학 주장·인용 근거 검색 | SciFact expert evidence annotations + abstract corpus | `data/validation/evidence/scifact/data.tar.gz`; 3.0 MiB; 1,409 claims (809 train / 300 dev / 300 test), 5,183 abstracts | SUPPORTED / REFUTED / NOT ENOUGH INFO 라우팅, 근거 문장 회수와 인용 연결의 plumbing 평가. 2026-11-30 retrieval run uses the dev split because the released test split has no gold evidence in this archive. | 생의학 초록 중심이라 재료/공정 과학 지식의 정확도 평가는 아님. dev metrics are not a final untouched test. claim annotation CC BY 4.0, abstract corpus ODC-By 1.0이라는 상이한 조건 보존 |
| JEV action 선택 / 도구 보류 | ZeoSyn, 솔루션 레시피의 출처·조건 필드 + SciFact evidence labels | 자료 확보됨. JEV action gold label은 미작성 | 입력 부족 시 보류/자료요청, 공정군별 retrieval/도구 선택 후보를 전문가 검토할 수 있음 | 공개 데이터에는 본 앱의 action schema(실행·요청·검토·보류)에 대한 검증된 정답 라벨이 없음. 별도 전문가 라벨셋 필요 |
| 실험 결과·공정 변수 및 Bayesian optimization / 다음 실험 제안 | `docs/research-data/cross-domain-process-outcomes.csv`: 7개 문헌 기반 campaign, 총 125행 (ZnO/Co ciprofloxacin, CuFeO₂ BBD, PMMA Taguchi, 수열액화/공침 사례 등) | 저장소 내 source-linked reference CSV. 원본 공개 논문 URL/표·SI 위치와 데이터 품질 메모는 각 행에 기록 | 입력/출력 정규화, 같은 campaign의 factor→reported outcome 회고, paper/campaign-grouped holdout, BO 후보 비교 | 서로 다른 반응·단위·측정치의 행을 한 데이터셋처럼 섞어 하나의 모델 정답으로 쓰면 안 됨. 한 편·한 재료계의 작은 campaign은 범용 BO를 검증하지 않음. DOI/campaign 무작위 행 분할 금지. 각 원문의 조건·통계 품질 메모 확인 |
| spin coating / 막 두께 | Polystyrene/glass 18행 문헌 표 + 공개 PMMA/Toluene qXRR 원시 곡선 | PMMA qXRR archive 로컬: `data/validation/downloads/qxrr_spincoating_zenodo_14602443.zip` (39,330,806 B, CC BY 4.0, SHA-256 `3b760948b8ae9af2d2397ac6ff1e2f46a7bb578ba2e0d140a80462bbd95fe65b`); nested archive contains 730 measured reflectivity curves, paper-trained model and author fit outputs | XRR data ingestion and time-resolved thickness/roughness trend analysis; published standard XRR/qXRR cross-check and PMMA final-thickness cases can anchor a separate benchmark after inputs/model assumptions are reconciled | author `result_spin.npy` are mlreflect fit estimates, not independent direct-thickness ground truth. The PMMA study does not expose all spin-simulation inputs (e.g. dispense volume/solution rheology); its PMMA/toluene/synchrotron setup cannot validate zinc-acetate/ethanol/MEA coating or the EBP result directly. Existing polystyrene table is CC BY-NC-ND and must not be copied |
| 교반 유동장 / CFD | HZDR CFD-grade stirred tank PIV/PSV | 원본 ZIP 로컬: `data/validation/downloads/stirred_tank_piv.zip`; 161,890,899 bytes; CC BY 4.0; MD5 검증 | 난류 교반 탱크 수치장 대 실측 속도장 비교, CFD 경계조건/출력 점검 | Rushton 임펠러·baffled tank이지 마그네틱 stir bar가 아님. 이를 stir-bar 정답으로 사용하지 말 것 |
| AFM 전처리·마스크 | afMLevel의 5개 test split 이미지/levelled reference/mask 쌍 | CC BY 4.0 부분집합 11 MiB in `data/validation/measurements/afm_afmlevel/`; TIFF dtype/크기 및 mask dimensions 검사 | float32 TIFF 입력, leveling reference 비교, binary mask overlap/오류처리 | DNA/생체물리 AFM 도메인. scan lateral size 빠져 있어 absolute particle size 또는 calibrated roughness 근거가 아님. Southampton 289 MB는 데이터 페이지 자동 다운로드에서 HTTP 401, afMLevel 전체(약 3 GB)는 미수집 |
| SEM / TEM 영상 분할·형상 | MetalDAM 실제 금속 미세조직 이미지+pixel masks, NIST synthetic SEM+mask, cobalt oxide nanoparticle TEM segmentation output/hand-labeled subset | MetalDAM 20.9 MB CC BY 4.0, NIST mask+metric 약 1.0 MB (NIST public-use citation terms), cobalt oxide TEM 28.5 MB CC BY 4.0. Sources and local paths below | 실제 SEM microstructure masks 평가, synthetic-noise robustness/known masks, 실제 TEM nanoparticle segmentation output 비교 | MetalDAM은 grain/microstructure, TEM set에는 model-predicted labels와 일부 hand-labeled subset이 함께 있음. 전부 동일 gold standard가 아님. Bath SEM/EDX는 pixel masks가 아님. ZnO/TEM instrument calibration 검증 아님 |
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
| `data/validation/downloads/qxrr_spincoating_zenodo_14602443.zip` | 39,330,806 B | Zenodo MD5 `96483128469dad0c2fadb41fbdf1b23f` 일치; ZIP CRC 통과; SHA-256 `3b760948b8ae9af2d2397ac6ff1e2f46a7bb578ba2e0d140a80462bbd95fe65b` | Git 제외, 로컬 원본; CC BY 4.0 |
| `data/validation/measurements/afm_afmlevel/test/` | 5 raw + 5 leveled float32 TIFF / 5 masks, 11 MiB | 5 raw/reference pairs and masks checked: TIFF SampleFormat float32, 256×256 for index 000 and 512×512 for 001–004; binary mask dimensions match | sample subset included |
| `data/validation/measurements/sem_microstructure/MetalDAM.zip` | 20,924,478 B | upstream MD5 `510e13cea652f862869b19445aa2c3dd` 일치; ZIP CRC 통과; test split image/mask 9쌍, sample 1024×703 RGB/L, labels 0–4 | 포함; CC BY 4.0 |
| `data/validation/measurements/sem_nist/mask_sets.zip` | 258,421 B | MD5 `031a3e5c0cb075f4f49152e455b80836`; ZIP CRC 통과; TIFF 12개, sample 512×512 | 포함; NIST attribution/public use |
| `data/validation/measurements/sem_nist/metrics_sets.zip` | 787,689 B | MD5 `833cd9e976a1a21f601b651eeebe585d`; ZIP CRC 통과 | 포함; NIST attribution/public use |
| `data/validation/measurements/tem_cobalt_oxide/Segmented_images.zip` | 28,497,230 B | MD5 `63edc9b44264f8a1397bff806d58eade`; full archive CRC pass | 포함; CC BY 4.0; 9 HDF5 files (20 ZIP members including metadata), about 671 MB each expanded; HDF5 signatures and full ZIP CRC checked |

## 로컬 검증 결과

### SciFact RAG 회수율 검증 (2026-11-30)

재현 명령(저장소 루트):

```bash
PYTHONPATH=backend backend/.venv/bin/python backend/scripts/benchmark_rag_scifact.py
```

스크립트는 압축 아카이브의 SHA-256을 확인하고 5,183개 abstract를 임시 in-memory SQLite의 기존 `SQLiteFTSProvider`로 검색한다. 300개 dev claim 중 gold evidence document가 있는 188개에 대한 paper-level 결과는 `backend/reports/rag_scifact_retrieval.json`에 저장한다.

| 지표 | 결과 |
|---|---:|
| hit@1 / hit@5 / hit@10 | 0.691 / 0.883 / 0.926 |
| MRR@10 | 0.774 |
| Query latency median / p95 (latest rerun) | 17.658 / 21.714 ms |
| Corpus load + index | 0.565 s |

이는 FTS 검색기가 이 biomedical dev split에서 하나 이상의 annotated evidence abstract를 상위 K개에 포함하는 빈도다. sentence-level excerpt correctness, entailment, citation precision, Gemma 답변 품질은 평가하지 않았다. 112개의 no-evidence claim은 evidence recall 분모에서 제외했으며, 공식 test split 300건에는 gold evidence가 제공되지 않아 평가에 사용하지 않았다. 인메모리 SQLite 시간은 영구 DB나 사용자 체감 API 시간 보장이 아니다.

동일 dev 라벨의 sentence-rationale 진단도 별도로 실행했다. SciFact abstract 문장을 인접한 최대 1,000자 그룹으로 묶어 10,107개 chunk를 만들고, 공식 rationale sentence ID가 들어 있는 chunk를 gold로 평가했다. hit@1/5/10은 `0.500/0.782/0.851`, MRR@10은 `0.633`, median/p95 지연은 `19.684/24.292 ms`였다. 이는 abstract 전체를 한 chunk로 쓴 위 표의 문서 회수율과 chunk granularity가 달라 직접 비교할 정확도 순위가 아니다. 이 진단은 PDF ingestion 경계와 완전히 동일하지 않으며 문장 entailment는 채점하지 않는다. 재현 명령:

```bash
PYTHONPATH=backend backend/.venv/bin/python backend/scripts/benchmark_rag_scifact_sentence_chunks.py
```

상세 결과: `backend/reports/rag_scifact_sentence_chunks.json`.

### RAG chunk overlap 비교 (SciFact 5-fold, 2026-11-30)

재현 명령:

```bash
PYTHONPATH=backend backend/.venv/bin/python backend/scripts/benchmark_rag_scifact_chunk_overlap.py
```

| 후행 문장 겹침 | evidence-positive claims | hit@5 / hit@10 | MRR@10 | 상위 10개 평균 고유 논문 수 | 검색 지연 중앙값 / p95 | 색인 chunk |
|---:|---:|---:|---:|---:|---:|---:|
| 0자 | 693 | 79.65% / 85.57% | 0.651 | 8.481 | 20.006 / 23.997 ms | 10,107 |
| 200자 | 693 | 80.23% / 87.01% | 0.657 | 7.835 | 20.916 / 25.560 ms | 10,803 |

200자 겹침은 recall/MRR을 소폭 높였지만, 결과 목록의 논문 다양성을 낮추고 검색 지연과 index chunk 수를 늘렸다. 추가 중복 억제 없이 프로덕션 PDF indexing에 적용하지 않았다. 이 비교는 고정된 다섯 fold에서 실행한 biomedical 진단이며, 앱 PDF의 실제 paragraph/layout segmentation과 재료과학 도메인을 검증하지 않는다. 결과: `backend/reports/rag_scifact_chunk_overlap.json`.

### JEV 선택기 지연 검증 (2026-11-30)

재현 명령(저장소 루트):

```bash
PYTHONPATH=backend backend/.venv/bin/python backend/scripts/benchmark_jev_selector.py
```

저장소의 source-linked literature outcome 125행에서 기록된 공정 인자·단위와 공정군 이름을 앱의 읽기 전용 입력 형식으로 옮겨 RuleBased selector를 40회씩 호출했다. 결과는 `backend/reports/jev_selector_latency.json`에 저장한다.

| 지표 | 결과 |
|---|---:|
| selector calls | 5,000 |
| 지연 중앙값 / p95 / p99 | 0.1085 / 0.1303 / 0.3340 ms |

이는 Python 프로세스 내부의 규칙 선택 함수 시간만 측정한다. DB 조회, FastAPI, Gemma 설명 생성, 분석·시뮬레이션 실행은 포함하지 않는다. 공정군 이름을 routing goal로 사용했으며, 공개 데이터에 전문가의 다음 행동 정답 라벨이 없어 선택 정확도나 과학적 유용성을 측정하지 않았다.

### 경량 로컬 실행 도구 평가

| 도구 | 역할·실제 연결 | 이 Mac에서의 현실성 | 이 도구가 해결하지 않는 문제 |
|---|---|---|---|
| PHREEQC 3 + `phreeqc.dat` | aqueous speciation/equilibrium. 기존 App 시뮬레이션 | 이미 프로젝트에서 실행 가능한 경량 계산 | 침전 발생/핵생성/나노구조 성장·수율·반응속도 보장하지 않음 |
| SciPy `solve_ivp` | 공정 단계 ODE(건조/증발, 모델 파라미터가 확보된 경우) | 이미 dependency로 사용. 소형 0D/1D ODE는 노트북에서 매우 가벼움; 별도 거대 solver 설치 불필요 | 계수/기작/혼합물 데이터가 틀리면 수치 해가 나와도 과학적으로 맞는 것은 아님 |
| IAPWS-IF97 (`iapws`) | 물/수증기 상태량, 포화압력 | 이미 dependency; 순수 물 상태 계산에 적합 | 용액 활동도/다성분 혼합물 증기압으로 자동 확장되지 않음 |
| `thermo` | 물질/혼합물 물성 추정 | Python CPU 계산으로 가벼움; 현재는 추정 범위와 순수 성분 한계를 명시해야 함 | 전구체 반응·가수분해·복합체 형성의 실측 검증된 모델 아님 |
| OpenFOAM 14 (Multipass Ubuntu) | CFD / 현재 구현은 RANS/MRF 예제 기반 | 이미 게스트에 설치. VM 6 vCPU / 약 7.7 GiB이며, 낮은 mesh의 작은 benchmark는 가능하나 162 MB PIV 전체비교 및 격자수렴까지는 별도 성능측정 필요 | 현재 예제 Rushton turbine은 magnetic stir bar 해석이 아님; 사용자 Mac의 일반 브라우저 응답시간과 동일하게 단정하지 않음 |
| Gwyddion | AFM/SPM height-field 분석 및 파일 호환 | 설치/앱 연결 안 됨. afMLevel TIFF는 source card 요구대로 32-bit float를 보존해야 함 | Gwyddion native format 연동·headless 실행 미검증 |

이 단계에서는 새 무거운 시뮬레이션 프레임워크를 더 설치하지 않았다. PHREEQC, SciPy, IAPWS, `thermo`, OpenFOAM은 이미 프로젝트/로컬 환경에서 사용 가능한 도구를 우선 검증대상으로 삼는다. 공개 수열합성 레시피 데이터가 있어도 모든 재료에 사용할 수 있는 범용 물리적 성장 solver가 존재한다고 간주하지 않는다.

## 수집·검증 목표 등록부

상태값은 로드맵 상태와 같다. `ACQUIRED`는 다운로드 및 라이선스 정보를 정리했다는 뜻일 뿐 모델 검증 완료가 아니다.

| ID | 목표 | 우선순위 | 현재 상태 | 다음 완료 조건 / 의존성 |
|---|---|---:|---|---|
| DATA-01 | 수열/침전 문헌 레시피 corpus 보존 및 원문 DOI provenance 연결 | P0 | ACQUIRED_LOCAL + AUDITED: SHA-256 verified; 35,675 records / 27,031 DOI; all paragraph fields truncated; operation/missing-field coverage recorded in `backend/scripts/audit_solution_recipe_dataset.py` | DOI-grouped evaluation split and source-paper validation; truncated snippets are excluded as evidence text |
| DATA-02 | 실험 공정과 다중 장비 데이터의 동일 샘플 통합 benchmark | P0 | ACQUIRED | Bath sample key↔XRD/SAXS/SEM-EDX 등 연결 파서 및 source row 감사 |
| DATA-03 | 과학 근거 검색·SUPPORT/REFUTE/UNKNOWN citation benchmark | P0 | ACQUIRED | SciFact 원본 라이선스 구획을 준수한 parser/evaluator, 자료형별 지표 |
| DATA-04 | 기기 데이터의 정량 정확도 benchmark (XRD/AFM/SEM/TEM) | P0 | IN_PROGRESS | Bath XRD/EDX, afMLevel sample subset, MetalDAM/NIST SEM, cobalt oxide TEM files 확보. 파장·표준시료, 도메인별 gold mask, 실제 parser/수치 evaluator 검증 필요 |
| DATA-05 | 교반 시뮬레이션을 PIV 실측과 비교 | P1 | ACQUIRED_LOCAL | zip hash 확인, 변수/단위 파싱, 본 CFD case geometry를 PIV geometry와 맞춘 후 작은 mesh로 검증 |
| DATA-06 | JEV action 정답라벨 및 실제 마그네틱 stir bar 유동 실측자료 확보 | P0 | IN_PROGRESS | 범용 process/synthesis 공개 데이터는 확보; JEV의 실행·요청·보류 정답과 magnetic-stir-bar PIV/교반 속도 ground truth는 여전히 없음 |
| DATA-07 | spin coating/drying 예측 benchmark | P1 | PARTIAL | PMMA qXRR 730 raw curves 확보 (DATA-15); authors' thickness outputs are fitted estimates, and process inputs needed by EBP are incomplete. Need a distinct validated dataset with complete volume/rheology/rotation/evaporation inputs and independent film-thickness measurements. |
| DATA-08 | 수열 합성 조건→상/형상/수율/실패의 실측 ground truth | P0 | PARTIAL | Bath·ZeoSyn은 도메인 제한/문헌 데이터. 동일 캠페인의 실험별 조건 및 실패 포함 실제 측정자료 필요 |
| DATA-09 | 물성·ODE·열/물질전달 시뮬레이터 검증 | P1 | IN_PROGRESS | PHREEQC USGS examples 외에 water/solvent pure-property regression 및 공개 열전달 benchmark 별도 추가 |
| DATA-10 | JEV action / ask/abstain / tool-selection gold labels | P0 | NOT_STARTED | 독립 연구자 검토, action taxonomy, 논문 단위 leakage 방지 split, uncertainty/calibration 평가 |
| DATA-11 | BO / candidate recommendation의 공개 실험 회고 검증 | P0 | PARTIAL | 기존 BBD 자료와 다수 campaign, 동일 초기 budget, paper/campaign split, random/LHS/GP 기준선 비교 |
| DATA-12 | 외부 데이터의 출처·라이선스·sha256 자동 무결성 등록 | P1 | IN_PROGRESS | download manifest script 또는 검증 명령, 라이선스 파생/재배포 한계 확인 |
| DATA-13 | Gemma explanation factuality / claim-evidence alignment | P1 | NOT_STARTED | SciFact 일반 benchmark + 재료과학 전문가 검토셋 및 model/prompt version 고정 |
| DATA-14 | 사용자 입력 → 도구 실행 → JEV → LLM 설명 → 다음 실험 통합 E2E | P0 | NOT_STARTED | 위 데이터셋별 evaluator와 연결된 고정 test set, 실데이터 API 경로와 provenance snapshot |
| DATA-15 | 공개 실시간 spin-coating qXRR 자료 취득 및 재현 가능한 구조검사 | P1 | VERIFIED (archive structure only) | Zenodo 10.5281/zenodo.14602443 archive 39,330,806 B, CC BY 4.0, pinned SHA256; `backend/scripts/validate_qxrr_archive.py` emits `backend/reports/qxrr_dataset_smoke.json`. 730 source curve arrays parsed as finite 274×4 rows, strictly increasing q (0.02149–0.25890 Å⁻¹). Column meaning is deliberately unspecified. Paper's mlreflect-fit arrays are model-derived estimates, not independent gold labels. Scientific calibration, thickness accuracy, and EBP validation remain unverified. |

## 지금 당장 가능한 다음 검증 작업

1. ZeoSyn, Bath, SciFact 원본의 압축 무결성·레코드 수·필수 필드 점검.
2. Bath XRD `.xyd`를 현재 XRD parser로 읽고 파장/2θ 메타데이터와 샘플 키를 보존할 수 있는지 확인.
3. Bath EDX spreadsheet/report 및 TPR/XPS/SAXS 등 현재 분석 도구와 맞지 않는 포맷을 목록화.
4. PHREEQC 공식 예제 regression과 앱 API 입력·결과 provenance 연결 상태를 확인.
5. PIV 데이터의 geometry/coordinate/units를 조사한 뒤에만 OpenFOAM 결과와 비교. Rushton 데이터로 magnetic bar 모델을 “검증”하지 않는다.
6. JEV, Gemma, BO의 외부 ground-truth는 아직 없다. 현재 데이터가 있다고 정확도 점수를 주장하지 말고, 다음 단계에서 별도 전문가 판정 라벨을 마련한다.

## SEM/TEM 영상 기준자료의 사용 구분

- **MetalDAM**: Zenodo의 CC BY 4.0 curated microscopy mask benchmark 중 작은 실제 금속 미세조직 set만 확보했다. 원본 zip에는 split된 train/test image-mask pair가 들어 있으며, 프로젝트는 그대로 보존한다. grain segmentation에서의 parser/마스크 평가에 쓰고 nanoparticles로 해석하지 않는다.
- **NIST Detection Limits**: mask archive와 metric archive에는 6가지 noise/contrast 조건의 시뮬레이션 SEM 이미지 및 마스크·결과 테이블이 있다. 이미지 합성 benchmark이므로 알고리즘의 noise robustness만 점검하며, 실측 결과나 프로젝트 demo seed와 섞지 않는다.
- **Cobalt oxide TEM**: 해당 공개 연구의 compact segmented-image archive만 수집했다. 논문은 전체 원본 일부에 대해 사람이 라벨한 자료를 소개하지만 archive의 모든 분할 결과를 인간 gold mask로 간주하지 않는다. 파일별 annotation provenance와 source paper protocol을 확인한 뒤 평가한다.
- **AFM afMLevel**: upstream test split의 5개 raw/reference/mask pair만 소형 도구 smoke/reference 자료로 보유한다. 실제 재료 표면 평가가 아니며 lateral scan size가 없어 particle dimension, Sq/Sa 같은 절대 물성 검증 자료로 쓰지 않는다.


## 원 출처와 라이선스 페이지

- Solution-based recipe collection: [Scientific Data paper](https://www.nature.com/articles/s41597-022-01317-2), [Figshare DOI v4](https://doi.org/10.6084/m9.figshare.16583387.v4) (CC BY 4.0).
- Multi-modal ceria characterization: [University of Bath record](https://researchdata.bath.ac.uk/1190/) (each downloaded data file states CC BY 4.0).
- ZeoSyn: [official dataset repository](https://github.com/eltonpan/zeosyn_dataset), [ACS Central Science DOI](https://doi.org/10.1021/acscentsci.3c01615) (repo MIT).
- Evidence verification: [SciFact official repository and data guide](https://github.com/allenai/scifact/blob/master/doc/data.md), [license](https://github.com/allenai/scifact/blob/master/LICENSE.md), [EMNLP DOI](https://doi.org/10.18653/v1/2020.emnlp-main.609). An empty evidence object is preserved as such and should not be silently relabeled as a project JEV action.
- Stirred-tank PIV: [HZDR RODARE record](https://rodare.hzdr.de/record/264) (CC BY 4.0).
- AFM leveling and mask subset: [afMLevel dataset](https://huggingface.co/datasets/Heath-AFM-Lab/afMLevel-data) (CC BY 4.0).
- Actual SEM microstructure segmentation: [Zenodo microscopy-mask benchmark v1.1](https://zenodo.org/records/24402746) (CC BY 4.0).
- Synthetic SEM dimensional-metrology benchmark: [NIST Detection Limits data record](https://data.nist.gov/od/id/mds2-3838), [NIST use/attribution terms](https://www.nist.gov/open/copyright-fair-use-and-licensing-statements-srd-data-software-and-technical-series-publications).
- Co₃O₄ nanoparticle TEM: [Zenodo segmented-image record](https://zenodo.org/records/14927582) (CC BY 4.0), [associated article](https://doi.org/10.1021/acsnano.4c09312).
- Spin coating reference: [polystyrene-on-glass experiment paper](https://revistas.usal.es/cinco/index.php/2255-2863/en/article/download/26038/26543/97895) (CC BY-NC-ND; only cite/use within terms, do not redistribute an extracted table here).
- PMMA in-situ qXRR during spin coating: [Zenodo raw data and scripts, DOI 10.5281/zenodo.14602443](https://zenodo.org/records/14602443) (record metadata specifies CC BY 4.0); [peer-reviewed IUCr article](https://journals.iucr.org/j/issues/2024/02/00/jo5099/); [supporting information](https://journals.iucr.org/j/issues/2024/02/00/jo5099/jo5099sup1.pdf). The fitted time-series arrays are MLReflect outputs; preserve this as inferred analysis, not direct ground truth.
- Aqueous equilibrium: [USGS PHREEQC v3](https://www.usgs.gov/software/phreeqc-version-3), [PHREEQC Example 2](https://water.usgs.gov/water-resources/software/PHREEQC/documentation/phreeqc3-html/phreeqc3-64.htm).


### RECIPER 재료과학 검색 평가 (2026-11-30)

공식 [RECIPER 저장소](https://github.com/ReaganWu/RECIPER)를 고정 commit `61b25bdf6a675c83ba8246a96971eaec02f84e3c`에서 로컬로 내려받아, 현재 `SQLiteFTSProvider`에 문단, 추출 레시피, 두 경로의 결합을 각각 색인하고 동일한 1,024개 QA의 정답 논문 ID 회수율을 비교했다. 원본은 `data/validation/downloads/` 아래에 두어 Git에서 제외하고, 집계 결과만 저장한다. 재현 명령:

```bash
PYTHONPATH=backend backend/.venv/bin/python backend/scripts/benchmark_rag_reciper.py
```

| 검색 스트림 | 색인 chunk | hit@1 / hit@5 / hit@10 | MRR | 색인 생성 | 검색 p50 / p95 |
|---|---:|---:|---:|---:|---:|
| 문단 | 12,162 | 75.88% / 90.23% / 93.36% | 0.823 | 0.509 s | 19.777 / 22.687 ms |
| 레시피 | 544 | 53.81% / 63.38% / 67.19% | 0.584 | 0.039 s | 9.094 / 9.645 ms |
| 문단 + 레시피 | 12,706 | 81.35% / 93.75% / 95.80% | 0.867 | 0.554 s | 20.429 / 23.601 ms |

통합은 문단 전용보다 hit@5 약 3.5%p, hit@10 약 2.4%p 높았으며 p50은 약 0.7ms 늘었다. 이는 해당 공개 QA에서 레시피 텍스트가 문단과 상보적인 검색 신호였다는 관측이다. 앱에 실험 레시피 자동 추출기가 연결됐거나 검색된 문단이 실제 주장을 뒷받침한다는 검증은 아니므로 운영 기본값 변경은 보류한다. RECIPER 질문은 영어이며 재료과학 전반에 관한 것으로, 정답은 supporting span이 아닌 출처 논문이다. Gemma 답변의 사실성/인용 entailment, JEV 정확도, 한국어 질의 및 실험 인과 관계를 측정하지 않았다. upstream 저장소는 MIT지만 각 원 논문의 재배포 권리는 별도로 확인해야 하며 원본 파일은 저장소에 포함하지 않는다. 원본 commit/hash, 토픽별 결과와 제한은 `backend/reports/rag_reciper_retrieval.json`에 둔다. 이후 `PaperSummary.id`와 `EvidenceChunk.id`의 숫자 충돌로 다른 문단이 결과에 섞일 수 있음을 찾아, 검색 점수를 요약이 실제로 연결한 같은 논문의 원문 chunk에만 전달하도록 고쳤다 (`RUN-041`).
