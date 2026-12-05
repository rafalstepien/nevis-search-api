"""GET /search behaviour shared by both entity types: parameters, mixed results."""

import pytest
from httpx2 import AsyncClient

JOHN = {
    "first_name": "John",
    "last_name": "Doe",
    "email": "john.doe@neviswealth.com",
}
NOTE = {"title": "Note", "content": "Call John about NevisWealth funds."}


async def create_client_with_note(client: AsyncClient) -> tuple[int, int]:
    created = await client.post("/clients", json=JOHN)
    assert created.status_code == 201, created.text
    client_id = created.json()["id"]
    uploaded = await client.post(f"/clients/{client_id}/documents", json=NOTE)
    assert uploaded.status_code == 201, uploaded.text
    return client_id, uploaded.json()["id"]


async def test_search_without_type_returns_clients_then_documents(
    client: AsyncClient,
) -> None:
    client_id, document_id = await create_client_with_note(client)

    response = await client.get("/search", params={"q": "NevisWealth"})

    assert response.status_code == 200, response.text
    results = response.json()
    assert [(r["type"], r["id"]) for r in results] == [
        ("client", client_id),
        ("document", document_id),
    ]
    assert results[0] == {
        **JOHN,
        "id": client_id,
        "description": None,
        "social_links": [],
        "type": "client",
    }
    assert results[1]["score"] > 0


async def test_search_without_type_and_no_matches_returns_empty_list(
    client: AsyncClient,
) -> None:
    await create_client_with_note(client)

    response = await client.get("/search", params={"q": "zebra quantum"})

    assert response.status_code == 200, response.text
    assert response.json() == []


async def test_type_narrows_the_search_to_one_entity_type(client: AsyncClient) -> None:
    await create_client_with_note(client)

    for type in ("client", "document"):
        response = await client.get(
            "/search", params={"q": "NevisWealth", "type": type}
        )
        assert response.status_code == 200, response.text
        assert [r["type"] for r in response.json()] == [type]


async def test_query_too_short_after_normalization_returns_422_unless_documents_only(
    client: AsyncClient,
) -> None:
    # Client search needs 3 letters or digits after normalization; document search
    # takes the query as written, so it answers instead of rejecting it.
    without_type = await client.get("/search", params={"q": "!!!"})
    documents_only = await client.get(
        "/search", params={"q": "!!!", "type": "document"}
    )

    assert without_type.status_code == 422
    assert documents_only.status_code == 200, documents_only.text
    assert documents_only.json() == []


@pytest.mark.parametrize(
    "params",
    [
        {},
        {"q": "john", "type": "invoice"},
        {"q": "john", "limit": 0},
        {"q": "john", "limit": 51},
        {"q": "john", "limit": "ten"},
    ],
    ids=["missing q", "unknown type", "limit 0", "limit 51", "limit not a number"],
)
async def test_invalid_parameters_return_422(
    client: AsyncClient, params: dict[str, str | int]
) -> None:
    response = await client.get("/search", params=params)

    assert response.status_code == 422
