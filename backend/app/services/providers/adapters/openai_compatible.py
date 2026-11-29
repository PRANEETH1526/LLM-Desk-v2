"""Generic OpenAI-Compatible Model Provider Adapter."""

from __future__ import annotations

import httpx

from app.services.providers.base import ModelProviderAdapter, ValidationResult


class OpenAICompatibleAdapter(ModelProviderAdapter):
    provider_id = "openai_compatible"
    display_name = "Custom / OpenAI-compatible API"
    icon = "settings"
    default_base_url = "https://api.openai.com/v1"
    key_placeholder = "API key (or leave empty if unauthenticated)"
    description = "Self-hosted vLLM, Ollama, OpenRouter, Together AI, or custom endpoint"
    is_custom = True

    DEFAULT_MODELS = ["default"]

    def matches_key_format(self, api_key: str) -> bool:
        # Generic adapter does not claim exclusive prefix ownership unless explicit
        return False

    async def validate_credentials(
        self, api_key: str, base_url: str | None = None, **kwargs
    ) -> ValidationResult:
        if not base_url:
            return ValidationResult(
                valid=False,
                detail="A Base URL is required for custom / OpenAI-compatible endpoints.",
            )

        clean_base = base_url.strip().rstrip("/")
        models_url = f"{clean_base}/models" if not clean_base.endswith("/models") else clean_base
        headers = {}
        if api_key and api_key.strip():
            headers["Authorization"] = f"Bearer {api_key.strip()}"

        try:
            async with httpx.AsyncClient(timeout=10.0) as client:
                resp = await client.get(models_url, headers=headers)
                if resp.status_code == 200:
                    data = resp.json()
                    models = []
                    raw_data = data.get("data", []) if isinstance(data, dict) else (data if isinstance(data, list) else [])
                    for item in raw_data:
                        if isinstance(item, dict) and "id" in item:
                            models.append(item["id"])
                        elif isinstance(item, str):
                            models.append(item)
                    if not models and isinstance(data, dict) and "models" in data:
                        for item in data["models"]:
                            if isinstance(item, dict) and "name" in item:
                                models.append(item["name"])

                    return ValidationResult(
                        valid=True,
                        detail="Successfully validated custom OpenAI-compatible endpoint",
                        models=models or ["custom-model"],
                        raw_info=data if isinstance(data, dict) else {"data": raw_data},
                    )
                elif resp.status_code in (401, 403):
                    return ValidationResult(
                        valid=False,
                        detail="Authentication failed: invalid API key for this endpoint",
                    )
                else:
                    return ValidationResult(
                        valid=False,
                        detail=f"Endpoint returned HTTP {resp.status_code}: {resp.text[:120]}",
                    )
        except Exception as exc:
            return ValidationResult(
                valid=False,
                detail=f"Failed to connect to endpoint ({clean_base}): {exc}",
            )

    async def list_models(
        self, api_key: str, base_url: str | None = None, **kwargs
    ) -> list[str]:
        res = await self.validate_credentials(api_key, base_url=base_url)
        return res.models if res.valid and res.models else ["custom-model"]
