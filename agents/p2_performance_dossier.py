"""P2 — 성능·신뢰성 증빙 대장(PerformanceDossier).

설계: docs/FIVE_STEP_PIPELINE.md §3-2
기존 TRLAssessor는 "시험성적서가 있다"는 사실만 안다. 이 에이전트는
무엇을 얼마나·어떤 조건에서 검증했는지를 표 1장(증빙 대장)과 Gap 목록으로 만든다.
원문 근거 원칙: 증빙에 없는 지표는 만들지 않고, 없으면 N/A로 둔다.
"""
from __future__ import annotations

import re

from .base_agent import BaseAgent, StageResult
from .g2_trl_assessor import TRLAssessor

# 증빙 유형 → TRLAssessor가 인식하는 표준 명칭
_CANONICAL_TYPE = {
    "시험성적서": "시험성적서",
    "시험 성적서": "시험성적서",
    "성능평가": "성능평가 보고서",
    "성능평가서": "성능평가 보고서",
    "성능평가 보고서": "성능평가 보고서",
    "환경시험": "환경시험 결과",
    "환경시험 결과": "환경시험 결과",
    "프로토타입": "프로토타입",
    "시제품": "프로토타입",
    "시제품 보고서": "프로토타입",
    "현장시험": "파일럿 테스트 결과",
    "현장 테스트": "파일럿 테스트 결과",
    "파일럿": "파일럿 테스트 결과",
    "파일럿 테스트": "파일럿 테스트 결과",
    "인증서": "인증서",
    "인증": "인증서",
    "품질검사": "품질검사 결과",
    "매출": "매출 실적",
    "납품": "매출 실적",
    "논문": "학술논문",
    "학술논문": "학술논문",
    "실험": "실험 결과",
    "실험 결과": "실험 결과",
    "개념": "개념 보고서",
}

# 신뢰성 4종 — 설계안 "reliability: mtbf, 내구시험, 환경시험, 수명"
_RELIABILITY_PATTERNS = {
    "mtbf": ["mtbf", "평균고장간격", "평균 고장 간격", "고장률"],
    "durability": ["내구", "내구시험", "durability", "반복 하중", "피로시험"],
    "environmental": ["환경시험", "고온", "고습", "염수", "진동", "방수", "ip등급", "온도 사이클"],
    "lifetime": ["수명", "life test", "가속수명", "가속 수명", "내용연수"],
}

_STOPWORDS = {"상기", "포함", "하는", "되는", "위한", "관한", "및", "또는", "적어도", "하나"}


def _tokens(text: str) -> set[str]:
    """한국어/영문 혼용 텍스트의 비교용 토큰(2자 이상)."""
    parts = re.split(r"[^0-9A-Za-z가-힣]+", str(text or ""))
    return {p for p in parts if len(p) >= 2 and p not in _STOPWORDS}


def _text_of(ev: dict) -> str:
    metrics = ev.get("metrics") or []
    metric_text = " ".join(
        " ".join(str(m.get(k, "")) for k in ("name", "value", "unit", "condition"))
        if isinstance(m, dict) else str(m)
        for m in metrics
    )
    return " ".join(filter(None, [
        str(ev.get("type", "")),
        str(ev.get("title", "")),
        str(ev.get("issuer", "")),
        str(ev.get("description", "")),
        str(ev.get("standard", "")),
        metric_text,
    ])).lower()


class PerformanceDossier(BaseAgent):
    stage_id = "P2"
    stage_name = "성능·신뢰성 증빙 정리"

    def assess(self, input_data: dict) -> StageResult:
        """
        input_data:
          evidence (list[dict]) — {type, title, issuer, issued_at|date, description,
                                    metrics:[{name,value,unit,condition}],
                                    standard, reproducibility, url|file_id, supports[]}
          pcml (dict, optional) — 청구항·구성요소 연결용
          claimed_trl / target_trl (optional)
        """
        evidence = [self._normalize_evidence(e, i) for i, e in enumerate(input_data.get("evidence") or []) if isinstance(e, dict)]
        metrics_table = self._metrics_table(evidence)
        reliability = self._reliability(evidence)
        claims_supported = self._claims_supported(input_data.get("pcml") or {}, evidence)
        gaps = self._gaps(evidence, metrics_table, reliability, claims_supported)
        trl_evidence = self._to_trl_evidence(evidence)
        trl = self._trl(trl_evidence, input_data)

        score = self._score(evidence, metrics_table, reliability, claims_supported)
        gate = self._gate_from_score(score)
        confidence = self._confidence(evidence, metrics_table, reliability, claims_supported)

        summary = self._summary(evidence, metrics_table, reliability, trl, gaps)
        output_doc = {
            "metrics_table": metrics_table,
            "claims_supported": claims_supported,
            "reliability": reliability,
            "gaps": gaps,
            "evidence_count": len(evidence),
            "metric_count": len(metrics_table),
            "trl_assessment": trl,
            "trl_evidence": trl_evidence,
            "evidence_ledger": evidence,
            "coverage": {
                "metrics_with_condition": sum(1 for m in metrics_table if m.get("시험조건") not in ("N/A", "")),
                "metrics_with_standard": sum(1 for m in metrics_table if m.get("표준") != "N/A"),
                "third_party_verified": any(e.get("_third_party") for e in evidence),
                "certification_count": sum(1 for e in evidence if self._canonical_type(e) == "인증서"),
            },
            "summary": summary,
            "dossier_score": score,
            "confidence": confidence,
            "mode": "rule",  # 증빙 대장은 원문 근거 원칙 — LLM 없이도 동일 규칙
        }
        return StageResult(
            stage=self.stage_id,
            score=score,
            gate=gate,
            output_doc=output_doc,
            next_actions=self._next_actions(trl, gaps),
            warnings=([] if evidence else ["증빙 0건 — TRL은 증빙 기준으로 3 이하로 산정됩니다."]),
        )

    # ── 정규화 ────────────────────────────────────────────────
    def _normalize_evidence(self, ev: dict, idx: int) -> dict:
        metrics = ev.get("metrics") or ev.get("지표") or []
        norm_metrics = []
        for m in metrics:
            if isinstance(m, dict):
                norm_metrics.append({
                    "name": str(m.get("name") or m.get("지표") or m.get("metric") or ""),
                    "value": m.get("value", m.get("값", "N/A")),
                    "unit": str(m.get("unit") or m.get("단위") or ""),
                    "condition": str(m.get("condition") or m.get("시험조건") or ""),
                })
            elif m:
                norm_metrics.append({"name": str(m), "value": "N/A", "unit": "", "condition": ""})

        title = str(ev.get("title") or ev.get("명칭") or ev.get("name") or f"증빙 {idx + 1}")
        issuer = str(ev.get("issuer") or ev.get("발급기관") or "")
        issued_at = str(ev.get("issued_at") or ev.get("date") or ev.get("발급일") or "")
        reproducibility = str(ev.get("reproducibility") or ev.get("재현성") or "")
        ev_type = str(ev.get("type") or ev.get("유형") or "기타")

        item = {
            "type": ev_type,
            "title": title,
            "issuer": issuer,
            "issued_at": issued_at,
            "description": str(ev.get("description") or ev.get("설명") or ""),
            "metrics": norm_metrics,
            "standard": str(ev.get("standard") or ev.get("표준") or ""),
            "reproducibility": reproducibility,
            "url": str(ev.get("url") or ""),
            "file_id": str(ev.get("file_id") or ""),
            "supports": list(ev.get("supports") or ev.get("지원청구항") or []),
        }
        item["_canonical_type"] = self._canonical_type(item)
        blob = _text_of(item)
        item["_third_party"] = any(k in blob for k in ("제3자", "third party", "공인", "국가공인", "kolas", "ktl", "시험인증", "tüv", "ul"))
        item["_certification"] = item["_canonical_type"] == "인증서"
        return item

    def _canonical_type(self, ev: dict) -> str:
        raw = str(ev.get("type") or ev.get("_canonical_type") or "").strip()
        if raw in _CANONICAL_TYPE:
            return _CANONICAL_TYPE[raw]
        for k, v in _CANONICAL_TYPE.items():
            if k and k in raw:
                return v
        return raw or "기타"

    # ── 표 ────────────────────────────────────────────────────
    def _metrics_table(self, evidence: list[dict]) -> list[dict]:
        rows: list[dict] = []
        for ev in evidence:
            source = " · ".join(filter(None, [
                ev["type"], ev["title"], ev["issuer"],
                ev["issued_at"],
            ]))
            if not ev["metrics"]:
                rows.append({
                    "지표": "N/A",
                    "값": "N/A",
                    "단위": "",
                    "시험조건": "N/A",
                    "표준": ev["standard"] or "N/A",
                    "재현성": ev["reproducibility"] or "미기재",
                    "출처": source,
                })
                continue
            for m in ev["metrics"]:
                rows.append({
                    "지표": m["name"] or "N/A",
                    "값": m["value"] if m["value"] not in ("", None) else "N/A",
                    "단위": m["unit"],
                    "시험조건": m["condition"] or "N/A",
                    "표준": ev["standard"] or "N/A",
                    "재현성": ev["reproducibility"] or "미기재",
                    "출처": source,
                })
        return rows

    # ── 신뢰성 ────────────────────────────────────────────────
    def _reliability(self, evidence: list[dict]) -> dict:
        result: dict[str, dict] = {}
        for key, patterns in _RELIABILITY_PATTERNS.items():
            hits = []
            for ev in evidence:
                blob = _text_of(ev)
                if any(p.lower() in blob for p in patterns):
                    hits.append(ev["title"])
            result[key] = {"present": bool(hits), "evidence": hits}
        return result

    # ── 청구항 ↔ 증빙 연결 ────────────────────────────────────
    def _claims_supported(self, pcml: dict, evidence: list[dict]) -> list[dict]:
        tech_layer = (pcml or {}).get("tech_graph_layer") or {}
        claims = tech_layer.get("claims") or []
        nodes = tech_layer.get("nodes") or []
        if not claims:
            return []

        explicit: dict[str, list[str]] = {}
        for ev in evidence:
            for s in ev.get("supports") or []:
                explicit.setdefault(str(s), []).append(ev["title"])

        out = []
        for cl in claims:
            cid = str(cl.get("claim_id", ""))
            components = [n for n in nodes if str(n.get("source_span", "")) == cid]
            if not components:
                components = [n for n in nodes if n.get("mandatory_flag")]
            comp_rows = []
            for node in components[:6]:
                label = str(node.get("label") or node.get("normalized_label") or "")
                label_tokens = _tokens(label)
                matched = []
                for ev in evidence:
                    blob = _text_of(ev)
                    if cid in (ev.get("supports") or []) or label in (ev.get("supports") or []):
                        matched.append(ev["title"])
                    elif label_tokens and any(t in blob for t in label_tokens):
                        matched.append(ev["title"])
                comp_rows.append({
                    "구성요소": label or "N/A",
                    "분류": node.get("element_class", ""),
                    "지원 증빙": ", ".join(dict.fromkeys(matched)) or "미지원",
                    "상태": "지원" if matched else "미지원",
                })
            supported = [c for c in comp_rows if c["상태"] == "지원"]
            out.append({
                "claim_id": cid,
                "claim_no": cl.get("claim_no"),
                "claim_type": cl.get("claim_type", ""),
                "components": comp_rows,
                "status": ("지원" if supported and len(supported) == len(comp_rows)
                           else "부분 지원" if supported else "미지원"),
                "explicit_supports": explicit.get(cid, []),
            })
        return out

    # ── Gap ───────────────────────────────────────────────────
    def _gaps(
        self,
        evidence: list[dict],
        metrics_table: list[dict],
        reliability: dict,
        claims_supported: list[dict],
    ) -> list[str]:
        gaps: list[str] = []
        if not evidence:
            gaps.append("시험성적서·인증서 등 증빙 0건")
            gaps.append("성능지표 미기재")
            gaps.append("시험조건 미기재")
            gaps.append("표준(KS/IEC/ISO) 대응 미확인")
            gaps.append("제3자 검증 없음")
            gaps.append("재현성(반복시험) 미확인")
            gaps.append("신뢰성 시험(환경·내구·수명) 근거 없음")
            return gaps

        if not metrics_table or all(r["지표"] == "N/A" for r in metrics_table):
            gaps.append("성능지표 미기재")
        else:
            no_condition = sum(1 for r in metrics_table if r["시험조건"] == "N/A")
            if no_condition:
                gaps.append(f"시험조건 미기재 {no_condition}건")
        if all(r["표준"] == "N/A" for r in metrics_table):
            gaps.append("표준(KS/IEC/ISO) 대응 미확인")
        if not any(e.get("_third_party") for e in evidence):
            gaps.append("제3자 검증 없음")
        if not any(e.get("reproducibility") in ("3회 반복", "반복", "제3자") for e in evidence):
            gaps.append("재현성(반복시험) 미확인")
        if not any(e.get("_certification") for e in evidence):
            gaps.append("인증서(KC/CE 등) 없음")
        if not reliability["environmental"]["present"]:
            gaps.append("환경시험(고온다습 등) 근거 없음")
        if not (reliability["durability"]["present"] or reliability["lifetime"]["present"]):
            gaps.append("내구·수명시험 근거 없음")
        if not reliability["mtbf"]["present"]:
            gaps.append("MTBF 산출 근거 없음")
        if claims_supported and all(c["status"] == "미지원" for c in claims_supported):
            gaps.append("청구항–증빙 연결 없음")
        return list(dict.fromkeys(gaps))

    # ── TRL 어댑터 ────────────────────────────────────────────
    def _to_trl_evidence(self, evidence: list[dict]) -> list[dict]:
        out = []
        for ev in evidence:
            metric_summary = "; ".join(
                f"{m['name']} {m['value']}{m['unit']}" + (f" ({m['condition']})" if m["condition"] else "")
                for m in ev["metrics"] if m["name"]
            )
            out.append({
                "type": ev["_canonical_type"],
                "description": " | ".join(filter(None, [ev["title"], metric_summary, ev["description"]])),
                "date": ev["issued_at"],
                "issuer": ev["issuer"],
            })
        return out

    def _trl(self, trl_evidence: list[dict], d: dict) -> dict:
        target = int(d.get("target_trl") or 8)
        claimed = int(d.get("claimed_trl") or 0)
        result = TRLAssessor().assess({
            "evidence_list": trl_evidence,
            "claimed_trl": claimed,
            "target_trl": target,
        })
        assessment = result.output_doc.get("trl_assessment", {})
        current = int(assessment.get("current_trl") or 1)
        # 증빙 0건이면 TRL 3 초과 금지(설계안 P1 수용 기준)
        if not trl_evidence:
            current = min(current, 3)
        return {
            "current": current,
            "target": target,
            "gap": max(0, target - current),
            "name": assessment.get("trl_name", ""),
            "description": assessment.get("trl_description", ""),
            "missing_evidence": result.output_doc.get("gap_analysis", {}).get("missing_evidence", []),
            "required_activities": result.output_doc.get("gap_analysis", {}).get("required_activities", []),
            "risk": result.output_doc.get("risk_report", {}),
            "trl_score": result.score,
        }

    # ── 점수·신뢰도·요약 ──────────────────────────────────────
    def _score(
        self,
        evidence: list[dict],
        metrics_table: list[dict],
        reliability: dict,
        claims_supported: list[dict],
    ) -> float:
        score = 20.0 if evidence else 0.0
        score += min(25.0, len(metrics_table) * 5.0)
        if metrics_table and any(r["표준"] != "N/A" for r in metrics_table):
            score += 15.0
        if any(e.get("_third_party") for e in evidence):
            score += 15.0
        if reliability["environmental"]["present"] or reliability["durability"]["present"]:
            score += 10.0
        if any(c["status"] in ("지원", "부분 지원") for c in claims_supported):
            score += 10.0
        if any(e.get("_certification") for e in evidence):
            score += 5.0
        return round(min(score, 100.0), 1)

    def _confidence(
        self,
        evidence: list[dict],
        metrics_table: list[dict],
        reliability: dict,
        claims_supported: list[dict],
    ) -> float:
        if not evidence:
            return 0.2
        c = 0.45
        c += 0.1 if metrics_table and metrics_table[0]["지표"] != "N/A" else 0
        c += 0.1 if any(r["표준"] != "N/A" for r in metrics_table) else 0
        c += 0.1 if any(e.get("_third_party") for e in evidence) else 0
        c += 0.05 if reliability["environmental"]["present"] else 0
        c += 0.05 if claims_supported else 0
        return round(min(c, 0.9), 2)

    def _summary(
        self,
        evidence: list[dict],
        metrics_table: list[dict],
        reliability: dict,
        trl: dict,
        gaps: list[str],
    ) -> str:
        if not evidence:
            return (
                f"증빙 0건 — TRL {trl['current']}/9(규칙 기준), Gap {len(gaps)}개. "
                "시험성적서·인증서·현장시험 결과를 먼저 확보해야 합니다."
            )
        rel = [k for k, v in reliability.items() if v["present"]]
        return (
            f"증빙 {len(evidence)}건 · 성능지표 {len(metrics_table)}행 · "
            f"신뢰성 항목 {len(rel)}/4({', '.join(rel) or '없음'}) · "
            f"TRL {trl['current']}→{trl['target']} · Gap {len(gaps)}개"
        )

    def _next_actions(self, trl: dict, gaps: list[str]) -> list[str]:
        actions = []
        if gaps:
            actions.append(f"우선 보완: {gaps[0]}")
        if trl["current"] < trl["target"]:
            acts = trl.get("required_activities") or []
            if acts:
                actions.append(f"TRL {trl['current']}→{trl['target']}: {acts[0]}")
            else:
                actions.append(f"TRL {trl['current']}→{trl['target']} 달성 계획 수립")
        actions.append("증빙 원본 파일을 업로드해 대장에 연결(POST /v1/pipeline/{tech_id}/evidence)")
        return actions
