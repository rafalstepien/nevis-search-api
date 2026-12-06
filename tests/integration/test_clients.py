from typing import Any

from httpx2 import AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

JOHN = {
    "first_name": "John",
    "last_name": "Doe",
    "email": "john.doe@neviswealth.com",
    "description": "Prefers sustainable funds",
    "social_links": ["https://linkedin.com/in/johnny-portfolio"],
}


async def create(client: AsyncClient, **overrides: Any) -> dict[str, Any]:
    response = await client.post("/clients", json={**JOHN, **overrides})
    assert response.status_code == 201, response.text
    return response.json()


async def search_clients(client: AsyncClient, q: str) -> list[dict[str, Any]]:
    response = await client.get("/search", params={"q": q, "type": "client"})
    assert response.status_code == 200, response.text
    results: list[dict[str, Any]] = response.json()
    assert all(result.pop("type") == "client" for result in results)
    return results


async def test_create_client_returns_201_and_search_finds_it(
    client: AsyncClient,
) -> None:
    created = await create(client)

    assert created == {"id": created["id"], **JOHN}
    assert await search_clients(client, "john") == [created]


async def test_create_client_with_wrong_payload_returns_422(
    client: AsyncClient,
) -> None:
    response = await client.post(
        "/clients", json={"first_name": "John", "email": "not-an-email"}
    )

    assert response.status_code == 422


async def test_create_client_with_duplicated_email_returns_409(
    client: AsyncClient,
) -> None:
    await create(client)

    response = await client.post("/clients", json={**JOHN, "first_name": "Other"})

    assert response.status_code == 409


async def test_search_query_is_normalized(client: AsyncClient) -> None:
    created = await create(client)

    assert await search_clients(client, "NevisWealth") == [created]
    assert await search_clients(client, "Nevis Wealth") == [created]
    assert await search_clients(client, "NEVISWEALTH") == [created]


async def test_search_finds_client_by_description(client: AsyncClient) -> None:
    created = await create(client)

    assert await search_clients(client, "sustainable") == [created]


async def test_search_finds_client_by_social_link(client: AsyncClient) -> None:
    created = await create(client)

    assert await search_clients(client, "johnny-portfolio") == [created]


async def test_search_ignores_accents(client: AsyncClient) -> None:
    created = await create(
        client, first_name="Rafał", last_name="Stępień", email="rafal@example.com"
    )

    assert await search_clients(client, "Rafal") == [created]
    assert await search_clients(client, "Rafał") == [created]


async def test_search_finds_client_by_full_name_in_either_order(
    client: AsyncClient,
) -> None:
    created = await create(client)

    assert await search_clients(client, "John Doe") == [created]
    assert await search_clients(client, "Doe John") == [created]
    assert await search_clients(client, "Doe, John") == [created]


async def test_search_returns_only_matching_clients(client: AsyncClient) -> None:
    await create(client)

    assert await search_clients(client, "nobody") == []


async def test_search_query_shorter_than_3_characters_returns_422(
    client: AsyncClient,
) -> None:
    response = await client.get("/search", params={"q": "jo", "type": "client"})

    assert response.status_code == 422


async def test_search_query_shorter_than_3_characters_after_normalization_returns_422(
    client: AsyncClient,
) -> None:
    response = await client.get("/search", params={"q": "!!!", "type": "client"})

    assert response.status_code == 422


async def test_search_limit_caps_results_per_type(client: AsyncClient) -> None:
    for i in range(3):
        await create(client, email=f"john{i}@neviswealth.com")

    response = await client.get(
        "/search", params={"q": "neviswealth", "type": "client", "limit": 2}
    )

    assert response.status_code == 200, response.text
    assert len(response.json()) == 2


async def test_search_limit_defaults_to_10(client: AsyncClient) -> None:
    for i in range(11):
        await create(client, email=f"john{i}@neviswealth.com")

    assert len(await search_clients(client, "neviswealth")) == 10


async def test_name_match_ranks_above_older_clients_matching_elsewhere(
    client: AsyncClient,
) -> None:
    # Ten older clients that also contain "john": in the last name, the first name
    # or the email. With the default limit of 10, sorting by id alone hid John Doe.
    for i in range(4):
        await create(
            client, first_name="Alice", last_name="Johnson", email=f"a{i}@example.com"
        )
    for i in range(3):
        await create(
            client, first_name="Johnny", last_name="Smith", email=f"j{i}@example.com"
        )
    for i in range(3):
        await create(
            client, first_name="Bob", last_name="Brown", email=f"bjohn{i}@example.com"
        )
    john = await create(client)

    results = await search_clients(client, "john")

    assert len(results) == 10
    assert results[0] == john


async def test_client_search_uses_trigram_index(connection: AsyncConnection) -> None:
    await connection.execute(text("SET LOCAL enable_seqscan = off"))
    plan = (
        (
            await connection.execute(
                text("EXPLAIN SELECT id FROM clients WHERE search_text LIKE :q"),
                {"q": "%neviswealth%"},
            )
        )
        .scalars()
        .all()
    )

    assert any("ix_clients_search_text_trgm" in line for line in plan)
