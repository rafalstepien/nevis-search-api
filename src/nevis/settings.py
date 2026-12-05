"""Runtime configuration.

Non-secret settings live in a JSON file (config/app.json by default, override with
NEVIS_CONFIG_PATH). Secrets and environment-specific values come from environment
variables. The database URL is required, the Redis URL when the cache provider is redis,
and the OpenAI API key when the embedding provider is openai; there are no silent
defaults.
"""

import json
import os
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict

CONFIG_PATH_ENV = "NEVIS_CONFIG_PATH"
DATABASE_URL_ENV = "NEVIS_DATABASE_URL"
REDIS_URL_ENV = "NEVIS_REDIS_URL"
OPENAI_API_KEY_ENV = "OPENAI_API_KEY"
DEFAULT_CONFIG_PATH = Path("config/app.json")


class EmbeddingSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")

    provider: Literal["fake", "openai"]
    model: str
    dimensions: int
    api_key: str | None = None  # from OPENAI_API_KEY, never from the JSON file


class CacheSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")

    provider: Literal["fake", "redis"]
    url: str | None = None  # from NEVIS_REDIS_URL, never from the JSON file


class DocumentSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")

    max_size_kb: int  # of UTF-8 encoded content, 1 KB = 1000 bytes
    max_characters: int


class Settings(BaseModel):
    model_config = ConfigDict(extra="forbid")

    embedding: EmbeddingSettings
    cache: CacheSettings
    documents: DocumentSettings
    database_url: str


def load_settings(config_path: Path | None = None) -> Settings:
    path = config_path or Path(os.environ.get(CONFIG_PATH_ENV, DEFAULT_CONFIG_PATH))
    data = json.loads(path.read_text(encoding="utf-8"))

    database_url = os.environ.get(DATABASE_URL_ENV)
    if not database_url:
        raise RuntimeError(f"{DATABASE_URL_ENV} must be set")

    redis_url = os.environ.get(REDIS_URL_ENV)
    if data["cache"]["provider"] == "redis" and not redis_url:
        raise RuntimeError(
            f"{REDIS_URL_ENV} must be set when the cache provider is redis"
        )

    api_key = os.environ.get(OPENAI_API_KEY_ENV)
    if data["embedding"]["provider"] == "openai" and not api_key:
        raise RuntimeError(
            f"{OPENAI_API_KEY_ENV} must be set when the embedding provider is openai"
        )

    return Settings.model_validate(
        {
            **data,
            "embedding": {**data["embedding"], "api_key": api_key},
            "cache": {**data["cache"], "url": redis_url},
            "database_url": database_url,
        }
    )
