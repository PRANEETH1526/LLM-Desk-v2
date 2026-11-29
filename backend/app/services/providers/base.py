"""Base abstraction for Model Provider Adapters.

Defines the adapter interface and data transfer objects for dynamic provider
detection, credential validation, model enumeration, and request formatting.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any


@dataclass
class ValidationResult:
    valid: bool
    detail: str = ""
    models: list[str] = field(default_factory=list)
    raw_info: dict[str, Any] = field(default_factory=dict)


@dataclass
class DetectionResult:
    detected: bool
    provider_id: str | None = None
    display_name: str | None = None
    models: list[str] = field(default_factory=list)
    base_url: str | None = None
    requires_custom_config: bool = False
    confidence: float = 0.0
    suggested_candidates: list[str] = field(default_factory=list)


@dataclass
class ProviderCatalogItem:
    provider_id: str
    display_name: str
    icon: str
    default_base_url: str | None = None
    key_placeholder: str = "Paste API key"
    description: str = ""
    is_custom: bool = False


class ModelProviderAdapter(ABC):
    """Abstract interface that every model provider integration must implement.

    New providers (OpenAI, Anthropic, Gemini, Mistral, Groq, Ollama, self-hosted, etc.)
    can be plugged in without modifying application routers or UI logic.
    """

    provider_id: str
    display_name: str
    icon: str = "bolt"
    default_base_url: str | None = None
    key_placeholder: str = "Paste API key"
    description: str = ""
    is_custom: bool = False

    @abstractmethod
    def matches_key_format(self, api_key: str) -> bool:
        """Heuristic check based on known key prefixes/patterns."""
        pass

    @abstractmethod
    async def validate_credentials(
        self, api_key: str, base_url: str | None = None, **kwargs
    ) -> ValidationResult:
        """Validates credentials by pinging the provider API."""
        pass

    @abstractmethod
    async def list_models(
        self, api_key: str, base_url: str | None = None, **kwargs
    ) -> list[str]:
        """Fetches list of available models from the provider."""
        pass

    def get_catalog_item(self) -> ProviderCatalogItem:
        return ProviderCatalogItem(
            provider_id=self.provider_id,
            display_name=self.display_name,
            icon=self.icon,
            default_base_url=self.default_base_url,
            key_placeholder=self.key_placeholder,
            description=self.description,
            is_custom=self.is_custom,
        )
