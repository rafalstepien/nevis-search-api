import threading

import pytest
from httpx2 import AsyncClient, Response
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection
from tenacity import wait_none

from nevis.infrastructure import FakeEmbedder
from nevis.services import EMBED_RETRIES, embed_with_retry
from nevis.services.upload import service as upload_service
from nevis.settings import DocumentSettings

UTILITY_BILL = {
    "title": "Utility bill",
    "content": "Electricity bill for March. Invoice INV-2024-0042.\n\nBilling address: 1 Main St, Zurich.",
}


@pytest.fixture
def no_backoff(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(embed_with_retry.retry, "wait", wait_none())


async def create_client(client: AsyncClient) -> int:
    response = await client.post(
        "/clients",
        json={
            "first_name": "John",
            "last_name": "Doe",
            "email": "john.doe@neviswealth.com",
        },
    )
    assert response.status_code == 201, response.text
    return response.json()["id"]


async def upload(
    client: AsyncClient, client_id: int, document: dict[str, str] = UTILITY_BILL
) -> Response:
    return await client.post(f"/clients/{client_id}/documents", json=document)


async def count(connection: AsyncConnection, table: str) -> int:
    return (
        await connection.execute(text(f"SELECT count(*) FROM {table}"))
    ).scalar_one()


async def test_upload_document_returns_201_with_the_document(
    client: AsyncClient,
) -> None:
    client_id = await create_client(client)

    response = await upload(client, client_id)

    assert response.status_code == 201, response.text
    body = response.json()
    assert body == {
        **UTILITY_BILL,
        "id": body["id"],
        "client_id": client_id,
        "created_at": body["created_at"],
    }


async def test_uploaded_document_is_found_by_search(client: AsyncClient) -> None:
    client_id = await create_client(client)
    document = (await upload(client, client_id)).json()

    response = await client.get(
        "/search", params={"q": "INV-2024-0042", "type": "document"}
    )

    assert response.status_code == 200, response.text
    assert document["id"] in [found["id"] for found in response.json()]


async def test_chunks_embed_the_title_but_store_the_text_without_it(
    client: AsyncClient, connection: AsyncConnection, embedder: FakeEmbedder
) -> None:
    client_id = await create_client(client)

    await upload(client, client_id)

    [embedded] = embedder.calls
    stored = (
        await connection.execute(text("SELECT chunk_text, document_title FROM chunks"))
    ).all()
    assert embedded == [f"Utility bill\n\n{chunk_text}" for chunk_text, _ in stored]
    assert all(title == "Utility bill" for _, title in stored)


async def test_chunking_runs_off_the_event_loop_thread(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Chunking is 100+ ms of CPU work for a full-size document; on the event loop's
    # thread it would stall every other request meanwhile.
    chunking_threads: list[int] = []

    def recording_chunk_text(text: str) -> list[str]:
        chunking_threads.append(threading.get_ident())
        return [text]

    monkeypatch.setattr(upload_service, "chunk_text", recording_chunk_text)
    client_id = await create_client(client)

    response = await upload(client, client_id, UTILITY_BILL)

    assert response.status_code == 201, response.text
    assert chunking_threads
    assert chunking_threads[0] != threading.get_ident()


async def test_upload_for_missing_client_returns_404(
    client: AsyncClient, embedder: FakeEmbedder
) -> None:
    response = await upload(client, 42)

    assert response.status_code == 404
    assert embedder.calls == []


async def test_upload_with_wrong_payload_returns_422(client: AsyncClient) -> None:
    client_id = await create_client(client)

    response = await upload(
        client, client_id, {"title": "Utility bill", "content": "   "}
    )

    assert response.status_code == 422


async def test_upload_with_too_long_title_returns_422(
    client: AsyncClient, embedder: FakeEmbedder
) -> None:
    client_id = await create_client(client)

    response = await upload(
        client, client_id, {"title": "x" * 301, "content": "Invoice INV-2024-0042."}
    )

    assert response.status_code == 422
    assert embedder.calls == []


async def test_upload_with_too_many_characters_returns_413(
    client: AsyncClient, document_settings: DocumentSettings
) -> None:
    client_id = await create_client(client)
    content = "a" * (document_settings.max_characters + 1)

    response = await upload(client, client_id, {"title": "Big", "content": content})

    assert response.status_code == 413


async def test_upload_with_too_many_bytes_returns_413(
    client: AsyncClient, document_settings: DocumentSettings
) -> None:
    client_id = await create_client(client)
    content = "🙂" * (
        document_settings.max_size_kb * 1000 // 4 + 1
    )  # 4 bytes each, few characters
    assert len(content) <= document_settings.max_characters

    response = await upload(client, client_id, {"title": "Big", "content": content})

    assert response.status_code == 413


async def test_upload_retries_embedder_and_stores_no_duplicates(
    client: AsyncClient,
    connection: AsyncConnection,
    embedder: FakeEmbedder,
    no_backoff: None,
) -> None:
    client_id = await create_client(client)
    embedder.fail_times = 2

    response = await upload(client, client_id)

    assert response.status_code == 201, response.text
    assert len(embedder.calls) == 3
    assert await count(connection, "documents") == 1
    assert await count(connection, "chunks") == len(embedder.calls[-1])


async def test_upload_returns_503_when_embedder_retries_are_exhausted(
    client: AsyncClient,
    connection: AsyncConnection,
    embedder: FakeEmbedder,
    no_backoff: None,
) -> None:
    client_id = await create_client(client)
    embedder.fail_times = EMBED_RETRIES + 1

    response = await upload(client, client_id)

    assert response.status_code == 503
    assert len(embedder.calls) == EMBED_RETRIES + 1
    assert await count(connection, "documents") == 0


async def test_upload_returns_502_when_embedder_rejects_the_request(
    client: AsyncClient,
    connection: AsyncConnection,
    embedder: FakeEmbedder,
    no_backoff: None,
) -> None:
    client_id = await create_client(client)
    embedder.rejects = True

    response = await upload(client, client_id)

    assert response.status_code == 502
    assert len(embedder.calls) == 1  # a rejection is never retried
    assert await count(connection, "documents") == 0
