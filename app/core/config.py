"""
Central configuration for CodeRAG.

Load order (later overrides earlier):
    1. Defaults defined on the Settings model
    2. config.yaml (optional, path set via CODERAG_CONFIG_FILE)
    3. Environment variables / .env file

This lets an operator ship a checked-in config.yaml for non-secret defaults
(chunk sizes, default embedding model, etc.) while secrets (API keys, DB
passwords) always come from the environment.
"""

from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

EmbeddingProvider = Literal["gemini", "openai", "sentence-transformers", "bge", "nomic"]
LLMProvider = Literal["gemini", "openai", "anthropic", "ollama", "openrouter"]
VectorBackend = Literal["qdrant", "chroma"]


def _load_yaml_overrides() -> dict[str, Any]:
    config_path = os.environ.get("CODERAG_CONFIG_FILE", "config.yaml")
    p = Path(config_path)
    if not p.exists():
        return {}
    with p.open("r", encoding="utf-8") as f:
        data = yaml.safe_load(f) or {}
    # flatten a nested yaml like {embeddings: {provider: gemini}} into
    # the flat field names Settings expects (EMBEDDING_PROVIDER etc.)
    flat: dict[str, Any] = {}
    for section, values in data.items():
        if isinstance(values, dict):
            for k, v in values.items():
                flat[f"{section}_{k}".upper()] = v
        else:
            flat[section.upper()] = values
    return flat


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    # --- App ---
    APP_NAME: str = "CodeRAG"
    APP_ENV: Literal["local", "staging", "production"] = "local"
    DEBUG: bool = True
    API_V1_PREFIX: str = "/api/v1"

    # --- Security ---
    JWT_SECRET_KEY: str = Field(default="change-me-in-production")
    JWT_ALGORITHM: str = "HS256"
    JWT_EXPIRE_MINUTES: int = 60 * 24

    GITHUB_CLIENT_ID: str | None = None
    GITHUB_CLIENT_SECRET: str | None = None

    # --- Database ---
    POSTGRES_USER: str = "coderag"
    POSTGRES_PASSWORD: str = "coderag"
    POSTGRES_HOST: str = "localhost"
    POSTGRES_PORT: int = 5432
    POSTGRES_DB: str = "coderag"

    @property
    def DATABASE_URL(self) -> str:
        return (
            f"postgresql+asyncpg://{self.POSTGRES_USER}:{self.POSTGRES_PASSWORD}"
            f"@{self.POSTGRES_HOST}:{self.POSTGRES_PORT}/{self.POSTGRES_DB}"
        )

    # --- Redis ---
    REDIS_URL: str = "redis://localhost:6379/0"

    # --- Vector DB ---
    VECTOR_BACKEND: VectorBackend = "qdrant"
    QDRANT_URL: str = "http://localhost:6333"
    QDRANT_API_KEY: str | None = None
    CHROMA_PERSIST_DIR: str = "./data/chroma"

    # --- Embeddings ---
    EMBEDDING_PROVIDER: EmbeddingProvider = "gemini"
    EMBEDDING_MODEL: str = "models/text-embedding-004"
    EMBEDDING_DIMENSIONS: int = 768

    GEMINI_API_KEY: str | None = None
    OPENAI_API_KEY: str | None = None

    # --- LLM ---
    LLM_PROVIDER: LLMProvider = "gemini"
    LLM_MODEL: str = "gemini-2.0-flash"
    LLM_TEMPERATURE: float = 0.1

    ANTHROPIC_API_KEY: str | None = None
    OPENROUTER_API_KEY: str | None = None
    OLLAMA_BASE_URL: str = "http://localhost:11434"

    # --- Indexing / chunking ---
    MAX_FILE_SIZE_MB: int = 5
    CHUNK_STRATEGY: Literal["ast", "function", "class", "sliding_window", "hierarchical"] = "ast"
    SLIDING_WINDOW_LINES: int = 60
    SLIDING_WINDOW_OVERLAP: int = 10
    SUPPORTED_LANGUAGES: list[str] = Field(
        default_factory=lambda: ["python", "javascript", "typescript"]
    )

    # --- Retrieval ---
    HYBRID_ALPHA: float = 0.5  # weight between dense (1.0) and sparse (0.0)
    TOP_K: int = 8
    RRF_K: int = 60  # reciprocal rank fusion constant

    def __init__(self, **kwargs: Any) -> None:
        yaml_overrides = _load_yaml_overrides()
        merged = {**yaml_overrides, **kwargs}
        super().__init__(**merged)


@lru_cache
def get_settings() -> Settings:
    return Settings()
