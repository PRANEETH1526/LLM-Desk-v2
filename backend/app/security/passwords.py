"""Password hashing using bcrypt directly.

We use the ``bcrypt`` package directly rather than passlib for reliability on
newer Python runtimes. bcrypt truncates input beyond 72 bytes, so we pre-hash
with SHA-256 to support arbitrary-length passwords safely.
"""

from __future__ import annotations

import base64
import hashlib

import bcrypt


def _prehash(password: str) -> bytes:
    # SHA-256 -> base64 keeps us within bcrypt's 72-byte limit while preserving
    # the full entropy of long passwords.
    digest = hashlib.sha256(password.encode("utf-8")).digest()
    return base64.b64encode(digest)


def hash_password(password: str) -> str:
    return bcrypt.hashpw(_prehash(password), bcrypt.gensalt()).decode("ascii")


def verify_password(password: str, password_hash: str) -> bool:
    try:
        return bcrypt.checkpw(_prehash(password), password_hash.encode("ascii"))
    except (ValueError, TypeError):
        return False
