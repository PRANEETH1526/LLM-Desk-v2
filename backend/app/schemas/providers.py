"""Schemas for provider detection, validation, connection, and catalog."""

from __future__ import annotations

from datetime import datetime
from typing import List, Optional

from pydantic import BaseModel, ConfigDict, Field


class ProviderDetectRequest(BaseModel):
    api_key: str = Field(..., description="API key to inspect and detect provider for")
    base_url: Optional[str] = Field(None, description="Optional custom base URL")


class ProviderDetectResponse(BaseModel):
    detected: bool
    provider_id: Optional[str] = None
    name: Optional[str] = None
    models: List[str] = []
    base_url: Optional[str] = None
    requires_custom_config: bool = False
    suggested_candidates: List[str] = []


class ProviderValidateRequest(BaseModel):
    provider_id: str
    api_key: str
    base_url: Optional[str] = None


class ProviderValidateResponse(BaseModel):
    valid: bool
    detail: str = ""
    provider_id: str
    name: str
    models: List[str] = []


class ProviderConnectRequest(BaseModel):
    provider_id: str
    api_key: str
    base_url: Optional[str] = None
    label: Optional[str] = "default"
    name: Optional[str] = None


class ProviderConnectionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    provider: str
    name: str
    status: str = "connected"
    hint: str
    base_url: Optional[str] = None
    models: List[str] = []
    created_at: Optional[datetime] = None


class ProviderCatalogItemOut(BaseModel):
    provider_id: str
    display_name: str
    icon: str
    default_base_url: Optional[str] = None
    key_placeholder: str
    description: str
    is_custom: bool = False
