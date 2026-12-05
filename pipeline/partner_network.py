"""파트너 네트워크 데이터 로더 — knowledge/partner_network.json.

④ 밸류체인·협력사 설계와 G3 EcosystemMatcher가 하드코딩 예시 대신
이암허브의 실제 발주처·협력처·운영 네트워크를 읽도록 한다.
"""
from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

_PATH = Path(__file__).parent.parent / "knowledge" / "partner_network.json"


@lru_cache(maxsize=1)
def load() -> dict:
    if not _PATH.exists():
        return {"organizations": [], "sectors": {}}
    return json.loads(_PATH.read_text(encoding="utf-8"))


def organizations() -> list[dict]:
    return list(load().get("organizations", []))


def find(name: str) -> dict | None:
    key = (name or "").strip().lower()
    for org in organizations():
        if org["name"].strip().lower() == key:
            return org
    return None


def sector_key(value: str) -> str | None:
    """입력 산업명(SmartFarm, 스마트팜·농업기술 등)을 섹터 키로 정규화."""
    v = (value or "").strip().lower()
    if not v:
        return None
    sectors = load().get("sectors", {})
    for key, meta in sectors.items():
        candidates = [key, meta.get("label", "")] + list(meta.get("aliases", []))
        for c in candidates:
            c = str(c).strip().lower()
            if c and (c == v or c in v or v in c):
                return key
    return None


def sector_pool(value: str) -> list[str]:
    """섹터별 후보 풀(기관명). 미매칭이면 빈 리스트."""
    key = sector_key(value)
    if not key:
        return []
    return list(load().get("sectors", {}).get(key, {}).get("partner_pool", []))


def sector_label(value: str) -> str:
    key = sector_key(value)
    if not key:
        return ""
    return str(load().get("sectors", {}).get(key, {}).get("label", ""))


def network_partners(sector: str = "", include_all_if_unknown: bool = False) -> list[dict]:
    """보유 네트워크를 ValueChainDesigner 입력 형식으로 반환."""
    key = sector_key(sector)
    out = []
    for org in organizations():
        if key and key not in org.get("sectors", []):
            continue
        if not key and not include_all_if_unknown:
            continue
        hints = org.get("stage_hints") or []
        relation = org.get("relation", "")
        source = "보유 네트워크(시드)" if relation in ("발주처", "협력처", "운영") else "시장조사(경쟁사)"
        out.append({
            "name": org["name"],
            "type": org.get("type", ""),
            "stage": hints[0] if hints else None,
            "stage_hints": hints,
            "tier": org.get("tier", "B"),
            "relation": relation,
            "evidence": org.get("evidence", ""),
            "source": source,
        })
    return out
