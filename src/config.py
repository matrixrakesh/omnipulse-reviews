from __future__ import annotations

from typing import Literal, Optional

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

LLMProvider = Literal["openai", "groq", "gemini", "openai_compatible"]
StoreBackend = Literal["memory", "sqlite"]

PROVIDER_BASE_URLS: dict[str, str] = {
    "openai": "https://api.openai.com/v1",
    "groq": "https://api.groq.com/openai/v1",
    "gemini": "https://generativelanguage.googleapis.com/v1beta/openai/",
}

PROVIDER_DEFAULT_MODELS: dict[str, str] = {
    "openai": "gpt-4o-mini",
    "groq": "llama-3.3-70b-versatile",
    "gemini": "gemini-2.5-flash",
    "openai_compatible": "gpt-4o-mini",
}


class Settings(BaseSettings):
    """Runtime configuration loaded from environment variables or .env file."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # LLM provider settings (OpenAI-compatible)
    llm_provider: LLMProvider = Field(default="openai_compatible")
    llm_api_key: Optional[str] = Field(default=None)
    llm_base_url: Optional[str] = Field(default=None)
    llm_model: Optional[str] = Field(default=None)

    # Optional provider-specific API keys (loaded from .env or environment)
    openai_api_key: Optional[str] = Field(default=None)
    groq_api_key: Optional[str] = Field(default=None)
    gemini_api_key: Optional[str] = Field(default=None)

    # Concurrency & reliability
    llm_max_concurrency: int = Field(default=5, ge=1, le=100)
    llm_timeout_seconds: float = Field(default=30.0, gt=0)
    llm_max_retries: int = Field(default=3, ge=1, le=10)

    # Storage
    store_backend: StoreBackend = Field(default="sqlite")
    sqlite_path: str = Field(default="data/omnipulse.db")

    # Logging
    log_level: str = Field(default="INFO")

    def resolved_base_url(self) -> Optional[str]:
        """Return explicit LLM_BASE_URL or the default URL for the selected provider."""
        if self.llm_base_url:
            return self.llm_base_url
        return PROVIDER_BASE_URLS.get(self.llm_provider)

    def resolved_model(self) -> str:
        """Return explicit LLM_MODEL or the default model for the selected provider."""
        if self.llm_model:
            return self.llm_model
        return PROVIDER_DEFAULT_MODELS.get(self.llm_provider, "gpt-4o-mini")

    def resolved_api_key(self) -> Optional[str]:
        """Return LLM_API_KEY or fall back to the provider-specific key from .env / env."""
        if self.llm_api_key:
            return self.llm_api_key
        key_by_provider = {
            "openai": self.openai_api_key,
            "groq": self.groq_api_key,
            "gemini": self.gemini_api_key,
        }
        return key_by_provider.get(self.llm_provider) or None
