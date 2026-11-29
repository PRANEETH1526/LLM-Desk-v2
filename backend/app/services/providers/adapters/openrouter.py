"""OpenRouter Provider Adapter."""

from __future__ import annotations

import httpx

from app.services.providers.base import ModelProviderAdapter, ValidationResult


class OpenRouterAdapter(ModelProviderAdapter):
    provider_id = "openrouter"
    display_name = "OpenRouter"
    icon = "route"
    default_base_url = "https://openrouter.ai/api/v1"
    key_placeholder = "sk-or-v1-..."
    description = "Unified access to 200+ models (Claude, Llama, DeepSeek, Gemini)"

    DEFAULT_MODELS = [
        "anthropic/claude-3.5-sonnet",
        "openai/gpt-4o",
        "openai/gpt-4o-mini",
        "deepseek/deepseek-chat",
        "google/gemini-2.5-flash",
        "meta-llama/llama-3.3-70b-instruct",
    ]

    def matches_key_format(self, api_key: str) -> bool:
        return api_key.strip().startswith("sk-or-")

    async def validate_credentials(
        self, api_key: str, base_url: str | None = None, **kwargs
    ) -> ValidationResult:
        url = (base_url or self.default_base_url).rstrip("/") + "/models"
        headers = {
            "Authorization": f"Bearer {api_key.strip()}",
            "HTTP-Referer": "https://llm-desk.app",
            "X-Title": "LLM Desk Agent",
        }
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
                    # Filter for top curated models, excluding experimental or batch variants
                    curated = [
                        m for m in models
                        if not m.startswith("~")
                        and ":batch" not in m
                        and any(k in m for k in (
                            "claude-3.5", "claude-3-7", "gpt-4o",
                            "deepseek-chat", "deepseek-r1",
                            "llama-3.3", "gemini-2.5", "gemini-1.5"
                        ))
                    ]
                    return ValidationResult(
                        valid=True,
                        detail="Successfully authenticated with OpenRouter",
                        models=curated or models[:25] or self.DEFAULT_MODELS,
                        raw_info=data,
                    )
                elif resp.status_code in (401, 403):
                    return ValidationResult(valid=False, detail="Invalid OpenRouter API key")
                else:
                    if self.matches_key_format(api_key):
                        return ValidationResult(
                            valid=True,
                            detail="OpenRouter key recognized",
                            models=self.DEFAULT_MODELS,
                        )
                    return ValidationResult(
                        valid=False,
                        detail=f"OpenRouter returned HTTP {resp.status_code}",
                    )
        except Exception as exc:
            if self.matches_key_format(api_key):
                return ValidationResult(
                    valid=True,
                    detail=f"Key recognized (offline mode: {exc})",
                    models=self.DEFAULT_MODELS,
                )
            return ValidationResult(valid=False, detail=f"OpenRouter validation failed: {exc}")

    async def list_models(
        self, api_key: str, base_url: str | None = None, **kwargs
    ) -> list[str]:
        res = await self.validate_credentials(api_key, base_url=base_url)
        return res.models if res.valid and res.models else self.DEFAULT_MODELS
