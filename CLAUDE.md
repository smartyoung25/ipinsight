# IPInsight — 글로벌 기술사업화 Agent OS

> **세션 시작 시 이 파일 → `NEXT.md` 순서로 읽는다.** `DECISIONS.md`는 설계 이유를 확인할 때만.
> 최종 점검: 2026-12-05 (마지막 커밋 `f7b88fd`, 2026-06-21)

---

## 0. 이 저장소가 무엇이고, 무엇이 아닌지

- **이것은**: 특허 1건을 입력하면 ① 구조 해부(PCML) ② 신규성·권리성(SCR) ③ TRL ④ 시장성 ⑤ 고객검증 ⑥ BM ⑦ 가치평가 ⑧ PoC ⑨ MRL/ARL ⑩ 거래구조 ⑪ 성과관리(G0~G10)를 돌리고 **R1~R9 보고서**를 생성하는 **Python 엔진 + Streamlit 데스크톱 UI**입니다.
- **이것은 아님**: 운영 중인 **`ipinsight.kr` 웹사이트의 소스가 아닙니다.** 배포본은 Next.js 14.0.21 + Firebase(Auth/Firestore/Storage)를 Firebase App Hosting에 올린 별도 코드베이스이며, 이 저장소에는 JS/TS/React 파일이 하나도 없습니다. **사이트 화면 문제(`/company` 더미, R1~R7 상세보기, `/ai` 404, 개인정보처리방침 등)는 여기서 고칠 수 없습니다.** → `audit/ipinsight_저장소_코드점검_20261205.md`(워크스페이스) 참조.
- 마지막 개발 라운드: 2026-06-13~21 (50커밋, 9일). 그 뒤 정지 상태이며, 재개 시 `NEXT.md`의 "다음 3개 작업"이 출발점입니다.

## 1. 절대 제약

- **PitchBook($1,000+), IBISWorld($1,000+)** — 통합 금지. (영구)
- **이 저장소는 PUBLIC**입니다. 자격증명·실고객 데이터·개인정보를 커밋하지 마세요. `api/data/`에 기본 관리자 계정과 데모 DB가 이미 커밋돼 있으므로(기존 부채), 새 파일은 `.gitignore` 먼저 확인.
- 원격에 쓰기(push·PR·이슈)는 **사용자 승인 없이 금지**. 로컬 클론에서 작업·검증까지만.
- `release_status` 값은 `releasable | internal_only | blocked` **3개만**. `partial` 금지.
- 에이전트 메서드 이름은 `.assess(input_data: dict)`. `.run()` 아님. `CodeLinkerPipeline.run()`은 예외(클래스·메서드명 고정).

## 2. 기술 스택 (실측)

| 항목 | 값 |
|---|---|
| 언어 | Python 3.11~3.12 (개발 당시 3.11 Windows, 2026-12-05 검증은 3.12 Linux) |
| API | FastAPI 0.115.0 + uvicorn 0.30.0, Pydantic 2.8.0 (엔드포인트 **65개** in `api/main.py` + 라우터 15개) |
| UI | Streamlit ≥1.35 + Plotly ≥5.22 (`frontend/app.py` 단일 파일 4,718줄, 다크 테마) |
| 인증 | JWT(python-jose) + API Key + **Firebase ID 토큰**(firebase-admin, 선택), passlib 1.7.4 + **bcrypt==4.0.1 핀**, SHA-256 폴백. 키 미설정 시 자동 admin 통과 없음 — `AUTH_DEV_MODE=1`/`AUTH_DISABLED=1` 명시 필요 (D12 보강) |
| DB | SQLite — `api/data/reports.db`(보고서·파이프라인 이력, **추적됨**), `data/kpi_store.db`·`data/payments.db`(gitignore) |
| 지식 | `knowledge/*.json` 정적 9종 (벡터DB 미사용 — `DECISIONS.md` D-2026-06-05) |
| LLM | Groq(`GROQ_API_KEY`) 우선 → Anthropic(`ANTHROPIC_API_KEY`) → 규칙 폴백. 모델명 하드코딩 위치 4곳(`agents/base_agent.py`, `api/main.py`, `api/routers/reports.py`, `api/services/report_pipeline.py`) |
| 외부 데이터 | EPO OPS, KIPRIS, Google Patents, openFDA, NTIS, WorldBank, OpenAlex, ClinicalTrials, ClimateTRACE (`pipeline/connectors/`) |
| 테스트 | pytest 19파일 / **309개 통과** (2026-12-05, Linux, LLM 키 없음, 27초) — 기존 239 + 5단계 파이프라인 70 |
| CI | **없음** |

## 3. 디렉토리

```
agents/            G0~G10 에이전트 35개 + pcml_agent.py(PCML 6계층, 1,193줄) + screening_agent.py(SCR)
  g0_*  기술발굴/IDF/수요조사        g5_*  BM·단위경제성·로드맵·SMK
  g1_*  IP 구조화·포트폴리오·권리성   g6_*  가치평가(DCF·로열티·Monte Carlo)·IR
  g2_*  TRL·특허성·자금조달          g7_*  PoC
  g3_*  시장성·생태계 파트너          g8_*  MRL·ARL·규제
  g4_*  고객검증(JTBD·LoI)·팀역량     g9_*  거래구조(7유형·Venture Client)
  g10_* 성과·포트폴리오·경쟁·글로벌   base_agent.py  LLM 폴백·게이트·지식로더
api/
  main.py              FastAPI 앱, 65 엔드포인트, CORS, 미들웨어 등록
  auth.py              JWT·API Key·bcrypt/SHA-256, dev 모드 통과
  middleware.py        요청 로깅·메트릭·POST 인증 게이트
  schemas.py           Pydantic 스키마
  report_deps.py       R1~R9 정의 + 의존 그래프 (가장 완전한 "정본" — §6 참조)
  report_builder.py    파이프라인 결과 → 리포트 문서
  routers/reports.py   R1~R9 생성·가용성·이력
  routers/payments.py  토스 결제 (FREE/LITE 10만/FULL 30만)
  services/            report_pipeline.py(LLM·SQLite·추천), file_parser.py(PDF/HWP/HWPX/DOCX/TXT), alerter.py
  data/                users.json, reports.db  ← PUBLIC 저장소에 커밋된 부채(§7)
pipeline/            phase_gate_pipeline.py(Stage Gate 오케스트레이터), code_linker.py, rag_retriever.py,
                     query_router.py(TTL 캐시), funding_matcher.py, roadmap_builder.py, connectors/ 8종
                     tech_record.py(TechRecord+SQLite), commercialization_pipeline.py(5단계 오케스트레이터),
                     five_step_report.py(MD/PDF), partner_network.py, market_sources.py(공개 출처)
frontend/app.py      Streamlit 단일 파일. 페이지 분기: home → g0~g10 → reports → admin
knowledge/           trl/mrl/arl framework, royalty_benchmarks, regulatory_paths, country_programs, global_markets …
                     value_chain_templates.json(6단 템플릿), partner_network.json(실제 발주처·협력처),
                     market_sources.json(공개 출처), report_sources.json(R1~R9·가격 정본)
tests/               conftest(TestClient·토큰), api/auth/report/agents/connectors/e2e/live …
docs/                ARCHITECTURE, LAYER_ARCHITECTURE, PROCESS_BENCHMARK, TRANSITION_PACKAGE, **FIVE_STEP_PIPELINE(신규 설계안)**
deploy/, scripts/    poc_checklist.py, scheduled_refresh.py, daily_check.ps1
```

## 4. 실행 (복붙)

**Linux / macOS (2026-12-05 검증)**
```bash
python3 -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt          # sentence-transformers·streamlit 포함이라 첫 설치는 오래 걸림
python -m uvicorn api.main:app --port 8100 --reload
python -m streamlit run frontend/app.py --server.port 8503
python -m pytest tests -q                # 저장소 루트에서 실행
```

**Windows (원래 개발 환경)**
```powershell
cd C:\IPinsight
$env:PYTHONIOENCODING="utf-8"
python -m uvicorn api.main:app --port 8100 --reload
python -m pytest tests/ -q
```
- `python run.py`도 동일(포트 8100). `smart_farm` 경로 충돌 제거 로직이 `run.py`에 있으니 Windows에서는 `run.py` 권장.
- `.env`는 `.env.example`을 복사해 채웁니다. **`.env.example`에 빠진 키가 있습니다**: `GROQ_API_KEY`, `JWT_SECRET_KEY`, `ADMIN_API_KEY`, `TOSS_SECRET_KEY`, `ALLOWED_ORIGINS`, `SLACK_WEBHOOK_URL` — 필요 시 추가.
- 키가 하나도 없으면: LLM은 규칙 폴백, 결제는 503. **인증은 2026-12-05부터 자동 통과하지 않습니다** — 로컬은 `AUTH_DEV_MODE=1`을 `.env`에 넣으세요(운영 금지). 그 외에는 `JWT_SECRET_KEY`·`ADMIN_API_KEY`·`FIREBASE_PROJECT_ID` 중 하나를 설정.
- 5단계 파이프라인 저장소: `data/pipeline.db`(gitignore). `PIPELINE_DB_PATH`로 경로 변경. API는 `/v1/pipeline/*` 6종.
- Firebase 연동: `FIREBASE_PROJECT_ID` + `GOOGLE_APPLICATION_CREDENTIALS`(서비스 계정) 또는 `FIREBASE_CREDENTIALS_JSON`. Firestore 캐시는 `FIRESTORE_CACHE_ENABLED=1`일 때만 동작(SQLite가 정본).

## 5. 핵심 프로세스 (G0~G10) · 보고서(R1~R9)

| 단계 | 에이전트 | 산출물 | | 보고서 | tier | 선행 |
|---|---|---|---|---|---|---|
| G0 | TechScout/IDF/수요조사 | 후보 등록카드 | | R1 투자·인수 심사 | 1 | — |
| G1 | IPStructurer + PCML + SCR | IP 분석서, FTO, 구조 JSON | | R2 권리행사·분쟁 | 1 | — |
| G2 | TRLAssessor/Patentability | TRL 평가표 | | R3 사업화·R&D | 1 | — |
| G3 | MarketScanner (+EcosystemMatcher) | 시장성·TAM/SAM/SOM | | R4 포트폴리오·제출 | 1 | — |
| G4 | CustomerValidator | JTBD·인터뷰·LoI 초안 | | R5 가치평가 | 2 | — |
| G5 | BMDesigner/UnitEconomics/SMK | BM 캔버스·로드맵 | | R6 IR 브리프 | 2 | R5 |
| G6 | ValuationEngine | 가치평가서(DCF·로열티·MC) | | R7 라이선싱·기술이전 | 2 | R5+R2 |
| G7 | PoCManager | PoC 계획·결과 | | R8 정부지원·IR 제출 | 3 | R1 or R2 |
| G8 | MRLARLAssessor | MRL·ARL·규제경로 | | R9 선행기술조사(SPS) | 1 | — |
| G9 | DealStructurer | 거래유형·Term Sheet | | | | |
| G10 | PerformanceTracker/Portfolio | KPI·BCG·Exit | | | | |

- 게이트: `base_agent._gate_from_score` → ≥65 Go / ≥40 Hold / <40 Kill.
- ⚠ **SCR 게이트는 다른 의미**입니다: `screening_agent.py:169`는 `G1~G4`(다음 단계 라우팅)를 `gate` 필드에 넣습니다. 화면·집계에서 혼동 주의(개선 과제 D4).
- 5단계 사용자 여정(해부→검증→시장→밸류체인→포지셔닝)으로의 재배열 설계는 `docs/FIVE_STEP_PIPELINE.md`.
- 구현(v0.2, 로컬 브랜치 `feat/five-step-pipeline`): `pipeline/tech_record.py`(누적 레코드+SQLite) · `pipeline/commercialization_pipeline.py`(①~⑤·Go/Hold/Revise) · `agents/p2_performance_dossier.py` · `agents/p4_value_chain_designer.py` · `agents/p5_positioning_scorer.py` · `pipeline/five_step_report.py`(MD/PDF) · `api/routers/pipeline_v1.py`. 사용법은 설계안 §10.

## 6. 보고서 정의가 3곳에 있습니다 (단일화 전까지 주의)

| 위치 | 역할 |
|---|---|
| `api/report_deps.py` `REPORT_DEFS` | 라벨·영문명·tier·의존관계 — **정본으로 사용** |
| `api/services/report_pipeline.py:137` `REPORT_META` | 축약 라벨·아이콘·tier (문구 불일치) |
| `api/routers/reports.py:81` `_REPORT_ROLES`/`_REPORT_DESCRIPTIONS` | 프롬프트 역할·블록 설명 |

한쪽만 고치면 화면 라벨·프롬프트·의존성이 어긋납니다. 새 코드는 `REPORT_DEFS`를 읽으세요.

## 7. 알려진 결함 (2026-12-05 점검, 일부는 로컬 패치됨)

| ID | 상태 | 내용 |
|---|---|---|
| D1 | **패치됨(로컬)** | `api/routers/payments.py`가 `Request`를 import하지 않아 `import api.main` 자체가 실패(PydanticUndefinedAnnotation). HEAD 그대로면 서버가 뜨지 않음 |
| D2 | **패치됨(로컬)** | `api/main.py` `/ip/analyze-chain-extended`의 `save_pipeline_run` 블록이 `return` 뒤에 있어 도달 불가(분석 이력 미저장) |
| D3 | **패치됨(로컬)** | `/reports/{report_id}`가 `/reports/history`·`/reports/recommend`보다 먼저 등록돼 두 경로가 422. 경로 파라미터 라우트는 **항상 파일 끝**에 |
| D5 | 부분 해결 | 보고서 정의 3중, 가격 3중 → 가격 정본 **월 30만 원 구독** 확정(`knowledge/report_sources.json`), 정합성 테스트 추가. `REPORT_DEFS`/`REPORT_META`/`_REPORT_ROLES`는 아직 3곳(다음 라운드 통합) |
| D6 | 미해결 | `api/data/users.json`(admin 기본 해시)·`api/data/reports.db` 커밋. 테스트 실행 시 추적 DB가 더러워짐 → 5단계 파이프라인은 `data/pipeline.db`(gitignore)로 분리 |
| D8 | 미해결 | LLM 모델명·폴백이 4곳에 분산 → `pipeline/llm.py` 단일화 권장 |
| D9 | 부분 해결 | `_DOMAIN_PARTNERS`는 미등록 업종 폴백으로 축소, 실제 네트워크는 `knowledge/partner_network.json` 우선 |
| D12 | **패치됨(로컬)** | 키 미설정 시 무조건 admin 통과 제거. `AUTH_DISABLED=1`/`AUTH_DEV_MODE=1` 명시 시에만 통과, 미설정 시 POST 503. Firebase ID 토큰 검증 추가(`api/firebase_auth.py`) |

> 로컬 패치(D1~D3·D12)는 커밋·push하지 않았습니다. `git diff`로 확인 후 사용자 승인 하에 커밋하세요. 5단계 파이프라인 브랜치(`feat/five-step-pipeline`)에서 `pytest tests -q` → **309 passed**.

## 8. 코딩 규칙

- 에이전트: `class Xxx(BaseAgent)`, `stage_id`, `stage_name`, `def assess(self, input_data: dict) -> StageResult`, 지식은 `self._load_knowledge("xxx.json")`, LLM은 `self._llm(prompt, system=...)`.
- None-safe: `shared.get("key") or 0`, 비율은 `... if ... is not None else 0.5` (과거 `screening_agent.py` 버그 이력).
- 보고서 생성: `_enrich_from_store_a()`(PCML 결과로 청구항·구성요소 강제 덮어쓰기)를 건드리면 `structuredData.claims/.components`가 사라질 수 있음 → R1~R9 전부 출력 검증.
- 의존 보고서는 `_compact_dep_reports()`로 압축해 전달(토큰 절감).
- 경로: `Path(__file__).parent...` 기준 상대경로. `C:\` 하드코딩 금지.
- 커밋 메시지: `feat|fix|chore|refactor(<영역>): 내용` (기존 이력 관행).

## 9. 작업 시 체크리스트

1. `git status` — 추적 DB(`api/data/reports.db`)가 더러우면 실험 흔적. 커밋 전 `git checkout -- api/data/reports.db`.
2. 코드 변경 후 `python -m pytest tests -q` (루트에서). 239개 기준.
3. API 변경 시 `import api.main`으로 앱이 뜨는지 먼저 확인(과거 D1이 이걸로 잡힘).
4. 새 엔드포인트는 `require_auth` 적용 여부, 응답 스키마(pydantic) 명시.
5. 원격 쓰기·배포는 사용자 승인 후.
