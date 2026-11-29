"""Anthropic Model Provider Adapter."""

from __future__ import annotations

import httpx

from app.services.providers.base import ModelProviderAdapter, ValidationResult


class AnthropicAdapter(ModelProviderAdapter):
    provider_id = "anthropic"
    display_name = "Anthropic"
    icon = "psychology"
    default_base_url = "https://api.anthropic.com/v1"
    key_placeholder = "sk-ant-..."
    description = "Claude 3.7 Sonnet, Claude 3.5 Sonnet, Claude 3.5 Haiku"

    DEFAULT_MODELS = [
        "claude-3-7-sonnet-latest",
        "claude-3-5-sonnet-latest",
        "claude-3-5-haiku-latest",
        "claude-3-opus-latest",
    ]

    def matches_key_format(self, api_key: str) -> bool:
        return api_key.strip().startswith("sk-ant-")

    async def validate_credentials(
        self, api_key: str, base_url: str | None = None, **kwargs
    ) -> ValidationResult:
        url = (base_url or self.default_base_url).rstrip("/") + "/models"
        headers = {
            "x-api-key": api_key.strip(),
            "anthropic-version": "2023-06-01",
        }
        try:
            async with httpx.AsyncClient(timeout=10.0) as client:
                resp = await client.get(url, headers=headers)
                if resp.status_code == 200:
                    data = resp.json()
                    raw_models = data.get("data", [])
                    models = [
                        m["id"]
                        for m in raw_models
                        if isinstance(m, dict) and "id" in m and m["id"].startswith("claude-")
                    ]
                    if not models:
                        models = self.DEFAULT_MODELS
                    return ValidationResult(
                        valid=True,
                        detail="Successfully authenticated with Anthropic",
                        models=models,
                        raw_info=data,
                    )
                elif resp.status_code in (401, 403):
                    return ValidationResult(
                        valid=False,
                        detail="Invalid Anthropic API key or unauthorized",
                    )
                else:
                    # Fallback to key format check if /models returned non-200 (e.g. older API version)
                    if self.matches_key_format(api_key):
                        return ValidationResult(
                            valid=True,
                            detail="Anthropic key recognized",
                            models=self.DEFAULT_MODELS,
                        )
                    return ValidationResult(
                        valid=False,
                        detail=f"Anthropic API returned {resp.status_code}: {resp.text[:120]}",
                    )
        except Exception as exc:
            if self.matches_key_format(api_key):
                return ValidationResult(
                    valid=True,
                    detail=f"Key recognized (offline mode: {exc})",
                    models=self.DEFAULT_MODELS,
                )
            return ValidationResult(valid=False, detail=f"Validation request failed: {exc}")

    async def list_models(
        self, api_key: str, base_url: str | None = None, **kwargs
    ) -> list[str]:
        res = await self.validate_credentials(api_key, base_url=base_url)
        return res.models if res.valid and res.models else self.DEFAULT_MODELS
