from fastapi import APIRouter, Depends, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.models import User
from app.auth.schemas import (
    ChangePasswordRequest,
    TokenResponse,
    UserCreate,
    UserLogin,
    UserResponse,
)
from app.auth.service import (
    authenticate_user,
    change_user_password,
    get_current_user,
    hash_email_for_audit,
    register_user,
    revoke_user_tokens,
)
from app.core.config import settings
from app.core.database import get_db
from app.core.rate_limit import enforce_rate_limit, get_client_ip
from app.core.security import create_access_token

router = APIRouter(prefix="/auth", tags=["auth"])

__all__ = ["get_current_user", "router"]


@router.post("/register", status_code=status.HTTP_201_CREATED, response_model=UserResponse)
async def register(
    request: Request,
    payload: UserCreate,
    db: AsyncSession = Depends(get_db),
) -> User:
    """Register a new user account."""
    enforce_rate_limit(f"register:{get_client_ip(request)}", limit=3, window_seconds=60)
    return await register_user(db, payload)


@router.post("/login", status_code=status.HTTP_200_OK, response_model=TokenResponse)
async def login(
    request: Request,
    payload: UserLogin,
    db: AsyncSession = Depends(get_db),
) -> TokenResponse:
    """Authenticate a user and issue a bearer access token."""
    ip = get_client_ip(request)
    email_hash = hash_email_for_audit(str(payload.email))
    enforce_rate_limit(f"login_ip:{ip}", limit=20, window_seconds=60)
    enforce_rate_limit(f"login:{ip}:{email_hash}", limit=5, window_seconds=60)

    user = await authenticate_user(db, payload)
    access_token = create_access_token(str(user.id), token_version=user.token_version)
    return TokenResponse(
        access_token=access_token,
        expires_in=settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60,
    )


@router.get("/me", status_code=status.HTTP_200_OK, response_model=UserResponse)
async def read_me(current_user: User = Depends(get_current_user)) -> User:
    """Return the currently authenticated user."""
    return current_user


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
async def logout(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> None:
    """Revoke all active access tokens for the authenticated user."""
    await revoke_user_tokens(db, current_user)


@router.post("/change-password", status_code=status.HTTP_204_NO_CONTENT)
async def change_password(
    payload: ChangePasswordRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> None:
    """Change the authenticated user's password and revoke existing tokens."""
    enforce_rate_limit(f"chpwd:{current_user.id}", limit=5, window_seconds=60)
    await change_user_password(db, current_user, payload)
