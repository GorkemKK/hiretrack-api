from fastapi import APIRouter, Depends, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.models import User
from app.auth.schemas import TokenResponse, UserCreate, UserLogin, UserResponse
from app.auth.service import (
    authenticate_user,
    get_current_user,
    register_user,
)
from app.core.database import get_db
from app.core.security import create_access_token

router = APIRouter(prefix="/auth", tags=["auth"])

__all__ = ["get_current_user", "router"]


@router.post("/register", status_code=status.HTTP_201_CREATED, response_model=UserResponse)
async def register(
    payload: UserCreate,
    db: AsyncSession = Depends(get_db),
) -> User:
    """Register a new user account."""
    return await register_user(db, payload)


@router.post("/login", status_code=status.HTTP_200_OK, response_model=TokenResponse)
async def login(
    payload: UserLogin,
    db: AsyncSession = Depends(get_db),
) -> TokenResponse:
    """Authenticate a user and issue a bearer access token."""
    user = await authenticate_user(db, payload)
    access_token = create_access_token(str(user.id))
    return TokenResponse(access_token=access_token)


@router.get("/me", status_code=status.HTTP_200_OK, response_model=UserResponse)
async def read_me(current_user: User = Depends(get_current_user)) -> User:
    """Return the currently authenticated user."""
    return current_user
