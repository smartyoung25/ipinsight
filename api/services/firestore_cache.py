"""Firestore 화면 캐시 — 정본(SQLite) → 캐시(Firestore) 미러.

2026-12-05 대표 확정: FastAPI SQLite가 정본, Firestore는 화면 캐시.
  - 자격증명이 없으면 offline 모드(no-op)로 동작하며 예외를 밖으로 던지지 않는다.
  - 캐시 구조: 컬렉션 `techs/{tech_id}` 문서에 {payload, updated_at, steps_done, source:"sqlite"}.
  - 캐시는 언제든 정본에서 재생성 가능하며, 읽기 실패 시 SQLite를 그대로 사용한다.
"""
from __future__ import annotations

import os
from datetime import datetime
from typing import Any


class FirestoreCache:
    def __init__(self, enabled: bool | None = None, collection: str = "techs"):
        self.collection = collection
        self._enabled = self._resolve_enabled() if enabled is None else bool(enabled)
        self._client = None

    # ── 상태 ──────────────────────────────────────────────────
    @staticmethod
    def _resolve_enabled() -> bool:
        return bool(
            os.environ.get("FIRESTORE_CACHE_ENABLED", "").lower() in ("1", "true", "yes")
            and os.environ.get("FIREBASE_PROJECT_ID")
        )

    @property
    def available(self) -> bool:
        if not self._enabled:
            return False
        return self._get_client() is not None

    def _get_client(self):
        if self._client is not None:
            return self._client
        try:
            from firebase_admin import firestore
            from api import firebase_auth
            firebase_auth._ensure_app()
            self._client = firestore.client()
        except Exception:
            self._client = None
        return self._client

    # ── 쓰기(미러) ────────────────────────────────────────────
    def mirror_tech_record(self, record: dict) -> bool:
        """TechRecord dict를 캐시에 미러. 실패해도 False만 반환."""
        if not self.available:
            return False
        try:
            payload = dict(record)
            payload["_cache_source"] = "sqlite"
            payload["_cached_at"] = datetime.now().astimezone().isoformat(timespec="seconds")
            tech_id = str(payload.get("tech_id") or "")
            if not tech_id:
                return False
            self._client.collection(self.collection).document(tech_id).set(payload, merge=True)
            return True
        except Exception:
            return False

    # ── 읽기(캐시) ────────────────────────────────────────────
    def get_tech_record(self, tech_id: str) -> dict | None:
        if not self.available:
            return None
        try:
            snap = self._client.collection(self.collection).document(tech_id).get()
            if not snap.exists:
                return None
            data: dict[str, Any] = snap.to_dict() or {}
            data.pop("_cache_source", None)
            data.pop("_cached_at", None)
            return data
        except Exception:
            return None


_default_cache: FirestoreCache | None = None


def get_cache() -> FirestoreCache:
    global _default_cache
    if _default_cache is None:
        _default_cache = FirestoreCache()
    return _default_cache
