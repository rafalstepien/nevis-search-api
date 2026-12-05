import hashlib
import math
import random
from collections.abc import Sequence

from nevis.ports import EmbedderRejectedError, EmbedderUnavailableError


class FakeEmbedder:
    """Deterministic stand-in for the OpenAI embedder.

    The same text always gets the same unit-length vector. Every call is recorded in
    `calls`, so tests can assert how many times the embedder was used. The next
    `fail_times` calls raise EmbedderUnavailableError, to simulate an outage; with
    `rejects` set, every call raises EmbedderRejectedError instead. Texts in
    `vectors` get that fixed vector instead, so tests can make texts similar.
    """

    def __init__(
        self,
        model: str = "text-embedding-3-small",
        dimensions: int = 1536,
        fail_times: int = 0,
    ) -> None:
        self._model = model
        self._dimensions = dimensions
        self.calls: list[list[str]] = []
        self.fail_times = fail_times
        self.vectors: dict[str, list[float]] = {}
        self.rejects = False

    @property
    def model(self) -> str:
        return self._model

    @property
    def dimensions(self) -> int:
        return self._dimensions

    async def embed(self, texts: Sequence[str]) -> list[list[float]]:
        self.calls.append(list(texts))
        if self.rejects:
            raise EmbedderRejectedError("fake embedder: rejected")
        if self.fail_times:
            self.fail_times -= 1
            raise EmbedderUnavailableError("fake embedder: unavailable")
        return [self.vectors.get(text) or self._vector(text) for text in texts]

    def _vector(self, text: str) -> list[float]:
        seed = int.from_bytes(hashlib.sha256(text.encode("utf-8")).digest()[:8], "big")
        rng = random.Random(seed)
        values = [rng.uniform(-1.0, 1.0) for _ in range(self._dimensions)]
        norm = math.sqrt(sum(v * v for v in values)) or 1.0
        return [v / norm for v in values]
