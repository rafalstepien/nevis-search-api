import asyncio
import hashlib
import json
import logging

from nevis.domain import Client, ScoredDocument
from nevis.ports import (
    Cache,
    CacheUnavailableError,
    Database,
    Embedder,
    EmbedderRejectedError,
    EmbedderUnavailableError,
)
from nevis.services.normalization import normalize

logger = logging.getLogger(__name__)

# pg_trgm needs at least 3 characters to use the trigram index.
MIN_QUERY_LENGTH = 3

DEFAULT_SEARCH_LIMIT = 10
MAX_SEARCH_LIMIT = 50

TOP_K_PER_RETRIEVER = 50
MIN_SIMILARITY = 0.3
RRF_K = 60
EMBED_TIMEOUT_SECONDS = 5
EMBEDDING_CACHE_TTL_SECONDS = 24 * 60 * 60


class QueryTooShortError(Exception):
    """The normalized query is shorter than MIN_QUERY_LENGTH."""


def reciprocal_rank_fusion(
    rankings: list[list[int]], k: int = RRF_K
) -> list[tuple[int, float]]:
    """Merges ranked id lists into (id, score) pairs, best first: each id scores
    sum(1 / (k + rank)) over the lists it appears in, rank counted from 1. Repeats
    within a list count at their first rank."""
    scores: dict[int, float] = {}
    for ranking in rankings:
        for rank, id in enumerate(dict.fromkeys(ranking), start=1):
            scores[id] = scores.get(id, 0.0) + 1 / (k + rank)
    return sorted(scores.items(), key=lambda pair: pair[1], reverse=True)


def _describe_semantic(
    nearest: list[tuple[int, float]], embedded: bool, passed: int
) -> str:
    if not embedded:
        return "skipped (no query embedding)"
    if not nearest:
        return "no documents"
    best_id, best_score = nearest[0]
    return (
        f"{passed}/{len(nearest)} documents >= {MIN_SIMILARITY}, "
        f"best {best_score:.3f} (document {best_id})"
    )


class SearchService:
    def __init__(self, database: Database, embedder: Embedder, cache: Cache) -> None:
        self._database = database
        self._embedder = embedder
        self._cache = cache

    async def search_clients(self, query: str, limit: int) -> list[Client]:
        normalized = normalize(query)
        if len(normalized) < MIN_QUERY_LENGTH:
            raise QueryTooShortError(
                f"query must have at least {MIN_QUERY_LENGTH} letters or digits"
            )
        return await self._database.search_clients(normalized, limit)

    async def search_documents(self, query: str, limit: int) -> list[ScoredDocument]:
        """Hybrid search: keyword and semantic rankings merged with RRF, the best
        `limit` documents first. Falls back to keyword results alone when the embedder
        is unavailable."""
        # The embedding lookup (cache, maybe OpenAI) does not touch the database, so the
        # keyword query runs meanwhile.
        keyword_ids, embedding = await asyncio.gather(
            self._database.keyword_search(query, TOP_K_PER_RETRIEVER),
            self._query_embedding(query),
        )
        nearest = (
            []
            if embedding is None
            else await self._database.semantic_search(embedding, TOP_K_PER_RETRIEVER)
        )
        semantic_ids = [id for id, score in nearest if score >= MIN_SIMILARITY]
        fused = reciprocal_rank_fusion([semantic_ids, keyword_ids])[:limit]
        ids = [id for id, _ in fused]
        # The query text stays out of the logs; scores show why a document was missed.
        logger.info(
            "document search: keyword %d documents; semantic %s; %d documents %s",
            len(keyword_ids),
            _describe_semantic(nearest, embedding is not None, len(semantic_ids)),
            len(ids),
            ids,
        )
        documents = await self._database.get_documents(ids)
        return [
            ScoredDocument(**vars(document), score=score)
            for document, (_, score) in zip(documents, fused, strict=True)
        ]

    async def _query_embedding(self, query: str) -> list[float] | None:
        # Case and spacing don't change the meaning, so such variants share one entry.
        text = " ".join(query.lower().split())
        digest = hashlib.sha256(text.encode("utf-8")).hexdigest()
        # Model and size both shape the vector, so a change to either misses old entries.
        embedder = self._embedder
        key = f"embedding:{embedder.model}:{embedder.dimensions}:{digest}"

        try:
            cached = await self._cache.get(key)
        except CacheUnavailableError:
            logger.warning("embedding cache unavailable, calling the embedder")
            cached = None
        if cached is not None:
            embedding: list[float] = json.loads(cached)
            return embedding

        try:
            async with asyncio.timeout(EMBED_TIMEOUT_SECONDS):
                [embedding] = await self._embedder.embed([text])
        except (EmbedderUnavailableError, EmbedderRejectedError, TimeoutError) as exc:
            logger.warning("embedder failed (%r), returning keyword results only", exc)
            return None

        try:
            await self._cache.set(
                key, json.dumps(embedding).encode(), EMBEDDING_CACHE_TTL_SECONDS
            )
        except CacheUnavailableError:
            pass  # already logged on get
        return embedding
