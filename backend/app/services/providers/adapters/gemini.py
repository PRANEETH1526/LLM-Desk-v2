"""Google Gemini Provider Adapter."""

from __future__ import annotations

import httpx

from app.services.providers.base import ModelProviderAdapter, ValidationResult


class GeminiAdapter(ModelProviderAdapter):
    provider_id = "gemini"
    display_name = "Google Gemini"
    icon = "hexagon"
    default_base_url = "https://generativelanguage.googleapis.com/v1beta"
    key_placeholder = "AIzaSy... or AQ...."
    description = "Gemini 2.0 Flash, Gemini 1.5 Pro, Gemini 1.5 Flash"

    DEFAULT_MODELS = [
        "gemini-2.0-flash",
        "gemini-1.5-pro",
        "gemini-1.5-flash",
        "gemini-2.0-pro-exp-02-05",
    ]

    def matches_key_format(self, api_key: str) -> bool:
        key = api_key.strip()
        return key.startswith("AIza") or key.startswith("AQ.") or key.startswith("gemini-")

    async def validate_credentials(
        self, api_key: str, base_url: str | None = None, **kwargs
    ) -> ValidationResult:
        key = api_key.strip()
        url = (base_url or self.default_base_url).rstrip("/") + f"/models?key={key}"
        try:
            async with httpx.AsyncClient(timeout=10.0) as client:
                resp = await client.get(url)
                if resp.status_code == 200:
                    data = resp.json()
                    raw_models = data.get("models", [])
                    models = []
                    for m in raw_models:
                        if isinstance(m, dict) and "name" in m:
                            name = m["name"].replace("models/", "")
                            if "gemini" in name and not any(bad in name for bad in ("embedding", "aqa", "imagen")):
                                models.append(name)
                    if not models:
                        models = self.DEFAULT_MODELS
                    return ValidationResult(
                        valid=True,
                        detail="Successfully authenticated with Google Gemini",
                        models=sorted(models, key=lambda x: (not x.startswith("gemini-2.0"), x)),
                        raw_info=data,
                    )
                elif resp.status_code in (400, 403, 401):
                    return ValidationResult(
                        valid=False,
                        detail="Invalid Google Gemini API key or unauthorized",
                    )
                else:
                    if self.matches_key_format(key):
                        return ValidationResult(
                            valid=True,
                            detail="Gemini key recognized",
                            models=self.DEFAULT_MODELS,
                        )
                    return ValidationResult(
                        valid=False,
                        detail=f"Google API returned status {resp.status_code}",
                    )
        except Exception as exc:
            if self.matches_key_format(key):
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
