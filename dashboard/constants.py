"""Shared constants for the HireTrack dashboard."""

from __future__ import annotations

DEFAULT_API_BASE_URL = "http://localhost:8000"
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
    "accepted",
    "rejected",
    "ghosted",
    "withdrawn",
]

STATUS_LABELS: dict[str, str] = {
    "applied": "Applied",
    "interview": "Interview",
    "technical": "Technical",
    "offer": "Offer",
    "accepted": "Accepted",
    "rejected": "Rejected",
    "ghosted": "Ghosted",
    "withdrawn": "Withdrawn",
}

STATUS_BADGE_COLORS: dict[str, str] = {
    "applied": "#FFDE4A",
    "interview": "#CBE7FF",
    "technical": "#E2D4FF",
    "offer": "#C7F9CC",
    "accepted": "#A7F3D0",
    "rejected": "#FFD6D6",
    "ghosted": "#EAEAEA",
    "withdrawn": "#E5E7EB",
}

ALLOWED_TRANSITIONS: dict[str, list[str]] = {
    "applied": ["interview", "technical", "offer", "rejected", "ghosted", "withdrawn"],
    "interview": ["technical", "offer", "rejected", "ghosted", "withdrawn"],
    "technical": ["interview", "offer", "rejected", "ghosted", "withdrawn"],
    "offer": ["accepted", "rejected", "withdrawn"],
    "ghosted": ["interview", "technical", "offer", "rejected", "withdrawn"],
    "rejected": ["applied", "interview", "technical", "offer"],
    "withdrawn": ["applied"],
    "accepted": ["offer", "withdrawn"],
}

ACTIVE_STATUSES = {"applied", "interview", "technical"}
CLOSED_STATUSES = {"rejected", "ghosted", "withdrawn"}
