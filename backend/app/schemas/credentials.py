"""Credential (BYOK) request/response schemas.

The plaintext secret is only ever accepted on input and is never returned. List
responses expose metadata plus a redacted hint (last 4 chars) so a user can tell
their keys apart without the secret being retrievable.
"""

from __future__ import annotations

from datetime import datetime
from enum import Enum

from pydantic import BaseModel, Field


class CredentialKind(str, Enum):
    llm_provider = "llm_provider"
    git_host = "git_host"
    # Remote compute the user connects for heavier/long-running tasks (e.g. an
    # Oracle Free Cloud sandbox). provider_name = "oracle"; label holds the
    # endpoint URL, secret holds the access token.
    compute_host = "compute_host"


class CredentialCreate(BaseModel):
    kind: CredentialKind
    provider_name: str = Field(min_length=1, max_length=64)  # openai, anthropic, github...
    secret: str = Field(min_length=1, max_length=8192)
    label: str = Field(default="default", max_length=128)


class CredentialOut(BaseModel):
    id: str
    kind: CredentialKind
    provider_name: str
    label: str
    hint: str  # last 4 chars, e.g. "…a1b2"
    created_at: datetime
    last_validated_at: datetime | None = None

    model_config = {"from_attributes": True}


class CredentialValidationResult(BaseModel):
    id: str
    valid: bool
    detail: str | None = None
