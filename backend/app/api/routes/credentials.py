"""BYOK credential endpoints: add/list/delete/validate.

Secrets are encrypted at rest by the credential service. They are never returned
in responses — only metadata and a 4-char hint.
"""

from __future__ import annotations

from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user, get_db
from app.db.models import User
from app.schemas.credentials import (
    CredentialCreate,
    CredentialOut,
    CredentialValidationResult,
)
from app.services import credentials as cred_service
from app.services import github

router = APIRouter(tags=["credentials"])


def _to_out(cred) -> CredentialOut:
    return CredentialOut(
        id=cred.id,
        kind=cred.kind,
        provider_name=cred.provider_name,
        label=cred.label,
        hint=cred_service.hint_for(cred),
        created_at=cred.created_at,
        last_validated_at=cred.last_validated_at,
    )


@router.post("", response_model=CredentialOut, status_code=status.HTTP_201_CREATED)
async def add_credential(
    payload: CredentialCreate,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    cred = await cred_service.create_credential(
        db,
        user_id=user.id,
        kind=payload.kind.value,
        provider_name=payload.provider_name,
        secret=payload.secret,
        label=payload.label,
    )
    return _to_out(cred)


@router.get("", response_model=list[CredentialOut])
async def list_credentials(
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    creds = await cred_service.list_credentials(db, user.id)
    return [_to_out(c) for c in creds]


@router.delete("/{credential_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_credential(
    credential_id: str,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    try:
        cred = await cred_service.get_credential(db, user.id, credential_id)
    except cred_service.CredentialNotFound:
        raise HTTPException(status_code=404, detail="Credential not found")
    await db.delete(cred)
    await db.commit()


@router.post("/{credential_id}/validate", response_model=CredentialValidationResult)
async def validate_credential(
    credential_id: str,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    try:
        cred = await cred_service.get_credential(db, user.id, credential_id)
    except cred_service.CredentialNotFound:
        raise HTTPException(status_code=404, detail="Credential not found")

    secret = await cred_service.get_decrypted_secret(db, user.id, credential_id)

    if cred.kind == "git_host":
        valid, detail = await github.validate_token(secret)
    else:
        # LLM provider key validation happens through the model router; a
        # non-empty key is accepted here and verified on first real use.
        valid, detail = (bool(secret), "stored (verified on first model call)")

    if valid:
        cred.last_validated_at = datetime.now(timezone.utc)
        await db.commit()

    return CredentialValidationResult(id=cred.id, valid=valid, detail=detail)
