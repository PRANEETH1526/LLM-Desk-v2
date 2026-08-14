"""Encryption-at-rest for stored secrets (BYOK keys, GitHub PAT).

Uses Fernet (AES-128-CBC + HMAC). The key is sourced from
``SECRET_ENCRYPTION_KEY`` (env / secrets manager). In non-production
environments a deterministic dev key is derived so tests and local runs work
without configuration; production refuses to start without an explicit key.

The raw plaintext secret is never logged and only lives in memory transiently.
"""

from __future__ import annotations

import base64
import hashlib

from cryptography.fernet import Fernet, InvalidToken

from app.config import Settings, get_settings


class SecretCipher:
    """Wraps a Fernet instance for encrypt/decrypt of short secret strings."""

    def __init__(self, key: str):
        self._fernet = Fernet(key.encode() if isinstance(key, str) else key)

    def encrypt(self, plaintext: str) -> str:
        return self._fernet.encrypt(plaintext.encode("utf-8")).decode("ascii")

    def decrypt(self, token: str) -> str:
        try:
            return self._fernet.decrypt(token.encode("ascii")).decode("utf-8")
        except InvalidToken as exc:  # pragma: no cover - defensive
            raise ValueError("Failed to decrypt secret (wrong key or corrupt data)") from exc


def _derive_dev_key(seed: str) -> str:
    """Deterministically derive a valid Fernet key from a seed string.

    Only used when no key is configured in a non-production environment so the
    test suite and local harness are runnable out of the box.
    """
    digest = hashlib.sha256(seed.encode("utf-8")).digest()
    return base64.urlsafe_b64encode(digest).decode("ascii")


def resolve_encryption_key(settings: Settings) -> str:
    key = settings.secret_encryption_key
    if key:
        return key
    if settings.is_production:
        raise RuntimeError(
            "SECRET_ENCRYPTION_KEY must be set in production. "
            "Generate one with: python -c \"from cryptography.fernet import Fernet; "
            "print(Fernet.generate_key().decode())\""
        )
    return _derive_dev_key(f"{settings.app_name}:{settings.environment}")


_cipher: SecretCipher | None = None


def get_cipher() -> SecretCipher:
    global _cipher
    if _cipher is None:
        _cipher = SecretCipher(resolve_encryption_key(get_settings()))
    return _cipher


def reset_cipher_cache() -> None:
    """Test hook: force re-resolution of the cipher (e.g. after changing env)."""
    global _cipher
    _cipher = None
