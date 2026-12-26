import uuid
from datetime import UTC, datetime, timedelta

import jwt
import pytest
from httpx import AsyncClient
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth import router as auth_router
from app.auth import service as auth_service
from app.core.config import settings
from app.core.security import (
    TOKEN_AUDIENCE,
    TOKEN_ISSUER,
    TOKEN_TYPE_ACCESS,
    create_access_token,
    decode_access_token,
)


def test_get_current_user_reexported_from_router() -> None:
    assert auth_router.get_current_user is auth_service.get_current_user


async def test_register_success_normalizes_email_and_hides_password(client: AsyncClient) -> None:
    response = await client.post(
        "/auth/register",
        json={"email": "  Alice.Smith@Example.COM  ", "password": "StrongPassword123!"},
    )
    assert response.status_code == 201
    data = response.json()
    assert data["email"] == "alice.smith@example.com"
    assert uuid.UUID(data["id"])
    assert "created_at" in data
    assert "password" not in data
    assert "password_hash" not in data


async def test_register_duplicate_email_returns_409(client: AsyncClient) -> None:
    first = await client.post(
        "/auth/register",
        json={"email": "dup@example.com", "password": "StrongPassword123!"},
    )
    assert first.status_code == 201

    second = await client.post(
        "/auth/register",
        json={"email": "DUP@EXAMPLE.COM", "password": "AnotherPassword123!"},
    )
    assert second.status_code == 409
    assert second.json()["detail"] == "Email already registered"


async def test_register_integrity_error_returns_409(
    client: AsyncClient,
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def _always_none(_db: AsyncSession, _email: str) -> None:
        return None

    async def _raise_integrity() -> None:
        raise IntegrityError("INSERT INTO users ...", {}, Exception("UNIQUE constraint failed"))

    monkeypatch.setattr(auth_service, "get_user_by_email", _always_none)
    monkeypatch.setattr(db_session, "commit", _raise_integrity)

    response = await client.post(
        "/auth/register",
        json={"email": "race@example.com", "password": "StrongPassword123!"},
    )
    assert response.status_code == 409
    assert response.json()["detail"] == "Email already registered"


@pytest.mark.parametrize(
    "payload",
    [
        {"email": "not-an-email", "password": "StrongPassword123!"},
        {"email": 12345, "password": "StrongPassword123!"},
        {"email": "short@example.com", "password": "short"},
        {"email": "missing-pw@example.com"},
        {"password": "StrongPassword123!"},
    ],
)
async def test_register_validation_errors_return_422(
    client: AsyncClient,
    payload: dict[str, object],
) -> None:
    response = await client.post("/auth/register", json=payload)
    assert response.status_code == 422


async def test_login_success_returns_bearer_jwt_with_matching_sub(client: AsyncClient) -> None:
    register_resp = await client.post(
        "/auth/register",
        json={"email": "bob@example.com", "password": "StrongPassword123!"},
    )
    assert register_resp.status_code == 201
    user_id = register_resp.json()["id"]

    login_resp = await client.post(
        "/auth/login",
        json={"email": "  BOB@Example.com ", "password": "StrongPassword123!"},
    )
    assert login_resp.status_code == 200
    body = login_resp.json()
    assert body["token_type"] == "bearer"
    assert body["expires_in"] == settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60
    token = body["access_token"]
    assert decode_access_token(token) == user_id

    claims = jwt.decode(
        token,
        settings.SECRET_KEY,
        algorithms=[settings.ALGORITHM],
        issuer=TOKEN_ISSUER,
        audience=TOKEN_AUDIENCE,
    )
    assert claims["sub"] == user_id
    assert claims["typ"] == TOKEN_TYPE_ACCESS
    assert claims["iss"] == TOKEN_ISSUER
    assert claims["aud"] == TOKEN_AUDIENCE
    assert claims["ver"] == 0
    assert "iat" in claims
    assert "exp" in claims


async def test_login_wrong_password_returns_401(client: AsyncClient) -> None:
    await client.post(
        "/auth/register",
        json={"email": "carol@example.com", "password": "StrongPassword123!"},
    )
    response = await client.post(
        "/auth/login",
        json={"email": "carol@example.com", "password": "WrongPassword!"},
    )
    assert response.status_code == 401
    assert response.headers.get("www-authenticate") == "Bearer"


async def test_login_unknown_email_returns_401(client: AsyncClient) -> None:
    response = await client.post(
        "/auth/login",
        json={"email": "ghost@example.com", "password": "StrongPassword123!"},
    )
    assert response.status_code == 401
    assert response.headers.get("www-authenticate") == "Bearer"


async def test_auth_me_with_valid_token(client: AsyncClient) -> None:
    register_resp = await client.post(
        "/auth/register",
        json={"email": "me@example.com", "password": "StrongPassword123!"},
    )
    user = register_resp.json()
    login_resp = await client.post(
        "/auth/login",
        json={"email": "me@example.com", "password": "StrongPassword123!"},
    )
    token = login_resp.json()["access_token"]

    response = await client.get("/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert response.status_code == 200
    data = response.json()
    assert data["id"] == user["id"]
    assert data["email"] == "me@example.com"
    assert "password_hash" not in data


async def test_auth_me_missing_token_returns_401(client: AsyncClient) -> None:
    response = await client.get("/auth/me")
    assert response.status_code == 401
    assert response.headers.get("www-authenticate") == "Bearer"


@pytest.mark.parametrize(
    "header_value",
    [
        "Bearer invalid.jwt.token",
        "Basic dXNlcjpwYXNz",
        "Bearer ",
        "just-a-raw-token",
    ],
)
async def test_auth_me_malformed_or_invalid_header_returns_401(
    client: AsyncClient,
    header_value: str,
) -> None:
    response = await client.get("/auth/me", headers={"Authorization": header_value})
    assert response.status_code == 401
    assert response.headers.get("www-authenticate") == "Bearer"


async def test_auth_me_expired_token_returns_401(client: AsyncClient) -> None:
    register_resp = await client.post(
        "/auth/register",
        json={"email": "expired@example.com", "password": "StrongPassword123!"},
    )
    user_id = register_resp.json()["id"]
    expired_token = create_access_token(user_id, expires_minutes=-5)

    response = await client.get("/auth/me", headers={"Authorization": f"Bearer {expired_token}"})
    assert response.status_code == 401


async def test_auth_me_wrong_signature_returns_401(client: AsyncClient) -> None:
    now = datetime.now(UTC)
    forged_token = jwt.encode(
        {
            "sub": str(uuid.uuid4()),
            "iat": now,
            "exp": now + timedelta(minutes=30),
            "typ": TOKEN_TYPE_ACCESS,
            "iss": TOKEN_ISSUER,
            "aud": TOKEN_AUDIENCE,
            "ver": 0,
        },
        "9f8e7d6c5b4a39281706f5e4d3c2b1a09f8e7d6c5b4a39281706f5e4d3c2b1a0",
        algorithm="HS256",
    )
    response = await client.get("/auth/me", headers={"Authorization": f"Bearer {forged_token}"})
    assert response.status_code == 401


async def test_auth_me_non_uuid_sub_returns_401(client: AsyncClient) -> None:
    token = create_access_token("not-a-valid-uuid")
    response = await client.get("/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert response.status_code == 401


async def test_auth_me_missing_user_uuid_returns_401(client: AsyncClient) -> None:
    token = create_access_token(str(uuid.uuid4()))
    response = await client.get("/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert response.status_code == 401
