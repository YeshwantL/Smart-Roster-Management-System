# RBAC Security Review

## Scope and outcome

The review covered the implemented authentication and authorization dependencies, API routes, roster and employee data mutations, approval/report workflows, and role-aware frontend navigation and actions.

One confirmed HIGH-severity object-level authorization flaw was found and fixed. No other confirmed authorization vulnerabilities were identified in the reviewed implementation. This report documents the final policy and the implemented fix; it does not assert that every role/endpoint permutation has a dedicated automated test.

## Roles and permissions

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
| Create an administrative leave request for a selected employee | Any employee, organization-wide; creator is recorded separately | Any employee, organization-wide; creator is recorded separately | Employees in own pod; creator is recorded separately | No |
| Review/reject leave | All except self | All except self | Own pod except self | No |
| Configure process calendars, operating rules, holidays, assignments, comp-off awards | Yes | Yes | Read-only configuration; employee schedules within own pod | No |
| Generate/edit/scan or resolve conflicts/select/publish rosters | Yes | Yes | No | No |
| Review roster approval | Read queue/history; cannot decide | Read queue/history; cannot decide | Approve or request changes for own pod | No |
| Export roster data | Company-wide and scoped reports | Company-wide and scoped reports | Own-pod and employee-scoped reports | Own published schedule only |
| Read/mark notifications | Own notifications only | Own notifications only | Own notifications only | Own notifications only |

Roster publication remains blocked until required Pod Leads approve. Employee deactivation preserves historical records. Attendance and shift-swap workflows are not implemented in this checkout.

## Confirmed finding and remediation

| # | Severity | File | Lines | Vulnerability | Confidence |
|---|----------|------|-------|---------------|------------|
| 1 | 🟠 HIGH | [backend/app/routers/employee_schedules.py](./backend/app/routers/employee_schedules.py) | 443–444 | `PUT /api/schedules/weekly-offs/{weekly_off_id}` authorized the payload's destination employee without first authorizing the employee who owned the record selected by the path. This allowed an in-scope user to reassign a weekly-off record belonging to another employee/pod. Fixed by checking access to the existing owner and requested destination before mutation. | 10/10 |

## Authorization areas reviewed

- Authentication resolves the role from the database-backed employee record, not a client-supplied JWT role claim. Invalid/expired tokens, malformed subjects, and forged role claims are covered by tests.
- Employee directory reads and employee create/update/deactivation operations are role- and scope-checked; Operations Managers cannot edit administrator accounts.
- Schedule and availability operations enforce manager organization scope, Pod Lead pod scope, and employee self-ownership, including the corrected weekly-off update path. Weekly-off changes authorize both the existing record owner and requested destination.
- Leave submission and review enforce ownership, reviewer role, pod scope, and no self-review.
- Leave on-behalf requests require an explicitly selected target. Employee self-service can target only the authenticated employee; Pod Leads are limited to their pod, and Operations Managers/Admins are organization-wide. `created_by_employee_id` is derived from the authenticated account, never the request body. Existing rows remain null because historical submitters cannot be inferred.
- Roster generation, edits, conflict handling, publication, approval decisions/history, exports, dashboard data, and notifications were reviewed for role and object scope.
- The frontend hides actions/navigation outside each role's workflow. The app does not use a router for protected pages; role-specific views are selected within the app, while API authorization remains authoritative.

## Test and build verification

- Backend: `python -m pytest -q` — **80 passed**.
- Frontend RBAC tests: **9 passed**.
- Frontend TypeScript check and production build: **passed**. Vite emitted a non-fatal bundle-size warning for a chunk over 500 kB.
- Fresh SQLite migration: Alembic upgraded through `d8e537a12bf4` successfully.
- API authorization tests exercise HTTP requests directly against the application, including authorized and denied cases for the covered workflows; they are not external Postman/cURL runs.
- The suite does not exhaustively enumerate every role against every protected endpoint. Attendance and shift-swap tests are not applicable because those features/routes are absent.

## Changed files

- `backend/app/routers/employee_schedules.py`
- `backend/app/routers/leaves.py`
- `backend/app/models/people.py`
- `backend/app/schemas/leaves.py`
- `backend/alembic/versions/d8e537a12bf4_add_leave_request_creator.py`
- `backend/tests/test_authentication.py`
- `backend/tests/test_employee_management.py`
- `backend/tests/test_roster_generation.py`
- `backend/tests/test_schedule_management.py`
- `frontend/src/SchedulingManagement.tsx`
- `frontend/src/api.ts`
- `frontend/src/App.rbac.test.tsx`
- `frontend/package.json`
- `frontend/package-lock.json`
- `frontend/vite.config.ts`
- `README.md`
