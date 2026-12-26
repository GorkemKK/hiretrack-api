import uuid
from datetime import date, datetime

from pydantic import AnyHttpUrl, BaseModel, ConfigDict, Field, TypeAdapter, field_validator

from app.applications.models import ApplicationStatus

_HTTP_URL_ADAPTER = TypeAdapter(AnyHttpUrl)


class _ApplicationBase(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    company: str = Field(min_length=1, max_length=200)
    role: str = Field(min_length=1, max_length=200)
    applied_at: date | None = None
    salary_range: str | None = Field(default=None, max_length=100)
    note: str | None = None
    url: str | None = Field(default=None, max_length=500)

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

    status: ApplicationStatus
    note: str | None = None


class EventCreate(BaseModel):
    """Payload for adding a timeline event to an application."""

    type: ApplicationStatus
    note: str | None = None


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


class StatsSummary(BaseModel):
    """Aggregated application statistics for the current user."""

    total: int
    by_status: dict[str, int]
    last_7_days: list[DailyCount]
