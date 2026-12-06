from httpx2 import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from nevis.api import create_app
from nevis.infrastructure import FakeCache, FakeEmbedder, PostgresDatabase
from nevis.settings import DocumentSettings


def unreachable_session() -> AsyncSession:
    raise OSError("connection refused")


async def test_health_reports_503_when_database_is_down() -> None:
    document_settings = DocumentSettings(max_size_kb=500, max_characters=200_000)
    transport = ASGITransport(
        app=create_app(
            FakeEmbedder(),
            FakeCache(),
            PostgresDatabase(unreachable_session),
            document_settings,
        )
    )

    async with AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.get("/health")

    assert response.status_code == 503
    assert response.json() == {"status": "unavailable", "database": "down"}
