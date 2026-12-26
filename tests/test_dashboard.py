"""Tests for pure-Python dashboard modules (no Streamlit required)."""

from __future__ import annotations

import ipaddress
from datetime import UTC, datetime
from typing import Any
from unittest.mock import MagicMock

import httpx
import pytest

from app.applications.models import ALLOWED_TRANSITIONS as BACKEND_ALLOWED_TRANSITIONS
from app.applications.models import ApplicationStatus
from dashboard import api_client, constants


def test_dashboard_constants_match_backend_statuses_and_transitions() -> None:
    expected_statuses = [status.value for status in ApplicationStatus]
    assert constants.STATUS_ORDER == expected_statuses
    assert len(constants.STATUS_ORDER) == 8

    backend_transitions = {
        status.value: {target.value for target in targets}
        for status, targets in BACKEND_ALLOWED_TRANSITIONS.items()
    }
    dashboard_transitions = {
        status: set(targets) for status, targets in constants.ALLOWED_TRANSITIONS.items()
    }
    assert dashboard_transitions == backend_transitions

    status_set = set(expected_statuses)
    assert set(constants.STATUS_BADGE_COLORS.keys()) == status_set
    assert set(constants.STATUS_LABELS.keys()) == status_set
    assert constants.ACTIVE_STATUSES.issubset(status_set)
    assert constants.CLOSED_STATUSES.issubset(status_set)
    assert constants.ACTIVE_STATUSES.isdisjoint(constants.CLOSED_STATUSES)


@pytest.mark.parametrize(
    ("url", "expected"),
    [
        ("https://example.com/jobs/1", True),
        ("http://localhost:8000/health", True),
        ("https://sub.example.com/path?a=1#top", True),
        (None, False),
        ("", False),
        ("   ", False),
        ("ftp://example.com/file", False),
        ("javascript:alert(1)", False),
        ("data:text/html,<h1>hi</h1>", False),
        ("https://", False),
        ("https://user:pass@example.com/job", False),
        ("https://user@example.com/job", False),
        ("https://example.com/job with space", False),
        ("https://example.com/\nheader", False),
        ("https://example.com/\rheader", False),
        ("https://example.com/\x00null", False),
        ("not-a-url", False),
    ],
)
def test_is_safe_http_url(url: str | None, expected: bool) -> None:
    assert api_client.is_safe_http_url(url) is expected


@pytest.mark.parametrize(
    ("raw_value", "expected"),
    [
        (None, ()),
        ("", ()),
        ("0.0.0.0/0", ()),
        ("::/0", ()),
        ("0.0.0.0/0, ::/0, invalid, 172.16.0.0/12", (ipaddress.ip_network("172.16.0.0/12"),)),
        (
            ["172.16.0.0/12", " 10.0.0.0/8 ", "0.0.0.0/0", "not-a-cidr"],
            (ipaddress.ip_network("172.16.0.0/12"), ipaddress.ip_network("10.0.0.0/8")),
        ),
    ],
)
def test_parse_trusted_proxy_networks(
    raw_value: str | list[str] | None,
    expected: tuple[ipaddress.IPv4Network | ipaddress.IPv6Network, ...],
) -> None:
    assert api_client._parse_trusted_proxy_networks(raw_value) == expected


@pytest.mark.parametrize(
    ("peer_ip", "x_forwarded_for", "trusted_proxy_ips", "expected"),
    [
        (None, "203.0.113.10", "172.16.0.0/12", None),
        ("not-an-ip", "203.0.113.10", "172.16.0.0/12", None),
        ("203.0.113.5", "1.2.3.4, 203.0.113.10", "172.16.0.0/12", "203.0.113.5"),
        ("172.18.0.1", "1.2.3.4, 203.0.113.10", "", "172.18.0.1"),
        ("172.18.0.1", "1.2.3.4, 203.0.113.10", "0.0.0.0/0,::/0", "172.18.0.1"),
        ("172.18.0.1", "1.2.3.4, 203.0.113.10", "172.16.0.0/12", "203.0.113.10"),
        (
            "172.18.0.1",
            "1.2.3.4, 203.0.113.10, 10.0.0.5",
            "172.16.0.0/12,10.0.0.0/8",
            "203.0.113.10",
        ),
        ("172.18.0.1", "203.0.113.10, not-an-ip", "172.16.0.0/12", "172.18.0.1"),
        ("172.18.0.1", "10.0.0.2, 172.18.0.5", "172.16.0.0/12,10.0.0.0/8", "172.18.0.1"),
        ("172.18.0.1", "   ", "172.16.0.0/12", "172.18.0.1"),
        (" 172.18.0.1 ", None, "172.16.0.0/12", "172.18.0.1"),
    ],
)
def test_resolve_client_ip(
    peer_ip: str | None,
    x_forwarded_for: str | None,
    trusted_proxy_ips: str,
    expected: str | None,
) -> None:
    assert (
        api_client.resolve_client_ip(
            peer_ip,
            x_forwarded_for=x_forwarded_for,
            trusted_proxy_ips=trusted_proxy_ips,
        )
        == expected
    )


def test_resolve_client_ip_reads_env_when_trusted_proxy_ips_none(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("TRUSTED_PROXY_IPS", "172.16.0.0/12,10.0.0.0/8")
    assert (
        api_client.resolve_client_ip(
            "172.18.0.1",
            x_forwarded_for="1.2.3.4, 203.0.113.10, 10.0.0.5",
        )
        == "203.0.113.10"
    )

    monkeypatch.setenv("TRUSTED_PROXY_IPS", "")
    assert (
        api_client.resolve_client_ip(
            "172.18.0.1",
            x_forwarded_for="1.2.3.4, 203.0.113.10",
        )
        == "172.18.0.1"
    )

    monkeypatch.delenv("TRUSTED_PROXY_IPS", raising=False)
    assert (
        api_client.resolve_client_ip(
            "172.18.0.1",
            x_forwarded_for="203.0.113.10",
        )
        == "172.18.0.1"
    )


def test_sanitize_for_log_escapes_control_chars_and_truncates() -> None:
    raw = "ok\r\nforged\x00line\x7f" + ("x" * 50)
    sanitized = api_client._sanitize_for_log(raw, limit=20)
    assert "\r" not in sanitized
    assert "\n" not in sanitized
    assert "\x00" not in sanitized
    assert "\x7f" not in sanitized
    assert "\\x0d\\x0a" in sanitized
    assert "\\x00" in sanitized
    assert "\\x7f" in sanitized


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        (True, constants.COOKIE_MAX_AGE),
        (False, constants.COOKIE_MAX_AGE),
        (None, constants.COOKIE_MAX_AGE),
        ("invalid", constants.COOKIE_MAX_AGE),
        (float("inf"), constants.COOKIE_MAX_AGE),
        (float("-inf"), constants.COOKIE_MAX_AGE),
        (float("nan"), constants.COOKIE_MAX_AGE),
        (1, constants.MIN_COOKIE_MAX_AGE),
        (0, constants.MIN_COOKIE_MAX_AGE),
        (-500, constants.MIN_COOKIE_MAX_AGE),
        (999_999, constants.MAX_COOKIE_MAX_AGE),
        (1800, 1800),
        ("3600", 3600),
    ],
)
def test_clamp_cookie_max_age(raw: Any, expected: int) -> None:
    assert api_client.clamp_cookie_max_age(raw) == expected


def test_format_timestamp_and_status() -> None:
    assert api_client.format_timestamp(None) == "—"
    assert api_client.format_timestamp("") == "—"
    assert api_client.format_timestamp("2026-03-15T14:30:00Z") == "2026-03-15 14:30 UTC"
    assert api_client.format_timestamp("2026-03-15T17:30:00+03:00") == "2026-03-15 14:30 UTC"
    assert api_client.format_timestamp("not-a-timestamp") == "not-a-timestamp"

    assert api_client.format_status("technical") == "Technical"
    assert api_client.format_status("accepted") == "Accepted"
    assert api_client.format_status("custom") == "Custom"


def test_extract_error_detail() -> None:
    string_resp = httpx.Response(400, json={"detail": "Invalid credentials"})
    assert api_client.extract_error_detail(string_resp) == "Invalid credentials"

    list_resp = httpx.Response(
        422,
        json={
            "detail": [
                {"loc": ["body", "email"], "msg": "field required"},
                {"loc": ["query", "page"], "msg": "must be >= 1"},
                "plain error",
            ]
        },
    )
    assert (
        api_client.extract_error_detail(list_resp)
        == "email: field required; query.page: must be >= 1; plain error"
    )

    no_detail_resp = httpx.Response(502, json={"error": "bad gateway"})
    assert api_client.extract_error_detail(no_detail_resp) == "Request failed with status 502."

    html_resp = httpx.Response(
        500,
        content=b"<html><body>Internal Error</body></html>",
        headers={"content-type": "text/html"},
    )
    detail = api_client.extract_error_detail(html_resp)
    assert detail == "Request failed with status 500."
    assert "<html" not in detail.lower()


def test_get_local_today_valid_and_invalid_tz_fallback(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DEFAULT_TIMEZONE", "Europe/Istanbul")
    istanbul_today = api_client.get_local_today()
    utc_today = datetime.now(UTC).date()
    assert abs((istanbul_today - utc_today).days) <= 1

    monkeypatch.setenv("DEFAULT_TIMEZONE", "Mars/Olympus")
    assert api_client.get_local_today() == utc_today

    monkeypatch.setenv("DEFAULT_TIMEZONE", "")
    assert api_client.get_local_today() == utc_today


def _mock_httpx_client(
    monkeypatch: pytest.MonkeyPatch,
    captured: dict[str, Any],
    response: httpx.Response,
) -> None:
    class _FakeClient:
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            captured["init_kwargs"] = kwargs

        def __enter__(self) -> _FakeClient:
            return self

        def __exit__(self, *args: Any) -> None:
            return None

        def request(self, method: str, path: str, **kwargs: Any) -> httpx.Response:
            captured["method"] = method
            captured["path"] = path
            captured["headers"] = kwargs.get("headers", {})
            captured["json"] = kwargs.get("json")
            captured["params"] = kwargs.get("params")
            return response

        def get(self, path: str, **kwargs: Any) -> httpx.Response:
            captured["method"] = "GET"
            captured["path"] = path
            captured["headers"] = kwargs.get("headers", {})
            captured["params"] = kwargs.get("params")
            return response

    monkeypatch.setattr(api_client.httpx, "Client", _FakeClient)


def test_api_request_forwards_only_valid_client_ip(monkeypatch: pytest.MonkeyPatch) -> None:
    captured: dict[str, Any] = {}
    _mock_httpx_client(monkeypatch, captured, httpx.Response(200, json={"ok": True}))

    result = api_client.api_request(
        "GET",
        "/auth/me",
        token="tok-123",
        client_ip="203.0.113.42",
    )
    assert result == {"ok": True}
    assert captured["headers"]["Authorization"] == "Bearer tok-123"
    assert captured["headers"]["X-Forwarded-For"] == "203.0.113.42"

    captured_bad: dict[str, Any] = {}
    _mock_httpx_client(monkeypatch, captured_bad, httpx.Response(204))
    assert api_client.api_request("POST", "/auth/logout", client_ip="not-an-ip") is None
    assert "X-Forwarded-For" not in captured_bad["headers"]


def test_api_request_error_handling(monkeypatch: pytest.MonkeyPatch) -> None:
    captured: dict[str, Any] = {}
    _mock_httpx_client(monkeypatch, captured, httpx.Response(401, json={"detail": "Unauthorized"}))
    with pytest.raises(api_client.ApiError) as exc_info:
        api_client.api_request("GET", "/auth/me", token="expired")
    assert exc_info.value.status_code == 401

    _mock_httpx_client(
        monkeypatch,
        captured,
        httpx.Response(200, content=b"<html>oops</html>", headers={"content-type": "text/html"}),
    )
    with pytest.raises(api_client.ApiError) as non_json_exc:
        api_client.api_request("GET", "/stats/summary", token="tok")
    assert non_json_exc.value.status_code == 200

    failing_client = MagicMock()
    failing_client.__enter__.return_value = failing_client
    failing_client.__exit__.return_value = None
    failing_client.request.side_effect = httpx.ConnectError("connection refused")
    monkeypatch.setattr(api_client.httpx, "Client", lambda **_: failing_client)
    with pytest.raises(api_client.ApiError) as net_exc:
        api_client.api_request("GET", "/health")
    assert net_exc.value.status_code is None


def test_api_download_csv_behaviors(monkeypatch: pytest.MonkeyPatch) -> None:
    captured: dict[str, Any] = {}
    csv_payload = "id,company\r\n1,Acme\r\n"
    _mock_httpx_client(
        monkeypatch,
        captured,
        httpx.Response(
            200,
            content=csv_payload.encode("utf-8"),
            headers={"content-type": "text/csv; charset=utf-8"},
        ),
    )
    body = api_client.api_download_csv(
        "/applications/export",
        token="tok-abc",
        params={"status": "applied"},
        client_ip="198.51.100.7",
    )
    assert body == csv_payload
    assert captured["headers"]["Authorization"] == "Bearer tok-abc"
    assert captured["headers"]["Accept"] == "text/csv"
    assert captured["headers"]["X-Forwarded-For"] == "198.51.100.7"
    assert captured["params"] == {"status": "applied"}

    # Invalid client_ip is omitted
    captured_no_ip: dict[str, Any] = {}
    _mock_httpx_client(
        monkeypatch,
        captured_no_ip,
        httpx.Response(200, content=b"id\r\n", headers={"content-type": "text/csv"}),
    )
    api_client.api_download_csv("/applications/export", token="tok-abc", client_ip="bad-ip")
    assert "X-Forwarded-For" not in captured_no_ip["headers"]

    # Reject HTML 200 disguised as CSV export
    _mock_httpx_client(
        monkeypatch,
        captured,
        httpx.Response(
            200,
            content=b"<html><body>Login</body></html>",
            headers={"content-type": "text/html; charset=utf-8"},
        ),
    )
    with pytest.raises(api_client.ApiError) as html_exc:
        api_client.api_download_csv("/applications/export", token="tok-abc")
    assert html_exc.value.status_code == 200

    # 401 and 500 raise ApiError with status code
    for status_code in (401, 500):
        _mock_httpx_client(
            monkeypatch,
            captured,
            httpx.Response(status_code, json={"detail": f"err {status_code}"}),
        )
        with pytest.raises(api_client.ApiError) as err_exc:
            api_client.api_download_csv("/applications/export", token="tok-abc")
        assert err_exc.value.status_code == status_code
