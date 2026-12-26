import uuid
from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from fastapi import status as http_status
from sqlalchemy.ext.asyncio import AsyncSession

from app.applications import service
from app.applications.models import ApplicationStatus
from app.applications.schemas import (
    ApplicationCreate,
    ApplicationListResponse,
    ApplicationResponse,
    ApplicationUpdate,
    EventCreate,
    EventResponse,
    StatsSummary,
    StatusUpdate,
)
from app.auth.models import User
from app.auth.service import get_current_user
from app.core.database import get_db

router = APIRouter(prefix="/applications", tags=["applications"])
stats_router = APIRouter(prefix="/stats", tags=["stats"])


@router.get("", response_model=ApplicationListResponse)
async def list_applications_endpoint(
    status: ApplicationStatus | None = None,
    company: str | None = Query(None, max_length=200),
    date_from: date | None = None,
    date_to: date | None = None,
    page: int = Query(1, ge=1, le=10_000),
    page_size: int = Query(20, ge=1, le=100),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> ApplicationListResponse:
    if date_from is not None and date_to is not None and date_from > date_to:
        raise HTTPException(
            status_code=422,
            detail="date_from must not be after date_to",
        )
    return await service.list_applications(
        db,
        user_id=current_user.id,
        status=status,
        company=company,
        date_from=date_from,
        date_to=date_to,
        page=page,
        page_size=page_size,
    )


@router.post("", response_model=ApplicationResponse, status_code=http_status.HTTP_201_CREATED)
async def create_application_endpoint(
    payload: ApplicationCreate,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> ApplicationResponse:
    application = await service.create_application(db, user_id=current_user.id, payload=payload)
    return ApplicationResponse.model_validate(application)


@router.get("/export")
async def export_applications_endpoint(
    status: ApplicationStatus | None = None,
    company: str | None = Query(None, max_length=200),
    date_from: date | None = None,
    date_to: date | None = None,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> Response:
    if date_from is not None and date_to is not None and date_from > date_to:
        raise HTTPException(
            status_code=422,
            detail="date_from must not be after date_to",
        )
    csv_body = await service.export_applications_csv(
        db,
        user_id=current_user.id,
        status=status,
        company=company,
        date_from=date_from,
        date_to=date_to,
    )
    return Response(
        content=csv_body,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="hiretrack-applications.csv"'},
    )


@router.get("/{application_id}", response_model=ApplicationResponse)
async def get_application_endpoint(
    application_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> ApplicationResponse:
    application = await service.get_application_for_user(
        db,
        user_id=current_user.id,
        application_id=application_id,
    )
    return ApplicationResponse.model_validate(application)


@router.put("/{application_id}", response_model=ApplicationResponse)
async def update_application_endpoint(
    application_id: uuid.UUID,
    payload: ApplicationUpdate,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> ApplicationResponse:
    application = await service.update_application(
        db,
        user_id=current_user.id,
        application_id=application_id,
        payload=payload,
    )
    return ApplicationResponse.model_validate(application)


@router.delete("/{application_id}", status_code=http_status.HTTP_204_NO_CONTENT)
async def delete_application_endpoint(
    application_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> Response:
    await service.delete_application(
        db,
        user_id=current_user.id,
        application_id=application_id,
    )
    return Response(status_code=http_status.HTTP_204_NO_CONTENT)


@router.patch("/{application_id}/status", response_model=ApplicationResponse)
async def update_application_status_endpoint(
    application_id: uuid.UUID,
    payload: StatusUpdate,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> ApplicationResponse:
    application = await service.update_application_status(
        db,
        user_id=current_user.id,
        application_id=application_id,
        payload=payload,
    )
    return ApplicationResponse.model_validate(application)


@router.post(
    "/{application_id}/events",
    response_model=EventResponse,
    status_code=http_status.HTTP_201_CREATED,
)
async def create_event_endpoint(
    application_id: uuid.UUID,
    payload: EventCreate,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> EventResponse:
    event = await service.create_event(
        db,
        user_id=current_user.id,
        application_id=application_id,
        payload=payload,
    )
    return EventResponse.model_validate(event)


@router.get("/{application_id}/events", response_model=list[EventResponse])
async def list_events_endpoint(
    application_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> list[EventResponse]:
    events = await service.list_events(
        db,
        user_id=current_user.id,
        application_id=application_id,
    )
    return [EventResponse.model_validate(event) for event in events]


@stats_router.get("/summary", response_model=StatsSummary)
async def stats_summary_endpoint(
    stale_days: int | None = Query(default=None, ge=1, le=365),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> StatsSummary:
    return await service.get_stats_summary(db, user_id=current_user.id, stale_days=stale_days)
