from httpx2 import ASGITransport, AsyncClient

from nevis.api import create_app
from nevis.infrastructure import FakeCache, FakeDatabase, FakeEmbedder
from nevis.settings import DocumentSettings


async def test_health_reports_503_when_database_is_down() -> None:
    document_settings = DocumentSettings(max_size_kb=500, max_characters=200_000)
    transport = ASGITransport(
        app=create_app(
            FakeEmbedder(),
            FakeCache(),
            FakeDatabase(available=False),
            document_settings,
        )
    )

    async with AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.get("/health")

    assert response.status_code == 503
    assert response.json() == {"status": "unavailable", "database": "down"}
