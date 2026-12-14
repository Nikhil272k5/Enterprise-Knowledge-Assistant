"""Key/value store abstraction: Redis in production, in-process fallback for dev/tests."""

from __future__ import annotations

import json
import logging
import threading
import time
from typing import Any, Protocol

import redis

from app.core.config import get_settings
from app.core.logging import log_event

logger = logging.getLogger(__name__)


class KVStore(Protocol):
    def get(self, key: str) -> str | None: ...
    def set(self, key: str, value: str, ttl: int) -> None: ...
    def incr(self, key: str, ttl: int) -> int: ...
    def delete(self, key: str) -> None: ...
    def ping(self) -> bool: ...
    @property
    def backend(self) -> str: ...


class MemoryStore:
    backend = "memory"

    def __init__(self) -> None:
        self._data: dict[str, tuple[str, float]] = {}
        self._lock = threading.Lock()

    def _live(self, key: str) -> tuple[str, float] | None:
        item = self._data.get(key)
        if item and item[1] < time.monotonic():
            del self._data[key]
            return None
        return item

    def get(self, key: str) -> str | None:
        with self._lock:
            item = self._live(key)
            return item[0] if item else None

    def set(self, key: str, value: str, ttl: int) -> None:
        with self._lock:
            self._data[key] = (value, time.monotonic() + ttl)

    def incr(self, key: str, ttl: int) -> int:
        with self._lock:
            item = self._live(key)
            if item is None:
                self._data[key] = ("1", time.monotonic() + ttl)
                return 1
            count = int(item[0]) + 1
            self._data[key] = (str(count), item[1])
            return count

    def delete(self, key: str) -> None:
        with self._lock:
            self._data.pop(key, None)

    def ping(self) -> bool:
        return True

    def clear(self) -> None:
        with self._lock:
            self._data.clear()


class RedisStore:
    backend = "redis"

    def __init__(self, url: str) -> None:
        self._r = redis.Redis.from_url(url, socket_timeout=2, socket_connect_timeout=2, decode_responses=True)

    def get(self, key: str) -> str | None:
        return self._r.get(key)  # type: ignore[return-value]

    def set(self, key: str, value: str, ttl: int) -> None:
        self._r.set(key, value, ex=ttl)

    def incr(self, key: str, ttl: int) -> int:
        pipe = self._r.pipeline()
        pipe.incr(key)
        pipe.expire(key, ttl, nx=True)
        return int(pipe.execute()[0])

    def delete(self, key: str) -> None:
        self._r.delete(key)

    def ping(self) -> bool:
        try:
            return bool(self._r.ping())
        except redis.RedisError:
            return False


class SafeStore:
    """Wraps a store so a Redis outage degrades (cache miss / limiter fail-open) instead of 500."""

    def __init__(self, inner: KVStore) -> None:
        self.inner = inner

    @property
    def backend(self) -> str:
        return self.inner.backend

    def get(self, key: str) -> str | None:
        try:
            return self.inner.get(key)
        except redis.RedisError:
            log_event(logger, "kv_unavailable", level=logging.WARNING, op="get")
            return None

    def set(self, key: str, value: str, ttl: int) -> None:
        try:
            self.inner.set(key, value, ttl)
        except redis.RedisError:
            log_event(logger, "kv_unavailable", level=logging.WARNING, op="set")

    def incr(self, key: str, ttl: int) -> int:
        try:
            return self.inner.incr(key, ttl)
        except redis.RedisError:
            log_event(logger, "kv_unavailable", level=logging.WARNING, op="incr")
            return 0  # fail open for rate limiting

    def delete(self, key: str) -> None:
        try:
            self.inner.delete(key)
        except redis.RedisError:
            log_event(logger, "kv_unavailable", level=logging.WARNING, op="delete")

    def ping(self) -> bool:
        return self.inner.ping()

    def get_json(self, key: str) -> Any | None:
        raw = self.get(key)
        if raw is None:
            return None
        try:
            return json.loads(raw)
        except ValueError:
            return None

    def set_json(self, key: str, value: Any, ttl: int) -> None:
        self.set(key, json.dumps(value, default=str), ttl)


_store: SafeStore | None = None


def get_store() -> SafeStore:
    global _store
    if _store is None:
        url = get_settings().redis_url
        _store = SafeStore(RedisStore(url) if url else MemoryStore())
    return _store


def set_store(store: SafeStore | None) -> None:
    global _store
    _store = store
