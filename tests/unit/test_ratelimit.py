from __future__ import annotations

from app.services.ratelimit import SlidingWindowLimiter


def test_limiter_allows_up_to_the_limit():
    limiter = SlidingWindowLimiter(limit=2, window_seconds=60)
    assert limiter.allow("ip", now=0)
    assert limiter.allow("ip", now=1)
    assert not limiter.allow("ip", now=2)


def test_limiter_window_slides():
    limiter = SlidingWindowLimiter(limit=2, window_seconds=10)
    assert limiter.allow("ip", now=0)
    assert limiter.allow("ip", now=1)
    assert not limiter.allow("ip", now=5)
    assert limiter.allow("ip", now=11)
    assert limiter.allow("ip", now=12)


def test_limiter_is_per_key():
    limiter = SlidingWindowLimiter(limit=1, window_seconds=10)
    assert limiter.allow("a", now=0)
    assert not limiter.allow("a", now=1)
    assert limiter.allow("b", now=1)


def test_zero_limit_disables_the_limiter():
    limiter = SlidingWindowLimiter(limit=0, window_seconds=10)
    for _ in range(100):
        assert limiter.allow("ip", now=0)
