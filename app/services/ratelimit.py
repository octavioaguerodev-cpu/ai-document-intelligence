"""In-process rate limiting.

A single-process token bucket is enough for the MVP and for the demo. It is
explicitly *not* a distributed limiter; see docs/DECISIONS.md.
"""

from __future__ import annotations

import threading
import time
from collections import defaultdict, deque


class SlidingWindowLimiter:
    def __init__(self, limit: int, window_seconds: float) -> None:
        self.limit = limit
        self.window_seconds = window_seconds
        self._events: dict[str, deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    def allow(self, key: str, *, now: float | None = None) -> bool:
        if self.limit <= 0:
            return True
        moment = now if now is not None else time.monotonic()
        cutoff = moment - self.window_seconds
        with self._lock:
            events = self._events[key]
            while events and events[0] < cutoff:
                events.popleft()
            if len(events) >= self.limit:
                return False
            events.append(moment)
            return True

    def reset(self) -> None:
        with self._lock:
            self._events.clear()
