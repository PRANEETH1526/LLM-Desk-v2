"""Message schemas."""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, Field


class MessageCreate(BaseModel):
    content: str = Field(min_length=1, max_length=100_000)
    # Attachment ids previously created via the attachments API (already uploaded).
    attachment_ids: list[str] = Field(default_factory=list)


class MessageAccepted(BaseModel):
    message_id: str
    status: str = "processing"
    events_url: str


class MessageOut(BaseModel):
    id: str
    role: str
    content: str
    created_at: datetime

    model_config = {"from_attributes": True}
