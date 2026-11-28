# Lab Process RAG — 전체 실행·데이터 연결·속도 검증

검증일: 2026-11-28
범위: 현재 `main` 커밋의 전체 회귀 검사, 공개 검증 데이터 연결, 로컬 Gemma 및 시뮬레이터 실행

## 결과 요약

| 구분 | 결과 | 판정 범위 |
|---|---|---|
| Backend 전체 | pytest 288 passed, 6 warnings, 56.49초 | 전체 자동화 테스트 통과. 경고는 Starlette/httpx deprecation과 PHREEQC SWIG 래퍼 경고 |
| Frontend production build | 통과, Vite 6.4.5 | TypeScript compile 및 production bundle 생성 성공 |
| Frontend browser E2E | Playwright 9 passed, 47.9초 | 격리된 임시 DB에서 PHREEQC 승인·실행, 단일/다목적 최적화, 판단 모델, 논문 PDF, 공정 캔버스, durable XRD workflow 확인 |
| 현재 로컬 AI | `gemma4:12b`, enabled/reachable/installed | 실제 JSON 응답 생성 및 `Claim` 스키마 검증 통과. 6.9초 warm 요청, 근거가 없어 `UNKNOWN`과 근거 공백을 반환 |
| Simulation HTTP smoke | 10/10 endpoint가 HTTP 200 | 요청·응답·실행 경로 점검. 입력 한 조합의 API smoke이지 재료계 과학 정확도 검증은 아님 |
| OpenFOAM 14 | 공식 `simpleRushtonMRF` tutorial, 20초 계산 완료, solver `End`, power trace 유한 값, power number 3.08 | VM 내 실행 확인. 작은 mesh·baffles off tutorial 실행이며 실측 PIV 적합도/연구 예측을 검증하지 않음 |
| 공개 공정 레퍼런스 | 7개 캠페인, 125행 전부 API 조회, 캠페인별 outcome summary 성공 | 데이터 로딩·출처 분리 확인. GPBO 추천 정책이 실험 성능을 개선한다는 검증은 아님 |
| 문헌 회고 baseline | Ridge 대 training-mean grouped leave-one-condition-out, 14 outcome task 실행 | literature baseline만 확인. 각 논문 내부의 작은 회고 분석이며 앱 JEV/GPBO 평가 아님 |

## 실제 발견해 고친 결함

### PHREEQC pH sweep API 오류

`POST /api/simulations/aqueous-equilibrium/sweep`가 `AqueousSweepRequest`에 없는 `pH` 필드를 `pop()`하려 해 HTTP 500을 냈다. 불필요한 필드 삭제를 제거하고, 실제 API 요청 스키마로 3개 pH 지점의 결과가 반환되는 회귀 테스트를 추가했다. 수정 후 API는 5개 지점 요청에서 200을 반환했다.

### AFM 공개 float TIFF 입력 미지원과 메모리 사용

수집한 afMLevel 기준 데이터의 원본은 32-bit float TIFF인데, 기존 AFM 경로는 CSV/TXT/DAT 격자만 허용해 실제 공개 기준 파일을 분석 API에 넣을 수 없었다. `tifffile`을 추가하고 2차원 numeric TIFF를 float 배열로 읽도록 확장했다. 분석 API 테스트는 공개 TIFF를 별도 임시 DB에 올려 계산된 결과와 원본 바이트·SHA 보존을 확인한다.

평면 제거 계산은 전체 픽셀마다 x·y·상수 회귀행렬을 만드는 방식에서 규칙 격자의 축 직교성을 쓰는 1차원 내적 방식으로 바꿨다. 512×512 실제 afMLevel 파일에서 dense 계산과 최적 계산의 `Sa/Sq/Sz` 차이는 각각 약 `4.4e-16`, `8.9e-16`, `1.4e-14`였다. 같은 CPU에서 산출부 중앙 실행시간은 dense 3.83 ms, 새 방식 0.58 ms로 약 6.58배 빨랐다. dense 회귀 설계 임시행렬은 6 MiB였고 새 방식은 축 벡터 8 KiB를 쓴다. 이 값은 AFM 계산 핵심부의 단일 샘플 비교이며 전체 앱 지연시간이나 peak RSS 측정치로 해석하지 않는다.

## 확인한 로컬 시뮬레이터

현재 프로젝트에 이미 연결된 계산기를 실제 로컬 API로 호출했다. 새 고비용 패키지는 설치하지 않았다.

| 계산 | 구현/엔진 | smoke 결과 |
|---|---|---|
| 희석액 pH 추정 | 제한된 강산·강염기 이상 희석 근사 | 200 |
| 용액 평형 / pH sweep / 적정경로 | PHREEQC 3 + `phreeqc.dat` | 각각 200; sweep 결함 수정 후 통과 |
| 마그네틱 stir-bar 지표 | bar Reynolds/Froude 등 결정론적 무차원 수 | 200; 유동장·혼합시간을 예측하지 않음 |
| 수열 물 상태 | IAPWS-IF97 순수 물 포화 상태량 | 200; 반응/성장/압력용기 안전등급 예측 아님 |
| 문헌 성장 참고 곡선 | 고정된 특정 ZnO 논문 참고값 | 200; 사용자 공정 예측 아님 |
| 스핀 코팅·건조·열 사이클 | Emslie–Bonner–Peck 1차 근사, SolVap 계열 lumped ODE, 사용자 입력 Arrhenius | 각각 200; 실제 조성·기판 계수 보정 전 추정값 |
| 교반 CFD | OpenFOAM 14 official Rushton tutorial | 20초 smoke run 완료; magnetic stir bar와 다른 형상 |

현재 확보자료로 마그네틱 stir-bar의 실제 혼합속도/유동장을 검증할 공개 PIV 데이터가 없다. 이 빈자리를 근거 없는 CFD 계수나 시뮬레이션으로 채우지 않았다. 실제 bar·용기 치수, 액체 물성, 회전수와 tracer/PIV 데이터가 확보되면 별도 모델을 연결한다. PHREEQC는 열역학 평형 범위이며 핵생성·입자 크기·형태·수율·속도를 대신 계산하지 않는다.

## 로컬 LLM 및 결정 모듈

- `/api/ai/status`에서 provider `ollama`, model `gemma4:12b`, runner reachable/installed를 확인했다.
- 실제 Gemma 요청은 근거가 없는 질문에 JSON을 반환했고 Claim 스키마를 통과했다. 결과는 `UNKNOWN`과 추가 근거 필요 항목을 담았다.
- 이 검증은 모델 서버·JSON·인용 계약의 동작 확인이지, 재료과학 설명의 사실성이나 실험 조언의 정답률을 검증하지 않는다.
- 현재 공개자료에는 프로젝트 JEV의 실행/질문/보류 행동에 대한 전문가 gold label이 없다. JEV 정확도·성능 개선을 주장할 수 없으며, 학습된 artifact의 실제 연구 추천은 별도 검증이 필요하다.
- 125행 문헌 레퍼런스의 고정 Ridge 회고 결과는 기존 `scripts/evaluate_benchmark_backtest.py`로 실행했다. 이는 앱의 GPBO 모델이나 autonomous decision loop가 아니다. 캠페인·실험 설정 수가 적은 결과는 `too_few_unique_conditions`로 낮은 품질임을 남긴다.

## 변경 파일

- `backend/app/api/simulation_routes.py`: pH sweep 500 오류 수정.
- `backend/app/services/material_analysis/service.py`: float TIFF AFM 입력 및 메모리 효율적인 평면 제거.
- `backend/requirements.txt`: float TIFF 보존용 `tifffile` 의존성 추가.
- `backend/tests/test_material_analysis.py`: 실제 5개 AFM test subset의 dtype/shape/finite 검사와 기존 수치 동등성 확인.
- `backend/tests/test_material_analysis_api.py`: 공개 AFM TIFF의 API 실행 및 원본 보존 검증.
- `backend/tests/test_simulation_integration.py`: pH sweep route 회귀 테스트.
- `frontend/e2e/b_optimization_sandbox.spec.ts`, `frontend/e2e/phase8_unified_workspace.spec.ts`, `frontend/e2e/workflow.spec.ts`: 통합된 최적화 화면의 실제 탐색 방식에 맞게 선택자를 갱신하고 전체 9개 browser E2E를 통과.

## 남은 검증 공백

1. JEV action gold label 및 독립 연구자 판정셋.
2. 재료과학 분야 Gemma 사실성·인용 정확도 평가셋.
3. AFM의 생체분자 데이터와 재료 표면 간 도메인 차이를 넘는 절대 높이·거칠기 표준시료.
4. 현미경 도구의 MetalDAM/NIST/TEM 데이터별 segmentation 지표 및 계측기 보정 검증. 마스크가 있는 모든 파일이 동일한 사람 기준 정답은 아니다.
5. Bath XRD 파일을 실제 parser/phase candidate 분석기에 넣는 검증, 표준물질/파장 메타데이터와 phase-label 평가.
6. 마그네틱 stir-bar PIV/혼합시간 자료와 해당 형상에 맞는 CFD 검증.
7. GPBO 후보 추천을 승인된 실측자료의 시간순 holdout에서 random/LHS 및 고정 baseline과 비교하는 평가. 문헌 레시피를 실제 사용자 실험으로 재분류하지 않는다.
8. 대용량 recipe/PIV 원본은 `data/validation/downloads/`에 로컬 전용이며 Git에는 포함하지 않았다. 체크섬이 기록되어도 새 checkout만으로는 원본이 자동 복원되지 않는다.

이 보고서는 소프트웨어 연결 및 계산 실행 점검을 완료한 기록이다. 위 공백을 채우기 전까지 범용 자율 실험 최적화의 과학적 정확도가 검증됐다고 해석하지 않는다.
