"""How the upload's embedder retry reacts to transient vs permanent failures. The
search fallback is covered against Postgres in tests/integration/test_document_search.py."""

from collections.abc import Sequence

import pytest
from tenacity import wait_none

from nevis.ports import EmbedderRejectedError, EmbedderUnavailableError
from nevis.services import EMBED_RETRIES, embed_with_retry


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
