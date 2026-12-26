import uuid
from datetime import UTC, date, datetime
from enum import StrEnum

from sqlalchemy import Date, DateTime, Enum, ForeignKey, String, Text, Uuid
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base


def _utc_now() -> datetime:
    return datetime.now(UTC)


def _utc_today() -> date:
    return datetime.now(UTC).date()


class ApplicationStatus(StrEnum):
    """Lifecycle states for a job application."""

    APPLIED = "applied"
    INTERVIEW = "interview"
    TECHNICAL = "technical"
    OFFER = "offer"
    ACCEPTED = "accepted"
    REJECTED = "rejected"
    GHOSTED = "ghosted"
    WITHDRAWN = "withdrawn"


def _status_values(enum_cls: type[ApplicationStatus]) -> list[str]:
    return [member.value for member in enum_cls]


ALLOWED_TRANSITIONS: dict[ApplicationStatus, frozenset[ApplicationStatus]] = {
    ApplicationStatus.APPLIED: frozenset(
        {
            ApplicationStatus.INTERVIEW,
            ApplicationStatus.TECHNICAL,
            ApplicationStatus.OFFER,
            ApplicationStatus.REJECTED,
            ApplicationStatus.GHOSTED,
            ApplicationStatus.WITHDRAWN,
        }
    ),
    ApplicationStatus.INTERVIEW: frozenset(
        {
            ApplicationStatus.TECHNICAL,
            ApplicationStatus.OFFER,
            ApplicationStatus.REJECTED,
            ApplicationStatus.GHOSTED,
            ApplicationStatus.WITHDRAWN,
        }
    ),
    ApplicationStatus.TECHNICAL: frozenset(
        {
            ApplicationStatus.INTERVIEW,
            ApplicationStatus.OFFER,
            ApplicationStatus.REJECTED,
            ApplicationStatus.GHOSTED,
            ApplicationStatus.WITHDRAWN,
        }
    ),
    ApplicationStatus.OFFER: frozenset(
        {
            ApplicationStatus.ACCEPTED,
            ApplicationStatus.REJECTED,
            ApplicationStatus.WITHDRAWN,
        }
    ),
    ApplicationStatus.GHOSTED: frozenset(
        {
            ApplicationStatus.INTERVIEW,
            ApplicationStatus.TECHNICAL,
            ApplicationStatus.OFFER,
            ApplicationStatus.REJECTED,
            ApplicationStatus.WITHDRAWN,
        }
    ),
    ApplicationStatus.REJECTED: frozenset(
        {
            ApplicationStatus.APPLIED,
            ApplicationStatus.INTERVIEW,
            ApplicationStatus.TECHNICAL,
            ApplicationStatus.OFFER,
        }
    ),
    ApplicationStatus.WITHDRAWN: frozenset({ApplicationStatus.APPLIED}),
    ApplicationStatus.ACCEPTED: frozenset({ApplicationStatus.OFFER, ApplicationStatus.WITHDRAWN}),
}


class Application(Base):
    """Job application owned by a single user."""

    __tablename__ = "applications"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid,
        ForeignKey("users.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    company: Mapped[str] = mapped_column(String(200), index=True, nullable=False)
    role: Mapped[str] = mapped_column(String(200), nullable=False)
    status: Mapped[ApplicationStatus] = mapped_column(
        Enum(
            ApplicationStatus,
            name="application_status",
            native_enum=False,
            validate_strings=True,
            values_callable=_status_values,
        ),
        default=ApplicationStatus.APPLIED,
        index=True,
        nullable=False,
    )
    applied_at: Mapped[date] = mapped_column(Date, default=_utc_today, index=True, nullable=False)
    salary_range: Mapped[str | None] = mapped_column(String(100), nullable=True)
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=_utc_now,
        nullable=False,
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=_utc_now,
        onupdate=_utc_now,
        nullable=False,
    )

    events: Mapped[list["Event"]] = relationship(
        back_populates="application",
        cascade="all, delete-orphan",
        order_by="Event.created_at.desc()",
    )


class Event(Base):
    """Timeline event attached to a job application."""

    __tablename__ = "events"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    application_id: Mapped[uuid.UUID] = mapped_column(
        Uuid,
        ForeignKey("applications.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    type: Mapped[ApplicationStatus] = mapped_column(
        Enum(
            ApplicationStatus,
            name="event_type",
            native_enum=False,
            validate_strings=True,
            values_callable=_status_values,
        ),
        nullable=False,
    )
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=_utc_now,
        nullable=False,
    )

    application: Mapped["Application"] = relationship(back_populates="events")
