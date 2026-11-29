"""Mistral AI Provider Adapter."""

from __future__ import annotations

import httpx

from app.services.providers.base import ModelProviderAdapter, ValidationResult


class MistralAdapter(ModelProviderAdapter):
    provider_id = "mistral"
    display_name = "Mistral AI"
    icon = "wind_power"
    default_base_url = "https://api.mistral.ai/v1"
    key_placeholder = "Paste Mistral API key"
    description = "Codestral, Mistral Large, Mistral Small, Pixtral"

    DEFAULT_MODELS = [
        "codestral-latest",
        "mistral-large-latest",
        "mistral-small-latest",
        "pixtral-large-latest",
    ]

    def matches_key_format(self, api_key: str) -> bool:
        # Mistral keys are 32 alphanumeric chars (sometimes starting with specific characters)
        return False

    async def validate_credentials(
        self, api_key: str, base_url: str | None = None, **kwargs
    ) -> ValidationResult:
        url = (base_url or self.default_base_url).rstrip("/") + "/models"
        headers = {"Authorization": f"Bearer {api_key.strip()}"}
        try:
            async with httpx.AsyncClient(timeout=10.0) as client:
                resp = await client.get(url, headers=headers)
                if resp.status_code == 200:
                    data = resp.json()
                    models = [
                        m["id"]
                        for m in data.get("data", [])
                        if isinstance(m, dict) and "id" in m
                    ]
                    return ValidationResult(
                        valid=True,
                        detail="Successfully authenticated with Mistral AI",
                        models=models or self.DEFAULT_MODELS,
                        raw_info=data,
                    )
                elif resp.status_code in (401, 403):
                    return ValidationResult(valid=False, detail="Invalid Mistral API key")
                else:
                    return ValidationResult(
                        valid=False,
                        detail=f"Mistral API returned HTTP {resp.status_code}",
                    )
        except Exception as exc:
            return ValidationResult(valid=False, detail=f"Mistral validation failed: {exc}")

    async def list_models(
        self, api_key: str, base_url: str | None = None, **kwargs
    ) -> list[str]:
        res = await self.validate_credentials(api_key, base_url=base_url)
        return res.models if res.valid and res.models else self.DEFAULT_MODELS
