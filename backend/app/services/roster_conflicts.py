from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta, timezone
from hashlib import sha256
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.models import (
    Brand,
    CompOffRecord,
    CompOffStatus,
    Employee,
    EmployeeAssignment,
    EmployeeAvailability,
    EmployeeScheduleException,
    EmployeeWeeklyOff,
    Holiday,
    HolidayPolicy,
    HolidayProcessOverride,
    Leave,
    LeaveStatus,
    OperatingCalendar,
    OperatingRule,
    Process,
    RosterConflict,
    RosterConflictSeverity,
    RosterConflictStatus,
    RosterConflictType,
    RosterEntry,
    RosterVersion,
    WeeklyOffPreference,
)
from app.services.roster_generation import _availability_allows, _build_problem


@dataclass
class ConflictIssue:
    conflict_type: RosterConflictType
    severity: RosterConflictSeverity
    work_date: date
    brand_id: UUID | None
    process_id: UUID | None
    employee_id: UUID | None
    affected_entry_id: UUID | None
    explanation: str
    suggested_resolution: str
    operating_rule_id: UUID | None = None
    related_entry_id: UUID | None = None
    details: dict[str, Any] = field(default_factory=dict)
    backup_recommendations: list[dict[str, Any]] = field(default_factory=list)

    @property
    def fingerprint(self) -> str:
        identity = "|".join(
            (
                self.conflict_type.value,
                self.work_date.isoformat(),
                str(self.brand_id or ""),
                str(self.process_id or ""),
                str(self.employee_id or ""),
                str(self.affected_entry_id or ""),
                str(self.related_entry_id or ""),
            )
        )
        return sha256(identity.encode("utf-8")).hexdigest()


@dataclass
class ConflictContext:
    roster: RosterVersion
    entries: list[RosterEntry]
    external_entries: list[RosterEntry]
    employees: dict[UUID, Employee]
    processes: dict[UUID, Process]
    brands: dict[UUID, Brand]
    rules: dict[UUID, OperatingRule]
    assignments: dict[tuple[UUID, UUID], list[EmployeeAssignment]]
    availability: dict[tuple[UUID, int], list[EmployeeAvailability]]
    exceptions: dict[tuple[UUID, date], list[EmployeeScheduleException]]
    weekly_offs: dict[UUID, list[EmployeeWeeklyOff]]
    preferences: dict[UUID, list[WeeklyOffPreference]]
    leaves: dict[UUID, list[Leave]]
    comp_offs: dict[UUID, list[CompOffRecord]]
    calendars: dict[UUID, list[OperatingCalendar]]
    holidays: dict[date, Holiday]
    overrides: dict[tuple[UUID, UUID], HolidayProcessOverride]
    rules_by_process_weekday: dict[tuple[UUID, int], list[OperatingRule]]


def _minutes(value: time) -> int:
    return value.hour * 60 + value.minute


def _entry_duration(entry: RosterEntry) -> int:
    return _minutes(entry.end_time) - _minutes(entry.start_time)


def _overlaps(first: RosterEntry, second: RosterEntry) -> bool:
    return first.start_time < second.end_time and second.start_time < first.end_time


def _active_on(row: Any, on_date: date) -> bool:
    return row.effective_from <= on_date and (
        row.effective_to is None or row.effective_to >= on_date
    )


def _load_context(db: Session, roster: RosterVersion) -> ConflictContext:
    entries = db.scalars(
        select(RosterEntry)
        .where(RosterEntry.roster_version_id == roster.id)
        .order_by(RosterEntry.work_date, RosterEntry.start_time, RosterEntry.id)
    ).all()
    first_date = date(roster.year, roster.month, 1)
    last_date = date(roster.year, roster.month, 1) + timedelta(days=40)
    last_date = last_date.replace(day=1) - timedelta(days=1)
    external_entries = db.scalars(
        select(RosterEntry)
        .join(RosterVersion, RosterVersion.id == RosterEntry.roster_version_id)
        .where(
            RosterVersion.is_published.is_(True),
            RosterVersion.id != roster.id,
            or_(
                RosterVersion.year != roster.year,
                RosterVersion.month != roster.month,
            ),
            RosterEntry.work_date >= first_date - timedelta(days=6),
            RosterEntry.work_date <= last_date + timedelta(days=6),
        )
    ).all()
    employees = {
        row.id: row
        for row in db.scalars(select(Employee)).all()
    }
    process_rows = db.execute(
        select(Process, Brand).join(Brand, Brand.id == Process.brand_id)
    ).all()
    processes = {process.id: process for process, _ in process_rows}
    brands = {brand.id: brand for _, brand in process_rows}
    employee_ids = set(employees)
    process_ids = set(processes)
    rules = {
        row.id: row
        for row in db.scalars(
            select(OperatingRule).where(
                OperatingRule.process_id.in_(process_ids)
            )
        ).all()
    } if process_ids else {}
    rules_by_process_weekday: dict[tuple[UUID, int], list[OperatingRule]] = defaultdict(list)
    for row in rules.values():
        rules_by_process_weekday[(row.process_id, row.day_of_week)].append(row)

    assignments: dict[tuple[UUID, UUID], list[EmployeeAssignment]] = defaultdict(list)
    if employee_ids and process_ids:
        for row in db.scalars(
            select(EmployeeAssignment).where(
                EmployeeAssignment.employee_id.in_(employee_ids),
                EmployeeAssignment.process_id.in_(process_ids),
            )
        ).all():
            assignments[(row.employee_id, row.process_id)].append(row)

    availability: dict[tuple[UUID, int], list[EmployeeAvailability]] = defaultdict(list)
    weekly_offs: dict[UUID, list[EmployeeWeeklyOff]] = defaultdict(list)
    preferences: dict[UUID, list[WeeklyOffPreference]] = defaultdict(list)
    exceptions: dict[tuple[UUID, date], list[EmployeeScheduleException]] = defaultdict(list)
    leaves: dict[UUID, list[Leave]] = defaultdict(list)
    comp_offs: dict[UUID, list[CompOffRecord]] = defaultdict(list)
    if employee_ids:
        for row in db.scalars(
            select(EmployeeAvailability).where(
                EmployeeAvailability.employee_id.in_(employee_ids)
            )
        ).all():
            availability[(row.employee_id, row.day_of_week)].append(row)
        for row in db.scalars(
            select(EmployeeWeeklyOff).where(
                EmployeeWeeklyOff.employee_id.in_(employee_ids),
                EmployeeWeeklyOff.is_active.is_(True),
                EmployeeWeeklyOff.effective_from <= last_date,
                or_(
                    EmployeeWeeklyOff.effective_to.is_(None),
                    EmployeeWeeklyOff.effective_to >= first_date,
                ),
            )
        ).all():
            weekly_offs[row.employee_id].append(row)
        for row in db.scalars(
            select(WeeklyOffPreference).where(
                WeeklyOffPreference.employee_id.in_(employee_ids)
            )
        ).all():
            preferences[row.employee_id].append(row)
        for row in db.scalars(
            select(EmployeeScheduleException).where(
                EmployeeScheduleException.employee_id.in_(employee_ids),
                EmployeeScheduleException.exception_date >= first_date,
                EmployeeScheduleException.exception_date <= last_date,
            )
        ).all():
            exceptions[(row.employee_id, row.exception_date)].append(row)
        for row in db.scalars(
            select(Leave).where(
                Leave.employee_id.in_(employee_ids),
                Leave.status == LeaveStatus.APPROVED,
                Leave.start_date <= last_date,
                Leave.end_date >= first_date,
            )
        ).all():
            leaves[row.employee_id].append(row)
        for row in db.scalars(
            select(CompOffRecord).where(
                CompOffRecord.employee_id.in_(employee_ids),
                CompOffRecord.status == CompOffStatus.USED,
                CompOffRecord.used_on >= first_date,
                CompOffRecord.used_on <= last_date,
            )
        ).all():
            comp_offs[row.employee_id].append(row)

    calendars: dict[UUID, list[OperatingCalendar]] = defaultdict(list)
    if process_ids:
        for row in db.scalars(
            select(OperatingCalendar).where(
                OperatingCalendar.process_id.in_(process_ids),
                OperatingCalendar.effective_from <= last_date,
                or_(
                    OperatingCalendar.effective_to.is_(None),
                    OperatingCalendar.effective_to >= first_date,
                ),
            )
        ).all():
            calendars[row.process_id].append(row)
    holidays = {
        row.date: row
        for row in db.scalars(
            select(Holiday).where(Holiday.date >= first_date, Holiday.date <= last_date)
        ).all()
    }
    overrides: dict[tuple[UUID, UUID], HolidayProcessOverride] = {}
    holiday_ids = {row.id for row in holidays.values()}
    if process_ids and holiday_ids:
        overrides = {
            (row.process_id, row.holiday_id): row
            for row in db.scalars(
                select(HolidayProcessOverride).where(
                    HolidayProcessOverride.process_id.in_(process_ids),
                    HolidayProcessOverride.holiday_id.in_(holiday_ids),
                )
            ).all()
        }

    return ConflictContext(
        roster=roster,
        entries=entries,
        external_entries=external_entries,
        employees=employees,
        processes=processes,
        brands=brands,
        rules=rules,
        assignments=assignments,
        availability=availability,
        exceptions=exceptions,
        weekly_offs=weekly_offs,
        preferences=preferences,
        leaves=leaves,
        comp_offs=comp_offs,
        calendars=calendars,
        holidays=holidays,
        overrides=overrides,
        rules_by_process_weekday=rules_by_process_weekday,
    )


def _holiday_requires_coverage(
    context: ConflictContext, process_id: UUID, work_date: date
) -> bool:
    holiday = context.holidays.get(work_date)
    if holiday is None:
        return True
    override = context.overrides.get((process_id, holiday.id))
    if override is not None:
        return override.requires_coverage
    calendars = [
        row for row in context.calendars.get(process_id, [])
        if row.is_active and _active_on(row, work_date)
    ]
    if len(calendars) != 1:
        return False
    return calendars[0].public_holiday_policy == HolidayPolicy.OPERATE


def _hard_violation_for_employee(
    context: ConflictContext,
    employee: Employee,
    process_id: UUID,
    work_date: date,
    start_time: time,
    end_time: time,
) -> str | None:
    if not employee.is_active:
        return "Employee is inactive"
    if not context.processes.get(process_id, None) or not context.processes[process_id].is_active:
        return "Process is inactive"
    brand = context.brands.get(context.processes[process_id].brand_id)
    if brand is None or not brand.is_active:
        return "Brand is inactive"
    if not any(
        row.is_active and _active_on(row, work_date)
        for row in context.assignments.get((employee.id, process_id), [])
    ):
        return "Employee has no active assignment to this process on this date"
    if any(
        row.start_date <= work_date <= row.end_date
        for row in context.leaves.get(employee.id, [])
    ):
        return "Employee has approved leave on this date"
    if any(
        row.used_on == work_date
        for row in context.comp_offs.get(employee.id, [])
    ):
        return "Employee is using a comp-off on this date"
    if any(
        row.is_active
        and row.day_of_week == work_date.weekday()
        and _active_on(row, work_date)
        for row in context.weekly_offs.get(employee.id, [])
    ):
        return "Date is an employee's configured weekly off"
    if not _availability_allows(
        employee.id,
        process_id,
        work_date,
        start_time,
        end_time,
        context.availability,
        context.exceptions,
    ):
        return "Employee is unavailable for this shift"
    return None


def _candidate_recommendations(
    context: ConflictContext, issue: ConflictIssue
) -> list[dict[str, Any]]:
    entry_by_id = {entry.id: entry for entry in context.entries}
    target = entry_by_id.get(issue.affected_entry_id)
    mode = "ADD" if target is None else "REPLACE"
    if (
        issue.conflict_type == RosterConflictType.CAPACITY_EXCEEDED
        and "maximum_staff" in issue.details
    ):
        return []
    if issue.process_id is None or issue.operating_rule_id is None:
        return []
    rule = context.rules.get(issue.operating_rule_id)
    if (
        rule is None
        or not rule.is_active
        or not _active_on(rule, issue.work_date)
        or rule.process_id != issue.process_id
    ):
        return []
    if (
        issue.conflict_type == RosterConflictType.HOLIDAY_VIOLATION
        and not _holiday_requires_coverage(context, issue.process_id, issue.work_date)
    ):
        return []

    removed_entry_ids = {target.id} if target is not None else set()
    same_requirement = [
        entry for entry in context.entries
        if entry.id not in removed_entry_ids
        and entry.work_date == issue.work_date
        and entry.operating_rule_id == rule.id
    ]
    if (
        mode == "ADD"
        and rule.max_staff is not None
        and len({entry.employee_id for entry in same_requirement}) >= rule.max_staff
    ):
        return []
    existing_same_requirement = {entry.employee_id for entry in same_requirement}
    team_pods = [
        context.employees[entry.employee_id].pod_id
        for entry in same_requirement
        if entry.employee_id in context.employees
    ]
    pod_counts: dict[UUID, int] = defaultdict(int)
    for pod_id in team_pods:
        pod_counts[pod_id] += 1
    preferred_pod = max(pod_counts, key=pod_counts.get) if pod_counts else None
    week_start = issue.work_date - timedelta(days=issue.work_date.weekday())
    week_end = week_start + timedelta(days=6)
    shift_minutes = _minutes(rule.end_time) - _minutes(rule.start_time)
    ranked: list[tuple[float, dict[str, Any]]] = []

    for employee in context.employees.values():
        if employee.id in existing_same_requirement:
            continue
        reason = _hard_violation_for_employee(
            context,
            employee,
            issue.process_id,
            issue.work_date,
            rule.start_time,
            rule.end_time,
        )
        if reason is not None:
            continue
        employee_entries = [
            entry for entry in context.entries
            if entry.employee_id == employee.id
            and entry.id not in removed_entry_ids
        ] + [
            entry for entry in context.external_entries
            if entry.employee_id == employee.id
        ]
        if any(
            entry.work_date == issue.work_date
            and entry.start_time < rule.end_time
            and rule.start_time < entry.end_time
            for entry in employee_entries
        ):
            continue
        daily_minutes = sum(
            _entry_duration(entry)
            for entry in employee_entries
            if entry.work_date == issue.work_date
        )
        weekly_minutes = sum(
            _entry_duration(entry)
            for entry in employee_entries
            if week_start <= entry.work_date <= week_end
        )
        if daily_minutes + shift_minutes > employee.max_daily_work_minutes:
            continue
        if weekly_minutes + shift_minutes > employee.max_weekly_work_minutes:
            continue

        assignments = context.assignments.get((employee.id, issue.process_id), [])
        if not any(
            assignment.is_active and _active_on(assignment, issue.work_date)
            for assignment in assignments
        ):
            continue
        reasons = [
            "Active brand/process assignment is valid for this date",
            "No approved leave, comp-off, weekly-off, or availability conflict",
            "Daily and weekly capacity remain within configured limits",
        ]
        if preferred_pod is not None and employee.pod_id == preferred_pod:
            reasons.append("Matches the pod of most currently scheduled teammates")
        else:
            reasons.append("Adds cross-pod flexibility without changing other assignments")
        if any(
            preference.day_of_week == issue.work_date.weekday()
            for preference in context.preferences.get(employee.id, [])
        ):
            reasons.append("Has a preferred weekly-off on this day (soft preference)")

        daily_ratio = (
            (daily_minutes + shift_minutes) / employee.max_daily_work_minutes
            if employee.max_daily_work_minutes
            else 1.0
        )
        weekly_ratio = (
            (weekly_minutes + shift_minutes) / employee.max_weekly_work_minutes
            if employee.max_weekly_work_minutes
            else 1.0
        )
        score = round(max(0.0, min(100.0, 100 - 25 * daily_ratio - 35 * weekly_ratio
                                   + (10 if employee.pod_id == preferred_pod else 0))), 1)
        ranked.append(
            (
                score,
                {
                    "employee_id": str(employee.id),
                    "employee_name": employee.full_name,
                    "pod_id": str(employee.pod_id),
                    "action": mode,
                    "score": score,
                    "reasons": reasons,
                    "daily_minutes_after": daily_minutes + shift_minutes,
                    "weekly_minutes_after": weekly_minutes + shift_minutes,
                },
            )
        )
    ranked.sort(key=lambda item: (-item[0], item[1]["employee_name"]))
    return [item[1] for item in ranked[:5]]


def _add_issue(
    issues: list[ConflictIssue],
    *,
    conflict_type: RosterConflictType,
    severity: RosterConflictSeverity,
    work_date: date,
    brand_id: UUID | None,
    process_id: UUID | None,
    employee_id: UUID | None,
    entry: RosterEntry | None,
    explanation: str,
    suggested_resolution: str,
    related_entry: RosterEntry | None = None,
    details: dict[str, Any] | None = None,
    operating_rule_id: UUID | None = None,
) -> None:
    issues.append(
        ConflictIssue(
            conflict_type=conflict_type,
            severity=severity,
            work_date=work_date,
            brand_id=brand_id,
            process_id=process_id,
            employee_id=employee_id,
            affected_entry_id=entry.id if entry is not None else None,
            operating_rule_id=(
                entry.operating_rule_id if entry is not None else operating_rule_id
            ),
            related_entry_id=related_entry.id if related_entry is not None else None,
            explanation=explanation,
            suggested_resolution=suggested_resolution,
            details=details or {},
        )
    )


def _detect(context: ConflictContext) -> list[ConflictIssue]:
    issues: list[ConflictIssue] = []
    entries_by_requirement: dict[tuple[date, UUID], list[RosterEntry]] = defaultdict(list)
    entries_by_employee_date: dict[tuple[UUID, date], list[RosterEntry]] = defaultdict(list)
    entries_by_employee: dict[UUID, list[RosterEntry]] = defaultdict(list)
    for entry in context.entries:
        entries_by_requirement[(entry.work_date, entry.operating_rule_id)].append(entry)
        entries_by_employee_date[(entry.employee_id, entry.work_date)].append(entry)
        entries_by_employee[entry.employee_id].append(entry)

        employee = context.employees.get(entry.employee_id)
        process = context.processes.get(entry.process_id)
        brand = context.brands.get(entry.brand_id)
        rule = context.rules.get(entry.operating_rule_id)
        if employee is not None:
            assignment_rows = context.assignments.get((employee.id, entry.process_id), [])
            active_assignment = any(
                row.is_active and _active_on(row, entry.work_date)
                for row in assignment_rows
            )
            if not active_assignment:
                expired = any(
                    row.effective_to is not None and row.effective_to < entry.work_date
                    for row in assignment_rows
                )
                _add_issue(
                    issues,
                    conflict_type=(
                        RosterConflictType.EXPIRED_ASSIGNMENT
                        if expired
                        else RosterConflictType.INVALID_ASSIGNMENT
                    ),
                    severity=RosterConflictSeverity.CRITICAL,
                    work_date=entry.work_date,
                    brand_id=entry.brand_id,
                    process_id=entry.process_id,
                    employee_id=employee.id,
                    entry=entry,
                    explanation=(
                        f"{employee.full_name} is scheduled after their process assignment expired."
                        if expired
                        else f"{employee.full_name} has no active assignment to this process."
                    ),
                    suggested_resolution="Replace the employee with an active, qualified backup or remove the shift.",
                    details={"assignment_status": "EXPIRED" if expired else "INVALID"},
                )
            if not employee.is_active:
                _add_issue(
                    issues,
                    conflict_type=RosterConflictType.INVALID_ASSIGNMENT,
                    severity=RosterConflictSeverity.CRITICAL,
                    work_date=entry.work_date,
                    brand_id=entry.brand_id,
                    process_id=entry.process_id,
                    employee_id=employee.id,
                    entry=entry,
                    explanation=f"{employee.full_name} is inactive but appears in this roster.",
                    suggested_resolution="Replace this entry with an active employee assigned to the process.",
                )
            approved_leave = next(
                (
                    leave for leave in context.leaves.get(employee.id, [])
                    if leave.start_date <= entry.work_date <= leave.end_date
                ),
                None,
            )
            if approved_leave is not None:
                _add_issue(
                    issues,
                    conflict_type=RosterConflictType.APPROVED_LEAVE,
                    severity=RosterConflictSeverity.CRITICAL,
                    work_date=entry.work_date,
                    brand_id=entry.brand_id,
                    process_id=entry.process_id,
                    employee_id=employee.id,
                    entry=entry,
                    explanation=f"{employee.full_name} is scheduled during approved leave.",
                    suggested_resolution="Replace the entry with an available employee assigned to this process.",
                    details={"leave_id": str(approved_leave.id)},
                )
            if any(row.used_on == entry.work_date for row in context.comp_offs.get(employee.id, [])):
                _add_issue(
                    issues,
                    conflict_type=RosterConflictType.APPROVED_LEAVE,
                    severity=RosterConflictSeverity.CRITICAL,
                    work_date=entry.work_date,
                    brand_id=entry.brand_id,
                    process_id=entry.process_id,
                    employee_id=employee.id,
                    entry=entry,
                    explanation=f"{employee.full_name} is scheduled on a used comp-off date.",
                    suggested_resolution="Replace the entry with an available employee assigned to this process.",
                )
            if any(
                row.is_active and row.day_of_week == entry.work_date.weekday()
                and _active_on(row, entry.work_date)
                for row in context.weekly_offs.get(employee.id, [])
            ):
                _add_issue(
                    issues,
                    conflict_type=RosterConflictType.WEEKLY_OFF,
                    severity=RosterConflictSeverity.HIGH,
                    work_date=entry.work_date,
                    brand_id=entry.brand_id,
                    process_id=entry.process_id,
                    employee_id=employee.id,
                    entry=entry,
                    explanation=f"{employee.full_name} is scheduled on a configured weekly off.",
                    suggested_resolution="Replace this entry or update the effective weekly-off record with manager approval.",
                )
            if not _availability_allows(
                employee.id,
                entry.process_id,
                entry.work_date,
                entry.start_time,
                entry.end_time,
                context.availability,
                context.exceptions,
            ):
                _add_issue(
                    issues,
                    conflict_type=RosterConflictType.UNAVAILABLE,
                    severity=RosterConflictSeverity.CRITICAL,
                    work_date=entry.work_date,
                    brand_id=entry.brand_id,
                    process_id=entry.process_id,
                    employee_id=employee.id,
                    entry=entry,
                    explanation=f"{employee.full_name} is unavailable for the scheduled shift.",
                    suggested_resolution="Replace the employee with an available process-qualified backup.",
                )
            preference = next(
                (
                    row for row in context.preferences.get(employee.id, [])
                    if row.day_of_week == entry.work_date.weekday()
                ),
                None,
            )
            if preference is not None:
                _add_issue(
                    issues,
                    conflict_type=RosterConflictType.PREFERENCE_VIOLATION,
                    severity=RosterConflictSeverity.MEDIUM,
                    work_date=entry.work_date,
                    brand_id=entry.brand_id,
                    process_id=entry.process_id,
                    employee_id=employee.id,
                    entry=entry,
                    explanation=f"{employee.full_name} is working on a preferred weekly-off day.",
                    suggested_resolution="Consider an eligible replacement if coverage and hard constraints remain satisfied.",
                    details={"preference_rank": preference.preference_rank},
                )
        if process is None or not process.is_active or brand is None or not brand.is_active:
            _add_issue(
                issues,
                conflict_type=RosterConflictType.INVALID_ASSIGNMENT,
                severity=RosterConflictSeverity.CRITICAL,
                work_date=entry.work_date,
                brand_id=entry.brand_id,
                process_id=entry.process_id,
                employee_id=entry.employee_id,
                entry=entry,
                explanation="Roster entry references an inactive or invalid brand/process.",
                suggested_resolution="Remove the invalid entry or reactivate the intended brand/process.",
            )
        if (
            rule is None
            or not rule.is_active
            or rule.process_id != entry.process_id
            or not _active_on(rule, entry.work_date)
            or rule.shift_code != entry.shift_code
            or rule.start_time != entry.start_time
            or rule.end_time != entry.end_time
        ):
            _add_issue(
                issues,
                conflict_type=RosterConflictType.INVALID_ASSIGNMENT,
                severity=RosterConflictSeverity.HIGH,
                work_date=entry.work_date,
                brand_id=entry.brand_id,
                process_id=entry.process_id,
                employee_id=entry.employee_id,
                entry=entry,
                explanation="Scheduled shift does not match an active operating rule for this process and date.",
                suggested_resolution="Regenerate the roster using the current operating calendar and rules.",
            )
        if (
            entry.work_date in context.holidays
            and process is not None
            and not _holiday_requires_coverage(context, process.id, entry.work_date)
        ):
            _add_issue(
                issues,
                conflict_type=RosterConflictType.HOLIDAY_VIOLATION,
                severity=RosterConflictSeverity.HIGH,
                work_date=entry.work_date,
                brand_id=entry.brand_id,
                process_id=entry.process_id,
                employee_id=entry.employee_id,
                entry=entry,
                explanation="This brand/process is closed on the public holiday, but the roster assigns coverage.",
                suggested_resolution="Remove this shift or obtain approval to change the process-specific holiday policy.",
            )

    for work_date, rules_for_day in _rules_for_roster(context):
        for rule in rules_for_day:
            current_entries = entries_by_requirement.get((work_date, rule.id), [])
            assigned_count = len({entry.employee_id for entry in current_entries})
            brand = context.brands.get(context.processes[rule.process_id].brand_id)
            process = context.processes[rule.process_id]
            if assigned_count == 0:
                _add_issue(
                    issues,
                    conflict_type=RosterConflictType.UNCOVERED_SHIFT,
                    severity=RosterConflictSeverity.HIGH,
                    work_date=work_date,
                    brand_id=brand.id if brand else None,
                    process_id=process.id,
                    employee_id=None,
                    entry=None,
                    explanation=f"{brand.name if brand else 'Brand'} / {process.name} has no staff for {rule.shift_code}; {rule.min_staff} required.",
                    suggested_resolution="Add a qualified available employee assigned to this process.",
                    details={
                        "operating_rule_id": str(rule.id),
                        "minimum_staff": rule.min_staff,
                        "assigned_staff": assigned_count,
                    },
                    operating_rule_id=rule.id,
                )
            elif assigned_count < rule.min_staff:
                _add_issue(
                    issues,
                    conflict_type=RosterConflictType.INSUFFICIENT_STAFFING,
                    severity=RosterConflictSeverity.HIGH,
                    work_date=work_date,
                    brand_id=brand.id if brand else None,
                    process_id=process.id,
                    employee_id=None,
                    entry=None,
                    explanation=f"{brand.name if brand else 'Brand'} / {process.name} has {assigned_count} of {rule.min_staff} required staff for {rule.shift_code}.",
                    suggested_resolution="Add qualified employees until minimum staffing is met.",
                    details={
                        "operating_rule_id": str(rule.id),
                        "minimum_staff": rule.min_staff,
                        "assigned_staff": assigned_count,
                    },
                    operating_rule_id=rule.id,
                )
            if rule.max_staff is not None and assigned_count > rule.max_staff:
                first_entry = current_entries[0] if current_entries else None
                _add_issue(
                    issues,
                    conflict_type=RosterConflictType.CAPACITY_EXCEEDED,
                    severity=RosterConflictSeverity.HIGH,
                    work_date=work_date,
                    brand_id=brand.id if brand else None,
                    process_id=process.id,
                    employee_id=first_entry.employee_id if first_entry else None,
                    entry=first_entry,
                    explanation=f"{brand.name if brand else 'Brand'} / {process.name} has {assigned_count} staff, above the configured maximum of {rule.max_staff}.",
                    suggested_resolution="Remove excess assignments while preserving minimum required coverage.",
                    details={"maximum_staff": rule.max_staff, "assigned_staff": assigned_count},
                )

    for (employee_id, work_date), employee_entries in entries_by_employee_date.items():
        employee = context.employees.get(employee_id)
        if employee is None:
            continue
        for index, first in enumerate(employee_entries):
            for second in employee_entries[index + 1:]:
                if not _overlaps(first, second):
                    continue
                cross_brand = first.brand_id != second.brand_id
                _add_issue(
                    issues,
                    conflict_type=(
                        RosterConflictType.CROSS_BRAND_CONFLICT
                        if cross_brand
                        else RosterConflictType.OVERLAPPING_ASSIGNMENT
                    ),
                    severity=RosterConflictSeverity.CRITICAL,
                    work_date=work_date,
                    brand_id=first.brand_id,
                    process_id=first.process_id,
                    employee_id=employee_id,
                    entry=first,
                    related_entry=second,
                    explanation=(
                        f"{employee.full_name} has overlapping shifts across brands."
                        if cross_brand
                        else f"{employee.full_name} has overlapping shifts in the same brand."
                    ),
                    suggested_resolution="Replace one of the conflicting entries with a qualified backup.",
                    details={
                        "related_entry_id": str(second.id),
                        "related_brand_id": str(second.brand_id),
                        "related_process_id": str(second.process_id),
                    },
                )
                for affected in (first, second):
                    count = len({
                        entry.employee_id
                        for entry in entries_by_requirement[
                            (affected.work_date, affected.operating_rule_id)
                        ]
                    })
                    rule = context.rules.get(affected.operating_rule_id)
                    if rule is not None and count <= rule.min_staff:
                        _add_issue(
                            issues,
                            conflict_type=RosterConflictType.COVERAGE_IMPACT,
                            severity=RosterConflictSeverity.HIGH,
                            work_date=affected.work_date,
                            brand_id=affected.brand_id,
                            process_id=affected.process_id,
                            employee_id=employee_id,
                            entry=affected,
                            related_entry=second if affected.id == first.id else first,
                            explanation="Resolving this employee's cross-shift conflict without a replacement would put this brand/process coverage below its minimum.",
                            suggested_resolution="Confirm a qualified replacement before removing or changing this assignment.",
                            details={
                                "assigned_staff": count,
                                "minimum_staff": rule.min_staff,
                                "related_entry_id": str(
                                    second.id if affected.id == first.id else first.id
                                ),
                            },
                        )

    for employee_id, employee_entries in entries_by_employee.items():
        employee = context.employees.get(employee_id)
        if employee is None:
            continue
        by_date: dict[date, list[RosterEntry]] = defaultdict(list)
        by_week: dict[date, list[RosterEntry]] = defaultdict(list)
        for entry in employee_entries:
            by_date[entry.work_date].append(entry)
            by_week[entry.work_date - timedelta(days=entry.work_date.weekday())].append(entry)
        for work_date, day_entries in by_date.items():
            total = sum(_entry_duration(entry) for entry in day_entries)
            if total > employee.max_daily_work_minutes:
                first = day_entries[0]
                _add_issue(
                    issues,
                    conflict_type=RosterConflictType.CAPACITY_EXCEEDED,
                    severity=RosterConflictSeverity.HIGH,
                    work_date=work_date,
                    brand_id=first.brand_id,
                    process_id=first.process_id,
                    employee_id=employee_id,
                    entry=first,
                    explanation=f"{employee.full_name} is scheduled for {total} minutes, above the daily limit of {employee.max_daily_work_minutes}.",
                    suggested_resolution="Replace one or more shifts to keep the employee within daily capacity.",
                    details={"actual_minutes": total, "limit_minutes": employee.max_daily_work_minutes},
                )
        for week_start, week_entries in by_week.items():
            total = sum(_entry_duration(entry) for entry in week_entries)
            if total > employee.max_weekly_work_minutes:
                first = min(week_entries, key=lambda row: row.work_date)
                _add_issue(
                    issues,
                    conflict_type=RosterConflictType.CAPACITY_EXCEEDED,
                    severity=RosterConflictSeverity.HIGH,
                    work_date=first.work_date,
                    brand_id=first.brand_id,
                    process_id=first.process_id,
                    employee_id=employee_id,
                    entry=first,
                    explanation=f"{employee.full_name} is scheduled for {total} minutes during the week of {week_start}, above the weekly limit of {employee.max_weekly_work_minutes}.",
                    suggested_resolution="Rebalance the employee's weekly shifts across qualified available staff.",
                    details={"actual_minutes": total, "limit_minutes": employee.max_weekly_work_minutes},
                )
    return issues


def _rules_for_roster(
    context: ConflictContext,
) -> list[tuple[date, list[OperatingRule]]]:
    first_date = date(context.roster.year, context.roster.month, 1)
    last_date = (first_date + timedelta(days=40)).replace(day=1) - timedelta(days=1)
    output: list[tuple[date, list[OperatingRule]]] = []
    for offset in range((last_date - first_date).days + 1):
        work_date = first_date + timedelta(days=offset)
        active_rules = [
            rule
            for (process_id, weekday), rules in context.rules_by_process_weekday.items()
            if weekday == work_date.weekday()
            and _holiday_requires_coverage(context, process_id, work_date)
            for rule in rules
            if rule.is_active and _active_on(rule, work_date) and rule.min_staff > 0
            and context.processes.get(process_id) is not None
            and context.processes[process_id].is_active
            and context.brands.get(context.processes[process_id].brand_id) is not None
            and context.brands[context.processes[process_id].brand_id].is_active
        ]
        if active_rules:
            output.append((work_date, active_rules))
    return output


def _refresh_coverage_summary(db: Session, roster: RosterVersion) -> None:
    problem = _build_problem(db, roster.year, roster.month)
    assigned: dict[tuple[date, UUID], set[UUID]] = defaultdict(set)
    for entry in db.scalars(
        select(RosterEntry).where(RosterEntry.roster_version_id == roster.id)
    ).all():
        assigned[(entry.work_date, entry.operating_rule_id)].add(entry.employee_id)
    roster.coverage_summary = [
        requirement.coverage_record(
            assigned=len(assigned.get(requirement.key, set())),
            shortage=max(
                0,
                requirement.min_staff
                - len(assigned.get(requirement.key, set())),
            ),
        )
        for requirement in problem.requirements
    ]


def detect_roster_conflicts(db: Session, roster: RosterVersion) -> list[RosterConflict]:
    context = _load_context(db, roster)
    issues = _detect(context)
    issue_by_fingerprint = {issue.fingerprint: issue for issue in issues}
    existing = {
        conflict.fingerprint: conflict
        for conflict in db.scalars(
            select(RosterConflict).where(RosterConflict.roster_version_id == roster.id)
        ).all()
    }
    now = datetime.now(timezone.utc)
    for fingerprint, issue in issue_by_fingerprint.items():
        issue.backup_recommendations = _candidate_recommendations(context, issue)
        issue.details["no_suitable_backup"] = not issue.backup_recommendations
        if issue.details["no_suitable_backup"]:
            issue.details["backup_message"] = "No suitable backup is available without violating a hard constraint."
        conflict = existing.get(fingerprint)
        if conflict is None:
            conflict = RosterConflict(
                roster_version_id=roster.id,
                fingerprint=fingerprint,
                conflict_type=issue.conflict_type,
                severity=issue.severity,
                is_hard_constraint=(
                    issue.conflict_type != RosterConflictType.PREFERENCE_VIOLATION
                ),
                work_date=issue.work_date,
                brand_id=issue.brand_id,
                process_id=issue.process_id,
                employee_id=issue.employee_id,
                affected_entry_id=issue.affected_entry_id,
                related_entry_id=issue.related_entry_id,
                operating_rule_id=issue.operating_rule_id,
                explanation=issue.explanation,
                suggested_resolution=issue.suggested_resolution,
                backup_recommendations=issue.backup_recommendations,
                details=issue.details,
                resolution_status=RosterConflictStatus.OPEN,
            )
            db.add(conflict)
        else:
            conflict.conflict_type = issue.conflict_type
            conflict.severity = issue.severity
            conflict.is_hard_constraint = (
                issue.conflict_type != RosterConflictType.PREFERENCE_VIOLATION
            )
            conflict.work_date = issue.work_date
            conflict.brand_id = issue.brand_id
            conflict.process_id = issue.process_id
            conflict.employee_id = issue.employee_id
            conflict.affected_entry_id = issue.affected_entry_id
            conflict.related_entry_id = issue.related_entry_id
            conflict.operating_rule_id = issue.operating_rule_id
            conflict.explanation = issue.explanation
            conflict.suggested_resolution = issue.suggested_resolution
            conflict.backup_recommendations = issue.backup_recommendations
            conflict.details = issue.details
            if conflict.resolution_status == RosterConflictStatus.RESOLVED:
                conflict.resolution_status = RosterConflictStatus.OPEN
                conflict.resolved_at = None
                conflict.resolved_by_employee_id = None
                conflict.resolution_note = None

    for fingerprint, conflict in existing.items():
        if fingerprint not in issue_by_fingerprint and conflict.resolution_status == RosterConflictStatus.OPEN:
            conflict.resolution_status = RosterConflictStatus.RESOLVED
            conflict.resolved_at = now
            conflict.resolution_note = "No longer detected in the latest conflict scan."
    db.flush()
    return db.scalars(
        select(RosterConflict)
        .where(RosterConflict.roster_version_id == roster.id)
        .order_by(RosterConflict.work_date, RosterConflict.severity, RosterConflict.conflict_type)
    ).all()


def apply_backup_recommendation(
    db: Session,
    conflict: RosterConflict,
    backup_employee_id: UUID,
    manager_id: UUID,
    resolution_note: str | None,
) -> RosterConflict:
    if conflict.resolution_status != RosterConflictStatus.OPEN:
        raise ValueError("Only open conflicts can be resolved.")
    roster = db.get(RosterVersion, conflict.roster_version_id)
    if roster is None:
        raise ValueError("Roster version was not found.")
    detect_roster_conflicts(db, roster)
    db.refresh(conflict)
    if conflict.resolution_status != RosterConflictStatus.OPEN:
        raise ValueError("This conflict is no longer open; refresh the conflict list.")
    context = _load_context(db, roster)
    issue = ConflictIssue(
        conflict_type=conflict.conflict_type,
        severity=conflict.severity,
        work_date=conflict.work_date,
        brand_id=conflict.brand_id,
        process_id=conflict.process_id,
        employee_id=conflict.employee_id,
        affected_entry_id=conflict.affected_entry_id,
        related_entry_id=conflict.related_entry_id,
        operating_rule_id=conflict.operating_rule_id,
        explanation=conflict.explanation,
        suggested_resolution=conflict.suggested_resolution,
        details=conflict.details,
    )
    recommendations = _candidate_recommendations(context, issue)
    selected = next(
        (
            recommendation for recommendation in recommendations
            if recommendation["employee_id"] == str(backup_employee_id)
        ),
        None,
    )
    if selected is None:
        raise ValueError("This employee is no longer a valid backup for the conflict.")

    target = next(
        (
            entry for entry in context.entries
            if entry.id == conflict.affected_entry_id
        ),
        None,
    )
    if target is not None:
        target.employee_id = backup_employee_id
    else:
        rule = context.rules.get(conflict.operating_rule_id)
        if rule is None or conflict.process_id is None or conflict.brand_id is None:
            raise ValueError("The uncovered shift no longer has a valid operating rule.")
        db.add(
            RosterEntry(
                id=uuid4(),
                roster_version_id=roster.id,
                employee_id=backup_employee_id,
                work_date=conflict.work_date,
                brand_id=conflict.brand_id,
                process_id=conflict.process_id,
                operating_rule_id=rule.id,
                shift_code=rule.shift_code,
                start_time=rule.start_time,
                end_time=rule.end_time,
            )
        )

    conflict.resolution_status = RosterConflictStatus.RESOLVED
    conflict.resolved_by_employee_id = manager_id
    conflict.resolved_at = datetime.now(timezone.utc)
    conflict.resolution_note = resolution_note.strip() if resolution_note else "Backup applied by authorized manager."
    db.flush()
    _refresh_coverage_summary(db, roster)
    detect_roster_conflicts(db, roster)
    return conflict
