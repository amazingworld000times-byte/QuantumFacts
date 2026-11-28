from __future__ import annotations

import hashlib
import hmac
from fastapi import HTTPException, Request, status
from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer

from app.config import env

SESSION_COOKIE_NAME = "tns_session"
SESSION_MAX_AGE_SECONDS = 60 * 60 * 24 * 7  # 7 days


def _serializer() -> URLSafeTimedSerializer:
    return URLSafeTimedSerializer(env.SESSION_SECRET, salt="tamil-news-studio-auth")


def verify_admin_credentials(username: str, password: str) -> bool:
    u_ok = hmac.compare_digest(username.strip(), env.ADMIN_USERNAME)
    p_ok = hmac.compare_digest(password, env.ADMIN_PASSWORD)
    return u_ok and p_ok


def create_session_token(username: str) -> str:
    return _serializer().dumps({"u": username})


def get_current_user(request: Request) -> str | None:
    token = request.cookies.get(SESSION_COOKIE_NAME)
    if not token:
        return None
    try:
        data = _serializer().loads(token, max_age=SESSION_MAX_AGE_SECONDS)
        return str(data.get("u"))
    except (BadSignature, SignatureExpired):
        return None


def require_admin(request: Request) -> str:
    user = get_current_user(request)
    if not user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required",
        )
    return user


def verify_webhook_secret(request: Request) -> None:
    provided = request.headers.get("X-Webhook-Secret", "")
    if not provided or not hmac.compare_digest(provided, env.DASHBOARD_WEBHOOK_SECRET):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Invalid webhook secret")


def verify_github_signature(raw_body: bytes, signature_header: str) -> bool:
    if not env.GITHUB_WEBHOOK_SECRET:
        return False
    expected = "sha256=" + hmac.new(
        env.GITHUB_WEBHOOK_SECRET.encode("utf-8"),
        raw_body,
        hashlib.sha256,
    ).hexdigest()
    return hmac.compare_digest(expected, signature_header or "")
