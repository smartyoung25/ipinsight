"""시장 데이터 공개 출처 로더 — knowledge/market_sources.json.

정책(2026-12-05 대표 확정):
  - PitchBook·IBISWorld 등 유료 시장 DB는 영구 제외.
  - WorldBank·OpenAlex·NTIS·EPO·KIPRIS·공공데이터포털 등 공개 출처는 적극 활용.
  - 모든 추정치에 출처와 근거 범위(confidence)를 표기한다.
"""
from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

_PATH = Path(__file__).parent.parent / "knowledge" / "market_sources.json"

_BANNED_FALLBACK = ["pitchbook", "ibisworld"]


@lru_cache(maxsize=1)
def load() -> dict:
    if not _PATH.exists():
        return {"sources": [], "banned": _BANNED_FALLBACK}
    return json.loads(_PATH.read_text(encoding="utf-8"))


def allowed_sources() -> list[dict]:
    return list(load().get("sources", []))


def source_ids() -> set[str]:
    return {s["id"] for s in allowed_sources()}


def banned_names() -> list[str]:
    return [str(x) for x in load().get("banned", _BANNED_FALLBACK)]


def is_banned(text: str) -> bool:
    t = str(text or "").lower()
    return any(b.lower() in t for b in banned_names())


def describe(source_id: str) -> dict | None:
    for s in allowed_sources():
        if s["id"] == source_id:
            return s
    return None


def normalize_sources(raw) -> tuple[list[dict], list[str]]:
    """입력 출처를 정규화한다. (허용 출처 목록, 거부/미확인 메시지)"""
    accepted: list[dict] = []
    messages: list[str] = []
    if not raw:
        return accepted, messages

    items = raw if isinstance(raw, list) else [raw]
    for item in items:
        if isinstance(item, dict):
            sid = str(item.get("id") or item.get("source_id") or "").strip()
            name = str(item.get("name") or "").strip()
            metric = str(item.get("metric") or item.get("지표") or "").strip()
            url = str(item.get("url") or "").strip()
        else:
            sid, name, metric, url = str(item).strip(), str(item).strip(), "", ""

        probe = " ".join(filter(None, [sid, name]))
        if is_banned(probe):
            messages.append(f"금지된 유료 시장 DB 사용 불가: {'/'.join(filter(None, [name, sid]))}")
            continue

        meta = describe(sid) or next(
            (s for s in allowed_sources() if name and (s["name"] == name or name in s["name"])),
            None,
        )
        if meta:
            accepted.append({
                "id": meta["id"],
                "name": meta["name"],
                "url": url or meta.get("url", ""),
                "metric": metric,
                "access": meta.get("access", ""),
                "allowed": True,
            })
        elif name or sid:
            accepted.append({
                "id": sid or name,
                "name": name or sid,
                "url": url,
                "metric": metric,
                "allowed": False,
            })
            messages.append(f"출처 확인 필요(공개 출처 목록에 없음): {name or sid}")
    return accepted, messages


def confidence_for(sources: list[dict], provided_metrics: int = 0) -> float:
    """출처 수·지표 기재 여부로 추정 신뢰도(conf)를 계산."""
    allowed = [s for s in sources if s.get("allowed")]
    conf = 0.3
    conf += min(0.3, 0.1 * len(allowed))
    if provided_metrics >= 2:
        conf += 0.1
    return round(min(conf, 0.7), 2)


def source_label(sources: list[dict]) -> str:
    if not sources:
        return "입력값 · 출처 미기재 (추정)"
    names = [s["name"] for s in sources]
    unverified = [s["name"] for s in sources if not s.get("allowed")]
    label = ", ".join(dict.fromkeys(names))
    if unverified:
        label += f" (미확인: {', '.join(dict.fromkeys(unverified))})"
    return label
