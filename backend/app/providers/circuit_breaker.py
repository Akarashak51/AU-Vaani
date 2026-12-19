"""Async circuit breaker protecting upstream AWS speech/LLM calls (HLD §4).

Opens after `failure_threshold` failures inside `window_sec`, staying open for `recovery_sec`.
"""
from __future__ import annotations

import time
from collections import deque
from collections.abc import Awaitable, Callable
from typing import TypeVar

T = TypeVar("T")


class CircuitOpenError(RuntimeError):
    """Raised immediately when a provider circuit breaker is open."""


class CircuitBreaker:
    def __init__(
        self,
        name: str,
        *,
        failure_threshold: int = 3,
        window_sec: float = 60.0,
        recovery_sec: float = 30.0,
    ) -> None:
        self.name = name
        self.failure_threshold = failure_threshold
        self.window_sec = window_sec
        self.recovery_sec = recovery_sec
        self._failures: deque[float] = deque()
        self._opened_at: float | None = None

    def _prune(self, now: float) -> None:
        cutoff = now - self.window_sec
        while self._failures and self._failures[0] < cutoff:
            self._failures.popleft()

    @property
    def is_open(self) -> bool:
        if self._opened_at is None:
            return False
        if (time.monotonic() - self._opened_at) >= self.recovery_sec:
            return False  # half-open: allow one probe
        return True

    def record_success(self) -> None:
        self._failures.clear()
        self._opened_at = None

    def record_failure(self) -> None:
        now = time.monotonic()
        self._prune(now)
        self._failures.append(now)
        if len(self._failures) >= self.failure_threshold:
            self._opened_at = now

    async def call(self, fn: Callable[[], Awaitable[T]]) -> T:
        if self.is_open:
            raise CircuitOpenError(f"Circuit breaker '{self.name}' is open.")
        try:
            result = await fn()
        except Exception:
            self.record_failure()
            raise
        self.record_success()
        return result
