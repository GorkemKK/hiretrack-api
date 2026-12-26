from __future__ import annotations

import html
import json
import logging
import math
import os
import textwrap
from datetime import UTC, date, datetime
from typing import Any
from urllib.parse import urlsplit

import httpx
import pandas as pd
import streamlit as st

logger = logging.getLogger("job_tracker.dashboard")

API_BASE_URL = os.getenv("API_BASE_URL", "http://localhost:8000").rstrip("/")
REQUEST_TIMEOUT = 10.0
COOKIE_NAME = "jt_access_token"
COOKIE_MAX_AGE = 3600
MIN_COOKIE_MAX_AGE = 60
MAX_COOKIE_MAX_AGE = 86400
COOKIE_IFRAME_TITLE = "jt-cookie-sync"

STATUS_ORDER: list[str] = [
    "applied",
    "interview",
    "technical",
    "offer",
    "rejected",
    "ghosted",
]

STATUS_LABELS: dict[str, str] = {
    "applied": "Applied",
    "interview": "Interview",
    "technical": "Technical",
    "offer": "Offer",
    "rejected": "Rejected",
    "ghosted": "Ghosted",
}

STATUS_BADGE_COLORS: dict[str, str] = {
    "applied": "#FFDE4A",
    "interview": "#CBE7FF",
    "technical": "#E2D4FF",
    "offer": "#C7F9CC",
    "rejected": "#FFD6D6",
    "ghosted": "#EAEAEA",
}

ALLOWED_TRANSITIONS: dict[str, list[str]] = {
    "applied": ["interview", "technical", "offer", "rejected", "ghosted"],
    "interview": ["technical", "offer", "rejected", "ghosted"],
    "technical": ["interview", "offer", "rejected", "ghosted"],
    "offer": ["rejected"],
    "rejected": [],
    "ghosted": [],
}

ACTIVE_STATUSES = {"applied", "interview", "technical"}
CLOSED_STATUSES = {"rejected", "ghosted"}


class ApiError(Exception):
    """Error raised when communicating with the Job Tracker API."""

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
) -> Any:
    """Perform an HTTP request against the FastAPI backend."""
    headers: dict[str, str] = {}
    if token:
        headers["Authorization"] = f"Bearer {token}"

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


def _clamp_cookie_max_age(value: Any) -> int:
    """Clamp cookie max-age to a safe [60, 86400] second window."""
    if isinstance(value, bool):
        return COOKIE_MAX_AGE
    try:
        parsed = int(value)
    except (TypeError, ValueError, OverflowError):
        parsed = COOKIE_MAX_AGE
    return max(MIN_COOKIE_MAX_AGE, min(MAX_COOKIE_MAX_AGE, parsed))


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


def render_status_badge(status: str) -> str:
    """Return an HTML TextHyper status highlight pill."""
    bg = STATUS_BADGE_COLORS.get(status, "#EAEAEA")
    label = html.escape(format_status(status), quote=True)
    return f'<span class="th-badge" style="background-color: {bg};">{label}</span>'


def render_inline_alert(level: str, message: str) -> None:
    """Render an escaped inline alert banner without Markdown interpolation."""
    variant = level if level in {"success", "warning", "error", "info"} else "info"
    safe_message = html.escape(str(message), quote=True)
    st.html(f'<div class="th-alert-inline th-alert-{variant}">{safe_message}</div>')


def render_hero_banner(
    kicker: str,
    title: str,
    subtitle: str,
    right_tag: str | None = None,
) -> None:
    """Render the signature TextHyper editorial hero banner."""
    tag_html = f'<div class="th-hero-tag">{html.escape(right_tag)}</div>' if right_tag else ""
    banner_html = (
        '<div class="th-hero">'
        "<div>"
        f'<div class="th-kicker">{html.escape(kicker)}</div>'
        f'<div class="th-hero-title">{html.escape(title)}</div>'
        f'<p class="th-hero-sub">{html.escape(subtitle)}</p>'
        "</div>"
        f"{tag_html}"
        "</div>"
    )
    st.html(banner_html)


def inject_texthyper_theme() -> None:
    """Inject TextHyper editorial design tokens, fonts, and component styling."""
    st.html(
        textwrap.dedent(
            """
            <style>
            @import url('https://fonts.googleapis.com/css2?family=Instrument+Serif:ital@0;1&family=Geist:wght@400;500;600;700&display=swap');
            :root {
                --th-yellow: #FFDE4A;
                --th-ink: #111111;
                --th-muted: #4A4A4A;
                --th-paper: #FFFDF4;
                --th-white: #FFFFFF;
                --th-serif: 'Instrument Serif', Georgia, serif;
                --th-sans: 'Geist', 'Inter', -apple-system, BlinkMacSystemFont, sans-serif;
            }
            /* App canvas & typography (keep Material icon spans untouched) */
            html, body, .stApp,
            [data-testid="stAppViewContainer"] {
                background-color: var(--th-paper);
                color: var(--th-ink);
                font-family: var(--th-sans);
            }
            p, label, input, textarea, li, td, th,
            [data-testid="stMarkdownContainer"] p,
            [data-testid="stCaptionContainer"] {
                font-family: var(--th-sans);
                color: var(--th-ink);
            }
            [data-testid="stCaptionContainer"] p,
            .stCaption {
                color: var(--th-muted);
            }
            [data-testid="stIconMaterial"],
            .material-symbols-rounded,
            .material-icons {
                font-family: 'Material Symbols Rounded', 'Material Icons' !important;
            }
            /* Hide overlapping form submission hints on inputs */
            [data-testid="InputInstructions"] {
                display: none !important;
            }
            /* Clean top header matching editorial paper */
            [data-testid="stHeader"] {
                background-color: var(--th-paper);
                border-bottom: 1.5px solid rgba(17, 17, 17, 0.12);
            }
            [data-testid="stToolbar"] button,
            [data-testid="collapsedControl"] button {
                color: var(--th-ink);
            }
            .block-container {
                padding-top: 2.25rem;
                padding-bottom: 3rem;
                max-width: 1280px;
            }
            /* Editorial serif headings */
            h1, h2, h3, .th-hero-title {
                font-family: var(--th-serif) !important;
                font-weight: 400 !important;
                letter-spacing: -0.02em;
                color: var(--th-ink) !important;
                line-height: 1.08;
            }
            h2 {
                font-size: 1.85rem !important;
                margin-bottom: 0.45rem !important;
            }
            h3 {
                font-size: 1.45rem !important;
                margin-bottom: 0.35rem !important;
            }
            h4 {
                font-family: var(--th-sans) !important;
                font-weight: 700 !important;
                font-size: 0.85rem !important;
                letter-spacing: 0.06em;
                text-transform: uppercase;
                color: var(--th-ink) !important;
                margin-bottom: 0.5rem !important;
            }
            /* Highlighter-yellow sidebar */
            [data-testid="stSidebar"],
            [data-testid="stSidebar"] > div:first-child {
                background-color: var(--th-yellow);
                color: var(--th-ink);
            }
            [data-testid="stSidebar"] {
                border-right: 2px solid var(--th-ink);
            }
            [data-testid="stSidebar"] h1 {
                font-size: 2.25rem !important;
                margin-bottom: 0.15rem !important;
            }
            [data-testid="stSidebar"] code {
                background-color: #FFFFFF !important;
                color: #111111 !important;
                border: 1.5px solid #111111 !important;
                border-radius: 6px;
                padding: 0.1rem 0.35rem;
                font-size: 0.78rem;
            }
            [data-testid="stSidebar"] hr {
                border-color: var(--th-ink) !important;
                border-top-width: 1.5px !important;
                opacity: 0.35;
            }
            [data-testid="stSidebar"] [data-testid="stForm"] {
                background-color: var(--th-white);
                border: 2px solid var(--th-ink);
                box-shadow: 3px 3px 0 var(--th-ink);
                border-radius: 10px;
                padding: 1rem;
            }
            /* Signature TextHyper hero & badges */
            .th-hero {
                background-color: var(--th-yellow);
                border: 2px solid var(--th-ink);
                box-shadow: 4px 4px 0 var(--th-ink);
                border-radius: 12px;
                padding: 1.5rem 1.75rem;
                margin-bottom: 1.4rem;
                display: flex;
                justify-content: space-between;
                align-items: flex-end;
                gap: 1rem;
                flex-wrap: wrap;
            }
            .th-kicker {
                display: inline-block;
                background-color: var(--th-ink);
                color: var(--th-yellow);
                font-family: var(--th-sans);
                font-size: 0.72rem;
                font-weight: 600;
                letter-spacing: 0.08em;
                text-transform: uppercase;
                padding: 0.22rem 0.65rem;
                border-radius: 999px;
                margin-bottom: 0.6rem;
            }
            .th-hero-title {
                font-size: clamp(2.1rem, 4.2vw, 3.1rem);
                line-height: 1.02;
                margin: 0 0 0.4rem 0;
            }
            .th-hero-sub {
                font-family: var(--th-sans);
                font-size: 0.96rem;
                color: #242424;
                margin: 0;
                max-width: 68ch;
                line-height: 1.48;
            }
            .th-hero-tag {
                background-color: var(--th-white);
                color: var(--th-ink);
                border: 2px solid var(--th-ink);
                box-shadow: 2px 2px 0 var(--th-ink);
                border-radius: 999px;
                padding: 0.32rem 0.85rem;
                font-family: var(--th-sans);
                font-size: 0.78rem;
                font-weight: 600;
                white-space: nowrap;
            }
            .th-badge {
                display: inline-block;
                border: 1.5px solid var(--th-ink);
                border-radius: 999px;
                padding: 0.14rem 0.62rem;
                font-family: var(--th-sans);
                font-size: 0.74rem;
                font-weight: 600;
                letter-spacing: 0.02em;
                color: var(--th-ink);
                line-height: 1.3;
                white-space: nowrap;
            }
            .th-sidebar-user {
                background-color: var(--th-white);
                border: 2px solid var(--th-ink);
                box-shadow: 3px 3px 0 var(--th-ink);
                border-radius: 10px;
                padding: 0.75rem 0.9rem;
                margin-bottom: 0.85rem;
                word-break: break-word;
            }
            .th-sidebar-user-label {
                font-family: var(--th-sans);
                font-size: 0.7rem;
                font-weight: 700;
                text-transform: uppercase;
                letter-spacing: 0.07em;
                color: var(--th-muted);
                margin-bottom: 0.2rem;
            }
            .th-sidebar-user-email {
                font-family: var(--th-sans);
                font-size: 0.92rem;
                font-weight: 600;
                color: var(--th-ink);
            }
            .th-event-card {
                background-color: var(--th-white);
                border: 1.5px solid var(--th-ink);
                box-shadow: 2px 2px 0 var(--th-ink);
                border-radius: 8px;
                padding: 0.6rem 0.8rem;
                margin-bottom: 0.55rem;
            }
            .th-event-header {
                display: flex;
                align-items: center;
                justify-content: space-between;
                gap: 0.5rem;
                flex-wrap: wrap;
            }
            .th-event-time {
                font-family: var(--th-sans);
                font-size: 0.76rem;
                font-weight: 500;
                color: var(--th-muted);
                font-variant-numeric: tabular-nums;
            }
            .th-event-note {
                font-family: var(--th-sans);
                font-size: 0.88rem;
                color: #242424;
                margin-top: 0.35rem;
                line-height: 1.4;
            }
            .th-page-pill {
                text-align: center;
                background-color: var(--th-white);
                border: 1.5px solid var(--th-ink);
                border-radius: 8px;
                padding: 0.42rem 0.5rem;
                font-family: var(--th-sans);
                font-size: 0.84rem;
                font-weight: 600;
                color: var(--th-ink);
            }
            .th-meta-grid {
                display: grid;
                grid-template-columns: repeat(auto-fit, minmax(220px, 1fr));
                gap: 0.65rem 1.25rem;
                margin-bottom: 0.75rem;
                font-family: var(--th-sans);
                font-size: 0.9rem;
                color: var(--th-ink);
            }
            .th-meta-item {
                line-height: 1.5;
                word-break: break-word;
            }
            .th-note-box {
                background-color: var(--th-paper);
                border: 1.5px solid var(--th-ink);
                border-radius: 8px;
                padding: 0.65rem 0.85rem;
                margin: 0.35rem 0 0.75rem 0;
                font-family: var(--th-sans);
                font-size: 0.9rem;
                color: var(--th-ink);
                line-height: 1.45;
                white-space: pre-wrap;
                word-break: break-word;
            }
            .th-alert-inline {
                border: 1.5px solid var(--th-ink);
                border-radius: 8px;
                box-shadow: 2px 2px 0 var(--th-ink);
                padding: 0.7rem 0.95rem;
                margin-bottom: 0.85rem;
                font-family: var(--th-sans);
                font-size: 0.92rem;
                color: var(--th-ink);
                line-height: 1.4;
                word-break: break-word;
            }
            .th-alert-success {
                background-color: #DDFCE0;
            }
            .th-alert-warning {
                background-color: #FFF3BF;
            }
            .th-alert-error {
                background-color: #FFE0E0;
            }
            .th-alert-info {
                background-color: #E3F2FF;
            }
            /* KPI metric cards */
            [data-testid="stMetric"] {
                background-color: var(--th-white);
                border: 2px solid var(--th-ink);
                box-shadow: 3px 3px 0 var(--th-ink);
                border-radius: 10px;
                padding: 0.9rem 1.05rem;
            }
            [data-testid="stMetricLabel"] p {
                font-family: var(--th-sans) !important;
                font-size: 0.76rem !important;
                font-weight: 600 !important;
                text-transform: uppercase;
                letter-spacing: 0.05em;
                color: var(--th-muted) !important;
            }
            [data-testid="stMetricValue"] div {
                font-family: var(--th-serif) !important;
                font-size: 2.4rem !important;
                font-weight: 400 !important;
                color: var(--th-ink) !important;
                line-height: 1.05;
            }
            /* Chart cards */
            [data-testid="stVegaLiteChart"] {
                box-sizing: border-box;
                width: 100%;
                overflow: hidden;
                background-color: var(--th-white);
                border: 2px solid var(--th-ink);
                box-shadow: 3px 3px 0 var(--th-ink);
                border-radius: 10px;
                padding: 0.85rem 0.9rem 0.45rem 0.9rem;
            }
            /* Hide cookie-sync iframe visually while keeping script execution active */
            [data-testid="stElementContainer"]:has(iframe[title="jt-cookie-sync"]),
            .stElementContainer:has(iframe[title="jt-cookie-sync"]) {
                height: 0 !important;
                min-height: 0 !important;
                margin: 0 !important;
                padding: 0 !important;
                overflow: hidden !important;
                position: absolute !important;
                pointer-events: none !important;
            }
            iframe[title="jt-cookie-sync"] {
                position: absolute !important;
                width: 0 !important;
                height: 0 !important;
                border: 0 !important;
                overflow: hidden !important;
                opacity: 0 !important;
                pointer-events: none !important;
            }
            /* Forms & Expanders */
            [data-testid="stForm"] {
                background-color: var(--th-white);
                border: 2px solid var(--th-ink);
                box-shadow: 3px 3px 0 var(--th-ink);
                border-radius: 10px;
                padding: 1.15rem;
            }
            [data-testid="stExpander"] {
                background-color: var(--th-white);
                border: 2px solid var(--th-ink);
                box-shadow: 3px 3px 0 var(--th-ink);
                border-radius: 10px;
                overflow: hidden;
            }
            [data-testid="stExpander"] details summary {
                background-color: var(--th-white);
                color: var(--th-ink);
                font-weight: 600;
                border-bottom: 1.5px solid rgba(17, 17, 17, 0.14);
            }
            [data-testid="stExpander"] details summary p {
                font-family: var(--th-sans);
                font-weight: 600;
                color: var(--th-ink);
            }
            /* Full-width TextHyper editorial HTML table */
            .th-table-wrap {
                width: 100%;
                overflow-x: auto;
                border: 2px solid var(--th-ink);
                box-shadow: 3px 3px 0 var(--th-ink);
                border-radius: 10px;
                background-color: var(--th-white);
                margin: 0.45rem 0 0.9rem 0;
            }
            .th-table {
                width: 100%;
                border-collapse: collapse;
                font-family: var(--th-sans);
                font-size: 0.9rem;
            }
            .th-table thead th {
                background-color: #FFF4B8;
                color: var(--th-ink);
                text-align: left;
                font-size: 0.74rem;
                font-weight: 700;
                text-transform: uppercase;
                letter-spacing: 0.06em;
                padding: 0.72rem 0.95rem;
                border-bottom: 2px solid var(--th-ink);
                white-space: nowrap;
            }
            .th-table tbody td {
                padding: 0.72rem 0.95rem;
                border-bottom: 1.5px solid rgba(17, 17, 17, 0.12);
                color: var(--th-ink);
                vertical-align: middle;
            }
            .th-table tbody tr:last-child td {
                border-bottom: none;
            }
            .th-table tbody tr:hover td {
                background-color: var(--th-paper);
            }
            .th-link {
                color: var(--th-ink);
                font-weight: 600;
                text-decoration: underline;
                text-underline-offset: 2px;
                text-decoration-thickness: 1.5px;
                white-space: nowrap;
            }
            .th-link:hover {
                background-color: var(--th-yellow);
                text-decoration-color: var(--th-ink);
            }
            /* Inputs, selects, textareas (Streamlit >=1.40 BaseWeb & 1.69+ React Aria) */
            [data-baseweb="input"] > div,
            [data-baseweb="textarea"],
            [data-baseweb="select"] > div,
            [data-testid="stTextInputRootElement"],
            [data-testid="stTextAreaRootElement"],
            [data-testid="stSelectbox"] div:has(> input[role="combobox"]) {
                background-color: #FFFFFF !important;
                border: 1.5px solid var(--th-ink) !important;
                border-radius: 8px !important;
                color: #111111 !important;
            }
            [data-baseweb="input"] > div:focus-within,
            [data-baseweb="textarea"]:focus-within,
            [data-baseweb="select"] > div:focus-within,
            [data-testid="stTextInputRootElement"]:focus-within,
            [data-testid="stTextAreaRootElement"]:focus-within,
            [data-testid="stSelectbox"] div:has(> input[role="combobox"]):focus-within {
                border-color: var(--th-ink) !important;
                box-shadow: 2px 2px 0 var(--th-ink) !important;
            }
            input,
            textarea,
            [data-baseweb="input"] input,
            [data-baseweb="textarea"] textarea,
            [data-testid="stTextInputRootElement"] input,
            [data-testid="stTextAreaRootElement"] textarea {
                color: #111111 !important;
                background-color: #FFFFFF !important;
                font-family: var(--th-sans);
            }
            [data-baseweb="input"] button,
            [data-testid="stTextInputRootElement"] button {
                background-color: #FFFFFF !important;
                color: #111111 !important;
                border: none !important;
                box-shadow: none !important;
            }
            input::placeholder,
            textarea::placeholder,
            [data-baseweb="input"] input::placeholder,
            [data-baseweb="textarea"] textarea::placeholder {
                color: #6B6B6B !important;
            }
            /* Buttons */
            button[data-testid="stBaseButton-primary"],
            button[data-testid="stBaseButton-primaryFormSubmit"],
            button[kind="primary"] {
                background-color: var(--th-ink) !important;
                color: var(--th-white) !important;
                border: 2px solid var(--th-ink) !important;
                border-radius: 8px !important;
                box-shadow: 2px 2px 0 var(--th-ink);
                font-weight: 600;
                transition: transform 0.1s ease, box-shadow 0.1s ease, background-color 0.1s ease;
            }
            button[data-testid="stBaseButton-primary"] p,
            button[data-testid="stBaseButton-primaryFormSubmit"] p,
            button[kind="primary"] p {
                color: inherit !important;
                font-weight: 600;
            }
            button[data-testid="stBaseButton-primary"]:hover:not(:disabled),
            button[data-testid="stBaseButton-primaryFormSubmit"]:hover:not(:disabled),
            button[kind="primary"]:hover:not(:disabled) {
                background-color: var(--th-yellow) !important;
                color: var(--th-ink) !important;
                transform: translate(-1px, -1px);
                box-shadow: 3px 3px 0 var(--th-ink);
            }
            button[data-testid="stBaseButton-secondary"],
            button[data-testid="stBaseButton-secondaryFormSubmit"],
            button[kind="secondary"] {
                background-color: var(--th-white) !important;
                color: var(--th-ink) !important;
                border: 2px solid var(--th-ink) !important;
                border-radius: 8px !important;
                box-shadow: 2px 2px 0 var(--th-ink);
                font-weight: 600;
                transition: transform 0.1s ease, box-shadow 0.1s ease, background-color 0.1s ease;
            }
            button[data-testid="stBaseButton-secondary"] p,
            button[data-testid="stBaseButton-secondaryFormSubmit"] p,
            button[kind="secondary"] p {
                color: inherit !important;
                font-weight: 600;
            }
            button[data-testid="stBaseButton-secondary"]:hover:not(:disabled),
            button[data-testid="stBaseButton-secondaryFormSubmit"]:hover:not(:disabled),
            button[kind="secondary"]:hover:not(:disabled) {
                background-color: var(--th-yellow) !important;
                color: var(--th-ink) !important;
                transform: translate(-1px, -1px);
                box-shadow: 3px 3px 0 var(--th-ink);
            }
            button:disabled {
                opacity: 0.45 !important;
                box-shadow: none !important;
            }
            /* Tabs (BaseWeb & Streamlit 1.69+) */
            [data-baseweb="tab-list"],
            [data-testid="stTabs"] [role="tablist"] {
                border-bottom: 2px solid var(--th-ink);
                gap: 0.35rem;
                margin-bottom: 0.75rem;
            }
            [data-baseweb="tab"],
            [data-testid="stTab"] {
                background-color: var(--th-white) !important;
                color: var(--th-muted) !important;
                border: 1.5px solid var(--th-ink) !important;
                border-bottom: none !important;
                border-radius: 8px 8px 0 0 !important;
                padding: 0.45rem 1rem !important;
                font-family: var(--th-sans);
                font-weight: 600;
            }
            [data-baseweb="tab"] p,
            [data-testid="stTab"] p {
                color: inherit !important;
                font-weight: 600;
            }
            [data-baseweb="tab"][aria-selected="true"],
            [data-testid="stTab"][aria-selected="true"] {
                background-color: var(--th-ink) !important;
                color: var(--th-yellow) !important;
            }
            [data-baseweb="tab-highlight"],
            [data-baseweb="tab-border"] {
                display: none !important;
            }
            /* Alerts & Dividers */
            [data-testid="stAlert"] {
                border: 1.5px solid var(--th-ink) !important;
                border-radius: 8px !important;
                box-shadow: 2px 2px 0 var(--th-ink);
                color: var(--th-ink) !important;
            }
            hr {
                border-top: 1.5px solid rgba(17, 17, 17, 0.22) !important;
            }
            </style>
            """
        ).strip()
    )


def init_session_state() -> None:
    """Initialize required Streamlit session state keys."""
    defaults: dict[str, Any] = {
        "token": None,
        "user_email": None,
        "page": 1,
        "last_filters": None,
        "flash_message": None,
        "confirm_delete_id": None,
        "selected_app_id": None,
        "create_form_version": 0,
        "pending_cookie_op": None,
        "cookie_max_age": COOKIE_MAX_AGE,
        "logged_out": False,
    }
    for key, value in defaults.items():
        if key not in st.session_state:
            st.session_state[key] = value


def _build_cookie_script(
    action: str,
    token: str | None,
    max_age: int = COOKIE_MAX_AGE,
) -> str:
    """Build a minimal same-origin iframe script that sets or clears the auth cookie."""
    name_js = json.dumps(COOKIE_NAME)
    safe_max_age = _clamp_cookie_max_age(max_age)
    if action == "set" and token:
        token_js = json.dumps(token).replace("</", "<\\/")
        assignment = (
            f"{name_js} + '=' + encodeURIComponent({token_js})"
            f" + '; Path=/; Max-Age={safe_max_age}; SameSite=Lax'"
        )
    else:
        assignment = f"{name_js} + '=; Path=/; Max-Age=0; SameSite=Lax'"
    return (
        "<script>"
        "(function(){"
        "try{"
        "var secure = window.location.protocol === 'https:' ? '; Secure' : '';"
        f"window.parent.document.cookie = {assignment} + secure;"
        "}catch(_err){}"
        "})();"
        "</script>"
    )


def flush_pending_cookie_op() -> None:
    """Emit a hidden same-origin iframe on the post-rerun render to sync the auth cookie."""
    op = st.session_state.get("pending_cookie_op")
    if not op:
        return
    action, token = op
    if (action == "set" and token) or action == "clear":
        # Use st.iframe (same-origin srcdoc with allow-same-origin allow-scripts)
        # instead of deprecated st.components.v1.html.
        st.iframe(
            _build_cookie_script(
                action,
                token,
                max_age=st.session_state.get("cookie_max_age", COOKIE_MAX_AGE),
            ),
            width=1,
            height=1,
            tab_index=-1,
            alt=COOKIE_IFRAME_TITLE,
        )
    st.session_state["pending_cookie_op"] = None


def restore_session_from_cookie() -> None:
    """Restore an authenticated session from the browser cookie on fresh loads."""
    if st.session_state.get("token") is not None:
        return
    if st.session_state.get("pending_cookie_op") is not None:
        return

    try:
        cookie_token = st.context.cookies.get(COOKIE_NAME)
    except (AttributeError, KeyError, RuntimeError):
        cookie_token = None

    if not cookie_token:
        return

    if st.session_state.get("logged_out"):
        st.session_state["pending_cookie_op"] = ("clear", None)
        flush_pending_cookie_op()
        return

    try:
        me = api_request("GET", "/auth/me", token=cookie_token)
    except ApiError as exc:
        if exc.status_code == 401:
            st.session_state["pending_cookie_op"] = ("clear", None)
            flush_pending_cookie_op()
        return

    st.session_state["token"] = cookie_token
    st.session_state["user_email"] = me.get("email")


def set_flash(level: str, message: str) -> None:
    """Store a one-shot feedback message to show after rerun."""
    st.session_state["flash_message"] = (level, message)


def show_flash() -> None:
    """Render and clear any pending flash message."""
    flash = st.session_state.get("flash_message")
    if not flash:
        return
    st.session_state["flash_message"] = None
    level, message = flash
    render_inline_alert(level, message)


def clear_auth(message: tuple[str, str] | None = None) -> None:
    """Clear authentication and user-specific UI state."""
    st.session_state["token"] = None
    st.session_state["user_email"] = None
    st.session_state["page"] = 1
    st.session_state["last_filters"] = None
    st.session_state["confirm_delete_id"] = None
    st.session_state["selected_app_id"] = None
    st.session_state.pop("filter_date_from", None)
    st.session_state.pop("filter_date_to", None)
    st.session_state["cookie_max_age"] = COOKIE_MAX_AGE
    st.session_state["logged_out"] = True
    st.session_state["pending_cookie_op"] = ("clear", None)
    if message:
        set_flash(*message)


def handle_api_error(exc: ApiError) -> None:
    """Display an API error and clear the session if authentication failed."""
    if exc.status_code == 401 and st.session_state.get("token"):
        clear_auth(("warning", "Your session expired or is invalid. Please log in again."))
        st.rerun()
    render_inline_alert("error", exc.message)


def check_api_health() -> bool:
    """Check whether the backend /health endpoint responds."""
    try:
        api_request("GET", "/health")
        return True
    except ApiError:
        return False


def complete_login(email: str, password: str) -> None:
    """Authenticate a user and store session token and email."""
    token_data = api_request(
        "POST",
        "/auth/login",
        json={"email": email.strip(), "password": password},
    )
    access_token = token_data["access_token"]
    cookie_max_age = _clamp_cookie_max_age(token_data.get("expires_in") or COOKIE_MAX_AGE)
    user_email = email.strip().lower()
    try:
        me = api_request("GET", "/auth/me", token=access_token)
        user_email = me.get("email", user_email)
    except ApiError as exc:
        if exc.status_code in (401, 403):
            raise
        logger.warning("Failed to fetch /auth/me after login (status=%s)", exc.status_code)

    st.session_state["token"] = access_token
    st.session_state["user_email"] = user_email
    st.session_state["page"] = 1
    st.session_state["last_filters"] = None
    st.session_state["confirm_delete_id"] = None
    st.session_state["selected_app_id"] = None
    st.session_state.pop("filter_date_from", None)
    st.session_state.pop("filter_date_to", None)
    st.session_state["cookie_max_age"] = cookie_max_age
    st.session_state["logged_out"] = False
    st.session_state["pending_cookie_op"] = ("set", access_token)


def render_auth_sidebar() -> None:
    """Render authentication controls in the sidebar."""
    with st.sidebar:
        st.title("Job Tracker")
        st.caption("Pipeline Workspace")
        st.divider()

        token: str | None = st.session_state.get("token")
        if token:
            user_email = html.escape(
                str(st.session_state.get("user_email") or "Authenticated user")
            )
            st.html(
                '<div class="th-sidebar-user">'
                '<div class="th-sidebar-user-label">Signed in as</div>'
                f'<div class="th-sidebar-user-email">{user_email}</div>'
                "</div>"
            )
            if st.button("Logout", use_container_width=True, type="secondary"):
                flash: tuple[str, str] = ("info", "You have been logged out.")
                try:
                    api_request("POST", "/auth/logout", token=token)
                except ApiError as exc:
                    logger.warning("Best-effort logout call failed (status=%s)", exc.status_code)
                    flash = (
                        "warning",
                        "Signed out locally, but server session revocation could not be confirmed.",
                    )
                clear_auth(flash)
                st.rerun()
            return

        login_tab, register_tab = st.tabs(["Login", "Register"])

        with login_tab:
            with st.form("login_form"):
                email = st.text_input("Email", placeholder="you@example.com")
                password = st.text_input("Password", type="password")
                submitted = st.form_submit_button("Login", use_container_width=True, type="primary")
            if submitted:
                if not email.strip() or not password:
                    st.error("Please enter both email and password.")
                else:
                    try:
                        complete_login(email, password)
                        set_flash("success", "Welcome back!")
                        st.rerun()
                    except ApiError as exc:
                        render_inline_alert("error", exc.message)

        with register_tab:
            with st.form("register_form"):
                reg_email = st.text_input("Email", key="reg_email", placeholder="you@example.com")
                reg_password = st.text_input(
                    "Password",
                    type="password",
                    key="reg_password",
                    help="Minimum 8 characters.",
                )
                reg_confirm = st.text_input(
                    "Confirm password",
                    type="password",
                    key="reg_confirm",
                )
                reg_submitted = st.form_submit_button(
                    "Create account",
                    use_container_width=True,
                    type="primary",
                )
            if reg_submitted:
                if not reg_email.strip() or not reg_password:
                    st.error("Please enter an email and password.")
                elif len(reg_password) < 8:
                    st.error("Password must be at least 8 characters long.")
                elif reg_password != reg_confirm:
                    st.error("Passwords do not match.")
                else:
                    try:
                        api_request(
                            "POST",
                            "/auth/register",
                            json={"email": reg_email.strip(), "password": reg_password},
                        )
                    except ApiError as exc:
                        render_inline_alert("error", exc.message)
                    else:
                        try:
                            complete_login(reg_email, reg_password)
                            set_flash("success", "Account created and signed in.")
                            st.rerun()
                        except ApiError:
                            st.success("Account created! Please switch to the Login tab.")


def render_welcome_view() -> None:
    """Render the unauthenticated landing screen."""
    api_ok = check_api_health()
    render_hero_banner(
        kicker="Job Tracker · Editorial Desk",
        title="Job Application Tracker",
        subtitle=(
            "Track your job applications, manage interview stages, inspect timeline events, "
            "and monitor your pipeline statistics in one place."
        ),
        right_tag="API Online" if api_ok else "API Offline",
    )

    if api_ok:
        st.success("API Online")
    else:
        st.warning("API Offline — unable to reach the backend API. Please try again later.")

    st.info("Use the **Login** or **Register** tab in the left sidebar to get started.")


def render_summary_and_charts(token: str) -> None:
    """Fetch and display KPI metrics and pipeline charts."""
    try:
        stats = api_request("GET", "/stats/summary", token=token)
    except ApiError as exc:
        handle_api_error(exc)
        return

    total = int(stats.get("total", 0))
    by_status_raw: dict[str, int] = stats.get("by_status", {}) or {}
    by_status = {status: int(by_status_raw.get(status, 0)) for status in STATUS_ORDER}

    active = sum(by_status[s] for s in ACTIVE_STATUSES)
    offers = by_status["offer"]
    closed = sum(by_status[s] for s in CLOSED_STATUSES)

    col1, col2, col3, col4 = st.columns(4)
    col1.metric("Total Applications", total)
    col2.metric("Active Pipeline", active, help="Applied + Interview + Technical")
    col3.metric("Offers", offers)
    col4.metric("Rejected / Ghosted", closed)

    chart_left, chart_right = st.columns(2)

    with chart_left:
        st.subheader("Applications by Status")
        status_df = pd.DataFrame(
            {
                "Status": [format_status(s) for s in STATUS_ORDER],
                "Applications": [by_status[s] for s in STATUS_ORDER],
            }
        ).set_index("Status")
        st.bar_chart(status_df, height=260, color="#111111")

    with chart_right:
        st.subheader("Last 7 Days")
        last_7 = stats.get("last_7_days", []) or []
        if last_7 and any(int(entry.get("count", 0)) > 0 for entry in last_7):
            daily_df = pd.DataFrame(
                {
                    "Date": [entry["date"] for entry in last_7],
                    "Applications": [int(entry["count"]) for entry in last_7],
                }
            ).set_index("Date")
            st.bar_chart(daily_df, height=260, color="#111111")
        else:
            st.info("No applications recorded in the last 7 days.")


def render_application_inspector(
    token: str,
    item: dict[str, Any],
    *,
    is_last_on_page: bool = False,
    page: int = 1,
) -> None:
    """Render details, timeline events, status update, and delete controls for one application."""
    app_id = str(item["id"])
    current_status = str(item["status"])

    with st.expander("Details & actions", expanded=True):
        company_safe = html.escape(str(item.get("company") or ""), quote=True)
        role_safe = html.escape(str(item.get("role") or ""), quote=True)
        applied_safe = html.escape(str(item.get("applied_at") or "—"), quote=True)
        salary_safe = html.escape(str(item.get("salary_range") or "—"), quote=True)
        created_safe = html.escape(format_timestamp(item.get("created_at")), quote=True)
        updated_safe = html.escape(format_timestamp(item.get("updated_at")), quote=True)
        raw_url = str(item.get("url") or "").strip()
        if raw_url and is_safe_http_url(raw_url):
            safe_url = html.escape(raw_url, quote=True)
            url_html = (
                f'<a class="th-link" href="{safe_url}" '
                'target="_blank" rel="noopener noreferrer">Open posting ↗</a>'
            )
        else:
            url_html = "—"

        note_value = item.get("note")
        note_html = (
            f'<div class="th-note-box"><strong>Note:</strong> '
            f"{html.escape(str(note_value), quote=True)}</div>"
            if note_value
            else ""
        )
        st.html(
            '<div class="th-event-header" style="margin-bottom: 0.65rem;">'
            f'<strong style="word-break: break-word;">{company_safe} — {role_safe}</strong>'
            f"{render_status_badge(current_status)}"
            "</div>"
            '<div class="th-meta-grid">'
            f'<div class="th-meta-item"><strong>Applied:</strong> {applied_safe}</div>'
            f'<div class="th-meta-item"><strong>Salary range:</strong> {salary_safe}</div>'
            f'<div class="th-meta-item"><strong>URL:</strong> {url_html}</div>'
            f'<div class="th-meta-item"><strong>Created:</strong> {created_safe}</div>'
            f'<div class="th-meta-item"><strong>Updated:</strong> {updated_safe}</div>'
            "</div>"
            f"{note_html}"
        )

        st.divider()
        left_col, right_col = st.columns([3, 2])

        with left_col:
            st.markdown("#### Timeline Events")
            try:
                events = api_request("GET", f"/applications/{app_id}/events", token=token) or []
            except ApiError as exc:
                handle_api_error(exc)
            else:
                if not events:
                    st.caption("No events recorded yet.")
                else:
                    for event in events:
                        ev_raw_type = str(event.get("type", ""))
                        ev_time = html.escape(format_timestamp(event.get("created_at")))
                        ev_note = event.get("note")
                        note_html = (
                            f'<div class="th-event-note">{html.escape(str(ev_note))}</div>'
                            if ev_note
                            else ""
                        )
                        st.html(
                            '<div class="th-event-card">'
                            '<div class="th-event-header">'
                            f"{render_status_badge(ev_raw_type)}"
                            f'<span class="th-event-time">{ev_time}</span>'
                            "</div>"
                            f"{note_html}"
                            "</div>"
                        )

        with right_col:
            st.markdown("#### Update Status")
            allowed_next = ALLOWED_TRANSITIONS.get(current_status, [])
            if not allowed_next:
                st.caption(
                    f"`{format_status(current_status)}` is a terminal status; "
                    "no further transitions are allowed."
                )
            else:
                with st.form(f"status_form_{app_id}"):
                    next_status = st.selectbox(
                        "New status",
                        options=allowed_next,
                        format_func=format_status,
                    )
                    status_note = st.text_area(
                        "Event note (optional)",
                        max_chars=5000,
                        placeholder="Add interview feedback or transition context...",
                        height=80,
                    )
                    update_clicked = st.form_submit_button(
                        "Update status",
                        use_container_width=True,
                        type="primary",
                    )
                if update_clicked:
                    payload: dict[str, Any] = {"status": next_status}
                    if status_note.strip():
                        payload["note"] = status_note.strip()
                    try:
                        api_request(
                            "PATCH",
                            f"/applications/{app_id}/status",
                            token=token,
                            json=payload,
                        )
                    except ApiError as exc:
                        handle_api_error(exc)
                    else:
                        set_flash(
                            "success",
                            f"Updated {item['company']} to {format_status(next_status)}.",
                        )
                        st.rerun()

            st.markdown("#### Danger Zone")
            if st.session_state.get("confirm_delete_id") == app_id:
                safe_company = html.escape(str(item["company"]), quote=True)
                safe_role = html.escape(str(item["role"]), quote=True)
                st.html(
                    '<div class="th-alert-inline th-alert-warning">'
                    f"Permanently delete <strong>{safe_company} — {safe_role}</strong>?"
                    "</div>"
                )
                c1, c2 = st.columns(2)
                if c1.button("Confirm delete", key=f"confirm_del_{app_id}", type="primary"):
                    try:
                        api_request("DELETE", f"/applications/{app_id}", token=token)
                    except ApiError as exc:
                        handle_api_error(exc)
                    else:
                        st.session_state["confirm_delete_id"] = None
                        st.session_state["selected_app_id"] = None
                        if is_last_on_page and page > 1:
                            st.session_state["page"] = page - 1
                        set_flash(
                            "success",
                            f"Deleted application for {item['company']} — {item['role']}.",
                        )
                        st.rerun()
                if c2.button("Cancel", key=f"cancel_del_{app_id}"):
                    st.session_state["confirm_delete_id"] = None
                    st.rerun()
            else:
                if st.button(
                    "Delete application",
                    key=f"ask_del_{app_id}",
                    use_container_width=True,
                ):
                    st.session_state["confirm_delete_id"] = app_id
                    st.rerun()


def render_applications_table(items: list[dict[str, Any]]) -> None:
    """Render a full-width TextHyper editorial HTML table for applications."""
    rows_html: list[str] = []
    for item in items:
        company = html.escape(str(item.get("company") or ""), quote=True)
        role = html.escape(str(item.get("role") or ""), quote=True)
        status_badge = render_status_badge(str(item.get("status") or ""))
        applied = html.escape(str(item.get("applied_at") or "—"), quote=True)
        salary = html.escape(str(item.get("salary_range") or "—"), quote=True)
        raw_url = str(item.get("url") or "").strip()
        if raw_url and is_safe_http_url(raw_url):
            safe_url = html.escape(raw_url, quote=True)
            url_cell = (
                f'<a class="th-link" href="{safe_url}" '
                'target="_blank" rel="noopener noreferrer">Open ↗</a>'
            )
        else:
            url_cell = "—"
        rows_html.append(
            "<tr>"
            f"<td><strong>{company}</strong></td>"
            f"<td>{role}</td>"
            f"<td>{status_badge}</td>"
            f"<td>{applied}</td>"
            f"<td>{salary}</td>"
            f"<td>{url_cell}</td>"
            "</tr>"
        )
    table_html = (
        '<div class="th-table-wrap">'
        '<table class="th-table">'
        "<thead><tr>"
        "<th>Company</th>"
        "<th>Role</th>"
        "<th>Status</th>"
        "<th>Applied</th>"
        "<th>Salary</th>"
        "<th>URL</th>"
        "</tr></thead>"
        f"<tbody>{''.join(rows_html)}</tbody>"
        "</table>"
        "</div>"
    )
    st.html(table_html)


def render_applications_tab(token: str) -> None:
    """Render search, filters, paginated applications table, and inspector panel."""
    filter_col1, filter_col2, filter_col3 = st.columns([3, 2, 1])
    with filter_col1:
        company_query = st.text_input(
            "Search company",
            placeholder="e.g. Acme",
        ).strip()
    with filter_col2:
        status_filter = st.selectbox(
            "Filter by status",
            options=["all", *STATUS_ORDER],
            format_func=lambda s: "All statuses" if s == "all" else format_status(s),
        )
    with filter_col3:
        page_size = st.selectbox("Per page", options=[10, 20, 50], index=0)

    date_col1, date_col2 = st.columns(2)
    with date_col1:
        date_from = st.date_input("From", value=None, key="filter_date_from")
    with date_col2:
        date_to = st.date_input("To", value=None, key="filter_date_to")

    if date_from and date_to and date_from > date_to:
        st.error("The 'From' date must be on or before the 'To' date.")
        return

    date_from_iso = date_from.isoformat() if date_from else None
    date_to_iso = date_to.isoformat() if date_to else None

    current_filters = (company_query, status_filter, page_size, date_from_iso, date_to_iso)
    if st.session_state.get("last_filters") != current_filters:
        st.session_state["page"] = 1
        st.session_state["last_filters"] = current_filters
        st.session_state["confirm_delete_id"] = None

    params: dict[str, Any] = {
        "page": st.session_state["page"],
        "page_size": page_size,
    }
    if company_query:
        params["company"] = company_query
    if status_filter != "all":
        params["status"] = status_filter
    if date_from_iso:
        params["date_from"] = date_from_iso
    if date_to_iso:
        params["date_to"] = date_to_iso

    try:
        data = api_request("GET", "/applications", token=token, params=params)
    except ApiError as exc:
        handle_api_error(exc)
        return

    items: list[dict[str, Any]] = data.get("items", []) or []
    total = int(data.get("total", 0))
    page = int(data.get("page", 1))
    total_pages = max(1, math.ceil(total / page_size))

    if page > total_pages:
        st.session_state["page"] = total_pages
        st.rerun()

    if total == 0:
        st.info(
            "No applications match the current filters. Add one in the **New Application** tab."
        )
        return

    start_idx = (page - 1) * page_size + 1
    end_idx = min(total, page * page_size)

    meta_col, prev_col, page_col, next_col = st.columns([5, 1.2, 1.6, 1.2])
    meta_col.caption(f"Showing {start_idx}–{end_idx} of {total} application(s)")
    if prev_col.button("Previous", disabled=page <= 1, use_container_width=True):
        st.session_state["page"] = page - 1
        st.session_state["confirm_delete_id"] = None
        st.rerun()
    page_col.html(f'<div class="th-page-pill">Page {page} / {total_pages}</div>')
    if next_col.button("Next", disabled=page >= total_pages, use_container_width=True):
        st.session_state["page"] = page + 1
        st.session_state["confirm_delete_id"] = None
        st.rerun()

    render_applications_table(items)

    items_by_id = {str(item["id"]): item for item in items}
    item_ids = list(items_by_id.keys())
    previous_selected = st.session_state.get("selected_app_id")
    default_index = item_ids.index(previous_selected) if previous_selected in item_ids else 0

    selected_id = st.selectbox(
        "Inspect application",
        options=item_ids,
        index=default_index,
        format_func=lambda app_id: (
            f"{items_by_id[app_id]['company']} — {items_by_id[app_id]['role']} "
            f"[{format_status(str(items_by_id[app_id]['status']))}]"
        ),
    )
    if selected_id != previous_selected:
        st.session_state["confirm_delete_id"] = None
    st.session_state["selected_app_id"] = selected_id
    render_application_inspector(
        token,
        items_by_id[selected_id],
        is_last_on_page=len(items) == 1,
        page=page,
    )


def render_new_application_tab(token: str) -> None:
    """Render the form for creating a new job application."""
    st.subheader("Add a New Application")
    form_key = f"new_application_form_{st.session_state['create_form_version']}"

    with st.form(form_key):
        col1, col2 = st.columns(2)
        with col1:
            company = st.text_input("Company *", max_chars=200, placeholder="e.g. Acme Corp")
            applied_at = st.date_input("Applied date", value=date.today())
            url = st.text_input(
                "Job posting URL",
                max_chars=500,
                placeholder="https://careers.example.com/jobs/123",
            )
        with col2:
            role = st.text_input("Role *", max_chars=200, placeholder="e.g. Backend Engineer")
            salary_range = st.text_input(
                "Salary range",
                max_chars=100,
                placeholder="e.g. $120k–$150k",
            )
        note = st.text_area(
            "Note",
            max_chars=5000,
            placeholder="Referral details, tech stack, recruiter name, etc.",
            height=100,
        )
        submitted = st.form_submit_button("Create application", type="primary")

    if not submitted:
        return

    if not company.strip() or not role.strip():
        st.error("Both Company and Role are required.")
        return

    clean_url = url.strip()
    if clean_url and not is_safe_http_url(clean_url):
        st.error("Job posting URL must start with http:// or https://.")
        return

    payload: dict[str, Any] = {
        "company": company.strip(),
        "role": role.strip(),
        "applied_at": applied_at.isoformat(),
        "salary_range": salary_range.strip() or None,
        "url": clean_url or None,
        "note": note.strip() or None,
    }

    try:
        created = api_request("POST", "/applications", token=token, json=payload)
    except ApiError as exc:
        handle_api_error(exc)
        return

    st.session_state["create_form_version"] += 1
    st.session_state["page"] = 1
    st.session_state["selected_app_id"] = str(created.get("id")) if created else None
    set_flash(
        "success",
        f"Created application for {payload['company']} — {payload['role']}.",
    )
    st.rerun()


def main() -> None:
    st.set_page_config(
        page_title="Job Tracker Dashboard",
        page_icon="📋",
        layout="wide",
    )
    inject_texthyper_theme()
    init_session_state()
    flush_pending_cookie_op()
    restore_session_from_cookie()
    render_auth_sidebar()

    token: str | None = st.session_state.get("token")
    if not token:
        show_flash()
        render_welcome_view()
        return

    render_hero_banner(
        kicker="Pipeline Workspace",
        title="Job Application Dashboard",
        subtitle=(
            "Monitor active interviews, track status transitions, and log every application note."
        ),
        right_tag=str(st.session_state.get("user_email") or "Active Session"),
    )
    show_flash()
    render_summary_and_charts(token)

    st.divider()
    apps_tab, new_tab = st.tabs(["Applications", "New Application"])
    with apps_tab:
        render_applications_tab(token)
    with new_tab:
        render_new_application_tab(token)


if __name__ == "__main__":
    main()
