"""Groq Provider Adapter."""

from __future__ import annotations

import httpx

from app.services.providers.base import ModelProviderAdapter, ValidationResult


class GroqAdapter(ModelProviderAdapter):
    provider_id = "groq"
    display_name = "Groq"
    icon = "bolt"
    default_base_url = "https://api.groq.com/openai/v1"
    key_placeholder = "gsk_..."
    description = "Ultra-fast Llama-3.3, Qwen-2.5, DeepSeek-R1, Gemma-2"

    DEFAULT_MODELS = [
        "llama-3.3-70b-versatile",
        "llama-3.1-8b-instant",
        "deepseek-r1-distill-llama-70b",
        "qwen-2.5-32b",
    ]

    def matches_key_format(self, api_key: str) -> bool:
        return api_key.strip().startswith("gsk_")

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
                        if isinstance(m, dict) and "id" in m and m.get("active", True)
                    ]
                    return ValidationResult(
                        valid=True,
                        detail="Successfully authenticated with Groq",
                        models=models or self.DEFAULT_MODELS,
                        raw_info=data,
                    )
                elif resp.status_code in (401, 403):
                    return ValidationResult(valid=False, detail="Invalid Groq API key")
                else:
                    if self.matches_key_format(api_key):
                        return ValidationResult(
                            valid=True,
                            detail="Groq key recognized",
                            models=self.DEFAULT_MODELS,
                        )
                    return ValidationResult(
                        valid=False,
                        detail=f"Groq API returned HTTP {resp.status_code}",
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
