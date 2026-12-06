import logging
import time
from collections.abc import Sequence

from openai import APIError, APIStatusError, AsyncOpenAI

from nevis.ports import EmbedderRejectedError, EmbedderUnavailableError

logger = logging.getLogger(__name__)

# The statuses the OpenAI SDK itself treats as worth retrying; other 4xx are permanent.
TRANSIENT_STATUSES = {408, 409, 429}


class OpenAIEmbedder:
    """Embedder port backed by the OpenAI embeddings API.

    Retries and timeouts belong to the callers (upload retries, search falls back to
    keyword results), so build the client with max_retries=0. Transient failures raise
    EmbedderUnavailableError, refused requests raise EmbedderRejectedError.
    """

    def __init__(self, client: AsyncOpenAI, model: str, dimensions: int) -> None:
        self._client = client
        self._model = model
        self._dimensions = dimensions

    @property
    def model(self) -> str:
        return self._model

    @property
    def dimensions(self) -> int:
        return self._dimensions

    async def embed(self, texts: Sequence[str]) -> list[list[float]]:
        # shortcut: one request per call; fine for the 200k-character document cap
        # (~50k tokens, plus overlap) and the 300-character title repeated in each of
        # up to ~240 chunks (~20k tokens). Split into batches if inputs could pass
        # OpenAI's per-request limits (2048 inputs, 300k tokens).
        logger.info("openai embed: %d texts with %s", len(texts), self._model)
        started = time.monotonic()
        try:
            response = await self._client.embeddings.create(
                input=list(texts), model=self._model, dimensions=self._dimensions
            )
        except APIStatusError as exc:
            if exc.status_code in TRANSIENT_STATUSES or exc.status_code >= 500:
                logger.warning("openai embed failed, transient: %r", exc)
                raise EmbedderUnavailableError(f"openai embeddings: {exc}") from exc
            logger.error("openai embed rejected: %r", exc)
            raise EmbedderRejectedError(f"openai embeddings: {exc}") from exc
        except APIError as exc:  # connection errors, timeouts, malformed responses
            logger.warning("openai embed failed, transient: %r", exc)
            raise EmbedderUnavailableError(f"openai embeddings: {exc}") from exc
        logger.info(
            "openai embed: %d vectors in %.0f ms",
            len(response.data),
            (time.monotonic() - started) * 1000,
        )
        return [item.embedding for item in sorted(response.data, key=lambda d: d.index)]
