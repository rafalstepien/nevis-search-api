import json
from collections.abc import Callable

import httpx2
import pytest
from openai import AsyncOpenAI

from nevis.infrastructure import OpenAIEmbedder
from nevis.ports import EmbedderRejectedError, EmbedderUnavailableError


def embedder(handler: Callable[[httpx2.Request], httpx2.Response]) -> OpenAIEmbedder:
    client = AsyncOpenAI(
        api_key="test-key",
        max_retries=0,
        http_client=httpx2.AsyncClient(transport=httpx2.MockTransport(handler)),
    )
    return OpenAIEmbedder(client, model="text-embedding-3-small", dimensions=3)


async def test_embed_sends_model_and_dimensions_and_returns_vectors_in_input_order(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level("INFO", logger="nevis.infrastructure.embedding.openai")
    requests: list[dict[str, object]] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        requests.append(json.loads(request.content))
        # OpenAI tags each vector with its input index; return them shuffled.
        data = [
            {"object": "embedding", "index": 1, "embedding": [0.0, 1.0, 0.0]},
            {"object": "embedding", "index": 0, "embedding": [1.0, 0.0, 0.0]},
        ]
        return httpx2.Response(
            200,
            json={
                "object": "list",
                "data": data,
                "model": "text-embedding-3-small",
                "usage": {"prompt_tokens": 2, "total_tokens": 2},
            },
        )

    vectors = await embedder(handler).embed(["first", "second"])

    assert vectors == [[1.0, 0.0, 0.0], [0.0, 1.0, 0.0]]
    [body] = requests
    assert body["input"] == ["first", "second"]
    assert body["model"] == "text-embedding-3-small"
    assert body["dimensions"] == 3
    assert caplog.messages[0] == "openai embed: 2 texts with text-embedding-3-small"
    assert caplog.messages[1].startswith("openai embed: 2 vectors in ")


def failing(status: int) -> Callable[[httpx2.Request], httpx2.Response]:
    def handler(request: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(status, json={"error": {"message": "boom"}})

    return handler


@pytest.mark.parametrize("status", [408, 409, 429, 500, 503])
async def test_transient_statuses_become_embedder_unavailable(status: int) -> None:
    with pytest.raises(EmbedderUnavailableError):
        await embedder(failing(status)).embed(["text"])


@pytest.mark.parametrize("status", [400, 401, 403, 404])
async def test_refused_requests_become_embedder_rejected(status: int) -> None:
    with pytest.raises(EmbedderRejectedError):
        await embedder(failing(status)).embed(["text"])


async def test_connection_errors_become_embedder_unavailable() -> None:
    def handler(request: httpx2.Request) -> httpx2.Response:
        raise httpx2.ConnectError("connection refused")

    with pytest.raises(EmbedderUnavailableError):
        await embedder(handler).embed(["text"])
