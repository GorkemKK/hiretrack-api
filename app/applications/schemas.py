import uuid
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from pydantic import AnyHttpUrl, BaseModel, ConfigDict, Field, TypeAdapter, field_validator

from app.applications.models import ApplicationStatus
from app.core.config import settings

_HTTP_URL_ADAPTER = TypeAdapter(AnyHttpUrl)
_MIN_APPLIED_DATE = date(1970, 1, 1)


def get_today() -> date:
    """Return the current calendar date in the configured application timezone."""
    return datetime.now(ZoneInfo(settings.DEFAULT_TIMEZONE)).date()


def _reject_nul_byte(value: str | None) -> str | None:
    if value is not None and "\x00" in value:
        raise ValueError("NUL bytes are not allowed")
    return value


class _ApplicationBase(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    company: str = Field(min_length=1, max_length=200)
    role: str = Field(min_length=1, max_length=200)
    applied_at: date | None = None
    salary_range: str | None = Field(default=None, max_length=100)
    note: str | None = Field(default=None, max_length=5000)
    url: str | None = Field(default=None, max_length=500)

    @field_validator("company", "role", "salary_range", "note", "url")
    @classmethod
    def reject_nul_bytes(cls, value: str | None) -> str | None:
        return _reject_nul_byte(value)

    @field_validator("applied_at")
    @classmethod
    def validate_applied_at(cls, value: date | None) -> date | None:
        if value is None:
            return None
        max_date = get_today() + timedelta(days=1)
        if value < _MIN_APPLIED_DATE or value > max_date:
            raise ValueError(
                f"applied_at must be between {_MIN_APPLIED_DATE.isoformat()} "
                f"and {max_date.isoformat()}"
            )
        return value

    @field_validator("url")
    @classmethod
    def validate_url(cls, value: str | None) -> str | None:
        if value is None or value == "":
            return None
        _HTTP_URL_ADAPTER.validate_python(value)
        return value


class ApplicationCreate(_ApplicationBase):
    """Payload for creating a new job application."""


class ApplicationUpdate(_ApplicationBase):
    """Payload for replacing editable fields on an existing application."""


class StatusUpdate(BaseModel):
    """Payload for transitioning an application status."""

    model_config = ConfigDict(extra="forbid")

    status: ApplicationStatus
    note: str | None = Field(default=None, max_length=5000)

    @field_validator("note")
    @classmethod
    def reject_nul_bytes(cls, value: str | None) -> str | None:
        return _reject_nul_byte(value)


class EventCreate(BaseModel):
    """Payload for adding a timeline event to an application."""

    model_config = ConfigDict(extra="forbid")

    type: ApplicationStatus
    note: str | None = Field(default=None, max_length=5000)

    @field_validator("note")
    @classmethod
    def reject_nul_bytes(cls, value: str | None) -> str | None:
        return _reject_nul_byte(value)


class EventResponse(BaseModel):
    """Serialized timeline event."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    application_id: uuid.UUID
    type: ApplicationStatus
    note: str | None
    created_at: datetime


class ApplicationResponse(BaseModel):
    """Serialized job application."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    user_id: uuid.UUID
    company: str
    role: str
    status: ApplicationStatus
    applied_at: date
    salary_range: str | None
    note: str | None
    url: str | None
    created_at: datetime
    updated_at: datetime


class ApplicationListResponse(BaseModel):
    """Paginated list of job applications."""

    items: list[ApplicationResponse]
    total: int
    page: int
    page_size: int


class DailyCount(BaseModel):
    """Application count for a single calendar day."""

    date: str
    count: int


class StaleApplicationSummary(BaseModel):
    """Active application awaiting follow-up beyond the stale threshold."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    company: str
    role: str
    status: ApplicationStatus
    applied_at: date
    updated_at: datetime
    days_since_update: int


class StatsSummary(BaseModel):
    """Aggregated application statistics for the current user."""

    total: int
    by_status: dict[str, int]
    last_7_days: list[DailyCount]
    response_rate: float
    offer_rate: float
    stale_days_threshold: int
    stale_applications: list[StaleApplicationSummary]
