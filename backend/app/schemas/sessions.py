"""Session + diff + sandbox schemas."""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, Field


class SessionCreate(BaseModel):
    repo_full_name: str = Field(pattern=r"^[^/\s]+/[^/\s]+$")  # owner/repo
    branch: str = Field(default="main", max_length=255)
    model_provider: str = Field(min_length=1, max_length=64)
    model_name: str = Field(min_length=1, max_length=128)


class SessionOut(BaseModel):
    id: str
    repo_full_name: str
    branch: str
    model_provider: str
    model_name: str
    status: str
    last_commit_sha: str | None
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


class DiffOut(BaseModel):
    id: str
    file_path: str
    before: str | None
    after: str | None
    applied: bool
    commit_sha: str | None
    created_at: datetime

    model_config = {"from_attributes": True}


class ApproveRequest(BaseModel):
    message: str = Field(min_length=1, max_length=2000)
    push: bool = Field(default=True)


class ApproveResult(BaseModel):
    committed: bool
    commit_sha: str | None = None
    pushed: bool = False
    files: list[str] = Field(default_factory=list)
    detail: str | None = None


class SandboxStatus(BaseModel):
    live: bool
    sandbox_id: str | None = None
    status: str | None = None
    expires_at: datetime | None = None
