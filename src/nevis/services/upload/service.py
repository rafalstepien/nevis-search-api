import asyncio
import logging
from collections.abc import Sequence

from tenacity import (
    before_sleep_log,
    retry,
    retry_if_exception_type,
    stop_after_attempt,
    wait_exponential,
)

from nevis.domain import Client, Document, NewChunk, NewClient, NewDocument
from nevis.ports import Database, Embedder, EmbedderUnavailableError
from nevis.services.normalization import normalize
from nevis.services.upload.chunking import chunk_text
from nevis.settings import DocumentSettings

logger = logging.getLogger(__name__)

EMBED_TIMEOUT_SECONDS = 5
EMBED_RETRIES = 3


class ClientNotFoundError(Exception):
    """The document's client does not exist."""


class DocumentTooLargeError(Exception):
    """The document content exceeds the configured size limits."""


# Only transient failures are retried; EmbedderRejectedError propagates on first raise.
@retry(
    retry=retry_if_exception_type(EmbedderUnavailableError),
    stop=stop_after_attempt(1 + EMBED_RETRIES),
    # Waits 0.5s, 1s, 2s between the 4 attempts (cap of 4s only applies past 3 retries).
    wait=wait_exponential(multiplier=0.5, max=4),
    reraise=True,
    before_sleep=before_sleep_log(logger, logging.WARNING),
)
async def embed_with_retry(
    embedder: Embedder, texts: Sequence[str]
) -> list[list[float]]:
    try:
        async with asyncio.timeout(EMBED_TIMEOUT_SECONDS):
            return await embedder.embed(texts)
    except TimeoutError as exc:
        raise EmbedderUnavailableError(
            f"embedder did not answer within {EMBED_TIMEOUT_SECONDS}s"
        ) from exc


class UploadService:
    def __init__(
        self,
        database: Database,
        embedder: Embedder,
        document_settings: DocumentSettings,
    ) -> None:
        self._database = database
        self._embedder = embedder
        self._document_settings = document_settings

    async def create_client(self, new_client: NewClient) -> Client:
        first, last = new_client.first_name, new_client.last_name
        fields = [
            # Both name orders, so "Rafał Stępień" and "Stępień Rafał" both match;
            # first or last name alone are substrings of either.
            first + last,
            last + first,
            new_client.email,
            new_client.description or "",
            *new_client.social_links,
        ]
        search_text = "|".join(normalize(f) for f in fields)
        return await self._database.create_client(new_client, search_text)

    async def create_document(
        self, client_id: int, new_document: NewDocument
    ) -> Document:
        content = new_document.content
        if (
            len(content) > self._document_settings.max_characters
            or len(content.encode("utf-8")) > self._document_settings.max_size_kb * 1000
        ):
            raise DocumentTooLargeError(
                f"content must be at most {self._document_settings.max_characters} characters "
                f"and {self._document_settings.max_size_kb} KB"
            )
        if not await self._database.client_exists(client_id):
            raise ClientNotFoundError(client_id)

        # Tokenizing a full-size document is 100+ ms of CPU work: in a worker thread it
        # does not stall the event loop, and with it every other request.
        texts = await asyncio.to_thread(chunk_text, content)
        # The title is embedded with every chunk but stored only once per chunk, unprefixed.
        embeddings = await embed_with_retry(
            self._embedder, [f"{new_document.title}\n\n{t}" for t in texts]
        )
        chunks = [
            NewChunk(text=t, embedding=e)
            for t, e in zip(texts, embeddings, strict=True)
        ]
        return await self._database.create_document(client_id, new_document, chunks)
