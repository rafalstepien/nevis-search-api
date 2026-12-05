from typing import Protocol


class CacheUnavailableError(Exception):
    """The cache cannot be reached. Callers must treat the cache as optional."""


class Cache(Protocol):
    async def get(self, key: str) -> bytes | None: ...

    async def set(self, key: str, value: bytes, ttl_seconds: int) -> None: ...
