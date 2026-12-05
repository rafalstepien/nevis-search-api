"""Upload service: creates clients and documents (tasks 0002 and 0003)."""

from nevis.services.upload.chunking import MAX_CHUNK_TOKENS, OVERLAP_TOKENS, chunk_text
from nevis.services.upload.service import (
    EMBED_RETRIES,
    ClientNotFoundError,
    DocumentTooLargeError,
    UploadService,
    embed_with_retry,
)

__all__ = [
    "EMBED_RETRIES",
    "MAX_CHUNK_TOKENS",
    "OVERLAP_TOKENS",
    "ClientNotFoundError",
    "DocumentTooLargeError",
    "UploadService",
    "chunk_text",
    "embed_with_retry",
]
