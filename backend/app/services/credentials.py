"""Credential storage service.

Central place that encrypts on write and decrypts on read, so the plaintext
secret never lives in the ORM layer or logs. Used by the credentials API and by
the session/agent layers that need the actual LLM key or GitHub PAT.
"""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Credential
from app.security.crypto import get_cipher


class CredentialNotFound(Exception):
    pass


def secret_hint(secret: str) -> str:
    tail = secret[-4:] if len(secret) >= 4 else secret
    return f"…{tail}"


async def create_credential(
    db: AsyncSession,
    *,
    user_id: str,
    kind: str,
    provider_name: str,
    secret: str,
    label: str = "default",
    models: list[str] | None = None,
) -> Credential:
    cred = Credential(
        user_id=user_id,
        kind=kind,
        provider_name=provider_name.lower().strip(),
        encrypted_secret=get_cipher().encrypt(secret),
        label=label,
        models=models or None,
    )
    db.add(cred)
    await db.commit()
    await db.refresh(cred)
    return cred


async def list_credentials(db: AsyncSession, user_id: str) -> list[Credential]:
    result = await db.scalars(
        select(Credential).where(Credential.user_id == user_id).order_by(Credential.created_at)
    )
    return list(result)


async def get_credential(db: AsyncSession, user_id: str, credential_id: str) -> Credential:
    cred = await db.get(Credential, credential_id)
    if cred is None or cred.user_id != user_id:
        raise CredentialNotFound(credential_id)
    return cred


async def get_decrypted_secret(db: AsyncSession, user_id: str, credential_id: str) -> str:
    cred = await get_credential(db, user_id, credential_id)
    return get_cipher().decrypt(cred.encrypted_secret)


async def find_secret(
    db: AsyncSession,
    *,
    user_id: str,
    kind: str,
    provider_name: str | None = None,
) -> tuple[Credential, str] | None:
    """Find a credential by kind (+optional provider) and return (cred, plaintext)."""
    stmt = select(Credential).where(
        Credential.user_id == user_id, Credential.kind == kind
    )
    if provider_name:
        stmt = stmt.where(Credential.provider_name == provider_name.lower().strip())
    cred = await db.scalar(stmt.order_by(Credential.created_at.desc()))
    if cred is None:
        return None
    return cred, get_cipher().decrypt(cred.encrypted_secret)


def hint_for(cred: Credential) -> str:
    try:
        return secret_hint(get_cipher().decrypt(cred.encrypted_secret))
    except Exception:  # pragma: no cover - defensive
        return "…????"
