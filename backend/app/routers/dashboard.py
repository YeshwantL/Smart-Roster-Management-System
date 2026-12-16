from collections import defaultdict
from datetime import date, timedelta
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.database import get_db
from app.dependencies import get_current_user
from app.models import (
    Brand,
    Employee,
    EmployeeAssignment,
    EmployeeRole,
    EmployeeWeeklyOff,
    Leave,
    LeaveStatus,
    Pod,
    Process,
    RosterApproval,
    RosterApprovalStatus,
    RosterConflict,
    RosterConflictStatus,
    RosterEntry,
    RosterVersion,
)
from app.schemas.dashboard import (
    DashboardBrandOption,
    DashboardConflict,
    DashboardCoverageByProcess,
    DashboardEmployeeOption,
    DashboardEmployeeWorkload,
    DashboardFilterOptions,
    DashboardMetrics,
    DashboardPodOption,
    DashboardProcessOption,
    DashboardResponse,
    DashboardRosterEntry,
    DashboardView,
)

router = APIRouter(prefix="/api/dashboard", tags=["dashboard"])
SortField = Literal["date", "employee", "brand", "process", "shift"]
SortDirection = Literal["asc", "desc"]


def _month_range(year: int, month: int) -> tuple[date, date]:
    start = date(year, month, 1)
    if month == 12:
        end = date(year + 1, 1, 1) - timedelta(days=1)
    else:
        end = date(year, month + 1, 1) - timedelta(days=1)
    return start, end


def _scoped_employees(
    db: Session, current_user: Employee
) -> list[Employee]:
    query = select(Employee).where(Employee.is_active.is_(True))
    if current_user.role == EmployeeRole.POD_LEAD:
        query = query.where(Employee.pod_id == current_user.pod_id)
    elif current_user.role == EmployeeRole.EMPLOYEE:
        query = query.where(Employee.id == current_user.id)
    return list(db.scalars(query.order_by(Employee.full_name)).all())


def _process_ids_for_employees(
    db: Session,
    employee_ids: set[UUID],
    roster_ids: list[UUID],
    range_start: date,
    range_end: date,
) -> set[UUID]:
    if not employee_ids:
        return set()
    assignment_ids = set(
        db.scalars(
            select(EmployeeAssignment.process_id)
            .join(Process, Process.id == EmployeeAssignment.process_id)
            .join(Brand, Brand.id == Process.brand_id)
            .where(
                EmployeeAssignment.employee_id.in_(employee_ids),
                EmployeeAssignment.is_active.is_(True),
                EmployeeAssignment.effective_from <= range_end,
                or_(
                    EmployeeAssignment.effective_to.is_(None),
                    EmployeeAssignment.effective_to >= range_start,
                ),
                Process.is_active.is_(True),
                Brand.is_active.is_(True),
            )
        ).all()
    )
    if roster_ids:
        assignment_ids.update(
            db.scalars(
                select(RosterEntry.process_id)
                .where(
                    RosterEntry.roster_version_id.in_(roster_ids),
                    RosterEntry.employee_id.in_(employee_ids),
                )
                .distinct()
            ).all()
        )
    return assignment_ids


@router.get("", response_model=DashboardResponse)
def get_dashboard_data(
    year: int = Query(default_factory=lambda: date.today().year, ge=2000, le=2100),
    month: int = Query(default_factory=lambda: date.today().month, ge=1, le=12),
    date_from: date | None = None,
    date_to: date | None = None,
    view: DashboardView = Query(default="company"),
    employee_id: UUID | None = None,
    pod_id: UUID | None = None,
    brand_id: UUID | None = None,
    process_id: UUID | None = None,
    search: str | None = Query(default=None, max_length=100),
    sort_by: SortField = Query(default="date"),
    sort_order: SortDirection = Query(default="asc"),
    db: Session = Depends(get_db),
    current_user: Employee = Depends(get_current_user),
) -> DashboardResponse:
    month_start, month_end = _month_range(year, month)
    start = date_from or month_start
    end = date_to or month_end
    if start > end:
        raise HTTPException(status_code=422, detail="date_from must not be after date_to")
    if start < month_start or end > month_end:
        raise HTTPException(
            status_code=422,
            detail="Dashboard date filters must be within the selected month",
        )

    visible_employees = _scoped_employees(db, current_user)
    visible_employee_ids = {row.id for row in visible_employees}
    filtered_employees = list(visible_employees)
    if pod_id is not None:
        filtered_employees = [
            row for row in filtered_employees if row.pod_id == pod_id
        ]
    if employee_id is not None:
        filtered_employees = [
            row for row in filtered_employees if row.id == employee_id
        ]
    filtered_employee_ids = {row.id for row in filtered_employees}

    roster_versions = db.scalars(
        select(RosterVersion)
        .where(
            RosterVersion.year == year,
            RosterVersion.month == month,
            RosterVersion.is_published.is_(True),
        )
        .order_by(RosterVersion.version_number.desc())
    ).all()
    roster_ids = [row.id for row in roster_versions]

    all_active_processes = db.execute(
        select(Process, Brand)
        .join(Brand, Brand.id == Process.brand_id)
        .where(Process.is_active.is_(True), Brand.is_active.is_(True))
        .order_by(Brand.code, Process.code)
    ).all()
    if current_user.role in {EmployeeRole.ADMIN, EmployeeRole.OPERATIONS_MANAGER}:
        visible_process_ids = {process.id for process, _ in all_active_processes}
    else:
        visible_process_ids = _process_ids_for_employees(
            db, visible_employee_ids, roster_ids, start, end
        )
    has_employee_scope_filter = pod_id is not None or employee_id is not None
    if (
        current_user.role in {EmployeeRole.ADMIN, EmployeeRole.OPERATIONS_MANAGER}
        and not has_employee_scope_filter
    ):
        selected_process_ids = set(visible_process_ids)
    else:
        selected_process_ids = _process_ids_for_employees(
            db, filtered_employee_ids, roster_ids, start, end
        )
    selected_process_ids &= visible_process_ids
    if brand_id is not None:
        selected_process_ids &= {
            process.id
            for process, brand in all_active_processes
            if brand.id == brand_id
        }
    if process_id is not None:
        selected_process_ids &= {process_id}

    process_rows = [
        (process, brand)
        for process, brand in all_active_processes
        if process.id in selected_process_ids
    ]
    visible_process_rows = [
        (process, brand)
        for process, brand in all_active_processes
        if process.id in visible_process_ids
    ]
    process_by_id = {process.id: (process, brand) for process, brand in process_rows}
    brand_by_id = {brand.id: brand for _, brand in process_rows}
    visible_brands = {brand.id: brand for _, brand in visible_process_rows}

    entry_statement = (
        select(RosterEntry, Employee, Pod, Process, Brand)
        .join(Employee, Employee.id == RosterEntry.employee_id)
        .join(Pod, Pod.id == Employee.pod_id)
        .join(Process, Process.id == RosterEntry.process_id)
        .join(Brand, Brand.id == RosterEntry.brand_id)
        .where(
            RosterEntry.roster_version_id.in_(roster_ids) if roster_ids else False,
            RosterEntry.work_date >= start,
            RosterEntry.work_date <= end,
            Employee.id.in_(visible_employee_ids) if visible_employee_ids else False,
            RosterEntry.process_id.in_(selected_process_ids)
            if selected_process_ids
            else False,
        )
    )
    if employee_id is not None:
        entry_statement = entry_statement.where(Employee.id == employee_id)
    if pod_id is not None:
        entry_statement = entry_statement.where(Employee.pod_id == pod_id)
    if brand_id is not None:
        entry_statement = entry_statement.where(Brand.id == brand_id)
    if process_id is not None:
        entry_statement = entry_statement.where(Process.id == process_id)
    search_text = search.strip() if search else ""
    if search_text:
        pattern = f"%{search_text}%"
        entry_statement = entry_statement.where(
            or_(
                Employee.full_name.ilike(pattern),
                Employee.email.ilike(pattern),
                Pod.name.ilike(pattern),
                Brand.name.ilike(pattern),
                Process.name.ilike(pattern),
                RosterEntry.shift_code.ilike(pattern),
            )
        )
    sort_column = {
        "date": RosterEntry.work_date,
        "employee": Employee.full_name,
        "brand": Brand.name,
        "process": Process.name,
        "shift": RosterEntry.start_time,
    }[sort_by]
    sort_column = sort_column.desc() if sort_order == "desc" else sort_column.asc()
    rows = db.execute(
        entry_statement.order_by(sort_column, RosterEntry.start_time, Employee.full_name)
    ).all()
    entries = [
        DashboardRosterEntry(
            id=entry.id,
            employee_id=employee.id,
            employee_name=employee.full_name,
            employee_email=employee.email,
            pod_id=pod.id,
            pod_name=pod.name,
            work_date=entry.work_date,
            brand_id=brand.id,
            brand_name=brand.name,
            process_id=process.id,
            process_name=process.name,
            operating_rule_id=entry.operating_rule_id,
            shift_code=entry.shift_code,
            start_time=entry.start_time,
            end_time=entry.end_time,
            status=entry.status.value,
        )
        for entry, employee, pod, process, brand in rows
    ]

    coverage_totals: dict[UUID, dict[str, int]] = defaultdict(
        lambda: {
            "required_staff": 0,
            "assigned_staff": 0,
            "total_shifts": 0,
            "covered_shifts": 0,
        }
    )
    for roster in roster_versions:
        for requirement in roster.coverage_summary:
            requirement_date = date.fromisoformat(requirement["date"])
            requirement_process_id = UUID(requirement["process_id"])
            if not start <= requirement_date <= end:
                continue
            if requirement_process_id not in selected_process_ids:
                continue
            totals = coverage_totals[requirement_process_id]
            totals["required_staff"] += requirement["minimum_staff"]
            totals["assigned_staff"] += requirement["assigned_staff"]
            totals["total_shifts"] += 1
            totals["covered_shifts"] += int(bool(requirement["covered"]))
    coverage_by_process = [
        DashboardCoverageByProcess(
            process_id=process_id,
            process_name=process_by_id[process_id][0].name,
            brand_name=process_by_id[process_id][1].name,
            required_staff=totals["required_staff"],
            assigned_staff=totals["assigned_staff"],
            total_shifts=totals["total_shifts"],
            covered_shifts=totals["covered_shifts"],
            coverage_percent=round(
                totals["covered_shifts"] / totals["total_shifts"] * 100, 1
            )
            if totals["total_shifts"]
            else 0.0,
        )
        for process_id, totals in sorted(
            coverage_totals.items(),
            key=lambda item: (
                process_by_id[item[0]][1].name,
                process_by_id[item[0]][0].name,
            ),
        )
        if process_id in process_by_id
    ]
    required_shifts = sum(item.total_shifts for item in coverage_by_process)
    covered_shifts = sum(item.covered_shifts for item in coverage_by_process)
    coverage_percent = (
        round(covered_shifts / required_shifts * 100, 1)
        if required_shifts
        else 0.0
    )

    workload: dict[UUID, dict[str, int]] = defaultdict(
        lambda: {"shift_count": 0, "work_minutes": 0}
    )
    employee_labels: dict[UUID, tuple[str, str]] = {}
    for entry, employee, pod, _, _ in rows:
        item = workload[employee.id]
        item["shift_count"] += 1
        start_minutes = entry.start_time.hour * 60 + entry.start_time.minute
        end_minutes = entry.end_time.hour * 60 + entry.end_time.minute
        item["work_minutes"] += end_minutes - start_minutes
        employee_labels[employee.id] = (employee.full_name, pod.name)
    workload_by_employee = [
        DashboardEmployeeWorkload(
            employee_id=employee_id,
            employee_name=employee_labels[employee_id][0],
            pod_name=employee_labels[employee_id][1],
            shift_count=totals["shift_count"],
            work_minutes=totals["work_minutes"],
        )
        for employee_id, totals in sorted(
            workload.items(),
            key=lambda item: (-item[1]["work_minutes"], employee_labels[item[0]][0]),
        )
    ]

    if filtered_employee_ids:
        leave_filter = (
            Employee.id.in_(filtered_employee_ids),
            Employee.is_active.is_(True),
            Leave.start_date <= end,
            Leave.end_date >= start,
        )
        employees_on_leave = db.scalar(
            select(func.count(func.distinct(Leave.employee_id)))
            .join(Employee, Employee.id == Leave.employee_id)
            .where(*leave_filter, Leave.status == LeaveStatus.APPROVED)
        ) or 0
        pending_approvals = db.scalar(
            select(func.count(Leave.id))
            .join(Employee, Employee.id == Leave.employee_id)
            .where(*leave_filter, Leave.status == LeaveStatus.PENDING)
        ) or 0
        if current_user.role in {
            EmployeeRole.ADMIN,
            EmployeeRole.OPERATIONS_MANAGER,
            EmployeeRole.POD_LEAD,
        }:
            roster_approval_query = (
                select(func.count(RosterApproval.id))
                .join(
                    RosterVersion,
                    RosterVersion.id == RosterApproval.roster_version_id,
                )
                .where(
                    RosterApproval.status == RosterApprovalStatus.PENDING,
                    RosterVersion.year == year,
                    RosterVersion.month == month,
                )
            )
            if current_user.role == EmployeeRole.POD_LEAD:
                roster_approval_query = roster_approval_query.where(
                    RosterApproval.reviewer_employee_id == current_user.id
                )
            pending_approvals += db.scalar(roster_approval_query) or 0
    else:
        employees_on_leave = 0
        pending_approvals = 0

    upcoming_start = max(date.today(), start)
    upcoming_end = min(end, upcoming_start + timedelta(days=6))
    upcoming_weekly_offs = 0
    if filtered_employee_ids and upcoming_start <= upcoming_end:
        weekly_off_rows = db.scalars(
            select(EmployeeWeeklyOff).where(
                EmployeeWeeklyOff.employee_id.in_(filtered_employee_ids),
                EmployeeWeeklyOff.is_active.is_(True),
                EmployeeWeeklyOff.effective_from <= upcoming_end,
                or_(
                    EmployeeWeeklyOff.effective_to.is_(None),
                    EmployeeWeeklyOff.effective_to >= upcoming_start,
                ),
            )
        ).all()
        upcoming_weekly_offs = sum(
            1
            for weekly_off in weekly_off_rows
            for offset in range((upcoming_end - upcoming_start).days + 1)
            if (weekly_off.effective_from <= upcoming_start + timedelta(days=offset))
            and (
                weekly_off.effective_to is None
                or weekly_off.effective_to >= upcoming_start + timedelta(days=offset)
            )
            and weekly_off.day_of_week
            == (upcoming_start + timedelta(days=offset)).weekday()
        )

    open_conflicts: list[DashboardConflict] = []
    if roster_ids:
        conflict_rows = db.scalars(
            select(RosterConflict)
            .where(
                RosterConflict.roster_version_id.in_(roster_ids),
                RosterConflict.resolution_status == RosterConflictStatus.OPEN,
                RosterConflict.work_date >= start,
                RosterConflict.work_date <= end,
            )
            .order_by(RosterConflict.work_date, RosterConflict.severity)
        ).all()
        for conflict in conflict_rows:
            if conflict.employee_id is not None:
                if conflict.employee_id not in filtered_employee_ids:
                    continue
            elif conflict.process_id not in selected_process_ids:
                continue
            if brand_id is not None and conflict.brand_id != brand_id:
                continue
            if process_id is not None and conflict.process_id != process_id:
                continue
            if search_text and search_text.casefold() not in " ".join(
                (
                    conflict.explanation,
                    conflict.brand_name or "",
                    conflict.process_name or "",
                    conflict.employee_name or "",
                    conflict.conflict_type.value,
                )
            ).casefold():
                continue
            open_conflicts.append(
                DashboardConflict(
                    id=conflict.id,
                    conflict_type=conflict.conflict_type,
                    severity=conflict.severity,
                    resolution_status=conflict.resolution_status,
                    is_hard_constraint=conflict.is_hard_constraint,
                    work_date=conflict.work_date,
                    brand_name=conflict.brand_name,
                    process_name=conflict.process_name,
                    employee_name=conflict.employee_name,
                    explanation=conflict.explanation,
                )
            )

    pod_ids = {employee.pod_id for employee in visible_employees}
    if current_user.role in {EmployeeRole.ADMIN, EmployeeRole.OPERATIONS_MANAGER}:
        pods = db.scalars(
            select(Pod).where(Pod.is_active.is_(True)).order_by(Pod.code)
        ).all()
    else:
        pods = db.scalars(
            select(Pod).where(Pod.id.in_(pod_ids)).order_by(Pod.code)
        ).all() if pod_ids else []
    filter_options = DashboardFilterOptions(
        employees=[
            DashboardEmployeeOption(
                id=employee.id,
                full_name=employee.full_name,
                pod_id=employee.pod_id,
                role=employee.role.value,
            )
            for employee in visible_employees
        ],
        pods=[
            DashboardPodOption(id=pod.id, code=pod.code, name=pod.name)
            for pod in pods
        ],
        brands=[
            DashboardBrandOption(id=brand.id, code=brand.code, name=brand.name)
            for brand in sorted(visible_brands.values(), key=lambda row: row.code)
        ],
        processes=[
            DashboardProcessOption(
                id=process.id,
                brand_id=brand.id,
                brand_name=brand.name,
                code=process.code,
                name=process.name,
            )
            for process, brand in visible_process_rows
        ],
    )
    metrics = DashboardMetrics(
        total_employees=len(filtered_employees),
        active_brands=len(brand_by_id),
        active_processes=len(process_by_id),
        staffing_coverage_percent=coverage_percent,
        unresolved_conflicts=len(open_conflicts),
        employees_on_leave=employees_on_leave,
        upcoming_weekly_offs=upcoming_weekly_offs,
        pending_approvals=pending_approvals,
    )
    return DashboardResponse(
        year=year,
        month=month,
        date_from=start,
        date_to=end,
        view=view,
        metrics=metrics,
        entries=entries,
        coverage_by_process=coverage_by_process,
        workload_by_employee=workload_by_employee,
        conflicts=open_conflicts,
        filters=filter_options,
    )
