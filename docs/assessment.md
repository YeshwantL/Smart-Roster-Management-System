# Phase 13 assessment and submission notes

## Approach and architecture

The system separates the React/Vite user interface, FastAPI application/API, SQLAlchemy persistence layer, and CP-SAT scheduling services. Routers apply authentication and authorization dependencies; domain services handle generation, validation, impact tracking, approvals, conflict recommendations, notifications, and exports. Alembic migrations are the schema source of truth. SQLite supports local development/tests, while production startup requires PostgreSQL and HTTPS CORS origins.

Roster versions are kept as drafts until review. Pod Leads approve only their own pod; an Operations Manager can publish after all required approvals. Leave and availability changes create impact records rather than silently mutating published assignments. Regeneration, manual edits, and conflict remedies create separate review-required versions. Notifications are persisted in the database; optional SMTP is supplemental.

## Eight assessment responses

The project README available in this checkout did not contain a separate list of eight assessment questions. These concise responses cover the implemented assessment areas; compare them with the supplied rubric before submission if it exists elsewhere.

1. **What is the architecture?** A TypeScript/React frontend calls a FastAPI REST API. SQLAlchemy models and Alembic manage persistence; service modules contain scheduling and workflow logic. Production uses PostgreSQL.
2. **How is the database designed?** Organization, employee, scheduling-input, roster-version, conflict/audit, approval, and notification entities are separate relational tables linked by foreign keys and guarded by uniqueness/check constraints. Roster diagnostics and audit diffs use JSON where their shape varies.
3. **How is a roster generated?** OR-Tools CP-SAT selects eligible employee/shift assignments for a month. Hard constraints enforce staffing, eligibility, availability, leave, overlap, and capacity. A soft objective balances workload and honors preferences; distinct alternatives include fairness/coverage diagnostics.
4. **How are conflicts and backups handled?** A separate validator scans generated/saved rosters, stores hard violations and soft warnings, reports coverage impacts, and ranks backups only when eligibility and capacity constraints pass. A backup action creates a new draft rather than mutating a published version.
5. **How does authentication and authorization work?** Argon2 password hashes and short-lived JWT bearer tokens authenticate users. API dependencies enforce role and pod scope for administrators, operations managers, Pod Leads, and employees; the UI's in-memory token is discarded on reload/sign-out.
6. **How do leave, approvals, and notifications work?** Leave decisions are role-checked, overlap-validated, persisted, and create impact records. Each pod's lead reviews its approval queue; publication is gated on all assigned approvals. In-app notifications are durable, with SMTP as an optional delivery channel.
7. **How are changes tested and deployed?** The backend suite uses an in-memory SQLite database and FastAPI's test client. Alembic can upgrade a fresh database; the frontend uses a TypeScript check plus Vite production build. Render deployment uses a Docker API, static frontend, managed PostgreSQL, HTTPS, explicit CORS, and a pre-deploy migration.
8. **What are the remaining risks or limitations?** No live deployment is verified. The exact eight external rubric questions were not present in the checkout. The sample deployment is a small-demo profile without high availability; email, AI explanations, and Google Sheets require external credentials. Real operations require production data/privacy review, backup/restore drills, load testing, and operational monitoring.

## Demo video script (about 4 minutes)

Use seeded fictional accounts only. Keep the screen recording free of real personal data or secrets.

| Time | Walkthrough |
| --- | --- |
| 0:00–0:25 | Introduce the problem and show the signed-out dashboard/login. Explain the React + FastAPI + PostgreSQL-ready architecture. |
| 0:25–0:55 | Sign in as Operations Manager. Show the month, coverage requirements, schedule inputs, and role-scoped dashboard. |
| 0:55–1:35 | Generate a monthly roster and alternatives. Open coverage diagnostics, explain hard constraints versus fairness preferences, and show that the result is still an unpublished draft. |
| 1:35–2:15 | Create or select an employee leave request and approve it. Open change impacts and show which published assignments/process dates are affected. |
| 2:15–2:55 | Scan conflicts, inspect the coverage gap, and show eligible backup recommendations. Apply a valid backup or regenerate the impact into a review-required version; compare it with the unchanged published roster. |
| 2:55–3:30 | Sign in as a Pod Lead, review the pod approval queue, and approve or request changes with a comment. Return as Operations Manager, verify approvals, and publish. |
| 3:30–4:00 | Show the published roster, notification/history evidence, and download CSV/Excel. Close with tests, deployment status, and known limitations. |

If a complete live scenario has not been run against the exact demo data, label the recording as a local/test walkthrough and do not imply production deployment.

## Deployment and submission checklist

- [ ] Confirm the repository contains no `.env`, passwords, tokens, service-account JSON, or real employee data.
- [ ] Push the intended source branch and confirm the Git worktree is clean.
- [ ] Configure production `APP_ENV=production`, PostgreSQL `DATABASE_URL`, generated `JWT_SECRET_KEY` (32+ characters), and exact HTTPS `CORS_ORIGINS`.
- [ ] Provision durable PostgreSQL; do not use an expiring/free database for real roster data.
- [ ] Run and verify Alembic migrations against the target database before application traffic.
- [ ] Build and deploy the static frontend with the correct API URL. Confirm HTTPS and CORS from the browser.
- [ ] Seed only fictional demo data in non-production. Do not run the development seed command against operational production data.
- [ ] Verify login/role boundaries, roster generation, hard constraints, leave impact, backup suitability, regeneration, pod approvals, publication, notifications, and CSV/Excel exports.
- [ ] Verify the API health endpoint and record the actual frontend/API URLs only after checking them live.
- [ ] Capture the demo video, inspect it for secrets/personal data, and ensure it is 3–5 minutes.
- [ ] Record tested commands/results, known limitations, and any deployment blockers in the submission.

## Current verification and limitations

- Backend automated tests: 59 passed, including production configuration validation and existing API workflow coverage.
- Alembic: all revisions upgraded a fresh SQLite database to `a6c12e30f74b` (head); PostgreSQL offline SQL generation also succeeded.
- Frontend build: not run; Node.js/npm were unavailable, package-manager installation was blocked, and no frontend lockfile is present.
- Production PostgreSQL: URL normalization and dialect SQL generation are checked, but no external PostgreSQL service/credentials were available for a live migration check.
- Deployment: no Git remote or hosting credentials were configured. No service has been deployed and no live URL is claimed.
- Assessment questionnaire: eight external questions were not included in the repository README; the answers above are evidence-based summaries, not guaranteed verbatim rubric responses.
