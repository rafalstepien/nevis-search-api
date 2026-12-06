"""Document search cases from docs/testing.md. FakeEmbedder gives every text a random
unit vector (cosine similarity ~0 to anything else) unless the test pins a vector in
`embedder.vectors`, so semantic matches happen only where a test sets them up."""

import hashlib
from typing import Any

import pytest
from httpx2 import AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

from nevis.infrastructure import FakeCache, FakeEmbedder
from nevis.services.search.service import TOP_K_PER_RETRIEVER
from nevis.services.upload.chunking import chunk_text

UTILITY_BILL = {
    "title": "Utility bill",
    "content": "Electricity bill for March. Invoice INV-2024-0042.\n\n"
    "Billing address: 1 Main St, Zurich.",
}
PAYROLL = {
    "title": "Payroll statement",
    "content": "Monthly salary paid by employer. Net pay after tax deductions.",
}
# The same unit vector for a query and a chunk means cosine similarity 1.
ADDRESS_VECTOR = [1.0] + [0.0] * 1535


async def create_client(client: AsyncClient) -> int:
    response = await client.post(
        "/clients",
        json={"first_name": "John", "last_name": "Doe", "email": "john@example.com"},
    )
    assert response.status_code == 201, response.text
    return response.json()["id"]


async def upload(client: AsyncClient, client_id: int, document: dict[str, str]) -> int:
    response = await client.post(f"/clients/{client_id}/documents", json=document)
    assert response.status_code == 201, response.text
    return response.json()["id"]


async def search(client: AsyncClient, q: str) -> list[dict[str, Any]]:
    response = await client.get("/search", params={"q": q, "type": "document"})
    assert response.status_code == 200, response.text
    results: list[dict[str, Any]] = response.json()
    assert all(result.pop("type") == "document" for result in results)
    return results


def ids(documents: list[dict[str, Any]]) -> list[int]:
    return [document["id"] for document in documents]


async def test_semantic_query_finds_the_related_document(
    client: AsyncClient, embedder: FakeEmbedder
) -> None:
    embedder.vectors["Utility bill\n\n" + UTILITY_BILL["content"]] = ADDRESS_VECTOR
    embedder.vectors["address proof"] = ADDRESS_VECTOR
    client_id = await create_client(client)
    bill_id = await upload(client, client_id, UTILITY_BILL)
    await upload(client, client_id, PAYROLL)

    found = await search(client, "address proof")

    assert ids(found) == [bill_id]
    assert found[0] == {**UTILITY_BILL, "id": bill_id, "client_id": client_id,
                        "created_at": found[0]["created_at"],
                        "score": pytest.approx(1 / 61)}  # fmt: skip


async def test_document_found_by_both_retrievers_scores_higher(
    client: AsyncClient, embedder: FakeEmbedder
) -> None:
    embedder.vectors["Utility bill\n\n" + UTILITY_BILL["content"]] = ADDRESS_VECTOR
    embedder.vectors["invoice address"] = ADDRESS_VECTOR
    client_id = await create_client(client)
    bill_id = await upload(client, client_id, UTILITY_BILL)
    other_id = await upload(
        client, client_id, {"title": "Letter", "content": "New invoice address."}
    )

    found = await search(client, "invoice address")

    assert ids(found) == [bill_id, other_id]
    assert found[0]["score"] > found[1]["score"]


async def test_search_returns_at_most_limit_documents(client: AsyncClient) -> None:
    client_id = await create_client(client)
    for _ in range(3):
        await upload(client, client_id, UTILITY_BILL)

    response = await client.get(
        "/search", params={"q": "INV-2024-0042", "type": "document", "limit": 2}
    )

    assert response.status_code == 200, response.text
    assert len(response.json()) == 2


async def test_limit_keeps_the_best_ranked_documents(
    client: AsyncClient, embedder: FakeEmbedder
) -> None:
    embedder.vectors["Utility bill\n\n" + UTILITY_BILL["content"]] = ADDRESS_VECTOR
    embedder.vectors["invoice address"] = ADDRESS_VECTOR
    client_id = await create_client(client)
    # Uploaded first, so the keyword-only matches rank ahead of the bill on ties.
    for _ in range(2):
        await upload(
            client, client_id, {"title": "Letter", "content": "New invoice address."}
        )
    bill_id = await upload(client, client_id, UTILITY_BILL)

    response = await client.get(
        "/search", params={"q": "invoice address", "type": "document", "limit": 1}
    )

    assert response.status_code == 200, response.text
    assert ids(response.json()) == [bill_id]


async def test_exact_code_finds_that_document_by_keyword(client: AsyncClient) -> None:
    client_id = await create_client(client)
    bill_id = await upload(client, client_id, UTILITY_BILL)
    await upload(client, client_id, PAYROLL)

    assert ids(await search(client, "INV-2024-0042")) == [bill_id]


async def test_cache_miss_calls_the_embedder_once_and_stores_the_vector(
    client: AsyncClient, embedder: FakeEmbedder, cache: FakeCache
) -> None:
    await search(client, "address proof")

    assert embedder.calls == [["address proof"]]
    assert len(cache.sets) == 1


async def test_cache_key_holds_the_embedding_model_and_dimensions(
    client: AsyncClient, cache: FakeCache
) -> None:
    await search(client, "address proof")

    digest = hashlib.sha256(b"address proof").hexdigest()
    assert cache.sets == [f"embedding:text-embedding-3-small:1536:{digest}"]


async def test_cache_hit_does_not_call_the_embedder(
    client: AsyncClient, embedder: FakeEmbedder, cache: FakeCache
) -> None:
    await search(client, "address proof")
    embedder.calls.clear()

    await search(client, "  Address   PROOF ")

    assert embedder.calls == []
    assert len(cache.sets) == 1


async def test_document_with_several_matching_chunks_appears_once(
    client: AsyncClient, connection: AsyncConnection
) -> None:
    filler = "The account balance was reconciled against the bank statement. " * 20
    content = "\n\n".join(f"Payment {i} for INV-2024-0042. {filler}" for i in range(6))
    client_id = await create_client(client)
    document_id = await upload(
        client, client_id, {"title": "Ledger", "content": content}
    )
    chunks = await connection.execute(
        text("SELECT count(*) FROM chunks WHERE chunk_text LIKE '%INV-2024-0042%'")
    )
    assert chunks.scalar_one() >= 3

    assert ids(await search(client, "INV-2024-0042")) == [document_id]


# A long statement whose every chunk matches "bank statement" strongly: more chunks than
# either retriever keeps, so ranking chunks instead of documents would fill every slot.
LONG_STATEMENT = {
    "title": "Bank statement",
    "content": "\n\n".join(
        f"Bank statement line {i}: bank statement entry, bank statement total. " * 25
        for i in range(70)
    ),
}
SMALL_STATEMENTS = [
    {
        "title": f"Letter {i}",
        "content": f"Attached is the bank statement for client {i}.",
    }
    for i in range(5)
]


def long_statement_chunks() -> list[str]:
    chunks = chunk_text(LONG_STATEMENT["content"])
    assert len(chunks) > TOP_K_PER_RETRIEVER
    return [f"{LONG_STATEMENT['title']}\n\n{chunk}" for chunk in chunks]


async def test_long_document_does_not_push_others_out_of_keyword_results(
    client: AsyncClient,
) -> None:
    long_statement_chunks()  # checks the setup is long enough
    client_id = await create_client(client)
    long_id = await upload(client, client_id, LONG_STATEMENT)
    small_ids = [await upload(client, client_id, d) for d in SMALL_STATEMENTS]

    response = await client.get(
        "/search", params={"q": "bank statement", "type": "document", "limit": 10}
    )

    assert response.status_code == 200, response.text
    assert sorted(ids(response.json())) == sorted([long_id, *small_ids])


async def test_long_document_does_not_push_others_out_of_semantic_results(
    client: AsyncClient, embedder: FakeEmbedder
) -> None:
    # Every chunk of the long statement is nearer to the query (similarity 1) than any
    # small statement (similarity 0.8), and the queries share no word with the texts.
    for chunk in long_statement_chunks():
        embedder.vectors[chunk] = ADDRESS_VECTOR
    near_vector = [0.8, 0.6] + [0.0] * 1534
    for document in SMALL_STATEMENTS:
        embedder.vectors[f"{document['title']}\n\n{document['content']}"] = near_vector
    embedder.vectors["proof of funds"] = ADDRESS_VECTOR
    client_id = await create_client(client)
    long_id = await upload(client, client_id, LONG_STATEMENT)
    small_ids = [await upload(client, client_id, d) for d in SMALL_STATEMENTS]

    response = await client.get(
        "/search", params={"q": "proof of funds", "type": "document", "limit": 10}
    )

    assert response.status_code == 200, response.text
    assert ids(response.json()) == [long_id, *small_ids]


async def test_search_works_when_the_cache_is_down(
    client: AsyncClient, embedder: FakeEmbedder, cache: FakeCache
) -> None:
    embedder.vectors["Utility bill\n\n" + UTILITY_BILL["content"]] = ADDRESS_VECTOR
    embedder.vectors["address proof"] = ADDRESS_VECTOR
    client_id = await create_client(client)
    bill_id = await upload(client, client_id, UTILITY_BILL)
    cache.available = False

    assert ids(await search(client, "address proof")) == [bill_id]
    assert embedder.calls[-1] == ["address proof"]


@pytest.mark.parametrize("failure", ["unavailable", "rejected"])
async def test_embedder_failure_returns_keyword_results_only(
    client: AsyncClient, embedder: FakeEmbedder, failure: str
) -> None:
    client_id = await create_client(client)
    bill_id = await upload(client, client_id, UTILITY_BILL)
    if failure == "unavailable":
        embedder.fail_times = 1
    else:
        embedder.rejects = True

    found = await search(client, "INV-2024-0042")

    assert ids(found) == [bill_id]
    assert found[0]["score"] == pytest.approx(1 / 61)  # first in the keyword ranking
    assert embedder.calls[-1] == ["inv-2024-0042"]  # the search did try the embedder


async def test_nonsense_query_finds_nothing(client: AsyncClient) -> None:
    client_id = await create_client(client)
    await upload(client, client_id, UTILITY_BILL)

    assert await search(client, "zebra quantum") == []


async def test_search_logs_why_documents_were_found_or_missed(
    client: AsyncClient, embedder: FakeEmbedder, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level("INFO", logger="nevis.services.search.service")
    embedder.vectors["Utility bill\n\n" + UTILITY_BILL["content"]] = ADDRESS_VECTOR
    embedder.vectors["address proof"] = ADDRESS_VECTOR
    client_id = await create_client(client)
    bill_id = await upload(client, client_id, UTILITY_BILL)
    await upload(client, client_id, PAYROLL)

    await search(client, "address proof")

    assert caplog.messages[-1] == (
        "document search: keyword 0 documents; semantic 1/2 documents >= 0.3, "
        f"best 1.000 (document {bill_id}); 1 documents [{bill_id}]"
    )
