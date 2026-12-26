# HireTrack API

<p align="center">
  <a href="https://github.com/GorkemKK/hiretrack-api/actions/workflows/ci.yml"><img alt="CI" src="https://github.com/GorkemKK/hiretrack-api/actions/workflows/ci.yml/badge.svg?branch=main"></a>
  <img alt="Python 3.11+" src="https://img.shields.io/badge/Python-3.11%2B-3776AB?logo=python&logoColor=white">
  <img alt="FastAPI" src="https://img.shields.io/badge/FastAPI-0.115%2B-009688?logo=fastapi&logoColor=white">
  <img alt="PostgreSQL 16" src="https://img.shields.io/badge/PostgreSQL-16-4169E1?logo=postgresql&logoColor=white">
  <img alt="Streamlit" src="https://img.shields.io/badge/Streamlit-1.69-FF4B4B?logo=streamlit&logoColor=white">
  <img alt="Docker Compose" src="https://img.shields.io/badge/Docker-Compose-2496ED?logo=docker&logoColor=white">
  <br>
  <img alt="Tests 123 passed" src="https://img.shields.io/badge/Tests-123%20passed-2EA44F?logo=pytest&logoColor=white">
  <img alt="Coverage 97%" src="https://img.shields.io/badge/Coverage-97%25-2EA44F">
  <img alt="Ruff + Bandit" src="https://img.shields.io/badge/Linter-Ruff%20%2B%20Bandit-111111?logo=ruff&logoColor=FFDE4A">
  <a href="LICENSE"><img alt="License MIT" src="https://img.shields.io/badge/License-MIT-brightgreen"></a>
  <a href="https://github.com/GorkemKK/hiretrack-api/pulls"><img alt="PRs welcome" src="https://img.shields.io/badge/PRs-welcome-E6B800"></a>
  <a href="https://github.com/GorkemKK/hiretrack-api/stargazers"><img alt="GitHub Stars" src="https://img.shields.io/github/stars/GorkemKK/hiretrack-api?style=social"></a>
</p>

A full-stack job application tracking backend built with **FastAPI**, **PostgreSQL**, and async **SQLAlchemy 2**, paired with a lightweight **Streamlit** dashboard. Supports hardened JWT authentication with server-side revocation, strict per-user ownership isolation, validated status transitions with atomic concurrency protection, filtered pagination, and summary analytics.

## Tech Stack

| Layer | Technologies |
| :--- | :--- |
| **API** | FastAPI, Pydantic v2, `pydantic-settings`, Uvicorn |
| **Database & Migrations** | PostgreSQL 16 (`asyncpg`), SQLAlchemy 2 (async), Alembic |
| **Authentication & Security** | `pwdlib[argon2]` password hashing, PyJWT (`HS256`/`HS384`/`HS512` bearer tokens with `token_version` revocation), rate limiting, security headers middleware |
| **Dashboard** | Streamlit, HTTPX, pandas |
| **Testing & Quality** | Pytest, `pytest-asyncio`, `pytest-cov`, HTTPX, `aiosqlite`, Ruff (including Bandit `S` rules), `pip-audit` |
| **Infrastructure & CI** | Hardened Docker & Docker Compose, GitHub Actions (SHA-pinned) |

## Architecture

```mermaid
flowchart LR
    Client["Browser / REST Client (localhost)"]
    Dashboard["Streamlit Dashboard (127.0.0.1:8501)"]
    API["FastAPI Backend (127.0.0.1:8000)"]
    Migrate["One-Shot Migrate Job (alembic upgrade head)"]
    DB[("PostgreSQL 16 (internal only)")]

    Client --> Dashboard
    Client --> API
    Dashboard -->|"HTTP + Bearer JWT"| API
    Migrate -->|"alembic upgrade head"| DB
    API -->|"asyncpg / SQLAlchemy 2"| DB
```

When running via Docker Compose:

1. `db` starts PostgreSQL 16 (digest-pinned `postgres:16-alpine`, `read_only: true` with `/tmp` and `/var/run/postgresql` `tmpfs`) on the internal-only `backend` network (no host port is published) and passes its `pg_isready` healthcheck.
2. `migrate` (a dedicated one-shot container with `restart: "no"` on `backend` only) runs `alembic upgrade head` against `db` and exits cleanly.
3. `api` starts only after `migrate` succeeds (`condition: service_completed_successfully`), bridges the `frontend` and `backend` networks, serves pure Uvicorn on `127.0.0.1:8000`, and passes its `/health` check.
4. `dashboard` starts after `api` is healthy, attaches only to the `frontend` network (isolated from `db:5432`), and binds to `127.0.0.1:8501`.

**Environment mode:** Docker Compose defaults `ENV` to `dev` for convenient local startup (keeping Swagger UI at `/docs` enabled). Set `ENV=prod` in `.env` or your deployment environment for production so OpenAPI docs are disabled and `Strict-Transport-Security` is enabled.

## Quick Start (Docker Compose)

1. Copy `.env.example` to `.env`:

   ```bash
   # macOS / Linux / Git Bash
   cp .env.example .env
   ```

   ```powershell
   # Windows PowerShell
   Copy-Item .env.example .env
   ```

2. Populate the **required** `SECRET_KEY` (>= 32 UTF-8 bytes, no placeholder text) and `POSTGRES_PASSWORD` values in `.env`. Generate strong random values with:

   ```bash
   # macOS / Linux / Git Bash
   openssl rand -hex 32   # SECRET_KEY
   openssl rand -hex 16   # POSTGRES_PASSWORD
   ```

   ```powershell
   # Windows PowerShell
   python -c "import secrets; print(secrets.token_hex(32))"   # SECRET_KEY
   python -c "import secrets; print(secrets.token_hex(16))"   # POSTGRES_PASSWORD
   ```

   Update `DATABASE_URL` in `.env` with the same `POSTGRES_PASSWORD` (use URL-safe hex/alphanumeric characters, avoiding `@:/%#?`) when running Alembic or Uvicorn directly on your host. Compose fails fast if either `SECRET_KEY` or `POSTGRES_PASSWORD` is unset.

3. Build and start the stack:

   ```bash
   docker compose up --build
   ```

4. Open the services (bound to loopback only):

| Service | URL |
| :--- | :--- |
| **API Swagger UI** | <http://127.0.0.1:8000/docs> (disabled when `ENV=prod`) |
| **API Health Check** | <http://127.0.0.1:8000/health> |
| **Streamlit Dashboard** | <http://127.0.0.1:8501> |

Stop everything with `docker compose down` (add `-v` to also remove the `postgres_data` volume).

## Local Development

Requires **Python 3.11+** (3.13 recommended) and a running PostgreSQL instance matching `DATABASE_URL` in `.env`. `DATABASE_URL` is **required** whenever running outside Docker Compose (e.g., local development, Alembic, or CI tests).

### Setup

```powershell
# Windows PowerShell
Copy-Item .env.example .env
# Edit .env to set SECRET_KEY, POSTGRES_PASSWORD, and DATABASE_URL
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[dev]"
.\.venv\Scripts\alembic.exe upgrade head
.\.venv\Scripts\uvicorn.exe app.main:app --reload
```

```bash
# macOS / Linux
cp .env.example .env
# Edit .env to set SECRET_KEY, POSTGRES_PASSWORD, and DATABASE_URL
python -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
alembic upgrade head
uvicorn app.main:app --reload
```

### Lint & Tests

Tests run against an isolated in-memory SQLite database (`aiosqlite`) with foreign keys enabled (`PRAGMA foreign_keys=ON`), so no running PostgreSQL server is needed for the test suite.

```powershell
# Windows PowerShell
.\.venv\Scripts\ruff.exe check .
.\.venv\Scripts\pytest.exe --cov=app --cov-report=term-missing --cov-fail-under=85
```

```bash
# macOS / Linux
ruff check .
pytest --cov=app --cov-report=term-missing --cov-fail-under=85
```

## API Overview

| Method | Path | Auth | Status | Description |
| :--- | :--- | :---: | :---: | :--- |
| `GET` | `/health` | No | `200` | Service health check (`{"status": "ok"}`) |
| `POST` | `/auth/register` | No | `201` | Register a user (`email`, `password` 8-128 chars; rate-limited 3/60s per IP) |
| `POST` | `/auth/login` | No | `200` | Authenticate and return `{access_token, token_type, expires_in}` (rate-limited 5/60s IP+email, 20/60s IP) |
| `GET` | `/auth/me` | Yes | `200` | Return the currently authenticated user |
| `POST` | `/auth/logout` | Yes | `204` | Revoke all active access tokens for the authenticated user (`token_version++`) |
| `POST` | `/auth/change-password` | Yes | `204` | Change password and revoke all existing tokens (rate-limited 5/60s per user) |
| `GET` | `/applications` | Yes | `200` | List applications (`status`, `company`, `date_from`, `date_to`, `page`, `page_size`) |
| `POST` | `/applications` | Yes | `201` | Create application (defaults to `applied` and records initial event) |
| `GET` | `/applications/{application_id}` | Yes | `200` | Retrieve a single application |
| `PUT` | `/applications/{application_id}` | Yes | `200` | Update application metadata (unknown fields such as `status` return `422`) |
| `DELETE` | `/applications/{application_id}` | Yes | `204` | Delete an application and cascade-delete its events |
| `PATCH` | `/applications/{application_id}/status` | Yes | `200` | Atomically transition status (validated; returns `409` on concurrent race) and record event |
| `POST` | `/applications/{application_id}/events` | Yes | `201` | Add a manual timeline event (`type` must match current status; bumps `updated_at`) |
| `GET` | `/applications/{application_id}/events` | Yes | `200` | List timeline events ordered newest first |
| `GET` | `/stats/summary` | Yes | `200` | Total count, counts per status (all 6 keys), and last 7 UTC days |

### Access Control & Ownership Isolation

**Unauthenticated or revoked requests** (missing, non-Bearer, invalid, expired, or pre-logout/pre-password-change tokens) to any protected endpoint return **`401 Unauthorized`**.

**Ownership isolation** is strictly enforced on every query: attempting to read, update, delete, transition, or manage events on another user's application (or a nonexistent ID) returns **`404 Not Found`**.

### Allowed Status Transitions

All new applications start with status `applied`. Status changes must go through `PATCH /applications/{application_id}/status` and follow this state machine (invalid, same-status, or transitions from terminal states return **`400 Bad Request`**; concurrent status updates return **`409 Conflict`**):

| Current Status | Allowed Next Statuses |
| :--- | :--- |
| `applied` | `interview`, `technical`, `offer`, `rejected`, `ghosted` |
| `interview` | `technical`, `offer`, `rejected`, `ghosted` |
| `technical` | `interview`, `offer`, `rejected`, `ghosted` |
| `offer` | `rejected` |
| `rejected` | *(terminal)* |
| `ghosted` | *(terminal)* |

## Manual API Testing (`requests.http`)

A ready-to-use [`requests.http`](requests.http) file is included in the repository root for **VS Code REST Client** and **Thunder Client**. It covers the full flow end-to-end, including an unauthenticated `401` check, registration, login with automatic `@token` capture, CRUD operations, filtering/pagination, status transitions, timeline events, summary stats, password change, and logout.

## Project Structure

| Path | Purpose |
| :--- | :--- |
| `alembic/` | Async Alembic setup & migrations |
| `app/core/` | Settings, logging, async DB session, Argon2/JWT security, rate limiter |
| `app/auth/` | User model, schemas, auth service, `/auth` routes |
| `app/applications/` | Application/Event models, schemas, service, `/applications` & `/stats` routes |
| `app/main.py` | FastAPI app factory, security middlewares, exception handlers |
| `dashboard/` | Streamlit frontend + its own Dockerfile & requirements |
| `tests/` | Async Pytest suite (auth, CRUD, isolation, stats, security) |
| `.github/workflows/ci.yml` | Lint/test/audit, Postgres migrations, and Docker builds |
| `docker-compose.yml` | Hardened PostgreSQL 16 + migrate + FastAPI + Streamlit stack |
| `Dockerfile` | Non-root runtime API image with `HEALTHCHECK` |
| `requests.http` | Interactive HTTP client collection |

## Security Hardening

| Area | Details |
| :--- | :--- |
| **Secrets & configuration** | `SECRET_KEY` (>= 32 UTF-8 bytes) is mandatory with placeholder substrings rejected at startup, and `DATABASE_URL` is required outside Docker Compose (Compose constructs it from `POSTGRES_*` and defaults `ENV` to `dev`; set `ENV=prod` in production). `docker-compose.yml` requires both `SECRET_KEY` and `POSTGRES_PASSWORD` (URL-safe characters recommended). `.env` is excluded by both `.gitignore` and `.dockerignore`. |
| **JWT claims & revocation** | Access tokens enforce `sub`, `iat`, `exp`, `typ="access"`, `iss="hiretrack-api"`, `aud="hiretrack-api"`, and integer `ver` matched against `users.token_version` so `POST /auth/logout` and `POST /auth/change-password` immediately invalidate all prior tokens. |
| **Timing-safe login & rate limiting** | Login performs password verification even when the email does not exist to mitigate user enumeration. Per-IP and per-account rate limits protect `/auth/register`, `/auth/login`, and `/auth/change-password`. |
| **Strict validation & sanitized errors** | Request schemas reject unknown fields (`extra="forbid"`), NUL bytes, oversized notes/queries, invalid date bounds, and out-of-range pagination. Validation (`422`) responses strip `input`, `ctx`, and `url` fields so sensitive inputs are never echoed back. |
| **HTTP hardening** | `TrustedHostMiddleware`, `MaxBodySizeMiddleware` (returning `413` on oversized sized or chunked payloads), and `SecurityHeadersMiddleware` (`X-Content-Type-Options`, `X-Frame-Options`, `Referrer-Policy`, `Cache-Control`, `Permissions-Policy`, plus `Strict-Transport-Security` in `ENV=prod`). OpenAPI docs (`/docs`, `/redoc`, `/openapi.json`) are disabled when `ENV=prod`. |
| **Container hardening** | Digest-pinned base images (`python:3.13-slim`, `postgres:16-alpine`), non-root `app` user (`1001:1001`) with `root:app`-owned `/app` and `HOME=/tmp`, pure runtime API image with dedicated one-shot `migrate` job, `read_only: true` across services (including `db`, with `/tmp` and `/var/run/postgresql` `tmpfs`), `cap_drop: ["ALL"]` (minimal `cap_add` on `db` only), `security_opt: ["no-new-privileges:true"]`, CPU/memory/`pids_limit` bounds, `json-file` log rotation, segmented `frontend`/`backend` (`internal: true`) networks isolating `dashboard` from `db`, and loopback-only host bindings (`127.0.0.1:8000`, `127.0.0.1:8501`). |
| **Production deployment note** | Terminate TLS at a reverse proxy (e.g., Nginx, Caddy, or Traefik) in front of the API and dashboard, and consider storing session tokens in `HttpOnly`, `Secure`, `SameSite=Lax`/`Strict` cookies at the proxy/frontend boundary for browser-facing deployments. |

## CI Pipeline

The GitHub Actions workflow ([`.github/workflows/ci.yml`](.github/workflows/ci.yml)) runs with least-privilege `permissions: { contents: read }`, SHA-pinned actions, and an ephemeral per-run `SECRET_KEY`:

1. **`lint-and-test`**: Runs `ruff check .` (including Bandit `S` security rules), `pytest --cov=app --cov-report=term-missing --cov-fail-under=85` (with `DATABASE_URL=sqlite+aiosqlite:///:memory:`), and pinned `pip-audit` checks on both the API (`--skip-editable`) and dashboard (`-r dashboard/requirements.txt`).
2. **`postgres-migrations`**: Spins up a digest-pinned `postgres:16-alpine` service container and runs both `alembic upgrade head` and `alembic check`.
3. **`docker-build`**: Depends on both upstream jobs and unconditionally builds both the API (`Dockerfile`) and dashboard (`./dashboard/Dockerfile`) images.

## Demo

### Streamlit Dashboard (TextHyper Theme)

![HireTrack Dashboard](docs/dashboard.png)

### FastAPI Swagger UI

![FastAPI Swagger UI](docs/swagger-ui.png)

## License

This project is licensed under the [MIT License](LICENSE).
