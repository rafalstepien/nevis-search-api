import math
from datetime import UTC, datetime

from nevis.domain import Client, Document, NewChunk, NewClient, NewDocument
from nevis.ports import DatabaseUnavailableError, DuplicateEmailError


class FakeDatabase:
    """In-memory stand-in for the database port. `available=False` simulates an outage."""

    def __init__(self, available: bool = True) -> None:
        self._available = available
        self._clients: list[tuple[Client, str]] = []
        self._documents: list[tuple[Document, list[NewChunk]]] = []

    async def ping(self) -> None:
        if not self._available:
            raise DatabaseUnavailableError("fake database: unavailable")

    async def create_client(self, new_client: NewClient, search_text: str) -> Client:
        if any(client.email == new_client.email for client, _ in self._clients):
            raise DuplicateEmailError(new_client.email)
        client = Client(id=len(self._clients) + 1, **vars(new_client))
        self._clients.append((client, search_text))
        return client

    async def search_clients(self, normalized_query: str, limit: int) -> list[Client]:
        matches = [
            (search_text.index(normalized_query), client)
            for client, search_text in self._clients
            if normalized_query in search_text
        ]
        matches.sort(
            key=lambda match: (
                match[0],
                len(match[1].first_name) + len(match[1].last_name),
                match[1].id,
            )
        )
        return [client for _, client in matches][:limit]

    async def client_exists(self, client_id: int) -> bool:
        return any(client.id == client_id for client, _ in self._clients)

    async def create_document(
        self, client_id: int, new_document: NewDocument, chunks: list[NewChunk]
    ) -> Document:
        document = Document(
            id=len(self._documents) + 1,
            client_id=client_id,
            created_at=datetime.now(UTC),
            **vars(new_document),
        )
        self._documents.append((document, chunks))
        return document

    async def keyword_search(self, query: str, limit: int) -> list[int]:
        # Documents with the most matching chunks first, standing in for ts_rank.
        words = query.lower().split()
        counts = [
            (
                sum(
                    all(word in chunk.text.lower() for word in words)
                    for chunk in chunks
                ),
                document.id,
            )
            for document, chunks in self._documents
        ]
        ranked = sorted(
            ((count, id) for count, id in counts if words and count),
            key=lambda pair: (-pair[0], pair[1]),
        )
        return [id for _, id in ranked][:limit]

    async def semantic_search(
        self, embedding: list[float], limit: int
    ) -> list[tuple[int, float]]:
        # Vectors are unit length, so the dot product is the cosine similarity.
        scored = [
            (document.id, max(math.sumprod(embedding, c.embedding) for c in chunks))
            for document, chunks in self._documents
            if chunks
        ]
        scored.sort(key=lambda pair: (-pair[1], pair[0]))
        return scored[:limit]

    async def get_documents(self, ids: list[int]) -> list[Document]:
        by_id = {document.id: document for document, _ in self._documents}
        return [by_id[id] for id in ids]
