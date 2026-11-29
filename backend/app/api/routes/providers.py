"""Provider detection, validation, connection, and model management routes."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user, get_db
from app.db.models import User
from app.schemas.providers import (
    ProviderCatalogItemOut,
    ProviderConnectionOut,
    ProviderConnectRequest,
    ProviderDetectRequest,
    ProviderDetectResponse,
    ProviderValidateRequest,
    ProviderValidateResponse,
)
from app.services import credentials as cred_service
from app.services.providers.registry import provider_registry

router = APIRouter(tags=["providers"])


@router.get("/catalog", response_model=list[ProviderCatalogItemOut])
async def get_provider_catalog():
    """Returns known provider templates/shortcuts for UI display."""
    items = provider_registry.get_catalog()
    return [
        ProviderCatalogItemOut(
            provider_id=item.provider_id,
            display_name=item.display_name,
            icon=item.icon,
            default_base_url=item.default_base_url,
            key_placeholder=item.key_placeholder,
            description=item.description,
            is_custom=item.is_custom,
        )
        for item in items
    ]


@router.post("/detect", response_model=ProviderDetectResponse)
async def detect_provider(payload: ProviderDetectRequest):
    """Auto-detect provider and fetch live models from the given API key / endpoint."""
    res = await provider_registry.detect_provider(payload.api_key, base_url=payload.base_url)
    return ProviderDetectResponse(
        detected=res.detected,
        provider_id=res.provider_id,
        name=res.display_name,
        models=res.models,
        base_url=res.base_url,
        requires_custom_config=res.requires_custom_config,
        suggested_candidates=res.suggested_candidates,
    )


@router.post("/validate", response_model=ProviderValidateResponse)
async def validate_provider(payload: ProviderValidateRequest):
    """Validate credentials and fetch models for a specific provider."""
    res = await provider_registry.validate_provider(
        payload.provider_id, payload.api_key, base_url=payload.base_url
    )
    adapter = provider_registry.get(payload.provider_id)
    name = adapter.display_name if adapter else payload.provider_id.title()
    return ProviderValidateResponse(
        valid=res.valid,
        detail=res.detail,
        provider_id=payload.provider_id,
        name=name,
        models=res.models,
    )


@router.post("/connect", response_model=ProviderConnectionOut, status_code=status.HTTP_201_CREATED)
async def connect_provider(
    payload: ProviderConnectRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Validate, encrypt, and store a model provider connection."""
    adapter = provider_registry.get(payload.provider_id)
    name = payload.name or (adapter.display_name if adapter else payload.provider_id.title())

    # Label stores custom base_url ONLY if it is a truly custom endpoint
    req_base = (payload.base_url or "").strip()
    is_custom_base = bool(req_base and (not adapter or req_base != (adapter.default_base_url or "").strip()))
    label = req_base if is_custom_base else (payload.label or "default")

    # Fetch models for caching / response
    models = await provider_registry.list_models(
        payload.provider_id, payload.api_key, base_url=payload.base_url
    )

    # Save credential securely, with the discovered models so later listings
    # (GET /providers) show this connection's real models.
    cred = await cred_service.create_credential(
        db,
        user_id=user.id,
        kind="llm_provider",
        provider_name=payload.provider_id,
        secret=payload.api_key,
        label=label,
        models=models,
    )

    return ProviderConnectionOut(
        id=cred.id,
        provider=cred.provider_name,
        name=name,
        status="connected",
        hint=cred_service.hint_for(cred),
        base_url=payload.base_url or (adapter.default_base_url if adapter else None),
        models=models,
        created_at=cred.created_at,
    )


@router.get("", response_model=list[ProviderConnectionOut])
async def list_connected_providers(
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """List all connected model providers for the current user."""
    creds = await cred_service.list_credentials(db, user.id)
    llm_creds = [c for c in creds if c.kind == "llm_provider"]
    result: list[ProviderConnectionOut] = []

    for c in llm_creds:
        adapter = provider_registry.get(c.provider_name)
        display_name = adapter.display_name if adapter else c.provider_name.title()
        base_url = c.label if (c.label and c.label.startswith("http")) else (adapter.default_base_url if adapter else None)

        # Prefer the models discovered when this connection was made. Fall back
        # to the adapter's curated list only for credentials stored without
        # discovery (POST /credentials, or rows that predate the column).
        if c.models:
            models = [str(m) for m in c.models]
        else:
            models = getattr(adapter, "DEFAULT_MODELS", ["default"]) if adapter else ["default"]

        result.append(
            ProviderConnectionOut(
                id=c.id,
                provider=c.provider_name,
                name=display_name,
                status="connected",
                hint=cred_service.hint_for(c),
                base_url=base_url,
                models=models,
                created_at=c.created_at,
            )
        )
    return result


@router.get("/{credential_id}/models", response_model=list[str])
async def get_provider_models(
    credential_id: str,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Live-fetch models for an existing connected provider."""
    try:
        cred = await cred_service.get_credential(db, user.id, credential_id)
    except cred_service.CredentialNotFound:
        raise HTTPException(status_code=404, detail="Provider connection not found")

    secret = await cred_service.get_decrypted_secret(db, user.id, credential_id)
    base_url = cred.label if (cred.label and cred.label.startswith("http")) else None
    models = await provider_registry.list_models(cred.provider_name, secret, base_url=base_url)
    return models


@router.delete("/{credential_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_provider_connection(
    credential_id: str,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Delete a provider connection."""
    try:
        cred = await cred_service.get_credential(db, user.id, credential_id)
    except cred_service.CredentialNotFound:
        raise HTTPException(status_code=404, detail="Provider connection not found")
    await db.delete(cred)
    await db.commit()
