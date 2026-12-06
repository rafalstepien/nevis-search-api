import logging

from openai import AsyncOpenAI
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from nevis.api import create_app
from nevis.infrastructure import (
    FakeCache,
    FakeEmbedder,
    OpenAIEmbedder,
    PostgresDatabase,
    RedisCache,
    check_embedding_dimensions,
)
from nevis.ports import Cache, Database, Embedder
from nevis.settings import CacheSettings, EmbeddingSettings, load_settings


def _build_embedder(embedding_settings: EmbeddingSettings) -> Embedder:
    if embedding_settings.provider == "fake":
        return FakeEmbedder(
            model=embedding_settings.model, dimensions=embedding_settings.dimensions
        )
    assert embedding_settings.api_key, "load_settings requires a key for openai"
    return OpenAIEmbedder(
        AsyncOpenAI(api_key=embedding_settings.api_key, max_retries=0),
        model=embedding_settings.model,
        dimensions=embedding_settings.dimensions,
    )


def _build_cache(cache_settings: CacheSettings) -> Cache:
    if cache_settings.provider == "fake":
        return FakeCache()
    assert cache_settings.url, "load_settings requires a URL for the redis provider"
    return RedisCache(cache_settings.url)


def _build_database(database_url: str) -> Database:
    engine = create_async_engine(database_url, pool_pre_ping=True)
    return PostgresDatabase(async_sessionmaker(engine, expire_on_commit=False))


logging.basicConfig(
    level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s"
)
settings = load_settings()
check_embedding_dimensions(settings.embedding.dimensions)
app = create_app(
    _build_embedder(settings.embedding),
    _build_cache(settings.cache),
    _build_database(settings.database_url),
    settings.documents,
)
