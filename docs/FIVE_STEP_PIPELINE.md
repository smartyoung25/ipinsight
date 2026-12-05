# 5단계 기술사업화 파이프라인 설계안 (v0.2)

> v0.1 2026-12-05 작성 / v0.2 2026-12-05 대표 확정 4건·구현 상태 반영(§10) · 대상 코드: `smartyoung25/ipinsight` (G0~G10 엔진, 2026-06-21 기준)
> 목적: 대표(구교영)가 정의한 **① 특허 해부 → ② 성능·신뢰성 검증 → ③ 타깃 시장 선택 → ④ 밸류체인·협력사 설계 → ⑤ 핵심역량 기반 포지셔닝·라이선싱**을 사용자가 한 화면에서 따라가며 결정할 수 있는 제품 흐름으로 만든다.
> 원칙: **엔진을 새로 만들지 않는다.** 이미 있는 G0~G10 에이전트·R1~R9 보고서를 5단계 사용자 여정으로 재배열하고, 비어 있는 입력(시험성적·핵심역량)과 출력(선택 근거표)만 새로 만든다.

---

## 1. 설계 요지

| 사용자 단계 | 사용자에게 묻는 것 | 사용자가 얻는 것(결정) | 엔진 자산(재사용) | 새로 만들 것 |
|---|---|---|---|---|
| **① 특허 해부** | 특허 원문/번호 | "이 특허의 핵심 구성요소와 권리 범위, 해결하려는 문제" | `PCMLAgent`(6계층 청구항 구조·QC), `ScreeningAgent`(신규성·진보성·화이트스페이스), `/ip/analyze-chain`, `/ip/fetch-patent`, `R9` | 문제–해결–효과(PBE) 요약 뷰, 구성요소 트리 UI |
| **② 성능·신뢰성 검증** | 시험성적서·인증서·프로토타입 증빙 | "우리 기술이 실제로 어디까지 검증됐고, 무엇이 빠졌는가(TRL)" | `TRLAssessor`(evidence_list → TRL), `PoCManager`(G7), `MRLARLAssessor`(G8) | **PerformanceDossier**(신규): 성능지표 표·시험조건·재현성·인증·표준 대응, 증빙 없으면 "N/A" 처리 |
| **③ 타깃 시장 선택** | 후보 시장 2~3개 | "어느 시장에 먼저 들어갈 것인가" | `MarketScanner`(TAM/SAM/SOM·Porter), `WhitespaceAnalyzer`, `R5` 시장세그먼트, G3 TAM/SAM/SOM Plotly | 후보시장 비교표(규모·성장·진입장벽·수익성·규제) + 선택 근거 |
| **④ 밸류체인·협력사 설계** | 목표 시장, 보유 자원 | "체인에서 우리가 맡을 조각과 메울 파트너" | `EcosystemMatcher`(6 카테고리), `CustomerValidator`(JTBD·LoI), `BMDesigner`(파트너·BM 4안), `R3`, `R7` 후보군 세그멘테이션 | 밸류체인 6단 × 우리 위치 × 빈 조각 × 후보 파트너 표(실데이터 연동) |
| **⑤ 포지셔닝·라이선싱** | 핵심역량·자본·통제 선호 | "직접 사업화 vs 라이선싱 vs JV — 무엇으로 갈 것인가" | `UnitEconomics`, `ValuationEngine`, `DealStructurer._recommend_deal`, `R6`, `R7` | 핵심역량 스코어카드, 직접사업화 vs 라이선싱 비교표, 실시료·Term Sheet 초안 |

전체 흐름은 **G0(후보 발굴)를 뺀 G1~G9의 "의사결정 5개"** 로 압축한 셈입니다. G0은 5단계 밖(입구)에, G10(성과관리)은 5단계 이후(운영)에 둡니다.

```
[입구] 특허/기술 등록  ──▶  ① 해부 ─▶ ② 검증 ─▶ ③ 시장 ─▶ ④ 밸류체인 ─▶ ⑤ 포지셔닝·라이선싱 ──▶ [운영] G10 KPI
                    ▲            │          │          │            │
                    └── ② 증빙 없음 → TRL 하향·Gap 과제 / ③ 시장 부적합 → ② 로 회귀(재료 보강)
```

---

## 2. 데이터 계약 — `TechRecord` 하나로 5단계를 관통

지금은 단계마다 입력 dict가 제각각(`g3: tam_usd…`, `g4: interviews…`, `g9: ip_strength_score…`)이라 **앞 단계 결과를 뒤 단계로 넘기는 코드가 `phase_gate_pipeline.py`의 `_STAGE_OUTPUT_MAP` 하드코딩 람다**에만 있습니다. 5단계에서는 누적 레코드 하나를 정의합니다.

```python
# pipeline/tech_record.py (신규)
@dataclass
class TechRecord:
    tech_id: str
    # ① 해부
    patent_id: str = ""
    patent_text: str = ""
    pcml: dict = field(default_factory=dict)      # PCML 6계층 + QC
    scr: dict = field(default_factory=dict)       # 신규성/진보성/화이트스페이스
    pbe: dict = field(default_factory=dict)       # problem / solution / effect (신규 요약)
    # ② 검증
    evidence: list[dict] = field(default_factory=list)   # {type, title, issuer, date, metrics[], url}
    performance: dict = field(default_factory=dict)      # PerformanceDossier 결과
    trl: dict = field(default_factory=dict)              # current/target/gap
    # ③ 시장
    market_candidates: list[dict] = field(default_factory=list)  # 2~3개 후보
    market_choice: str = ""
    # ④ 밸류체인
    value_chain: dict = field(default_factory=dict)      # 6단계 × gap × partners
    partners: list[dict] = field(default_factory=list)
    # ⑤ 포지셔닝
    capabilities: dict = field(default_factory=dict)     # team/network/capital/facility/ip
    positioning: dict = field(default_factory=dict)      # deal_type, 근거, 대안
    # 메타
    steps_done: list[int] = field(default_factory=list)
    decisions: list[dict] = field(default_factory=list)  # {step, decided_at, choice, basis, by}
```

- **저장**: SQLite 3테이블 `techs(tech_id, payload_json, updated_at)`, `step_results(tech_id, step, payload_json, created_at)`, `decisions(tech_id, step, choice, basis, created_at)` — 기존 `api/data/reports.db`와 같은 파일에 붙여도 되고(`api/services/report_pipeline.py`의 `_db()` 재사용), 별도 `data/pipeline.db`로 분리해도 됩니다. **권고: 분리**(보고서 DB와 수명이 다름).
- **원칙**: 각 단계 산출물은 `{summary, table, evidence[], confidence, gaps[]}` 형태의 고정 스키마. 표(table)가 곧 화면이고 곧 PDF가 되도록 합니다.

---

## 3. 신규 모듈

```
pipeline/
  commercialization_pipeline.py   # 5단계 오케스트레이터 (PhaseGatePipeline의 5단계 버전)
  tech_record.py                  # TechRecord + SQLite 저장/조회
agents/
  p2_performance_dossier.py       # ② 성능·신뢰성 증빙 정리 (신규)
  p4_value_chain_designer.py      # ④ 밸류체인 6단 × 빈 조각 (신규, EcosystemMatcher 확장)
  p5_positioning_scorer.py        # ⑤ 핵심역량 스코어 → deal_type 근거 (G9 래퍼)
knowledge/
  value_chain_templates.json      # 산업별 밸류체인 6단 템플릿 (AgriTech/SmartFarm 우선)
  report_sources.json             # R1~R9 정의 + 가격 단일 출처 (D5 해결)
```

### 3-1. 오케스트레이터 시그니처

```python
class CommercializationPipeline:
    STEPS = {1: "patent_dissect", 2: "performance_proof", 3: "market_select",
             4: "value_chain", 5: "positioning"}

    def __init__(self, tech_id: str): ...
    def run_step(self, step: int, inputs: dict) -> StepResult: ...   # 단일 단계 재실행
    def run_all(self, record: TechRecord, until: int = 5) -> TechRecord: ...
    def gate(self, step: int) -> dict:   # {"decision": "Go|Hold|Revise", "reason": [...], "next": 4}
```

- `StepResult` = `{step, decision, summary, table, evidence, confidence, gaps, next_actions}` — 기존 `StageResult`(score/gate/output_doc)를 감싸되, **사용자에게 보여줄 표와 결정**을 1급 시민으로 올립니다.
- 게이트 3종만 사용: `Go`(다음 단계), `Hold`(조건 충족 후 재평가), `Revise`(이전 단계 재료 보강). **`Kill`은 5단계에서 쓰지 않습니다** — 사업화 검토에서 "죽음"보다 "다른 시장/다른 조각"으로 돌리는 편이 실무적입니다.

### 3-2. ② PerformanceDossier — 이 설계의 핵심 신규 조각

지금 엔진은 TRL을 **증빙 종류만 보고** 매깁니다(`_TRL_EVIDENCE` 사전 매칭). "시험성적서가 있다"는 사실만 알 뿐 **무엇을 얼마나 검증했는지**는 담지 못합니다. 사용자가 말한 "성능·신뢰성에 대한 자료"가 바로 이 빈칸입니다.

```python
class PerformanceDossier(BaseAgent):
    stage_id = "P2"
    def assess(self, d: dict) -> StageResult:
        """
        input: evidence (list[dict]) — 각 항목
          {type: "시험성적서|인증서|성능평가|현장시험|프로토타입",
           title, issuer, issued_at,
           metrics: [{name: "제어오차", value: 0.5, unit: "℃", condition: "25℃·60%RH"}],
           standard: "KS B 0000 | IEC 00000 | (없음)",
           reproducibility: "1회|3회 반복|제3자",
           url 또는 file_id}
        output:
          metrics_table   : 지표 × 값 × 시험조건 × 표준 × 재현성
          claims_supported: PCML 구성요소 ↔ 증빙 연결 (어느 청구항이 뒷받침되는가)
          reliability     : {mtbf, 내구시험, 환경시험, 수명} 존재 여부
          gaps            : [ "환경시험(고온다습) 없음", "제3자 검증 없음" … ]
          trl_evidence    : TRLAssessor 에 넘길 evidence_list 로 변환
        """
```

- 산출물은 **"증빙 대장(evidence ledger)"** 형태의 표 1장 + Gap 목록 1장. 표에 없는 지표는 만들지 않습니다(원문 근거 원칙).
- `TRLAssessor`·`PoCManager`·`MRLARLAssessor`는 이 대장을 입력으로 받도록 어댑터만 추가합니다(기존 로직 불변).

### 3-3. ④ ValueChainDesigner

- `knowledge/value_chain_templates.json`에 산업별 6단계(예: SmartFarm = ①센서·부품 ②제어기·게이트웨이 ③재배 솔루션 ④시공·유지보수 ⑤유통·출하 ⑥농가·최종수요)를 정의.
- 각 단계에 `{우리 보유(있음/없음/부분), 경쟁 강도, 필요 역량, 후보 파트너}`를 채우고 **"빈 조각"** 을 뽑습니다.
- 후보 파트너는 `_DOMAIN_PARTNERS` 하드코딩(현 `g3_ecosystem_matcher.py:47`)을 **데이터 파일 + 사용자 네트워크**(기존 협력사·aT·농진원·KAASA 회원사·과거 수주처)로 교체합니다. 신규 파트너 발굴은 `MarketConnector`·`PatentConnector`의 경쟁사 목록을 재활용.

### 3-4. ⑤ PositioningScorer

- 핵심역량 스코어카드 5축: `기술통제력(IP 강도)`, `팀 사업화 역량`, `자본`, `네트워크(④ 결과)`, `제조·운영 인프라`.
- `DealStructurer._recommend_deal()`(현 `g9_deal_structurer.py:166-180`)은 이미 `ip_strength_score`, `team_commercialization_capability`, `trl`, `valuation`, `b2b`로 7가지 거래유형을 고릅니다. 여기에 **⑤ 스코어카드를 근거로 붙여** "왜 이 유형인가"를 문장으로 출력합니다.
- 산출: **직접 사업화 vs 라이선싱 vs JV 비교표**(초기투자·회수기간·통제권·상방·실행 난이도·필요 파트너) + 권고 1안/대안 1안 + R7 Term Sheet 초안 링크.

---

## 4. API 계약 (신규)

| 메서드 | 경로 | 설명 |
|---|---|---|
| POST | `/v1/pipeline/techs` | 특허 원문/번호 등록 → `tech_id` 발급 |
| POST | `/v1/pipeline/{tech_id}/step/{1..5}` | 단계 실행(입력 override 가능). 응답에 `decision`·`table`·`gaps` |
| GET | `/v1/pipeline/{tech_id}` | TechRecord 전체(화면 복원용) |
| POST | `/v1/pipeline/{tech_id}/step/{n}/decision` | 사용자가 `Go/Hold/Revise` 와 선택(예: 시장 후보 A) 확정 → `decisions` 기록 |
| GET | `/v1/pipeline/{tech_id}/report?format=md|pdf` | 5단계 종합 + 선택 근거표 → 보고서 |
| POST | `/v1/pipeline/{tech_id}/evidence` | 증빙 파일 업로드(`api/services/file_parser.py` 재사용: PDF/HWP/HWPX/DOCX/TXT) |

- 인증: 기존 `require_auth` 재사용. **단, `AUTH_DISABLED`/키 미설정 dev 통과는 운영에서 금지**(D12).
- 비동기: 단계당 20~60초가 걸릴 수 있으므로 `POST`는 `job_id`를 돌려주고 `GET /jobs/{id}` 폴링(기존 `/analyze/async` 패턴 그대로).
- 기존 `/ip/analyze-chain-extended`는 **① 단계의 하위 호출**로 남기고, 5단계에서는 `run_step(1)`이 내부에서 호출합니다(하위 호환 유지).

---

## 5. 화면 설계 (배포본 `/pipeline` 재구성)

지금 `/pipeline`은 비로그인 시 검은 화면에 "로그인이 필요합니다." 한 줄뿐입니다(점검 #3). 5단계 스텝퍼로 바꿉니다.

```
┌───────────────────────────────────────────────────────────────┐
│ ①특허 해부 ─ ②성능·신뢰성 ─ ③타깃 시장 ─ ④밸류체인 ─ ⑤포지셔닝   │  ← 상단 스텝퍼(완료 ✓ / 현재 ● / 잠금 🔒)
├───────────────────────────────────────────────────────────────┤
│  좌: 입력 패널(이번 단계에 필요한 것만)                        │
│  우: 결과 표 + 결정 카드(Go / Hold / Revise) + Gap 목록        │
│  하: "선택 근거" 접이식 — 이 결정에 쓴 데이터·출처·신뢰도       │
└───────────────────────────────────────────────────────────────┘
```

- **비로그인 데모**: ① 단계는 샘플 특허로 끝까지 보여주고(지금 엔진의 `/demo/sample-input` 활용), ② 이후는 결과 **미리보기 1장**까지만 공개 후 로그인. 점검 #15("빠른 진입 → 곧바로 로그인 벽")의 해소책입니다.
- 각 단계 화면은 **표 1개 + 결정 1개**로 끝냅니다. 긴 줄글 보고서는 ⑤ 이후 "종합 리포트"로.
- Streamlit(`frontend/app.py`)은 내부 실험용으로 유지하되, 5단계 화면은 **배포본 Next.js 쪽에 만듭니다**(사용자가 실제로 쓰는 곳).

---

## 6. 산출물 형식 — "선택 근거표" 중심

| 산출물 | 형식 | 담는 것 |
|---|---|---|
| ① 해부 카드 | 표 | 청구항별 핵심 구성요소 / 필수·지원·주변 분류 / 문제–해결–효과 / QC 등급 |
| ② 증빙 대장 | 표 | 지표 × 값 × 시험조건 × 표준 × 재현성 × 출처 / Gap / TRL 결론 |
| ③ 시장 비교표 | 표+차트 | 후보 2~3개 × (TAM·SAM·SOM, 성장률, 진입장벽, 경쟁강도, 규제, 수익성) → **선택 1안 + 근거 3줄** |
| ④ 밸류체인 표 | 표 | 6단계 × 우리 보유 / 빈 조각 / 필요 역량 / 후보 파트너(Tier A/B/C) |
| ⑤ 포지셔닝 비교표 | 표 | 직접사업화 / 라이선싱 / JV × (초기투자, 회수, 통제, 상방, 난이도, 필요 파트너) → 권고+대안 |
| 종합 | 1~2p | 5개 결정 요약 + 각 근거 링크 + 다음 90일 과제 |

근거 표기 규칙(기존 보고서 프롬프트의 원칙을 그대로 계승): 원문에 없는 수치 생성 금지, 계산 불가는 `N/A`, 추정치는 `(추정, conf.0.XX)`, 모든 표 행에 출처 열.

---

## 7. 구현 순서 (2주 단위 4단계)

| Phase | 기간 | 내용 | 완료 기준(acceptance) |
|---|---|---|---|
| **P0 정비** | 3일 | D1~D3 패치 커밋, D5 보고서·가격 단일 출처(`report_sources.json`), D6 자격증명 정리, `pipeline/tech_record.py` | `import api.main` 성공, 239 테스트 통과, `/reports/history` 200 |
| **P1 ①·②** | 2주 | `TechRecord` 저장, `run_step(1)`(PCML+SCR 래핑), `PerformanceDossier` 신규, 증빙 업로드 API, ①·② 화면 | 특허 1건 → ① 표 + ② 증빙 대장 + TRL 결론이 **10분 내** 생성. 증빙 0건이면 TRL 3 이하·Gap 5개 이상 출력 |
| **P2 ③·④** | 2주 | 시장 후보 비교(MarketScanner 다중 실행 + 비교표), `value_chain_templates.json`, `ValueChainDesigner`, 파트너 실데이터 연동 | 후보 3개 비교표 + 선택 확정 기록, 밸류체인 빈 조각 3개 이상 + 후보 파트너 Tier 부여 |
| **P3 ⑤ + 리포트** | 2주 | `PositioningScorer`, G9 결합, Term Sheet 초안, 5단계 종합 리포트(HTML→PDF), 배포본 `/pipeline` 교체 | 5단계 모두 `Go`로 통과한 1건이 종합 1~2p + 근거 링크로 출력. 화면에서 단계 재실행·결정 변경 가능 |

---

## 8. 기존 자산 재사용 / 신규 개발 요약

| 구분 | 항목 |
|---|---|
| **그대로 재사용** | `PCMLAgent`, `ScreeningAgent`, `TRLAssessor`, `MarketScanner`, `CustomerValidator`, `BMDesigner`, `ValuationEngine`, `UnitEconomics`, `DealStructurer`, `MRLARLAssessor`, `PoCManager`, `R1~R9` 프롬프트·의존그래프, `file_parser`, `require_auth`, `/jobs` 비동기 패턴 |
| **어댑터만** | `PhaseGatePipeline` → `CommercializationPipeline`(5단계 매핑), `EcosystemMatcher`(하드코딩 → 데이터), `_STAGE_OUTPUT_MAP` → `TechRecord` 누적 |
| **신규** | `PerformanceDossier`, `ValueChainDesigner`, `PositioningScorer`, `TechRecord`+DB, 5단계 API 6개, 배포본 5단계 UI, `value_chain_templates.json`, `report_sources.json` |
| **폐기·정리 후보** | `_DOMAIN_PARTNERS` 하드코딩, `REPORT_META`/`_REPORT_ROLES` 중복, `frontend/app.py` 단일 파일(페이지 분리) |

## 9. 리스크

- **LLM 의존**: 증빙 대장·시장 비교표는 LLM 없이 규칙만으로는 빈약합니다. 현재 폴백(Groq→Anthropic→규칙)이 파일마다 달라, P0에서 `pipeline/llm.py` 단일화가 선행돼야 합니다(D8).
- **데이터 부재**: ③ 시장 수치는 유료 DB(PitchBook·IBISWorld) 금지 제약 때문에 공개 소스(WorldBank·OpenAlex·NTIS·EPO) 한계가 있습니다. 추정치는 `conf` 표기로 정직하게 노출.
- **배포본과 엔진 분리**: 5단계 화면을 배포본(Next.js/Firebase)에 만들려면 **그 저장소가 먼저 연결**돼야 하고, Firebase Firestore와 FastAPI 사이의 인증·데이터 동기화 방식을 정해야 합니다(권고: Firebase ID 토큰을 FastAPI가 검증, 결과는 FastAPI SQLite가 정본, Firestore는 화면 캐시).

---

## 10. 2026-12-05 대표 확정 사항 및 구현 상태 (v0.2)

| # | 결정 | 코드 반영 |
|---|---|---|
| 1 | **가격 정본 = 월 300,000원 구독** (건당·배포본 3단안은 legacy/deprecated) | `knowledge/report_sources.json` `pricing.monthly_krw: 300000`, `api/services/report_sources.py` `subscription_price()`. 기존 `TIER_PRICES`는 결제 테스트 호환용 legacy로 유지 |
| 2 | **시장 데이터**: PitchBook·IBISWorld 금지 유지 + 공개 출처(WorldBank·OpenAlex·NTIS·EPO·KIPRIS·공공데이터포털·KOSIS 등) 적극 활용, 추정치 출처·conf 표기 | `knowledge/market_sources.json`, `pipeline/market_sources.py`, ③ 표의 `출처`·`추정 conf.` 열, 금지 DB 입력 시 경고·제외 |
| 3 | **④ 파트너**: 하드코딩 예시 대신 실제 발주처·협력처 네트워크 시드 | `knowledge/partner_network.json`(농식품부·농진원·aT·국토진흥원·복지부·중진공·창업진흥원·KOTRA·KAASA 등), `pipeline/partner_network.py`, `EcosystemMatcher`·`ValueChainDesigner`가 JSON 우선 사용(`_DOMAIN_PARTNERS`는 미등록 업종 폴백) |
| 4 | **Firebase ↔ FastAPI**: Firebase ID 토큰 검증 + SQLite 정본 + Firestore 캐시 | `api/firebase_auth.py`, `api/services/firestore_cache.py`, `api/routers/pipeline_v1.py`. D12 보강 — `AUTH_DEV_MODE=1`/`AUTH_DISABLED=1` 명시 없이는 무조건 admin 통과하지 않음(미설정 시 503) |

### 10-1. 구현 완료 범위 (v0.2, 로컬 브랜치 `feat/five-step-pipeline`)

- 데이터 모델·저장: `pipeline/tech_record.py` — `TechRecord`, `StepResult`, `TechRecordStore`(SQLite 3테이블: techs·step_results·decisions, 별도 `data/pipeline.db`)
- 오케스트레이터: `pipeline/commercialization_pipeline.py` — `run_step(1~5)`, `run_all`, `gate`, `decide` (Go/Hold/Revise 3종)
- 신규 에이전트: `agents/p2_performance_dossier.py`, `agents/p4_value_chain_designer.py`, `agents/p5_positioning_scorer.py`
- 지식 데이터: `knowledge/value_chain_templates.json`(5개 산업 + generic 6단), `knowledge/partner_network.json`, `knowledge/market_sources.json`, `knowledge/report_sources.json`
- 리포트: `pipeline/five_step_report.py` — Markdown + 한글 PDF(reportlab CID 폰트)
- API 6종: `api/routers/pipeline_v1.py`
  `POST /v1/pipeline/techs`, `POST /v1/pipeline/{tech_id}/step/{1..5}`, `GET /v1/pipeline/{tech_id}`,
  `POST /v1/pipeline/{tech_id}/step/{n}/decision`, `GET /v1/pipeline/{tech_id}/report?format=md|pdf|json`,
  `POST /v1/pipeline/{tech_id}/evidence` (+ `GET /v1/pipeline/techs` 목록)
- 오프라인 모드: LLM 키 없이 PCML 규칙 파싱·증빙 대장·시장 비교·밸류체인·포지셔닝 전 단계 동작. SCR 신규성은 규칙 참고값으로 표시(경고).
- ③ 공개 출처 보강(선택): `use_public_sources=true` + `target_countries`면 `MarketConnector`(WorldBank GDP×섹터지출×침투계수)로 TAM 미기재 후보를 **상한 추정**으로 보강하고 출처·conf를 표에 남긴다. 네트워크 불가 시 입력값을 그대로 쓴다.

### 10-2. 남은 과제 (다음 라운드)

1. 배포본(Next.js/Firebase) `/pipeline` 5단계 스테퍼 연결 — Firebase ID 토큰을 FastAPI에 전달하는 클라이언트 코드.
2. ③ 시장 수치의 자동 수집(WorldBank·KOSIS API 커넥터) — 현재는 입력값+출처 태깅 단계.
3. D5 완전 통합: `REPORT_DEFS`/`REPORT_META`/`_REPORT_ROLES`를 `report_sources.json`에서 생성하도록 전환(현재는 정합성 테스트로 드리프트 방지).
4. PDF 표 렌더링 고도화(현재 텍스트·표 혼합 1~2p), HWPX 양식 출력.
