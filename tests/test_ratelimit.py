import asyncio
import time

from app.tms.ratelimit import TokenBucket, limiter_for, reset_limiters


async def test_burst_then_throttle():
    b = TokenBucket(rate_per_min=600, burst=2)  # 10/s
    t0 = time.monotonic()
    for _ in range(5):  # 2 free, then 3 at 0.1s each
        await b.acquire()
    assert 0.25 <= time.monotonic() - t0 < 0.6


async def test_pause_blocks_all_callers():
    b = TokenBucket(rate_per_min=6000, burst=5)
    b.pause(0.3)
    t0 = time.monotonic()
    await asyncio.gather(b.acquire(), b.acquire())
    assert time.monotonic() - t0 >= 0.29


def test_one_bucket_per_tenant():
    reset_limiters()
    a = limiter_for("tenantA", 27, 3)
    assert limiter_for("tenantA", 27, 3) is a
    assert limiter_for("tenantB", 27, 3) is not a


def test_default_rate_stays_under_30_per_minute():
    from app.config import Settings

    s = Settings()
    assert s.tms_rate_per_min < 30 and s.tms_burst <= 5
