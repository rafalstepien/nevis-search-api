import time
from collections.abc import Iterator

import pytest
from redis.asyncio import Redis
from testcontainers.community.redis import RedisContainer

from nevis.infrastructure import RedisCache
from nevis.ports import CacheUnavailableError

REDIS_IMAGE = "redis:7-alpine"  # keep in sync with docker-compose.yml


@pytest.fixture(scope="module")
def redis_url() -> Iterator[str]:
    with RedisContainer(REDIS_IMAGE) as redis:
        host = redis.get_container_host_ip()
        port = redis.get_exposed_port(6379)
        yield f"redis://{host}:{port}/0"


async def test_get_returns_what_set_stored_with_its_ttl(
    redis_url: str, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level("INFO", logger="nevis.infrastructure.cache.redis")
    cache = RedisCache(redis_url)

    await cache.set("embedding:test:stored", b"[0.1, 0.2]", ttl_seconds=60)

    assert await cache.get("embedding:test:stored") == b"[0.1, 0.2]"
    async with Redis.from_url(redis_url) as raw:
        assert 0 < await raw.ttl("embedding:test:stored") <= 60
    assert caplog.messages == [
        "redis set embedding:test:stored (10 bytes, ttl 60s)",
        "redis get embedding:test:stored: hit (10 bytes)",
    ]


async def test_get_of_a_missing_key_returns_none(
    redis_url: str, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level("INFO", logger="nevis.infrastructure.cache.redis")

    assert await RedisCache(redis_url).get("embedding:test:missing") is None
    assert caplog.messages == ["redis get embedding:test:missing: miss"]


async def test_unreachable_redis_fails_fast_with_cache_unavailable(
    caplog: pytest.LogCaptureFixture,
) -> None:
    cache = RedisCache("redis://localhost:1/0")  # nothing listens on port 1
    started = time.monotonic()

    with pytest.raises(CacheUnavailableError):
        await cache.get("embedding:test:any")
    with pytest.raises(CacheUnavailableError):
        await cache.set("embedding:test:any", b"x", ttl_seconds=60)

    assert time.monotonic() - started < 1
    assert [record.levelname for record in caplog.records] == ["WARNING", "WARNING"]
