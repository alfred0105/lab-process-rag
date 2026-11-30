# Lab Process RAG — 2026-11-30 시스템 업그레이드 점검

점검 범위: RAG 색인 신선도·검색 순위·topic 경계, 규칙 기반 JEV의 공정 도구 선택, 수열 상태 계산의 durable workflow 연결.

## 결과 요약

### RAG 검색

- SQLite FTS5 external-content 테이블에는 새 PDF 문단을 자동 반영하는 기본 동작이 없다. 기존 코드는 최초 검색 시점에만 전체 재구축했으며, 그 뒤 같은 서버에서 추가·수정·삭제된 문단은 검색 인덱스에 동기화되지 않았다.
- EvidenceChunk와 PaperSummary에 insert/update/delete 트리거를 설치해 저장 직후 검색 인덱스를 갱신한다. 기존 데이터는 색인 또는 trigger가 처음 만들어질 때 재구축하고, 정상 재시작에서는 전체 라이브러리를 매번 다시 읽지 않는다.
- 인덱스 준비 상태를 전역 단일 Boolean에서 SQLAlchemy engine별로 분리했다. 같은 provider를 여러 임시 DB 또는 내장 앱이 공유해 잘못 건너뛰던 초기화를 막는다.
- 문장부호가 포함된 검색어를 FTS5 토큰으로 안전하게 정규화한다. FTS 오류뿐 아니라 유효한 검색어인데 결과가 0건인 경우에도 전체 query token을 사용하는 topic-scoped LIKE fallback을 제한적으로 실행한다.
- 이 fallback은 한글 복합어의 띄어쓰기 차이를 보완한다. 예: query `수열 합성`, evidence `수열합성`. summary 후보의 원문 chunk는 실제 같은 논문 ID에 연결된 것인지 확인한다.
- 요약 후보와 원문 excerpt의 BM25 원점수는 직접 비교하기 어려워 reciprocal-rank fusion으로 순위를 합친다. Summary는 계속 원문 chunk ID에 연결되고, 결과에는 페이지와 evidence ID가 유지된다.
- reciprocal-rank score는 UI에서 0.01 단위로 뭉쳐 보이지 않도록 가중 순위점수 범위로 scale한다. 확률 보정이 아니며 confidence/probability로 해석하지 않는다.
- 회귀 검증: 새 문단 즉시 검색, 수정 후 이전 용어 제거, 삭제 반영, 특수문자 query, 한국어 띄어쓰기 차이, summary-only 원문 연결, summary의 다른 논문 chunk 오연결 차단, topic 간 누출 차단.
- 두 번째 provider 인스턴스로 재시작한 경우 전체 FTS rebuild가 재실행되지 않는 점과, 그 뒤 새 문단이 trigger를 통해 검색되는 점을 SQL trace regression으로 확인했다.

### JEV 선택 baseline 및 시뮬레이션 연결

- 현재 production의 선택기는 학습된 JEV head가 아니라 `RuleBasedDecisionPolicy`다. 따라서 이번 변경은 학습 성능 개선이나 독립 JEV의 구현으로 표시하지 않는다.
- 목표 용어에 hydrothermal/autoclave/solvothermal/수열 키워드를 연결하고, 수열 도구가 요구하는 온도와 유지시간의 기록·단위를 만족할 때 후보를 고른다. 유지 시간이 빠졌을 때는 해당 누락값을 요청한다.
- IAPWS-IF97 pure-water saturation reference를 `ProcessSimulationAdapter`에 연결하고, durable workflow allowlist와 Worker에 등록했다. 명시된 수열 단계에서만 온도와 유지시간을 자동 매핑하고, 변환은 K→°C 및 min→h로 제한한다. 충전율은 optional로 맞췄다.
- 계산 결과는 SimulationRun으로 저장되며 공정 단계 ID, tool/version, source type, 한계 및 typed absolute saturation-pressure outputs를 포함한다.
- 값의 의미는 순수 물 포화압 참고다. 반응기 설계압, 실제 용액 압력, 침전/핵생성/나노로드 성장·수율을 예측하지 않는다. 압력 결과는 현재 호환되는 downstream tool이 없어 후속 성장 계산으로 연결하지 않는다.

### JEV acronym false-positive 수정

- 문자열 부분일치로 `tem`을 찾으면 `temperature`나 `system`도 TEM 요청으로 오인할 수 있었다. 이로 인해 의사결정 baseline이 일반 문장을 microscopy 작업으로 분류하고 불필요한 측정 파일을 요청할 수 있다.
- XRD, AFM, SEM, TEM 약어는 영문 단어 경계에서 검사하고, 자연어 동의어와 한글 키워드는 기존 매칭으로 유지했다.
- 회귀: hydrothermal temperature 목표의 수열 도구 선택, 일반 `measurement system`의 microscopy 오선택 방지, standalone SEM/TEM 인식. Focused registry/planner/workflow suite: **30 passed**.

### JEV 공정 단계 입력 결합 경계

- readiness가 실험 레코드 전체에서 온도와 유지시간을 각각 찾아 준비 완료로 취급하던 흐름을 수정했다. 건조/열처리 시간과 수열 온도가 서로 다른 단계에 있으면 계산 입력 쌍으로 합치지 않는다.
- 수열 단계 안의 온도는 0–350°C, 유지시간은 0–1000 h 범위의 단위가 있는 값이어야 하며, 둘이 같은 단계에서 검증될 때만 hydrothermal 도구가 READY다.
- 회귀: 수열 조건 한 단계의 완전 입력은 READY, 온도와 시간이 서로 다른 단계에 있으면 MISSING_INPUT. Focused registry/planner/workflow suite: **31 passed**.

## 변경 파일

- `backend/app/services/retrieval/provider.py`
- `backend/app/services/tool_registry.py`
- `backend/app/services/tool_adapters.py`
- `backend/app/services/workflow_planner.py`
- `backend/app/api/workflows.py`
- `backend/app/worker.py`
- `backend/tests/test_retrieval_provider.py`
- `docs/MASTER_ROADMAP.md`
- `backend/tests/test_tool_registry.py`
- `backend/tests/test_hydrothermal_workflow.py`
- `backend/scripts/benchmark_rag_scifact.py`
- `backend/reports/rag_scifact_retrieval.json`
- `backend/scripts/benchmark_jev_selector.py`
- `backend/reports/jev_selector_latency.json`
- `backend/scripts/benchmark_rag_scifact_sentence_chunks.py`
- `backend/reports/rag_scifact_sentence_chunks.json`
- `backend/scripts/benchmark_rag_scifact_chunk_overlap.py`
- `backend/reports/rag_scifact_chunk_overlap.json`
- `backend/scripts/audit_solution_recipe_dataset.py`
- `backend/reports/solution_recipe_dataset_audit.json`
- `docs/VALIDATION_DATASETS.md`
- `docs/VALIDATION_DATASETS.md`

## 확인된 검증

- RAG/JEV/Workflow focused suite: **32 passed**, 5 기존 PyMuPDF/SWIG deprecation warnings. 여기에는 한글 띄어쓰기 fallback과 summary→동일 논문 source 검증, JEV acronym 오선택 회귀가 포함된다.
- 전체 backend: **325 passed**, 5 기존 PyMuPDF/SWIG deprecation warnings (64.67 s).
- 검색 결과 제목 조회를 근거 문단별 `db.get()`에서 선택된 논문 일괄 조회로 변경. 서로 다른 논문 3편의 결과에서도 제목 SELECT가 한 번인지 쿼리 이벤트 테스트로 확인; RAG provider tests **4 passed**.
- JEV planner가 scientific state builder 및 정책 선택을 중복 수행하던 경로를 추천 응답의 state/decision 재사용으로 변경. 회귀에서 상태 빌더와 정책이 각각 1회 호출됨을 확인하고 planner/registry suite **31 passed**.
- Ollama 구조화 입력 JSON에 compact separators를 적용해 의미상 동일한 key/value를 보존하면서 공백만 제거했다. 사용자가 실제 제공한 Zn acetate dihydrate/ethanol/MEA 코팅 기록의 Gemma 4:12B single-case A/B에서 prompt token count `690→585` (**−15.2%**), parsed bindings 및 누락 입력 결과는 동일했다. 이 한 건은 모델 정확도 보존의 일반 검증이 아니다. API generation/recovery, coating mapping, RAG safety focused suite **14 passed**.
- Frontend production build: 성공, 1,767 modules, Vite chunk-size warning 없음. 프런트엔드 코드는 이번 변경에서 수정하지 않았다.
- Playwright full E2E: **14 passed** (55.9 s).
- Stored SciFact archive checksum verified; a reproducible in-memory SQLite FTS run indexed 5,183 abstracts and evaluated all 300 official dev claims. Among 188 evidence-positive claims, paper-level hit@1/5/10 was **0.691/0.883/0.926**, MRR@10 **0.774**, latest rerun median/p95 query latency **17.658/21.714 ms**, and corpus load+index **0.565 s**. No-evidence claims (112) were excluded from recall. The official test split has no gold evidence in the acquired release. This is biomedical document recall only, not materials-science or Gemma answer/citation accuracy.
- RuleBased JEV selector was run 5,000 times over source-linked literature-derived process conditions (125 rows × 40 repeats): median/p95/p99 **0.1085/0.1303/0.3340 ms** in-process on macOS arm64. This excludes DB/API/Gemma/simulation time. Process-family names were used as routing goals; no expert next-action labels exist, so action counts are not correctness or utility scores.
- Sentence-rationale diagnostic: 5,183 SciFact abstracts were grouped into 10,107 adjacent-sentence chunks capped near 1,000 characters. Among the 188 claims with annotated evidence, rationale-containing chunk hit@1/5/10 was **0.500/0.782/0.851**, MRR@10 **0.633**, median/p95 latency **19.684/24.292 ms**. This is a different granularity from full-abstract retrieval and an approximation of PDF chunking, so the scores should not be read as a direct regression or improvement; it does show that more specific evidence retrieval is a separate quality/recall tradeoff requiring evaluation.
- Five-fold chunk-overlap diagnostic: 1,109 claims / 693 evidence-positive rationales. Adding 200 trailing characters of sentence overlap moved hit@5 **0.797→0.802**, hit@10 **0.856→0.870**, and MRR **0.651→0.657**, while mean distinct papers in top 10 fell **8.481→7.835**, query median/p95 increased **20.006/23.997→20.916/25.560 ms**, and chunk rows increased **10,107→10,803**. No production ingestion change was made because overlap-deduplication is needed to preserve context diversity.
- Acquired recipe corpus audit: checksum matched; 35,675 rows, 27,031 DOI groups, all rows have formula/reaction string and DOI; all 35,675 `paragraph_string` values are exactly 105 characters and contain `<...>`; 4,875 records lack quantities, 10,753 lack solvents, 599 lack operations. This asset is structured extracted metadata, not complete source text. Truncated paragraphs must not be indexed/cited as full evidence; absent fields stay unknown.
- RECIPER materials retrieval benchmark (`RUN-040`): official pinned corpus of 343 papers / 12,162 paragraphs / 544 recipe summaries and 1,024 QA. SQLite FTS paper hit@1/5/10: paragraph `0.759/0.902/0.934`, recipe `0.538/0.634/0.672`, combined `0.813/0.938/0.958`; MRR `0.823/0.584/0.867`; combined median/p95 `20.429/23.601ms`. Combined retrieval improves the paper-level benchmark modestly over paragraphs alone, at about `0.7ms` more median latency. This does not prove the production PDF pipeline extracts recipes or that retrieved excerpts entail answers. No production retrieval change was made; source-safe recipe extraction, exact-span annotation, Korean evaluation, and Gemma answer validation remain open. Raw corpus remains ignored; report contains aggregate metrics and SHA-256 only.
- RAG provenance defect (`RUN-041`): summary table-local IDs had been fused directly into the evidence-chunk ID map. A crafted same-topic collision reproduced an unrelated paper excerpt appearing as evidence. Search now transfers each summary rank only to that summary's same-paper source chunk IDs. The regression failed before the patch and passes after; provider suite 5 passed, full backend 326 passed, and browser E2E 14 passed.
- JEV explanation-route integrity (`RUN-042`): requests previously returned `GENERATE_EXPLANATION` even when sandbox mode or missing validated evidence skipped generation. Response routing now uses `EXPLANATION_BLOCKED` in those cases and reserves `GENERATE_EXPLANATION` for the validated research evidence path; tests verify blocked sandbox/no-evidence cases and successful schema-valid fixture generation. Phase 6 contract tests 25 passed, full backend 330 passed, browser E2E 14 passed; frontend production build also passed. Invalid-provenance early rejection now returns the skipped-generation status without running decoder inference. This verifies route reporting and gates, not Qwen action accuracy or scientific validity.
- Model/backbone alignment gap (`RUN-043`): the local Assistant uses the configured Ollama Gemma model, but Phase 6 JEV source pins `Qwen/Qwen3-0.6B` and a Qwen-specific shared-transformer adapter. The current JEV is therefore not Gemma-weight-backed. Before switching, implement a Gemma decoder adapter/artifact contract and verify 24 GB MPS memory/latency plus same-split quality parity; keep this mismatch explicit meanwhile.
- Gemma runtime feasibility check: installed Transformers `5.24.1` exposes Gemma4 conditional-generation/text-model classes, but this only verifies library class availability. The local `gemma4:12b` is an Ollama `gemma4_unified` NVFP4 artifact; no Gemma Hugging Face checkpoint is cached, and neither direct Gemma weight loading nor a Gemma-backed JEV head has been run. The Qwen head/runtime remains model- and revision-pinned. Gemma 4's [Transformers model docs](https://huggingface.co/docs/transformers/model_doc/gemma4) and [12B model card](https://huggingface.co/google/gemma-4-12B-it) describe a separate multimodal architecture; sharing the existing Qwen head would not establish parity.
- JEV explanation-route status (`RUN-042`): `EXPLANATION_BLOCKED` is returned for sandbox, absent validated citations, or invalid provenance; `GENERATE_EXPLANATION` is returned only when the grounded research generation path is eligible. Invalid provenance is rejected before backbone execution. Commit `f8b1202` passed 25 Phase 6 contract tests, 330 backend tests, 14 browser E2E tests, and the frontend production build. This verifies routing and response reporting, not JEV scientific accuracy.
- Post-fix retrieval rerun: SciFact dev remained at paper hit@1/5/10 `0.691/0.883/0.926`, MRR@10 `0.774` (median/p95 `17.861/21.605 ms`); RECIPER remained at combined paper hit@1/5/10 `0.813/0.938/0.958`, MRR `0.867` (median/p95 `20.384/23.530 ms`). This confirms the provenance-collision repair did not change these benchmark rankings; it closes an ID-isolation defect. Timing variation is small and is not a demonstrated optimization. The benchmark targets document-level retrieval and does not establish exact-span support or Gemma answer accuracy.
- `.venv/bin/ruff check`는 신규 RAG retrieval provider와 신규 RAG/수열 workflow tests에서 통과. 더 넓게 수정된 legacy module 집합을 함께 검사하면 35 style/structural findings가 남아 있어 repository-wide lint clean은 주장하지 않는다.
- `git diff --check`: 통과.

## 로드맵 상태와 남은 한계

- `RAG-003`: 새 문단 insert/update/delete, topic 격리, 검색 페이지·evidence ID 유지 범위에서 `VERIFIED`.
- `RAG-005`: `IN_PROGRESS`. SciFact provides a biomedical baseline; RECIPER adds a broad materials paper-level retrieval benchmark (`RUN-040`). Combined paragraph+recipe text improves hit@5 by about 3.5 percentage points over paragraph-only, with a small latency increase. The test does not validate production recipe extraction, supporting-span retrieval, Korean/lab-specific questions, semantic reranking, or Gemma answer/citation entailment.
- A sentence-rationale chunk diagnostic is recorded as `RUN-037`; its lower hit rate is expected to be sensitive to chunk size and token overlap. No production chunking behavior changed from this diagnostic. Next RAG implementation should compare sentence-aware overlap/chunking against the exact ingestion pipeline on held-out domain data.
- `RUN-038` confirms overlap alone has a small recall gain but measurable duplication and latency cost on the current provider. Keep current ingestion until a chunk-aware dedup/diversity strategy is benchmarked on app-parity PDF and materials-domain data.
- JEV selection latency is locally negligible for this narrow in-process path (`RUN-036`); there is no basis to optimize its selector loop further before profiling full request latency. `RuleBasedDecisionPolicy` is not a learned JEV, and accuracy/abstention quality remains unmeasured without expert-reviewed action labels.
- 제목 조회 횟수는 3개 결과의 SQLite 회귀 테스트에서 3회에서 1회로 줄었음을 확인했다. 실제 대형 문헌 코퍼스의 wall-clock 개선이나 DB별 성능은 측정하지 않았으므로, 이를 전체 검색 latency 향상으로 일반화하지 않는다.
- 실제 MacBook Air M5 / 24 GB에서 Ollama `gemma4:12b`는 약 9.98 GB로 로드되고 context 4096으로 동작 중이었다. compact JSON 1회 비교에서 JSON 데이터 입력은 105 tokens 감소했고 parser 이후 선택 결과는 같았다. Ollama가 해당 요청들의 prefill duration을 0으로 보고해 일관된 prefill 시간 비교는 얻지 못했다. Gemma 정확도 유지나 전반적 tokens/s 향상은 다중 과학 질의셋 없이 검증됐다고 주장하지 않는다.
- `RAG-006`: `IN_PROGRESS` 유지. citation identity와 source type 경계는 존재하지만, 자연어 주장-근거 entailment의 정확도 평가는 미완료다.
- `P3-JEV-01`: rule baseline과 safety gate 분리는 `IN_PROGRESS`; 약어 단어경계 오선택과 단계 간 입력 결합을 수정했다. 실제 학습 JEV head는 없다. 결정론적 fixture로 검증했을 뿐 연구 목표 일반화 정확도·속도 향상은 측정하지 않았다.
- `RUN-025`: 수열 물 상태 node 연결은 `VERIFIED`; 전체 RUN-025는 계속 `IN_PROGRESS`다. 이는 연결된 coating→drying/thermal/stirring 및 hydrothermal 개별 path의 software execution 범위다. coating/stirring/aquatic chemistry/measurement를 공통 변수와 물리 의미로 연결하는 자동 multi-model DAG는 미구현이다.
- 실제 논문 코퍼스에서 검색 recall/precision, 색인 시간·메모리, 모델의 과학 판단 정확도, 실험 대비 물리 모델 오차는 외부 정답자료와 별도 benchmark가 필요하다.
- Source commits: `ab25560` (`Improve RAG indexing and hydrothermal workflow`), `abb08a0` (`Harden RAG fallback and JEV goal matching`), `cbdb85e` (`Keep hydrothermal decision inputs within one step`), `c25f904` (`Scale RAG ranking and verify index reuse`), `8159fc1` (`Batch RAG evidence paper title lookups`), `cbf9e64` (`Reuse JEV state during workflow planning`), `bc37330` (`Compact structured Gemma request payloads`), `7fab32c` (`Add reproducible SciFact RAG benchmark`), `598ced2` (`Measure JEV selector latency on literature data`), `82ab826` (`Evaluate SciFact rationale chunk retrieval`), `a3382a1` (`Benchmark RAG chunk overlap tradeoffs`), `e8f65e8` (`Audit structured synthesis recipe corpus`), `e46d3eb` (`Benchmark materials science retrieval with RECIPER`), and `8893d9d` (`Prevent cross-paper evidence from summary ID collisions`), and pending Phase 6 route-status commit.
