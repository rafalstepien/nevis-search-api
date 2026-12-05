"""Test harness.

1. A real PostgreSQL (pgvector image) started with testcontainers, once per session.
2. Alembic migrations run once per session, so schema, extensions and indexes match.
3. Each test runs inside a transaction that is rolled back afterwards. The app's sessions
   join that transaction through savepoints, so commits never become permanent.
4. External services are swapped: FakeEmbedder for OpenAI, FakeCache for Redis.
5. HTTP goes through httpx's AsyncClient with an ASGI transport. The app and the tests
   share one event loop, so no thread or portal bridge is needed.
"""

from collections.abc import AsyncIterator, Iterator
from pathlib import Path

import pytest
import pytest_asyncio
from alembic import command
from alembic.config import Config
from httpx2 import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import (
    AsyncConnection,
    AsyncEngine,
    AsyncSession,
    create_async_engine,
)
from sqlalchemy.pool import NullPool
from testcontainers.community.postgres import PostgresContainer

from nevis.api import create_app
from nevis.infrastructure import FakeCache, FakeEmbedder, PostgresDatabase
from nevis.settings import DocumentSettings

ROOT = Path(__file__).resolve().parents[2]
PG_IMAGE = "pgvector/pgvector:pg17"  # keep in sync with docker-compose.yml
PG_USER = PG_PASSWORD = PG_DB = "nevis"


@pytest.fixture(scope="session")
def database_url() -> Iterator[str]:
    with PostgresContainer(
        PG_IMAGE, username=PG_USER, password=PG_PASSWORD, dbname=PG_DB, driver=None
    ) as pg:
        host = pg.get_container_host_ip()
        port = pg.get_exposed_port(5432)
        url = f"postgresql+asyncpg://{PG_USER}:{PG_PASSWORD}@{host}:{port}/{PG_DB}"
        _migrate(url)
        yield url


def _migrate(url: str) -> None:
    alembic_cfg = Config(str(ROOT / "alembic.ini"))
    alembic_cfg.set_main_option("script_location", str(ROOT / "migrations"))
    alembic_cfg.set_main_option("sqlalchemy.url", url)
    command.upgrade(alembic_cfg, "head")


@pytest.fixture(scope="session")
def engine(database_url: str) -> AsyncEngine:
    # NullPool: no connection outlives the event loop that opened it, because each test
    # runs on its own loop.
    return create_async_engine(database_url, poolclass=NullPool)


@pytest_asyncio.fixture
async def connection(engine: AsyncEngine) -> AsyncIterator[AsyncConnection]:
    async with engine.connect() as conn:
        transaction = await conn.begin()
        yield conn
        await transaction.rollback()


@pytest.fixture
def embedder() -> FakeEmbedder:
    return FakeEmbedder()


@pytest.fixture
def cache() -> FakeCache:
    return FakeCache()


@pytest.fixture
def document_settings() -> DocumentSettings:
    return DocumentSettings(max_size_kb=500, max_characters=200_000)


@pytest_asyncio.fixture
async def client(
    connection: AsyncConnection,
    embedder: FakeEmbedder,
    cache: FakeCache,
    document_settings: DocumentSettings,
) -> AsyncIterator[AsyncClient]:
    database = PostgresDatabase(
        lambda: AsyncSession(bind=connection, join_transaction_mode="create_savepoint")
    )
    transport = ASGITransport(
        app=create_app(embedder, cache, database, document_settings)
    )
    async with AsyncClient(transport=transport, base_url="http://test") as http:
        yield http
