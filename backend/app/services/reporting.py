import csv
import io
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any
from uuid import UUID

from fastapi import HTTPException, status
from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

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
    RosterConflict,
    RosterEditAudit,
    RosterEntry,
    RosterSolverStatus,
    RosterVersion,
)
from app.schemas.reports import ReportView

DETAIL_HEADERS = [
    "Employee ID",
    "Employee",
    "Role",
    "Pod",
    "Date",
    "Status",
    "Brand",
    "Process",
    "Shift",
    "Start",
    "End",
]
COVERAGE_HEADERS = [
    "Date",
    "Brand",
    "Process",
    "Shift",
    "Start",
    "End",
    "Minimum Staff",
    "Assigned Staff",
    "Shortage",
    "Covered",
]
CONFLICT_HEADERS = [
    "Date",
    "Type",
    "Severity",
    "Status",
    "Hard Constraint",
    "Employee",
    "Brand",
    "Process",
    "Explanation",
]
CHANGE_HEADERS = ["Changed At", "Action", "Changed By", "Summary"]


@dataclass(frozen=True)
class RosterReport:
    roster: RosterVersion
    view: ReportView
    date_from: date
    date_to: date
    sheets: list[tuple[str, list[list[Any]]]]
    analytics: dict[str, list[dict[str, Any]]]


def _month_bounds(year: int, month: int) -> tuple[date, date]:
    start = date(year, month, 1)
    if month == 12:
        end = date(year + 1, 1, 1) - timedelta(days=1)
    else:
        end = date(year, month + 1, 1) - timedelta(days=1)
    return start, end


def _day_range(start: date, end: date) -> list[date]:
    return [start + timedelta(days=offset) for offset in range((end - start).days + 1)]


def _entry_minutes(entry: RosterEntry) -> int:
    start = entry.start_time.hour * 60 + entry.start_time.minute
    end = entry.end_time.hour * 60 + entry.end_time.minute
    return end - start


def _report_roster(db: Session, roster_id: UUID) -> RosterVersion:
    roster = db.get(RosterVersion, roster_id)
    if roster is None:
        raise HTTPException(status_code=404, detail="Roster version not found")
    if roster.solver_status not in {
        RosterSolverStatus.OPTIMAL,
        RosterSolverStatus.FEASIBLE,
    }:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Cannot export a roster with solver status {roster.solver_status.value}.",
        )
    return roster


def list_report_rosters(
    db: Session,
    current_user: Employee,
    year: int | None = None,
    month: int | None = None,
) -> list[dict[str, Any]]:
    is_manager = current_user.role in {
        EmployeeRole.ADMIN,
        EmployeeRole.OPERATIONS_MANAGER,
    }
    query = select(
        RosterVersion,
        func.count(RosterEntry.id).label("entry_count"),
    ).outerjoin(
        RosterEntry, RosterEntry.roster_version_id == RosterVersion.id
    ).outerjoin(Employee, Employee.id == RosterEntry.employee_id)
    query = query.where(
        RosterVersion.solver_status.in_(
            [RosterSolverStatus.OPTIMAL, RosterSolverStatus.FEASIBLE]
        )
    )
    if not is_manager:
        query = query.where(RosterVersion.is_published.is_(True))
        if current_user.role == EmployeeRole.POD_LEAD:
            query = query.where(Employee.pod_id == current_user.pod_id)
        else:
            query = query.where(RosterEntry.employee_id == current_user.id)
    if year is not None:
        query = query.where(RosterVersion.year == year)
    if month is not None:
        query = query.where(RosterVersion.month == month)
    query = query.group_by(RosterVersion.id).order_by(
        RosterVersion.year.desc(),
        RosterVersion.month.desc(),
        RosterVersion.version_number.desc(),
    )
    return [
        {
            "id": roster.id,
            "year": roster.year,
            "month": roster.month,
            "version_number": roster.version_number,
            "solver_status": roster.solver_status,
            "is_published": roster.is_published,
            "entry_count": int(entry_count),
            "created_at": roster.created_at,
        }
        for roster, entry_count in db.execute(query).all()
    ]


def _visible_employee_ids(db: Session, current_user: Employee) -> set[UUID]:
    query = select(Employee.id)
    if current_user.role == EmployeeRole.POD_LEAD:
        query = query.where(Employee.pod_id == current_user.pod_id)
    elif current_user.role == EmployeeRole.EMPLOYEE:
        query = query.where(Employee.id == current_user.id)
    return set(db.scalars(query).all())


def _process_ids_for_scope(
    db: Session,
    roster_id: UUID,
    employee_ids: set[UUID],
    start: date,
    end: date,
) -> set[UUID]:
    if not employee_ids:
        return set()
    process_ids = set(
        db.scalars(
            select(EmployeeAssignment.process_id)
            .join(Process, Process.id == EmployeeAssignment.process_id)
            .where(
                EmployeeAssignment.employee_id.in_(employee_ids),
                EmployeeAssignment.is_active.is_(True),
                EmployeeAssignment.effective_from <= end,
                or_(
                    EmployeeAssignment.effective_to.is_(None),
                    EmployeeAssignment.effective_to >= start,
                ),
            )
        ).all()
    )
    process_ids.update(
        db.scalars(
            select(RosterEntry.process_id)
            .where(
                RosterEntry.roster_version_id == roster_id,
                RosterEntry.employee_id.in_(employee_ids),
                RosterEntry.work_date >= start,
                RosterEntry.work_date <= end,
            )
            .distinct()
        ).all()
    )
    return process_ids


def _snapshot_matches_scope(
    snapshot: Any,
    employee_ids: set[UUID],
    process_ids: set[UUID] | None,
    employee_selected: UUID | None,
    pod_selected: UUID | None,
    brand_selected: UUID | None,
    process_selected: UUID | None,
    db: Session,
) -> bool:
    if not isinstance(snapshot, dict):
        return False
    try:
        employee_id = UUID(snapshot["employee_id"]) if snapshot.get("employee_id") else None
        process_id = UUID(snapshot["process_id"]) if snapshot.get("process_id") else None
        brand_id = UUID(snapshot["brand_id"]) if snapshot.get("brand_id") else None
    except (TypeError, ValueError):
        return False
    if employee_id is not None and employee_id not in employee_ids:
        return False
    if employee_selected is not None and employee_id != employee_selected:
        return False
    if pod_selected is not None and (
        employee_id is None
        or (employee := db.get(Employee, employee_id)) is None
        or employee.pod_id != pod_selected
    ):
        return False
    if process_selected is not None and process_id != process_selected:
        return False
    if brand_selected is not None and brand_id != brand_selected:
        return False
    if process_ids is not None and process_id not in process_ids:
        return False
    return True


def build_roster_report(
    db: Session,
    roster_id: UUID,
    current_user: Employee,
    view: ReportView,
    employee_id: UUID | None = None,
    pod_id: UUID | None = None,
    brand_id: UUID | None = None,
    process_id: UUID | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
) -> RosterReport:
    roster = _report_roster(db, roster_id)
    month_start, month_end = _month_bounds(roster.year, roster.month)
    start = date_from or month_start
    end = date_to or month_end
    if start > end:
        raise HTTPException(status_code=422, detail="date_from must not be after date_to")
    if start < month_start or end > month_end:
        raise HTTPException(
            status_code=422,
            detail="Report date filters must be within the selected roster month.",
        )

    is_manager = current_user.role in {
        EmployeeRole.ADMIN,
        EmployeeRole.OPERATIONS_MANAGER,
    }
    if view == "company" and not is_manager:
        raise HTTPException(status_code=403, detail="Company-wide exports require a manager role.")
    if view == "pod" and current_user.role == EmployeeRole.EMPLOYEE:
        raise HTTPException(status_code=403, detail="Pod exports are not available to employees.")
    if current_user.role == EmployeeRole.POD_LEAD:
        if pod_id is not None and pod_id != current_user.pod_id:
            raise HTTPException(status_code=403, detail="You can only export your own pod.")
        pod_id = current_user.pod_id
    if current_user.role == EmployeeRole.EMPLOYEE:
        if view != "employee":
            raise HTTPException(status_code=403, detail="Employees can only export their own schedule.")
        if employee_id is not None and employee_id != current_user.id:
            raise HTTPException(status_code=403, detail="You can only export your own schedule.")
        employee_id = current_user.id
        if pod_id is not None and pod_id != current_user.pod_id:
            raise HTTPException(status_code=403, detail="You can only export your own schedule.")
        pod_id = current_user.pod_id
    if view == "employee" and employee_id is None:
        raise HTTPException(status_code=422, detail="Select an employee to export an employee schedule.")

    visible_ids = _visible_employee_ids(db, current_user)
    if employee_id is not None and employee_id not in visible_ids:
        raise HTTPException(status_code=403, detail="You do not have access to this employee.")
    scope_ids = (
        {employee_id}
        if employee_id is not None
        else {
            employee.id
            for employee in db.scalars(
                select(Employee).where(
                    Employee.id.in_(visible_ids) if visible_ids else False,
                    Employee.pod_id == pod_id if pod_id is not None else True,
                )
            ).all()
        }
    )
    if pod_id is not None and not is_manager and pod_id != current_user.pod_id:
        raise HTTPException(status_code=403, detail="You do not have access to this pod.")

    constrained_to_people = not is_manager or employee_id is not None or pod_id is not None
    scope_process_ids = (
        _process_ids_for_scope(db, roster.id, scope_ids, start, end)
        if constrained_to_people
        else None
    )
    if process_id is not None:
        selected_process = db.get(Process, process_id)
        if selected_process is None:
            raise HTTPException(status_code=404, detail="Process not found")
        if brand_id is not None and selected_process.brand_id != brand_id:
            raise HTTPException(
                status_code=422,
                detail="The selected process does not belong to the selected brand.",
            )
    if brand_id is not None and db.get(Brand, brand_id) is None:
        raise HTTPException(status_code=404, detail="Brand not found")
    if pod_id is not None and db.get(Pod, pod_id) is None:
        raise HTTPException(status_code=404, detail="Pod not found")
    if process_id is not None and scope_process_ids is not None and process_id not in scope_process_ids:
        raise HTTPException(status_code=403, detail="This process is outside your roster scope.")
    if brand_id is not None and scope_process_ids is not None:
        allowed_brand_ids = set(
            db.scalars(
                select(Process.brand_id).where(Process.id.in_(scope_process_ids))
            ).all()
        )
        if brand_id not in allowed_brand_ids:
            raise HTTPException(status_code=403, detail="This brand is outside your roster scope.")

    if process_id is not None:
        scope_process_ids = {process_id}
    elif brand_id is not None:
        brand_process_ids = set(
            db.scalars(select(Process.id).where(Process.brand_id == brand_id)).all()
        )
        scope_process_ids = (
            brand_process_ids
            if scope_process_ids is None
            else brand_process_ids.intersection(scope_process_ids)
        )

    entry_query = (
        select(RosterEntry, Employee, Pod, Process, Brand)
        .join(Employee, Employee.id == RosterEntry.employee_id)
        .join(Pod, Pod.id == Employee.pod_id)
        .join(Process, Process.id == RosterEntry.process_id)
        .join(Brand, Brand.id == RosterEntry.brand_id)
        .where(
            RosterEntry.roster_version_id == roster.id,
            RosterEntry.work_date >= start,
            RosterEntry.work_date <= end,
        )
    )
    if scope_ids:
        entry_query = entry_query.where(Employee.id.in_(scope_ids))
    else:
        entry_query = entry_query.where(False)
    if pod_id is not None:
        entry_query = entry_query.where(Employee.pod_id == pod_id)
    if scope_process_ids is not None:
        entry_query = entry_query.where(
            RosterEntry.process_id.in_(scope_process_ids)
            if scope_process_ids
            else False
        )
    raw_entries = db.execute(
        entry_query.order_by(
            RosterEntry.work_date,
            RosterEntry.start_time,
            Employee.full_name,
        )
    ).all()
    entry_records = [
        {
            "id": entry.id,
            "employee_id": employee.id,
            "employee_name": employee.full_name,
            "role": employee.role.value,
            "pod_id": pod.id,
            "pod_name": pod.name,
            "work_date": entry.work_date,
            "status": entry.status.value,
            "brand_id": brand.id,
            "brand_name": brand.name,
            "process_id": process.id,
            "process_name": process.name,
            "shift_code": entry.shift_code,
            "start_time": entry.start_time.strftime("%H:%M"),
            "end_time": entry.end_time.strftime("%H:%M"),
            "minutes": _entry_minutes(entry),
        }
        for entry, employee, pod, process, brand in raw_entries
    ]
    entry_employee_ids = {row["employee_id"] for row in entry_records}
    if scope_process_ids is None and view in {"brand", "process"}:
        scope_process_ids = {
            UUID(item["process_id"])
            for item in roster.coverage_summary
            if start <= date.fromisoformat(item["date"]) <= end
        } | {row["process_id"] for row in entry_records}

    if view in {"company", "pod"}:
        employee_query = select(Employee.id).where(
            Employee.is_active.is_(True),
            Employee.id.in_(visible_ids) if visible_ids else False,
        )
        if pod_id is not None:
            employee_query = employee_query.where(Employee.pod_id == pod_id)
        calendar_employee_ids = set(db.scalars(employee_query).all())
        calendar_employee_ids.update(entry_employee_ids)
    elif view == "employee":
        calendar_employee_ids = {employee_id} if employee_id is not None else set()
    else:
        assignment_employee_ids = set()
        if scope_process_ids:
            assignment_employee_ids = set(
                db.scalars(
                    select(EmployeeAssignment.employee_id).where(
                        EmployeeAssignment.process_id.in_(scope_process_ids),
                        EmployeeAssignment.employee_id.in_(visible_ids)
                        if not is_manager
                        else True,
                        EmployeeAssignment.is_active.is_(True),
                        EmployeeAssignment.effective_from <= end,
                        or_(
                            EmployeeAssignment.effective_to.is_(None),
                            EmployeeAssignment.effective_to >= start,
                        ),
                    )
                ).all()
            )
        calendar_employee_ids = assignment_employee_ids | entry_employee_ids
    if employee_id is not None:
        calendar_employee_ids.intersection_update({employee_id})

    employees = db.scalars(
        select(Employee)
        .where(Employee.id.in_(calendar_employee_ids) if calendar_employee_ids else False)
        .order_by(Employee.full_name)
    ).all()
    pods = {
        pod.id: pod
        for pod in db.scalars(
            select(Pod).where(
                Pod.id.in_({employee.pod_id for employee in employees})
                if employees
                else False
            )
        ).all()
    }

    date_values = _day_range(start, end)
    entries_by_day: dict[tuple[UUID, date], list[dict[str, Any]]] = defaultdict(list)
    for row in entry_records:
        entries_by_day[(row["employee_id"], row["work_date"])].append(row)

    leave_rows: dict[tuple[UUID, date], list[LeaveStatus]] = defaultdict(list)
    if calendar_employee_ids:
        leaves = db.scalars(
            select(Leave).where(
                Leave.employee_id.in_(calendar_employee_ids),
                Leave.start_date <= end,
                Leave.end_date >= start,
                Leave.status.in_([LeaveStatus.APPROVED, LeaveStatus.PENDING]),
            )
        ).all()
        for leave in leaves:
            for leave_date in date_values:
                if leave.start_date <= leave_date <= leave.end_date:
                    leave_rows[(leave.employee_id, leave_date)].append(leave.status)

    weekly_offs: dict[tuple[UUID, date], bool] = {}
    if calendar_employee_ids:
        off_rows = db.scalars(
            select(EmployeeWeeklyOff).where(
                EmployeeWeeklyOff.employee_id.in_(calendar_employee_ids),
                EmployeeWeeklyOff.is_active.is_(True),
                EmployeeWeeklyOff.effective_from <= end,
                or_(
                    EmployeeWeeklyOff.effective_to.is_(None),
                    EmployeeWeeklyOff.effective_to >= start,
                ),
            )
        ).all()
        for off in off_rows:
            for off_date in date_values:
                if (
                    off.day_of_week == off_date.weekday()
                    and off.effective_from <= off_date
                    and (off.effective_to is None or off.effective_to >= off_date)
                ):
                    weekly_offs[(off.employee_id, off_date)] = True

    detail_rows: list[list[Any]] = [DETAIL_HEADERS]
    calendar_rows: list[list[Any]] = [
        ["Employee ID", "Employee", "Role", "Pod"]
        + [day.isoformat() for day in date_values]
    ]
    for employee in employees:
        pod = pods.get(employee.pod_id)
        calendar_cells: list[str] = []
        for day in date_values:
            entries = entries_by_day.get((employee.id, day), [])
            leave_statuses = leave_rows.get((employee.id, day), [])
            if entries:
                day_status = "WORKING"
            elif LeaveStatus.APPROVED in leave_statuses:
                day_status = "LEAVE"
            elif LeaveStatus.PENDING in leave_statuses:
                day_status = "PENDING_LEAVE"
            elif weekly_offs.get((employee.id, day), False):
                day_status = "WEEKLY_OFF"
            else:
                day_status = "NOT_SCHEDULED"
            if entries:
                assignment_text = "\n".join(
                    f"{entry['brand_name']} / {entry['process_name']} · "
                    f"{entry['shift_code']} {entry['start_time']}-{entry['end_time']}"
                    for entry in entries
                )
                calendar_cells.append(f"WORKING\n{assignment_text}")
                for entry in entries:
                    detail_rows.append(
                        [
                            str(employee.id),
                            employee.full_name,
                            employee.role.value,
                            pod.name if pod else "",
                            day.isoformat(),
                            "WORKING",
                            entry["brand_name"],
                            entry["process_name"],
                            entry["shift_code"],
                            entry["start_time"],
                            entry["end_time"],
                        ]
                    )
            else:
                calendar_cells.append(day_status)
                detail_rows.append(
                    [
                        str(employee.id),
                        employee.full_name,
                        employee.role.value,
                        pod.name if pod else "",
                        day.isoformat(),
                        day_status,
                        "",
                        "",
                        "",
                        "",
                        "",
                    ]
                )
        calendar_rows.append(
            [
                str(employee.id),
                employee.full_name,
                employee.role.value,
                pods.get(employee.pod_id).name if pods.get(employee.pod_id) else "",
                *calendar_cells,
            ]
        )

    coverage_rows: list[list[Any]] = [COVERAGE_HEADERS]
    raw_coverage: list[dict[str, Any]] = []
    for requirement in roster.coverage_summary:
        requirement_date = date.fromisoformat(requirement["date"])
        if not start <= requirement_date <= end:
            continue
        requirement_process_id = UUID(requirement["process_id"])
        requirement_brand_id = UUID(requirement["brand_id"])
        if scope_process_ids is not None and requirement_process_id not in scope_process_ids:
            continue
        if brand_id is not None and requirement_brand_id != brand_id:
            continue
        raw_coverage.append(requirement)
        coverage_rows.append(
            [
                requirement["date"],
                requirement["brand_name"],
                requirement["process_name"],
                requirement["shift_code"],
                requirement["start_time"],
                requirement["end_time"],
                requirement["minimum_staff"],
                requirement["assigned_staff"],
                requirement["shortage"],
                "Yes" if requirement["covered"] else "No",
            ]
        )

    conflict_rows: list[list[Any]] = [CONFLICT_HEADERS]
    raw_conflicts = db.scalars(
        select(RosterConflict)
        .where(
            RosterConflict.roster_version_id == roster.id,
            RosterConflict.work_date >= start,
            RosterConflict.work_date <= end,
        )
        .order_by(RosterConflict.work_date, RosterConflict.severity, RosterConflict.conflict_type)
    ).all()
    selected_process_ids = scope_process_ids
    filtered_conflicts = []
    for conflict in raw_conflicts:
        if conflict.employee_id is not None and conflict.employee_id not in calendar_employee_ids:
            continue
        if (
            conflict.employee_id is None
            and selected_process_ids is not None
            and conflict.process_id not in selected_process_ids
        ):
            continue
        if brand_id is not None and conflict.brand_id != brand_id:
            continue
        if process_id is not None and conflict.process_id != process_id:
            continue
        filtered_conflicts.append(conflict)
        conflict_rows.append(
            [
                conflict.work_date.isoformat(),
                conflict.conflict_type.value,
                conflict.severity.value,
                conflict.resolution_status.value,
                "Yes" if conflict.is_hard_constraint else "No",
                conflict.employee_name or "",
                conflict.brand_name or "",
                conflict.process_name or "",
                conflict.explanation,
            ]
        )

    change_rows: list[list[Any]] = [CHANGE_HEADERS]
    raw_changes = db.scalars(
        select(RosterEditAudit)
        .where(RosterEditAudit.roster_version_id == roster.id)
        .order_by(RosterEditAudit.created_at, RosterEditAudit.id)
    ).all()
    for audit in raw_changes:
        changes = audit.changes if isinstance(audit.changes, dict) else {}
        snapshots = [changes.get("before"), changes.get("after")]
        if (
            (
                not is_manager
                or employee_id is not None
                or pod_id is not None
                or brand_id is not None
                or process_id is not None
            )
            and not any(
                _snapshot_matches_scope(
                    snapshot,
                    calendar_employee_ids,
                    selected_process_ids,
                    employee_id,
                    pod_id,
                    brand_id,
                    process_id,
                    db,
                )
                for snapshot in snapshots
            )
        ):
            continue
        summary_parts = []
        for snapshot in snapshots:
            if not isinstance(snapshot, dict):
                continue
            fields = [
                f"{label}: {snapshot[key]}"
                for key, label in (
                    ("employee_name", "employee"),
                    ("brand_name", "brand"),
                    ("process_name", "process"),
                    ("work_date", "date"),
                    ("shift_code", "shift"),
                )
                if snapshot.get(key)
            ]
            if fields:
                summary_parts.append(", ".join(fields))
        changed_by = audit.changed_by.full_name if audit.changed_by is not None else ""
        change_rows.append(
            [
                audit.created_at.isoformat(),
                audit.action,
                changed_by,
                " → ".join(summary_parts) if summary_parts else "Audit recorded without entry snapshot details",
            ]
        )

    analytics = _build_analytics(
        entry_records,
        employees,
        pods,
        weekly_offs,
        raw_coverage,
        filtered_conflicts,
        change_rows,
    )
    analytics_sheet = _analytics_sheet(analytics)
    sheets = [
        ("Roster Detail", detail_rows),
        ("Employee Calendar", calendar_rows),
        ("Coverage Summary", coverage_rows),
        ("Conflict Summary", conflict_rows),
        ("Analytics", analytics_sheet),
        ("Roster Changes", change_rows),
    ]
    return RosterReport(
        roster=roster,
        view=view,
        date_from=start,
        date_to=end,
        sheets=sheets,
        analytics=analytics,
    )


def _build_analytics(
    entries: list[dict[str, Any]],
    employees: list[Employee],
    pods: dict[UUID, Pod],
    weekly_offs: dict[tuple[UUID, date], bool],
    coverage: list[dict[str, Any]],
    conflicts: list[RosterConflict],
    change_rows: list[list[Any]],
) -> dict[str, list[dict[str, Any]]]:
    employee_labels = {
        employee.id: {
            "employee_id": str(employee.id),
            "employee": employee.full_name,
            "role": employee.role.value,
            "pod": pods[employee.pod_id].name if employee.pod_id in pods else "",
        }
        for employee in employees
    }
    workload: dict[UUID, dict[str, int]] = defaultdict(
        lambda: {"shift_count": 0, "work_minutes": 0, "weekend_assignments": 0}
    )
    for employee in employees:
        workload[employee.id]
    weekend_groups: dict[tuple[date, str, str], int] = defaultdict(int)
    for entry in entries:
        values = workload[entry["employee_id"]]
        values["shift_count"] += 1
        values["work_minutes"] += entry["minutes"]
        if entry["work_date"].weekday() >= 5:
            values["weekend_assignments"] += 1
            weekend_groups[
                (entry["work_date"], entry["brand_name"], entry["process_name"])
            ] += 1
    employee_workload = [
        {
            **employee_labels[employee_id],
            **values,
            "work_hours": round(values["work_minutes"] / 60, 2),
        }
        for employee_id, values in sorted(
            workload.items(),
            key=lambda item: (-item[1]["work_minutes"], employee_labels[item[0]]["employee"]),
        )
    ]

    off_dates_by_employee: dict[UUID, set[date]] = defaultdict(set)
    for employee_id, off_date in weekly_offs:
        off_dates_by_employee[employee_id].add(off_date)
    weekly_off_counts: dict[int, set[UUID]] = defaultdict(set)
    for employee_id, off_dates in off_dates_by_employee.items():
        for off_date in off_dates:
            weekly_off_counts[off_date.weekday()].add(employee_id)
    weekly_off_distribution = [
        {
            "weekday": weekday,
            "weekday_name": (date(2024, 1, 1) + timedelta(days=weekday)).strftime("%A"),
            "configured_off_occurrences": sum(
                1
                for employee_id, off_date in weekly_offs
                if off_date.weekday() == weekday
            ),
            "employees": len(weekly_off_counts[weekday]),
        }
        for weekday in range(7)
    ]
    weekend_assignments = [
        {
            "date": work_date.isoformat(),
            "brand": brand,
            "process": process,
            "assignment_count": count,
        }
        for (work_date, brand, process), count in sorted(weekend_groups.items())
    ]
    brand_coverage = _aggregate_coverage(coverage, "brand_id", "brand_name")
    process_coverage = _aggregate_coverage(coverage, "process_id", "process_name")
    conflict_groups: dict[tuple[date, str, str, str], int] = defaultdict(int)
    for conflict in conflicts:
        conflict_groups[
            (
                conflict.work_date,
                conflict.conflict_type.value,
                conflict.severity.value,
                conflict.resolution_status.value,
            )
        ] += 1
    conflict_trends = [
        {
            "date": work_date.isoformat(),
            "conflict_type": conflict_type,
            "severity": severity,
            "resolution_status": resolution_status,
            "count": count,
        }
        for (work_date, conflict_type, severity, resolution_status), count in sorted(
            conflict_groups.items()
        )
    ]
    roster_changes = [
        {
            "changed_at": change_rows[index][0],
            "action": change_rows[index][1],
            "changed_by": change_rows[index][2],
            "summary": change_rows[index][3],
        }
        for index in range(1, len(change_rows))
    ]
    return {
        "employee_workload": employee_workload,
        "weekly_off_distribution": weekly_off_distribution,
        "weekend_assignments": weekend_assignments,
        "brand_coverage": brand_coverage,
        "process_coverage": process_coverage,
        "conflict_trends": conflict_trends,
        "roster_changes": roster_changes,
    }


def _aggregate_coverage(
    coverage: list[dict[str, Any]], id_key: str, name_key: str
) -> list[dict[str, Any]]:
    totals: dict[str, dict[str, Any]] = {}
    for item in coverage:
        key = str(item[id_key])
        aggregate = totals.setdefault(
            key,
            {
                id_key: key,
                name_key: item[name_key],
                "required_staff": 0,
                "assigned_staff": 0,
                "total_shifts": 0,
                "covered_shifts": 0,
                "shortage": 0,
            },
        )
        aggregate["required_staff"] += item["minimum_staff"]
        aggregate["assigned_staff"] += item["assigned_staff"]
        aggregate["total_shifts"] += 1
        aggregate["covered_shifts"] += int(bool(item["covered"]))
        aggregate["shortage"] += item["shortage"]
    for aggregate in totals.values():
        aggregate["coverage_percent"] = (
            round(
                aggregate["covered_shifts"] / aggregate["total_shifts"] * 100,
                1,
            )
            if aggregate["total_shifts"]
            else 0.0
        )
    return sorted(totals.values(), key=lambda item: item[name_key])


def _analytics_sheet(analytics: dict[str, list[dict[str, Any]]]) -> list[list[Any]]:
    sections = [
        ("Employee workload", "employee_workload"),
        ("Weekly-off distribution", "weekly_off_distribution"),
        ("Weekend assignments", "weekend_assignments"),
        ("Brand coverage", "brand_coverage"),
        ("Process coverage", "process_coverage"),
        ("Conflict trends", "conflict_trends"),
    ]
    rows: list[list[Any]] = []
    for label, key in sections:
        values = analytics[key]
        rows.append([label])
        headers = list(values[0].keys()) if values else ["No records"]
        rows.append(headers)
        rows.extend([[value.get(header) for header in headers] for value in values])
        rows.append([])
    return rows


def _safe_cell(value: Any) -> Any:
    if isinstance(value, str) and value.startswith(("=", "+", "-", "@", "\t", "\r")):
        return "'" + value
    return value


def create_csv(report: RosterReport) -> str:
    output = io.StringIO(newline="")
    writer = csv.writer(output)
    for row in report.sheets[0][1]:
        writer.writerow([_safe_cell(value) for value in row])
    return output.getvalue()


def create_excel(report: RosterReport) -> bytes:
    workbook = Workbook()
    workbook.remove(workbook.active)
    for sheet_name, rows in report.sheets:
        worksheet = workbook.create_sheet(sheet_name)
        for row in rows:
            worksheet.append([_safe_cell(value) for value in row])
        worksheet.freeze_panes = "A2" if sheet_name != "Analytics" else "A1"
        worksheet.sheet_view.showGridLines = False
        if sheet_name != "Analytics" and worksheet.max_row > 1:
            worksheet.auto_filter.ref = worksheet.dimensions
            for cell in worksheet[1]:
                cell.font = Font(bold=True, color="FFFFFF")
                cell.fill = PatternFill("solid", fgColor="376B4D")
                cell.alignment = Alignment(vertical="center")
            worksheet.row_dimensions[1].height = 24
        elif sheet_name == "Analytics":
            for row in worksheet.iter_rows():
                if row[0].value and row[1].value is None:
                    row[0].font = Font(bold=True, color="FFFFFF")
                    row[0].fill = PatternFill("solid", fgColor="376B4D")
                elif row[0].value is not None and row[1].value is not None:
                    for cell in row:
                        cell.font = Font(bold=True)
                        cell.fill = PatternFill("solid", fgColor="E7F0E9")
        for column_index in range(1, worksheet.max_column + 1):
            column_letter = get_column_letter(column_index)
            values = (
                worksheet.cell(row=row_index, column=column_index).value
                for row_index in range(1, worksheet.max_row + 1)
            )
            max_width = max(
                (len(str(value)) for value in values if value is not None),
                default=10,
            )
            worksheet.column_dimensions[column_letter].width = min(
                max(max_width + 2, 12),
                44,
            )
        if sheet_name == "Employee Calendar":
            worksheet.freeze_panes = "E2"
    buffer = io.BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


def google_sheets_values(report: RosterReport) -> list[dict[str, Any]]:
    return [
        {
            "range": f"'{sheet_name}'!A1",
            "values": [[_safe_cell(value) for value in row] for row in rows],
        }
        for sheet_name, rows in report.sheets
    ]
