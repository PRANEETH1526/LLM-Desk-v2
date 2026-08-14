"""Attachment endpoints.

Flow:
  1. POST /attachments        -> creates a record, returns an upload target.
  2. Client uploads the bytes -> directly to object storage (S3/MinIO) via the
     pre-signed URL, or (local dev) PUT to /attachments/blob/{key}.
  3. POST /attachments/{id}/complete marks it uploaded (verifies presence).
The attachment id is then referenced when posting a message; image attachments
are passed to the model as multimodal input.
"""

from __future__ import annotations

import os

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user, get_db
from app.db.models import Attachment, User
from app.schemas.attachments import (
    AttachmentCreate,
    AttachmentCreated,
    AttachmentOut,
)
from app.services.storage import StorageError, get_storage

router = APIRouter(tags=["attachments"])

_MAX_UPLOAD_BYTES = 25 * 1024 * 1024  # 25 MB


def _to_out(att: Attachment) -> AttachmentOut:
    return AttachmentOut(
        id=att.id,
        kind=att.kind,
        mime_type=att.mime_type,
        filename=os.path.basename(att.storage_key),
        size_bytes=att.size_bytes,
        uploaded=att.uploaded,
        created_at=att.created_at,
    )


@router.post("", response_model=AttachmentCreated, status_code=status.HTTP_201_CREATED)
async def create_attachment(
    payload: AttachmentCreate,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    storage = get_storage()
    att = Attachment(
        user_id=user.id,
        storage_key="",  # set after we have the id
        mime_type=payload.mime_type,
        kind=payload.kind.value,
        uploaded=False,
    )
    db.add(att)
    await db.commit()
    await db.refresh(att)

    att.storage_key = storage.key_for(user.id, att.id, payload.filename)
    await db.commit()

    if storage.supports_presign:
        upload_url = storage.presigned_put(att.storage_key, payload.mime_type)
        direct = True
    else:
        upload_url = f"/attachments/blob/{att.storage_key}"
        direct = False

    return AttachmentCreated(
        id=att.id,
        storage_key=att.storage_key,
        upload_url=upload_url,
        direct=direct,
    )


@router.put("/blob/{key:path}", status_code=status.HTTP_204_NO_CONTENT)
async def upload_blob(
    key: str,
    request: Request,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Local-dev direct upload target. Enforces that the key belongs to the user."""
    if not key.startswith(f"users/{user.id}/"):
        raise HTTPException(status_code=403, detail="Not your storage key")
    body = await request.body()
    if len(body) > _MAX_UPLOAD_BYTES:
        raise HTTPException(status_code=413, detail="File too large")

    storage = get_storage()
    att = await _find_by_key(db, user.id, key)
    if att is None:
        raise HTTPException(status_code=404, detail="Attachment not found")
    await storage.put_bytes(key, body, att.mime_type)
    att.uploaded = True
    att.size_bytes = len(body)
    await db.commit()


@router.get("/blob/{key:path}")
async def download_blob(
    key: str,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    if not key.startswith(f"users/{user.id}/"):
        raise HTTPException(status_code=403, detail="Not your storage key")
    storage = get_storage()
    att = await _find_by_key(db, user.id, key)
    if att is None:
        raise HTTPException(status_code=404, detail="Attachment not found")
    try:
        data = await storage.get_bytes(key)
    except StorageError:
        raise HTTPException(status_code=404, detail="Object not uploaded")
    return Response(content=data, media_type=att.mime_type)


@router.post("/{attachment_id}/complete", response_model=AttachmentOut)
async def complete_upload(
    attachment_id: str,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    att = await db.get(Attachment, attachment_id)
    if att is None or att.user_id != user.id:
        raise HTTPException(status_code=404, detail="Attachment not found")
    storage = get_storage()
    if not await storage.exists(att.storage_key):
        raise HTTPException(status_code=409, detail="No uploaded object found for this attachment")
    att.uploaded = True
    await db.commit()
    return _to_out(att)


@router.get("/{attachment_id}", response_model=AttachmentOut)
async def get_attachment(
    attachment_id: str,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    att = await db.get(Attachment, attachment_id)
    if att is None or att.user_id != user.id:
        raise HTTPException(status_code=404, detail="Attachment not found")
    return _to_out(att)


async def _find_by_key(db, user_id: str, key: str) -> Attachment | None:
    from sqlalchemy import select

    return await db.scalar(
        select(Attachment).where(
            Attachment.user_id == user_id, Attachment.storage_key == key
        )
    )
