# Lab Process RAG — 지속 결함 감사 및 보완 기록

점검일: 2026-11-29 19:17 KST
범위: 사용자 제공 Zn acetate dihydrate/ethanol/MEA 코팅 기록을 Gemma 입력 매핑으로 연결하는 경로, 공정 작업공간 캔버스, 현재 테스트 상태.  
원칙: 실행 코드와 관측 결과만 `VERIFIED`로 기록한다. 논문 데이터·데모·시뮬레이터 실행은 실제 실험 정확도 검증으로 간주하지 않는다.

## 이번 점검에서 실제로 수정한 결함

| ID | 결함과 영향 | 수정 | 검증 |
|---|---|---|---|
| GAP-001 | Gemma가 배열 위치를 `steps.0...`로 반환하면 서버 경로 파서가 `steps[0]...`만 인식해 올바른 조건도 누락 처리했다. | 저장 레코드에서 읽기 전에 숫자 배열 인덱스만 표준 경로로 정규화한다. 값 자체는 계속 원본 레코드에서 읽는다. | 실제 Gemma 응답에 대한 일회성 레시피 실행에서 7개 조건 바인딩, 거절 0건. 단위 테스트는 dotted path 회귀 포함. |
| GAP-002 | Gemma가 누락 설명과 긴 사유를 반복 출력해 불필요한 토큰을 생성했고, 출력 한도 도달 시 부분 결과가 유효한 JSON처럼 반환될 수 있었다. | Gemma 출력은 `target/source_path` 중심의 간결한 JSON으로 제한하고, 응답 길이 한도를 입력 필드 수에 따라 384~768로 제한한다. 누락 입력과 의존성 사유는 결정론적 서버가 만든다. `done_reason=length`면 부분 매핑을 거부한다. | 비스트리밍 앱 호출 3회: 매회 677 prompt/288 output tokens, 7 bindings, 0 rejected; 요청 중앙값 8.55 s, 생성 중앙값 34.68 tokens/s. 같은 매핑 계약을 사용한 후속 streaming 3회: 673 prompt/288 output tokens, 모두 정상 JSON·7 bindings, warm TTFT 중앙값 0.122 s (0.120–0.132), 요청 중앙값 7.796 s, 생성 중앙값 36.98 tokens/s. 비스트리밍 실험의 앞선 상세 응답 681 tokens/35.59 tokens/s/20.263 s 한 번과 비교해 출력 토큰은 57.7% 적었으나 조건·표본이 달라 일반 성능 향상으로 일반화하지 않는다. |
| GAP-003 | 캔버스의 일부만 밝은 테마라 작업 패널·도구 버튼·인스펙터가 기본 다크 스타일과 섞였고, 두 단계짜리 공정에도 큰 미니맵이 표시됐다. | 패널·필터·범례·컨트롤·노드·빈 상태를 따뜻한 밝은 색으로 통일하고, 노드가 4개 미만이면 미니맵을 숨긴다. | 생산 빌드 성공. Playwright에서 패널/컨트롤 CSS 및 2노드 미니맵 숨김 확인. 375px 너비에서 캔버스·인스펙터 세로 배치와 문서 가로 넘침 없음 확인. |
| GAP-011 | 건조 모델은 비유한 고형분·NaN 시간 입력을 솔버 경계까지 넘길 수 있었고, 코팅 횟수의 소수값은 `int()` 절삭으로 조용히 다른 실험 수로 계산될 수 있었다. Arrhenius 파라미터의 NaN도 명시 거부되지 않았다. | 건조 계산 시간을 0초 초과 30일 이하로 제한하고 고형분/시간 유한성을 확인한다. 코팅 횟수는 1–30 정수만 받는다. Arrhenius 상수와 총 열처리 시간이 유한한지 검증한다. | `tests/test_magnetic_hydrothermal.py`: 12 passed. 비정상 JSON 숫자는 서비스 입력 경계에서, 30일 초과/분수 회수는 실제 API에서 검증했다. |
| GAP-012 | 시뮬레이션 작업공간의 React 컴포넌트는 8,500자 이상이 한 줄에 압축되어 공정 입력→Gemma 매핑→서버 검증→단계별 실행 경계를 리뷰하기 어려웠다. | 동작과 컴포넌트 경계를 유지한 채 일반 포맷을 적용하고, 입력 상태·저장 Run 동기화·Gemma source mapping·모델별 API 호출/단계 전달 구역에 한국어 책임 주석을 추가했다. 새 헬퍼 함수는 만들지 않았다. | Vite production build 통과(1,767 modules), Playwright 전체 11 passed (49.1 s; 375px viewport 포함). |
| GAP-013 | 2026-11-29 보안 점검에서 `pytest 8.4.2` (CVE-2025-71176)와 `Pillow 12.3.0`의 알려진 취약점이 감지됐다. 이미지 처리에는 사용자 업로드가 포함되어 있어 이전 Pillow를 유지할 이유가 없다. | `requirements.txt`에서 pytest 하한을 9.0.3, Pillow 하한을 13.0으로 올리고 Python 3.12 환경에 설치했다. | backend 전체 295 passed; Playwright 11 passed; `pip-audit -r requirements.txt`: no known vulnerabilities; `npm audit --omit=dev`: 0 vulnerabilities. |
| GAP-014 | 선택형 Qwen 런타임의 `transformers==4.57.6`은 공개 취약점 감사에서 9건으로 표시됐다. 안전 버전으로 올리면 Transformers 5에서 mask/cache API가 바뀌고 `lm-format-enforcer 0.11.3`도 제거된 tokenizer 재수출 경로를 기대해 structured generation이 깨지는 것을 실제 로컬 모델로 재현했다. | 선택형 패키지를 검증된 `torch==2.15.0`, `transformers==5.24.1`로 고정하고 Qwen 3 forward/mask/cache 호출을 v5 계약으로 수정했다. LMF의 레거시 tokenizer base re-export만 경계에서 복원해 structured generation 호환성을 유지했다. | 선택 런타임 manifest `pip-audit`: no known vulnerabilities. Qwen3-0.6B 596,049,920 parameters, MPS/FP16, 28-layer forward, KV decode, JSON-schema constrained generation을 실제로 확인. 재현 스크립트 `backend/scripts/smoke_phase6_transformer_runtime.py`; 측정 결과는 아래에 기록. 과학적 decision-head 유효성 검증과 실제 연구 추천 품질을 통과했다는 뜻은 아니다. |
| GAP-015 | 사용자 홈 캐시의 JEV decision-head artifact는 존재하고 형식도 호환되지만 `source_label=SYNTHETIC_SANDBOX`, 독립 평가 24건/레이어의 accuracy 0.333–0.542, 모든 조기 종료 레이어의 selective coverage 0이었다. API는 이를 단순 `decision_head_trained=true`로만 알려 UI가 연구 준비 상태로 오해할 수 있었다. | model/runtime status에 학습 출처와 `research_decision_ready`를 추가했다. 현재 합성 전용 head는 연구 준비 완료로 취급하지 않고, 연구판단/설명 실행 버튼을 비활성화하며 부족 이유를 한국어·영어로 보여준다. 실제 API/DB 연결 검증은 계속 가능하되 실제 사용자 연구 UI는 근거 있는 head가 준비되어야 열린다. | 합성 source label이면 readiness false, 검토된 연구 source+threshold면 true인 회귀 테스트 추가. full decision inference/evidence path는 임시 DB의 분명히 합성된 소프트웨어 fixture로만 실행했고, 악성 상충 행동 설명은 fail-closed 거부·workflow 미실행을 확인. 이 fixture는 실험 성능 근거로 쓰지 않는다. |
| GAP-016 | RAG system은 문서 내용을 untrusted text로 취급하고 모델 요청에 tool 명세를 보내지 않지만, 악의적 PDF/검색 결과를 대상으로 한 전용 테스트가 없어 그 분리와 fabricated citation 차단이 자동 검증되지 않았다. | 검색 excerpt는 크기 제한 뒤 JSON user-data 메시지에만 전달되고 system prompt에서 untrusted로 지정된다. Ollama 요청 payload에 tool/tool_choice를 보내지 않음을 회귀 검증했다. assistant API는 모델이 prompt injection에 따라 허용되지 않은 evidence ID를 인용하면 502로 거부한다. | 3개 공격 문자열이 user JSON 데이터에 남고 tool 표면이 없음을 검사, endpoint에서 실제 검색 결과에 없는 citation 거부 및 empty claims→UNKNOWN fallback: `tests/test_rag_prompt_injection.py` 5 passed. 일반 모델이 의미상 공격에 흔들리지 않는다는 증명은 아니며 model/jailbreak red-team과 semantic evidence entailment는 별도 미완료다. |
| GAP-017 | 기본 backend dependency manifest에 `alembic>=1.13,<2`가 중복 선언되어 목록 검토가 불필요하게 길었다. | 중복 행 하나를 제거했다. dependency 버전이나 설치 결과는 바꾸지 않았다. | `pip check`, `pip-audit -r requirements.txt`, full backend suite로 재확인한다. |
| GAP-018 | 실제 Gemma smoke에서 `num_predict=96`으로는 빈 `claims` JSON이 관측됐다. 앱의 일반 출력 budget은 768이지만 system prompt는 빈 claim 배열을 명시적으로 금지하지 않았다. | system prompt에 최소 한 개의 claim 및 근거가 없을 때 UNKNOWN 한 개 반환 규칙을 추가했다. API는 모델이 빈 배열을 반환해도 UNKNOWN으로 바꾸는 방어를 유지하며 이에 대한 회귀 테스트를 넣었다. | 실제 `gemma4:12b`에서 같은 프롬프트를 충분한 출력 한도 256으로 재실행: 190 output tokens, 28.05 tokens/s, JSON schema-valid 단일 UNKNOWN claim, 근거 ID 없음. 실제 과학 정확도 검증은 아니다. |
| GAP-019 | 코팅→건조→열처리 작업공간은 결과를 화면 상태에만 유지했다. 페이지 재진입 뒤 사라지고, 주제 전체 분석의 completed simulation 목록에도 포함되지 않았다. | 실제 비데모 실험 기록에 연결된 저장 endpoint를 추가했다. 화면 결과를 신뢰하지 않고 저장 경계에서 입력으로 결정론 모델을 재실행하며, 모델/조건별 결과·시뮬레이션 출처·Gemma 물성/화학 추정의 출처와 제한을 함께 `SimulationRun`에 저장한다. 입력에서 공정 단계 ID를 전달하고 실험 소속을 검증한다. 기존 주제 분석 조회 경로가 이 실행을 포함한다. | `test_coating_simulation_workflow_is_recomputed_and_saved_for_topic_analysis`가 저장 단계·실험/공정 단계 연결·교차 실험 step 거부·주제별 조회·추정치 provenance를 확인; 전체 backend `302 passed`, production build 성공, E2E `11 passed`, Ruff critical 및 diff check 통과. |
| GAP-020 | 브라우저에서 상태 API 응답 전 `null` OpenFOAM 상태를 `false`로 바꾸어 “미설치”로 보이고 PHREEQC 상태를 “연결 확인 중”으로 남겼다. 실제 API는 PHREEQC와 OpenFOAM 14, 혼합 템플릿을 정상 반환했다. 상태 조회 실패도 미설치와 구별되지 않았다. | `SimulationPanel`이 조회 중·조회 실패·엔진 미설치·엔진 준비를 분리한다. OpenFOAM 상태는 API가 응답하기 전까지 nullable로 유지하고, 설치된 템플릿과 연구 조건별 계산이 아직 연결되지 않은 사실을 분리 표시한다. 한 번 마운트된 컴포넌트가 해제되면 늦은 응답을 무시해 unmounted state 업데이트도 방지한다. | status 응답을 지연시킨 브라우저 회귀에서 대기 중 오표시 없음 및 응답 후 “OpenFOAM 14 · 혼합기 계산 템플릿 사용 가능 / 실험 조건별 계산 미연결”을 검증. production build 성공, 전체 backend 회귀는 UI 전용 수정과 무관하나 이번 final pass에서 다시 실행한다. |
| GAP-021 | 시뮬레이션 상세 입력이 첫 화면에 모두 펼쳐지고, 일부 모델에는 레시피/장비 기록에서 온 것이 아닌 90 °C 수열 조건·교반기 치수/물성·열처리 설정이 기본값으로 들어갔다. 후속 점검에서 출처가 없는 코팅 5회·즉시 승온(0)·물 용매 선택 표시도 확인했다. 저장된 실험으로부터 자동 연결되는 기능은 있었지만 사용자가 이를 선택·실행하는 구조와 큰 입력폼이 진입을 방해했다. 건조 온도·시간을 열처리 온도·시간으로 잘못 재사용할 경로도 있었다. | 저장 run 선택 시 Gemma mapping을 자동 실행하고 기존의 명시적 물성 추정·이론 조성·스핀→습윤막→건조 handoff를 유지한다. 코팅/건조/열처리/교반기 상세 조건을 기본 접힘으로 두고, Gemma mapping 후 필요한 누락값과 단계를 보여준다. 수열·교반 필드는 값·단위가 명시된 실험 기록에서만 연결하며 매핑되지 않은 기본숫자를 제거했다. 코팅 횟수·승온 속도·용매는 기록이나 사용자 입력이 없으면 빈칸이며 0 승온은 명시된 즉시 가열만 뜻한다. 열처리 조건은 열처리 관련 변수에서만 읽고, 건조 조건을 대입하지 않는다. | E2E는 네 세부 입력 그룹이 초기 접힘인 것, 코팅 횟수의 무기록 초기값이 빈칸인 것, 저장 기록이 자동으로 입력 매핑을 호출하는 것, 건조 130 °C·5 min을 어닐링 입력으로 복사하지 않고 승온 속도도 무기록이면 비워두는 것을 확인한다. 최신 production build/full E2E 수치를 아래에 기록한다. 모델 계산의 외부 정확성은 바뀌지 않았으며 근거 있는 입력 범위 밖 결과를 자동 생성하지 않는다. |
| GAP-022 | 시뮬레이션 화면은 단계 간 값 전달이 전혀 구현되지 않은 것처럼 설명했지만, backend에는 유향 DAG·직접 선행 노드 참조·단위 변환·의미/출처/검증 상태 확인을 수행하는 typed handoff가 있고, 코팅 화면에도 스핀→건조 전달이 있다. 반면 실험 공정에 맞춰 전체 시뮬레이터 묶음을 자동 선택·조립하는 기능과 폭넓은 공정 계산 도구 지원은 제한적이었다. 일부 시뮬레이션 상태 문구도 영어로 남아 있었다. | 화면 문구를 기반 엔진(typed DAG handoff), 일부 연결(코팅→건조), 제한사항(전체 공정 자동 계획·모든 모델 적용 미완료)으로 나눠 표시한다. “미구현” 대신 “부분 구현 · DAG 값 전달”로 수정한다. 상태 조회 출처, 흐름 설명 및 요약도 한국어로 렌더링한다. | production build 성공; full Playwright 12 passed. 상태 지연 테스트가 loading과 이후 OpenFOAM 14/mixer template, 한국어 흐름 설명·API 출처·현재 DAG handoff 범위를 각각 확인. full backend 306 passed, 5 existing PyMuPDF/SWIG deprecation warnings. 로컬 앱에서 렌더링된 문구를 수동 확인. 전체 공정 자동 조립은 별도 RUN-025 IN_PROGRESS이며 과학 검증으로 간주하지 않는다. |
| GAP-023 | 저장 공정에서 시뮬레이터 입력 연결 시 코팅 횟수 기본값 5, 건조 시간 기본값 3600초가 기록과 무관하게 만들어질 수 있었다. 연결 워크플로우에서는 건조 용매/시간과 열처리 승온 속도 검증이 누락되어 빈 입력으로 잘못된 물리 가정을 전달할 수 있었다. | 코팅 횟수는 사용자가 직접 입력하거나 공정 기록의 명시적 “코팅 횟수” 값으로만 채운다. 건조 시간·용매 ID·혼합 용매 비율과 열처리 승온속도(즉시 가열은 명시된 0만 허용)를 필수 조건으로 확인한다. 입력이 없으면 계산 요청을 보내지 않고 입력 필요/대기 단계로 둔다. | `apply_gemma_coating_map` 누락·명시 cycle 경계 테스트, drying/thermal API 경계 테스트, 영어 누락 입력 E2E에서 기록 없는 cycle 상태와 spin API 미호출 확인. 성공 E2E에서 기록값 매핑 → 스핀 출력 2.5 μm → 건조 요청의 `wet_thickness_um` 전달 및 저장 payload 연결 확인. 전체 backend 307 passed (5 dependency deprecations), full Playwright 13 passed (51.5s), production build 1,767 modules 성공. 이는 소프트웨어 입력 안전성 검증이며 실제 막 형성 정확도 검증은 아니다. |

## 시뮬레이터 적용 범위 재감사 — 2026-11-29 17:53 KST

- `magnetic_stirring.py`: 실제 바 회전수가 주어진 경우 팁 속도, 바 길이 Reynolds/Froude 및 기하 비율을 계산한다. 자기 결합/미끄러짐, 3D 속도장, vortex, 전단, tracer 혼합시간은 풀지 않는다. 따라서 상태는 `DIMENSIONLESS_ESTIMATE`이며 혼합 결과 예측으로 사용하지 않는다.
- `hydrothermal.py`: IAPWS-IF97의 순수 물 포화 증기압 참고값이다. 수열 반응 혼합물의 총압, 반응속도, 핵생성, 상, 형상/수율 예측이 아니다. 안전한 압력용기 선택·등급값 대용으로 쓰지 않는다.
- `spin_coating.py`: Newtonian 균일 초기막의 Emslie–Bonner–Peck 점성 유동 근사이며 용매 증발과 비이상 젖음/가장자리 유동 등을 포함하지 않는다. 5회 코팅의 두께는 단순 합산 기준이다.
- `film_postprocess.py`: 건조 모델은 항온·균일막, 이상 혼합, 유효 기체측 물질전달계수와 고정 고형분 부피를 가정한다. 열처리 모델은 설정 온도 프로그램만 그리며, 실험체 열지연·반응 변환은 재료별 Arrhenius 계수가 있을 때만 단순 1차식으로 계산한다.
- 따라서 이번 수정은 수치 입력 안전성에 대한 소프트웨어 보완이다. 모델 물리 정확도, 레시피의 실제 적용성 및 기존 GAP-005/006 데이터 대조는 계속 미검증이다.

## 사용자 제공 코팅 기록 일회성 확인

입력: zinc acetate dihydrate 0.2223 g, ethanol 20 mL, MEA 36 μL; 50 μL 도포; 500 rpm 5 s → 3000 rpm 30 s; 130 °C에서 5 min; 5회 코팅. 이 확인은 앱의 실험 DB에 새 Run이나 결과를 저장하지 않았다.

- API에 전달하는 정제된 입력 형태에서도 Gemma가 도포량, 두 스핀 속도/시간, 건조 온도/시간을 원본 저장 레코드의 경로로 연결했다(7 bindings, 거절 0). 서버가 단위를 변환해 0.05 mL, 5 s/30 s, 130 °C, 300 s로 만들었다. Gemma가 건조 시간을 생략해도 명시적으로 이름 붙은 저장 변수에서만 보완하는 결정론적 경로를 추가하고 회귀 테스트했다.
- 재료량으로 계산한 이론 화학량론 결과는 zinc 1.01276 mmol, MEA 0.59643 mmol, 이론상 ZnO 최대량 0.08242 g/전체 용액 배치다. 이 값은 실제 막 수율이나 건조 후 막 두께가 아니다.
- 연결된 용매 물성 코드는 ethanol/MEA/water 용매 행렬만으로 25 °C 스크리닝 밀도·점도를 추정하며 zinc acetate 용해·착물 효과는 제외한다. 사용자가 실제 측정한 물성이 아니므로 실행 입력에 자동 대체하지 않는다.
- 스핀 코팅 실행은 기판 길이·폭이 없어 미준비다. 건조 실행은 비휘발 부피분율, 기체-액체 물질전달계수, 건조 고체 몰부피가 없어 미준비다. 따라서 이번 사용자 조성으로 물리 시뮬레이션이 실행됐다고 주장하지 않는다.
- 이전에 기록된 사용자 조성이 실제 DB의 연구 Run으로 저장되지 않아, 현재 API의 저장 실험 선택 흐름에서 바로 찾을 수 없었다. 사용자가 실행 기록으로 저장하거나 임시 초안 입력 API/UI를 만드는 것이 후속 과제다.

## 성능·모델 선택 관련 판단

- Gemma 4 12B는 로컬 Ollama에서 출력 경로 매핑만 수행했다. `sysctl hw.memsize`는 25,769,803,776 bytes (24 GiB)를 보고했고, 최신 warm streaming 매핑 후 Ollama `/api/ps`는 `size_vram` 10,155,451,724 bytes, 4,096-token context, MLX runner를 표시했다. 이는 통합 메모리에서 모델 런타임이 보고한 순간 스냅샷이지 피크 RSS/시스템 여유 메모리가 아니다. cold-start·피크 RSS·memory pressure·온도·동시 요청 부하는 측정하지 않았다.
- 작업 특성상 응답을 간결화하고 결정론적 서버 처리를 늘리는 최적화는 의미 보존을 유지했다. 실제 결과 바인딩은 원본 경로와 서버 단위 변환으로 검증된다.
- 검증된 speculative decoding 논문은 검증·수락 절차가 target 모델의 토큰 분포를 보존할 수 있음을 제안한다. 그러나 Gemma와 임의의 Qwen 드래프트 모델 조합, 현재 Ollama 버전에서 이 기능을 지원하거나 정확성이 보존된다고 확인하지 못했다. 호환성·tokenizer·실행 엔진 검증 전 사용하지 않는다.
- Gemma 3 기술 보고서의 QAT 결과는 Gemma 4의 품질/메모리 결과로 전이하지 않는다. 로컬 Ollama structured-output 요청은 설치된 서버에서 501로 거부됐다는 기존 점검 결과가 있어 JSON Schema 출력은 활성화된 기능으로 기록하지 않는다.

## 남은 미완료 사항 — 지속 개선 목표

| ID | 상태 | 다음 검증 가능한 작업 |
|---|---|---|
| GAP-004 | IN_PROGRESS | 사용자가 제공한 레시피를 실제 연구 Run으로 저장할지, 초안 상태에서 시뮬레이션 입력에 전달할지 UI/API 흐름 결정 및 구현. 지금은 대화 입력만으로 DB를 변경하지 않았다. |
| GAP-005 | IN_PROGRESS | 코팅 모델 입력을 실측 막 두께/질량/표면 데이터와 대조하고, 기판 면적·건조 전달계수·고체상 데이터의 출처 및 단위 검증을 추가한다. 현재 물성 모델의 적용범위 검증 전 자동 실행 금지. |
| GAP-006 | IN_PROGRESS | 공개 PMMA qXRR archive 구조를 확인하는 재현 스크립트 `backend/scripts/validate_qxrr_archive.py`를 추가했다. pinned SHA-256, 내부 730 curves, 274×4 유한 배열 및 strictly increasing q를 확인하고 결과를 `backend/reports/qxrr_dataset_smoke.json`에 남긴다. 값 열의 과학적 의미를 단정하지 않는다. 이것은 구조 무결성이지 qXRR 측정 정확도나 EBP benchmark가 아니다. author-fitted thickness는 gold truth가 아니다. 수열합성·마그네틱 바 교반·코팅·건조 실제 모델 검증은 남아 있다. OpenFOAM 교반 탱크 자료는 마그네틱 교반바 유동 정확성 근거가 아니다. |
| GAP-007 | IN_PROGRESS | 재료과학 도메인 전문가가 만든 독립 조건 매핑 정답셋으로 Gemma의 source-path 정확도, 누락 재현율, 환각/잘못된 단위율을 측정한다. 한 사용자 레시피 성공은 모델 정확도 증거가 아니다. |
| GAP-008 | IN_PROGRESS | 현재 GPU/model memory snapshot과 warm streaming TTFT·생성속도·요청시간을 수집했다. cold-start, 프로세스 peak RSS와 시스템 memory pressure, 동시 요청 효과, 장시간 반복/열 상태는 아직 측정하지 않았다. |
| GAP-009 | IN_PROGRESS | 좁은 화면은 375px에서 작업공간 캔버스·인스펙터의 세로 배치 및 가로 넘침 없음까지 확인했다. 나머지 페이지의 한글 네이티브 용어, 접근성 대비, 좁은 화면, 장시간 기록 입력 복구를 페이지별로 점검한다. |
| GAP-010 | IN_PROGRESS | Phase 9의 기존 `RUN-005` 및 `VALIDATION_DATASETS.md` 미완료 항목을 유지하고, 실제 논문/장비 데이터와 사용자 실험 결과로 폐루프 평가한다. 소프트웨어 테스트 통과는 과학적 타당성을 증명하지 않는다. |

## 연구 근거

- Leviathan et al., “Fast Inference from Transformers via Speculative Decoding,” ICML 2023. 검증된 수락/재표본화 방식에 한해 target 분포와 동등한 출력을 유지하는 speculative decoding 원리: [PMLR 논문](https://proceedings.mlr.press/v202/leviathan23a).
- Google DeepMind, “Gemma 3 Technical Report.” 보고서가 다루는 계열은 Gemma 3이므로 Gemma 4 벤치마크의 대체 근거가 아니다: [공식 PDF](https://storage.googleapis.com/deepmind-media/gemma/Gemma3Report.pdf).
- Ollama Structured Outputs 문서는 런타임이 지원하는 JSON Schema 전달 형식을 설명한다. 이 저장소의 설치 서버에서 실제 성공 여부는 별도로 확인해야 한다: [Ollama 설명](https://ollama.com/blog/structured-outputs).
- Pillow 13.0.0 release notes document the security fixes and API changes: [official release notes](https://pillow.readthedocs.io/en/stable/releasenotes/13.0.0.html).
- pytest CVE-2025-71176 affected versions and fix: [GitHub Advisory GHSA-6w46-j5rx-g56g](https://github.com/advisories/GHSA-6w46-j5rx-g56g), [pytest 9.0.3 release](https://github.com/pytest-dev/pytest/releases/tag/9.0.3).
- Transformers `Trainer` RNG state vulnerability requires both a susceptible Transformers version and PyTorch <2.6: [PyPA advisory PYSEC-2026-2288](https://github.com/pypa/advisory-database/blob/main/vulns/transformers/PYSEC-2026-2288.yaml). Selected optional runtime uses a newer Torch version and a fixed Transformers line; official [Transformers v5.24.1 release](https://github.com/huggingface/transformers/releases/tag/v5.24.1).

## 재현 명령과 현재 점검 결과

```bash
cd backend && source .venv/bin/activate && pytest -q
cd ../frontend && npm run build
npm run test:e2e
```

- 신규 코팅 입력 경계 테스트 추가: array-path 정규화, 단위/스핀 단계 보존, 잘림 응답 거부.
- 백엔드 전체: 최신 후속 수정 검증 `307 passed`, 5 dependency deprecation warnings (최신 실행 결과는 아래 항목).
- 프런트엔드 production build: 성공, 1,767 modules; Vite chunk-size warning 없음.
- 전체 Playwright E2E: 11 passed (51.3 s), 영어 시뮬레이션 누락 입력 및 375px 작업공간 경로 포함.
- 로컬 `http://localhost:8000/` 실제 브라우저 새로고침 후 2단 공정 캔버스에서 미니맵 숨김 및 단계/컨트롤 잔존 확인.
- 현재 streaming 성능 표본 3회: warm TTFT 중앙값 0.122 s (0.120–0.132), 요청 중앙값 7.796 s, 36.98 output tokens/s 중앙값; 세 응답 모두 JSON 파싱 및 7개 source binding 통과. 저장 연구 Run을 만들지 않고 임시 입력만 사용했다.
- 시뮬레이션 경계값 targeted suite: 12 passed. 변경 파일의 치명 오류 정적 검사(`ruff --select E9,F63,F7,F82`) 통과.
- 프런트엔드 빌드 재실행 성공(1,767 modules; Vite chunk-size 경고 없음). Gemma 사전입력 API 변경 이후 Playwright E2E도 재실행해 11 passed (50.0 s); 375px 작업공간 및 시뮬레이션 누락 입력 경로 포함.
- `MagneticHydrothermalLab.tsx`는 압축된 한 줄 코드를 책임별 일반 포맷으로 풀고 데이터 흐름 주석을 추가했다. 변경 후 production build와 Playwright 11/11 재실행 통과; 추가 헬퍼는 도입하지 않았다.
- Dependency security: installed pytest 9.2.0 and Pillow 13.0.0 on Python 3.12. Full backend `295 passed` (59.65 s); Playwright `11 passed` (50.7 s); `pip-audit` reports no known backend vulnerabilities, and `npm audit --omit=dev` reports zero production dependency vulnerabilities. The six pre-existing test/dependency deprecation warnings remain.
- Optional model runtime security/integration: `pip-audit -r requirements-phase6.txt` reports no known vulnerabilities. With the cached Qwen3-0.6B checkpoint on MPS/FP16, the reusable smoke loaded 596,049,920 parameters/28 layers in 5,522.82 ms, completed full-depth forward, then produced 32 tokens in three repetitions at 44.87/37.29/31.00 effective token/s including prefill (median 37.29). Peak process RSS was 2,315,878,400 B; decode KV cache was 23,281,664 B. Schema-constrained output produced 71 tokens in 2,694.91 ms with 27,754,496 B KV. This is a small fixed-prompt runtime profile, not a model-quality or before/after speed claim.
- Full Phase 6 API integration with pinned Transformers 5.24.1 passed in an isolated temporary SQLite DB: decision + request-review accepted structured output with only the exact fixture citation, missing evidence skipped generation, contradictory action in prompt-injected evidence was rejected and yielded the same safe decision as baseline, and no workflow ran. Cached/uncached generation returned identical 82-token sequences; one run measured 2,303 ms with cache vs 13,434 ms without cache. This is a five-case synthetic software integration test, not a scientific accuracy or stable performance benchmark. The compatible local decision-head artifact is labeled `SYNTHETIC_SANDBOX`; its evaluation rows show 0.333–0.542 accuracy and zero selective coverage at four exit layers, so it is now explicitly blocked from research UI use.
- Latest post-change suites: backend `306 passed, 5 warnings` (55.27 s); Playwright `11 passed` (53.6 s); frontend production build successful (1,767 modules); critical Ruff checks and `git diff --check` pass. Warnings are existing PyMuPDF/SWIG deprecations; no application failure was reported.
- Latest follow-up for GAP-023: backend `307 passed, 5 dependency deprecation warnings` (67.01 s); full Playwright `13 passed` (51.5 s); `npm run build` successful (1,767 modules). Workflow UI regressions confirm both the missing-cycle no-request path and the saved-record → spin wet-film → drying input → persisted simulation path. These verify software wiring only, not physical model accuracy. The build produced no Vite chunk-size warning.
- Final dependency checks after manifest cleanup: required and optional `pip-audit` both report no known vulnerabilities; `pip check` reports no broken requirements; frontend production `npm audit --omit=dev` reports 0 vulnerabilities. One attempted npm audit from the backend directory had no package lock and returned ENOLOCK; rerunning in the frontend directory succeeded with 0 findings.
- Literature prompt-injection checks: `backend/tests/test_rag_prompt_injection.py` `5 passed`; checks cover tool-free Ollama payloads, server rejection of fabricated evidence IDs, and empty-claims fallback. This does not establish that a language model is immune to all instruction attacks.
- Local Gemma runtime smoke (no database write): `gemma4:12b`, prompt 460 tokens, 190 output tokens, `done_reason=stop`, schema-valid single `UNKNOWN` claim with no evidence IDs; eval throughput 28.05 token/s and request wall 6,803.8 ms. A prior 96-output-token attempt returned `claims: []`, which motivated the instruction and defensive API fallback; app default output budget is 768. One no-evidence question tests runtime/format only, not scientific accuracy.
- Simulation status UI regression: `frontend/e2e/phase8_unified_workspace.spec.ts` delays `/api/simulations/status` and verifies the pending state is not rendered as “not installed”; after response, installed PHREEQC/OpenFOAM 14 and the mixer template are reflected while per-experiment CFD remains explicitly unconnected. Targeted Playwright: 1 passed. Local endpoint returned HTTP 200 with `phreeqc_installed=true`, `openfoam_installed=true`, version 14, and `openfoam_template_available=true`.
- Typed-DAG status audit: `POST /api/workflows` validates acyclic dependencies and direct typed references; the worker requires finite numeric output, matching meaning, compatible units, approved review state, validation status, and source lineage before resolving a `$ref`. Existing real tool allowlist is data quality, XRD, AFM, SEM/TEM image analysis, PHREEQC equilibrium and pH sweep; it does not include all process models. The simulation page now describes this as partial infrastructure and says automatic process-specific simulator selection/assembly is still limited. This is a software boundary correction, not proof of a scientifically validated cross-model chain.
- Latest simulator input/UI verification (2026-11-29 19:21 KST): full backend `306 passed, 5 warnings`; `npm run build` passed (1,767 modules, no Vite chunk-size warning); full `npm run test:e2e` passed (12/12). E2E asserts unrecorded coating cycles and anneal/ramp conditions stay blank; local browser inspection confirms the DAG explanation, source state, and OpenFOAM 14 mixer-template state render in Korean. UI tests do not prove a full process DAG is auto-generated or physical-model predictions are experimentally accurate.
