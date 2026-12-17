from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.config import get_settings
from app.routers import (
    auth,
    calendar,
    dashboard,
    employees,
    employee_schedules,
    leaves,
    notifications,
    pods,
    reports,
    roster_approvals,
    rosters,
)


settings = get_settings()
app = FastAPI(title="DataStraw Smart Roster API", version="0.1.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:5173",
        "https://smart-roster-management-system-azure.vercel.app",
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
app.include_router(auth.router)
app.include_router(pods.router)
app.include_router(calendar.router)
app.include_router(employees.router)
app.include_router(employee_schedules.router)
app.include_router(leaves.router)
app.include_router(rosters.router)
app.include_router(roster_approvals.router)
app.include_router(notifications.router)
app.include_router(dashboard.router)
app.include_router(reports.router)


@app.get("/api/health")
def health_check() -> dict[str, str]:
    return {"status": "ok", "service": "datastraw-api"}
