"""5단계 사업화 파이프라인 — 단위·통합 테스트 (오프라인/규칙 모드).

검증 범위:
  TechRecord·SQLite 저장소 / P2·P4·P5 에이전트 / 오케스트레이터 게이트
  / 종합 리포트(MD·PDF) / 지식 데이터(가격 정본·공개 출처·실제 파트너 네트워크)
  / Firebase 인증·D12 보강
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

import pytest

from agents.g3_ecosystem_matcher import EcosystemMatcher
from agents.p2_performance_dossier import PerformanceDossier
from agents.p4_value_chain_designer import ValueChainDesigner
from agents.p5_positioning_scorer import PositioningScorer
from pipeline import market_sources
from pipeline import partner_network
from pipeline.commercialization_pipeline import CommercializationPipeline, extract_pbe
from pipeline.tech_record import (
    DECISIONS,
    StepResult,
    TechRecord,
    TechRecordStore,
    gate_next_step,
)

SAMPLE_PATENT = """발명의 명칭: 스마트팜 수확량 예측 시스템 및 방법
【기술분야】 온실 재배 환경에서 작물의 수확량을 예측하는 시스템에 관한 것이다.
【배경기술】 종래에는 기상청 예보와 경험적 판단에 의존하여 수확량 예측 오차가 컸다.
【해결하려는 과제】 온실 환경 데이터를 실시간 수집·분석하여 수확량 예측 오차를 줄이는 것이다.
【과제의 해결 수단】 온실 내부의 온도·습도·CO2를 측정하는 센서부; 상기 센서부로부터 수집된 시계열 데이터를 학습된 예측모델에 입력하여 수확량을 산출하는 예측부; 및 상기 산출된 수량을 농가 단말로 전송하는 통신부; 를 포함한다.
【발명의 효과】 수확량 예측 오차를 평균 17.8% 이내로 감소시킨다.
청구항 1. 온실 내부의 온도, 습도 및 이산화탄소 농도를 측정하는 센서부; 상기 센서부로부터 수집된 시계열 데이터를 기 학습된 수확량 예측 모델에 입력하여 수확량을 산출하는 예측부; 및 상기 산출된 수확량 정보를 농가 단말로 전송하는 통신부; 를 포함하는 스마트팜 수확량 예측 시스템.
청구항 2. 제1항에 있어서, 상기 예측부는 딥러닝 모델을 이용하는 것을 특징으로 하는 스마트팜 수확량 예측 시스템.
"""

EVIDENCE = [
    {
        "type": "시험성적서",
        "title": "수확량 예측 성능시험",
        "issuer": "한국산업기술시험원(KTL)",
        "issued_at": "2026-03-10",
        "metrics": [
            {"name": "MAPE", "value": 17.8, "unit": "%", "condition": "25℃·60%RH"},
            {"name": "응답시간", "value": 1.2, "unit": "s", "condition": "온실 현장"},
        ],
        "standard": "KS X 0000",
        "reproducibility": "3회 반복",
        "supports": ["C-001"],
    },
    {
        "type": "인증서",
        "title": "KC 인증",
        "issuer": "국가기술표준원",
        "issued_at": "2026-05-02",
        "metrics": [],
        "standard": "KS",
        "reproducibility": "제3자",
    },
]

MARKET_CANDIDATES = [
    {
        "name": "국내 온실 스마트팜",
        "tam_usd": 1_200_000_000, "sam_usd": 300_000_000, "som_usd": 20_000_000,
        "growth_rate_pct": 12, "competitors": ["Priva", "Ridder"],
        "entry_barriers": ["데이터 축적", "농가 신뢰"], "regulation": "낮음",
        "profitability": "GM 55%", "sources": ["worldbank", "kosis"],
    },
    {
        "name": "동남아 온실 시장",
        "tam_usd": 500_000_000, "sam_usd": 100_000_000, "som_usd": 8_000_000,
        "growth_rate_pct": 18, "competitors": ["Priva"],
        "entry_barriers": ["유통", "현지화"], "regulation": "중간",
        "profitability": "GM 45%", "sources": [{"id": "ntis", "metric": "과제 수"}],
    },
    {
        "name": "국내 노지 정밀농업",
        "tam_usd": 2_000_000_000, "sam_usd": 200_000_000, "som_usd": 10_000_000,
        "growth_rate_pct": 7, "competitors": ["A", "B", "C", "D"],
        "entry_barriers": ["장비"], "regulation": "낮음",
        "profitability": "GM 35%", "sources": ["data_go_kr"],
    },
]

CAPABILITIES = {
    "ip_strength_score": 72,
    "team_commercialization_capability": 3,
    "capital_level": 2,
    "infra_level": 2,
}


@pytest.fixture
def store(tmp_path):
    return TechRecordStore(tmp_path / "pipeline.db")


# ══════════════════════════════════════════════════════════════
# 데이터 모델·저장소
# ══════════════════════════════════════════════════════════════
class TestTechRecord:
    def test_defaults_and_roundtrip(self):
        rec = TechRecord(tech_id="t1", tech_name="기술1")
        rec.steps_done = [3, 1]
        d = rec.to_dict()
        assert d["steps_done"] == [1, 3]
        again = TechRecord.from_dict(d)
        assert again.tech_id == "t1"
        assert again.tech_name == "기술1"
        assert again.steps_done == [1, 3]

    def test_mark_step_and_last_decision(self):
        rec = TechRecord(tech_id="t1")
        res = StepResult(step=1, step_name="patent_dissect", decision="Go", summary="ok")
        rec.mark_step(1, res)
        assert rec.steps_done == [1]
        assert rec.step_decision(1) == "Go"
        assert rec.last_result(1)["summary"] == "ok"
        assert rec.next_pending_step() == 2

    def test_step_result_from_dict_ignores_unknown(self):
        res = StepResult.from_dict({"step": 2, "step_name": "x", "decision": "Hold", "summary": "s", "unknown": 1})
        assert res.step == 2 and res.decision == "Hold"


class TestTechRecordStore:
    def test_save_get_and_overwrite(self, store):
        rec = TechRecord(tech_id="t1", tech_name="A")
        store.save(rec)
        loaded = store.get("t1")
        assert loaded is not None and loaded.tech_name == "A"
        rec.tech_name = "B"
        store.save(rec)
        assert store.get("t1").tech_name == "B"
        assert store.exists("t1") is True
        assert store.get("nope") is None

    def test_step_result_and_decisions_persist(self, store):
        store.save(TechRecord(tech_id="t1"))
        res = StepResult(step=1, step_name="patent_dissect", decision="Go", summary="s", table=[{"a": 1}])
        store.save_step_result("t1", res)
        rows = store.get_step_results("t1")
        assert rows[1]["decision"] == "Go"
        assert rows[1]["table"] == [{"a": 1}]

        d = store.add_decision("t1", 1, "Go", "원문 확인", "user")
        assert d["choice"] == "Go"
        assert store.list_decisions("t1")[0]["basis"] == "원문 확인"

    def test_invalid_decision_rejected(self, store):
        with pytest.raises(ValueError):
            store.add_decision("t1", 1, "Kill")

    def test_list_techs(self, store):
        store.save(TechRecord(tech_id="t1", tech_name="A"))
        store.save(TechRecord(tech_id="t2", tech_name="B"))
        ids = {t["tech_id"] for t in store.list_techs()}
        assert {"t1", "t2"} <= ids

    def test_gate_next_step(self):
        assert gate_next_step(2, "Go") == 3
        assert gate_next_step(2, "Hold") == 2
        assert gate_next_step(2, "Revise") == 1
        assert gate_next_step(1, "Revise") == 1
        assert gate_next_step(5, "Go") == 5


# ══════════════════════════════════════════════════════════════
# ② PerformanceDossier
# ══════════════════════════════════════════════════════════════
class TestPerformanceDossier:
    def test_no_evidence_low_trl_and_five_gaps(self):
        sr = PerformanceDossier().assess({"evidence": []})
        out = sr.output_doc
        assert out["trl_assessment"]["current"] <= 3
        assert len(out["gaps"]) >= 5
        assert out["evidence_count"] == 0
        assert out["metrics_table"] == []
        assert all(v["present"] is False for v in out["reliability"].values())
        assert sr.score < 40

    def test_evidence_builds_ledger_and_trl(self):
        sr = PerformanceDossier().assess({"evidence": EVIDENCE, "pcml": {}})
        out = sr.output_doc
        assert out["evidence_count"] == 2
        assert len(out["metrics_table"]) >= 2
        assert out["metrics_table"][0]["표준"] == "KS X 0000"
        assert out["coverage"]["third_party_verified"] is True
        assert out["trl_assessment"]["current"] >= 6  # 인증서 → TRL8 인식
        assert out["confidence"] > 0.5

    def test_claims_supported_links_pcml(self):
        pcml = {
            "tech_graph_layer": {
                "claims": [{"claim_id": "C-001", "claim_no": 1, "claim_type": "independent"}],
                "nodes": [{"label": "수확량 예측부", "element_class": "Core", "source_span": "C-001"}],
            }
        }
        out = PerformanceDossier().assess({"evidence": EVIDENCE, "pcml": pcml}).output_doc
        assert out["claims_supported"][0]["claim_id"] == "C-001"
        assert out["claims_supported"][0]["status"] in ("지원", "부분 지원")

    def test_metricless_evidence_note(self):
        out = PerformanceDossier().assess({
            "evidence": [{"type": "성능평가", "title": "평가서", "metrics": []}]
        }).output_doc
        assert out["metrics_table"][0]["지표"] == "N/A"


# ══════════════════════════════════════════════════════════════
# ④ ValueChainDesigner
# ══════════════════════════════════════════════════════════════
class TestValueChainDesigner:
    def test_smartfarm_template_and_gaps(self):
        sr = ValueChainDesigner().assess({
            "tech_name": "스마트팜 수확량 예측 AI",
            "industry_sector": "SmartFarm",
            "owned_stages": [3],
        })
        out = sr.output_doc
        assert out["template_key"] == "smartfarm"
        assert len(out["table"]) == 6
        assert len(out["gaps"]) == 5
        assert out["coverage"]["owned"] == 1
        assert out["confidence"] > 0

    def test_real_network_seed_used_as_tier_a(self):
        out = ValueChainDesigner().assess({
            "tech_name": "스마트팜 AI",
            "industry_sector": "스마트팜",
            "owned_stages": [3],
        }).output_doc
        sources = {p["source"] for p in out["partners"]}
        assert "보유 네트워크(시드)" in sources
        tier_a = [p["name"] for p in out["partners"] if p["tier"] == "A"]
        assert any("KAASA" in n or "농림축산식품부" in n or "aT" in n for n in tier_a)

    def test_duplicate_partner_deduped_per_stage(self):
        out = ValueChainDesigner().assess({
            "tech_name": "스마트팜 AI", "industry_sector": "SmartFarm", "owned_stages": [1, 2, 3],
        }).output_doc
        for stage in range(1, 7):
            names = [p["name"] for p in out["partners"] if p["stage"] == stage]
            assert len(names) == len(set(names)), f"{stage}단계 중복: {names}"

    def test_unknown_sector_falls_back_to_generic(self):
        out = ValueChainDesigner().assess({"tech_name": "양자컴퓨팅", "industry_sector": "Quantum"}).output_doc
        assert out["template_key"] == "generic"
        assert len(out["table"]) == 6

    def test_our_position_input_overrides(self):
        out = ValueChainDesigner().assess({
            "tech_name": "스마트팜", "industry_sector": "SmartFarm",
            "our_position": {"1": "own", "2": "partial"},
        }).output_doc
        assert out["coverage"] == {"owned": 1, "partial": 1, "none": 4}


# ══════════════════════════════════════════════════════════════
# ⑤ PositioningScorer
# ══════════════════════════════════════════════════════════════
class TestPositioningScorer:
    def test_scorecard_and_options(self):
        sr = PositioningScorer().assess({
            "capabilities": CAPABILITIES, "trl": 5, "industry_sector": "스마트팜·농업기술",
            "tech_name": "스마트팜 AI", "partners": [],
        })
        out = sr.output_doc
        assert len(out["scorecard_table"]) == 5
        assert len(out["comparison_table"]) == 3
        assert {r["옵션"] for r in out["comparison_table"]} == {"직접 사업화", "라이선싱", "JV(공동투자·공동개발)"}
        for row in out["comparison_table"]:
            assert {"초기투자", "회수기간", "통제권", "상방", "실행 난이도", "필요 파트너"} <= set(row)
        assert out["recommendation"]["primary"]["rationale"]

    def test_license_for_strong_ip_weak_team(self):
        out = PositioningScorer().assess({
            "capabilities": {"ip_strength_score": 85, "team_commercialization_capability": 2,
                             "capital_level": 1, "infra_level": 1},
            "trl": 5, "industry_sector": "스마트팜·농업기술", "tech_name": "스마트팜 AI",
        }).output_doc
        assert out["recommendation"]["primary"]["family"] == "license"
        assert out["term_sheet"]["실시료 벤치마크(%)"]["typical"] == 4

    def test_direct_for_strong_team_high_trl(self):
        out = PositioningScorer().assess({
            "capabilities": {"ip_strength_score": 75, "team_commercialization_capability": 5,
                             "capital_level": 4, "infra_level": 4},
            "trl": 7, "valuation_usd": 8_000_000, "is_b2b": False,
            "industry_sector": "스마트팜·농업기술", "tech_name": "스마트팜 AI",
        }).output_doc
        assert out["recommendation"]["primary"]["family"] == "direct"
        assert out["recommendation"]["alternative"]["family"] in ("license", "jv")

    def test_partner_tier_a_raises_network_score(self):
        base = PositioningScorer().assess({
            "capabilities": {"ip_strength_score": 60}, "trl": 6, "tech_name": "x", "partners": [],
        }).output_doc
        boosted = PositioningScorer().assess({
            "capabilities": {"ip_strength_score": 60}, "trl": 6, "tech_name": "x",
            "partners": [{"tier": "A"}, {"tier": "A"}, {"tier": "B"}],
        }).output_doc
        net = lambda out: next(r["점수"] for r in out["scorecard_table"] if r["역량 축"] == "네트워크")
        assert net(boosted) > net(base)


# ══════════════════════════════════════════════════════════════
# 오케스트레이터
# ══════════════════════════════════════════════════════════════
class TestOrchestrator:
    def _run_all(self, tmp_path):
        store = TechRecordStore(tmp_path / "p.db")
        p = CommercializationPipeline("t1", store=store)
        p.run_all(
            until=5,
            inputs_by_step={
                1: {"tech_name": "스마트팜 수확량 예측", "patent_id": "KR10-2020-0001",
                    "patent_text": SAMPLE_PATENT, "industry_sector": "SmartFarm"},
                2: {"evidence": EVIDENCE},
                3: {"market_candidates": MARKET_CANDIDATES},
                4: {"owned_stages": [1, 2, 3]},
                5: {"capabilities": CAPABILITIES, "valuation_usd": 3_000_000},
            },
        )
        return p, store

    def test_full_run_offline(self, tmp_path):
        p, _ = self._run_all(tmp_path)
        rec = p.record
        assert rec.steps_done == [1, 2, 3, 4, 5]
        for step in range(1, 6):
            assert rec.step_results[str(step)]["decision"] in DECISIONS
        assert rec.pcml and rec.scr
        assert rec.pbe["problem"] != "원문에서 확인되지 않음 (N/A)"
        assert rec.pbe["effect"] != "원문에서 확인되지 않음 (N/A)"
        assert rec.trl["current"] >= 6
        assert rec.market_choice
        assert len(rec.market_candidates) == 3
        assert rec.value_chain["template_key"] == "smartfarm"
        assert rec.partners
        assert rec.positioning["recommendation"]["primary"]
        assert p.gate(1)["next"] == 2

    def test_market_step_marks_public_sources_and_ban(self, tmp_path):
        p = CommercializationPipeline("t2", store=TechRecordStore(tmp_path / "p2.db"))
        p.run_step(1, {"patent_text": SAMPLE_PATENT, "patent_id": "KR1", "industry_sector": "SmartFarm"})
        res = p.run_step(3, {"market_candidates": MARKET_CANDIDATES + [{
            "name": "유료DB 후보", "tam_usd": 1e8, "growth_rate_pct": 5,
            "sources": ["PitchBook"],
        }]})
        assert all("출처" in row and "추정 conf." in row for row in res.table)
        assert any("PitchBook" in w for w in res.warnings)

    def test_revise_stops_chain_without_evidence(self, tmp_path):
        p = CommercializationPipeline("t3", store=TechRecordStore(tmp_path / "p3.db"))
        p.run_all(until=5, inputs_by_step={
            1: {"patent_text": SAMPLE_PATENT, "patent_id": "KR1"},
            2: {},
            3: {"market_candidates": MARKET_CANDIDATES},
        })
        assert p.record.steps_done == [1, 2]
        assert p.record.step_results["2"]["decision"] == "Revise"
        assert len(p.record.step_results["2"]["gaps"]) >= 5

    def test_decide_persists_override(self, tmp_path):
        store = TechRecordStore(tmp_path / "p4.db")
        p = CommercializationPipeline("t4", store=store)
        p.run_step(1, {"patent_text": SAMPLE_PATENT, "patent_id": "KR1", "industry_sector": "SmartFarm"})
        d = p.decide(1, "Hold", "추가 검토", "user")
        assert d["choice"] == "Hold" and d["next"] == 1

        reloaded = CommercializationPipeline("t4", store=TechRecordStore(tmp_path / "p4.db"))
        assert reloaded.record.step_decision(1) == "Hold"
        assert reloaded.record.decisions[0]["basis"] == "추가 검토"

    def test_decide_requires_step_and_valid_choice(self, tmp_path):
        p = CommercializationPipeline("t5", store=TechRecordStore(tmp_path / "p5.db"))
        with pytest.raises(ValueError):
            p.decide(1, "Go")
        p.run_step(1, {"patent_text": SAMPLE_PATENT})
        with pytest.raises(ValueError):
            p.decide(1, "Kill")

    def test_step1_requires_patent_input(self, tmp_path):
        p = CommercializationPipeline("t6", store=TechRecordStore(tmp_path / "p6.db"))
        with pytest.raises(ValueError):
            p.run_step(1, {})

    def test_step3_single_candidate_gap(self, tmp_path):
        p = CommercializationPipeline("t7", store=TechRecordStore(tmp_path / "p7.db"))
        p.run_step(1, {"patent_text": SAMPLE_PATENT, "patent_id": "KR1"})
        res = p.run_step(3, {"market_candidates": [MARKET_CANDIDATES[0]]})
        assert any("후보 시장 1개" in g for g in res.gaps)

    def test_step3_public_source_enrichment(self, tmp_path, monkeypatch):
        import pipeline.connectors.market_connector as mc

        class _FakeMarket:
            def tam_estimate(self, sector, countries):
                return {"source": "World Bank (TAM 추정)", "methodology": "GDP×섹터지출",
                        "total_tam_usd": 123_456_789, "sector": sector}

        monkeypatch.setattr(mc, "MarketConnector", _FakeMarket)
        p = CommercializationPipeline("t9", store=TechRecordStore(tmp_path / "p9.db"))
        res = p.run_step(3, {
            "market_candidates": [{"name": "국내 온실", "growth_rate_pct": 10}],
            "use_public_sources": True, "target_countries": ["KOR"],
        })
        stored = p.record.market_candidates[0]
        assert stored["tam_usd"] == 123_456_789
        assert any(s["id"] == "worldbank" for s in stored["sources"])
        assert res.table[0]["TAM(USD)"] == 123_456_789
        assert res.details["public_source_lookup"]["attempted"] is True

    def test_step1_rule_mode_go_with_claims(self, tmp_path):
        p = CommercializationPipeline("t8", store=TechRecordStore(tmp_path / "p8.db"))
        res = p.run_step(1, {"patent_text": SAMPLE_PATENT, "patent_id": "KR10-2020-0001"})
        assert res.decision == "Go"
        assert len(res.table) >= 2
        assert res.details["pbe"]["source"]["problem"] == "원문 섹션"

    def test_extract_pbe_na_when_absent(self):
        pbe = extract_pbe("짧은 문서")
        assert pbe["problem"] == "원문에서 확인되지 않음 (N/A)"
        assert pbe["confidence"] == 0.0


# ══════════════════════════════════════════════════════════════
# 종합 리포트
# ══════════════════════════════════════════════════════════════
class TestReport:
    def test_markdown_has_five_steps(self, tmp_path):
        from pipeline.five_step_report import render_markdown
        p = CommercializationPipeline("r1", store=TechRecordStore(tmp_path / "r.db"))
        p.run_all(until=5, inputs_by_step={
            1: {"patent_text": SAMPLE_PATENT, "patent_id": "KR1", "industry_sector": "SmartFarm"},
            2: {"evidence": EVIDENCE},
            3: {"market_candidates": MARKET_CANDIDATES},
            4: {"owned_stages": [1, 2, 3]},
            5: {"capabilities": CAPABILITIES},
        })
        md = render_markdown(p.record)
        for label in ("① 특허 해부", "② 성능·신뢰성 검증", "③ 타깃 시장 선택",
                      "④ 밸류체인·협력사 설계", "⑤ 포지셔닝·라이선싱", "결정 요약", "다음 90일 과제"):
            assert label in md
        assert "| 단계 | 결정 |" in md

    def test_pdf_header(self, tmp_path):
        pytest.importorskip("reportlab")
        from pipeline.five_step_report import render_pdf_bytes
        p = CommercializationPipeline("r2", store=TechRecordStore(tmp_path / "r2.db"))
        p.run_step(1, {"patent_text": SAMPLE_PATENT, "patent_id": "KR1"})
        pdf = render_pdf_bytes(p.record)
        assert pdf.startswith(b"%PDF")
        assert len(pdf) > 1000


# ══════════════════════════════════════════════════════════════
# 지식 데이터 — 가격 정본·공개 출처·실제 파트너
# ══════════════════════════════════════════════════════════════
class TestKnowledgeData:
    def test_pricing_canonical_300k(self):
        from api.services import report_sources
        assert report_sources.subscription_price() == 300_000
        assert report_sources.pricing()["model"] == "subscription"

    def test_report_catalog_matches_defs_and_prices(self):
        from api.services import report_sources
        assert report_sources.validate() == []
        assert len(report_sources.reports()) == 9

    def test_market_sources_public_and_banned(self):
        ids = market_sources.source_ids()
        assert {"worldbank", "openalex", "ntis", "epo_ops", "kipris", "data_go_kr"} <= ids
        assert market_sources.is_banned("PitchBook") and market_sources.is_banned("IBISWorld")
        accepted, messages = market_sources.normalize_sources(["worldbank", "PitchBook", "알 수 없는 출처"])
        assert [s["id"] for s in accepted if s["allowed"]] == ["worldbank"]
        assert any("pitchbook" in m.lower() for m in messages)
        assert any("확인 필요" in m for m in messages)

    def test_partner_network_real_seed(self):
        assert partner_network.sector_key("SmartFarm") == "smartfarm"
        pool = partner_network.sector_pool("스마트팜·농업기술")
        assert any("aT" in p for p in pool) and any("KAASA" in p for p in pool)
        seed = partner_network.network_partners("SmartFarm")
        assert any(o["name"] == "농림축산식품부" for o in seed)
        assert all(o["source"] in ("보유 네트워크(시드)", "시장조사(경쟁사)") for o in seed)

    def test_ecosystem_matcher_prefers_real_network(self):
        out = EcosystemMatcher().assess({
            "tech_name": "스마트팜 AI", "industry_sector": "SmartFarm", "trl": 6,
            "commercialization_type": "startup", "partnership_goals": ["시장진입", "공동개발"],
        }).output_doc
        assert len(out["domain_partner_pool"]) > 0
        assert "partner_network" in out["partner_pool_source"]

    def test_value_chain_templates_cover_six_stages(self):
        from agents.base_agent import KNOWLEDGE_DIR
        import json
        kb = json.loads((KNOWLEDGE_DIR / "value_chain_templates.json").read_text(encoding="utf-8"))
        for key, tpl in kb["templates"].items():
            assert len(tpl["stages"]) == 6, key
            assert [s["no"] for s in tpl["stages"]] == [1, 2, 3, 4, 5, 6]


# ══════════════════════════════════════════════════════════════
# 인증 — Firebase + D12 보강
# ══════════════════════════════════════════════════════════════
class TestAuthHardening:
    def test_dev_mode_requires_explicit_flag(self, monkeypatch):
        from fastapi import HTTPException
        from api import auth

        monkeypatch.delenv("AUTH_DEV_MODE", raising=False)
        monkeypatch.delenv("AUTH_DISABLED", raising=False)
        monkeypatch.delenv("JWT_SECRET_KEY", raising=False)
        monkeypatch.delenv("ADMIN_API_KEY", raising=False)
        monkeypatch.delenv("FIREBASE_PROJECT_ID", raising=False)
        assert auth.auth_mode() == "unconfigured"
        with pytest.raises(HTTPException) as exc:
            auth.require_auth(None)
        assert exc.value.status_code == 503

    def test_explicit_dev_mode_passes(self, monkeypatch):
        from api import auth
        monkeypatch.setenv("AUTH_DEV_MODE", "1")
        monkeypatch.delenv("AUTH_DISABLED", raising=False)
        principal = auth.require_auth(None)
        assert principal["mode"] == "dev_mode"

    def test_disabled_flag_passes(self, monkeypatch):
        from api import auth
        monkeypatch.setenv("AUTH_DISABLED", "1")
        assert auth.auth_mode() == "disabled"
        assert auth.require_auth(None)["mode"] == "disabled"

    def test_jwt_configured_requires_valid_token(self, monkeypatch):
        from fastapi import HTTPException
        from api import auth
        monkeypatch.setenv("JWT_SECRET_KEY", "test-secret")
        monkeypatch.delenv("AUTH_DEV_MODE", raising=False)
        assert auth.auth_mode() == "configured"
        with pytest.raises(HTTPException) as exc:
            auth.require_auth(None)
        assert exc.value.status_code == 401

    def test_firebase_token_routing(self, monkeypatch):
        import base64
        import json
        from api import firebase_auth
        payload = base64.urlsafe_b64encode(json.dumps({
            "iss": "https://securetoken.google.com/demo", "sub": "uid1",
        }).encode()).decode().rstrip("=")
        token = f"header.{payload}.sig"
        assert firebase_auth.looks_like_firebase_token(token) is True
        assert firebase_auth.looks_like_firebase_token("a.b.c") is False
        monkeypatch.delenv("FIREBASE_PROJECT_ID", raising=False)
        assert firebase_auth.is_configured() is False
        with pytest.raises(firebase_auth.FirebaseAuthError) as exc:
            firebase_auth.verify_id_token(token)
        assert exc.value.code == "not_configured"

    def test_firestore_cache_offline_noop(self, monkeypatch):
        from api.services.firestore_cache import FirestoreCache
        monkeypatch.delenv("FIRESTORE_CACHE_ENABLED", raising=False)
        cache = FirestoreCache()
        assert cache.available is False
        assert cache.mirror_tech_record({"tech_id": "t1"}) is False
        assert cache.get_tech_record("t1") is None
