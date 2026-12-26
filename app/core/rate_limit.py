import ipaddress
import math
import threading
import time
from collections import OrderedDict, deque
from functools import lru_cache

from fastapi import HTTPException, Request, status

from app.core.config import settings


class RateLimiter:
    """Thread-safe in-memory sliding-window rate limiter with bounded key storage."""

    def __init__(self, max_keys: int = 10_000, sweep_interval: int = 256) -> None:
        if max_keys < 1:
            raise ValueError("max_keys must be at least 1")
        if sweep_interval < 1:
            raise ValueError("sweep_interval must be at least 1")
        self._lock = threading.Lock()
        self._buckets: OrderedDict[str, deque[float]] = OrderedDict()
        self._expiries: dict[str, float] = {}
        self._max_keys = max_keys
        self._sweep_interval = sweep_interval
        self._calls = 0

    def _sweep_expired(self, now: float) -> None:
        expired_keys = [
            existing_key for existing_key, expires_at in self._expiries.items() if expires_at <= now
        ]
        for existing_key in expired_keys:
            self._buckets.pop(existing_key, None)
            self._expiries.pop(existing_key, None)

    def check(self, key: str, limit: int, window_seconds: int) -> int | None:
        """Record a request for key or return Retry-After seconds when rate limited."""
        if not settings.RATE_LIMIT_ENABLED:
            return None

        now = time.monotonic()
        cutoff = now - window_seconds

        with self._lock:
            self._calls += 1
            if self._calls >= self._sweep_interval or len(self._buckets) >= self._max_keys:
                self._sweep_expired(now)
                self._calls = 0

            bucket = self._buckets.get(key)
            if bucket is not None:
                while bucket and bucket[0] <= cutoff:
                    bucket.popleft()
                if not bucket:
                    self._buckets.pop(key, None)
                    self._expiries.pop(key, None)
                    bucket = None

            if bucket is not None and len(bucket) >= limit:
                self._buckets.move_to_end(key)
                retry_after = math.ceil(window_seconds - (now - bucket[0]))
                return max(1, int(retry_after))

            if bucket is None:
                while len(self._buckets) >= self._max_keys:
                    oldest_key, _ = self._buckets.popitem(last=False)
                    self._expiries.pop(oldest_key, None)
                bucket = deque()
                self._buckets[key] = bucket

            bucket.append(now)
            self._expiries[key] = max(self._expiries.get(key, 0.0), now + window_seconds)
            self._buckets.move_to_end(key)
            return None

    def reset(self) -> None:
        """Clear all rate limit buckets."""
        with self._lock:
            self._buckets.clear()
            self._expiries.clear()
            self._calls = 0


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


@lru_cache(maxsize=16)
def _parse_trusted_networks(
    entries: tuple[str, ...],
) -> tuple[ipaddress.IPv4Network | ipaddress.IPv6Network, ...]:
    networks: list[ipaddress.IPv4Network | ipaddress.IPv6Network] = []
    for entry in entries:
        try:
            networks.append(ipaddress.ip_network(entry, strict=False))
        except ValueError:
            continue
    return tuple(networks)


def _is_trusted_proxy(ip_str: str) -> bool:
    """Return True if ip_str falls within any configured TRUSTED_PROXY_IPS network."""
    trusted_entries = settings.TRUSTED_PROXY_IPS
    if not trusted_entries:
        return False
    try:
        parsed_ip = ipaddress.ip_address(ip_str)
    except ValueError:
        return False
    networks = _parse_trusted_networks(tuple(trusted_entries))
    return any(parsed_ip in network for network in networks)


def get_client_ip(request: Request) -> str:
    """Return the client IP, honoring X-Forwarded-For only from trusted proxies."""
    peer_raw = request.client.host if request.client else "unknown"
    if not settings.TRUSTED_PROXY_IPS or not _is_trusted_proxy(peer_raw):
        return peer_raw

    xff = request.headers.get("x-forwarded-for", "")
    if not xff:
        return peer_raw

    for raw_part in reversed(xff.split(",")):
        part = raw_part.strip()
        if not part:
            break
        try:
            parsed_ip = ipaddress.ip_address(part)
        except ValueError:
            break
        if _is_trusted_proxy(str(parsed_ip)):
            continue
        return str(parsed_ip)

    return peer_raw
