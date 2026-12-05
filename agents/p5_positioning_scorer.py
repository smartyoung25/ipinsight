"""P5 — 핵심역량 기반 포지셔닝·라이선싱(PositioningScorer).

설계: docs/FIVE_STEP_PIPELINE.md §3-4
핵심역량 5축 스코어카드로 G9 DealStructurer의 거래유형 추천에 "왜 이 유형인가"를 붙이고,
직접 사업화 vs 라이선싱 vs JV 비교표 + 권고 1안/대안 1안 + Term Sheet 초안을 낸다.
"""
from __future__ import annotations

from .base_agent import BaseAgent, StageResult
from .g9_deal_structurer import DealStructurer

_AXES = ("기술통제력(IP)", "팀 사업화 역량", "자본", "네트워크", "제조·운영 인프라")

# G9 7개 거래유형 → 5단계 사용자 선택 3안
_DEAL_FAMILY = {
    "license": "license",
    "transfer": "license",
    "joint_dev": "jv",
    "jv": "jv",
    "spinoff": "direct",
    "venture_client": "direct",
    "public_procurement": "direct",
}

_FAMILY_LABEL = {
    "direct": "직접 사업화",
    "license": "라이선싱",
    "jv": "JV(공동투자·공동개발)",
}

# 비교표에 쓸 대표 거래유형
_FAMILY_REPRESENTATIVE = {"direct": "spinoff", "license": "license", "jv": "jv"}


class PositioningScorer(BaseAgent):
    stage_id = "P5"
    stage_name = "핵심역량 기반 포지셔닝·라이선싱"

    def assess(self, input_data: dict) -> StageResult:
        """
        input_data:
          capabilities (dict) — ip_strength_score(0~100), team_commercialization_capability(1~5),
                                capital_level(1~5) | capital_krw, network_score(0~100), infra_level(1~5)
          trl, valuation_usd, is_b2b, corporate_customer_interest,
          industry_sector, tech_name, potential_partners, target_countries
          value_chain (dict, optional) — ④ 결과(Tier A 파트너 수 → 네트워크 점수)
          scr / pcml (dict, optional) — IP 강도 추정
        """
        d = dict(input_data)
        caps = d.get("capabilities") or {}
        axes, total = self._scorecard(caps, d)
        engine = self._engine_recommendation(d, axes)
        primary_family = _DEAL_FAMILY.get(engine.get("recommended", "license"), "license")
        alternative_family = self._alternative(primary_family, axes)
        comparison = self._comparison_table(d)
        gaps = self._gaps(axes, d)
        term_sheet = self._term_sheet(primary_family, d)
        score = self._score(total, gaps)
        gate = self._gate_from_score(score)
        confidence = self._confidence(caps, d)

        recommendation = {
            "primary": {
                "family": primary_family,
                "label": _FAMILY_LABEL[primary_family],
                "engine_deal": engine.get("recommended", ""),
                "engine_label": engine.get("engine_label", ""),
                "rationale": self._rationale(primary_family, axes, d, engine),
            },
            "alternative": {
                "family": alternative_family,
                "label": _FAMILY_LABEL[alternative_family],
                "when": self._alternative_when(alternative_family),
            },
        }
        summary = (
            f"핵심역량 {total:.0f}/100 — 권고 {_FAMILY_LABEL[primary_family]}"
            f"(대안 {_FAMILY_LABEL[alternative_family]}), Gap {len(gaps)}개"
        )
        output_doc = {
            "scorecard_table": axes,
            "capability_total": total,
            "comparison_table": comparison,
            "recommendation": recommendation,
            "deal_engine": engine,
            "term_sheet": term_sheet,
            "gaps": gaps,
            "summary": summary,
            "confidence": confidence,
            "positioning_score": score,
        }
        return StageResult(
            stage=self.stage_id,
            score=score,
            gate=gate,
            output_doc=output_doc,
            next_actions=self._next_actions(recommendation, gaps),
            warnings=([] if engine.get("recommended") else ["거래유형 엔진 추천 없음 — G9 규칙 폴백 사용"]),
        )

    # ── 스코어카드 ────────────────────────────────────────────
    def _scorecard(self, caps: dict, d: dict) -> tuple[list[dict], float]:
        ip = self._as_score(
            caps.get("ip_strength_score", caps.get("ip_strength")),
            fallback=self._ip_from_pcml(d),
        )
        team = self._as_level(caps.get("team_commercialization_capability", caps.get("team"))) * 20
        capital = self._capital_score(caps)
        network = self._network_score(caps, d)
        infra = self._as_level(caps.get("infra_level", caps.get("infrastructure"))) * 20

        values = [ip, team, capital, network, infra]
        rows = []
        for name, v in zip(_AXES, values):
            rows.append({
                "역량 축": name,
                "점수": round(v, 1),
                "수준": "강" if v >= 70 else "중" if v >= 45 else "약",
            })
        return rows, round(sum(values) / len(values), 1)

    def _as_score(self, value, fallback: float = 50.0) -> float:
        try:
            return max(0.0, min(100.0, float(value)))
        except (TypeError, ValueError):
            return fallback

    def _as_level(self, value, default: float = 3.0) -> float:
        try:
            return max(1.0, min(5.0, float(value)))
        except (TypeError, ValueError):
            return default

    def _capital_score(self, caps: dict) -> float:
        if caps.get("capital_level") is not None:
            return self._as_level(caps.get("capital_level")) * 20
        krw = caps.get("capital_krw")
        try:
            krw = float(krw)
        except (TypeError, ValueError):
            return 40.0
        if krw >= 1_000_000_000:
            return 100.0
        if krw >= 300_000_000:
            return 80.0
        if krw >= 100_000_000:
            return 60.0
        if krw >= 30_000_000:
            return 40.0
        return 20.0

    def _network_score(self, caps: dict, d: dict) -> float:
        if caps.get("network_score") is not None:
            return self._as_score(caps.get("network_score"), 40)
        partners = d.get("partners") or []
        tiers = [str(p.get("tier", "")).upper() for p in partners if isinstance(p, dict)]
        if tiers or partners:
            a = tiers.count("A")
            b = tiers.count("B")
            return min(100.0, 30.0 + a * 20.0 + b * 5.0 + (10.0 if not tiers else 0.0))
        return 30.0

    def _ip_from_pcml(self, d: dict) -> float:
        sv = ((d.get("pcml") or {}).get("shared_variables") or {})
        legal = sv.get("legal_status_score")
        try:
            return max(0.0, min(100.0, float(legal) * 100))
        except (TypeError, ValueError):
            pass
        gate = str((d.get("scr") or {}).get("scrReport", {}).get("mode", ""))
        return 50.0 if not gate else 50.0

    # ── G9 엔진 ───────────────────────────────────────────────
    def _engine_recommendation(self, d: dict, axes: list[dict]) -> dict:
        score_of = {r["역량 축"]: r["점수"] for r in axes}
        payload = {
            "tech_name": d.get("tech_name", ""),
            "industry_sector": d.get("industry_sector", ""),
            "trl": int(d.get("trl") or 5),
            "ip_strength_score": score_of.get("기술통제력(IP)", 50),
            "team_commercialization_capability": max(1.0, score_of.get("팀 사업화 역량", 60) / 20),
            "valuation_usd": d.get("valuation_usd", 0) or 0,
            "is_b2b": bool(d.get("is_b2b", True)),
            "corporate_customer_interest": bool(d.get("corporate_customer_interest", False)),
            "potential_partners": d.get("potential_partners") or [],
            "target_countries": d.get("target_countries") or [],
            "negotiation_terms": d.get("negotiation_terms") or [],
        }
        result = DealStructurer().assess(payload)
        rec = result.output_doc.get("deal_type_recommendation", {})
        return {
            "recommended": rec.get("recommended", ""),
            "engine_label": (rec.get("deal_info") or {}).get("name", ""),
            "engine_rationale": rec.get("rationale", ""),
            "engine_score": result.score,
        }

    # ── 비교표 ────────────────────────────────────────────────
    def _comparison_table(self, d: dict) -> list[dict]:
        deal_types = DealStructurer._DEAL_TYPES
        cases = {
            "direct": "spinoff",
            "license": "license",
            "jv": "jv",
        }
        rows = []
        for family, key in cases.items():
            info = deal_types.get(key, {})
            rows.append({
                "옵션": _FAMILY_LABEL[family],
                "초기투자": info.get("capital_required", "N/A"),
                "회수기간": f"{info.get('timeline_months', 'N/A')}개월",
                "통제권": info.get("control", "N/A"),
                "상방": info.get("upside", "N/A"),
                "실행 난이도": _difficulty(family),
                "필요 파트너": _partner_need(family),
                "적합 조건": info.get("best_for", ""),
            })
        return rows

    # ── 대안 ──────────────────────────────────────────────────
    def _alternative(self, primary: str, axes: list[dict]) -> str:
        score_of = {r["역량 축"]: r["점수"] for r in axes}
        ip = score_of.get("기술통제력(IP)", 50)
        team = score_of.get("팀 사업화 역량", 60)
        capital = score_of.get("자본", 40)
        network = score_of.get("네트워크", 30)
        if primary != "license" and ip >= 65 and (team <= 60 or capital <= 60):
            return "license"
        if primary != "direct" and team >= 70 and capital >= 60:
            return "direct"
        if primary != "jv" and network >= 50:
            return "jv"
        return {"direct": "license", "license": "jv", "jv": "direct"}[primary]

    def _alternative_when(self, family: str) -> str:
        return {
            "license": "자본·실행 인력이 부족하거나 IP 권리가 강할 때 — 초기 부담 없이 실시료 수익",
            "direct": "팀·자본이 준비되고 TRL 6 이상일 때 — 통제권과 상방을 가져감",
            "jv": "파트너의 시장·설비는 필요하나 IP는 지키고 싶을 때 — 공동출자·공동개발",
        }.get(family, "")

    # ── Gap ───────────────────────────────────────────────────
    def _gaps(self, axes: list[dict], d: dict) -> list[str]:
        score_of = {r["역량 축"]: r["점수"] for r in axes}
        trl = int(d.get("trl") or 0)
        gaps = []
        if trl and trl < 6:
            gaps.append(f"TRL {trl} — 실증 전 직접 사업화는 투자 부담이 큼")
        if score_of.get("자본", 0) <= 40:
            gaps.append("자본 역량 낮음 — 직접 사업화 시 외부 투자·정부지원 필요")
        if score_of.get("네트워크", 0) < 50:
            gaps.append("네트워크 약함 — Tier A 파트너·고객 접점 보강 필요")
        if score_of.get("기술통제력(IP)", 0) < 50:
            gaps.append("IP 강도 낮음 — 라이선싱 전 권리 보강(청구항·패밀리) 필요")
        if score_of.get("팀 사업화 역량", 0) <= 40:
            gaps.append("팀 사업화 역량 보통 이하 — 사업화 책임자·영업 인력 보강")
        return gaps

    # ── Term Sheet ────────────────────────────────────────────
    def _term_sheet(self, family: str, d: dict) -> dict:
        royalty_kb = self._load_knowledge("royalty_benchmarks.json")
        sector = str(d.get("industry_sector") or "")
        bench = next(
            (i for i in royalty_kb.get("industries", []) if sector and sector.split("·")[0] in i.get("sector", "")),
            {"royalty_rate_pct": {"min": 2, "typical": 4, "max": 8},
             "upfront_fee_usd": {"min": 30000, "typical": 100000, "max": 500000},
             "license_type": "비독점"},
        )
        royalty = bench.get("royalty_rate_pct", {}).get("typical", 4)
        upfront = bench.get("upfront_fee_usd", {}).get("typical", 100000)
        base = {
            "적용 거래유형": _FAMILY_LABEL[family],
            "대상 기술": d.get("tech_name", ""),
            "대상 시장": d.get("market_choice") or d.get("target_market", ""),
            "실시료 벤치마크(%)": bench.get("royalty_rate_pct", {}),
            "선급금 벤치마크(USD)": bench.get("upfront_fee_usd", {}),
            "독점 여부 제안": bench.get("license_type", ""),
            "출처": "knowledge/royalty_benchmarks.json (AUTM·IPO 2024-2025)",
        }
        if family == "license":
            base.update({
                "핵심 조건": [
                    f"러닝 실시료 {royalty}% (범위 {bench['royalty_rate_pct'].get('min', 2)}~{bench['royalty_rate_pct'].get('max', 8)}%)",
                    f"선급금 USD {upfront:,} (협상 전 확인 필요)",
                    "마일스톤: PoC 완료 → 상용 계약 → 연간 판매액 기준 실시료",
                    "개량기술 귀속·재실시권(서브라이선스) 조항 명시",
                ],
                "주의": "실시료·선급금은 벤치마크이며 실제 조건은 협상 결과 — 법무 검토 필요",
            })
        elif family == "jv":
            base.update({
                "핵심 조건": [
                    "출자 비율: IP 기여도 평가 후 협의(현금·기술 현물 분리)",
                    "이사회·의사결정: 기술 관련 사항은 IP 보유측 동의권",
                    "IP 귀속: 기존 IP는 보유, JV 신규 IP는 공동 소유 원칙",
                    "탈퇴·청산 조항: 기술 회수권(exit) 명시",
                ],
                "주의": "JV는 설립·세무·독점규제 검토가 필요 — 후보 파트너 실사 선행",
            })
        else:
            base.update({
                "핵심 조건": [
                    "직접 사업화 — Term Sheet 대신 투자·PoC 계약 조건",
                    "벤처 클라이언트: PoC 비용 고객 부담 + ROFR(우선구매권) 구조 검토",
                    "지분 희석 없이 매출·레퍼런스 확보 우선",
                    "IP 귀속: 자사 보유, 고객에는 사내 사용권만 부여",
                ],
                "주의": "초기 투자·인력 계획과 자금조달 일정을 먼저 확정",
            })
        return base

    # ── 점수·신뢰도·요약 ──────────────────────────────────────
    def _score(self, total: float, gaps: list[str]) -> float:
        return round(max(0.0, min(100.0, total - len(gaps) * 4.0)), 1)

    def _confidence(self, caps: dict, d: dict) -> float:
        c = 0.45
        c += 0.1 if caps.get("ip_strength_score") is not None else 0
        c += 0.1 if caps.get("team_commercialization_capability") is not None else 0
        c += 0.1 if (caps.get("capital_level") is not None or caps.get("capital_krw") is not None) else 0
        c += 0.1 if d.get("partners") else 0
        return round(min(c, 0.85), 2)

    def _rationale(self, family: str, axes: list[dict], d: dict, engine: dict) -> list[str]:
        score_of = {r["역량 축"]: r["점수"] for r in axes}
        lines = [
            f"IP 통제력 {score_of.get('기술통제력(IP)', 0):.0f}/100 · 팀 역량 {score_of.get('팀 사업화 역량', 0):.0f}/100 · "
            f"자본 {score_of.get('자본', 0):.0f}/100 · 네트워크 {score_of.get('네트워크', 0):.0f}/100 · "
            f"인프라 {score_of.get('제조·운영 인프라', 0):.0f}/100",
            f"TRL {d.get('trl', 'N/A')} · G9 엔진 추천 {engine.get('engine_label') or engine.get('recommended') or 'N/A'}",
        ]
        if engine.get("engine_rationale"):
            lines.append(f"엔진 근거: {engine['engine_rationale']}")
        lines.append({
            "direct": "직접 사업화를 권고 — 통제권·상방이 크고, 보유 역량으로 실행 가능한 구간입니다.",
            "license": "라이선싱을 권고 — IP는 강하지만 자본·실행 역량 부담을 파트너에게 넘기는 편이 빠릅니다.",
            "jv": "JV를 권고 — 시장·설비는 파트너가, IP 통제는 우리가 가져가는 구조가 적합합니다.",
        }[family])
        return lines

    def _next_actions(self, recommendation: dict, gaps: list[str]) -> list[str]:
        primary = recommendation.get("primary") or {}
        alt = recommendation.get("alternative") or {}
        actions = [
            f"{primary.get('label', '권고안')} 실행 조건 확정 — 자본·파트너·일정",
            f"대안 {alt.get('label', '')} 시나리오 비교 메모 작성",
        ]
        if gaps:
            actions.append(f"우선 보완: {gaps[0]}")
        actions.append("R7 라이선스·기술이전 준비도 보고서와 Term Sheet 법무 검토")
        return actions


def _difficulty(family: str) -> str:
    return {"direct": "높음", "license": "낮음", "jv": "중간"}[family]


def _partner_need(family: str) -> str:
    return {
        "direct": "고객·판로(벤처 클라이언트), 투자자",
        "license": "라이선시(제조·판매 기업)",
        "jv": "공동출자 파트너, 현지 법인",
    }[family]
