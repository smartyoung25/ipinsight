"""5단계 기술사업화 파이프라인 오케스트레이터.

설계: docs/FIVE_STEP_PIPELINE.md §3-1
  ① 특허 해부 → ② 성능·신뢰성 검증 → ③ 타깃 시장 선택 → ④ 밸류체인·협력사 설계
  → ⑤ 포지셔닝·라이선싱

기존 G0~G10 에이전트를 재사용하고, 누적 레코드(TechRecord)로 단계 간 입력을 넘긴다.
게이트는 Go / Hold / Revise 3종만 사용한다(Kill 없음).
외부 LLM 키가 없어도 규칙 폴백으로 끝까지 실행된다.
"""
from __future__ import annotations

import re
from datetime import datetime

from agents.g3_market_scanner import MarketScanner
from agents.p2_performance_dossier import PerformanceDossier
from agents.p4_value_chain_designer import ValueChainDesigner
from agents.p5_positioning_scorer import PositioningScorer
from agents.pcml_agent import PCMLAgent
from agents.screening_agent import ScreeningAgent
from pipeline import market_sources as market_sources
from pipeline.tech_record import (
    DECISIONS,
    STEP_LABELS,
    STEP_NAMES,
    StepResult,
    TechRecord,
    TechRecordStore,
    gate_next_step,
)

_PBE_SECTIONS = {
    "problem": [
        r"【?\s*(?:해결하려는\s*과제|해결하고자\s*하는\s*과제|해결하고자\s*하는\s*문제|과제)\s*】?\s*[:：]?",
        r"【?\s*배경기술\s*】?\s*[:：]?",
    ],
    "solution": [
        r"【?\s*(?:과제의\s*해결\s*수단|해결\s*수단|발명의\s*구성)\s*】?\s*[:：]?",
        r"【?\s*(?:발명의\s*상세한\s*설명)\s*】?\s*[:：]?",
    ],
    "effect": [
        r"【?\s*(?:발명의\s*효과|기대\s*효과|효과)\s*】?\s*[:：]?",
    ],
}

_SECTION_BOUNDARY = re.compile(r"【[^】]{1,20}】|(?:청구항|claim)\s*\d+[.）]")


def _section_text(text: str, patterns: list[str], limit: int = 400) -> str:
    for pat in patterns:
        m = re.search(pat, text, re.IGNORECASE)
        if not m:
            continue
        rest = text[m.end():]
        boundary = _SECTION_BOUNDARY.search(rest)
        chunk = rest[:boundary.start()] if boundary else rest
        chunk = re.sub(r"\s+", " ", chunk).strip(" ：:\n\t-")
        if chunk:
            return chunk[:limit]
    return ""


def extract_pbe(patent_text: str, pcml: dict | None = None, scr: dict | None = None) -> dict:
    """특허 원문에서 문제–해결–효과(PBE)를 뽑는다. 없으면 N/A(원문 근거 원칙)."""
    text = patent_text or ""
    problem = _section_text(text, _PBE_SECTIONS["problem"])
    solution = _section_text(text, _PBE_SECTIONS["solution"])
    effect = _section_text(text, _PBE_SECTIONS["effect"])

    sources = {}
    for key, value in (("problem", problem), ("solution", solution), ("effect", effect)):
        sources[key] = "원문 섹션" if value else ""

    tech_layer = (pcml or {}).get("tech_graph_layer") or {}
    claims = tech_layer.get("claims") or []
    if not solution and claims:
        independent = next((c for c in claims if c.get("claim_type") == "independent"), claims[0])
        solution = str(independent.get("claim_text", ""))[:400]
        sources["solution"] = "청구항 1"

    if not problem:
        tech_sum = ((scr or {}).get("scrReport") or {}).get("technicalSummary") or {}
        candidate = str(tech_sum.get("technicalProblem") or "")
        if candidate and "LLM 없이" not in candidate and "미평가" not in candidate:
            problem = candidate
            sources["problem"] = "SCR 요약"

    pbe = {
        "problem": problem or "원문에서 확인되지 않음 (N/A)",
        "solution": solution or "원문에서 확인되지 않음 (N/A)",
        "effect": effect or "원문에서 확인되지 않음 (N/A)",
        "source": sources,
    }
    pbe["table"] = [
        {"구분": "문제(Problem)", "내용": pbe["problem"], "근거": sources["problem"] or "N/A"},
        {"구분": "해결(Solution)", "내용": pbe["solution"], "근거": sources["solution"] or "N/A"},
        {"구분": "효과(Effect)", "내용": pbe["effect"], "근거": sources["effect"] or "N/A"},
    ]
    pbe["confidence"] = round(
        sum(1 for k in ("problem", "solution", "effect") if sources.get(k)) / 3, 2
    )
    return pbe


class CommercializationPipeline:
    """5단계 사업화 파이프라인 — 단일 단계 재실행과 전체 실행을 모두 지원."""

    STEPS = STEP_NAMES

    def __init__(self, tech_id: str, store: TechRecordStore | None = None, db_path=None):
        self.tech_id = tech_id
        self.store = store or TechRecordStore(db_path)
        existing = self.store.get(tech_id)
        if existing is None:
            self.record = TechRecord(tech_id=tech_id)
            self.store.save(self.record)
        else:
            self.record = existing

    # ── 실행 ──────────────────────────────────────────────────
    def run_step(self, step: int, inputs: dict | None = None) -> StepResult:
        if step not in self.STEPS:
            raise ValueError(f"단계는 1~5 사이여야 합니다: {step}")
        d = dict(inputs or {})
        handler = {
            1: self._step1_patent_dissect,
            2: self._step2_performance_proof,
            3: self._step3_market_select,
            4: self._step4_value_chain,
            5: self._step5_positioning,
        }[step]
        result = handler(d)
        result.step = step
        result.step_name = self.STEPS[step]
        result.step_label = STEP_LABELS[step]
        if result.decision not in DECISIONS:
            result.decision = "Hold"
        self.record.mark_step(step, result)
        self.store.save_step_result(self.tech_id, result)
        self.store.save(self.record)
        return result

    def run_all(
        self,
        record: TechRecord | None = None,
        until: int = 5,
        inputs_by_step: dict[int, dict] | None = None,
        stop_on_revise: bool = True,
    ) -> TechRecord:
        """1→until 순차 실행. Revise(재료 보강 필요)면 그 단계에서 멈춘다."""
        if record is not None:
            self.record = record
            self.store.save(self.record)
        inputs_by_step = inputs_by_step or {}
        for step in range(1, min(max(until, 1), 5) + 1):
            result = self.run_step(step, inputs_by_step.get(step, {}))
            if result.decision == "Revise" and stop_on_revise:
                break
        return self.record

    # ── 게이트 ────────────────────────────────────────────────
    def gate(self, step: int) -> dict:
        stored = self.record.step_results.get(str(step)) or {}
        if not stored:
            return {"step": step, "decision": "Hold", "reason": ["단계 미실행"], "next": step}
        decision = stored.get("decision", "Hold")
        reason = list(stored.get("gaps") or [])[:3] or [stored.get("summary", "")]
        return {
            "step": step,
            "decision": decision,
            "reason": reason,
            "next": gate_next_step(step, decision),
        }

    def decide(self, step: int, choice: str, basis: str = "", by: str = "user") -> dict:
        if step not in self.STEPS:
            raise ValueError(f"단계는 1~5 사이여야 합니다: {step}")
        if choice not in DECISIONS:
            raise ValueError(f"결정은 {', '.join(DECISIONS)} 중 하나여야 합니다: {choice}")
        if str(step) not in self.record.step_results:
            raise ValueError(f"{step}단계를 먼저 실행해야 결정을 기록할 수 있습니다.")

        decision = self.store.add_decision(self.tech_id, step, choice, basis, by)
        self.record.decisions.append(decision)
        stored = self.record.step_results[str(step)]
        stored["decision"] = choice
        stored["decision_override"] = True
        if basis:
            stored.setdefault("details", {})["decision_basis"] = basis
        self.store.save_step_result(self.tech_id, stored)
        self.record.updated_at = datetime.now().astimezone().isoformat(timespec="seconds")
        self.store.save(self.record)
        return {**decision, "next": gate_next_step(step, choice)}

    # ── ① 특허 해부 ───────────────────────────────────────────
    def _step1_patent_dissect(self, d: dict) -> StepResult:
        patent_text = str(d.get("patent_text") or self.record.patent_text or "").strip()
        patent_id = str(d.get("patent_id") or self.record.patent_id or "").strip()
        tech_name = str(d.get("tech_name") or self.record.tech_name or "")
        if d.get("industry_sector"):
            self.record.industry_sector = str(d["industry_sector"])

        if not patent_text and patent_id:
            patent_text = self._fetch_patent_text(patent_id)
        if not patent_text and not patent_id:
            raise ValueError("patent_text 또는 patent_id 중 하나는 필수입니다.")
        if not patent_text:
            patent_text = f"Patent: {patent_id}"  # 원문 미확보 — 구조 분석 불가로 표시

        tech_id = self.tech_id
        pcml_sr = PCMLAgent().assess({
            "tech_id": tech_id,
            "patent_id": patent_id,
            "patent_text": patent_text,
            "input_mode": "full_spec" if len(patent_text) > 200 else "claim_only",
        })
        pcml = pcml_sr.output_doc
        scr_sr = ScreeningAgent().assess({
            "tech_id": tech_id,
            "pcml_result": pcml,
            "scope": str(d.get("scope") or "basic"),
        })
        scr = scr_sr.output_doc
        pbe = extract_pbe(patent_text, pcml, scr)

        tech_layer = pcml.get("tech_graph_layer") or {}
        claims = tech_layer.get("claims") or []
        nodes = tech_layer.get("nodes") or []
        qc = pcml.get("qc") or {}
        release_status = (pcml.get("governance") or {}).get("release_status", "")
        gate_routing = (scr.get("scrReport") or {}).get("gateRouting") or {}
        hard_stops = [h for h in (scr.get("scrReport") or {}).get("hardStops", []) if h.get("detected")]

        table = []
        for cl in claims[:15]:
            cid = str(cl.get("claim_id", ""))
            comps = [n for n in nodes if str(n.get("source_span", "")) == cid]
            table.append({
                "청구항": cl.get("claim_no", cid),
                "유형": "독립항" if cl.get("claim_type") == "independent" else "종속항",
                "핵심 구성요소": ", ".join(str(n.get("label", "")) for n in comps[:5]) or "N/A",
                "구성요소 분류": ", ".join(
                    f"{n.get('label', '')}({n.get('element_class', '')})" for n in comps[:5]
                ) or "N/A",
                "근거": cid,
            })
        if not table:
            table = [{
                "청구항": "N/A",
                "유형": "N/A",
                "핵심 구성요소": "원문에서 청구항을 찾지 못함 (N/A)",
                "구성요소 분류": "N/A",
                "근거": "patent_text",
            }]

        gaps: list[str] = []
        for issue in qc.get("issues_list") or []:
            msg = issue.get("message") if isinstance(issue, dict) else str(issue)
            if msg:
                gaps.append(msg)
        gaps.extend(str(x) for x in (pcml.get("analysis_limits") or []) if x)
        # 해외출원 없음 등은 해부 자체를 막지 않는다 — 적격성 하드스톱만 Revise 사유
        blocking_stops = [
            h for h in hard_stops
            if any(k in str(h.get("id", "")) + str(h.get("label", "")) for k in ("101", "eligibility", "적격성"))
        ]
        gaps.extend(f"하드스톱(참고): {h.get('label', h.get('id', ''))}" for h in hard_stops)
        if not claims:
            gaps.append("청구항 구조 미확인 — 특허 원문(청구항 포함) 필요")

        if not claims and not nodes:
            decision = "Revise"
        elif blocking_stops:
            decision = "Revise"
        elif release_status == "blocked" or qc.get("qc_grade") == "D":
            decision = "Hold"
        else:
            decision = "Go"

        score = round(float(pcml_sr.score or 0), 1)
        confidence = round(float(qc.get("qc_confidence") or 0) / 100, 2)
        summary = (
            f"청구항 {len(claims)}개 · 구성요소 {len(nodes)}개 · QC {qc.get('qc_grade', 'N/A')}"
            f"({qc.get('qc_confidence', 0)}/100) · SCR 게이트 {gate_routing.get('gate', scr_sr.gate)}"
            + ("" if claims else " · 청구항 미확인")
        )
        warnings = list(pcml_sr.warnings) + list(scr_sr.warnings)
        if (scr.get("_fallback") or pcml.get("qc", {}).get("issues_list")):
            warnings.append("LLM 미설정 — 신규성·진보성은 규칙 기반 참고값입니다.")

        self.record.patent_id = patent_id
        self.record.patent_text = patent_text
        self.record.tech_name = tech_name or patent_id
        self.record.pcml = pcml
        self.record.scr = scr
        self.record.pbe = pbe

        return StepResult(
            step=1,
            step_name=self.STEPS[1],
            decision=decision,
            summary=summary,
            table=table,
            evidence=[
                {"type": "특허 원문", "title": patent_id or "직접 입력", "chars": len(patent_text)},
                {"type": "PCML", "title": "6계층 구조", "qc_grade": qc.get("qc_grade", "")},
            ],
            confidence=confidence,
            gaps=list(dict.fromkeys(gaps)),
            next_actions=[
                "청구항·구성요소 트리 확인 후 필수/지원 구성요소 확정",
                "② 성능·신뢰성 증빙(시험성적서·인증서·현장시험) 수집",
                "R9 선행기술조사로 신규성 보강",
            ],
            score=score,
            warnings=list(dict.fromkeys(warnings)),
            details={
                "pbe": pbe,
                "pbe_table": pbe["table"],
                "qc": qc,
                "scr": {
                    "score": scr_sr.score,
                    "gate": scr_sr.gate,
                    "routing_gate": gate_routing.get("gate", ""),
                    "novelty": (scr.get("noveltyAnalysis") or {}).get("status", ""),
                    "inventive": (scr.get("inventiveStep") or {}).get("status", ""),
                    "white_space": scr.get("whiteSpace", []),
                    "fallback": bool(scr.get("_fallback")),
                },
                "release_status": release_status,
                "evidence_count": len(self.record.evidence),
            },
            raw={"patent_fetched": bool(patent_text and not patent_text.startswith("Patent: "))},
        )

    def _fetch_patent_text(self, patent_id: str) -> str:
        """특허번호로 원문 확보 시도(네트워크·키 없으면 빈 문자열)."""
        raw = None
        for name in ("kipris_connector", "google_patents_connector"):
            try:
                module = __import__(f"pipeline.connectors.{name}", fromlist=["*"])
                fetcher = getattr(module, f"fetch_from_{'kipris' if 'kipris' in name else 'google_patents'}")
                raw = fetcher(patent_id)
                if raw:
                    break
            except Exception:
                raw = None
        if not raw:
            return ""
        return " ".join(filter(None, [
            raw.get("title", ""),
            raw.get("abstract", ""),
            " ".join(raw.get("claims", [])),
        ]))

    # ── ② 성능·신뢰성 검증 ────────────────────────────────────
    def _step2_performance_proof(self, d: dict) -> StepResult:
        if d.get("evidence") is not None:
            evidence = [e for e in (d.get("evidence") or []) if isinstance(e, dict)]
        else:
            evidence = list(self.record.evidence)
        self.record.evidence = evidence

        dossier = PerformanceDossier()
        sr = dossier.assess({
            "evidence": evidence,
            "pcml": self.record.pcml or d.get("pcml") or {},
            "claimed_trl": d.get("claimed_trl") or 0,
            "target_trl": d.get("target_trl") or 8,
        })
        out = sr.output_doc
        trl = out["trl_assessment"]
        self.record.performance = {
            "metrics_table": out["metrics_table"],
            "claims_supported": out["claims_supported"],
            "reliability": out["reliability"],
            "coverage": out["coverage"],
            "evidence_ledger": out["evidence_ledger"],
            "summary": out["summary"],
        }
        self.record.trl = trl

        gaps = list(out["gaps"])
        if not evidence:
            decision = "Revise"
        elif trl["current"] < 4:
            decision = "Revise"
        elif trl["current"] < 6 or len(gaps) >= 4:
            decision = "Hold"
        else:
            decision = "Go"

        summary = out["summary"]
        if trl["current"] < trl["target"]:
            summary += f" · 목표 TRL {trl['target']}까지 {trl['gap']}단계"

        return StepResult(
            step=2,
            step_name=self.STEPS[2],
            decision=decision,
            summary=summary,
            table=out["metrics_table"],
            evidence=[
                {"type": e["type"], "title": e["title"], "issuer": e["issuer"], "date": e["issued_at"]}
                for e in out["evidence_ledger"]
            ],
            confidence=float(out.get("confidence") or (0.2 if not evidence else 0.5)),
            gaps=gaps,
            next_actions=list(sr.next_actions),
            score=float(sr.score or 0),
            warnings=list(sr.warnings),
            details={
                "reliability": out["reliability"],
                "claims_supported": out["claims_supported"],
                "trl": trl,
                "coverage": out["coverage"],
            },
        )

    # ── ③ 타깃 시장 선택 ──────────────────────────────────────
    def _step3_market_select(self, d: dict) -> StepResult:
        raw_candidates = d.get("market_candidates") or d.get("candidates") or self.record.market_candidates
        if not raw_candidates and (d.get("target_market") or d.get("tam_usd")):
            raw_candidates = [{
                "name": d.get("target_market") or "단일 후보 시장",
                "tam_usd": d.get("tam_usd", 0),
                "sam_usd": d.get("sam_usd", 0),
                "som_usd": d.get("som_usd", 0),
                "growth_rate_pct": d.get("growth_rate_pct", 0),
                "competitors": d.get("competitors", []),
                "entry_barriers": d.get("entry_barriers", []),
                "regulation": d.get("regulation", ""),
                "profitability": d.get("profitability", ""),
            }]
        candidates = [self._normalize_candidate(c, i) for i, c in enumerate(raw_candidates or [])]
        if not candidates:
            raise ValueError("후보 시장 2~3개(market_candidates)가 필요합니다.")

        # 공개 출처 보강(선택) — World Bank GDP×섹터지출로 TAM 상한 추정
        public_lookup: dict = {}
        if d.get("use_public_sources"):
            public_lookup = self._enrich_with_public_sources(candidates, d)

        rows: list[dict] = []
        stored: list[dict] = []
        analyses: dict[str, dict] = {}
        for cand in candidates:
            scanner = MarketScanner()
            sr = scanner.assess({
                "tech_name": self.record.tech_name or d.get("tech_name", ""),
                "target_market": cand["name"],
                "tam_usd": cand["tam_usd"],
                "sam_usd": cand["sam_usd"],
                "som_usd": cand["som_usd"],
                "growth_rate_pct": cand["growth_rate_pct"],
                "competitors": cand["competitors"],
                "entry_barriers": cand["entry_barriers"],
                "substitute_technologies": cand.get("substitute_technologies", []),
            })
            ma = sr.output_doc.get("market_analysis", {})
            rows.append({
                "후보 시장": cand["name"],
                "TAM(USD)": cand["tam_usd"],
                "SAM(USD)": cand["sam_usd"],
                "SOM(USD)": cand["som_usd"],
                "성장률(%)": cand["growth_rate_pct"],
                "경쟁자 수": len(cand["competitors"]),
                "진입장벽": ", ".join(cand["entry_barriers"][:3]) or "미기재",
                "규제": cand["regulation"] or "미기재",
                "수익성": cand["profitability"] or "미기재",
                "출처": market_sources.source_label(cand["sources"]),
                "추정 conf.": cand["confidence"],
                "점수": sr.score,
                "매력도(0~10)": ma.get("market_attractiveness_score", round(sr.score / 10, 1)),
            })
            enriched = {**cand, "score": sr.score, "gate": sr.gate}
            stored.append(enriched)
            analyses[cand["name"]] = {
                "score": sr.score,
                "gate": sr.gate,
                "market_analysis": ma,
                "porter_5_forces": sr.output_doc.get("porter_5_forces", {}),
            }

        best = max(stored, key=lambda x: (x["score"], x["tam_usd"]))
        recommended = best["name"]
        gaps: list[str] = []
        if len(candidates) < 2:
            gaps.append("후보 시장 1개 — 시장 간 비교가 불가")
        rejected: list[str] = []
        for cand in candidates:
            if not cand["tam_usd"]:
                gaps.append(f"{cand['name']}: TAM 미기재 (추정 근거 필요)")
            if not cand["growth_rate_pct"]:
                gaps.append(f"{cand['name']}: 성장률 미기재")
            if not cand["regulation"]:
                gaps.append(f"{cand['name']}: 규제 장벽 미기재")
            if not cand["sources"]:
                gaps.append(f"{cand['name']}: 출처 미기재 — WorldBank·KOSIS·NTIS 등 공개 출처 근거 필요")
            rejected.extend(cand["source_messages"])
        if best["score"] < 40:
            gaps.append("모든 후보 시장이 40점 미만 — ② 재료 보강 후 재검토(Revise)")

        if best["score"] >= 65:
            decision = "Go"
        elif best["score"] >= 40:
            decision = "Hold"
        else:
            decision = "Revise"

        choice = self.record.market_choice or recommended
        self.record.market_candidates = stored
        self.record.market_analysis = analyses
        self.record.market_choice = choice

        confidence = 0.5
        if len(candidates) >= 3:
            confidence += 0.1
        if all(c["tam_usd"] and c["growth_rate_pct"] for c in candidates):
            confidence += 0.1
        if candidates and all(c["sources"] for c in candidates):
            confidence += 0.1
        confidence = round(min(confidence, 0.8), 2)

        summary = (
            f"후보 {len(candidates)}개 비교 — 권고: {recommended}({best['score']}점), "
            f"확정: {choice}" + (f" · Gap {len(gaps)}개" if gaps else "")
        )
        return StepResult(
            step=3,
            step_name=self.STEPS[3],
            decision=decision,
            summary=summary,
            table=rows,
            evidence=[
                {"type": "시장 데이터", "title": c["name"], "source": "입력값(추정치 포함)", "score": c["score"]}
                for c in stored
            ],
            confidence=confidence,
            gaps=gaps,
            next_actions=[
                f"선택 시장({choice}) 고객 세그먼트·경쟁사 3곳 딥다이브",
                "④ 밸류체인에서 채울 조각과 파트너 후보 확정",
                "시장 수치는 공개 출처(WorldBank·NTIS·EPO)로 근거 보강",
            ],
            score=round(float(best["score"]), 1),
            warnings=list(dict.fromkeys(
                ["시장 수치는 공개 출처·입력값 기반 — 추정치는 (추정, conf.0.XX)로 표기"]
                + rejected
                + (["유료 시장 DB(PitchBook·IBISWorld)는 영구 제외 — 공개 출처로 대체"]
                   if rejected else [])
            )),
            details={
                "recommended": recommended,
                "choice": choice,
                "candidates": stored,
                "market_analysis": analyses,
                "allowed_sources": [s["id"] for s in market_sources.allowed_sources()],
                "public_source_lookup": public_lookup,
            },
        )

    def _enrich_with_public_sources(self, candidates: list[dict], d: dict) -> dict:
        """공개 출처(WorldBank)로 TAM 미기재 후보를 상한 추정으로 보강한다(실패 시 무해)."""
        sector_map = {
            "smartfarm": "agritech", "healthtech": "medical_device",
            "ai_software": "software_saas", "energy_cleantech": "energy",
        }
        countries = d.get("target_countries") or d.get("countries") or ["KOR"]
        try:
            from pipeline import partner_network as _pn
            from pipeline.connectors.market_connector import MarketConnector
            key = _pn.sector_key(d.get("industry_sector") or self.record.industry_sector or "") or "generic"
            estimate = MarketConnector().tam_estimate(sector_map.get(key, "default"), list(countries))
        except Exception as exc:
            return {"attempted": True, "error": f"{type(exc).__name__}: {str(exc)[:120]}"}

        total = float(estimate.get("total_tam_usd") or 0)
        if total <= 0:
            return {"attempted": True, "error": "TAM 산출값 없음", "source": estimate.get("source", "")}

        for cand in candidates:
            if cand["tam_usd"]:
                continue
            cand["tam_usd"] = total
            cand["sources"].append({
                "id": "worldbank", "name": "World Bank Open Data", "url": "https://data.worldbank.org",
                "metric": "GDP × 섹터지출비율 × 침투계수(상한 추정)", "access": "무료", "allowed": True,
            })
            cand["source_messages"].append("TAM은 World Bank GDP 기반 상한 추정 — 침투계수 가정 포함(conf.0.4)")
            cand["confidence"] = market_sources.confidence_for(cand["sources"], 2)
        return {"attempted": True, "source": estimate.get("source", "World Bank"),
                "methodology": estimate.get("methodology", ""), "total_tam_usd": total,
                "countries": list(countries), "sector": sector_map.get(key, "default")}

    def _normalize_candidate(self, c: dict, i: int) -> dict:
        c = c or {}
        name = str(c.get("name") or c.get("market") or c.get("target_market") or f"후보 시장 {i + 1}")
        sources, messages = market_sources.normalize_sources(c.get("sources") or c.get("source"))
        metrics_count = sum(1 for k in ("tam_usd", "sam_usd", "som_usd", "growth_rate_pct")
                            if c.get(k) or c.get(k.upper()))
        return {
            "name": name,
            "tam_usd": float(c.get("tam_usd") or c.get("TAM") or 0),
            "sam_usd": float(c.get("sam_usd") or c.get("SAM") or 0),
            "som_usd": float(c.get("som_usd") or c.get("SOM") or 0),
            "growth_rate_pct": float(c.get("growth_rate_pct") or c.get("growth") or 0),
            "competitors": list(c.get("competitors") or []),
            "entry_barriers": list(c.get("entry_barriers") or []),
            "regulation": str(c.get("regulation") or ""),
            "profitability": str(c.get("profitability") or c.get("gross_margin_pct") or ""),
            "substitute_technologies": list(c.get("substitute_technologies") or []),
            "sources": sources,
            "source_messages": messages,
            "confidence": market_sources.confidence_for(sources, metrics_count),
        }

    # ── ④ 밸류체인·협력사 설계 ────────────────────────────────
    def _step4_value_chain(self, d: dict) -> StepResult:
        trl_current = int((self.record.trl or {}).get("current") or d.get("trl") or 0)
        designer = ValueChainDesigner()
        sr = designer.assess({
            "tech_name": self.record.tech_name or d.get("tech_name", ""),
            "industry_sector": d.get("industry_sector") or self.record.industry_sector,
            "target_market": self.record.market_choice or d.get("target_market", ""),
            "tech_description": d.get("tech_description", ""),
            "patent_text": self.record.patent_text,
            "pcml": self.record.pcml,
            "trl": trl_current,
            "our_position": d.get("our_position") or (self.record.capabilities or {}).get("our_position"),
            "owned_stages": d.get("owned_stages"),
            "partial_stages": d.get("partial_stages"),
            "partners": d.get("existing_partners") or d.get("partners") or [],
        })
        out = sr.output_doc
        gaps = list(out["gaps"])
        self.record.value_chain = {
            "template_key": out["template_key"],
            "template_label": out["template_label"],
            "table": out["table"],
            "gaps": gaps,
            "coverage": out["coverage"],
            "position_basis": out["position_basis"],
            "summary": out["summary"],
        }
        self.record.partners = out["partners"]

        if len(gaps) <= 2:
            decision = "Go"
        elif len(gaps) <= 4:
            decision = "Hold"
        else:
            decision = "Revise"

        return StepResult(
            step=4,
            step_name=self.STEPS[4],
            decision=decision,
            summary=out["summary"],
            table=out["table"],
            evidence=[
                {"type": "파트너 후보", "title": p["name"], "tier": p["tier"], "source": p["source"]}
                for p in out["partners"][:20]
            ],
            confidence=float(out.get("confidence") or 0.45),
            gaps=gaps,
            next_actions=list(sr.next_actions),
            score=float(sr.score or 0),
            warnings=list(sr.warnings),
            details={
                "template_key": out["template_key"],
                "template_label": out["template_label"],
                "coverage": out["coverage"],
                "partners_count": len(out["partners"]),
                "tier_a": [p["name"] for p in out["partners"] if p["tier"] == "A"],
            },
        )

    # ── ⑤ 포지셔닝·라이선싱 ──────────────────────────────────
    def _step5_positioning(self, d: dict) -> StepResult:
        caps = dict(d.get("capabilities") or self.record.capabilities or {})
        trl_current = int((self.record.trl or {}).get("current") or d.get("trl") or 0)
        scorer = PositioningScorer()
        sr = scorer.assess({
            "capabilities": caps,
            "tech_name": self.record.tech_name or d.get("tech_name", ""),
            "industry_sector": d.get("industry_sector") or self.record.industry_sector,
            "trl": trl_current,
            "valuation_usd": d.get("valuation_usd") or caps.get("valuation_usd") or 0,
            "is_b2b": d.get("is_b2b", True),
            "corporate_customer_interest": d.get("corporate_customer_interest", False),
            "potential_partners": [p["name"] for p in self.record.partners if p.get("tier") in ("A", "B")][:5],
            "target_countries": d.get("target_countries") or [],
            "partners": self.record.partners,
            "pcml": self.record.pcml,
            "scr": self.record.scr,
            "market_choice": self.record.market_choice,
            "target_market": self.record.market_choice or d.get("target_market", ""),
        })
        out = sr.output_doc
        rec = out["recommendation"]["primary"]
        gaps = list(out["gaps"])
        capital = next((r["점수"] for r in out["scorecard_table"] if r["역량 축"] == "자본"), 0)
        if rec["family"] == "direct" and capital < 40 and trl_current < 6:
            gaps.append("직접 사업화 조건 미충족 — 자본·TRL 보강 전에는 라이선싱/JV 대안 우선")
        self.record.capabilities = caps
        self.record.positioning = out

        if sr.score >= 60 and rec["family"] == "direct" and capital < 40 and trl_current < 6:
            decision = "Hold"
        elif sr.score >= 60:
            decision = "Go"
        elif sr.score >= 40:
            decision = "Hold"
        else:
            decision = "Revise"

        return StepResult(
            step=5,
            step_name=self.STEPS[5],
            decision=decision,
            summary=out["summary"],
            table=out["comparison_table"],
            evidence=[
                {"type": "역량 축", "title": r["역량 축"], "score": r["점수"], "level": r["수준"]}
                for r in out["scorecard_table"]
            ],
            confidence=float(out.get("confidence") or 0.5),
            gaps=gaps,
            next_actions=list(sr.next_actions),
            score=float(sr.score or 0),
            warnings=list(sr.warnings),
            details={
                "scorecard": out["scorecard_table"],
                "capability_total": out["capability_total"],
                "recommendation": out["recommendation"],
                "term_sheet": out["term_sheet"],
                "deal_engine": out["deal_engine"],
            },
        )
