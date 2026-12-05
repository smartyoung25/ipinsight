"""보고서·가격 단일 출처 로더 — knowledge/report_sources.json.

2026-12-05 대표 확정: 월 30만 원 구독 모델이 가격 정본.
기존 엔진의 건당 tier 가격(TIER_PRICES: FREE 0 / LITE 10만 / FULL 30만)은
결제 라우터 호환을 위해 legacy로 유지하며, 신규 코드는 이 모듈의 구독 가격을 읽는다.
"""
from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

_PATH = Path(__file__).parent.parent.parent / "knowledge" / "report_sources.json"


@lru_cache(maxsize=1)
def catalog() -> dict:
    if not _PATH.exists():
        return {"reports": [], "pricing": {}}
    return json.loads(_PATH.read_text(encoding="utf-8"))


def reports() -> list[dict]:
    return list(catalog().get("reports", []))


def report(report_id: str) -> dict | None:
    return next((r for r in reports() if r["id"] == report_id), None)


def reports_for_step(step: int) -> list[dict]:
    return [r for r in reports() if int(r.get("pipeline_step") or 0) == int(step)]


def pricing() -> dict:
    return dict(catalog().get("pricing", {}))


def subscription_price() -> int:
    """가격 정본 — 월 구독료(원)."""
    return int(pricing().get("monthly_krw") or 0)


def legacy_tier_prices() -> dict[str, int]:
    out: dict[str, int] = {}
    for k, v in (pricing().get("legacy_per_report") or {}).items():
        if isinstance(v, (int, float)):
            out[str(k)] = int(v)
    return out


def validate() -> list[str]:
    """기존 REPORT_DEFS·TIER_PRICES와의 불일치 목록(빈 리스트면 일치)."""
    problems: list[str] = []
    try:
        from api.report_deps import REPORT_DEFS, ALL_REPORTS
    except Exception as exc:  # pragma: no cover - import 환경 문제
        return [f"REPORT_DEFS 로드 실패: {exc}"]

    ids = [r["id"] for r in reports()]
    if set(ids) != set(ALL_REPORTS):
        problems.append(f"보고서 ID 불일치: catalog={sorted(ids)} vs REPORT_DEFS={sorted(ALL_REPORTS)}")
    for r in reports():
        defn = REPORT_DEFS.get(r["id"])
        if not defn:
            continue
        if r.get("label") != defn.label:
            problems.append(f"{r['id']} label 불일치")
        if int(r.get("tier", 0)) != int(defn.tier):
            problems.append(f"{r['id']} tier 불일치")
        if list(r.get("deps") or []) != list(defn.deps):
            problems.append(f"{r['id']} deps 불일치")
        if [list(g) for g in (r.get("or_deps") or [])] != [list(g) for g in defn.or_deps]:
            problems.append(f"{r['id']} or_deps 불일치")

    try:
        from api.routers.payments import TIER_PRICES
        legacy = legacy_tier_prices()
        for code, price in TIER_PRICES.items():
            if code in legacy and legacy[code] != price:
                problems.append(f"legacy 가격 불일치: {code} {legacy[code]} vs TIER_PRICES {price}")
    except Exception as exc:  # pragma: no cover
        problems.append(f"TIER_PRICES 로드 실패: {exc}")
    return problems
