"""Async token bucket, one per TMS API key. Every TMS call (retries and verify-reads too) acquires."""

import asyncio
import time


class TokenBucket:
    def __init__(self, rate_per_min: float, burst: int):
        self.rate = rate_per_min / 60.0  # tokens per second
        self.capacity = float(burst)
        self.tokens = float(burst)
        self.updated = time.monotonic()
        self.paused_until = 0.0
        self._lock = asyncio.Lock()

    def pause(self, seconds: float) -> None:
        """Honour a 429 Retry-After for every caller on this key, not just the one that got the 429."""
        self.paused_until = max(self.paused_until, time.monotonic() + seconds)

    async def acquire(self) -> None:
        async with self._lock:  # FIFO-ish: callers queue here, so waits don't stampede
            while True:
                now = time.monotonic()
                if now < self.paused_until:
                    await asyncio.sleep(self.paused_until - now)
                    continue
                self.tokens = min(self.capacity, self.tokens + (now - self.updated) * self.rate)
                self.updated = now
                if self.tokens >= 1:
                    self.tokens -= 1
                    return
                await asyncio.sleep((1 - self.tokens) / self.rate)


_buckets: dict[str, TokenBucket] = {}


def limiter_for(tenant_fp: str, rate_per_min: float, burst: int) -> TokenBucket:
    if tenant_fp not in _buckets:
        _buckets[tenant_fp] = TokenBucket(rate_per_min, burst)
    return _buckets[tenant_fp]


def reset_limiters() -> None:
    _buckets.clear()
