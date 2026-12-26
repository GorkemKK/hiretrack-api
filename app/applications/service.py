import csv
import io
import uuid
from datetime import UTC, date, datetime, timedelta
from enum import StrEnum

from fastapi import HTTPException
from fastapi import status as http_status
from sqlalchemy import ColumnElement, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.applications.models import ALLOWED_TRANSITIONS, Application, ApplicationStatus, Event
from app.applications.schemas import (
    ApplicationCreate,
    ApplicationListResponse,
    ApplicationResponse,
    ApplicationUpdate,
    DailyCount,
    EventCreate,
    StaleApplicationSummary,
    StatsSummary,
    StatusUpdate,
    get_today,
)
from app.core.config import settings

_CSV_FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")
_ACTIVE_STALE_STATUSES = (
    ApplicationStatus.APPLIED,
    ApplicationStatus.INTERVIEW,
    ApplicationStatus.TECHNICAL,
)
_RESPONDED_STATUSES = (
    ApplicationStatus.INTERVIEW,
    ApplicationStatus.TECHNICAL,
    ApplicationStatus.OFFER,
    ApplicationStatus.ACCEPTED,
    ApplicationStatus.REJECTED,
)
_OFFER_REACHED_STATUSES = (
    ApplicationStatus.OFFER,
    ApplicationStatus.ACCEPTED,
)


async def _count_applications_ever_reached(
    db: AsyncSession,
    user_id: uuid.UUID,
    statuses: tuple[ApplicationStatus, ...],
) -> int:
    stmt = (
        select(func.count(func.distinct(Event.application_id)))
        .join(Application, Application.id == Event.application_id)
        .where(Application.user_id == user_id, Event.type.in_(statuses))
    )
    return int((await db.execute(stmt)).scalar_one())


def _escape_like(value: str) -> str:
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _sanitize_csv_cell(value: object) -> str:
    if value is None:
        return ""
    if isinstance(value, StrEnum):
        text = value.value
    elif isinstance(value, (datetime, date)):
        text = value.isoformat()
    else:
        text = str(value)
    if text and (
        text.startswith(_CSV_FORMULA_PREFIXES) or text.lstrip().startswith(_CSV_FORMULA_PREFIXES)
    ):
        return f"'{text}"
    return text


def _build_application_filters(
    user_id: uuid.UUID,
    status: ApplicationStatus | None = None,
    company: str | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
) -> list[ColumnElement[bool]]:
    filters: list[ColumnElement[bool]] = [Application.user_id == user_id]
    if status is not None:
        filters.append(Application.status == status)
    if company is not None:
        if "\x00" in company:
            raise HTTPException(
                status_code=422,
                detail="Company filter must not contain NUL bytes",
            )
        company_term = company.strip()
        if company_term:
            filters.append(
                Application.company.ilike(f"%{_escape_like(company_term)}%", escape="\\")
            )
    if date_from is not None:
        filters.append(Application.applied_at >= date_from)
    if date_to is not None:
        filters.append(Application.applied_at <= date_to)
    return filters


async def get_application_for_user(
    db: AsyncSession,
    user_id: uuid.UUID,
    application_id: uuid.UUID,
) -> Application:
    """Fetch an application owned by user_id or raise 404."""
    stmt = select(Application).where(
        Application.id == application_id,
        Application.user_id == user_id,
    )
    application = (await db.execute(stmt)).scalar_one_or_none()
    if application is None:
        raise HTTPException(
            status_code=http_status.HTTP_404_NOT_FOUND,
            detail="Application not found",
        )
    return application


async def create_application(
    db: AsyncSession,
    user_id: uuid.UUID,
    payload: ApplicationCreate,
) -> Application:
    """Create a job application with initial 'applied' status and event."""
    application = Application(
        user_id=user_id,
        company=payload.company,
        role=payload.role,
        status=ApplicationStatus.APPLIED,
        applied_at=payload.applied_at or get_today(),
        salary_range=payload.salary_range,
        note=payload.note,
        url=payload.url,
    )
    db.add(application)
    await db.flush()

    initial_event = Event(
        application_id=application.id,
        type=ApplicationStatus.APPLIED,
        note=payload.note or "Application submitted",
    )
    db.add(initial_event)
    await db.commit()
    await db.refresh(application)
    return application


async def list_applications(
    db: AsyncSession,
    user_id: uuid.UUID,
    status: ApplicationStatus | None = None,
    company: str | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
    page: int = 1,
    page_size: int = 20,
) -> ApplicationListResponse:
    """List applications for a user with optional filters and pagination."""
    filters = _build_application_filters(
        user_id,
        status=status,
        company=company,
        date_from=date_from,
        date_to=date_to,
    )

    count_stmt = select(func.count()).select_from(Application).where(*filters)
    total = int((await db.execute(count_stmt)).scalar_one())

    items_stmt = (
        select(Application)
        .where(*filters)
        .order_by(Application.applied_at.desc(), Application.created_at.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    )
    rows = (await db.execute(items_stmt)).scalars().all()

    return ApplicationListResponse(
        items=[ApplicationResponse.model_validate(row) for row in rows],
        total=total,
        page=page,
        page_size=page_size,
    )


async def update_application(
    db: AsyncSession,
    user_id: uuid.UUID,
    application_id: uuid.UUID,
    payload: ApplicationUpdate,
) -> Application:
    """Replace editable fields of a user's application (status is unchanged)."""
    application = await get_application_for_user(db, user_id, application_id)
    application.company = payload.company
    application.role = payload.role
    if payload.applied_at is not None:
        application.applied_at = payload.applied_at
    application.salary_range = payload.salary_range
    application.note = payload.note
    application.url = payload.url

    await db.commit()
    await db.refresh(application)
    return application


async def delete_application(
    db: AsyncSession,
    user_id: uuid.UUID,
    application_id: uuid.UUID,
) -> None:
    """Delete a user's application and its cascaded events."""
    application = await get_application_for_user(db, user_id, application_id)
    await db.delete(application)
    await db.commit()


async def update_application_status(
    db: AsyncSession,
    user_id: uuid.UUID,
    application_id: uuid.UUID,
    payload: StatusUpdate,
) -> Application:
    """Transition an application's status atomically and append a matching timeline event."""
    stmt = (
        select(Application)
        .where(
            Application.id == application_id,
            Application.user_id == user_id,
        )
        .with_for_update()
    )
    application = (await db.execute(stmt)).scalar_one_or_none()
    if application is None:
        raise HTTPException(
            status_code=http_status.HTTP_404_NOT_FOUND,
            detail="Application not found",
        )

    expected_status = application.status
    if payload.status not in ALLOWED_TRANSITIONS[expected_status]:
        raise HTTPException(
            status_code=http_status.HTTP_400_BAD_REQUEST,
            detail=f"Invalid status transition from '{expected_status}' to '{payload.status}'",
        )

    now = datetime.now(UTC)
    result = await db.execute(
        update(Application)
        .where(
            Application.id == application_id,
            Application.user_id == user_id,
            Application.status == expected_status,
        )
        .values(status=payload.status, updated_at=now)
        .execution_options(synchronize_session=False)
    )
    if result.rowcount != 1:
        await db.rollback()
        raise HTTPException(
            status_code=http_status.HTTP_409_CONFLICT,
            detail="Application status was modified concurrently. Please retry.",
        )

    db.add(
        Event(
            application_id=application_id,
            type=payload.status,
            note=payload.note,
        )
    )
    await db.commit()
    await db.refresh(application)
    return application


async def create_event(
    db: AsyncSession,
    user_id: uuid.UUID,
    application_id: uuid.UUID,
    payload: EventCreate,
) -> Event:
    """Add a timeline event to an application owned by user_id."""
    stmt = (
        select(Application)
        .where(
            Application.id == application_id,
            Application.user_id == user_id,
        )
        .with_for_update()
    )
    application = (await db.execute(stmt)).scalar_one_or_none()
    if application is None:
        raise HTTPException(
            status_code=http_status.HTTP_404_NOT_FOUND,
            detail="Application not found",
        )
    if payload.type != application.status:
        raise HTTPException(
            status_code=http_status.HTTP_400_BAD_REQUEST,
            detail=(
                f"Event type '{payload.type}' must match current application status "
                f"'{application.status}'"
            ),
        )
    application.updated_at = datetime.now(UTC)
    event = Event(
        application_id=application.id,
        type=payload.type,
        note=payload.note,
    )
    db.add(event)
    await db.commit()
    await db.refresh(event)
    return event


async def list_events(
    db: AsyncSession,
    user_id: uuid.UUID,
    application_id: uuid.UUID,
) -> list[Event]:
    """List timeline events for an application owned by user_id, newest first."""
    application = await get_application_for_user(db, user_id, application_id)
    stmt = (
        select(Event)
        .where(Event.application_id == application.id)
        .order_by(Event.created_at.desc())
    )
    return list((await db.execute(stmt)).scalars().all())


async def export_applications_csv(
    db: AsyncSession,
    user_id: uuid.UUID,
    status: ApplicationStatus | None = None,
    company: str | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
) -> str:
    """Export filtered applications for a user as a formula-safe CSV string."""
    filters = _build_application_filters(
        user_id,
        status=status,
        company=company,
        date_from=date_from,
        date_to=date_to,
    )
    stmt = (
        select(Application)
        .where(*filters)
        .order_by(Application.applied_at.desc(), Application.created_at.desc())
    )
    rows = (await db.execute(stmt)).scalars().all()

    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\r\n")
    writer.writerow(
        [
            "id",
            "company",
            "role",
            "status",
            "applied_at",
            "salary_range",
            "url",
            "note",
            "created_at",
            "updated_at",
        ]
    )
    for row in rows:
        writer.writerow(
            [
                _sanitize_csv_cell(row.id),
                _sanitize_csv_cell(row.company),
                _sanitize_csv_cell(row.role),
                _sanitize_csv_cell(row.status),
                _sanitize_csv_cell(row.applied_at),
                _sanitize_csv_cell(row.salary_range),
                _sanitize_csv_cell(row.url),
                _sanitize_csv_cell(row.note),
                _sanitize_csv_cell(row.created_at),
                _sanitize_csv_cell(row.updated_at),
            ]
        )
    return buffer.getvalue()


async def get_stats_summary(
    db: AsyncSession,
    user_id: uuid.UUID,
    stale_days: int | None = None,
) -> StatsSummary:
    """Return aggregate counts, conversion rates, daily totals, and stale follow-ups."""
    by_status = {member.value: 0 for member in ApplicationStatus}
    status_stmt = (
        select(Application.status, func.count())
        .where(Application.user_id == user_id)
        .group_by(Application.status)
    )
    for row_status, count in (await db.execute(status_stmt)).all():
        key = row_status.value if isinstance(row_status, ApplicationStatus) else str(row_status)
        by_status[key] = int(count)

    total = sum(by_status.values())
    responded = await _count_applications_ever_reached(db, user_id, _RESPONDED_STATUSES)
    offered = await _count_applications_ever_reached(db, user_id, _OFFER_REACHED_STATUSES)
    response_rate = round((responded / total) * 100.0, 1) if total else 0.0
    offer_rate = round((offered / total) * 100.0, 1) if total else 0.0

    today = get_today()
    start_date = today - timedelta(days=6)
    daily_stmt = (
        select(Application.applied_at, func.count())
        .where(
            Application.user_id == user_id,
            Application.applied_at >= start_date,
            Application.applied_at <= today,
        )
        .group_by(Application.applied_at)
    )
    counts_by_day: dict[date, int] = {
        applied_day: int(count) for applied_day, count in (await db.execute(daily_stmt)).all()
    }
    last_7_days = [
        DailyCount(
            date=(start_date + timedelta(days=offset)).isoformat(),
            count=counts_by_day.get(start_date + timedelta(days=offset), 0),
        )
        for offset in range(7)
    ]

    threshold = stale_days if stale_days is not None else settings.STALE_FOLLOWUP_DAYS
    now = datetime.now(UTC)
    cutoff = now - timedelta(days=threshold)
    stale_stmt = (
        select(Application)
        .where(
            Application.user_id == user_id,
            Application.status.in_(_ACTIVE_STALE_STATUSES),
            Application.updated_at <= cutoff,
        )
        .order_by(Application.updated_at.asc())
        .limit(20)
    )
    stale_rows = (await db.execute(stale_stmt)).scalars().all()
    stale_applications: list[StaleApplicationSummary] = []
    for app in stale_rows:
        updated_utc = (
            app.updated_at.replace(tzinfo=UTC)
            if app.updated_at.tzinfo is None
            else app.updated_at.astimezone(UTC)
        )
        stale_applications.append(
            StaleApplicationSummary(
                id=app.id,
                company=app.company,
                role=app.role,
                status=app.status,
                applied_at=app.applied_at,
                updated_at=updated_utc,
                days_since_update=max(0, (now - updated_utc).days),
            )
        )

    return StatsSummary(
        total=total,
        by_status=by_status,
        last_7_days=last_7_days,
        response_rate=response_rate,
        offer_rate=offer_rate,
        stale_days_threshold=threshold,
        stale_applications=stale_applications,
    )
