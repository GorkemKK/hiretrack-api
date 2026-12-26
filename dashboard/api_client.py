"""HTTP client and pure formatting/validation helpers for the HireTrack dashboard."""

from __future__ import annotations

import ipaddress
import logging
import os
from datetime import UTC, date, datetime
from typing import Any
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import httpx

try:
    from dashboard.constants import (
        COOKIE_MAX_AGE,
        DEFAULT_API_BASE_URL,
        MAX_COOKIE_MAX_AGE,
        MIN_COOKIE_MAX_AGE,
        REQUEST_TIMEOUT,
        STATUS_LABELS,
    )
except ImportError:
    from constants import (
        COOKIE_MAX_AGE,
        DEFAULT_API_BASE_URL,
        MAX_COOKIE_MAX_AGE,
        MIN_COOKIE_MAX_AGE,
        REQUEST_TIMEOUT,
        STATUS_LABELS,
    )

API_BASE_URL = os.getenv("API_BASE_URL", DEFAULT_API_BASE_URL).rstrip("/")
logger = logging.getLogger("hiretrack.dashboard")


class ApiError(Exception):
    """Error raised when communicating with the HireTrack API."""

    def __init__(self, message: str, status_code: int | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code


def _sanitize_for_log(text: str, limit: int = 300) -> str:
    """Escape control characters and truncate text to prevent log forging."""
    truncated = text[:limit]
    return "".join(
        f"\\x{ord(c):02x}" if (ord(c) < 0x20 or ord(c) == 0x7F) else c for c in truncated
    )


def _normalize_client_ip(client_ip: str | None) -> str | None:
    """Return a normalized IP string when valid, otherwise None."""
    if not isinstance(client_ip, str):
        return None
    cleaned = client_ip.strip()
    if not cleaned:
        return None
    try:
        return str(ipaddress.ip_address(cleaned))
    except ValueError:
        return None


def _parse_trusted_proxy_networks(
    raw_value: str | list[str] | tuple[str, ...] | None,
) -> tuple[ipaddress.IPv4Network | ipaddress.IPv6Network, ...]:
    """Parse trusted proxy IPs/CIDRs, skipping invalid entries and rejecting wildcards."""
    if raw_value is None:
        return ()
    entries = raw_value.split(",") if isinstance(raw_value, str) else raw_value
    networks: list[ipaddress.IPv4Network | ipaddress.IPv6Network] = []
    for entry in entries:
        if not isinstance(entry, str):
            continue
        cleaned = entry.strip()
        if not cleaned:
            continue
        try:
            network = ipaddress.ip_network(cleaned, strict=False)
        except ValueError:
            continue
        if network.prefixlen == 0:
            continue
        networks.append(network)
    return tuple(networks)


def resolve_client_ip(
    peer_ip: str | None,
    x_forwarded_for: str | None = None,
    trusted_proxy_ips: str | list[str] | tuple[str, ...] | None = None,
) -> str | None:
    """Resolve client IP, trusting X-Forwarded-For only from configured trusted proxies."""
    normalized_peer = _normalize_client_ip(peer_ip)
    if normalized_peer is None:
        return None

    raw_trusted = (
        os.getenv("TRUSTED_PROXY_IPS", "") if trusted_proxy_ips is None else trusted_proxy_ips
    )
    trusted_networks = _parse_trusted_proxy_networks(raw_trusted)
    if not trusted_networks:
        return normalized_peer

    peer_addr = ipaddress.ip_address(normalized_peer)
    if not any(peer_addr in net for net in trusted_networks):
        return normalized_peer

    if not isinstance(x_forwarded_for, str) or not x_forwarded_for.strip():
        return normalized_peer

    for raw_part in reversed(x_forwarded_for.split(",")):
        part = _normalize_client_ip(raw_part)
        if part is None:
            return normalized_peer
        candidate_addr = ipaddress.ip_address(part)
        if any(candidate_addr in net for net in trusted_networks):
            continue
        return part

    return normalized_peer


def is_safe_http_url(url: str | None) -> bool:
    """Return True if url is a safe http:// or https:// URL without credentials or control chars."""
    if not isinstance(url, str):
        return False
    cleaned = url.strip()
    if not cleaned:
        return False
    if any(c.isspace() or ord(c) < 0x20 or ord(c) == 0x7F for c in cleaned):
        return False
    try:
        parsed = urlsplit(cleaned)
    except ValueError:
        return False
    if parsed.scheme.lower() not in {"http", "https"}:
        return False
    if not parsed.hostname:
        return False
    if parsed.username is not None or parsed.password is not None:
        return False
    return True


def clamp_cookie_max_age(value: Any) -> int:
    """Clamp cookie max-age to a safe [60, 86400] second window."""
    if isinstance(value, bool):
        return COOKIE_MAX_AGE
    try:
        parsed = int(value)
    except (TypeError, ValueError, OverflowError):
        parsed = COOKIE_MAX_AGE
    return max(MIN_COOKIE_MAX_AGE, min(MAX_COOKIE_MAX_AGE, parsed))


_clamp_cookie_max_age = clamp_cookie_max_age


def get_local_today() -> date:
    """Return today's date in DEFAULT_TIMEZONE, falling back to UTC if unavailable."""
    tz_name = (os.getenv("DEFAULT_TIMEZONE") or "UTC").strip() or "UTC"
    try:
        tz = ZoneInfo(tz_name)
    except (ZoneInfoNotFoundError, ValueError, KeyError):
        tz = UTC
    return datetime.now(tz).date()


def format_timestamp(value: str | None) -> str:
    """Format an ISO timestamp for compact UTC display."""
    if not value:
        return "—"
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if dt.tzinfo is not None:
            dt = dt.astimezone(UTC)
        return dt.strftime("%Y-%m-%d %H:%M UTC")
    except ValueError:
        return value


def format_status(status: str) -> str:
    """Return a display label for a status value."""
    return STATUS_LABELS.get(status, status.capitalize())


def extract_error_detail(response: httpx.Response) -> str:
    """Extract a readable error message from an API error response."""
    try:
        payload = response.json()
    except ValueError:
        logger.warning(
            "Non-JSON API error response (status=%s): %s",
            response.status_code,
            _sanitize_for_log(response.text),
        )
        return f"Request failed with status {response.status_code}."

    if isinstance(payload, dict) and "detail" in payload:
        detail = payload["detail"]
        if isinstance(detail, str):
            return detail
        if isinstance(detail, list):
            parts: list[str] = []
            for item in detail:
                if isinstance(item, dict):
                    loc = ".".join(str(x) for x in item.get("loc", []) if x != "body")
                    msg = str(item.get("msg", "Invalid value"))
                    parts.append(f"{loc}: {msg}" if loc else msg)
                else:
                    parts.append(str(item))
            if parts:
                return "; ".join(parts)

    return f"Request failed with status {response.status_code}."


def api_request(
    method: str,
    path: str,
    *,
    token: str | None = None,
    json: dict[str, Any] | None = None,
    params: dict[str, Any] | None = None,
    client_ip: str | None = None,
) -> Any:
    """Perform a JSON HTTP request against the FastAPI backend."""
    headers: dict[str, str] = {}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    normalized_ip = _normalize_client_ip(client_ip)
    if normalized_ip:
        headers["X-Forwarded-For"] = normalized_ip

    try:
        with httpx.Client(base_url=API_BASE_URL, timeout=REQUEST_TIMEOUT) as client:
            response = client.request(
                method,
                path,
                headers=headers,
                json=json,
                params=params,
            )
    except httpx.RequestError as exc:
        logger.warning("API request failed (%s %s): %s", method, path, exc)
        raise ApiError(
            "Unable to reach the backend API. Please try again later.",
            status_code=None,
        ) from exc

    if response.status_code >= 400:
        detail = extract_error_detail(response)
        if response.status_code == 401 and token:
            detail = detail or "Your session has expired. Please log in again."
        raise ApiError(detail, status_code=response.status_code)

    if response.status_code == 204 or not response.content:
        return None

    try:
        return response.json()
    except ValueError as exc:
        logger.warning(
            "Non-JSON API success response (status=%s): %s",
            response.status_code,
            _sanitize_for_log(response.text),
        )
        raise ApiError(
            "Received an unexpected response from the backend.",
            status_code=response.status_code,
        ) from exc


def api_download_csv(
    path: str,
    *,
    token: str,
    params: dict[str, Any] | None = None,
    client_ip: str | None = None,
) -> str:
    """Fetch raw CSV text from the FastAPI backend safely."""
    headers: dict[str, str] = {
        "Authorization": f"Bearer {token}",
        "Accept": "text/csv",
    }
    normalized_ip = _normalize_client_ip(client_ip)
    if normalized_ip:
        headers["X-Forwarded-For"] = normalized_ip

    try:
        with httpx.Client(base_url=API_BASE_URL, timeout=REQUEST_TIMEOUT) as client:
            response = client.get(path, headers=headers, params=params)
    except httpx.RequestError as exc:
        logger.warning("API CSV download failed (GET %s): %s", path, exc)
        raise ApiError(
            "Unable to reach the backend API. Please try again later.",
            status_code=None,
        ) from exc

    if response.status_code >= 400:
        detail = extract_error_detail(response)
        if response.status_code == 401 and token:
            detail = detail or "Your session has expired. Please log in again."
        raise ApiError(detail, status_code=response.status_code)

    content_type = response.headers.get("content-type", "").lower()
    if "text/html" in content_type:
        logger.warning(
            "Unexpected HTML response on CSV download (status=%s): %s",
            response.status_code,
            _sanitize_for_log(response.text),
        )
        raise ApiError(
            "Received an unexpected response from the backend.",
            status_code=response.status_code,
        )

    return response.text


def check_api_health() -> bool:
    """Check whether the backend /health endpoint responds."""
    try:
        api_request("GET", "/health")
        return True
    except ApiError:
        return False
