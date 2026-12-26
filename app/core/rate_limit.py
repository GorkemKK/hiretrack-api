import math
import threading
import time
from collections import deque

from fastapi import HTTPException, Request, status

from app.core.config import settings


class RateLimiter:
    """Thread-safe in-memory sliding-window rate limiter."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._buckets: dict[str, deque[float]] = {}

    def check(self, key: str, limit: int, window_seconds: int) -> int | None:
        """Record a request for key or return Retry-After seconds when rate limited."""
        if not settings.RATE_LIMIT_ENABLED:
            return None

        now = time.monotonic()
        cutoff = now - window_seconds

        with self._lock:
            bucket = self._buckets.get(key)
            if bucket is not None:
                while bucket and bucket[0] <= cutoff:
                    bucket.popleft()
                if not bucket:
                    del self._buckets[key]
                    bucket = None

            if bucket is not None and len(bucket) >= limit:
                retry_after = math.ceil(window_seconds - (now - bucket[0]))
                return max(1, int(retry_after))

            if bucket is None:
                bucket = deque()
                self._buckets[key] = bucket
            bucket.append(now)
            return None

    def reset(self) -> None:
        """Clear all rate limit buckets."""
        with self._lock:
            self._buckets.clear()


rate_limiter = RateLimiter()


def enforce_rate_limit(key: str, limit: int, window_seconds: int) -> None:
    """Raise HTTP 429 with Retry-After when the caller exceeds the rate limit."""
    retry_after = rate_limiter.check(key, limit=limit, window_seconds=window_seconds)
    if retry_after is not None:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many requests. Please try again later.",
            headers={"Retry-After": str(retry_after)},
        )


def get_client_ip(request: Request) -> str:
    """Return the connecting client IP without trusting spoofable forwarding headers."""
    return request.client.host if request.client else "unknown"
