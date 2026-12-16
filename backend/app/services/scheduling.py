from datetime import date, datetime, time, timezone
from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.models import (
    CompOffRecord,
    CompOffStatus,
    Employee,
    EmployeeAssignment,
    EmployeeAvailability,
    EmployeeRole,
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
)


def require_active_employee(db: Session, employee_id: UUID) -> Employee:
    employee = db.get(Employee, employee_id)
    if employee is None or not employee.is_active:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Employee does not exist or is inactive",
        )
    return employee


def require_active_process(db: Session, process_id: UUID) -> Process:
    process = db.get(Process, process_id)
    if process is None or not process.is_active:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Process does not exist or is inactive",
        )
    return process


def require_process_assignment(
    db: Session, employee_id: UUID, process_id: UUID, on_date: date
) -> None:
    require_active_employee(db, employee_id)
    require_active_process(db, process_id)
    assignment = db.scalar(
        select(EmployeeAssignment).where(
            EmployeeAssignment.employee_id == employee_id,
            EmployeeAssignment.process_id == process_id,
            EmployeeAssignment.is_active.is_(True),
            EmployeeAssignment.effective_from <= on_date,
            or_(
                EmployeeAssignment.effective_to.is_(None),
                EmployeeAssignment.effective_to >= on_date,
            ),
        )
    )
    if assignment is None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Employee is not actively assigned to this process",
        )


def _ranges_overlap(
    first_start: date, first_end: date | None, second_start: date, second_end: date | None
) -> bool:
    return (first_end is None or second_start <= first_end) and (
        second_end is None or first_start <= second_end
    )


def ensure_operating_calendar_no_overlap(
    db: Session,
    process_id: UUID,
    effective_from: date,
    effective_to: date | None,
    exclude_id: UUID | None = None,
) -> None:
    query = select(OperatingCalendar).where(
        OperatingCalendar.process_id == process_id,
        OperatingCalendar.is_active.is_(True),
    )
    if exclude_id is not None:
        query = query.where(OperatingCalendar.id != exclude_id)
    calendars = db.scalars(query).all()
    if any(
        _ranges_overlap(effective_from, effective_to, row.effective_from, row.effective_to)
        for row in calendars
    ):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Operating calendar effective dates overlap an existing calendar",
        )


def ensure_operating_rule_no_overlap(
    db: Session,
    process_id: UUID,
    day_of_week: int,
    shift_code: str,
    effective_from: date,
    effective_to: date | None,
    exclude_id: UUID | None = None,
) -> None:
    query = select(OperatingRule).where(
        OperatingRule.process_id == process_id,
        OperatingRule.day_of_week == day_of_week,
        OperatingRule.shift_code == shift_code,
        OperatingRule.is_active.is_(True),
    )
    if exclude_id is not None:
        query = query.where(OperatingRule.id != exclude_id)
    rules = db.scalars(query).all()
    if any(
        _ranges_overlap(effective_from, effective_to, row.effective_from, row.effective_to)
        for row in rules
    ):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Operating rule effective dates overlap an existing rule",
        )


def resolve_operating_day(
    db: Session, process_id: UUID, operating_date: date
) -> tuple[Holiday | None, HolidayPolicy | None, bool, list[OperatingRule]]:
    require_active_process(db, process_id)
    active_calendars = db.scalars(
        select(OperatingCalendar)
        .where(
            OperatingCalendar.process_id == process_id,
            OperatingCalendar.is_active.is_(True),
            OperatingCalendar.effective_from <= operating_date,
            or_(
                OperatingCalendar.effective_to.is_(None),
                OperatingCalendar.effective_to >= operating_date,
            ),
        )
        .order_by(OperatingCalendar.effective_from.desc())
        .limit(2)
    ).all()
    if len(active_calendars) > 1:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Multiple operating calendars are effective for this process and date",
        )
    calendar = active_calendars[0] if active_calendars else None
    holiday = db.scalar(select(Holiday).where(Holiday.date == operating_date))
    policy = calendar.public_holiday_policy if calendar is not None else None
    requires_coverage = True
    if holiday is not None:
        override = db.scalar(
            select(HolidayProcessOverride).where(
                HolidayProcessOverride.process_id == process_id,
                HolidayProcessOverride.holiday_id == holiday.id,
            )
        )
        if override is not None:
            requires_coverage = override.requires_coverage
        else:
            requires_coverage = policy == HolidayPolicy.OPERATE

    rules = db.scalars(
        select(OperatingRule)
        .where(
            OperatingRule.process_id == process_id,
            OperatingRule.day_of_week == operating_date.weekday(),
            OperatingRule.is_active.is_(True),
            OperatingRule.effective_from <= operating_date,
            or_(
                OperatingRule.effective_to.is_(None),
                OperatingRule.effective_to >= operating_date,
            ),
        )
        .order_by(OperatingRule.start_time, OperatingRule.shift_code)
    ).all()
    if holiday is not None and not requires_coverage:
        rules = []
    return holiday, policy, requires_coverage, rules


def ensure_employee_availability_no_overlap(
    db: Session,
    employee_id: UUID,
    day_of_week: int,
    start_time: time,
    end_time: time,
) -> None:
    rows = db.scalars(
        select(EmployeeAvailability).where(
            EmployeeAvailability.employee_id == employee_id,
            EmployeeAvailability.day_of_week == day_of_week,
        )
    ).all()
    if any(row.start_time < end_time and start_time < row.end_time for row in rows):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Availability overlaps an existing weekly time slot",
        )


def ensure_employee_weekly_off_no_overlap(
    db: Session,
    employee_id: UUID,
    day_of_week: int,
    effective_from: date,
    effective_to: date | None,
    exclude_id: UUID | None = None,
) -> None:
    query = select(EmployeeWeeklyOff).where(
        EmployeeWeeklyOff.employee_id == employee_id,
        EmployeeWeeklyOff.day_of_week == day_of_week,
        EmployeeWeeklyOff.is_active.is_(True),
    )
    if exclude_id is not None:
        query = query.where(EmployeeWeeklyOff.id != exclude_id)
    rows = db.scalars(query).all()
    if any(
        _ranges_overlap(effective_from, effective_to, row.effective_from, row.effective_to)
        for row in rows
    ):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Weekly-off effective dates overlap an existing weekly off",
        )


def ensure_schedule_exception_no_overlap(
    db: Session,
    employee_id: UUID,
    process_id: UUID | None,
    exception_date: date,
    start_time: time | None,
    end_time: time | None,
) -> None:
    query = select(EmployeeScheduleException).where(
        EmployeeScheduleException.employee_id == employee_id,
        EmployeeScheduleException.exception_date == exception_date,
    )
    if process_id is not None:
        query = query.where(
            or_(
                EmployeeScheduleException.process_id.is_(None),
                EmployeeScheduleException.process_id == process_id,
            )
        )
    rows = db.scalars(query).all()
    for row in rows:
        existing_is_full_day = row.start_time is None
        new_is_full_day = start_time is None
        if (
            existing_is_full_day
            or new_is_full_day
            or (row.start_time < end_time and start_time < row.end_time)
        ):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Schedule exception overlaps an existing exception",
            )


def ensure_leave_no_overlap(
    db: Session, employee_id: UUID, start_date: date, end_date: date
) -> None:
    overlapping_leave = db.scalar(
        select(Leave.id).where(
            Leave.employee_id == employee_id,
            Leave.status.in_([LeaveStatus.PENDING, LeaveStatus.APPROVED]),
            Leave.start_date <= end_date,
            Leave.end_date >= start_date,
        )
    )
    if overlapping_leave is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Leave dates overlap an existing pending or approved leave",
        )


def require_leave_reviewer_access(reviewer: Employee, employee: Employee) -> None:
    if reviewer.id == employee.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Employees cannot review their own leave requests",
        )
    if reviewer.role in {EmployeeRole.ADMIN, EmployeeRole.OPERATIONS_MANAGER}:
        return
    if (
        reviewer.role == EmployeeRole.POD_LEAD
        and reviewer.pod_id == employee.pod_id
    ):
        return
    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail="You cannot review leave for this employee",
    )


def mark_comp_off_expired(record: CompOffRecord, on_date: date) -> None:
    if (
        record.status == CompOffStatus.AVAILABLE
        and record.expires_on is not None
        and record.expires_on < on_date
    ):
        record.status = CompOffStatus.EXPIRED


def mark_leave_reviewed(
    leave: Leave, reviewer: Employee, approved: bool, comment: str
) -> None:
    leave.status = LeaveStatus.APPROVED if approved else LeaveStatus.REJECTED
    leave.reviewed_by_employee_id = reviewer.id
    leave.reviewed_at = datetime.now(timezone.utc)
    leave.review_comment = comment.strip()
