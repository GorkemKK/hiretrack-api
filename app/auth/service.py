import asyncio
import hashlib
import logging
import uuid

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.models import User
from app.auth.schemas import ChangePasswordRequest, UserCreate, UserLogin
from app.core.database import get_db
from app.core.security import decode_access_token_claims, hash_password, verify_password

logger = logging.getLogger("app.auth")
bearer_scheme = HTTPBearer(auto_error=False)
_DUMMY_PASSWORD_HASH: str = hash_password("dummy-timing-guard-password-do-not-use")  # noqa: S106


def hash_email_for_audit(email: str) -> str:
    """Return a truncated SHA-256 hash of a normalized email for logs and rate limits."""
    normalized = email.strip().lower().encode("utf-8")
    return hashlib.sha256(normalized).hexdigest()[:16]


async def get_user_by_email(db: AsyncSession, email: str) -> User | None:
    """Return the user matching the given email address, if any."""
    normalized_email = email.strip().lower()
    result = await db.execute(select(User).where(User.email == normalized_email))
    return result.scalar_one_or_none()


async def get_user_by_id(db: AsyncSession, user_id: uuid.UUID) -> User | None:
    """Return the user matching the given UUID, if any."""
    result = await db.execute(select(User).where(User.id == user_id))
    return result.scalar_one_or_none()


async def register_user(db: AsyncSession, payload: UserCreate) -> User:
    """Create a new user account or raise 409 if the email already exists."""
    normalized_email = str(payload.email).strip().lower()
    existing = await get_user_by_email(db, normalized_email)
    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Email already registered",
        )

    user = User(
        email=normalized_email,
        password_hash=await asyncio.to_thread(hash_password, payload.password),
    )
    db.add(user)
    try:
        await db.commit()
    except IntegrityError as exc:
        await db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Email already registered",
        ) from exc

    await db.refresh(user)
    return user


async def authenticate_user(db: AsyncSession, payload: UserLogin) -> User:
    """Verify credentials and return the authenticated user or raise 401."""
    user = await get_user_by_email(db, str(payload.email))
    target_hash = user.password_hash if user is not None else _DUMMY_PASSWORD_HASH
    password_valid = await asyncio.to_thread(verify_password, payload.password, target_hash)
    if user is None or not password_valid:
        logger.warning(
            "Failed login attempt email_hash=%s",
            hash_email_for_audit(str(payload.email)),
        )
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return user


async def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    db: AsyncSession = Depends(get_db),
) -> User:
    """Validate the Bearer JWT and return the corresponding user."""
    unauthorized = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Not authenticated",
        headers={"WWW-Authenticate": "Bearer"},
    )
    if credentials is None or credentials.scheme.lower() != "bearer" or not credentials.credentials:
        raise unauthorized

    claims = decode_access_token_claims(credentials.credentials)
    if claims is None:
        raise unauthorized

    try:
        user_id = uuid.UUID(claims["sub"])
    except ValueError as exc:
        raise unauthorized from exc

    user = await get_user_by_id(db, user_id)
    if user is None or claims["ver"] != user.token_version:
        raise unauthorized

    return user


async def revoke_user_tokens(db: AsyncSession, user: User) -> None:
    """Invalidate all previously issued access tokens for the user."""
    await db.execute(
        update(User)
        .where(User.id == user.id)
        .values(token_version=User.token_version + 1)
        .execution_options(synchronize_session=False)
    )
    await db.commit()
    await db.refresh(user)


async def change_user_password(
    db: AsyncSession,
    user: User,
    payload: ChangePasswordRequest,
) -> None:
    """Verify the current password, update the password hash, and revoke existing tokens."""
    if not await asyncio.to_thread(verify_password, payload.current_password, user.password_hash):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Current password is incorrect",
        )
    new_hash = await asyncio.to_thread(hash_password, payload.new_password)
    await db.execute(
        update(User)
        .where(User.id == user.id)
        .values(password_hash=new_hash, token_version=User.token_version + 1)
        .execution_options(synchronize_session=False)
    )
    await db.commit()
    await db.refresh(user)
