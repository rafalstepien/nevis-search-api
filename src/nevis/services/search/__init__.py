"""Search service: client fuzzy search and document hybrid search (tasks 0002 and 0004)."""

from nevis.services.search.service import (
    DEFAULT_SEARCH_LIMIT,
    MAX_SEARCH_LIMIT,
    MIN_QUERY_LENGTH,
    QueryTooShortError,
    SearchService,
    reciprocal_rank_fusion,
)

__all__ = [
    "DEFAULT_SEARCH_LIMIT",
    "MAX_SEARCH_LIMIT",
    "MIN_QUERY_LENGTH",
    "QueryTooShortError",
    "SearchService",
    "reciprocal_rank_fusion",
]
