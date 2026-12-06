"""In-memory sliding-window rate limiter (phase 7).

The application is a local single-user MVP, so a process-local limiter is enough and
avoids a new dependency (Redis) for a requirement that is explicitly not multi-tenant.
Buckets are keyed by action and client address; old hits are pruned on every check.
"""

from __future__ import annotations

import time
from collections import deque
from collections.abc import Callable


class InMemoryRateLimiter:
    """Count requests per ``(bucket, client)`` inside a sliding time window."""

    def __init__(self, *, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        self._hits: dict[tuple[str, str], deque[float]] = {}

    def allow(
        self,
        *,
        bucket: str,
        client: str,
        limit: int,
        window_seconds: float,
    ) -> bool:
        """Record one attempt and return whether it is inside the configured limit."""
        if limit < 1 or window_seconds <= 0:
            return False
        now = self._clock()
        cutoff = now - window_seconds
        key = (bucket, client)
        hits = self._hits.get(key)
        if hits is None:
            hits = deque()
            self._hits[key] = hits
        while hits and hits[0] <= cutoff:
            hits.popleft()
        if len(hits) >= limit:
            return False
        hits.append(now)
        return True

    def reset(self) -> None:
        """Drop all state; used by tests and by a future configuration reload."""
        self._hits.clear()
