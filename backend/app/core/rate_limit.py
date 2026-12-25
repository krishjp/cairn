"""Counts in memory, so each server process has its own and a restart clears them."""

import time
from collections import defaultdict, deque


class RateLimiter:
    def __init__(self, limit: int, seconds: int):
        self.limit = limit
        self.seconds = seconds
        self._hits: dict = defaultdict(deque)

    def allow(self, key) -> bool:
        """Count this attempt, unless the key has used up its share."""
        now = time.monotonic()
        hits = self._hits[key]
        while hits and hits[0] <= now - self.seconds:
            hits.popleft()
        if len(hits) >= self.limit:
            return False
        hits.append(now)
        return True
