"""P4 — 밸류체인·협력사 설계(ValueChainDesigner).

설계: docs/FIVE_STEP_PIPELINE.md §3-3
knowledge/value_chain_templates.json의 산업별 6단 템플릿에
`우리 보유(있음/부분/없음) / 경쟁 강도 / 필요 역량 / 후보 파트너(Tier A/B/C)`를 채워
"빈 조각"을 뽑는다. 후보 파트너는 템플릿 풀 + 사용자 보유 네트워크(기존 협력사)를 합친다.
"""
from __future__ import annotations

import re

from .base_agent import BaseAgent, StageResult

_TIER_ORDER = {"A": 0, "B": 1, "C": 2}
_STATUS_LABEL = {"own": "보유", "partial": "부분 보유", "none": "없음"}
_TIER_SCORE = {"A": 12, "B": 8, "C": 4}


def _norm_no(value) -> int | None:
    if isinstance(value, int):
        return value if 1 <= value <= 6 else None
    s = str(value or "").strip()
    m = re.search(r"\d", s)
    return int(m.group(0)) if m and 1 <= int(m.group(0)) <= 6 else None


def _name_key(name: str) -> str:
    """기관명 중복 비교용 키 — 공백·괄호·기호 제거."""
    return re.sub(r"[^0-9a-z가-힣]", "", str(name or "").lower())


class ValueChainDesigner(BaseAgent):
    stage_id = "P4"
    stage_name = "밸류체인·협력사 설계"

    def __init__(self):
        super().__init__()
        self._kb = self._load_knowledge("value_chain_templates.json")

    # ── 진입점 ────────────────────────────────────────────────
    def assess(self, input_data: dict) -> StageResult:
        """
        input_data:
          tech_name, industry_sector, target_market, trl
          our_position   (dict)  — {"1":"own","2":"partial",...} 또는 {"센서·부품":"보유"}
          owned_stages   (list)  — [1,3] 또는 ["재배 솔루션"]
          partial_stages (list)  — 부분 보유 단계
          partners       (list)  — 보유 네트워크: ["KAASA", {name, type, stage}]
          pcml           (dict)  — 핵심 구성요소 라벨(보유 단계 추론 보조)
        """
        key, tpl = self._select_template(input_data)
        stages = tpl.get("stages", [])
        position, position_basis = self._position(input_data, stages)
        existing = self._existing_partners(
            input_data.get("partners") or [],
            sector=tpl.get("label") or key,
        )
        rows, gaps, partners = self._build_rows(stages, position, existing)
        score = self._score(position, gaps, partners)
        coverage = {
            "owned": sum(1 for s in position.values() if s == "own"),
            "partial": sum(1 for s in position.values() if s == "partial"),
            "none": sum(1 for s in position.values() if s == "none"),
        }
        confidence = self._confidence(key, input_data, existing)
        gate = self._gate_from_score(score)
        summary = (
            f"{tpl.get('label', key)} 밸류체인 6단계 — 보유 {coverage['owned']}·부분 {coverage['partial']}·"
            f"미보유 {coverage['none']}, 빈 조각 {len(gaps)}개, 후보 파트너 {len(partners)}곳"
        )
        output_doc = {
            "template_key": key,
            "template_label": tpl.get("label", key),
            "template_source": tpl.get("source", ""),
            "table": rows,
            "gaps": gaps,
            "partners": partners,
            "coverage": coverage,
            "position_basis": position_basis,
            "summary": summary,
            "confidence": confidence,
            "partner_pool_source": "knowledge/partner_network.json + 템플릿 풀",
            "value_chain_score": score,
        }
        return StageResult(
            stage=self.stage_id,
            score=score,
            gate=gate,
            output_doc=output_doc,
            next_actions=self._next_actions(gaps, partners),
            warnings=([] if key != "generic" else ["산업 템플릿 미매칭 — 일반(generic) 템플릿으로 설계했습니다."]),
        )

    # ── 템플릿 선택 ───────────────────────────────────────────
    def _select_template(self, d: dict) -> tuple[str, dict]:
        templates = self._kb.get("templates", {})
        default_key = self._kb.get("default_template", "generic")
        if not templates:
            return default_key, {"label": "일반", "stages": []}

        sector = str(d.get("industry_sector") or "")
        text = " ".join(filter(None, [
            str(d.get("tech_name") or ""),
            sector,
            str(d.get("target_market") or ""),
            str(d.get("tech_description") or ""),
            " ".join(str(x) for x in (d.get("tech_keywords") or [])),
        ]))

        best_key, best_score = default_key, 0.0
        for key, tpl in templates.items():
            s = 0.0
            for alias in tpl.get("aliases", []):
                if alias and alias.lower() in text.lower():
                    s += 3.0
            for stage in tpl.get("stages", []):
                for kw in stage.get("keywords", []):
                    if kw and kw in text:
                        s += 0.5
            if s > best_score:
                best_key, best_score = key, s
        return best_key, templates.get(best_key, templates.get(default_key, {}))

    # ── 우리 위치 ─────────────────────────────────────────────
    def _position(self, d: dict, stages: list[dict]) -> tuple[dict[int, str], dict]:
        position: dict[int, str] = {}
        basis: dict[int, str] = {}

        label_to_no = {str(s.get("name")): int(s["no"]) for s in stages}
        for key, value in (d.get("our_position") or {}).items():
            no = _norm_no(key) or label_to_no.get(str(key))
            if no is None:
                continue
            v = str(value).lower()
            status = "own" if v in ("own", "보유", "있음", "yes", "true") else \
                     "partial" if v in ("partial", "부분", "부분 보유") else "none"
            position[no] = status
            basis[no] = "입력(our_position)"

        for value in d.get("owned_stages") or []:
            no = _norm_no(value) or label_to_no.get(str(value))
            if no is not None and no not in position:
                position[no] = "own"
                basis[no] = "입력(owned_stages)"
        for value in d.get("partial_stages") or []:
            no = _norm_no(value) or label_to_no.get(str(value))
            if no is not None and no not in position:
                position[no] = "partial"
                basis[no] = "입력(partial_stages)"

        # 추론: 기술·특허 키워드가 단계 키워드와 겹치면 보유
        if not position:
            pcml = d.get("pcml") or {}
            tech_layer = pcml.get("tech_graph_layer") or {}
            core_labels = " ".join(
                str(n.get("label", "")) for n in (tech_layer.get("nodes") or [])
                if n.get("element_class") == "Core"
            )
            text = " ".join(filter(None, [
                str(d.get("tech_name") or ""),
                str(d.get("tech_description") or ""),
                core_labels,
                str(d.get("patent_text") or "")[:2000],
            ]))
            for stage in stages:
                if any(kw and kw in text for kw in stage.get("keywords", [])):
                    position[int(stage["no"])] = "own"
                    basis[int(stage["no"])] = "기술 키워드 매칭"
            if not position:
                core_stage = self._core_stage(stages)
                if core_stage:
                    position[core_stage] = "partial"
                    basis[core_stage] = "기본값 — 핵심 기술 단계(확인 필요)"

        for stage in stages:
            no = int(stage["no"])
            position.setdefault(no, "none")
            basis.setdefault(no, "기본값")
        return position, {str(k): v for k, v in basis.items()}

    def _core_stage(self, stages: list[dict]) -> int | None:
        core_kws = ("기술", "솔루션", "설계", "모델", "알고리즘", "예측", "진단")
        for stage in stages:
            if any(kw in str(stage.get("name", "")) or kw in " ".join(stage.get("keywords", []))
                   for kw in core_kws):
                return int(stage["no"])
        return None

    # ── 보유 네트워크 정규화 ──────────────────────────────────
    def _existing_partners(self, partners: list, sector: str = "") -> list[dict]:
        """입력 파트너 + knowledge/partner_network.json 시드(실제 발주처·협력처)."""
        out: list[dict] = []
        seen: set[str] = set()

        def _add(item: dict) -> None:
            name = item["name"].strip()
            if not name or name in seen:
                return
            seen.add(name)
            out.append(item)

        for p in partners:
            if isinstance(p, str):
                _add({"name": p, "type": "", "stage": None, "tier": "A", "source": "보유 네트워크", "evidence": ""})
            elif isinstance(p, dict) and p.get("name"):
                _add({
                    "name": str(p["name"]),
                    "type": str(p.get("type") or ""),
                    "stage": _norm_no(p.get("stage")),
                    "stage_hints": p.get("stage_hints") or [],
                    "tier": str(p.get("tier") or "A").upper(),
                    "source": str(p.get("source") or "보유 네트워크"),
                    "evidence": str(p.get("evidence") or ""),
                })

        # 실제 네트워크 시드 — 섹터가 매칭될 때만
        try:
            from pipeline.partner_network import network_partners
            for org in network_partners(sector):
                _add({
                    "name": org["name"],
                    "type": org.get("type", ""),
                    "stage": org.get("stage"),
                    "stage_hints": org.get("stage_hints") or [],
                    "tier": org.get("tier", "B"),
                    "source": org.get("source", "보유 네트워크(시드)"),
                    "evidence": org.get("evidence", ""),
                })
        except Exception:
            pass
        return out

    # ── 표·빈 조각·파트너 ────────────────────────────────────
    def _build_rows(
        self,
        stages: list[dict],
        position: dict[int, str],
        existing: list[dict],
    ) -> tuple[list[dict], list[str], list[dict]]:
        rows: list[dict] = []
        gaps: list[str] = []
        partner_rows: list[dict] = []

        for stage in stages:
            no = int(stage["no"])
            status = position.get(no, "none")
            stage_partner_rows: list[dict] = []

            # 1) 템플릿 후보 풀
            for p in stage.get("partners", []):
                stage_partner_rows.append({
                    "stage": no,
                    "stage_name": stage["name"],
                    "name": p["name"],
                    "type": p.get("type", ""),
                    "tier": p.get("tier_hint", "B"),
                    "source": "템플릿 풀",
                    "evidence": "",
                    "region": p.get("region", ""),
                })
            # 2) 보유 네트워크 — 단계/유형이 맞으면 우선순위 상향
            for p in existing:
                hints = list(p.get("stage_hints") or [])
                if p.get("stage"):
                    hints.append(p["stage"])
                matched = (
                    no in hints
                    or (p.get("type") and p["type"] in stage.get("partner_types", []))
                    or (p.get("type") and any(t in p["type"] for t in stage.get("partner_types", [])))
                )
                if matched:
                    tier = p.get("tier") or "A"
                    if status == "own" and tier == "A":
                        tier = "B"
                    stage_partner_rows.append({
                        "stage": no,
                        "stage_name": stage["name"],
                        "name": p["name"],
                        "type": p.get("type", ""),
                        "tier": tier,
                        "source": p.get("source", "보유 네트워크"),
                        "evidence": p.get("evidence", ""),
                        "region": "KOR",
                    })

            stage_partner_rows.sort(key=lambda x: (_TIER_ORDER.get(x["tier"], 9), x["source"] != "보유 네트워크"))

            # 동일 기관 중복 제거 — 보유 네트워크 항목을 템플릿 풀보다 우선
            deduped: dict[str, dict] = {}
            for row in stage_partner_rows:
                key = _name_key(row["name"])
                prev = deduped.get(key)
                if prev is None or (row["source"].startswith("보유") and not prev["source"].startswith("보유")):
                    deduped[key] = row
            stage_partner_rows = sorted(
                deduped.values(),
                key=lambda x: (_TIER_ORDER.get(x["tier"], 9), x["source"] != "보유 네트워크"),
            )
            partner_rows.extend(stage_partner_rows)

            partner_text = " / ".join(
                f"Tier {p['tier']}: {p['name']}" for p in stage_partner_rows[:4]
            ) or "후보 없음"

            gap_text = ""
            if status != "own":
                reqs = stage.get("required_capabilities", [])
                gap_text = (reqs[0] if reqs else "필요 역량 확인") + (" 외" if len(reqs) > 1 else "")
                if status == "none":
                    top = [p["name"] for p in stage_partner_rows if p["tier"] == "A"][:2]
                    gaps.append(
                        f"{no}단계 {stage['name']}: {'·'.join(reqs[:2]) or '필요 역량'} 필요"
                        + (f" — Tier A 후보 {', '.join(top)}" if top else " — 후보 파트너 발굴 필요")
                    )

            rows.append({
                "단계": f"{no}. {stage['name']}",
                "설명": stage.get("description", ""),
                "우리 보유": _STATUS_LABEL.get(status, status),
                "경쟁 강도": stage.get("competition", ""),
                "필요 역량": ", ".join(stage.get("required_capabilities", [])),
                "빈 조각": "예" if status == "none" else ("부분" if status == "partial" else "아니오"),
                "빈 조각 내용": gap_text,
                "후보 파트너": partner_text,
            })
        return rows, gaps, partner_rows

    # ── 점수·신뢰도 ───────────────────────────────────────────
    def _score(self, position: dict[int, str], gaps: list[str], partners: list[dict]) -> float:
        n = max(1, len(position))
        own = sum(1.0 for v in position.values() if v == "own")
        partial = sum(0.5 for v in position.values() if v == "partial")
        score = ((own + partial) / n) * 55.0
        gap_stages = {int(g.split("단계")[0]) for g in gaps}
        coverage = 0.0
        for no in gap_stages:
            tiers = {p["tier"] for p in partners if p["stage"] == no}
            best = min((_TIER_SCORE.get(t, 0) for t in tiers), default=0)
            coverage += best
        score += min(45.0, coverage)
        return round(min(score, 100.0), 1)

    def _confidence(self, key: str, d: dict, existing: list[dict]) -> float:
        c = 0.4 if key != "generic" else 0.3
        if d.get("our_position") or d.get("owned_stages"):
            c += 0.2
        if existing:
            c += 0.1
        return round(min(c, 0.85), 2)

    def _next_actions(self, gaps: list[str], partners: list[dict]) -> list[str]:
        actions = []
        a_partners = [p["name"] for p in partners if p["tier"] == "A"]
        if gaps:
            actions.append(f"빈 조각 {len(gaps)}개 — 우선 {gaps[0]}")
        if a_partners:
            actions.append(f"Tier A 후보 접촉: {', '.join(dict.fromkeys(a_partners))[:120]}")
        else:
            actions.append("Tier A 파트너 후보 발굴(시장조사·특허 경쟁사 목록 재활용)")
        actions.append("파트너별 역할·MOU 범위 초안 작성(④→⑤ 거래구조 연계)")
        return actions
