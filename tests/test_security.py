import base64
import json
import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from typing import Any

import jwt
import pytest
from httpx import ASGITransport, AsyncClient
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql.dml import Update

from app.applications.models import Application, Event
from app.auth import service as auth_service
from app.core.config import Settings, settings
from app.core.security import (
    TOKEN_AUDIENCE,
    TOKEN_ISSUER,
    TOKEN_TYPE_ACCESS,
    decode_access_token_claims,
)
from app.main import create_app

VALID_SECRET = "1a2b3c4d5e6f708192a3b4c5d6e7f8091a2b3c4d5e6f708192a3b4c5d6e7f809"


def _make_token_claims(**overrides: Any) -> dict[str, Any]:
    now = datetime.now(UTC)
    claims: dict[str, Any] = {
        "sub": str(uuid.uuid4()),
        "iat": now,
        "exp": now + timedelta(minutes=30),
        "typ": TOKEN_TYPE_ACCESS,
        "iss": TOKEN_ISSUER,
        "aud": TOKEN_AUDIENCE,
        "ver": 0,
    }
    claims.update(overrides)
    return claims


def _b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


async def _create_app(
    client: AsyncClient,
    headers: dict[str, str],
    **overrides: object,
) -> dict[str, object]:
    payload: dict[str, object] = {
        "company": "Acme Corp",
        "role": "Backend Engineer",
    }
    payload.update(overrides)
    response = await client.post("/applications", json=payload, headers=headers)
    assert response.status_code == 201, response.text
    return response.json()


# ---------------------------------------------------------------------------
# 1. Settings validation
# ---------------------------------------------------------------------------


def test_settings_rejects_missing_secret_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("SECRET_KEY", raising=False)
    with pytest.raises(ValidationError):
        Settings(_env_file=None)  # type: ignore[call-arg]


@pytest.mark.parametrize(
    "bad_secret",
    [
        "a" * 31,
        "short-key",
        "change-me-" + "x" * 32,
        "CHANGE-ME-" + "x" * 32,
        "dev-only-" + "x" * 32,
        "replace-me-" + "x" * 32,
        "your-secret-" + "x" * 32,
        "placeholder-" + "x" * 32,
    ],
)
def test_settings_rejects_weak_or_placeholder_secret_key(bad_secret: str) -> None:
    with pytest.raises(ValidationError):
        Settings(_env_file=None, SECRET_KEY=bad_secret)


@pytest.mark.parametrize("bad_algorithm", ["none", "RS256", "ES256"])
def test_settings_rejects_disallowed_algorithm(bad_algorithm: str) -> None:
    with pytest.raises(ValidationError):
        Settings(_env_file=None, SECRET_KEY=VALID_SECRET, ALGORITHM=bad_algorithm)  # type: ignore[arg-type]


def test_settings_parses_allowed_hosts_formats() -> None:
    csv_cfg = Settings(
        _env_file=None,
        SECRET_KEY=VALID_SECRET,
        ALLOWED_HOSTS="api.example.com, app.example.com , ",  # type: ignore[arg-type]
    )
    assert csv_cfg.ALLOWED_HOSTS == ["api.example.com", "app.example.com"]

    json_cfg = Settings(
        _env_file=None,
        SECRET_KEY=VALID_SECRET,
        ALLOWED_HOSTS='["one.example", "two.example"]',  # type: ignore[arg-type]
    )
    assert json_cfg.ALLOWED_HOSTS == ["one.example", "two.example"]

    for invalid_hosts in ("", "   ", "[]", 123):
        with pytest.raises(ValidationError):
            Settings(
                _env_file=None,
                SECRET_KEY=VALID_SECRET,
                ALLOWED_HOSTS=invalid_hosts,  # type: ignore[arg-type]
            )


# ---------------------------------------------------------------------------
# 2. JWT claim & algorithm enforcement
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("missing_claim", ["exp", "iat", "sub", "typ", "iss", "aud", "ver"])
def test_jwt_rejects_missing_required_claim(missing_claim: str) -> None:
    claims = _make_token_claims()
    claims.pop(missing_claim)
    token = jwt.encode(claims, settings.SECRET_KEY, algorithm=settings.ALGORITHM)
    assert decode_access_token_claims(token) is None


@pytest.mark.parametrize(
    "overrides",
    [
        {"typ": "refresh"},
        {"ver": True},
        {"ver": -1},
        {"iss": "other-issuer"},
        {"aud": "other-audience"},
        {"sub": ""},
    ],
)
def test_jwt_rejects_invalid_claim_values(overrides: dict[str, Any]) -> None:
    claims = _make_token_claims(**overrides)
    token = jwt.encode(claims, settings.SECRET_KEY, algorithm=settings.ALGORITHM)
    assert decode_access_token_claims(token) is None


def test_jwt_rejects_alg_none() -> None:
    header = _b64url(json.dumps({"alg": "none", "typ": "JWT"}).encode("utf-8"))
    claims = _make_token_claims()
    claims["iat"] = int(claims["iat"].timestamp())
    claims["exp"] = int(claims["exp"].timestamp())
    payload = _b64url(json.dumps(claims).encode("utf-8"))
    unsigned_token = f"{header}.{payload}."
    assert decode_access_token_claims(unsigned_token) is None


# ---------------------------------------------------------------------------
# 3. Token revocation (logout) & password change
# ---------------------------------------------------------------------------


async def test_logout_revokes_existing_token_immediately(
    client: AsyncClient,
    auth_headers: dict[str, str],
) -> None:
    assert (await client.get("/auth/me", headers=auth_headers)).status_code == 200

    logout_resp = await client.post("/auth/logout", headers=auth_headers)
    assert logout_resp.status_code == 204
    assert logout_resp.content == b""

    assert (await client.get("/auth/me", headers=auth_headers)).status_code == 401

    login_resp = await client.post(
        "/auth/login",
        json={"email": "user_a@example.com", "password": "StrongPass123!"},
    )
    assert login_resp.status_code == 200
    new_token = login_resp.json()["access_token"]
    new_claims = decode_access_token_claims(new_token)
    assert new_claims is not None
    assert new_claims["ver"] == 1
    assert (
        await client.get("/auth/me", headers={"Authorization": f"Bearer {new_token}"})
    ).status_code == 200


async def test_change_password_validation_and_token_revocation(
    client: AsyncClient,
    auth_headers: dict[str, str],
) -> None:
    wrong_current = await client.post(
        "/auth/change-password",
        json={"current_password": "WrongPassword!", "new_password": "NewStrongPassword1!"},
        headers=auth_headers,
    )
    assert wrong_current.status_code == 400

    same_password = await client.post(
        "/auth/change-password",
        json={"current_password": "StrongPass123!", "new_password": "StrongPass123!"},
        headers=auth_headers,
    )
    assert same_password.status_code == 422

    short_new = await client.post(
        "/auth/change-password",
        json={"current_password": "StrongPass123!", "new_password": "short"},
        headers=auth_headers,
    )
    assert short_new.status_code == 422

    ok = await client.post(
        "/auth/change-password",
        json={"current_password": "StrongPass123!", "new_password": "NewStrongPassword1!"},
        headers=auth_headers,
    )
    assert ok.status_code == 204

    # Existing JWT is revoked
    assert (await client.get("/auth/me", headers=auth_headers)).status_code == 401

    # Old password fails
    old_login = await client.post(
        "/auth/login",
        json={"email": "user_a@example.com", "password": "StrongPass123!"},
    )
    assert old_login.status_code == 401

    # New password works
    new_login = await client.post(
        "/auth/login",
        json={"email": "user_a@example.com", "password": "NewStrongPassword1!"},
    )
    assert new_login.status_code == 200
    new_token = new_login.json()["access_token"]
    assert (
        await client.get("/auth/me", headers={"Authorization": f"Bearer {new_token}"})
    ).status_code == 200


# ---------------------------------------------------------------------------
# 4. Timing-safe login
# ---------------------------------------------------------------------------


async def test_login_calls_verify_password_for_unknown_email(
    client: AsyncClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[tuple[str, str]] = []
    real_verify = auth_service.verify_password

    def spy_verify(plain: str, hashed: str) -> bool:
        calls.append((plain, hashed))
        return real_verify(plain, hashed)

    monkeypatch.setattr(auth_service, "verify_password", spy_verify)

    response = await client.post(
        "/auth/login",
        json={"email": "nonexistent@example.com", "password": "SomePassword123!"},
    )
    assert response.status_code == 401
    assert len(calls) == 1
    assert calls[0][0] == "SomePassword123!"
    assert calls[0][1] == auth_service._DUMMY_PASSWORD_HASH


# ---------------------------------------------------------------------------
# 5. Rate limiting
# ---------------------------------------------------------------------------


async def test_rate_limit_register(
    client: AsyncClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "RATE_LIMIT_ENABLED", True)
    for idx in range(3):
        resp = await client.post(
            "/auth/register",
            json={"email": f"rl{idx}@example.com", "password": "StrongPassword123!"},
        )
        assert resp.status_code == 201

    limited = await client.post(
        "/auth/register",
        json={"email": "rl3@example.com", "password": "StrongPassword123!"},
    )
    assert limited.status_code == 429
    assert int(limited.headers["Retry-After"]) >= 1


async def test_rate_limit_login_per_ip_and_email(
    client: AsyncClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "RATE_LIMIT_ENABLED", True)
    for _ in range(5):
        resp = await client.post(
            "/auth/login",
            json={"email": "victim@example.com", "password": "WrongPassword!"},
        )
        assert resp.status_code == 401

    limited = await client.post(
        "/auth/login",
        json={"email": "victim@example.com", "password": "WrongPassword!"},
    )
    assert limited.status_code == 429
    assert int(limited.headers["Retry-After"]) >= 1


async def test_rate_limit_change_password(
    client: AsyncClient,
    auth_headers: dict[str, str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "RATE_LIMIT_ENABLED", True)
    for _ in range(5):
        resp = await client.post(
            "/auth/change-password",
            json={"current_password": "WrongPassword!", "new_password": "NewStrongPassword1!"},
            headers=auth_headers,
        )
        assert resp.status_code == 400

    limited = await client.post(
        "/auth/change-password",
        json={"current_password": "WrongPassword!", "new_password": "NewStrongPassword1!"},
        headers=auth_headers,
    )
    assert limited.status_code == 429
    assert int(limited.headers["Retry-After"]) >= 1


# ---------------------------------------------------------------------------
# 6. Strict input validation & extra="forbid"
# ---------------------------------------------------------------------------


async def test_input_bounds_and_date_validation(
    client: AsyncClient,
    auth_headers: dict[str, str],
) -> None:
    created = await _create_app(client, auth_headers)
    app_id = created["id"]

    # Note > 5000 chars
    long_note = "n" * 5001
    assert (
        await client.post(
            "/applications",
            json={"company": "Acme", "role": "SWE", "note": long_note},
            headers=auth_headers,
        )
    ).status_code == 422
    assert (
        await client.patch(
            f"/applications/{app_id}/status",
            json={"status": "interview", "note": long_note},
            headers=auth_headers,
        )
    ).status_code == 422
    assert (
        await client.post(
            f"/applications/{app_id}/events",
            json={"type": "applied", "note": long_note},
            headers=auth_headers,
        )
    ).status_code == 422

    # Pagination bounds
    assert (
        await client.get(f"/applications?page={10**18}", headers=auth_headers)
    ).status_code == 422
    assert (await client.get("/applications?page=10001", headers=auth_headers)).status_code == 422

    # Company query max length
    assert (
        await client.get(
            "/applications",
            params={"company": "c" * 201},
            headers=auth_headers,
        )
    ).status_code == 422

    # date_from > date_to
    today = datetime.now(UTC).date()
    assert (
        await client.get(
            "/applications",
            params={
                "date_from": today.isoformat(),
                "date_to": (today - timedelta(days=1)).isoformat(),
            },
            headers=auth_headers,
        )
    ).status_code == 422

    # applied_at bounds
    assert (
        await client.post(
            "/applications",
            json={
                "company": "Acme",
                "role": "SWE",
                "applied_at": (today + timedelta(days=2)).isoformat(),
            },
            headers=auth_headers,
        )
    ).status_code == 422
    assert (
        await client.post(
            "/applications",
            json={
                "company": "Acme",
                "role": "SWE",
                "applied_at": "1969-12-31",
            },
            headers=auth_headers,
        )
    ).status_code == 422


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("company", "Acme\x00Corp"),
        ("role", "SWE\x00"),
        ("note", "hi\x00there"),
        ("salary_range", "$100k\x00"),
        ("url", "https://example.com/\x00"),
    ],
)
async def test_nul_bytes_rejected_on_application_fields(
    client: AsyncClient,
    auth_headers: dict[str, str],
    field: str,
    value: str,
) -> None:
    payload: dict[str, object] = {"company": "Acme", "role": "SWE"}
    payload[field] = value
    resp = await client.post("/applications", json=payload, headers=auth_headers)
    assert resp.status_code == 422


async def test_nul_bytes_rejected_on_query_and_auth_fields(
    client: AsyncClient,
    auth_headers: dict[str, str],
) -> None:
    assert (
        await client.get(
            "/applications",
            params={"company": "Acme\x00"},
            headers=auth_headers,
        )
    ).status_code == 422
    assert (
        await client.post(
            "/auth/register",
            json={"email": "nul\x00@example.com", "password": "StrongPassword123!"},
        )
    ).status_code == 422
    assert (
        await client.post(
            "/auth/login",
            json={"email": "nul@example.com", "password": "Strong\x00Password123!"},
        )
    ).status_code == 422


@pytest.mark.parametrize(
    ("method", "path", "payload"),
    [
        (
            "POST",
            "/auth/register",
            {"email": "extra@example.com", "password": "StrongPassword123!", "is_admin": True},
        ),
        (
            "POST",
            "/auth/login",
            {"email": "extra@example.com", "password": "StrongPassword123!", "role": "admin"},
        ),
        (
            "POST",
            "/applications",
            {"company": "Acme", "role": "SWE", "user_id": str(uuid.uuid4())},
        ),
        (
            "POST",
            "/applications",
            {"company": "Acme", "role": "SWE", "status": "offer"},
        ),
    ],
)
async def test_extra_fields_forbidden(
    client: AsyncClient,
    auth_headers: dict[str, str],
    method: str,
    path: str,
    payload: dict[str, object],
) -> None:
    resp = await client.request(method, path, json=payload, headers=auth_headers)
    assert resp.status_code == 422


async def test_extra_fields_forbidden_on_update_status_and_event(
    client: AsyncClient,
    auth_headers: dict[str, str],
) -> None:
    created = await _create_app(client, auth_headers)
    app_id = created["id"]

    assert (
        await client.put(
            f"/applications/{app_id}",
            json={"company": "Acme", "role": "SWE", "status": "offer"},
            headers=auth_headers,
        )
    ).status_code == 422
    assert (
        await client.put(
            f"/applications/{app_id}",
            json={"company": "Acme", "role": "SWE", "user_id": str(uuid.uuid4())},
            headers=auth_headers,
        )
    ).status_code == 422
    assert (
        await client.patch(
            f"/applications/{app_id}/status",
            json={"status": "interview", "user_id": str(uuid.uuid4())},
            headers=auth_headers,
        )
    ).status_code == 422
    assert (
        await client.post(
            f"/applications/{app_id}/events",
            json={"type": "applied", "application_id": str(uuid.uuid4())},
            headers=auth_headers,
        )
    ).status_code == 422


# ---------------------------------------------------------------------------
# 7. Sanitized 422 responses
# ---------------------------------------------------------------------------


async def test_validation_error_does_not_echo_sensitive_input(client: AsyncClient) -> None:
    secret_pw = "tiny!"
    response = await client.post(
        "/auth/register",
        json={"email": "leakcheck@example.com", "password": secret_pw},
    )
    assert response.status_code == 422
    assert secret_pw not in response.text
    errors = response.json()["detail"]
    assert isinstance(errors, list) and errors
    for error in errors:
        assert set(error.keys()).issubset({"type", "loc", "msg"})
        assert "input" not in error
        assert "ctx" not in error
        assert "url" not in error


# ---------------------------------------------------------------------------
# 8. Concurrent PATCH /status race -> 409 Conflict
# ---------------------------------------------------------------------------


async def test_concurrent_status_update_returns_409_without_duplicate_event(
    client: AsyncClient,
    auth_headers: dict[str, str],
    db_session: AsyncSession,
) -> None:
    created = await _create_app(client, auth_headers)
    app_id = created["id"]
    app_uuid = uuid.UUID(str(app_id))

    real_execute = db_session.execute

    class _ZeroRowResult:
        rowcount = 0

    async def _simulate_lost_race(statement: Any, *args: Any, **kwargs: Any) -> Any:
        if isinstance(statement, Update):
            return _ZeroRowResult()
        return await real_execute(statement, *args, **kwargs)

    db_session.execute = _simulate_lost_race  # type: ignore[method-assign]
    try:
        resp = await client.patch(
            f"/applications/{app_id}/status",
            json={"status": "interview", "note": "Concurrent attempt"},
            headers=auth_headers,
        )
    finally:
        db_session.execute = real_execute  # type: ignore[method-assign]

    assert resp.status_code == 409

    db_session.expire_all()
    events = (
        (await db_session.execute(select(Event).where(Event.application_id == app_uuid)))
        .scalars()
        .all()
    )
    assert len(events) == 1
    assert (await client.get(f"/applications/{app_id}", headers=auth_headers)).json()[
        "status"
    ] == "applied"


# ---------------------------------------------------------------------------
# 9. Manual event consistency & updated_at bump
# ---------------------------------------------------------------------------


async def test_manual_event_requires_matching_status_and_bumps_updated_at(
    client: AsyncClient,
    auth_headers: dict[str, str],
    db_session: AsyncSession,
) -> None:
    created = await _create_app(client, auth_headers)
    app_id = created["id"]
    app_uuid = uuid.UUID(str(app_id))

    mismatch = await client.post(
        f"/applications/{app_id}/events",
        json={"type": "offer", "note": "Premature offer event"},
        headers=auth_headers,
    )
    assert mismatch.status_code == 400
    events_after_mismatch = await client.get(f"/applications/{app_id}/events", headers=auth_headers)
    assert len(events_after_mismatch.json()) == 1

    # Set updated_at in the past to assert bump deterministically
    old_ts = datetime(2025, 1, 1, 0, 0, 0, tzinfo=UTC)
    app_row = (
        await db_session.execute(select(Application).where(Application.id == app_uuid))
    ).scalar_one()
    app_row.updated_at = old_ts
    await db_session.commit()

    matching = await client.post(
        f"/applications/{app_id}/events",
        json={"type": "applied", "note": "Sent cover letter"},
        headers=auth_headers,
    )
    assert matching.status_code == 201

    refreshed = (await client.get(f"/applications/{app_id}", headers=auth_headers)).json()
    updated_at = datetime.fromisoformat(refreshed["updated_at"])
    if updated_at.tzinfo is None:
        updated_at = updated_at.replace(tzinfo=UTC)
    assert updated_at > old_ts


# ---------------------------------------------------------------------------
# 10. Security headers, prod docs disabled, TrustedHost, MaxBodySize
# ---------------------------------------------------------------------------


async def test_security_headers_present_in_test_env(client: AsyncClient) -> None:
    response = await client.get("/health")
    assert response.status_code == 200
    assert response.headers["X-Content-Type-Options"] == "nosniff"
    assert response.headers["X-Frame-Options"] == "DENY"
    assert response.headers["Referrer-Policy"] == "no-referrer"
    assert response.headers["Cache-Control"] == "no-store"
    assert response.headers["Permissions-Policy"] == "geolocation=(), microphone=(), camera=()"
    assert "Strict-Transport-Security" not in response.headers


async def test_prod_app_disables_docs_and_sets_hsts() -> None:
    prod_settings = Settings(
        _env_file=None,
        ENV="prod",
        SECRET_KEY=VALID_SECRET,
        ALLOWED_HOSTS=["api.example.com"],
    )
    prod_app = create_app(app_settings=prod_settings)
    transport = ASGITransport(app=prod_app)
    async with AsyncClient(transport=transport, base_url="https://api.example.com") as prod_client:
        health = await prod_client.get("/health")
        assert health.status_code == 200
        assert (
            health.headers["Strict-Transport-Security"]
            == "max-age=31536000; includeSubDomains"
        )
        assert (await prod_client.get("/docs")).status_code == 404
        assert (await prod_client.get("/redoc")).status_code == 404
        assert (await prod_client.get("/openapi.json")).status_code == 404


async def test_trusted_host_rejects_evil_host(client: AsyncClient) -> None:
    response = await client.get("/health", headers={"Host": "evil.example"})
    assert response.status_code == 400


async def test_max_body_size_rejects_oversized_content_length_and_chunked_body() -> None:
    small_settings = Settings(
        _env_file=None,
        ENV="test",
        SECRET_KEY=VALID_SECRET,
        ALLOWED_HOSTS=["testserver"],
        MAX_REQUEST_BODY_BYTES=1024,
    )
    small_app = create_app(app_settings=small_settings)
    transport = ASGITransport(app=small_app)

    async with AsyncClient(transport=transport, base_url="http://testserver") as small_client:
        # Sized body exceeding limit
        sized_resp = await small_client.post(
            "/auth/register",
            content=b"x" * 2048,
            headers={"Content-Type": "application/json"},
        )
        assert sized_resp.status_code == 413

        # Invalid Content-Length header
        invalid_cl = await small_client.post(
            "/auth/register",
            content=b"{}",
            headers={"Content-Type": "application/json", "Content-Length": "not-a-number"},
        )
        assert invalid_cl.status_code == 400

        # Negative Content-Length header
        negative_cl = await small_client.post(
            "/auth/register",
            content=b"{}",
            headers={"Content-Type": "application/json", "Content-Length": "-5"},
        )
        assert negative_cl.status_code == 400

        # Chunked/streamed body without Content-Length exceeding limit
        async def chunk_stream() -> AsyncIterator[bytes]:
            yield b"a" * 600
            yield b"b" * 600

        chunked_resp = await small_client.post(
            "/auth/register",
            content=chunk_stream(),
            headers={"Content-Type": "application/json"},
        )
        assert chunked_resp.status_code == 413
