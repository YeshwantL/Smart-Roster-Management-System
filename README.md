# DataStraw Smart Roster

React, Vite, TypeScript, Tailwind CSS, FastAPI, SQLAlchemy 2, and Alembic. The authenticated dashboard includes process operating calendars, employee availability, weekly-off preferences, holidays, leave requests/reviews, comp-off records, CP-SAT roster generation with fair alternative comparison, and manager-reviewed conflict detection with backup recommendations.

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

SMTP email delivery is optional. Configure `SMTP_HOST`, `SMTP_PORT`,
`SMTP_USERNAME`, `SMTP_PASSWORD`, `SMTP_FROM_EMAIL`, and `SMTP_USE_TLS` to
enable email copies of notifications. In-app notifications remain available
through the API when SMTP is not configured or unavailable.

AI-assisted conflict explanations are optional. Set `AI_API_KEY`,
`AI_MODEL_PROVIDER`, `AI_MODEL`, and `AI_BASE_URL` to enable an OpenAI-compatible
chat-completions provider. Explanations use anonymized conflict context; employee
names, IDs, and contact details are not sent. The deterministic scheduler and
validator remain authoritative, and missing keys/provider failures fall back to
the stored deterministic explanation.

Reporting exports use OpenPyXL for Excel workbooks and the official Google
Sheets API client for optional Sheets exports. CSV and Excel work without Google
credentials. For Sheets, configure either `GOOGLE_SERVICE_ACCOUNT_JSON` with
service-account JSON content or `GOOGLE_SERVICE_ACCOUNT_FILE` with a secure
file path in the backend environment. Enable the Google Sheets API for the
service-account project. The integration also uses the Drive API to grant the
exporting user read-only access to the created sheet. Credentials are never
stored in source control.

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

## Schedule management

The seed command creates 127 fictional employees across 5 pods, 10 brands, and 40 processes, with process-specific holiday calendars and overrides, weekly availability, recurring weekly offs, preferences, schedule exceptions, sample leave requests, and comp-off records. The assignments include both dedicated teams and employees working across multiple brands and processes. Running the seed command repeatedly is safe.

The authenticated dashboard has sections for:

- **Calendars:** effective-dated public-holiday policies per brand/process and a process/day operating schedule lookup.
- **Availability:** recurring employee weekday availability and employee-specific dated exceptions. A process-specific exception requires an active employee assignment.
- **Weekly offs:** effective-dated recurring days off and ranked employee preferences.
- **Leave:** planned, sick, or comp-off requests, request history, and approval/rejection. Pending or approved date overlaps are rejected; rejected leave does not block resubmission.
- **Public holidays:** dated holiday records and process-specific coverage overrides. An override takes precedence over that process calendar's holiday policy.
- **Operating rules:** effective-dated shifts, operating weekdays (including Sunday), and min/max staffing by process.

`ADMIN` and `OPERATIONS_MANAGER` can edit process calendars, operating rules, and public holidays, assign comp-off records, and review all leave. `POD_LEAD` can review leave and manage schedules within their pod. Employees can manage their own availability, weekly-off preferences, and leave requests. All schedule APIs require authentication; user registration is not exposed.

Key API routes:

| Route | Purpose |
| --- | --- |
| `GET /api/scheduling/operating-day?process_id=<uuid>&date=YYYY-MM-DD` | Resolve Sunday/holiday coverage and applicable shifts for a process |
| `/api/scheduling/operating-calendars`, `/api/scheduling/operating-rules` | List and manage process-specific calendars and shifts |
| `/api/scheduling/holidays`, `/api/scheduling/holiday-overrides` | List/edit holidays and configure per-process holiday coverage |
| `/api/schedules/availability`, `/api/schedules/exceptions` | Manage recurring availability and dated exceptions |
| `/api/schedules/assignments` | Create or update employee-process assignments (manager-only) |
| `/api/schedules/weekly-offs`, `/api/schedules/weekly-off-preferences/{employee_id}` | Manage recurring offs and ranked preferences |
| `/api/leaves`, `/api/leaves/{leave_id}/decision` | Request, list, approve, or reject leave |
| `/api/comp-offs` | List employee comp-off records or create records as a manager |
| `POST /api/rosters/generate-alternatives` | Generate and score up to three distinct valid rosters |
| `POST /api/rosters/{roster_id}/select` | Submit an alternative for pod review or publish after approvals |
| `GET /api/roster-approvals` | View pod-scoped approval queue and decision history |
| `POST /api/roster-approvals/{approval_id}/decision` | Pod Lead approval or change request |
| `GET /api/rosters/{roster_id}/approvals` | View roster approval history and timestamps |
| `GET /api/notifications` | Retrieve in-app notifications and unread count |
| `POST /api/notifications/{notification_id}/read`, `/api/notifications/read-all` | Mark notifications as read |
| `GET /api/rosters`, `/api/rosters/{roster_id}`, `/api/rosters/{roster_id}/coverage` | List versions, inspect entries, and review coverage |
| `POST /api/rosters/{roster_id}/edits` | Assign, replace, or remove entries in a validated, unpublished draft |
| `GET /api/rosters/{roster_id}/history` | Inspect version edit and publication audit history |
| `GET /api/rosters/impacts` | List pending changes affecting published schedules |
| `POST /api/rosters/{roster_id}/regenerate` | Generate an unpublished, review-required roster for an impact |
| `POST /api/rosters/{roster_id}/conflicts/scan` | Persist hard conflicts and soft preference warnings with ranked backups |
| `GET /api/rosters/{roster_id}/conflicts` | Filter conflicts by type, severity, status, or hard/soft classification |
| `GET /api/reports/rosters` | List reportable roster versions within the caller's role scope |
| `GET /api/reports/rosters/{roster_id}/csv` | Download a role-scoped roster CSV |
| `GET /api/reports/rosters/{roster_id}/excel` | Download a formatted Excel workbook |
| `POST /api/reports/google-sheets` | Export a selected roster version to Google Sheets |
| `GET /api/reports/rosters/{roster_id}/analytics` | Read workload, weekly-off, weekend, coverage, conflict, and change reports |
| `POST /api/rosters/{roster_id}/conflicts/{conflict_id}/explain` | Explain a persisted conflict using advisory AI or deterministic fallback |
| `POST /api/rosters/{roster_id}/conflicts/{conflict_id}/resolve` | Revalidate a selected backup into a review-required draft |
| `GET /api/dashboard?year=YYYY&month=M` | Role-scoped live roster entries, metrics, workload/coverage summaries, and unresolved conflicts |

Roster generation uses hard coverage/capacity constraints and soft fairness objectives. Alternative scores expose weekly-off, working-day, workload, weekend, holiday, shift, preference, and coverage measures. Generation creates an unpublished draft. Each Pod Lead reviews only the shifts for their own pod; an Operations Manager can publish only after all assigned pods approve. A Pod Lead may request changes with a required comment. Approval decisions and publication are timestamped in the roster history. Employees see only published schedules relevant to them.

Roster editing, publication, and conflict management are restricted to administrators and operations managers. Manual edits and backup recommendations create separate versions, validate hard constraints, and enter the same pod-review workflow. Leave decisions, availability and schedule changes, and important conflicts create in-app notifications; the authenticated notification API is polled by the frontend because no WebSocket service is configured. Optional SMTP delivery does not affect in-app notification persistence. Leave approvals, availability, assignment, weekly-off, holiday, and operating-rule changes create impact recommendations without silently modifying published entries. Regeneration retains the published roster as the continuity reference and creates a review-required draft. Process assignments have effective dates; legacy assignments migrate with a start date of `1900-01-01`.

Conflict explanations preserve the deterministic conflict separately from the optional AI narrative. AI output is advisory only: it cannot change assignments, validate or publish a roster, and infeasible solver results always use the deterministic fallback.

The dashboard reads published roster entries and stored coverage/conflict data from the same version. Filters accept month, date range, employee, pod, brand, process, search text, and sort order. Administrators and operations managers receive company-wide data; pod leads are scoped to their pod, and employees only see their own roster.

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
