from __future__ import annotations

from typing import ClassVar, Literal, Optional

from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

LLMProvider = Literal["openai", "groq", "gemini", "openai_compatible"]
StoreBackend = Literal["memory", "sqlite"]
LogLevel = Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"]


class Settings(BaseSettings):
    """Runtime configuration loaded from environment variables or .env file."""

    PROVIDER_BASE_URLS: ClassVar[dict[str, str]] = {
        "openai": "https://api.openai.com/v1",
        "groq": "https://api.groq.com/openai/v1",
        "gemini": "https://generativelanguage.googleapis.com/v1beta/openai/",
    }

    PROVIDER_DEFAULT_MODELS: ClassVar[dict[str, str]] = {
        "openai": "gpt-4o-mini",
        "groq": "llama-3.3-70b-versatile",
        "gemini": "gemini-2.5-flash",
        "openai_compatible": "gpt-4o-mini",
    }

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
    youtube_api_key: Optional[str] = Field(default=None)

    # Concurrency & reliability
    llm_max_concurrency: int = Field(default=5, ge=1, le=100)
    llm_timeout_seconds: float = Field(default=30.0, gt=0)
    llm_max_retries: int = Field(default=3, ge=1, le=10)

    # Storage
    store_backend: StoreBackend = Field(default="sqlite")
    sqlite_path: str = Field(default="data/omnipulse.db")

    # Logging
    log_level: LogLevel = Field(default="INFO")

    # API / CORS
    cors_origins: str = Field(default="http://localhost:5173,http://127.0.0.1:5173")

    @field_validator(
        "llm_api_key",
        "llm_base_url",
        "llm_model",
        "openai_api_key",
        "groq_api_key",
        "gemini_api_key",
        "youtube_api_key",
        mode="before",
    )
    @classmethod
    def _empty_str_to_none(cls, value: Optional[str]) -> Optional[str]:
        if value is None:
            return None
        cleaned = str(value).strip()
        return cleaned or None

    @field_validator("llm_base_url")
    @classmethod
    def _validate_base_url(cls, value: Optional[str]) -> Optional[str]:
        if value is not None and not value.startswith(("http://", "https://")):
            raise ValueError("LLM_BASE_URL must start with http:// or https://.")
        return value

    @field_validator("log_level", mode="before")
    @classmethod
    def _normalize_log_level(cls, value: str) -> str:
        return str(value).strip().upper()

    @model_validator(mode="after")
    def _validate_sqlite_path(self) -> "Settings":
        if self.store_backend == "sqlite" and not self.sqlite_path.strip():
            raise ValueError("SQLITE_PATH must be non-empty when STORE_BACKEND='sqlite'.")
        return self

    def parsed_cors_origins(self) -> list[str]:
        """Return comma-separated CORS_ORIGINS as a cleaned list of origins."""
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]

    def resolved_base_url(self) -> Optional[str]:
        """Return explicit LLM_BASE_URL or the default URL for the selected provider."""
        if self.llm_base_url:
            return self.llm_base_url
        return self.PROVIDER_BASE_URLS.get(self.llm_provider)

    def resolved_model(self) -> str:
        """Return explicit LLM_MODEL or the default model for the selected provider."""
        if self.llm_model:
            return self.llm_model
        return self.PROVIDER_DEFAULT_MODELS.get(self.llm_provider, "gpt-4o-mini")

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


# Backward-compatible module-level aliases
PROVIDER_BASE_URLS = Settings.PROVIDER_BASE_URLS
PROVIDER_DEFAULT_MODELS = Settings.PROVIDER_DEFAULT_MODELS
