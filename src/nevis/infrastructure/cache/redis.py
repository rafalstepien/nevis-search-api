import logging
from typing import cast

from redis.asyncio import Redis
from redis.asyncio.retry import Retry
from redis.backoff import NoBackoff
from redis.exceptions import RedisError

from nevis.ports import CacheUnavailableError

# The cache is optional: a slow or down Redis must fail fast so search can call the
# embedder instead, so no retries and a timeout well inside the 300 ms cache-hit budget.
REDIS_TIMEOUT_SECONDS = 0.1

# Keys hold a hash of the query, never the query itself, so they are safe to log.
logger = logging.getLogger(__name__)


class RedisCache:
    """Cache port backed by Redis. Any Redis or network error becomes
    CacheUnavailableError."""

    def __init__(self, url: str) -> None:
        self._client = Redis.from_url(
            url,
            socket_connect_timeout=REDIS_TIMEOUT_SECONDS,
            socket_timeout=REDIS_TIMEOUT_SECONDS,
            retry=Retry(NoBackoff(), retries=0),
        )

    async def get(self, key: str) -> bytes | None:
        try:
            # bytes, not str: the client is built without decode_responses.
            value = cast(bytes | None, await self._client.get(key))
        except (RedisError, OSError) as exc:
            logger.warning("redis get %s failed: %r", key, exc)
            raise CacheUnavailableError("redis is unreachable") from exc
        if value is None:
            logger.info("redis get %s: miss", key)
        else:
            logger.info("redis get %s: hit (%d bytes)", key, len(value))
        return value

    async def set(self, key: str, value: bytes, ttl_seconds: int) -> None:
        try:
            await self._client.set(key, value, ex=ttl_seconds)
        except (RedisError, OSError) as exc:
            logger.warning("redis set %s failed: %r", key, exc)
            raise CacheUnavailableError("redis is unreachable") from exc
        logger.info("redis set %s (%d bytes, ttl %ds)", key, len(value), ttl_seconds)
