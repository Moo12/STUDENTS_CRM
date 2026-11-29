import json
import secrets

from itsdangerous import BadSignature, SignatureExpired, TimestampSigner
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse, RedirectResponse

from backend.config import settings

EXEMPT_PREFIXES = ("/login", "/static/", "/api/webhooks/", "/health")


def _signer() -> TimestampSigner:
    return TimestampSigner(settings.app_secret_key)


def create_session_cookie(response, *, secure: bool = True) -> None:
    value = _signer().sign(json.dumps({"authenticated": True})).decode()
    response.set_cookie(
        key="session",
        value=value,
        httponly=True,
        samesite="lax",
        secure=secure,
        max_age=settings.session_max_age_seconds,
    )


def delete_session_cookie(response) -> None:
    response.delete_cookie("session")


def _is_valid_session(cookie_value: str) -> bool:
    try:
        raw = _signer().unsign(cookie_value, max_age=settings.session_max_age_seconds)
        data = json.loads(raw)
        return data.get("authenticated") is True
    except (BadSignature, SignatureExpired, Exception):
        return False


class SessionAuthMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        path = request.url.path
        if any(path.startswith(p) for p in EXEMPT_PREFIXES):
            return await call_next(request)

        cookie = request.cookies.get("session", "")
        if not cookie or not _is_valid_session(cookie):
            return RedirectResponse(url="/login", status_code=302)

        return await call_next(request)


def verify_webhook_secret(request: Request) -> None:
    """Raise 401 if X-Webhook-Secret header doesn't match WEBHOOK_SECRET."""
    header = request.headers.get("X-Webhook-Secret", "")
    if not secrets.compare_digest(header, settings.webhook_secret):
        raise ValueError("Invalid webhook secret")
