"""Simple Redis fixed-window rate limiter for the inbound webhook (PRD 5.8).

Guards against a misconfigured sender or a runaway loop hammering the pipeline. Fixed
window keyed by sender: the first request in a window sets a counter with a TTL, each
subsequent request increments it, and once it exceeds the max the window rejects until it
expires. Fixed-window is intentionally chosen over a sliding log — it's O(1), needs a
single INCR, and is more than enough for abuse prevention at this scale.
"""

from __future__ import annotations

from app.config import get_settings
from app.queue.connection import get_redis


def check_rate_limit(key: str) -> bool:
    """Return True if the request is allowed, False if the sender is over the limit."""
    settings = get_settings()
    redis = get_redis()
    redis_key = f"ratelimit:{key}"

    count = redis.incr(redis_key)
    if count == 1:
        # First hit in this window — start the TTL clock.
        redis.expire(redis_key, settings.rate_limit_window_seconds)
    return count <= settings.rate_limit_max_requests
