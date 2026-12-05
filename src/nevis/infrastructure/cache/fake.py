from nevis.ports import CacheUnavailableError


class FakeCache:
    """In-memory stand-in for Redis. Ignores TTLs.

    Every call is recorded in `gets` and `sets`, so tests can assert how the cache was
    used. `available=False` makes every call fail the way a refused connection does.
    """

    def __init__(self, available: bool = True) -> None:
        self.available = available
        self.gets: list[str] = []
        self.sets: list[str] = []
        self._values: dict[str, bytes] = {}

    async def get(self, key: str) -> bytes | None:
        self.gets.append(key)
        self._check_available()
        return self._values.get(key)

    async def set(self, key: str, value: bytes, ttl_seconds: int) -> None:
        self.sets.append(key)
        self._check_available()
        self._values[key] = value

    def _check_available(self) -> None:
        if not self.available:
            raise CacheUnavailableError("fake cache: connection refused")
