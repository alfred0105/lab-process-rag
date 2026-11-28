# 전체 시스템 점검 — 2026-11-28

## 확인 범위와 판정

현재 `main` 브랜치, `docs/MASTER_ROADMAP.md`, Phase 9 backlog, Phase 8 UX 기록, 로컬 코드와 프런트엔드 production build를 확인했다. 기존 미커밋 backend 변경 5개는 유지했다. 이번 문서는 로컬 점검이며, 모든 Phase 9 요구사항이 완료됐다는 판정은 아니다.

## 이미 연결된 핵심

- 연구 주제 → 재사용 공정/버전 → 날짜가 구분된 실험 실행 및 결과 기록 흐름이 존재한다.
- 측정 파일, 장비별 분석, 분석 승인 이력, PDF/근거 색인, AI 설명, 계산·시뮬레이션, GP/BO, 결정 헤드와 캠페인 기능이 각각 코드와 API에 있다.
- SQLite 마이그레이션, durable workflow, source provenance, 근거 없는 주장의 거부/분류가 구현되어 있다.
- 통합 작업공간은 공정·실행·측정 분석을 현재 주제/실험 맥락으로 연결한다.

## 주요 미완료·제한

아래는 현재 master roadmap 및 P9 backlog에 남은 일이다. 이번 UI 정리만으로 완료 처리하지 않는다.

| 영역 | 현재 상태 | 실제 남은 작업 |
|---|---|---|
| 과학적 JEV 결정 유효성 | 외부 검증 대기 | 검토된 실제 연구 라벨, 독립 holdout, calibration/abstention, 사람 검토 필요 |
| Qwen/로컬 생성 응답 | 코드 단위 재시도 구현, 실제 모델 검증 대기 | Qwen 3.5 4B UI 요청에서 502가 재현됨. JSON mode는 현재 Ollama runner에서 501. 이제 출력 토큰 하한 512, 구조 오류 시 같은 근거로 1회 재생성, 계속 실패하면 명시적인 오류를 반환한다. 실 Qwen 호출의 형식 안정성·지연은 아직 미검증 |
| 도구 자동 실행 DAG | 부분 연결 | 모든 도구 공통 validate→prepare→execute→verify→persist 계약, 중간 실패 복구/취소, 전체 typed handoff 필요 |
| 시뮬레이션 타당도 | 계산 엔진 일부 연결 | PHREEQC/OpenFOAM/혼합·코팅 모델별 참조값과 실제 실험 대조 필요. 설치·템플릿 존재는 과학적 검증이 아님 |
| 장비 데이터 분석 | 제한된 preview/adapter | XRD profile·상 후보 ground truth, AFM 표준 데이터, SEM/TEM 전문가 label 및 uncertainty 필요 |
| 데이터·운영 보안 | 로컬 단일 사용자 중심; SQLite 백업을 임시 복원 검증 | 다중 사용자 인증/권한/주제 격리, 업로드 파일과 DB 일관 복구, 중단·손상 복구 drill 필요 |
| 성능·접근성 | 부분 측정/기본 반응형 | 실제 대용량·느린 요청 프로파일, 키보드/스크린리더/대비, 사용자 task 평가 필요 |
| 코드 구조 | 도메인별 분리 진행 | 일부 큰 API/service와 유사한 관리 화면이 남음. 무조건 더 쪼개지 말고 책임·호출·실패 경계를 기준으로 점진 정리 |

## 이번 후속 점검에서 수정한 결함

| ID | 발견 내용 | 수정 | 검증 |
|---|---|---|---|
| AUDIT-UPDATE-001 | `PUT /experiments/{id}`가 현재 실행을 삭제하고 새 ID로 재생성해 step log·부분 실험·첨부 등 종속 자료를 제거할 수 있었다. | 실행을 삭제하지 않고 이름/목표/날짜/상태 등 메타데이터만 제자리 수정한다. topic·method version·demo provenance 변경은 거부하고, 공정·결과 배열의 교체/초기화 요청도 409로 거부한다. 생략된 필드는 원래 값을 유지한다. | `backend/tests/test_experiment_update_preservation.py`: 실행·step·log·부분 실험 ID와 값 유지, 메타데이터 수정, 하위 배열 교체 거부 확인. 실험 결과 화면에 메타데이터 편집 UI를 연결해 같은 보호 API를 사용한다(프런트엔드 production build와 보존 회귀 테스트 재검증). 세부 기록 자체의 correction API/UI 및 수정 감사이력은 여전히 미구현이다. |
| AUDIT-TOOLS-001 | `/api/analysis/tools`가 앱 존재만 확인하고 Gwyddion `2.71`, ilastik `1.4.2`를 고정값으로 반환해 설치된 실제 버전처럼 보이게 했다. | GSAS-II/ilastik 앱은 `Info.plist`에서, Gwyddion은 실행 파일 `--version` 출력에서 버전을 읽는다. 버전을 확인할 수 없으면 `null`로 남기며 설치 여부와 버전 확인 여부를 분리한다. | `backend/tests/test_analysis_tool_versions.py`의 임시 앱·모의 실행 파일 회귀 테스트 통과. 전체 백엔드 테스트 및 frontend build 결과는 아래 참조. |
| AUDIT-TIME-001 | 애플리케이션과 SQLAlchemy 모델 기본값, workflow fixture가 deprecated `datetime.utcnow()`를 사용해 전체 테스트에서 반복 경고를 냈다. | `app.db.time.utc_now_naive()`를 공통으로 사용한다. 기존 SQLite `DateTime` 열에 맞춰 UTC instant를 만든 뒤 timezone 표시만 제거하여 데이터 저장 형식과 비교 규칙을 유지한다. | 전체 pytest 경고가 직전 실행의 422개에서 6개로 감소했다. 새 회귀 테스트가 반환값의 naive UTC 성질을 검증한다. |
| AUDIT-BACKUP-001 | 마이그레이션 전 백업 구현이 있지만, 임시 DB 파일을 복원하여 행과 무결성을 확인하는 자동 복구 drill이 없었다. | 시작 시 schema mismatch에서 사용하는 SQLite online backup 경로를 임시 DB 대상으로 실행하는 회귀 테스트를 추가했다. 복사 복구본의 integrity, FK, 저장 행을 검사한다. | `backend/tests/test_backup_restore.py` 통과; 실제 운영 DB와 파일은 사용하지 않음. 업로드 파일과 DB의 동시 복구는 여전히 미검증이다. |
| AUDIT-DB-001 | 현재 SQLite 데이터베이스의 선언된 참조 무결성과 파일 무결성이 최신 점검 결과로 기록되지 않았다. | 사용자 DB에 쓰지 않는 `mode=ro` 연결로 `PRAGMA integrity_check`와 `PRAGMA foreign_key_check`를 실행했다. | 현재 local DB: `integrity_check=ok`, FK 위반 0건. 애플리케이션 JSON 참조, 중복 업무 키, conversion-failure catalog는 별도 검토가 필요하다. |
| AUDIT-ARCH-001 | 주제·방법·실험 CRUD 라우트와 측정 분석/도구 API가 3,992줄의 단일 `routes.py`에 함께 있어 변경 책임과 테스트 위치를 찾기 어렵다. | 실험 도메인 28개 route를 `experiment_routes.py`, 측정·분석·관측 12개를 `analysis_routes.py`, 도구 준비·추천·실행 4개를 `tool_routes.py`, Gemma 질의·이력·시뮬레이션 입력 설명 4개를 `assistant_routes.py`로 이동했다. 실험 기록의 텍스트 표현은 `experiment_serialization.py`에 한 번만 두어 통합 분석과 Gemma가 공유한다. API URL/method, file provenance, serializer와 실행 approval/allowlist/cache validation 흐름을 유지한다. | 전체 Backend `285 passed` (6 dependency warnings); OpenAPI 141 paths와 분리된 Gemma 경로 계약 확인; Ruff F401/F821 및 frontend production build 통과. `routes.py` 715줄, `assistant_routes.py` 727줄, `analysis_routes.py` 1,026줄, `tool_routes.py` 612줄이다. integrated analysis/decision/workflow service 경계와 공통 service-contract 정리는 남아 있다. |

## 이번에 반영한 제품 정리

- 고채도 네온/남색 중심 workstation 위에 별도 따뜻한 뉴트럴 테마를 얹었다. 작업 흐름과 계산/API 동작은 변경하지 않았다.
- 메뉴에서 캠페인·결정 검토를 별도 목적지로 분리하지 않고 최적화 작업 화면의 상세 영역으로 이동했다.
- 문헌 benchmark 데이터는 별도 주 메뉴 대신 논문·근거 화면 흐름에 둔다.
- 대시보드에서 실험 기록 외에 측정 분석과 시뮬레이션으로 바로 이동할 수 있도록 빠른 진입점을 추가했다.
- UI 참고 근거: [SciNote 실험 관리 가이드](https://knowledgebase.scinote.net/en/knowledge/how-to-create-and-manage-experiment)는 프로젝트 안의 실험, 날짜·상태·진행 표시, 검색·필터 기능을 설명한다. [SciNote 실험 표 보기 안내](https://www.scinote.net/release-notes/2023-release-notes/)는 작업을 표로 보고 정렬·필터·열 설정을 하는 선택지를 설명한다. [LabArchives 대시보드 가이드](https://help.labarchives.com/hc/en-us/articles/11754098414100-Notebook-Dashboard)는 요약과 최근 수정 기록을 함께 보여준다. 이를 참고해 주제→방법/실행 계층, 날짜·상태, 요약과 최근 기록의 빠른 진입을 사용했다. 이는 제품 기능을 참고한 정보 구조 근거이며, 사용성 향상을 실험으로 입증했다는 뜻은 아니다. 따뜻한 색상은 사용자의 명시적 선호를 반영했다.

## 검증

- Backend 전체: `285 passed, 6 warnings` (2026-11-28, Python 3.12 가상환경; backup/restore, 실험 편집 보존, 분석/도구/Gemma 라우터 분리 회귀 포함). 라우트 모듈 분리 후 전체 테스트도 통과했다. 경고는 남은 SWIG 및 Starlette/httpx 의존성 deprecation이다.
- Frontend production build: 성공 (Vite 6.4.5, 1767 modules; 이번 빌드에서 별도 chunk-size 경고 없음).
- Qwen 3.5 4B UI 응답: 이전 격리 테스트에서 502 `invalid response shape`를 재현했다. mock 기반 복구 회귀 테스트 3개는 통과했지만, 실제 Qwen 호출은 하지 않아 실제 모델 동작의 수정 여부는 미검증이다.
- 이번 후속 수정의 도구 버전 회귀 테스트: `1 passed`.
- 실제 Qwen 호출, PHREEQC/OpenFOAM solver의 과학적 참조값 대조, 변경 후 브라우저 시각 확인은 하지 않았다. 시뮬레이터 설치·계산기 테스트와 과학적 타당성 검증은 구분한다.

## 코드 작성 규칙

프로젝트의 [`AGENTS.md`](../AGENTS.md)를 따른다. 주요 구간은 한국어 주석으로 목적과 데이터 흐름을 설명하고, 실제 반복이나 책임 분리가 없으면 일회성 helper를 만들지 않는다. 예외는 해당 동작의 복구 경계 가까이 둔다.


## API 책임 분리 후속 — 2026-11-28

- Gemma 질의, 대화 이력, 시뮬레이션 입력 설명과 AI 상태 확인을 `assistant_routes.py`에 모았다. 네 API의 URL과 method는 기존과 같고 OpenAPI 전체 경로 수 141개를 유지한다.
- 공정 기록 plain-text formatter는 실험 응답 serializer와 같은 모듈에 단일 구현으로 유지해 Gemma와 통합 분석이 공유한다. 별도 범용 helper 계층은 새로 만들지 않았다.
- API 분리 자체는 모델 품질 검증이 아니다. 실제 로컬 모델 서버를 구동한 응답·지연 평가는 별도 미검증이며 `MASTER_ROADMAP.md`에 남겼다.
