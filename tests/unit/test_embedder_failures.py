"""How upload and search react to transient vs permanent embedder failures."""

from collections.abc import Sequence

import pytest
from tenacity import wait_none

from nevis.domain import NewChunk, NewDocument
from nevis.infrastructure import FakeCache, FakeDatabase
from nevis.ports import EmbedderRejectedError, EmbedderUnavailableError
from nevis.services import EMBED_RETRIES, SearchService, embed_with_retry


class FailingEmbedder:
    """Raises `error` on every call and counts the calls."""

    model = "test-model"
    dimensions = 3

    def __init__(self, error: Exception) -> None:
        self.error = error
        self.calls = 0

    async def embed(self, texts: Sequence[str]) -> list[list[float]]:
        self.calls += 1
        raise self.error


@pytest.fixture(autouse=True)
def no_backoff(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(embed_with_retry.retry, "wait", wait_none())


async def test_transient_failures_are_retried() -> None:
    embedder = FailingEmbedder(EmbedderUnavailableError("503"))

    with pytest.raises(EmbedderUnavailableError):
        await embed_with_retry(embedder, ["text"])

    assert embedder.calls == 1 + EMBED_RETRIES


async def test_rejected_requests_are_not_retried() -> None:
    embedder = FailingEmbedder(EmbedderRejectedError("401 invalid api key"))

    with pytest.raises(EmbedderRejectedError):
        await embed_with_retry(embedder, ["text"])

    assert embedder.calls == 1


@pytest.mark.parametrize(
    "error", [EmbedderUnavailableError("503"), EmbedderRejectedError("401")]
)
async def test_search_falls_back_to_keyword_results(error: Exception) -> None:
    database = FakeDatabase()
    document = await database.create_document(
        1,
        NewDocument(title="Utility bill", content="Invoice INV-2024-0042"),
        [NewChunk(text="Invoice INV-2024-0042", embedding=[1.0, 0.0, 0.0])],
    )
    embedder = FailingEmbedder(error)

    found = await SearchService(database, embedder, FakeCache()).search_documents(
        "INV-2024-0042", limit=10
    )

    assert [d.id for d in found] == [document.id]
    assert embedder.calls == 1
