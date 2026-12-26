from datetime import UTC, datetime, timedelta
from typing import Any

import jwt
from pwdlib import PasswordHash

from app.core.config import settings

TOKEN_ISSUER = "job-tracker-api"  # noqa: S105
TOKEN_AUDIENCE = "job-tracker-api"  # noqa: S105
TOKEN_TYPE_ACCESS = "access"  # noqa: S105

password_hash = PasswordHash.recommended()


def hash_password(password: str) -> str:
    """Hash a plaintext password using Argon2."""
    return password_hash.hash(password)


def verify_password(plain: str, hashed: str) -> bool:
    """Verify a plaintext password against a stored hash."""
    return password_hash.verify(plain, hashed)


def create_access_token(
    subject: str,
    token_version: int = 0,
    expires_minutes: int | None = None,
) -> str:
    """Create a signed JWT access token for the given subject."""
    minutes = (
        expires_minutes if expires_minutes is not None else settings.ACCESS_TOKEN_EXPIRE_MINUTES
    )
    now = datetime.now(UTC)
    payload = {
        "sub": subject,
        "iat": now,
        "exp": now + timedelta(minutes=minutes),
        "typ": TOKEN_TYPE_ACCESS,
        "iss": TOKEN_ISSUER,
        "aud": TOKEN_AUDIENCE,
        "ver": token_version,
    }
    return jwt.encode(payload, settings.SECRET_KEY, algorithm=settings.ALGORITHM)


def decode_access_token_claims(token: str) -> dict[str, Any] | None:
    """Decode and strictly validate a JWT access token, returning claims or None."""
    try:
        payload = jwt.decode(
            token,
            settings.SECRET_KEY,
            algorithms=[settings.ALGORITHM],
            issuer=TOKEN_ISSUER,
            audience=TOKEN_AUDIENCE,
            options={"require": ["exp", "iat", "sub", "typ", "iss", "aud", "ver"]},
        )
    except jwt.InvalidTokenError:
        return None

    if payload.get("typ") != TOKEN_TYPE_ACCESS:
        return None

    subject = payload.get("sub")
    if not isinstance(subject, str) or not subject:
        return None

    ver = payload.get("ver")
    if not isinstance(ver, int) or isinstance(ver, bool) or ver < 0:
        return None

    return payload


def decode_access_token(token: str) -> str | None:
    """Decode and validate a JWT access token, returning the subject or None."""
    claims = decode_access_token_claims(token)
    if claims is None:
        return None
    return claims["sub"]
