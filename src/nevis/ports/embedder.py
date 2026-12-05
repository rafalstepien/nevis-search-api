from collections.abc import Sequence
from typing import Protocol


class EmbedderUnavailableError(Exception):
    """The embedding provider failed or timed out. Transient: worth retrying."""


class EmbedderRejectedError(Exception):
    """The embedding provider refused the request (bad input, bad credentials).
    Permanent: retrying cannot help."""


class Embedder(Protocol):
    """Turns texts into embedding vectors."""

    @property
    def model(self) -> str: ...

    @property
    def dimensions(self) -> int: ...

    async def embed(self, texts: Sequence[str]) -> list[list[float]]: ...
