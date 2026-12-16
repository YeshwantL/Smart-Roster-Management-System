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
DIAGNOSTIC_TIME_LIMIT_SECONDS = 5.0
ASSIGNMENT_COST = 5_000
CONTINUITY_COST = 25_000
PREFERRED_OFF_COST = 300
WEEKEND_BALANCE_COST = 150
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
    previous_assignments: set[tuple[UUID, date, UUID, UUID]]
    preferences: dict[UUID, dict[int, int]]
    invalid_diagnostics: list[dict[str, Any]]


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
        return SchedulingProblem(employees, dates, (), set(), {}, [])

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

    assignments_by_process: dict[UUID, set[UUID]] = defaultdict(set)
    for assignment in db.scalars(
        select(EmployeeAssignment).where(
            EmployeeAssignment.process_id.in_(process_ids),
            EmployeeAssignment.is_active.is_(True),
            EmployeeAssignment.employee_id.in_(set(employees))
            if employees
            else False,
        )
    ).all():
        assignments_by_process[assignment.process_id].add(assignment.employee_id)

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
                for employee_id in assignments_by_process.get(process_id, set()):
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


def generate_roster(
    db: Session, year: int, month: int, generated_by_employee_id: UUID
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
        version = RosterVersion(
            year=year,
            month=month,
            version_number=version_number,
            solver_status=RosterSolverStatus.MODEL_INVALID,
            is_published=False,
            objective_value=None,
            solver_wall_time_seconds=0.0,
            diagnostics=problem.invalid_diagnostics,
            coverage_summary=[],
            generated_by_employee_id=generated_by_employee_id,
        )
        db.add(version)
        db.commit()
        db.refresh(version)
        return version

    model, assignment_vars, _ = _make_model(problem)
    validation_error = model.Validate()
    if validation_error:
        diagnostics = [{"reason": f"CP-SAT rejected the model: {validation_error}"}]
        solver_status = RosterSolverStatus.MODEL_INVALID
        solver_time = 0.0
        objective_value = None
        assigned_by_requirement: dict[tuple[date, UUID], int] = {}
        selected: list[tuple[CoverageRequirement, Employee]] = []
    else:
        solver = cp_model.CpSolver()
        solver.parameters.max_time_in_seconds = SOLVER_TIME_LIMIT_SECONDS
        solver.parameters.num_search_workers = 1
        solver.parameters.random_seed = 0
        status_code = solver.Solve(model)
        solver_time = solver.WallTime()
        status_mapping = {
            cp_model.OPTIMAL: RosterSolverStatus.OPTIMAL,
            cp_model.FEASIBLE: RosterSolverStatus.FEASIBLE,
            cp_model.INFEASIBLE: RosterSolverStatus.INFEASIBLE,
            cp_model.UNKNOWN: RosterSolverStatus.UNKNOWN,
            cp_model.MODEL_INVALID: RosterSolverStatus.MODEL_INVALID,
        }
        solver_status = status_mapping[status_code]
        objective_value = (
            int(round(solver.ObjectiveValue()))
            if status_code in (cp_model.OPTIMAL, cp_model.FEASIBLE)
            else None
        )
        selected = []
        assigned_by_requirement: dict[tuple[date, UUID], int] = defaultdict(int)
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
            diagnostics = []
        elif status_code == cp_model.INFEASIBLE:
            diagnostics = _infeasibility_diagnostics(problem)
        elif status_code == cp_model.MODEL_INVALID:
            diagnostics = [{"reason": f"CP-SAT rejected the model: {model.Validate()}"}]
        else:
            diagnostics = [
                {
                    "reason": "The solver reached its time limit or stopped without finding a valid roster."
                }
            ]

    coverage_summary = [
        requirement.coverage_record(
            assigned=assigned_by_requirement.get(requirement.key, 0),
            shortage=max(
                0,
                requirement.min_staff
                - assigned_by_requirement.get(requirement.key, 0),
            ),
        )
        for requirement in problem.requirements
    ]
    is_valid = solver_status in {
        RosterSolverStatus.OPTIMAL,
        RosterSolverStatus.FEASIBLE,
    }
    version = RosterVersion(
        year=year,
        month=month,
        version_number=version_number,
        solver_status=solver_status,
        is_published=is_valid,
        objective_value=objective_value,
        solver_wall_time_seconds=solver_time,
        diagnostics=diagnostics,
        coverage_summary=coverage_summary,
        generated_by_employee_id=generated_by_employee_id,
    )
    if is_valid:
        previous_published = db.scalars(
            select(RosterVersion).where(
                RosterVersion.year == year,
                RosterVersion.month == month,
                RosterVersion.is_published.is_(True),
            )
        ).all()
        for previous in previous_published:
            previous.is_published = False
        for requirement, employee in selected:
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
    db.commit()
    db.refresh(version)
    return version
