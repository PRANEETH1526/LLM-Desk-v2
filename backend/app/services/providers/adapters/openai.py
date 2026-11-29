"""OpenAI Model Provider Adapter."""

from __future__ import annotations

import httpx

from app.services.providers.base import ModelProviderAdapter, ValidationResult


class OpenAIAdapter(ModelProviderAdapter):
    provider_id = "openai"
    display_name = "OpenAI"
    icon = "auto_awesome"
    default_base_url = "https://api.openai.com/v1"
    key_placeholder = "sk-..."
    description = "GPT-4o, GPT-4o-mini, o1, o3-mini"

    # Fallback curated models if live /models endpoint cannot be queried
    DEFAULT_MODELS = [
        "gpt-4o",
        "gpt-4o-mini",
        "o3-mini",
        "o1",
        "o1-mini",
        "gpt-4-turbo",
    ]

    def matches_key_format(self, api_key: str) -> bool:
        key = api_key.strip()
        # Must not match Anthropic sk-ant- or OpenRouter sk-or-
        if key.startswith("sk-ant-") or key.startswith("sk-or-"):
            return False
        return key.startswith("sk-") or key.startswith("sk-proj-") or key.startswith("sk-svcacct-")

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
                    raw_models = data.get("data", [])
                    models = [
                        m["id"]
                        for m in raw_models
                        if isinstance(m, dict) and "id" in m
                        and any(sub in m["id"] for sub in ("gpt-", "o1", "o3", "chatgpt"))
                        and not any(bad in m["id"] for bad in ("embedding", "audio", "whisper", "tts", "realtime"))
                    ]
                    if not models:
                        models = self.DEFAULT_MODELS
                    return ValidationResult(
                        valid=True,
                        detail="Successfully authenticated with OpenAI",
                        models=sorted(models, key=lambda x: (not x.startswith("gpt-4o"), x)),
                        raw_info=data,
                    )
                elif resp.status_code in (401, 403):
                    return ValidationResult(
                        valid=False,
                        detail="Invalid OpenAI API key or insufficient permissions",
                    )
                else:
                    return ValidationResult(
                        valid=False,
                        detail=f"OpenAI API returned status {resp.status_code}: {resp.text[:120]}",
                    )
        except Exception as exc:
            # If network error during validation test, fallback to optimistic validation if format matches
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
