"""Retry with exponential backoff, and a small circuit breaker, for provider calls."""

from __future__ import annotations

import logging
import random
import threading
import time
from collections.abc import Callable
from typing import TypeVar

from app.core.exceptions import ProviderError
from app.core.logging import log_event

T = TypeVar("T")
logger = logging.getLogger(__name__)


def retry_call(
    fn: Callable[[], T],
    *,
    retries: int,
    base_delay: float,
    op: str,
    sleep: Callable[[float], None] = time.sleep,
) -> T:
    """Retry only transient ProviderErrors (timeouts, 429, 5xx). Non-transient (4xx) fail fast."""
    attempt = 0
    while True:
        try:
            return fn()
        except ProviderError as exc:
            attempt += 1
            if not exc.transient or attempt > retries:
                raise
            delay = base_delay * (2 ** (attempt - 1)) * (0.5 + random.random() / 2)  # noqa: S311
            log_event(logger, "provider_retry", level=logging.WARNING, op=op, attempt=attempt, category=exc.category)
            sleep(delay)


class CircuitBreaker:
    """Opens after `threshold` consecutive failures; half-opens after `cooldown` seconds."""

    def __init__(self, name: str, threshold: int = 5, cooldown: float = 30.0) -> None:
        self.name, self.threshold, self.cooldown = name, threshold, cooldown
        self._failures = 0
        self._opened_at: float | None = None
        self._lock = threading.Lock()

    @property
    def is_open(self) -> bool:
        with self._lock:
            if self._opened_at is None:
                return False
            if time.monotonic() - self._opened_at >= self.cooldown:
                return False  # half-open: allow a trial call
            return True

    def record_success(self) -> None:
        with self._lock:
            self._failures, self._opened_at = 0, None

    def record_failure(self) -> None:
        with self._lock:
            self._failures += 1
            if self._failures >= self.threshold:
                self._opened_at = time.monotonic()

    def call(self, fn: Callable[[], T]) -> T:
        if self.is_open:
            raise ProviderError(f"{self.name} circuit open", transient=False, category="circuit_open")
        try:
            result = fn()
        except ProviderError as exc:
            if exc.transient:
                self.record_failure()
            raise
        self.record_success()
        return result
