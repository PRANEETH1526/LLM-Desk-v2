"""Attachment schemas."""

from __future__ import annotations

from datetime import datetime
from enum import Enum

from pydantic import BaseModel, Field


class AttachmentKind(str, Enum):
    image = "image"
    file = "file"


class AttachmentCreate(BaseModel):
    filename: str = Field(min_length=1, max_length=255)
    mime_type: str = Field(default="application/octet-stream", max_length=128)
    kind: AttachmentKind = AttachmentKind.file


class AttachmentCreated(BaseModel):
    id: str
    storage_key: str
    upload_url: str
    upload_method: str = "PUT"
    # True when upload_url points directly at object storage (S3/MinIO); False
    # when the client should PUT to this backend (local dev).
    direct: bool


class AttachmentOut(BaseModel):
    id: str
    kind: AttachmentKind
    mime_type: str
    filename: str | None = None
    size_bytes: int | None = None
    uploaded: bool
    created_at: datetime

    model_config = {"from_attributes": True}
