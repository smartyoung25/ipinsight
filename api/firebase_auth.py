"""Firebase ID 토큰 검증 — 2026-12-05 대표 확정 아키텍처.

구조: Firebase Auth(ID 토큰) → FastAPI 검증 → SQLite 정본(pipeline.db) → Firestore는 화면 캐시.
  - 운영: `FIREBASE_PROJECT_ID` + 서비스 계정(`GOOGLE_APPLICATION_CREDENTIALS` 또는
    `FIREBASE_CREDENTIALS_JSON`)이 있으면 firebase-admin으로 ID 토큰을 검증한다.
  - 오프라인/테스트: firebase-admin 미설치·미설정이면 `is_configured()`가 False이고,
    기존 로컬 JWT(python-jose) 검증으로 폴백한다(개발 모드는 AUTH_DEV_MODE=1을 명시해야 한다).
  - D12 보강: 키 미설정 시 무조건 admin 통과하지 않는다. 명시적 dev 모드에서만 통과한다.
"""
from __future__ import annotations

import base64
import json
import os
from functools import lru_cache

_APP_INITIALIZED = False


class FirebaseAuthError(Exception):
    """Firebase 토큰 검증 실패. code: not_configured | sdk_missing | invalid_token | init_failed"""

    def __init__(self, code: str, message: str = ""):
        super().__init__(message or code)
        self.code = code


def project_id() -> str:
    return os.environ.get("FIREBASE_PROJECT_ID", "").strip()


def is_configured() -> bool:
    """Firebase 검증에 필요한 최소 설정이 있는지."""
    if not project_id():
        return False
    return bool(
        os.environ.get("GOOGLE_APPLICATION_CREDENTIALS")
        or os.environ.get("FIREBASE_CREDENTIALS_JSON")
        or os.environ.get("FIREBASE_AUTH_EMULATOR_HOST")
    )


def _ensure_app() -> None:
    global _APP_INITIALIZED
    if _APP_INITIALIZED:
        return
    try:
        import firebase_admin
        from firebase_admin import credentials
    except ImportError as exc:  # pragma: no cover - 환경 의존
        raise FirebaseAuthError("sdk_missing", f"firebase-admin 미설치: {exc}") from exc

    try:
        cred_json = os.environ.get("FIREBASE_CREDENTIALS_JSON")
        if cred_json:
            cred = credentials.Certificate(json.loads(cred_json))
        else:
            cred = credentials.ApplicationDefault()
        if not firebase_admin._apps:  # type: ignore[attr-defined]
            firebase_admin.initialize_app(cred, {"projectId": project_id()})
        _APP_INITIALIZED = True
    except FirebaseAuthError:
        raise
    except Exception as exc:  # pragma: no cover
        raise FirebaseAuthError("init_failed", f"Firebase 초기화 실패: {exc}") from exc


def verify_id_token(token: str) -> dict:
    """Firebase ID 토큰을 검증하고 FastAPI 인증 주체(dict)로 변환한다."""
    if not is_configured():
        raise FirebaseAuthError("not_configured", "FIREBASE_PROJECT_ID/서비스 계정 미설정")
    _ensure_app()
    try:
        from firebase_admin import auth as fb_auth
        decoded = fb_auth.verify_id_token(token, check_revoked=True)
    except FirebaseAuthError:
        raise
    except Exception as exc:  # pragma: no cover
        raise FirebaseAuthError("invalid_token", f"Firebase ID 토큰 검증 실패: {exc}") from exc

    uid = decoded.get("uid") or decoded.get("sub") or ""
    if not uid:
        raise FirebaseAuthError("invalid_token", "uid가 없는 토큰")
    return {
        "sub": uid,
        "email": decoded.get("email", ""),
        "role": "user",
        "mode": "firebase",
        "provider": (decoded.get("firebase") or {}).get("sign_in_provider", ""),
    }


def looks_like_firebase_token(token: str) -> bool:
    """서명 검증 없이 라우팅용으로만 발급자를 확인한다(보안 판단 아님)."""
    try:
        parts = token.split(".")
        if len(parts) != 3:
            return False
        pad = 4 - len(parts[1]) % 4
        payload = json.loads(base64.urlsafe_b64decode(parts[1] + "=" * (pad % 4)))
        iss = str(payload.get("iss", ""))
        return iss.startswith("https://securetoken.google.com/")
    except Exception:
        return False


@lru_cache(maxsize=1)
def capabilities() -> dict:
    """상태 점검용(비밀값 미노출)."""
    return {
        "configured": is_configured(),
        "project_id_set": bool(project_id()),
        "sdk_installed": _sdk_installed(),
        "emulator": bool(os.environ.get("FIREBASE_AUTH_EMULATOR_HOST")),
    }


def _sdk_installed() -> bool:
    try:
        import firebase_admin  # noqa: F401
        return True
    except ImportError:
        return False
