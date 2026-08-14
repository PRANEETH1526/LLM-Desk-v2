"""JWT access-token creation and verification."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import jwt

from app.config import INSECURE_JWT_DEFAULT, get_settings


class TokenError(Exception):
    """Raised when a token is missing, malformed, or expired."""


def _signing_secret(settings) -> str:
    """Return the JWT secret, refusing the insecure default in production.

    This guards both signing and verification: in production a token signed with
    the shipped dev default is rejected rather than trusted (HIGH-2).
    """
    if settings.is_production and (
        not settings.jwt_secret_key or settings.jwt_secret_key == INSECURE_JWT_DEFAULT
    ):
        raise TokenError(
            "JWT secret is not configured for production (JWT_SECRET_KEY unset or default)"
        )
    return settings.jwt_secret_key


def create_access_token(subject: str, expires_minutes: int | None = None) -> str:
    settings = get_settings()
    now = datetime.now(timezone.utc)
    expire = now + timedelta(
        minutes=expires_minutes
        if expires_minutes is not None
        else settings.access_token_expire_minutes
    )
    payload = {
        "sub": str(subject),
        "iat": int(now.timestamp()),
        "exp": int(expire.timestamp()),
        "type": "access",
    }
    return jwt.encode(payload, _signing_secret(settings), algorithm=settings.jwt_algorithm)


def decode_access_token(token: str) -> str:
    """Return the subject (user id) for a valid token, else raise TokenError."""
    settings = get_settings()
    try:
        payload = jwt.decode(
            token,
            _signing_secret(settings),
            algorithms=[settings.jwt_algorithm],
        )
    except jwt.ExpiredSignatureError as exc:
        raise TokenError("Token has expired") from exc
    except jwt.PyJWTError as exc:
        raise TokenError("Invalid token") from exc

    sub = payload.get("sub")
    if not sub:
        raise TokenError("Token missing subject")
    return str(sub)
