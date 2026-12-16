from calendar import monthrange
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, time
from typing import Any
from uuid import UUID, uuid4

from ortools.sat.python import cp_model
from sqlalchemy import func, or_, select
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
    RosterEntry,
    RosterEntryStatus,
    RosterSolverStatus,
    RosterVersion,
    WeeklyOffPreference,
)

SOLVER_TIME_LIMIT_SECONDS = 20.0
ALTERNATIVE_TIME_LIMIT_SECONDS = 10.0
DIAGNOSTIC_TIME_LIMIT_SECONDS = 5.0
ALTERNATIVE_COUNT = 3
ASSIGNMENT_COST = 5_000
CONTINUITY_COST = 25_000
PREFERRED_OFF_COST = 300
WEEKEND_BALANCE_COST = 150
WEEKLY_OFF_BALANCE_COST = 500
WORKING_DAYS_BALANCE_COST = 300
HOLIDAY_BALANCE_COST = 1_000
SHIFT_BALANCE_COST = 500
CONSECUTIVE_DAYS_COST = 10_000


@dataclass(frozen=True)
class CoverageRequirement:
    work_date: date
    process: Process
    brand: Brand
    rule: OperatingRule
    min_staff: int
    max_staff: int | None
    candidates: tuple[Employee, ...]

    @property
    def key(self) -> tuple[date, UUID]:
        return self.work_date, self.rule.id

    @property
    def duration_minutes(self) -> int:
        return _minutes(self.rule.end_time) - _minutes(self.rule.start_time)

    def coverage_record(self, assigned: int = 0, shortage: int = 0) -> dict[str, Any]:
        return {
            "date": self.work_date.isoformat(),
            "brand_id": str(self.brand.id),
            "brand_name": self.brand.name,
            "process_id": str(self.process.id),
            "process_name": self.process.name,
            "operating_rule_id": str(self.rule.id),
            "shift_code": self.rule.shift_code,
            "start_time": self.rule.start_time.isoformat(),
            "end_time": self.rule.end_time.isoformat(),
            "minimum_staff": self.min_staff,
            "maximum_staff": self.max_staff,
            "eligible_employee_count": len(self.candidates),
            "assigned_staff": assigned,
            "shortage": shortage,
            "covered": shortage == 0 and assigned >= self.min_staff,
        }


@dataclass
class SchedulingProblem:
    employees: dict[UUID, Employee]
    dates: tuple[date, ...]
    requirements: tuple[CoverageRequirement, ...]
    holiday_dates: frozenset[date]
    previous_assignments: set[tuple[UUID, date, UUID, UUID]]
    preferences: dict[UUID, dict[int, int]]
    invalid_diagnostics: list[dict[str, Any]]


@dataclass
class SolverCandidate:
    status: RosterSolverStatus
    wall_time: float
    objective_value: int | None
    selected: list[tuple[CoverageRequirement, Employee]]
    assigned_by_requirement: dict[tuple[date, UUID], int]
    diagnostics: list[dict[str, Any]]


def _minutes(value: time) -> int:
    return value.hour * 60 + value.minute


def _overlaps(start_a: time, end_a: time, start_b: time, end_b: time) -> bool:
    return start_a < end_b and start_b < end_a


def _availability_allows(
    employee_id: UUID,
    process_id: UUID,
    work_date: date,
    start_time: time,
    end_time: time,
    availability_by_employee_day: dict[tuple[UUID, int], list[EmployeeAvailability]],
    exceptions_by_employee_date: dict[tuple[UUID, date], list[EmployeeScheduleException]],
) -> bool:
    weekly_rows = availability_by_employee_day.get(
        (employee_id, work_date.weekday()), []
    )
    matching_exceptions = [
        row
        for row in exceptions_by_employee_date.get((employee_id, work_date), [])
        if row.process_id is None or row.process_id == process_id
    ]

    for exception in matching_exceptions:
        if exception.is_available:
            continue
        if (
            exception.start_time is None
            or exception.end_time is None
            or _overlaps(
                start_time,
                end_time,
                exception.start_time,
                exception.end_time,
            )
        ):
            return False

    if not weekly_rows:
        return True

    if any(
        not row.is_available
        and _overlaps(start_time, end_time, row.start_time, row.end_time)
        for row in weekly_rows
    ):
        return False

    if any(
        row.is_available
        and row.start_time <= start_time
        and row.end_time >= end_time
        for row in weekly_rows
    ):
        return True

    return any(
        exception.is_available
        and (
            exception.start_time is None
            or (
                exception.end_time is not None
                and exception.start_time <= start_time
                and exception.end_time >= end_time
            )
        )
        for exception in matching_exceptions
    )


def _build_problem(
    db: Session, year: int, month: int
) -> SchedulingProblem:
    first_date = date(year, month, 1)
    last_date = date(year, month, monthrange(year, month)[1])
    dates = tuple(
        date(year, month, day) for day in range(1, last_date.day + 1)
    )
    employees = {
        employee.id: employee
        for employee in db.scalars(
            select(Employee).where(Employee.is_active.is_(True)).order_by(Employee.id)
        ).all()
    }

    process_rows = db.execute(
        select(Process, Brand)
        .join(Brand, Brand.id == Process.brand_id)
        .where(Process.is_active.is_(True), Brand.is_active.is_(True))
        .order_by(Brand.code, Process.code)
    ).all()
    processes = {process.id: (process, brand) for process, brand in process_rows}
    process_ids = set(processes)
    if not process_ids:
        return SchedulingProblem(employees, dates, (), frozenset(), set(), {}, [])

    rules_by_process_weekday: dict[tuple[UUID, int], list[OperatingRule]] = defaultdict(list)
    rules = db.scalars(
        select(OperatingRule)
        .where(
            OperatingRule.process_id.in_(process_ids),
            OperatingRule.is_active.is_(True),
            OperatingRule.effective_from <= last_date,
            or_(
                OperatingRule.effective_to.is_(None),
                OperatingRule.effective_to >= first_date,
            ),
        )
        .order_by(OperatingRule.process_id, OperatingRule.day_of_week, OperatingRule.start_time)
    ).all()
    for rule in rules:
        rules_by_process_weekday[(rule.process_id, rule.day_of_week)].append(rule)

    calendars_by_process: dict[UUID, list[OperatingCalendar]] = defaultdict(list)
    for calendar in db.scalars(
        select(OperatingCalendar).where(
            OperatingCalendar.process_id.in_(process_ids),
            OperatingCalendar.is_active.is_(True),
            OperatingCalendar.effective_from <= last_date,
            or_(
                OperatingCalendar.effective_to.is_(None),
                OperatingCalendar.effective_to >= first_date,
            ),
        )
    ).all():
        calendars_by_process[calendar.process_id].append(calendar)

    holidays_by_date = {
        holiday.date: holiday
        for holiday in db.scalars(
            select(Holiday).where(Holiday.date >= first_date, Holiday.date <= last_date)
        ).all()
    }
    holiday_ids = {holiday.id for holiday in holidays_by_date.values()}
    overrides = {
        (override.process_id, override.holiday_id): override
        for override in db.scalars(
            select(HolidayProcessOverride).where(
                HolidayProcessOverride.process_id.in_(process_ids),
                HolidayProcessOverride.holiday_id.in_(holiday_ids)
                if holiday_ids
                else False,
            )
        ).all()
    } if holiday_ids else {}

    assignments_by_process: dict[UUID, list[EmployeeAssignment]] = defaultdict(list)
    for assignment in db.scalars(
        select(EmployeeAssignment).where(
            EmployeeAssignment.process_id.in_(process_ids),
            EmployeeAssignment.effective_from <= last_date,
            or_(
                EmployeeAssignment.effective_to.is_(None),
                EmployeeAssignment.effective_to >= first_date,
            ),
            EmployeeAssignment.employee_id.in_(set(employees))
            if employees
            else False,
        )
    ).all():
        assignments_by_process[assignment.process_id].append(assignment)

    availability_by_employee_day: dict[
        tuple[UUID, int], list[EmployeeAvailability]
    ] = defaultdict(list)
    if employees:
        for row in db.scalars(
            select(EmployeeAvailability).where(
                EmployeeAvailability.employee_id.in_(set(employees))
            )
        ).all():
            availability_by_employee_day[(row.employee_id, row.day_of_week)].append(row)

    weekly_offs_by_employee: dict[UUID, list[EmployeeWeeklyOff]] = defaultdict(list)
    if employees:
        for row in db.scalars(
            select(EmployeeWeeklyOff).where(
                EmployeeWeeklyOff.employee_id.in_(set(employees)),
                EmployeeWeeklyOff.is_active.is_(True),
                EmployeeWeeklyOff.effective_from <= last_date,
                or_(
                    EmployeeWeeklyOff.effective_to.is_(None),
                    EmployeeWeeklyOff.effective_to >= first_date,
                ),
            )
        ).all():
            weekly_offs_by_employee[row.employee_id].append(row)

    exceptions_by_employee_date: dict[
        tuple[UUID, date], list[EmployeeScheduleException]
    ] = defaultdict(list)
    if employees:
        for row in db.scalars(
            select(EmployeeScheduleException).where(
                EmployeeScheduleException.employee_id.in_(set(employees)),
                EmployeeScheduleException.exception_date >= first_date,
                EmployeeScheduleException.exception_date <= last_date,
            )
        ).all():
            exceptions_by_employee_date[(row.employee_id, row.exception_date)].append(row)

    approved_leaves: dict[UUID, list[Leave]] = defaultdict(list)
    if employees:
        for leave in db.scalars(
            select(Leave).where(
                Leave.employee_id.in_(set(employees)),
                Leave.status == LeaveStatus.APPROVED,
                Leave.start_date <= last_date,
                Leave.end_date >= first_date,
            )
        ).all():
            approved_leaves[leave.employee_id].append(leave)

    comp_off_dates = {
        (record.employee_id, record.used_on)
        for record in db.scalars(
            select(CompOffRecord).where(
                CompOffRecord.employee_id.in_(set(employees))
                if employees
                else False,
                CompOffRecord.status == CompOffStatus.USED,
                CompOffRecord.used_on >= first_date,
                CompOffRecord.used_on <= last_date,
            )
        ).all()
        if record.used_on is not None
    } if employees else set()

    preferences: dict[UUID, dict[int, int]] = defaultdict(dict)
    if employees:
        for preference in db.scalars(
            select(WeeklyOffPreference).where(
                WeeklyOffPreference.employee_id.in_(set(employees))
            )
        ).all():
            preferences[preference.employee_id][preference.day_of_week] = (
                preference.preference_rank
            )

    invalid_diagnostics: list[dict[str, Any]] = []
    requirements: list[CoverageRequirement] = []
    for work_date in dates:
        holiday = holidays_by_date.get(work_date)
        for process_id, (process, brand) in processes.items():
            active_calendars = [
                calendar
                for calendar in calendars_by_process.get(process_id, [])
                if calendar.effective_from <= work_date
                and (
                    calendar.effective_to is None
                    or calendar.effective_to >= work_date
                )
            ]
            if len(active_calendars) > 1:
                invalid_diagnostics.append(
                    {
                        "date": work_date.isoformat(),
                        "brand_name": brand.name,
                        "process_name": process.name,
                        "reason": "Multiple active operating calendars cover this date.",
                    }
                )
                continue
            if holiday is not None:
                holiday_override = overrides.get((process_id, holiday.id))
                if holiday_override is not None:
                    requires_coverage = holiday_override.requires_coverage
                else:
                    policy = (
                        active_calendars[0].public_holiday_policy
                        if active_calendars
                        else None
                    )
                    requires_coverage = policy == HolidayPolicy.OPERATE
                if not requires_coverage:
                    continue

            active_rules = [
                rule
                for rule in rules_by_process_weekday.get(
                    (process_id, work_date.weekday()), []
                )
                if rule.effective_from <= work_date
                and (rule.effective_to is None or rule.effective_to >= work_date)
            ]
            for rule in active_rules:
                if rule.min_staff <= 0:
                    continue
                candidates: list[Employee] = []
                for assignment in assignments_by_process.get(process_id, []):
                    if (
                        not assignment.is_active
                        or assignment.effective_from > work_date
                        or (
                            assignment.effective_to is not None
                            and assignment.effective_to < work_date
                        )
                    ):
                        continue
                    employee_id = assignment.employee_id
                    employee = employees.get(employee_id)
                    if employee is None:
                        continue
                    if any(
                        off.day_of_week == work_date.weekday()
                        and off.effective_from <= work_date
                        and (off.effective_to is None or off.effective_to >= work_date)
                        for off in weekly_offs_by_employee.get(employee_id, [])
                    ):
                        continue
                    if (employee_id, work_date) in comp_off_dates:
                        continue
                    if any(
                        leave.start_date <= work_date <= leave.end_date
                        for leave in approved_leaves.get(employee_id, [])
                    ):
                        continue
                    if not _availability_allows(
                        employee_id,
                        process_id,
                        work_date,
                        rule.start_time,
                        rule.end_time,
                        availability_by_employee_day,
                        exceptions_by_employee_date,
                    ):
                        continue
                    candidates.append(employee)
                requirements.append(
                    CoverageRequirement(
                        work_date=work_date,
                        process=process,
                        brand=brand,
                        rule=rule,
                        min_staff=rule.min_staff,
                        max_staff=rule.max_staff,
                        candidates=tuple(
                            sorted(candidates, key=lambda employee: str(employee.id))
                        ),
                    )
                )

    latest_published = db.scalar(
        select(RosterVersion)
        .where(
            RosterVersion.year == year,
            RosterVersion.month == month,
            RosterVersion.is_published.is_(True),
        )
        .order_by(RosterVersion.version_number.desc())
        .limit(1)
    )
    previous_assignments: set[tuple[UUID, date, UUID, UUID]] = set()
    if latest_published is not None:
        previous_assignments = {
            (
                entry.employee_id,
                entry.work_date,
                entry.process_id,
                entry.operating_rule_id,
            )
            for entry in db.scalars(
                select(RosterEntry).where(
                    RosterEntry.roster_version_id == latest_published.id
                )
            ).all()
        }

    return SchedulingProblem(
        employees=employees,
        dates=dates,
        requirements=tuple(requirements),
        holiday_dates=frozenset(holidays_by_date),
        previous_assignments=previous_assignments,
        preferences=dict(preferences),
        invalid_diagnostics=invalid_diagnostics,
    )


def _make_model(
    problem: SchedulingProblem, relax_coverage: bool = False
) -> tuple[
    cp_model.CpModel,
    dict[tuple[date, UUID, UUID], cp_model.IntVar],
    dict[tuple[date, UUID], cp_model.IntVar],
]:
    model = cp_model.CpModel()
    assignment_vars: dict[tuple[date, UUID, UUID], cp_model.IntVar] = {}
    shortage_vars: dict[tuple[date, UUID], cp_model.IntVar] = {}

    for requirement in problem.requirements:
        variables = []
        for employee in requirement.candidates:
            variable_key = (requirement.work_date, requirement.rule.id, employee.id)
            variable = model.NewBoolVar(
                f"assign_{requirement.work_date}_{requirement.rule.id}_{employee.id}"
            )
            assignment_vars[variable_key] = variable
            variables.append(variable)
        if relax_coverage:
            shortage = model.NewIntVar(
                0, requirement.min_staff, f"shortage_{requirement.work_date}_{requirement.rule.id}"
            )
            shortage_vars[requirement.key] = shortage
            model.Add(sum(variables) + shortage >= requirement.min_staff)
        else:
            model.Add(sum(variables) >= requirement.min_staff)
        if requirement.max_staff is not None:
            model.Add(sum(variables) <= requirement.max_staff)

    employee_day_vars: dict[tuple[UUID, date], list[cp_model.IntVar]] = defaultdict(list)
    employee_day_workload: dict[
        tuple[UUID, date], list[tuple[int, cp_model.IntVar]]
    ] = defaultdict(list)
    employee_week_vars: dict[
        tuple[UUID, int, int], list[tuple[int, cp_model.IntVar]]
    ] = defaultdict(list)
    employee_weekend_vars: dict[UUID, list[cp_model.IntVar]] = defaultdict(list)
    employee_shift_vars: dict[
        tuple[UUID, str], list[cp_model.IntVar]
    ] = defaultdict(list)
    employee_workload_vars: dict[UUID, list[tuple[int, cp_model.IntVar]]] = defaultdict(list)
    pod_workload_vars: dict[UUID, list[tuple[int, cp_model.IntVar]]] = defaultdict(list)
    overlap_groups: dict[tuple[UUID, date], list[tuple[CoverageRequirement, cp_model.IntVar]]] = defaultdict(list)

    requirement_by_key = {
        (requirement.work_date, requirement.rule.id): requirement
        for requirement in problem.requirements
    }
    for (work_date, rule_id, employee_id), variable in assignment_vars.items():
        requirement = requirement_by_key[(work_date, rule_id)]
        duration = requirement.duration_minutes
        employee_day_vars[(employee_id, work_date)].append(variable)
        employee_day_workload[(employee_id, work_date)].append((duration, variable))
        year, week, _ = work_date.isocalendar()
        employee_week_vars[(employee_id, year, week)].append((duration, variable))
        employee_workload_vars[employee_id].append((duration, variable))
        employee_shift_vars[(employee_id, requirement.rule.shift_code)].append(variable)
        pod_workload_vars[problem.employees[employee_id].pod_id].append(
            (duration, variable)
        )
        if work_date.weekday() >= 5:
            employee_weekend_vars[employee_id].append(variable)
        overlap_groups[(employee_id, work_date)].append((requirement, variable))

    for employee_id, work_date in employee_day_vars:
        employee = problem.employees[employee_id]
        model.Add(
            sum(
                duration * variable
                for duration, variable in employee_day_workload[
                    (employee_id, work_date)
                ]
            )
            <= employee.max_daily_work_minutes
        )

    for (employee_id, _year, _week), workload in employee_week_vars.items():
        model.Add(
            sum(duration * variable for duration, variable in workload)
            <= problem.employees[employee_id].max_weekly_work_minutes
        )

    for entries in overlap_groups.values():
        for index, (first_requirement, first_var) in enumerate(entries):
            for second_requirement, second_var in entries[index + 1 :]:
                if _overlaps(
                    first_requirement.rule.start_time,
                    first_requirement.rule.end_time,
                    second_requirement.rule.start_time,
                    second_requirement.rule.end_time,
                ):
                    model.Add(first_var + second_var <= 1)

    if relax_coverage:
        model.Minimize(sum(shortage_vars.values()))
        return model, assignment_vars, shortage_vars

    eligible_employee_ids = {
        employee_id for employee_id, _work_date in employee_day_vars
    }
    total_required_minutes = sum(
        requirement.min_staff * requirement.duration_minutes
        for requirement in problem.requirements
    )
    target_workload = (
        total_required_minutes // len(eligible_employee_ids)
        if eligible_employee_ids
        else 0
    )
    objective_terms: list[Any] = []
    if len(pod_workload_vars) > 1:
        target_pod_workload = total_required_minutes // len(pod_workload_vars)
        for pod_id, workload_variables in pod_workload_vars.items():
            maximum_pod_workload = sum(
                duration for duration, _ in workload_variables
            )
            pod_workload = model.NewIntVar(
                0, maximum_pod_workload, f"pod_workload_{pod_id}"
            )
            model.Add(
                pod_workload
                == sum(
                    duration * variable
                    for duration, variable in workload_variables
                )
            )
            pod_deviation = model.NewIntVar(
                0,
                max(maximum_pod_workload, target_pod_workload),
                f"pod_workload_deviation_{pod_id}",
            )
            model.AddAbsEquality(
                pod_deviation, pod_workload - target_pod_workload
            )
            objective_terms.append(pod_deviation)

    eligible_by_week: dict[tuple[int, int], set[UUID]] = defaultdict(set)
    requirements_by_week: dict[
        tuple[int, int], list[CoverageRequirement]
    ] = defaultdict(list)
    eligible_by_shift: dict[str, set[UUID]] = defaultdict(set)
    requirements_by_shift: dict[str, list[CoverageRequirement]] = defaultdict(list)
    holiday_requirements: list[CoverageRequirement] = []
    eligible_for_holidays: set[UUID] = set()
    for requirement in problem.requirements:
        week_key = requirement.work_date.isocalendar()[:2]
        requirements_by_week[week_key].append(requirement)
        eligible_by_week[week_key].update(
            employee.id for employee in requirement.candidates
        )
        requirements_by_shift[requirement.rule.shift_code].append(requirement)
        eligible_by_shift[requirement.rule.shift_code].update(
            employee.id for employee in requirement.candidates
        )
        if requirement.work_date in problem.holiday_dates:
            holiday_requirements.append(requirement)
            eligible_for_holidays.update(
                employee.id for employee in requirement.candidates
            )

    for variable in assignment_vars.values():
        objective_terms.append(ASSIGNMENT_COST * variable)

    for (work_date, rule_id, employee_id), variable in assignment_vars.items():
        if (
            employee_id,
            work_date,
            requirement_by_key[(work_date, rule_id)].process.id,
            rule_id,
        ) in problem.previous_assignments:
            changed = model.NewBoolVar(f"changed_{work_date}_{rule_id}_{employee_id}")
            model.Add(changed + variable == 1)
            objective_terms.append(CONTINUITY_COST * changed)

    worked_days: dict[tuple[UUID, date], cp_model.IntVar] = {}
    for employee_id in eligible_employee_ids:
        employee = problem.employees[employee_id]
        for work_date in problem.dates:
            day_variables = employee_day_vars.get((employee_id, work_date), [])
            worked = model.NewBoolVar(f"worked_{work_date}_{employee_id}")
            if day_variables:
                model.AddMaxEquality(worked, day_variables)
            else:
                model.Add(worked == 0)
            worked_days[(employee_id, work_date)] = worked
            preference_rank = problem.preferences.get(employee_id, {}).get(
                work_date.weekday()
            )
            if preference_rank is not None:
                objective_terms.append(
                    PREFERRED_OFF_COST
                    * max(1, 4 - preference_rank)
                    * worked
                )

        total_work_days = sum(
            worked_days[(employee_id, work_date)]
            for work_date in problem.dates
        )
        target_work_days = sum(
            requirement.min_staff for requirement in problem.requirements
        ) // max(1, len(eligible_employee_ids))
        workday_deviation = model.NewIntVar(
            0,
            max(len(problem.dates), target_work_days),
            f"workday_deviation_{employee_id}",
        )
        model.AddAbsEquality(workday_deviation, total_work_days - target_work_days)
        objective_terms.append(WORKING_DAYS_BALANCE_COST * workday_deviation)

        workload = model.NewIntVar(
            0,
            sum(
                requirement.duration_minutes
                for requirement in problem.requirements
            ),
            f"workload_{employee_id}",
        )
        model.Add(
            workload
            == sum(
                duration * variable
                for duration, variable in employee_workload_vars[employee_id]
            )
        )
        workload_deviation = model.NewIntVar(
            0,
            sum(
                requirement.duration_minutes
                for requirement in problem.requirements
            ),
            f"workload_deviation_{employee_id}",
        )
        model.AddAbsEquality(workload_deviation, workload - target_workload)
        objective_terms.append(workload_deviation)

        weekend_target = sum(
            requirement.min_staff
            for requirement in problem.requirements
            if requirement.work_date.weekday() >= 5
        ) // max(1, len(eligible_employee_ids))
        weekend_count = model.NewIntVar(
            0,
            sum(
                requirement.min_staff
                for requirement in problem.requirements
                if requirement.work_date.weekday() >= 5
            ),
            f"weekend_count_{employee_id}",
        )
        model.Add(
            weekend_count == sum(employee_weekend_vars.get(employee_id, []))
        )
        weekend_deviation = model.NewIntVar(
            0,
            sum(
                requirement.min_staff
                for requirement in problem.requirements
                if requirement.work_date.weekday() >= 5
            ),
            f"weekend_deviation_{employee_id}",
        )
        model.AddAbsEquality(weekend_deviation, weekend_count - weekend_target)
        objective_terms.append(WEEKEND_BALANCE_COST * weekend_deviation)

        max_consecutive = employee.max_consecutive_work_days
        if max_consecutive < len(problem.dates):
            window_size = max_consecutive + 1
            for start in range(len(problem.dates) - window_size + 1):
                window_dates = problem.dates[start : start + window_size]
                violation = model.NewBoolVar(
                    f"consecutive_{employee_id}_{window_dates[0]}"
                )
                model.Add(
                    sum(worked_days[(employee_id, day)] for day in window_dates)
                    <= max_consecutive + violation
                )
                objective_terms.append(CONSECUTIVE_DAYS_COST * violation)

    for week_key, eligible_ids in eligible_by_week.items():
        target_work_days = sum(
            requirement.min_staff
            for requirement in requirements_by_week[week_key]
        ) // max(1, len(eligible_ids))
        for employee_id in eligible_ids:
            week_workdays = [
                worked_days[(employee_id, work_date)]
                for work_date in problem.dates
                if work_date.isocalendar()[:2] == week_key
            ]
            deviation = model.NewIntVar(
                0,
                max(len(week_workdays), target_work_days),
                f"weekly_off_deviation_{week_key}_{employee_id}",
            )
            model.AddAbsEquality(
                deviation, sum(week_workdays) - target_work_days
            )
            objective_terms.append(WEEKLY_OFF_BALANCE_COST * deviation)

    if eligible_for_holidays:
        target_holiday_shifts = sum(
            requirement.min_staff for requirement in holiday_requirements
        ) // len(eligible_for_holidays)
        for employee_id in eligible_for_holidays:
            employee_holiday_shifts = [
                variable
                for (work_date, rule_id, assigned_employee_id), variable
                in assignment_vars.items()
                if assigned_employee_id == employee_id
                and work_date in problem.holiday_dates
            ]
            deviation = model.NewIntVar(
                0,
                max(len(employee_holiday_shifts), target_holiday_shifts),
                f"holiday_deviation_{employee_id}",
            )
            model.AddAbsEquality(
                deviation, sum(employee_holiday_shifts) - target_holiday_shifts
            )
            objective_terms.append(HOLIDAY_BALANCE_COST * deviation)

    for shift_code, eligible_ids in eligible_by_shift.items():
        target_shift_count = sum(
            requirement.min_staff
            for requirement in requirements_by_shift[shift_code]
        ) // max(1, len(eligible_ids))
        for employee_id in eligible_ids:
            shift_variables = employee_shift_vars.get(
                (employee_id, shift_code), []
            )
            deviation = model.NewIntVar(
                0,
                max(len(shift_variables), target_shift_count),
                f"shift_deviation_{shift_code}_{employee_id}",
            )
            model.AddAbsEquality(deviation, sum(shift_variables) - target_shift_count)
            objective_terms.append(SHIFT_BALANCE_COST * deviation)

    model.Minimize(sum(objective_terms))
    return model, assignment_vars, shortage_vars


def _infeasibility_diagnostics(
    problem: SchedulingProblem,
) -> list[dict[str, Any]]:
    model, _, shortage_vars = _make_model(problem, relax_coverage=True)
    validation_error = model.Validate()
    if validation_error:
        return [{"reason": f"Diagnostic model is invalid: {validation_error}"}]
    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = DIAGNOSTIC_TIME_LIMIT_SECONDS
    solver.parameters.num_search_workers = 1
    solver.parameters.random_seed = 0
    status_code = solver.Solve(model)
    if status_code not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        return [
            {
                "reason": "The solver found no feasible relaxed assignment; check employee capacities and overlapping shifts."
            }
        ]
    diagnostics = []
    for requirement in problem.requirements:
        shortage = solver.Value(shortage_vars[requirement.key])
        if shortage <= 0:
            continue
        if len(requirement.candidates) < requirement.min_staff:
            reason = (
                f"Only {len(requirement.candidates)} eligible employees are available "
                f"for the minimum of {requirement.min_staff}."
            )
        else:
            reason = (
                f"{shortage} position(s) remain uncovered because assigned employees "
                "are constrained by overlapping shifts or daily/weekly capacity."
            )
        diagnostics.append(
            {
                "date": requirement.work_date.isoformat(),
                "brand_id": str(requirement.brand.id),
                "brand_name": requirement.brand.name,
                "process_id": str(requirement.process.id),
                "process_name": requirement.process.name,
                "shift_code": requirement.rule.shift_code,
                "start_time": requirement.rule.start_time.isoformat(),
                "end_time": requirement.rule.end_time.isoformat(),
                "required_staff": requirement.min_staff,
                "eligible_employee_count": len(requirement.candidates),
                "shortage": shortage,
                "reason": reason,
            }
        )
    if not diagnostics:
        diagnostics.append(
            {
                "reason": "The roster is infeasible because simultaneous coverage and employee capacity constraints conflict."
            }
        )
    return diagnostics


def _solve_candidate(
    problem: SchedulingProblem,
    model: cp_model.CpModel,
    assignment_vars: dict[tuple[date, UUID, UUID], cp_model.IntVar],
    *,
    time_limit: float = SOLVER_TIME_LIMIT_SECONDS,
    random_seed: int = 0,
    stop_after_first_solution: bool = False,
    include_infeasibility_diagnostics: bool = True,
) -> SolverCandidate:
    validation_error = model.Validate()
    if validation_error:
        return SolverCandidate(
            status=RosterSolverStatus.MODEL_INVALID,
            wall_time=0.0,
            objective_value=None,
            selected=[],
            assigned_by_requirement={},
            diagnostics=[{"reason": f"CP-SAT rejected the model: {validation_error}"}],
        )

    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = time_limit
    solver.parameters.num_search_workers = 1
    solver.parameters.random_seed = random_seed
    solver.parameters.stop_after_first_solution = stop_after_first_solution
    status_code = solver.Solve(model)
    status_mapping = {
        cp_model.OPTIMAL: RosterSolverStatus.OPTIMAL,
        cp_model.FEASIBLE: RosterSolverStatus.FEASIBLE,
        cp_model.INFEASIBLE: RosterSolverStatus.INFEASIBLE,
        cp_model.UNKNOWN: RosterSolverStatus.UNKNOWN,
        cp_model.MODEL_INVALID: RosterSolverStatus.MODEL_INVALID,
    }
    status = status_mapping[status_code]
    objective_value = (
        int(round(solver.ObjectiveValue()))
        if status_code in (cp_model.OPTIMAL, cp_model.FEASIBLE)
        else None
    )
    selected: list[tuple[CoverageRequirement, Employee]] = []
    assigned_by_requirement: dict[tuple[date, UUID], int] = defaultdict(int)
    diagnostics: list[dict[str, Any]] = []
    if status_code in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        requirement_by_key = {
            requirement.key: requirement
            for requirement in problem.requirements
        }
        for (work_date, rule_id, employee_id), variable in assignment_vars.items():
            if solver.BooleanValue(variable):
                requirement = requirement_by_key[(work_date, rule_id)]
                selected.append((requirement, problem.employees[employee_id]))
                assigned_by_requirement[requirement.key] += 1
    elif status_code == cp_model.INFEASIBLE and include_infeasibility_diagnostics:
        diagnostics = _infeasibility_diagnostics(problem)
    elif status_code == cp_model.MODEL_INVALID:
        diagnostics = [{"reason": f"CP-SAT rejected the model: {model.Validate()}"}]
    elif status_code == cp_model.UNKNOWN:
        diagnostics = [
            {"reason": "The solver stopped without finding a valid roster."}
        ]

    return SolverCandidate(
        status=status,
        wall_time=solver.WallTime(),
        objective_value=objective_value,
        selected=selected,
        assigned_by_requirement=assigned_by_requirement,
        diagnostics=diagnostics,
    )


def _balance_score(values: list[int]) -> float:
    if len(values) < 2 or max(values, default=0) == 0:
        return 100.0
    return round(100.0 * (1.0 - (max(values) - min(values)) / max(values)), 1)


def _fairness_summary(
    problem: SchedulingProblem,
    selected: list[tuple[CoverageRequirement, Employee]],
    assigned_by_requirement: dict[tuple[date, UUID], int],
) -> tuple[float, dict[str, Any]]:
    eligible_ids = {
        employee.id
        for requirement in problem.requirements
        for employee in requirement.candidates
    }
    working_dates: dict[UUID, set[date]] = defaultdict(set)
    workload_minutes: dict[UUID, int] = defaultdict(int)
    weekend_dates: dict[UUID, set[date]] = defaultdict(set)
    holiday_dates: dict[UUID, set[date]] = defaultdict(set)
    shift_counts: dict[tuple[UUID, str], int] = defaultdict(int)
    shift_eligible: dict[str, set[UUID]] = defaultdict(set)
    week_eligible: dict[tuple[int, int], set[UUID]] = defaultdict(set)

    for requirement in problem.requirements:
        for employee in requirement.candidates:
            shift_eligible[requirement.rule.shift_code].add(employee.id)
            week_eligible[requirement.work_date.isocalendar()[:2]].add(employee.id)
    for requirement, employee in selected:
        working_dates[employee.id].add(requirement.work_date)
        workload_minutes[employee.id] += requirement.duration_minutes
        shift_counts[(employee.id, requirement.rule.shift_code)] += 1
        if requirement.work_date.weekday() >= 5:
            weekend_dates[employee.id].add(requirement.work_date)
        if requirement.work_date in problem.holiday_dates:
            holiday_dates[employee.id].add(requirement.work_date)

    weekly_scores = []
    weeks = {
        work_date.isocalendar()[:2]
        for work_date in problem.dates
    }
    for week_key in weeks:
        ids = week_eligible.get(week_key, set())
        if ids:
            weekly_scores.append(
                _balance_score([
                    sum(
                        work_date.isocalendar()[:2] == week_key
                        for work_date in working_dates[employee_id]
                    )
                    for employee_id in ids
                ])
            )
    weekly_off_fairness = (
        round(sum(weekly_scores) / len(weekly_scores), 1)
        if weekly_scores
        else 100.0
    )
    working_days_balance = _balance_score([
        len(working_dates[employee_id]) for employee_id in eligible_ids
    ])
    workload_balance = _balance_score([
        workload_minutes[employee_id] for employee_id in eligible_ids
    ])
    weekend_eligible = {
        employee.id
        for requirement in problem.requirements
        if requirement.work_date.weekday() >= 5
        for employee in requirement.candidates
    }
    weekend_balance = _balance_score([
        len(weekend_dates[employee_id]) for employee_id in weekend_eligible
    ])
    holiday_eligible = {
        employee.id
        for requirement in problem.requirements
        if requirement.work_date in problem.holiday_dates
        for employee in requirement.candidates
    }
    holiday_balance = _balance_score([
        len(holiday_dates[employee_id]) for employee_id in holiday_eligible
    ])
    shift_scores = []
    for shift_code, ids in shift_eligible.items():
        shift_scores.append(
            _balance_score([
                shift_counts[(employee_id, shift_code)]
                for employee_id in ids
            ])
        )
    shift_balance = (
        round(sum(shift_scores) / len(shift_scores), 1)
        if shift_scores
        else 100.0
    )

    preferred_workdays = {
        (employee_id, work_date)
        for employee_id, dates in working_dates.items()
        for work_date in dates
        if work_date.weekday() in problem.preferences.get(employee_id, {})
    }
    weighted_preference_conflicts = sum(
        max(
            1,
            4 - problem.preferences[employee_id][work_date.weekday()],
        )
        for employee_id, work_date in preferred_workdays
    )
    scheduled_workdays = sum(len(dates) for dates in working_dates.values())
    preference_adherence = (
        round(
            max(
                0.0,
                100.0
                * (
                    1.0
                    - weighted_preference_conflicts
                    / (3 * scheduled_workdays)
                ),
            ),
            1,
        )
        if scheduled_workdays
        else 100.0
    )
    coverage_met = sum(
        assigned_by_requirement.get(requirement.key, 0) >= requirement.min_staff
        for requirement in problem.requirements
    )
    coverage_total = len(problem.requirements)
    coverage_score = (
        round(100.0 * coverage_met / coverage_total, 1)
        if coverage_total
        else 100.0
    )
    score_breakdown = {
        "weekly_off_fairness": weekly_off_fairness,
        "working_days_balance": working_days_balance,
        "workload_balance": workload_balance,
        "weekend_balance": weekend_balance,
        "holiday_balance": holiday_balance,
        "shift_balance": shift_balance,
        "preference_adherence": preference_adherence,
        "coverage": coverage_score,
    }
    weights = {
        "weekly_off_fairness": 20,
        "working_days_balance": 15,
        "workload_balance": 15,
        "weekend_balance": 15,
        "holiday_balance": 10,
        "shift_balance": 10,
        "preference_adherence": 15,
    }
    fairness_score = round(
        sum(
            score_breakdown[name] * weight / 100
            for name, weight in weights.items()
        ),
        1,
    )
    explanation = (
        f"Fairness score {fairness_score}/100. Coverage: {coverage_met}/{coverage_total}. "
        f"Weekly-off fairness {weekly_off_fairness}, working days {working_days_balance}, "
        f"workload {workload_balance}, weekends {weekend_balance}, holidays "
        f"{holiday_balance}, shifts {shift_balance}, preference adherence "
        f"{preference_adherence} (sub-scores are weighted 20/15/15/15/10/10/15%; "
        "all sub-scores are out of 100; higher is better. Coverage is a hard validity gate.)"
    )
    summary = {
        "score_breakdown": score_breakdown,
        "score_weights": weights,
        "coverage_requirements_met": coverage_met,
        "coverage_requirement_count": coverage_total,
        "preferred_off_days_worked": len(preferred_workdays),
        "weighted_preference_conflicts": weighted_preference_conflicts,
        "working_days_spread": (
            max((len(working_dates[key]) for key in eligible_ids), default=0)
            - min((len(working_dates[key]) for key in eligible_ids), default=0)
        ),
        "workload_spread_minutes": (
            max((workload_minutes[key] for key in eligible_ids), default=0)
            - min((workload_minutes[key] for key in eligible_ids), default=0)
        ),
        "explanation": explanation,
    }
    return fairness_score, summary


def _persist_roster(
    db: Session,
    problem: SchedulingProblem,
    year: int,
    month: int,
    generated_by_employee_id: UUID,
    version_number: int,
    candidate: SolverCandidate,
    *,
    generation_group_id: UUID | None = None,
    fairness_score: float | None = None,
    fairness_summary: dict[str, Any] | None = None,
    publish: bool = True,
) -> RosterVersion:
    coverage_summary = [
        requirement.coverage_record(
            assigned=candidate.assigned_by_requirement.get(requirement.key, 0),
            shortage=max(
                0,
                requirement.min_staff
                - candidate.assigned_by_requirement.get(requirement.key, 0),
            ),
        )
        for requirement in problem.requirements
    ]
    is_valid = candidate.status in {
        RosterSolverStatus.OPTIMAL,
        RosterSolverStatus.FEASIBLE,
    }
    version = RosterVersion(
        year=year,
        month=month,
        version_number=version_number,
        generation_group_id=generation_group_id,
        fairness_score=fairness_score,
        fairness_summary=fairness_summary,
        solver_status=candidate.status,
        is_published=is_valid and publish,
        objective_value=candidate.objective_value,
        solver_wall_time_seconds=candidate.wall_time,
        diagnostics=candidate.diagnostics,
        coverage_summary=coverage_summary,
        generated_by_employee_id=generated_by_employee_id,
    )
    if is_valid:
        if publish:
            for previous in db.scalars(
                select(RosterVersion).where(
                    RosterVersion.year == year,
                    RosterVersion.month == month,
                    RosterVersion.is_published.is_(True),
                )
            ).all():
                previous.is_published = False
        for requirement, employee in candidate.selected:
            db.add(
                RosterEntry(
                    id=uuid4(),
                    roster_version=version,
                    employee_id=employee.id,
                    work_date=requirement.work_date,
                    brand_id=requirement.brand.id,
                    process_id=requirement.process.id,
                    operating_rule_id=requirement.rule.id,
                    shift_code=requirement.rule.shift_code,
                    start_time=requirement.rule.start_time,
                    end_time=requirement.rule.end_time,
                    status=RosterEntryStatus.SCHEDULED,
                )
            )
    db.add(version)
    return version


def generate_roster(
    db: Session,
    year: int,
    month: int,
    generated_by_employee_id: UUID,
    *,
    publish: bool = True,
) -> RosterVersion:
    problem = _build_problem(db, year, month)
    version_number = (
        db.scalar(
            select(func.max(RosterVersion.version_number)).where(
                RosterVersion.year == year, RosterVersion.month == month
            )
        )
        or 0
    ) + 1

    if problem.invalid_diagnostics:
        candidate = SolverCandidate(
            status=RosterSolverStatus.MODEL_INVALID,
            wall_time=0.0,
            objective_value=None,
            selected=[],
            assigned_by_requirement={},
            diagnostics=problem.invalid_diagnostics,
        )
    else:
        model, assignment_vars, _ = _make_model(problem)
        candidate = _solve_candidate(problem, model, assignment_vars)

    score, summary = (
        _fairness_summary(
            problem, candidate.selected, candidate.assigned_by_requirement
        )
        if candidate.status in {RosterSolverStatus.OPTIMAL, RosterSolverStatus.FEASIBLE}
        else (None, None)
    )
    version = _persist_roster(
        db,
        problem,
        year,
        month,
        generated_by_employee_id,
        version_number,
        candidate,
        fairness_score=score,
        fairness_summary=summary,
        publish=publish,
    )
    db.commit()
    db.refresh(version)
    return version


def generate_roster_alternatives(
    db: Session, year: int, month: int, generated_by_employee_id: UUID
) -> list[RosterVersion]:
    problem = _build_problem(db, year, month)
    first_version_number = (
        db.scalar(
            select(func.max(RosterVersion.version_number)).where(
                RosterVersion.year == year, RosterVersion.month == month
            )
        )
        or 0
    ) + 1
    generation_group_id = uuid4()

    if problem.invalid_diagnostics:
        failure = SolverCandidate(
            status=RosterSolverStatus.MODEL_INVALID,
            wall_time=0.0,
            objective_value=None,
            selected=[],
            assigned_by_requirement={},
            diagnostics=problem.invalid_diagnostics,
        )
        version = _persist_roster(
            db, problem, year, month, generated_by_employee_id,
            first_version_number, failure, publish=False,
        )
        db.commit()
        db.refresh(version)
        return [version]

    model, assignment_vars, _ = _make_model(problem)
    candidates: list[
        tuple[
            SolverCandidate,
            frozenset[tuple[date, UUID, UUID]],
            float,
            dict[str, Any],
        ]
    ] = []
    for attempt in range(ALTERNATIVE_COUNT):
        candidate = _solve_candidate(
            problem,
            model,
            assignment_vars,
            time_limit=ALTERNATIVE_TIME_LIMIT_SECONDS,
            random_seed=attempt,
            stop_after_first_solution=True,
            include_infeasibility_diagnostics=not candidates,
        )
        if candidate.status not in {
            RosterSolverStatus.OPTIMAL,
            RosterSolverStatus.FEASIBLE,
        }:
            if not candidates:
                version = _persist_roster(
                    db, problem, year, month, generated_by_employee_id,
                    first_version_number, candidate, publish=False,
                )
                db.commit()
                db.refresh(version)
                return [version]
            break

        if any(
            candidate.assigned_by_requirement.get(requirement.key, 0)
            < requirement.min_staff
            for requirement in problem.requirements
        ):
            raise RuntimeError("CP-SAT returned an alternative with unmet coverage.")

        signature = frozenset(
            (requirement.work_date, requirement.rule.id, employee.id)
            for requirement, employee in candidate.selected
        )
        score, summary = _fairness_summary(
            problem, candidate.selected, candidate.assigned_by_requirement
        )
        candidates.append((candidate, signature, score, summary))
        if not assignment_vars:
            break
        model.AddBoolOr([
            variable.Not() if key in signature else variable
            for key, variable in assignment_vars.items()
        ])

    if not candidates:
        raise RuntimeError("Roster alternative generation returned no result.")

    candidates.sort(
        key=lambda item: (
            -item[2],
            item[0].objective_value if item[0].objective_value is not None else float("inf"),
            tuple(sorted(
                (work_date.isoformat(), str(rule_id), str(employee_id))
                for work_date, rule_id, employee_id in item[1]
            )),
        )
    )
    best_signature = candidates[0][1]
    versions = []
    for index, (candidate, signature, score, summary) in enumerate(candidates):
        difference_count = len(best_signature.symmetric_difference(signature))
        summary["difference_count_from_best"] = difference_count
        summary["explanation"] = (
            f"{summary['explanation']} This roster differs from the top-scoring "
            f"option by {difference_count} assignment(s)."
        )
        version = _persist_roster(
            db,
            problem,
            year,
            month,
            generated_by_employee_id,
            first_version_number + index,
            candidate,
            generation_group_id=generation_group_id,
            fairness_score=score,
            fairness_summary=summary,
            publish=index == 0,
        )
        versions.append(version)
    db.commit()
    for version in versions:
        db.refresh(version)
    return versions
