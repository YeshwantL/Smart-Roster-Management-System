from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.database import get_db
from app.dependencies import get_current_user, require_roles
from app.models import (
    Brand,
    Employee,
    EmployeeRole,
    Process,
    RosterEntry,
    RosterVersion,
)
from app.schemas.rosters import (
    RosterCoverageResponse,
    RosterDetailResponse,
    RosterEntryResponse,
    RosterGenerateInput,
    RosterSummary,
)
from app.services.roster_generation import generate_roster

router = APIRouter(prefix="/api/rosters", tags=["rosters"])
ROSTER_ACCESS = require_roles(EmployeeRole.ADMIN, EmployeeRole.OPERATIONS_MANAGER)


def _summary(db: Session, roster: RosterVersion) -> RosterSummary:
    entry_count = db.scalar(
        select(func.count()).select_from(RosterEntry).where(
            RosterEntry.roster_version_id == roster.id
        )
    ) or 0
    return RosterSummary(
        id=roster.id,
        month=roster.month,
        year=roster.year,
        version_number=roster.version_number,
        solver_status=roster.solver_status,
        is_published=roster.is_published,
        objective_value=roster.objective_value,
        solver_wall_time_seconds=roster.solver_wall_time_seconds,
        entry_count=entry_count,
        diagnostics=roster.diagnostics,
        created_at=roster.created_at,
    )


@router.post("/generate", response_model=RosterSummary)
def generate_monthly_roster(
    payload: RosterGenerateInput,
    db: Session = Depends(get_db),
    current_user: Employee = Depends(ROSTER_ACCESS),
) -> RosterSummary:
    roster = generate_roster(
        db, payload.year, payload.month, current_user.id
    )
    return _summary(db, roster)


@router.get("", response_model=list[RosterSummary])
def list_rosters(
    db: Session = Depends(get_db),
    _: Employee = Depends(ROSTER_ACCESS),
) -> list[RosterSummary]:
    rosters = db.scalars(
        select(RosterVersion).order_by(
            RosterVersion.year.desc(),
            RosterVersion.month.desc(),
            RosterVersion.version_number.desc(),
        )
    ).all()
    return [_summary(db, roster) for roster in rosters]


@router.get("/{roster_id}", response_model=RosterDetailResponse)
def get_roster(
    roster_id: UUID,
    db: Session = Depends(get_db),
    _: Employee = Depends(ROSTER_ACCESS),
) -> RosterDetailResponse:
    roster = db.get(RosterVersion, roster_id)
    if roster is None:
        raise HTTPException(status_code=404, detail="Roster version not found")
    summary = _summary(db, roster)
    rows = db.execute(
        select(RosterEntry, Employee, Process, Brand)
        .join(Employee, Employee.id == RosterEntry.employee_id)
        .join(Process, Process.id == RosterEntry.process_id)
        .join(Brand, Brand.id == RosterEntry.brand_id)
        .where(RosterEntry.roster_version_id == roster_id)
        .order_by(
            RosterEntry.work_date,
            RosterEntry.start_time,
            Brand.code,
            Process.code,
            Employee.full_name,
        )
    ).all()
    return RosterDetailResponse(
        **summary.model_dump(),
        entries=[
            RosterEntryResponse(
                id=entry.id,
                employee_id=employee.id,
                employee_name=employee.full_name,
                work_date=entry.work_date,
                brand_id=brand.id,
                brand_name=brand.name,
                process_id=process.id,
                process_name=process.name,
                operating_rule_id=entry.operating_rule_id,
                shift_code=entry.shift_code,
                start_time=entry.start_time,
                end_time=entry.end_time,
                status=entry.status,
            )
            for entry, employee, process, brand in rows
        ],
        coverage_summary=roster.coverage_summary,
    )


@router.get("/{roster_id}/coverage", response_model=RosterCoverageResponse)
def get_roster_coverage(
    roster_id: UUID,
    db: Session = Depends(get_db),
    _: Employee = Depends(ROSTER_ACCESS),
) -> RosterCoverageResponse:
    roster = db.get(RosterVersion, roster_id)
    if roster is None:
        raise HTTPException(status_code=404, detail="Roster version not found")
    requirements = roster.coverage_summary
    return RosterCoverageResponse(
        roster_id=roster.id,
        solver_status=roster.solver_status,
        is_published=roster.is_published,
        total_requirements=len(requirements),
        met_requirements=sum(1 for item in requirements if item["covered"]),
        total_required_staff=sum(item["minimum_staff"] for item in requirements),
        total_assigned_staff=sum(item["assigned_staff"] for item in requirements),
        requirements=requirements,
        diagnostics=roster.diagnostics,
    )
