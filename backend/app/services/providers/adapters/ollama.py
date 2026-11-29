"""Ollama Local Provider Adapter."""

from __future__ import annotations

import httpx

from app.services.providers.base import ModelProviderAdapter, ValidationResult


class OllamaAdapter(ModelProviderAdapter):
    provider_id = "ollama"
    display_name = "Ollama (Local / Self-hosted)"
    icon = "terminal"
    default_base_url = "http://localhost:11434/v1"
    key_placeholder = "Optional (leave empty for default Ollama)"
    description = "Local offline LLMs running on your machine (llama3, qwen, codellama)"
    is_custom = True

    DEFAULT_MODELS = [
        "llama3.2",
        "qwen2.5-coder",
        "deepseek-r1",
        "codellama",
        "mistral",
    ]

    def matches_key_format(self, api_key: str) -> bool:
        return False

    async def validate_credentials(
        self, api_key: str, base_url: str | None = None, **kwargs
    ) -> ValidationResult:
        base = (base_url or self.default_base_url).rstrip("/")
        # Try /v1/models or native /api/tags
        url = f"{base}/models"
        headers = {"Authorization": f"Bearer {api_key.strip()}"} if api_key and api_key.strip() else {}
        try:
            async with httpx.AsyncClient(timeout=6.0) as client:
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
                        detail="Successfully connected to Ollama instance",
                        models=models or self.DEFAULT_MODELS,
                        raw_info=data,
                    )
                else:
                    return ValidationResult(
                        valid=False,
                        detail=f"Ollama endpoint responded with HTTP {resp.status_code}",
                    )
        except Exception as exc:
            return ValidationResult(
                valid=False,
                detail=f"Could not connect to Ollama at {base}: {exc}",
            )

    async def list_models(
        self, api_key: str, base_url: str | None = None, **kwargs
    ) -> list[str]:
        res = await self.validate_credentials(api_key, base_url=base_url)
        return res.models if res.valid and res.models else self.DEFAULT_MODELS
