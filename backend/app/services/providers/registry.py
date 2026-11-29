"""Provider Registry and Dynamic Discovery System.

Central registry that coordinates pluggable provider adapters, executes
multi-layer key detection heuristics, runs live credential validation tests,
and generates catalog metadata for client UI consumption.
"""

from __future__ import annotations

from typing import Dict, List, Optional

from app.logging import get_logger
from app.services.providers.adapters import (
    AnthropicAdapter,
    DeepSeekAdapter,
    GeminiAdapter,
    GroqAdapter,
    MistralAdapter,
    OllamaAdapter,
    OpenAIAdapter,
    OpenAICompatibleAdapter,
    OpenRouterAdapter,
)
from app.services.providers.base import (
    DetectionResult,
    ModelProviderAdapter,
    ProviderCatalogItem,
    ValidationResult,
)

log = get_logger("provider_registry")


class ProviderRegistry:
    def __init__(self):
        self._adapters: Dict[str, ModelProviderAdapter] = {}
        self._register_defaults()

    def register(self, adapter: ModelProviderAdapter) -> None:
        """Register a new provider adapter."""
        self._adapters[adapter.provider_id.lower().strip()] = adapter

    def get(self, provider_id: str) -> Optional[ModelProviderAdapter]:
        """Get an adapter by provider_id. Defaults to OpenAICompatibleAdapter if custom."""
        pid = provider_id.lower().strip()
        if pid in self._adapters:
            return self._adapters[pid]
        # If generic or custom_*, return OpenAICompatibleAdapter
        if "custom" in pid or "openai" in pid:
            return self._adapters.get("openai_compatible")
        return None

    def list_adapters(self) -> List[ModelProviderAdapter]:
        return list(self._adapters.values())

    def get_catalog(self) -> List[ProviderCatalogItem]:
        """Returns catalog items for UI shortcuts and display."""
        # Order: OpenAI, Anthropic, Gemini, Groq, Mistral, DeepSeek, OpenRouter, Ollama, OpenAI-compatible
        order = [
            "openai",
            "anthropic",
            "gemini",
            "groq",
            "mistral",
            "deepseek",
            "openrouter",
            "ollama",
            "openai_compatible",
        ]
        items: List[ProviderCatalogItem] = []
        for pid in order:
            if pid in self._adapters:
                items.append(self._adapters[pid].get_catalog_item())
        for pid, adapter in self._adapters.items():
            if pid not in order:
                items.append(adapter.get_catalog_item())
        return items

    async def detect_provider(
        self, api_key: str, base_url: Optional[str] = None
    ) -> DetectionResult:
        """Multi-layer provider detection:

        1. If custom base_url provided, test with OpenAICompatibleAdapter.
        2. Check known key prefixes / formats across registered adapters.
        3. For matching candidate(s), validate credentials and fetch live models.
        4. If ambiguous / unrecognized, return structured fallback prompt info.
        """
        key = api_key.strip()
        if not key and not base_url:
            return DetectionResult(detected=False, requires_custom_config=True)

        # Layer 1: Custom base_url provided
        if base_url and base_url.strip():
            custom_adapter = self._adapters.get("openai_compatible")
            if custom_adapter:
                res = await custom_adapter.validate_credentials(key, base_url=base_url)
                if res.valid:
                    return DetectionResult(
                        detected=True,
                        provider_id="openai_compatible",
                        display_name="Custom API",
                        models=res.models,
                        base_url=base_url.strip(),
                        confidence=1.0,
                    )

        # Layer 2: Known key format heuristic matching
        matching_adapters: List[ModelProviderAdapter] = []
        for adapter in self._adapters.values():
            if adapter.matches_key_format(key):
                matching_adapters.append(adapter)

        # Layer 3: Validation test on matching candidate
        if len(matching_adapters) == 1:
            candidate = matching_adapters[0]
            val_res = await candidate.validate_credentials(key, base_url=base_url)
            if val_res.valid:
                return DetectionResult(
                    detected=True,
                    provider_id=candidate.provider_id,
                    display_name=candidate.display_name,
                    models=val_res.models,
                    base_url=candidate.default_base_url,
                    confidence=1.0,
                )
            # If offline / key format definitely matched
            return DetectionResult(
                detected=True,
                provider_id=candidate.provider_id,
                display_name=candidate.display_name,
                models=val_res.models or getattr(candidate, "DEFAULT_MODELS", []),
                base_url=candidate.default_base_url,
                confidence=0.8,
            )

        elif len(matching_adapters) > 1:
            # Try validating each candidate
            for candidate in matching_adapters:
                val_res = await candidate.validate_credentials(key, base_url=base_url)
                if val_res.valid:
                    return DetectionResult(
                        detected=True,
                        provider_id=candidate.provider_id,
                        display_name=candidate.display_name,
                        models=val_res.models,
                        base_url=candidate.default_base_url,
                        confidence=0.95,
                    )
            # If none validated explicitly, return primary match
            primary = matching_adapters[0]
            return DetectionResult(
                detected=True,
                provider_id=primary.provider_id,
                display_name=primary.display_name,
                models=getattr(primary, "DEFAULT_MODELS", []),
                base_url=primary.default_base_url,
                confidence=0.7,
                suggested_candidates=[a.provider_id for a in matching_adapters],
            )

        # Layer 4: Unrecognized key format -> Try candidate probe or request fallback
        # Probe common adapters if key looks like standard token
        suggested = ["openai", "anthropic", "gemini", "mistral", "groq", "deepseek", "openai_compatible"]
        return DetectionResult(
            detected=False,
            requires_custom_config=True,
            confidence=0.0,
            suggested_candidates=suggested,
        )

    async def validate_provider(
        self, provider_id: str, api_key: str, base_url: Optional[str] = None
    ) -> ValidationResult:
        """Validate credentials for a specific provider."""
        adapter = self.get(provider_id)
        if not adapter:
            # Fallback to OpenAI-compatible
            adapter = self._adapters.get("openai_compatible")
            if not adapter:
                return ValidationResult(valid=False, detail=f"Provider '{provider_id}' is not supported.")
        return await adapter.validate_credentials(api_key, base_url=base_url)

    async def list_models(
        self, provider_id: str, api_key: str, base_url: Optional[str] = None
    ) -> List[str]:
        """Fetch available models for a provider."""
        adapter = self.get(provider_id)
        if not adapter:
            adapter = self._adapters.get("openai_compatible")
            if not adapter:
                return ["default"]
        return await adapter.list_models(api_key, base_url=base_url)

    def _register_defaults(self) -> None:
        self.register(OpenAIAdapter())
        self.register(AnthropicAdapter())
        self.register(GeminiAdapter())
        self.register(GroqAdapter())
        self.register(MistralAdapter())
        self.register(DeepSeekAdapter())
        self.register(OpenRouterAdapter())
        self.register(OllamaAdapter())
        self.register(OpenAICompatibleAdapter())


# Global singleton instance
provider_registry = ProviderRegistry()
