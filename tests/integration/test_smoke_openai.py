"""Smoke test with the real OpenAI embedder (docs/testing.md). Calls the paid API, so it
runs only when OPENAI_API_KEY is set."""

import os

import pytest
from httpx2 import AsyncClient
from openai import AsyncOpenAI

from nevis.infrastructure import OpenAIEmbedder

pytestmark = pytest.mark.skipif(
    not os.environ.get("OPENAI_API_KEY"), reason="needs OPENAI_API_KEY"
)

UTILITY_BILL = {
    "title": "Utility bill",
    "content": "Electricity bill for March. Invoice INV-2024-0042.\n\n"
    "Billing address: 1 Main St, Zurich.",
}
PAYROLL = {
    "title": "Payroll statement",
    "content": "Monthly salary paid by employer. Net pay after tax deductions.",
}


@pytest.fixture
def embedder() -> OpenAIEmbedder:  # overrides the FakeEmbedder from conftest
    return OpenAIEmbedder(
        AsyncOpenAI(max_retries=0), model="text-embedding-3-small", dimensions=1536
    )


async def test_address_proof_query_finds_the_utility_bill(client: AsyncClient) -> None:
    response = await client.post(
        "/clients",
        json={"first_name": "John", "last_name": "Doe", "email": "john@example.com"},
    )
    client_id = response.json()["id"]
    uploaded = [
        (await client.post(f"/clients/{client_id}/documents", json=document)).json()
        for document in (UTILITY_BILL, PAYROLL)
    ]

    response = await client.get(
        "/search", params={"q": "address proof", "type": "document"}
    )

    assert response.status_code == 200, response.text
    found = [document["id"] for document in response.json()]
    assert found[:1] == [uploaded[0]["id"]]
