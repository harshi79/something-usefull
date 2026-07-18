"""Token-bucket-ish sliding window anti-spam per (bot, user).

Implemented in-memory with asyncio.Lock — one process only (consistent with the
rest of the single-process long-polling architecture).  Good enough to blunt
scripted spam; not a hard DDoS shield (that's Telegram's problem).
"""
from __future__ import annotations

import asyncio
import time
from collections import defaultdict, deque
from typing import DefaultDict, Deque


class RateLimiter:
    def __init__(self, per_minute: int = 20, window_seconds: float = 60.0) -> None:
        self.per_minute = per_minute
        self.window = window_seconds
        self._hits: DefaultDict[tuple[int, int], Deque[float]] = defaultdict(deque)
        self._lock = asyncio.Lock()

    async def hit(self, bot_id: int, user_id: int) -> bool:
        """Return True if the request is allowed, False if it should be dropped."""
        now = time.monotonic()
        cutoff = now - self.window
        key = (bot_id, user_id)
        async with self._lock:
            dq = self._hits[key]
            while dq and dq[0] < cutoff:
                dq.popleft()
            if len(dq) >= self.per_minute:
                return False
            dq.append(now)
            return True

    def clear(self, bot_id: int, user_id: int) -> None:
        self._hits.pop((bot_id, user_id), None)
