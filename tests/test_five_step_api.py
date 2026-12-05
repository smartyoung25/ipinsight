"""5단계 파이프라인 API 통합 테스트 — /v1/pipeline 6종.

각 테스트는 임시 SQLite(PIPELINE_DB_PATH)를 써서 추적 DB를 더럽히지 않는다.
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

import pytest

PATENT = """발명의 명칭: 스마트팜 수확량 예측 시스템
【배경기술】 기상청 예보와 경험적 판단에 의존하여 수확량 예측 오차가 컸다.
【해결하려는 과제】 온실 환경 데이터를 실시간 수집·분석하여 예측 오차를 줄인다.
【과제의 해결 수단】 온실 내부의 온도·습도를 측정하는 센서부; 시계열 데이터를 예측모델에 입력하여 수확량을 산출하는 예측부; 및 결과를 농가 단말로 전송하는 통신부를 포함한다.
【발명의 효과】 수확량 예측 오차를 평균 17.8% 이내로 감소시킨다.
청구항 1. 온실 내부의 온도, 습도 및 이산화탄소 농도를 측정하는 센서부; 상기 센서부로부터 수집된 시계열 데이터를 기 학습된 예측 모델에 입력하여 수확량을 산출하는 예측부; 및 상기 산출된 수확량 정보를 농가 단말로 전송하는 통신부; 를 포함하는 스마트팜 수확량 예측 시스템.
청구항 2. 제1항에 있어서, 상기 예측부는 딥러닝 모델을 이용하는 것을 특징으로 하는 스마트팜 수확량 예측 시스템.
"""

EVIDENCE = [{
    "type": "시험성적서",
    "title": "수확량 예측 성능시험",
    "issuer": "한국산업기술시험원(KTL)",
    "issued_at": "2026-03-10",
    "metrics": [{"name": "MAPE", "value": 17.8, "unit": "%", "condition": "25℃·60%RH"}],
    "standard": "KS X 0000",
    "reproducibility": "3회 반복",
}]

CANDIDATES = [
    {"name": "국내 온실", "tam_usd": 1_200_000_000, "sam_usd": 300_000_000, "som_usd": 20_000_000,
     "growth_rate_pct": 12, "competitors": ["Priva"], "entry_barriers": ["데이터"],
     "regulation": "낮음", "profitability": "GM 55%", "sources": ["worldbank", "kosis"]},
    {"name": "동남아 온실", "tam_usd": 500_000_000, "sam_usd": 100_000_000, "som_usd": 8_000_000,
     "growth_rate_pct": 18, "competitors": ["Priva"], "entry_barriers": ["유통"],
     "regulation": "중간", "profitability": "GM 45%", "sources": ["ntis"]},
    {"name": "국내 노지", "tam_usd": 2_000_000_000, "sam_usd": 200_000_000, "som_usd": 10_000_000,
     "growth_rate_pct": 7, "competitors": ["A", "B"], "entry_barriers": ["장비"],
     "regulation": "낮음", "profitability": "GM 35%", "sources": ["data_go_kr"]},
]


@pytest.fixture
def db(monkeypatch, tmp_path):
    monkeypatch.setenv("PIPELINE_DB_PATH", str(tmp_path / "pipeline.db"))
    return tmp_path / "pipeline.db"


def _create(client, name="테스트 기술", tech_id=None):
    payload = {
        "tech_name": name,
        "patent_id": "KR10-2020-0001",
        "patent_text": PATENT,
        "industry_sector": "SmartFarm",
    }
    if tech_id:
        payload["tech_id"] = tech_id
    r = client.post("/v1/pipeline/techs", json=payload)
    assert r.status_code == 200, r.text
    return r.json()["tech_id"]


def _step(client, tech_id, step, inputs=None):
    return client.post(f"/v1/pipeline/{tech_id}/step/{step}", json={"inputs": inputs or {}})


class TestTechRegistration:
    def test_create_and_get(self, client, db):
        tech_id = _create(client, tech_id="tech_api_1")
        assert tech_id == "tech_api_1"
        r = client.get(f"/v1/pipeline/{tech_id}")
        assert r.status_code == 200
        rec = r.json()["record"]
        assert rec["tech_id"] == tech_id
        assert rec["patent_id"] == "KR10-2020-0001"
        assert r.json()["step_map"]["5"]["label"] == "⑤ 포지셔닝·라이선싱"

    def test_duplicate_409(self, client, db):
        _create(client, tech_id="dup1")
        r = client.post("/v1/pipeline/techs", json={"tech_id": "dup1", "tech_name": "x"})
        assert r.status_code == 409

    def test_empty_payload_422(self, client, db):
        r = client.post("/v1/pipeline/techs", json={})
        assert r.status_code == 422

    def test_unknown_tech_404(self, client, db):
        assert client.get("/v1/pipeline/nope").status_code == 404

    def test_list_techs(self, client, db):
        _create(client, tech_id="list1")
        body = client.get("/v1/pipeline/techs").json()
        assert any(t["tech_id"] == "list1" for t in body["techs"])


class TestSteps:
    def test_post_blocked_without_auth_config(self, client, db, monkeypatch):
        """D12 보강 — 키 미설정 시 POST는 503(무조건 admin 통과 없음)."""
        for key in ("AUTH_DEV_MODE", "AUTH_DISABLED", "JWT_SECRET_KEY", "ADMIN_API_KEY", "FIREBASE_PROJECT_ID"):
            monkeypatch.delenv(key, raising=False)
        r = client.post("/v1/pipeline/techs", json={"tech_name": "x"})
        assert r.status_code == 503

    def test_step1_patent_dissect(self, client, db):
        tech_id = _create(client)
        r = _step(client, tech_id, 1)
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["decision"] in ("Go", "Hold", "Revise")
        assert body["table"] and "청구항" in body["table"][0]
        assert body["details"]["pbe"]["solution"]
        assert body["record"]["steps_done"] == [1]

    def test_step2_without_evidence_revise(self, client, db):
        tech_id = _create(client)
        _step(client, tech_id, 1)
        r = _step(client, tech_id, 2, {"evidence": []})
        assert r.status_code == 200
        body = r.json()
        assert body["decision"] == "Revise"
        assert len(body["gaps"]) >= 5
        assert body["details"]["trl"]["current"] <= 3

    def test_step2_with_evidence(self, client, db):
        tech_id = _create(client)
        _step(client, tech_id, 1)
        r = _step(client, tech_id, 2, {"evidence": EVIDENCE})
        body = r.json()
        assert body["decision"] in ("Go", "Hold")
        assert body["details"]["trl"]["current"] >= 4
        assert body["table"]

    def test_step3_market_comparison(self, client, db):
        tech_id = _create(client)
        _step(client, tech_id, 1)
        r = _step(client, tech_id, 3, {"market_candidates": CANDIDATES})
        body = r.json()
        assert len(body["table"]) == 3
        assert body["details"]["recommended"]
        assert body["record"]["market_choice"]
        assert "출처" in body["table"][0]

    def test_step4_value_chain(self, client, db):
        tech_id = _create(client)
        _step(client, tech_id, 1)
        r = _step(client, tech_id, 4, {"owned_stages": [1, 2, 3]})
        body = r.json()
        assert len(body["table"]) == 6
        assert body["details"]["template_key"] == "smartfarm"
        assert body["details"]["tier_a"]

    def test_step5_positioning(self, client, db):
        tech_id = _create(client)
        _step(client, tech_id, 1)
        _step(client, tech_id, 2, {"evidence": EVIDENCE})
        _step(client, tech_id, 4, {"owned_stages": [1, 2, 3]})
        r = _step(client, tech_id, 5, {
            "capabilities": {"ip_strength_score": 72, "team_commercialization_capability": 3,
                             "capital_level": 2, "infra_level": 2},
        })
        body = r.json()
        assert len(body["table"]) == 3
        assert body["details"]["recommendation"]["primary"]["label"]
        assert body["details"]["term_sheet"]["적용 거래유형"]

    def test_invalid_step_422(self, client, db):
        tech_id = _create(client)
        assert _step(client, tech_id, 6).status_code == 422
        assert _step(client, tech_id, 0).status_code == 422

    def test_step_unknown_tech_404(self, client, db):
        assert _step(client, "nope", 1).status_code == 404

    def test_step1_without_patent_422(self, client, db):
        tech_id = _create(client, tech_id="empty1")
        # 등록 시 원문이 있으므로, 원문 없는 레코드를 별도로 만든다
        r = client.post("/v1/pipeline/techs", json={"tech_id": "empty2", "tech_name": "이름만"})
        assert r.status_code == 200
        assert _step(client, "empty2", 1).status_code == 422


class TestDecision:
    def test_record_decision_and_gate(self, client, db):
        tech_id = _create(client)
        _step(client, tech_id, 1)
        r = client.post(f"/v1/pipeline/{tech_id}/step/1/decision",
                        json={"choice": "Hold", "basis": "청구항 보강 필요", "by": "user"})
        assert r.status_code == 200
        body = r.json()
        assert body["decision"]["choice"] == "Hold"
        assert body["gate"]["next"] == 1
        assert body["decisions"][-1]["basis"] == "청구항 보강 필요"

        rec = client.get(f"/v1/pipeline/{tech_id}").json()["record"]
        assert rec["step_results"]["1"]["decision"] == "Hold"
        assert rec["step_results"]["1"]["decision_override"] is True

    def test_invalid_choice_422(self, client, db):
        tech_id = _create(client)
        _step(client, tech_id, 1)
        r = client.post(f"/v1/pipeline/{tech_id}/step/1/decision", json={"choice": "Kill"})
        assert r.status_code == 422

    def test_decision_before_run_422(self, client, db):
        tech_id = _create(client)
        r = client.post(f"/v1/pipeline/{tech_id}/step/2/decision", json={"choice": "Go"})
        assert r.status_code == 422


class TestReportAndEvidence:
    def test_report_requires_execution(self, client, db):
        tech_id = _create(client)
        assert client.get(f"/v1/pipeline/{tech_id}/report").status_code == 422

    def test_report_md(self, client, db):
        tech_id = _create(client)
        _step(client, tech_id, 1)
        _step(client, tech_id, 2, {"evidence": EVIDENCE})
        r = client.get(f"/v1/pipeline/{tech_id}/report?format=md")
        assert r.status_code == 200
        assert "text/markdown" in r.headers["content-type"]
        assert "5단계 사업화 종합 리포트" in r.text
        assert "① 특허 해부" in r.text and "② 성능·신뢰성 검증" in r.text

    def test_report_json(self, client, db):
        tech_id = _create(client)
        _step(client, tech_id, 1)
        body = client.get(f"/v1/pipeline/{tech_id}/report?format=json").json()
        assert body["tech_id"] == tech_id
        assert "report_md" in body and body["record"]["steps_done"] == [1]

    def test_report_pdf(self, client, db):
        pytest.importorskip("reportlab")
        tech_id = _create(client)
        _step(client, tech_id, 1)
        r = client.get(f"/v1/pipeline/{tech_id}/report?format=pdf")
        assert r.status_code == 200
        assert r.headers["content-type"] == "application/pdf"
        assert r.content.startswith(b"%PDF")

    def test_upload_evidence_txt(self, client, db):
        tech_id = _create(client)
        r = client.post(
            f"/v1/pipeline/{tech_id}/evidence",
            files={"file": ("성능시험.txt", "MAPE 17.8% (25℃, 60%RH), KTL 시험성적서".encode("utf-8"), "text/plain")},
            data={"type": "시험성적서", "title": "성능시험 결과", "issuer": "KTL"},
        )
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["evidence_count"] == 1
        assert body["item"]["title"] == "성능시험 결과"

        rec = client.get(f"/v1/pipeline/{tech_id}").json()["record"]
        assert len(rec["evidence"]) == 1

    def test_upload_unsupported_415(self, client, db):
        tech_id = _create(client)
        r = client.post(
            f"/v1/pipeline/{tech_id}/evidence",
            files={"file": ("malware.exe", b"MZ", "application/octet-stream")},
        )
        assert r.status_code == 415

    def test_upload_unknown_tech_404(self, client, db):
        r = client.post(
            "/v1/pipeline/nope/evidence",
            files={"file": ("a.txt", b"hello", "text/plain")},
        )
        assert r.status_code == 404
