from typing import Protocol

from nevis.domain import Client, Document, NewChunk, NewClient, NewDocument


class DatabaseUnavailableError(Exception):
    """The database cannot be reached."""


class DuplicateEmailError(Exception):
    """A client with this email already exists."""


class Database(Protocol):
    """Persistence port."""

    async def ping(self) -> None: ...

    async def create_client(self, new_client: NewClient, search_text: str) -> Client:
        """Raises DuplicateEmailError if the email is taken."""
        ...

    async def search_clients(self, normalized_query: str, limit: int) -> list[Client]:
        """At most `limit` clients whose search_text contains the already-normalized
        query, best first: earliest match position, then shortest full name."""
        ...

    async def client_exists(self, client_id: int) -> bool: ...

    async def create_document(
        self, client_id: int, new_document: NewDocument, chunks: list[NewChunk]
    ) -> Document:
        """Stores the document and its chunks in one transaction."""
        ...

    async def keyword_search(self, query: str, limit: int) -> list[int]:
        """Document ids of the `limit` chunks that best match the query's words, best
        first. A document repeats once per matching chunk."""
        ...

    async def semantic_search(
        self, embedding: list[float], limit: int
    ) -> list[tuple[int, float]]:
        """(document id, cosine similarity) of the `limit` chunks nearest to the
        embedding, best first. A document repeats once per chunk."""
        ...

    async def get_documents(self, ids: list[int]) -> list[Document]:
        """The documents with these ids, in the order of `ids`."""
        ...
