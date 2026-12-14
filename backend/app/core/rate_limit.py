"""Fixed-window rate limiting on top of the KV store (Redis when configured)."""

from __future__ import annotations

import time

from app.core.exceptions import RateLimited
from app.core.kv import SafeStore, get_store

SAFE_MESSAGE = "Too many requests. Please slow down and try again shortly."


def check_rate_limit(
    scope: str, identity: str, *, limit: int, window_seconds: int, store: SafeStore | None = None
) -> None:
    """Raises RateLimited (HTTP 429) when `identity` exceeded `limit` hits in the window."""
    if limit <= 0:
        return
    store = store or get_store()
    window = int(time.time() // window_seconds)
    count = store.incr(f"rl:{scope}:{identity}:{window}", window_seconds + 1)
    if count > limit:
        retry_after = window_seconds - int(time.time() % window_seconds)
        raise RateLimited(SAFE_MESSAGE, headers={"Retry-After": str(max(1, retry_after))})
