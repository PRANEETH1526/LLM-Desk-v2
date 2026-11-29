"""Tests for dynamic model provider registry, adapters, detection, and endpoints."""

from __future__ import annotations

import pytest

from app.services.providers.base import ModelProviderAdapter, ValidationResult
from app.services.providers.registry import provider_registry


async def test_provider_catalog_endpoint(client):
    r = await client.get("/providers/catalog")
    assert r.status_code == 200
    catalog = r.json()
    assert len(catalog) >= 7
    ids = [item["provider_id"] for item in catalog]
    assert "openai" in ids
    assert "anthropic" in ids
    assert "gemini" in ids
    assert "groq" in ids
    assert "mistral" in ids
    assert "openai_compatible" in ids


async def test_detect_known_key_formats(client):
    # 1. Anthropic key
    r = await client.post("/providers/detect", json={"api_key": "sk-ant-api03-test-12345678"})
    assert r.status_code == 200
    body = r.json()
    assert body["detected"] is True
    assert body["provider_id"] == "anthropic"
    assert "claude-3-5-sonnet-latest" in body["models"]

    # 2. OpenAI key
    r = await client.post("/providers/detect", json={"api_key": "sk-proj-abcd1234efgh5678"})
    assert r.status_code == 200
    body = r.json()
    assert body["detected"] is True
    assert body["provider_id"] == "openai"
    assert "gpt-4o" in body["models"]

    # 3. Gemini key
    r = await client.post("/providers/detect", json={"api_key": "AIzaSyFakeGoogleApiKey1234"})
    assert r.status_code == 200
    body = r.json()
    assert body["detected"] is True
    assert body["provider_id"] == "gemini"
    assert "gemini-1.5-flash" in body["models"]

    # 4. Groq key
    r = await client.post("/providers/detect", json={"api_key": "gsk_testgroqkey123456"})
    assert r.status_code == 200
    body = r.json()
    assert body["detected"] is True
    assert body["provider_id"] == "groq"

    # 5. OpenRouter key
    r = await client.post("/providers/detect", json={"api_key": "sk-or-v1-fakeopenrouterkey"})
    assert r.status_code == 200
    body = r.json()
    assert body["detected"] is True
    assert body["provider_id"] == "openrouter"


async def test_detect_unrecognized_key_fallback(client):
    # Random key with no identifiable prefix
    r = await client.post("/providers/detect", json={"api_key": "random_unrecognized_token_xyz"})
    assert r.status_code == 200
    body = r.json()
    assert body["detected"] is False
    assert body["requires_custom_config"] is True
    assert "openai_compatible" in body["suggested_candidates"]


async def test_detect_with_custom_base_url(client, monkeypatch):
    async def fake_custom_validate(self, api_key, base_url=None, **kwargs):
        return ValidationResult(valid=True, detail="OK", models=["my-local-llama"])

    monkeypatch.setattr(
        "app.services.providers.adapters.openai_compatible.OpenAICompatibleAdapter.validate_credentials",
        fake_custom_validate,
    )

    r = await client.post(
        "/providers/detect",
        json={"api_key": "any-key", "base_url": "http://localhost:8000/v1"},
    )
    assert r.status_code == 200
    body = r.json()
    assert body["detected"] is True
    assert body["provider_id"] == "openai_compatible"
    assert body["models"] == ["my-local-llama"]


async def test_connect_list_models_and_delete_flow(auth_client):
    client, headers, _ = auth_client

    # Connect an Anthropic provider
    r = await client.post(
        "/providers/connect",
        headers=headers,
        json={
            "provider_id": "anthropic",
            "api_key": "sk-ant-api03-secret-key-9988",
        },
    )
    assert r.status_code == 201
    body = r.json()
    conn_id = body["id"]
    assert body["provider"] == "anthropic"
    assert body["name"] == "Anthropic"
    assert body["status"] == "connected"
    assert body["hint"] == "…9988"
    assert "claude-3-5-sonnet-latest" in body["models"]
    assert "secret" not in body
    assert "api_key" not in body

    # Connect a custom OpenAI-compatible provider with base_url
    r = await client.post(
        "/providers/connect",
        headers=headers,
        json={
            "provider_id": "openai_compatible",
            "api_key": "custom-secret-key-1122",
            "base_url": "https://api.together.xyz/v1",
            "name": "Together AI",
        },
    )
    assert r.status_code == 201
    body = r.json()
    custom_id = body["id"]
    assert body["provider"] == "openai_compatible"
    assert body["name"] == "Together AI"
    assert body["hint"] == "…1122"

    # List connected providers
    r = await client.get("/providers", headers=headers)
    assert r.status_code == 200
    conns = r.json()
    assert len(conns) == 2
    providers_set = {c["provider"] for c in conns}
    assert "anthropic" in providers_set
    assert "openai_compatible" in providers_set

    # Live-fetch models for a connection
    r = await client.get(f"/providers/{conn_id}/models", headers=headers)
    assert r.status_code == 200
    models = r.json()
    assert isinstance(models, list)
    assert len(models) > 0

    # Delete connection
    r = await client.delete(f"/providers/{conn_id}", headers=headers)
    assert r.status_code == 204

    # Verify list reflects deletion
    r = await client.get("/providers", headers=headers)
    assert r.status_code == 200
    assert len(r.json()) == 1


async def test_dynamic_custom_adapter_registration():
    """Verify that a brand new provider adapter can be added to the registry with zero code changes elsewhere."""

    class CohereAdapter(ModelProviderAdapter):
        provider_id = "cohere"
        display_name = "Cohere"
        icon = "psychology"

        def matches_key_format(self, api_key: str) -> bool:
            return api_key.startswith("co-")

        async def validate_credentials(self, api_key: str, base_url: str | None = None, **kwargs) -> ValidationResult:
            return ValidationResult(valid=True, models=["command-r-plus", "command-r"])

        async def list_models(self, api_key: str, base_url: str | None = None, **kwargs) -> list[str]:
            return ["command-r-plus", "command-r"]

    provider_registry.register(CohereAdapter())
    assert provider_registry.get("cohere") is not None

    detection = await provider_registry.detect_provider("co-sample-token-12345")
    assert detection.detected is True
    assert detection.provider_id == "cohere"
    assert "command-r-plus" in detection.models


async def test_connect_persists_discovered_models_for_listing(auth_client, monkeypatch):
    """Models discovered at connect time are stored on the credential and served
    by GET /providers on later loads, not the adapter's hardcoded fallback."""
    client, headers, _ = auth_client
    discovered = ["llama-3.1-70b-instruct", "qwen2.5-coder-32b"]

    async def fake_list_models(provider_id, api_key, base_url=None):
        return discovered

    # Hermetic: no call to the (fake) endpoint.
    monkeypatch.setattr(provider_registry, "list_models", fake_list_models)

    r = await client.post(
        "/providers/connect",
        headers=headers,
        json={
            "provider_id": "openai_compatible",
            "api_key": "custom-key-5566",
            "base_url": "https://llm.internal.example/v1",
            "name": "Internal vLLM",
        },
    )
    assert r.status_code == 201, r.text
    assert r.json()["models"] == discovered

    r = await client.get("/providers", headers=headers)
    assert r.status_code == 200
    (conn,) = r.json()
    # Previously OpenAICompatibleAdapter.DEFAULT_MODELS (["default"]), which the
    # client auto-selected as the model name for chat and sessions.
    assert conn["models"] == discovered
    assert conn["base_url"] == "https://llm.internal.example/v1"


async def test_list_falls_back_to_default_models_without_discovery(auth_client):
    """Credentials stored without discovered models (POST /credentials, or rows
    that predate the column) still list the adapter's curated defaults."""
    from app.services.providers.adapters import AnthropicAdapter

    client, headers, _ = auth_client
    r = await client.post(
        "/credentials",
        headers=headers,
        json={"kind": "llm_provider", "provider_name": "anthropic", "secret": "sk-ant-x-1234"},
    )
    assert r.status_code == 201, r.text

    r = await client.get("/providers", headers=headers)
    assert r.status_code == 200
    (conn,) = r.json()
    assert conn["models"] == AnthropicAdapter.DEFAULT_MODELS
