from httpx2 import AsyncClient


async def test_health_reports_ok_when_database_is_reachable(
    client: AsyncClient,
) -> None:
    response = await client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok", "database": "ok"}
