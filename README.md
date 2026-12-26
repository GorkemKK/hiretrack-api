# Job Tracker API

A full-stack job application tracking backend built with **FastAPI**, **PostgreSQL**, and async **SQLAlchemy 2**, paired with a lightweight **Streamlit** dashboard. Supports JWT authentication, strict per-user ownership isolation, validated status transitions with automatic timeline events, filtered pagination, and summary analytics.

## Tech Stack

- **API**: FastAPI, Pydantic v2, `pydantic-settings`, Uvicorn
- **Database & Migrations**: PostgreSQL 16 (`asyncpg`), SQLAlchemy 2 (async), Alembic
- **Authentication & Security**: `pwdlib[argon2]` password hashing, PyJWT (`HS256` bearer tokens)
- **Dashboard**: Streamlit, HTTPX, pandas
- **Testing & Quality**: Pytest, `pytest-asyncio`, `pytest-cov`, HTTPX, `aiosqlite`, Ruff
- **Infrastructure & CI**: Docker, Docker Compose, GitHub Actions

## Architecture

```mermaid
flowchart LR
    Client["Browser / REST Client"]
    Dashboard["Streamlit Dashboard (:8501)"]
    API["FastAPI Backend (:8000)"]
    Alembic["Alembic Migrations"]
    DB[("PostgreSQL 16 (:5432)")]

    Client --> Dashboard
    Client --> API
    Dashboard -->|"HTTP + Bearer JWT"| API
    Alembic -->|"alembic upgrade head"| DB
    API -->|"asyncpg / SQLAlchemy 2"| DB
```

When running via Docker Compose, the `api` container waits for `db` to pass its `pg_isready` healthcheck, runs `alembic upgrade head` automatically, and starts Uvicorn on port `8000`. The `dashboard` container waits for `api` to become healthy before serving on port `8501`.

## Quick Start (Docker Compose)

1. Copy the example environment file:

   ```bash
   # macOS / Linux / Git Bash
   cp .env.example .env
   ```

   ```powershell
   # Windows PowerShell
   Copy-Item .env.example .env
   ```

   > Replace `SECRET_KEY` in `.env` with a strong random secret of at least 32 characters before deploying anywhere outside local development.

2. Build and start PostgreSQL, the API, and the dashboard:

   ```bash
   docker compose up --build
   ```

3. Open the services:

   - **API Swagger UI**: <http://localhost:8000/docs>
   - **API Health Check**: <http://localhost:8000/health>
   - **Streamlit Dashboard**: <http://localhost:8501>

Stop everything with `docker compose down` (add `-v` to also remove the `postgres_data` volume).

## Local Development

Requires **Python 3.11+** (3.13 recommended) and a running PostgreSQL instance matching `DATABASE_URL` in `.env`.

### Setup

```powershell
# Windows PowerShell
Copy-Item .env.example .env
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[dev]"
.\.venv\Scripts\alembic.exe upgrade head
.\.venv\Scripts\uvicorn.exe app.main:app --reload
```

```bash
# macOS / Linux
cp .env.example .env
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
.\.venv\Scripts\pytest.exe --cov=app --cov-report=term-missing
```

```bash
# macOS / Linux
ruff check .
pytest --cov=app --cov-report=term-missing
```

## API Overview

| Method | Path | Auth | Status | Description |
| :--- | :--- | :---: | :---: | :--- |
| `GET` | `/health` | No | `200` | Service health check (`{"status": "ok"}`) |
| `POST` | `/auth/register` | No | `201` | Register a user (`email`, `password` min 8 chars) |
| `POST` | `/auth/login` | No | `200` | Authenticate and return a Bearer JWT |
| `GET` | `/auth/me` | Yes | `200` | Return the currently authenticated user |
| `GET` | `/applications` | Yes | `200` | List applications (`status`, `company`, `date_from`, `date_to`, `page`, `page_size`) |
| `POST` | `/applications` | Yes | `201` | Create application (defaults to `applied` and records initial event) |
| `GET` | `/applications/{application_id}` | Yes | `200` | Retrieve a single application |
| `PUT` | `/applications/{application_id}` | Yes | `200` | Update application metadata (does **not** change `status`) |
| `DELETE` | `/applications/{application_id}` | Yes | `204` | Delete an application and cascade-delete its events |
| `PATCH` | `/applications/{application_id}/status` | Yes | `200` | Transition status (validated) and record a timeline event |
| `POST` | `/applications/{application_id}/events` | Yes | `201` | Add a manual timeline event |
| `GET` | `/applications/{application_id}/events` | Yes | `200` | List timeline events ordered newest first |
| `GET` | `/stats/summary` | Yes | `200` | Total count, counts per status (all 6 keys), and last 7 UTC days |

### Access Control & Ownership Isolation

- **Unauthenticated requests** (missing, non-Bearer, invalid, or expired token) to any protected endpoint return **`401 Unauthorized`**.
- **Ownership isolation** is strictly enforced on every query: attempting to read, update, delete, transition, or manage events on another user's application (or a nonexistent ID) returns **`404 Not Found`**.

### Allowed Status Transitions

All new applications start with status `applied`. Status changes must go through `PATCH /applications/{application_id}/status` and follow this state machine (invalid, same-status, or transitions from terminal states return **`400 Bad Request`**):

| Current Status | Allowed Next Statuses |
| :--- | :--- |
| `applied` | `interview`, `technical`, `offer`, `rejected`, `ghosted` |
| `interview` | `technical`, `offer`, `rejected`, `ghosted` |
| `technical` | `interview`, `offer`, `rejected`, `ghosted` |
| `offer` | `rejected` |
| `rejected` | *(terminal)* |
| `ghosted` | *(terminal)* |

## Manual API Testing (`requests.http`)

A ready-to-use [`requests.http`](requests.http) file is included in the repository root for **VS Code REST Client** and **Thunder Client**. It covers the full flow end-to-end—including an unauthenticated `401` check, registration, login with automatic `@token` capture, CRUD operations, filtering/pagination, status transitions, timeline events, and summary stats.

## Project Structure

```text
job-tracker-api/
├── alembic/                 # Async Alembic setup & 0001_initial_schema migration
├── app/
│   ├── core/                # Settings, logging, async DB session, Argon2/JWT security
│   ├── auth/                # User model, schemas, auth service, /auth routes
│   ├── applications/        # Application/Event models, schemas, service, /applications & /stats routes
│   └── main.py              # FastAPI app, exception handlers, router registration
├── dashboard/               # Streamlit frontend + its own Dockerfile & requirements
├── tests/                   # Async Pytest suite (auth, CRUD, isolation, stats)
├── .github/workflows/ci.yml # Lint, test/coverage, and Docker build workflow
├── docker-compose.yml       # PostgreSQL 16 + FastAPI + Streamlit stack
├── Dockerfile               # Non-root production-style API image
└── requests.http            # Interactive HTTP client collection
```

## Demo

<!-- Replace the placeholder below with your own screenshot or GIF (e.g., docs/demo.gif) -->

> _Add a screenshot or GIF of the Streamlit dashboard and Swagger UI here._
>
> ```markdown
> ![Job Tracker Dashboard Demo](docs/demo.gif)
> ```

## Security Notes

- **No real secrets are committed** to this repository. `.env.example`, `docker-compose.yml`, and `.github/workflows/ci.yml` use placeholder development/CI defaults only.
- `.env` is listed in `.gitignore` and `.dockerignore`—never commit real credentials or signing keys.
- In production, supply a cryptographically random `SECRET_KEY` (32+ bytes), strong PostgreSQL credentials, and terminate TLS in front of the API and dashboard.
