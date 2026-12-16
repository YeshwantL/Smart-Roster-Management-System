from dataclasses import dataclass
from datetime import date
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from sqlalchemy.orm import Session

from app.database import get_db
from app.dependencies import get_current_user
from app.models import Employee
from app.schemas.reports import (
    GoogleSheetsExportRequest,
    GoogleSheetsExportResponse,
    ReportRosterOption,
    ReportView,
    RosterAnalyticsResponse,
)
from app.services.google_sheets import (
    GoogleSheetsExportError,
    export_to_google_sheets,
)
from app.services.reporting import (
    RosterReport,
    build_roster_report,
    create_csv,
    create_excel,
    list_report_rosters,
)

router = APIRouter(prefix="/api/reports", tags=["reports"])


@dataclass(frozen=True)
class ReportFilters:
    view: ReportView
    employee_id: UUID | None
    pod_id: UUID | None
    brand_id: UUID | None
    process_id: UUID | None
    date_from: date | None
    date_to: date | None


def get_report_filters(
    view: ReportView = Query(default="company"),
    employee_id: UUID | None = Query(default=None),
    pod_id: UUID | None = Query(default=None),
    brand_id: UUID | None = Query(default=None),
    process_id: UUID | None = Query(default=None),
    date_from: date | None = Query(default=None),
    date_to: date | None = Query(default=None),
) -> ReportFilters:
    return ReportFilters(
        view=view,
        employee_id=employee_id,
        pod_id=pod_id,
        brand_id=brand_id,
        process_id=process_id,
        date_from=date_from,
        date_to=date_to,
    )


def _build_report(
    db: Session,
    roster_id: UUID,
    current_user: Employee,
    filters: ReportFilters,
) -> RosterReport:
    return build_roster_report(
        db,
        roster_id,
        current_user,
        filters.view,
        filters.employee_id,
        filters.pod_id,
        filters.brand_id,
        filters.process_id,
        filters.date_from,
        filters.date_to,
    )


@router.get("/rosters", response_model=list[ReportRosterOption])
def get_report_rosters(
    year: int | None = Query(default=None, ge=2000, le=2100),
    month: int | None = Query(default=None, ge=1, le=12),
    db: Session = Depends(get_db),
    current_user: Employee = Depends(get_current_user),
) -> list[ReportRosterOption]:
    return [
        ReportRosterOption.model_validate(item)
        for item in list_report_rosters(db, current_user, year, month)
    ]


@router.get("/rosters/{roster_id}/csv")
def export_roster_csv(
    roster_id: UUID,
    filters: ReportFilters = Depends(get_report_filters),
    db: Session = Depends(get_db),
    current_user: Employee = Depends(get_current_user),
) -> Response:
    report = _build_report(db, roster_id, current_user, filters)
    filename = (
        f"datastraw-roster-{report.roster.year}-{report.roster.month:02d}-"
        f"{report.view}.csv"
    )
    return Response(
        content=create_csv(report),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.get("/rosters/{roster_id}/excel")
def export_roster_excel(
    roster_id: UUID,
    filters: ReportFilters = Depends(get_report_filters),
    db: Session = Depends(get_db),
    current_user: Employee = Depends(get_current_user),
) -> Response:
    report = _build_report(db, roster_id, current_user, filters)
    filename = (
        f"datastraw-roster-{report.roster.year}-{report.roster.month:02d}-"
        f"{report.view}.xlsx"
    )
    return Response(
        content=create_excel(report),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.post(
    "/google-sheets",
    response_model=GoogleSheetsExportResponse,
)
def export_roster_google_sheets(
    payload: GoogleSheetsExportRequest,
    db: Session = Depends(get_db),
    current_user: Employee = Depends(get_current_user),
) -> GoogleSheetsExportResponse:
    report = build_roster_report(
        db,
        payload.roster_id,
        current_user,
        payload.view,
        payload.employee_id,
        payload.pod_id,
        payload.brand_id,
        payload.process_id,
        payload.date_from,
        payload.date_to,
    )
    try:
        result = export_to_google_sheets(report, current_user.email)
    except GoogleSheetsExportError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc
    return GoogleSheetsExportResponse(**result)


@router.get(
    "/rosters/{roster_id}/analytics",
    response_model=RosterAnalyticsResponse,
)
def get_roster_analytics(
    roster_id: UUID,
    filters: ReportFilters = Depends(get_report_filters),
    db: Session = Depends(get_db),
    current_user: Employee = Depends(get_current_user),
) -> RosterAnalyticsResponse:
    report = _build_report(db, roster_id, current_user, filters)
    return RosterAnalyticsResponse(
        roster_id=report.roster.id,
        year=report.roster.year,
        month=report.roster.month,
        version_number=report.roster.version_number,
        view=report.view,
        date_from=report.date_from,
        date_to=report.date_to,
        **report.analytics,
    )
