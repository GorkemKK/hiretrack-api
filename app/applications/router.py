from fastapi import APIRouter

router = APIRouter(prefix="/applications", tags=["applications"])
stats_router = APIRouter(prefix="/stats", tags=["stats"])
