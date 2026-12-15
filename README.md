# DataStraw Smart Roster

React, Vite, TypeScript, Tailwind CSS, FastAPI, SQLAlchemy 2, and Alembic starter. The authenticated dashboard is still the Phase 1 shell; scheduling, management screens, and roster optimization are not implemented yet.

## Prerequisites

- Python 3.10+
- Node.js 20.19+ (or 22.12+) and npm for the frontend
- PostgreSQL for production. Local development defaults to SQLite.

## Backend setup (PowerShell)

```powershell
cd .\backend
py -3 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
Copy-Item .env.example .env
```

Set `JWT_SECRET_KEY` in `backend\.env` to a new random value before using authentication:

```powershell
python -c "import secrets; print(secrets.token_urlsafe(48))"
```

Copy the printed value into `.env`; do not commit `.env` or use development credentials outside local development.

Database configuration uses `DATABASE_URL`. The supplied `.env.example` selects SQLite at `sqlite:///./datastraw.db`. For PostgreSQL, replace it with a SQLAlchemy URL such as `postgresql+psycopg://user:password@localhost:5432/datastraw`; install and start PostgreSQL separately. The application uses the same models and session dependency for either database.

Run migrations and seed the development data:

```powershell
python -m alembic upgrade head
python -m app.services.seed
```

Create a later schema migration with:

```powershell
python -m alembic revision --autogenerate -m "describe the schema change"
python -m alembic upgrade head
```

Start the backend from `backend\`:

```powershell
uvicorn app.main:app --reload --env-file .env
```

## Development login accounts

The seed command creates fictional, development-only accounts:

| Role | Email | Password |
| --- | --- | --- |
| ADMIN | `admin@datastraw.test` | `DemoAdmin!234` |
| OPERATIONS_MANAGER | `operations@datastraw.test` | `DemoOps!234` |
| POD_LEAD | `lead-01@datastraw.test` | `DemoLead!234` |
| EMPLOYEE | `employee01@datastraw.test` | `DemoEmployee!234` |

Pods 2–5 use `lead-02@datastraw.test` through `lead-05@datastraw.test` with the same development pod-lead password. All credentials are seeded only for local assessment use.

## Frontend setup

In another PowerShell terminal:

```powershell
cd .\frontend
npm install
Copy-Item .env.example .env
npm run dev
```

Open the URL Vite prints (normally `http://localhost:5173`). The access token is kept in React memory rather than persistent browser storage; reloading the page requires signing in again. Sign out clears the in-memory token.

## Tests

From `backend\` with its virtual environment active:

```powershell
pytest
```

The SQLite test database is in memory. PostgreSQL and Redis are not required to run the local starter or its test suite; Redis is not used.
