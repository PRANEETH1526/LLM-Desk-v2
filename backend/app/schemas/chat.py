"""Schemas for the plain conversational chat endpoint + persisted threads."""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, Field, field_validator


class ChatRequest(BaseModel):
    # A single new user turn. History is loaded server-side from thread_id.
    message: str = Field(min_length=1, max_length=32000)
    thread_id: str | None = None
    # Optional overrides; default to the user's stored credential + a sane model.
    provider: str | None = Field(default=None, max_length=64)
    model: str | None = Field(default=None, max_length=128)

    @field_validator("message")
    @classmethod
    def _not_blank(cls, v: str) -> str:
        # A whitespace-only turn gives the model nothing to answer, and the
        # thread title is taken from the first non-blank line.
        if not v.strip():
            raise ValueError("message must not be blank")
        return v


class ChatResponse(BaseModel):
    content: str
    thread_id: str
    provider: str
    model: str


class ChatMessageOut(BaseModel):
    role: str
    content: str
    created_at: datetime

    model_config = {"from_attributes": True}


class ChatThreadOut(BaseModel):
    id: str
    title: str
    model_provider: str
    model_name: str
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


class ChatThreadDetail(ChatThreadOut):
    messages: list[ChatMessageOut] = Field(default_factory=list)
