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
python -m pip install -r requirements-dev.txt
Copy-Item .env.example .env
```

Keep `APP_ENV=development` for local work. Set `JWT_SECRET_KEY` in `backend\.env` to a new random value before using authentication:

```powershell
python -c "import secrets; print(secrets.token_urlsafe(48))"
```

Copy the printed value into `.env`; do not commit `.env` or use development credentials outside local development.

SMTP email delivery is optional. Configure `SMTP_HOST`, `SMTP_PORT`,
`SMTP_USERNAME`, `SMTP_PASSWORD`, `SMTP_FROM_EMAIL`, and `SMTP_USE_TLS` to
enable email copies of notifications. In-app notifications remain available
through the API when SMTP is not configured or unavailable.

AI-assisted conflict explanations are optional. To use Gemini, add `GEMINI_API_KEY`
to `backend\.env`; a configured Gemini key takes precedence over `AI_API_KEY`.
The backend uses Gemini's OpenAI-compatible Chat Completions endpoint with
`GEMINI_MODEL` (default `gemini-4-hydrogen`; see Google's
[OpenAI compatibility guide](https://aistudio.google.com/docs/openai)), so no
Gemini SDK is required. The
existing generic provider remains available through `AI_API_KEY`,
`AI_MODEL_PROVIDER`, `AI_MODEL`, and `AI_BASE_URL`. Explanations use anonymized
conflict context; employee names, IDs, and contact details are not sent. The
deterministic scheduler and validator remain authoritative, and missing keys,
invalid credentials, quota limits, unavailable models, network failures, and
invalid model responses all retain deterministic fallback behavior.

The backend `.env` is ignored by Git. After adding a key, run the safe connectivity
check from `backend\`:

```powershell
python -m app.services.gemini_connectivity
```

It reads the backend `.env`, makes a minimal Gemini request, validates the expected
response shape, and prints only success/failure status and model—not the key or
completion text.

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
| `/api/employees`, `/api/employees/{employee_id}` | View employee records; managers can add, edit, deactivate, and reactivate accounts. Deactivation preserves roster and leave history. |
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

## Architecture and data model

The React single-page application calls a FastAPI JSON API. Routers enforce role and pod scope through shared dependencies; SQLAlchemy 2 models own persistence, Alembic owns schema changes, and service modules implement scheduling, validation, approvals, conflicts, notifications, and reporting. The API does not create schema on startup: apply Alembic migrations before serving traffic.

Core tables are grouped by domain:

| Domain | Main tables | Purpose |
| --- | --- | --- |
| Organization | `pods`, `brands`, `processes` | Pod ownership and the brand/process hierarchy |
| People and access | `employees`, `employee_assignments` | Employee identity, role, pod, and effective-dated work eligibility |
| Scheduling inputs | `operating_rules`, `operating_calendars`, `holidays`, `holiday_process_overrides`, `employee_availability`, `employee_schedule_exceptions`, `employee_weekly_offs`, `weekly_off_preferences`, `leaves`, `comp_off_records` | Coverage requirements and employee availability/preferences |
| Roster lifecycle | `roster_versions`, `roster_entries`, `roster_conflicts`, `roster_edit_audits`, `roster_change_impacts` | Immutable draft/published versions, assignments, conflict state, change history, and regeneration queue |
| Review and delivery | `roster_approvals`, `notifications` | Pod approval decisions, publication readiness, and persisted in-app alerts |

Roster entries belong to a version and reference employee, process, brand, and operating rule. Foreign keys, unique constraints, and check constraints guard important relationships and time ranges. JSON columns hold solver diagnostics, coverage summaries, conflict evidence, and edit diffs; primary business records remain normalized.

## Scheduling and conflict rules

The CP-SAT solver builds candidate assignments from active effective-dated employee/process assignments, operating calendars, shifts, availability, holidays, leave, and weekly-off rules. Hard constraints enforce required coverage, staffing limits, eligibility, no overlapping shifts, and daily/weekly capacity. The objective balances workload and honors employee preferences as soft costs; it can produce up to three distinct alternatives and records solver status, diagnostics, and fairness measures. Infeasible rosters remain unpublished and are not represented as valid coverage.

Conflict scans independently validate a saved roster against current rules. They persist fingerprinted hard-constraint violations and soft preference warnings, compute coverage impact, and rank backup candidates only after checking eligibility and capacity. Applying a backup or manual edit creates a new, unpublished version and sends it through the same review process. Approved leave and other scheduling changes create impact records; regeneration creates a review-required draft without silently changing the published schedule.

## Authentication and authorization

Sign-in returns a short-lived JWT bearer token. Passwords are stored as Argon2 hashes; the frontend holds the token in memory and does not persist it across reloads. Roles are `ADMIN`, `OPERATIONS_MANAGER`, `POD_LEAD`, and `EMPLOYEE`: managers have organization-wide scheduling and publication rights, Pod Leads review/manage only their pod, and employees can access their own permitted schedule workflows. API dependencies enforce access scope rather than relying on frontend visibility.

### Role-permission matrix

The UI hides actions outside a role's workflow, and the API independently enforces the same role and record scope. Manager schedule permissions are organization-wide; Pod Lead schedule permissions are limited to employees in their own pod; employee self-service is limited to the authenticated employee.

| Action | `ADMIN` | `OPERATIONS_MANAGER` | `POD_LEAD` | `EMPLOYEE` |
| --- | --- | --- | --- | --- |
| View own profile | Own profile, read-only | Own profile, read-only | Own profile, read-only | Own profile, read-only |
| Edit own personal profile | No separate self-edit capability | No separate self-edit capability | No separate self-edit capability | No separate self-edit capability |
| View own published schedule | Own schedule | Own schedule | Own schedule | Own schedule |
| View other employees' schedules | Organization-wide | Organization-wide | Own pod | No |
| View employee directory | All active/inactive | All active/inactive | Active employees in own pod | Directory UI hidden |
| Add/edit/deactivate employee accounts | Yes | Yes, except administrator accounts | No | No |
| Submit personal availability, preferences, weekly-off changes, or leave | No | No | No | Own account only |
| Directly administer availability, dated exceptions, weekly offs, and preferences | Any employee, organization-wide | Any employee, organization-wide | Employees in own pod | No |
| Create an administrative leave request for a selected employee | Any employee, organization-wide; selected employee is recorded separately from creator | Any employee, organization-wide; selected employee is recorded separately from creator | Employees in own pod; selected employee is recorded separately from creator | No |
| Review/reject leave | All employees except self | All employees except self | Own pod except self | No |
| Configure process calendars, operating rules, holidays, assignments, and comp-off awards | Yes | Yes | Read-only configuration; can manage employee schedules within own pod | No |
| Generate, manually edit, scan/resolve conflicts, and select/publish roster | Yes | Yes | No | No |
| Review a roster approval | Read queue/history; cannot decide | Read queue/history; cannot decide | Approve or request changes for own pod only | No |
| Export roster data | Company-wide and scoped reports | Company-wide and scoped reports | Own-pod and employee-scoped reports | Own published schedule only |
| Read/mark notifications | Own notifications only | Own notifications only | Own notifications only | Own notifications only |

Roster publication remains blocked until all required Pod Leads approve. Deactivation is not physical deletion; it preserves roster and leave history. No attendance tracking or shift-swap workflow/API is implemented in this checkout.

Leave requests submitted by an Employee are self-service and can target only that Employee. Pod Leads may create an administrative request for a selected employee in their pod; Operations Managers and Admins may do so for any active employee. The authenticated submitter is persisted as `created_by_employee_id`; clients cannot choose or impersonate the creator. Non-Employee roles must explicitly select the employee target. Existing leave review rules, including no self-review, remain in effect. Historical leave rows have a null creator because their submitter cannot be inferred safely.

## Production deployment (Render)

Production mode refuses to start unless `DATABASE_URL` is PostgreSQL, `JWT_SECRET_KEY` is at least 32 characters, and every `CORS_ORIGINS` entry uses HTTPS. [render.yaml](./render.yaml) defines the API Docker service, PostgreSQL, health check, a prompted CORS origin, and migration-before-deploy command. Render runs Alembic migrations before starting the API; it provides TLS for public service URLs. PostgreSQL is the durable store; the app does not depend on local filesystem state or a local SQLite database in production. Deploy the Vite frontend separately to Vercel.

No live deployment is verified. The current Render Blueprint uses free API and PostgreSQL instances for a temporary demo. Render free web services sleep after 15 minutes without traffic, and free PostgreSQL expires after 30 days; after its grace period the database and data are deleted. Do not use this configuration for real or durable roster data. Migrations run at API startup because Render pre-deploy commands require a paid service. To deploy:

1. Push the intended source branch to GitHub. The Render blueprint is at the repository root; source folders are `backend\` and `frontend\`.
2. In Render, create a Blueprint from that repository and select `render.yaml`. The API and PostgreSQL services are configured as free temporary-demo resources. Enter the exact HTTPS Vercel production origin when prompted for `CORS_ORIGINS`.
3. Before putting real or durable roster data online, move to a paid PostgreSQL plan and a paid API plan, then restore a tested backup. Check current provider pricing and resource limits before upgrading.
4. In Vercel, import the same repository with root directory `frontend`, framework preset Vite, build command `npm run build`, and output directory `dist`. Set `VITE_API_BASE_URL` to the actual HTTPS Render API URL and redeploy after setting it.
5. Add optional `GEMINI_API_KEY`, SMTP, or Google Sheets credentials only in the Render dashboard if those integrations are required. Never put secrets in Vercel `VITE_` variables, the Blueprint, or Git.
6. Provision the first administrator securely; do not run the development seed command in production. Verify migrations, login, a roster-generation/review flow, and CSV/Excel downloads. Back up PostgreSQL and test restore before real operational use.

For a manual deployment, build the backend with `backend\Dockerfile`, set `APP_ENV=production`, the managed PostgreSQL `DATABASE_URL`, a random `JWT_SECRET_KEY` of at least 32 characters, and exact HTTPS `CORS_ORIGINS`; run `python -m alembic upgrade head` as a release/pre-deploy step. Build the static frontend with `npm install && npm run build` and `VITE_API_BASE_URL=https://<api-host>`. Terminate HTTPS at the hosting provider or a trusted reverse proxy; do not expose the API over plain HTTP.

## Frontend setup

In another PowerShell terminal:

```powershell
cd .\frontend
npm install
Copy-Item .env.example .env
npm run dev
```

Open the URL Vite prints (normally `http://localhost:5173`). The short-lived JWT session is persisted in `localStorage` until expiration or sign-out so refreshing the page preserves your current view; signing out clears the stored session.

## Tests

From `backend\` with its virtual environment active:

```powershell
pytest
```

The SQLite test database is in memory. The migration chain can be checked against a fresh database with `python -m alembic upgrade head`; use a disposable PostgreSQL database to validate production-specific migrations before release. The frontend production build is `npm run build` from `frontend\`. PostgreSQL and Redis are not required for local unit/API tests; Redis is not used.

## Approach note

DataStraw Smart Roster models D2C operations around a clean separation between **client/process operating requirements** (effective-dated calendars, public holiday policies, per-process overrides, and day-of-week shift rules) and **employee eligibility/schedules** (pod membership, effective-dated brand/process assignments, recurring availability, dated exceptions, weekly offs, preferences, approved leaves, and comp-offs). Rather than hardcoding uniform schedules or digitizing a static spreadsheet, an OR-Tools CP-SAT optimization solver enforces hard coverage, eligibility, overlap, and daily/weekly capacity constraints while balancing workload and honoring preferences across up to three ranked alternatives. A separate rule validator scans any saved or edited draft for hard violations and soft warnings, ranks eligible backup candidates, and routes drafts through Pod Lead approvals before an Operations Manager publishes.

## Tell us how you think

1. **How did you model employees, brands, processes, pods, and their relationships?**
   `Pod` groups employees under a `Pod Lead` (enforced via a composite deferred foreign key so a pod's lead must belong to that pod). `Brand` owns one or more `Process` records (`SUPPORT`, `CLAIMS`, `ORDERS`, `QUALITY`, etc.), and `EmployeeAssignment` links an `Employee` to a `Process` with `effective_from` / `effective_to` dates and `is_active` flags. That many-to-many join cleanly supports dedicated single-brand generalists (one employee assigned to all processes of a brand), process specialists within a brand, shared processes requiring multiple staff, and cross-brand floaters.
2. **How does your system generate a roster and determine whether it satisfies the required constraints?**
   For a selected year and month, `_build_problem` resolves each active process's effective calendar, holiday/override coverage, and day-of-week operating rules into `CoverageRequirement` slots, filtering candidates by active assignment, availability, exceptions, weekly offs, approved leaves, and comp-offs. OR-Tools CP-SAT (`_make_model`) creates boolean decision variables for valid `(date, operating_rule, employee)` pairs and enforces minimum/maximum staffing, no overlapping shift times, daily/weekly minute caps, and max consecutive work days. If the strict model is infeasible, a relaxed diagnostic pass identifies exact shortage slots and reasons instead of silently publishing an invalid schedule.
3. **How did you handle the difference between single-resource brands and brands with multiple employees?**
   The model treats both uniformly through per-process `EmployeeAssignment` rows and non-overlapping/overlapping `OperatingRule` windows rather than separate code paths. In the seeded dataset, 8 of 10 brands (80%) assign a single dedicated employee across all 4 processes using sequential, non-overlapping process windows within daily capacity, while the remaining 2 brands (`JUNIPER` and `HARBOR`, 20%) assign 3 employees across specialized and shared processes (`min_staff > 1`, Sunday/holiday coverage, and cross-brand backup via `employee120`).
4. **What happens when an employee manages all processes for a brand but is unavailable on a required working day?**
   If leave or an unavailability exception is approved after publication, `RosterChangeImpact` records every affected published shift without silently altering the live roster. A conflict scan flags `APPROVED_LEAVE` / `UNAVAILABLE` and the resulting `UNCOVERED_SHIFT` / `INSUFFICIENT_STAFFING` coverage gap (`CRITICAL`/`HIGH`), checks whether any other eligible employee with capacity exists for backup recommendations, and clearly flags that no eligible backup is available when the brand relies on a single resource—prompting the Operations Manager to assign temporary cross-brand coverage or adjust rules before regenerating.
5. **How does your system handle conflicting requirements or insufficient staffing?**
   Hard constraints (required client coverage, eligibility, no overlapping shifts, approved leave, daily/weekly capacity) are separated from soft preferences (ranked weekly-off preferences, weekend/holiday/workload fairness). Mandatory coverage overrides soft preferences automatically. When hard constraints cannot be met (e.g., insufficient eligible staff), the solver refuses to mark the roster valid and surfaces exact date/brand/process shortage diagnostics, while the independent conflict scanner persists categorized hard violations and soft warnings.
6. **Which parts of the process did you automate, and which did you leave under human control? Why?**
   Constraint validation, candidate filtering, CP-SAT schedule generation, alternative fairness scoring, impact detection when inputs change, backup candidate ranking, and optional advisory conflict explanations are automated to eliminate manual spreadsheet errors. Leaving roster selection, manual overrides, leave approvals, Pod Lead sign-off, conflict resolution, and publication under human control ensures accountability, client context, and safe operational sign-off before anything goes live.
7. **If the company doubled its team and brand count, what would you change about your solution?**
   I would partition/shard CP-SAT solving by independent connected components (brands/pods that share no cross-brand employees) so independent subproblems solve in parallel instead of one global model, offload solver runs to a background worker queue (e.g., Celery/Redis or Render background workers) with progress polling, and add read-replica/indexed reporting queries plus pagination on roster tables and logs.
8. **If you had one additional week to work on this, what would you improve first?**
   First, I would add automated shift-swap and backup-request workflows directly between employees and Pod Leads with live constraint pre-checks, followed by drag-and-drop calendar editing with real-time conflict previews and richer PostgreSQL integration tests in CI.

## Assessment and submission materials

See [docs/assessment.md](./docs/assessment.md) for the extended architecture note, demo script (3–5 minutes), and deployment/submission checklist.
