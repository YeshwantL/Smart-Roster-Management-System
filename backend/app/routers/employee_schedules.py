from uuid import UUID

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database import get_db
from app.dependencies import get_current_user, require_employee_access, require_roles
from app.models import (
    Brand,
    Employee,
    EmployeeAssignment,
    EmployeeAvailability,
    EmployeeRole,
    EmployeeScheduleException,
    EmployeeWeeklyOff,
    Process,
    WeeklyOffPreference,
)
from app.schemas.schedules import (
    EmployeeAssignmentDetail,
    EmployeeAssignmentInput,
    EmployeeAssignmentResponse,
    EmployeeChoice,
    EmployeeWeeklyOffInput,
    EmployeeWeeklyOffResponse,
    ScheduleExceptionInput,
    ScheduleExceptionResponse,
    WeeklyAvailabilityInput,
    WeeklyAvailabilityResponse,
    WeeklyOffPreferenceResponse,
    WeeklyOffPreferencesInput,
)
from app.services.scheduling import (
    ensure_employee_availability_no_overlap,
    ensure_employee_weekly_off_no_overlap,
    ensure_schedule_exception_no_overlap,
    require_active_employee,
    require_process_assignment,
)
from app.services.roster_impacts import record_roster_change_impact
from app.services.notifications import (
    create_schedule_impact_notifications,
    queue_notification_emails,
)

router = APIRouter(prefix="/api/schedules", tags=["employee schedules"])
MANAGER = require_roles(EmployeeRole.ADMIN, EmployeeRole.OPERATIONS_MANAGER)


@router.get("/employees", response_model=list[EmployeeChoice])
def list_schedule_employees(
    db: Session = Depends(get_db),
    current_user: Employee = Depends(get_current_user),
) -> list[EmployeeChoice]:
    query = select(Employee).where(Employee.is_active.is_(True))
    if current_user.role == EmployeeRole.POD_LEAD:
        query = query.where(Employee.pod_id == current_user.pod_id)
    elif current_user.role == EmployeeRole.EMPLOYEE:
        query = query.where(Employee.id == current_user.id)
    rows = db.scalars(query.order_by(Employee.full_name)).all()
    return [
        EmployeeChoice(
            id=row.id,
            full_name=row.full_name,
            email=row.email,
            pod_id=row.pod_id,
            role=row.role.value,
        )
        for row in rows
    ]


@router.get("/assignments", response_model=list[EmployeeAssignmentDetail])
def list_employee_assignments(
    employee_id: UUID | None = None,
    process_id: UUID | None = None,
    include_inactive: bool = False,
    db: Session = Depends(get_db),
    current_user: Employee = Depends(get_current_user),
) -> list[EmployeeAssignmentDetail]:
    query = (
        select(EmployeeAssignment, Employee, Process, Brand)
        .join(Employee, Employee.id == EmployeeAssignment.employee_id)
        .join(Process, Process.id == EmployeeAssignment.process_id)
        .join(Brand, Brand.id == Process.brand_id)
        .where(Process.is_active.is_(True), Brand.is_active.is_(True))
    )
    if not include_inactive:
        query = query.where(EmployeeAssignment.is_active.is_(True))
    if current_user.role == EmployeeRole.EMPLOYEE:
        query = query.where(EmployeeAssignment.employee_id == current_user.id)
    elif current_user.role == EmployeeRole.POD_LEAD:
        query = query.where(Employee.pod_id == current_user.pod_id)
    if employee_id is not None:
        target = require_active_employee(db, employee_id)
        require_employee_access(current_user, target)
        query = query.where(EmployeeAssignment.employee_id == employee_id)
    if process_id is not None:
        query = query.where(EmployeeAssignment.process_id == process_id)

    rows = db.execute(
        query.order_by(Brand.code, Process.code, Employee.full_name)
    ).all()
    return [
        EmployeeAssignmentDetail(
            id=assignment.id,
            employee_id=assignment.employee_id,
            employee_name=employee.full_name,
            employee_email=employee.email,
            pod_id=employee.pod_id,
            process_id=assignment.process_id,
            brand_id=brand.id,
            brand_name=brand.name,
            brand_code=brand.code,
            process_name=process.name,
            process_code=process.code,
            is_active=assignment.is_active,
            effective_from=assignment.effective_from,
            effective_to=assignment.effective_to,
        )
        for assignment, employee, process, brand in rows
    ]


@router.post(
    "/assignments",
    response_model=EmployeeAssignmentResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_employee_assignment(
    payload: EmployeeAssignmentInput,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
    current_user: Employee = Depends(MANAGER),
) -> EmployeeAssignment:
    employee = require_active_employee(db, payload.employee_id)
    process = db.get(Process, payload.process_id)
    if process is None or not process.is_active:
        raise HTTPException(status_code=404, detail="Active process not found")
    duplicate = db.scalar(
        select(EmployeeAssignment.id).where(
            EmployeeAssignment.employee_id == employee.id,
            EmployeeAssignment.process_id == process.id,
        )
    )
    if duplicate is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This employee already has an assignment for the process.",
        )
    assignment = EmployeeAssignment(**payload.model_dump())
    db.add(assignment)
    db.flush()
    impacts = record_roster_change_impact(
        db,
        change_type="EMPLOYEE_ASSIGNMENT_ADDED",
        source_record_id=assignment.id,
        changed_by_employee_id=current_user.id,
        start_date=assignment.effective_from,
        end_date=assignment.effective_to,
        process_id=assignment.process_id,
        restrict_employee_to_coverage=False,
    )
    notifications = create_schedule_impact_notifications(db, impacts)
    db.commit()
    db.refresh(assignment)
    queue_notification_emails(background_tasks, db, notifications)
    return assignment


@router.delete(
    "/assignments/{assignment_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
def delete_employee_assignment(
    assignment_id: UUID,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
    current_user: Employee = Depends(MANAGER),
) -> None:
    assignment = db.get(EmployeeAssignment, assignment_id)
    if assignment is None:
        raise HTTPException(status_code=404, detail="Employee assignment not found")
    impacts = record_roster_change_impact(
        db,
        change_type="EMPLOYEE_ASSIGNMENT_REMOVED",
        source_record_id=assignment.id,
        changed_by_employee_id=current_user.id,
        start_date=assignment.effective_from,
        end_date=assignment.effective_to,
        employee_id=assignment.employee_id,
        process_id=assignment.process_id,
        restrict_employee_to_coverage=False,
    )
    notifications = create_schedule_impact_notifications(db, impacts)
    db.delete(assignment)
    db.commit()
    queue_notification_emails(background_tasks, db, notifications)


@router.put(
    "/assignments/{assignment_id}",
    response_model=EmployeeAssignmentResponse,
)
def update_employee_assignment(
    assignment_id: UUID,
    payload: EmployeeAssignmentInput,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
    current_user: Employee = Depends(MANAGER),
) -> EmployeeAssignment:
    assignment = db.get(EmployeeAssignment, assignment_id)
    if assignment is None:
        raise HTTPException(status_code=404, detail="Employee assignment not found")
    employee = require_active_employee(db, payload.employee_id)
    process = db.get(Process, payload.process_id)
    if process is None or not process.is_active:
        raise HTTPException(status_code=404, detail="Active process not found")
    duplicate = db.scalar(
        select(EmployeeAssignment.id).where(
            EmployeeAssignment.employee_id == employee.id,
            EmployeeAssignment.process_id == process.id,
            EmployeeAssignment.id != assignment.id,
        )
    )
    if duplicate is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This employee already has an assignment for the process.",
        )
    impacts = record_roster_change_impact(
        db,
        change_type="EMPLOYEE_ASSIGNMENT_CHANGED",
        source_record_id=assignment.id,
        changed_by_employee_id=current_user.id,
        start_date=assignment.effective_from,
        end_date=assignment.effective_to,
        employee_id=assignment.employee_id,
        process_id=assignment.process_id,
        restrict_employee_to_coverage=False,
    )
    for key, value in payload.model_dump().items():
        setattr(assignment, key, value)
    impacts.extend(record_roster_change_impact(
        db,
        change_type="EMPLOYEE_ASSIGNMENT_CHANGED",
        source_record_id=assignment.id,
        changed_by_employee_id=current_user.id,
        start_date=assignment.effective_from,
        end_date=assignment.effective_to,
        employee_id=assignment.employee_id,
        process_id=assignment.process_id,
        restrict_employee_to_coverage=False,
    ))
    notifications = create_schedule_impact_notifications(db, impacts)
    db.commit()
    db.refresh(assignment)
    queue_notification_emails(background_tasks, db, notifications)
    return assignment


@router.delete(
    "/assignments/{assignment_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
def delete_employee_assignment(
    assignment_id: UUID,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
    current_user: Employee = Depends(MANAGER),
) -> None:
    assignment = db.get(EmployeeAssignment, assignment_id)
    if assignment is None:
        raise HTTPException(status_code=404, detail="Employee assignment not found")
    impacts = record_roster_change_impact(
        db,
        change_type="EMPLOYEE_ASSIGNMENT_REMOVED",
        source_record_id=assignment.id,
        changed_by_employee_id=current_user.id,
        start_date=assignment.effective_from,
        end_date=assignment.effective_to,
        employee_id=assignment.employee_id,
        process_id=assignment.process_id,
        restrict_employee_to_coverage=False,
    )
    notifications = create_schedule_impact_notifications(db, impacts)
    db.delete(assignment)
    db.commit()
    queue_notification_emails(background_tasks, db, notifications)


@router.get(
    "/availability/{employee_id}",
    response_model=list[WeeklyAvailabilityResponse],
)
def list_availability(
    employee_id: UUID,
    db: Session = Depends(get_db),
    current_user: Employee = Depends(get_current_user),
) -> list[EmployeeAvailability]:
    employee = require_active_employee(db, employee_id)
    require_employee_access(current_user, employee)
    return list(
        db.scalars(
            select(EmployeeAvailability)
            .where(EmployeeAvailability.employee_id == employee_id)
            .order_by(
                EmployeeAvailability.day_of_week,
                EmployeeAvailability.start_time,
            )
        ).all()
    )


@router.post(
    "/availability",
    response_model=WeeklyAvailabilityResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_availability(
    payload: WeeklyAvailabilityInput,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
    current_user: Employee = Depends(get_current_user),
) -> EmployeeAvailability:
    employee = require_active_employee(db, payload.employee_id)
    require_employee_access(current_user, employee)
    ensure_employee_availability_no_overlap(
        db,
        payload.employee_id,
        payload.day_of_week,
        payload.start_time,
        payload.end_time,
    )
    availability = EmployeeAvailability(**payload.model_dump())
    db.add(availability)
    db.flush()
    impacts = record_roster_change_impact(
        db,
        change_type="EMPLOYEE_AVAILABILITY_CHANGED",
        source_record_id=availability.id,
        changed_by_employee_id=current_user.id,
        employee_id=availability.employee_id,
        day_of_week=availability.day_of_week,
    )
    notifications = create_schedule_impact_notifications(db, impacts)
    db.commit()
    db.refresh(availability)
    queue_notification_emails(background_tasks, db, notifications)
    return availability


@router.delete("/availability/{availability_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_availability(
    availability_id: UUID,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
    current_user: Employee = Depends(get_current_user),
) -> None:
    availability = db.get(EmployeeAvailability, availability_id)
    if availability is None:
        raise HTTPException(status_code=404, detail="Availability record not found")
    employee = require_active_employee(db, availability.employee_id)
    require_employee_access(current_user, employee)
    impacts = record_roster_change_impact(
        db,
        change_type="EMPLOYEE_AVAILABILITY_CHANGED",
        source_record_id=availability.id,
        changed_by_employee_id=current_user.id,
        employee_id=availability.employee_id,
        day_of_week=availability.day_of_week,
    )
    notifications = create_schedule_impact_notifications(db, impacts)
    db.delete(availability)
    db.commit()
    queue_notification_emails(background_tasks, db, notifications)


@router.get(
    "/exceptions",
    response_model=list[ScheduleExceptionResponse],
)
def list_schedule_exceptions(
    employee_id: UUID | None = None,
    db: Session = Depends(get_db),
    current_user: Employee = Depends(get_current_user),
) -> list[EmployeeScheduleException]:
    query = select(EmployeeScheduleException).order_by(
        EmployeeScheduleException.exception_date,
        EmployeeScheduleException.employee_id,
    )
    if employee_id is not None:
        employee = require_active_employee(db, employee_id)
        require_employee_access(current_user, employee)
        query = query.where(EmployeeScheduleException.employee_id == employee_id)
    elif current_user.role == EmployeeRole.POD_LEAD:
        query = query.join(Employee).where(Employee.pod_id == current_user.pod_id)
    elif current_user.role == EmployeeRole.EMPLOYEE:
        query = query.where(
            EmployeeScheduleException.employee_id == current_user.id
        )
    return list(db.scalars(query).all())


@router.post(
    "/exceptions",
    response_model=ScheduleExceptionResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_schedule_exception(
    payload: ScheduleExceptionInput,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
    current_user: Employee = Depends(get_current_user),
) -> EmployeeScheduleException:
    employee = require_active_employee(db, payload.employee_id)
    require_employee_access(current_user, employee)
    if payload.process_id is not None:
        require_process_assignment(
            db, payload.employee_id, payload.process_id, payload.exception_date
        )
    ensure_schedule_exception_no_overlap(
        db,
        payload.employee_id,
        payload.process_id,
        payload.exception_date,
        payload.start_time,
        payload.end_time,
    )
    exception = EmployeeScheduleException(**payload.model_dump())
    db.add(exception)
    db.flush()
    impacts = record_roster_change_impact(
        db,
        change_type="EMPLOYEE_SCHEDULE_EXCEPTION_CHANGED",
        source_record_id=exception.id,
        changed_by_employee_id=current_user.id,
        start_date=exception.exception_date,
        end_date=exception.exception_date,
        employee_id=exception.employee_id,
        process_id=exception.process_id,
    )
    notifications = create_schedule_impact_notifications(db, impacts)
    db.commit()
    db.refresh(exception)
    queue_notification_emails(background_tasks, db, notifications)
    return exception


@router.delete("/exceptions/{exception_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_schedule_exception(
    exception_id: UUID,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
    current_user: Employee = Depends(get_current_user),
) -> None:
    exception = db.get(EmployeeScheduleException, exception_id)
    if exception is None:
        raise HTTPException(status_code=404, detail="Schedule exception not found")
    employee = require_active_employee(db, exception.employee_id)
    require_employee_access(current_user, employee)
    impacts = record_roster_change_impact(
        db,
        change_type="EMPLOYEE_SCHEDULE_EXCEPTION_CHANGED",
        source_record_id=exception.id,
        changed_by_employee_id=current_user.id,
        start_date=exception.exception_date,
        end_date=exception.exception_date,
        employee_id=exception.employee_id,
        process_id=exception.process_id,
    )
    notifications = create_schedule_impact_notifications(db, impacts)
    db.delete(exception)
    db.commit()
    queue_notification_emails(background_tasks, db, notifications)


@router.get(
    "/weekly-offs/{employee_id}",
    response_model=list[EmployeeWeeklyOffResponse],
)
def list_weekly_offs(
    employee_id: UUID,
    db: Session = Depends(get_db),
    current_user: Employee = Depends(get_current_user),
) -> list[EmployeeWeeklyOff]:
    employee = require_active_employee(db, employee_id)
    require_employee_access(current_user, employee)
    return list(
        db.scalars(
            select(EmployeeWeeklyOff)
            .where(EmployeeWeeklyOff.employee_id == employee_id)
            .order_by(EmployeeWeeklyOff.effective_from, EmployeeWeeklyOff.day_of_week)
        ).all()
    )


@router.post(
    "/weekly-offs",
    response_model=EmployeeWeeklyOffResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_weekly_off(
    payload: EmployeeWeeklyOffInput,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
    current_user: Employee = Depends(get_current_user),
) -> EmployeeWeeklyOff:
    employee = require_active_employee(db, payload.employee_id)
    require_employee_access(current_user, employee)
    if payload.is_active:
        ensure_employee_weekly_off_no_overlap(
            db,
            payload.employee_id,
            payload.day_of_week,
            payload.effective_from,
            payload.effective_to,
        )
    weekly_off = EmployeeWeeklyOff(**payload.model_dump())
    db.add(weekly_off)
    db.flush()
    if weekly_off.is_active:
        impacts = record_roster_change_impact(
            db,
            change_type="EMPLOYEE_WEEKLY_OFF_CHANGED",
            source_record_id=weekly_off.id,
            changed_by_employee_id=current_user.id,
            start_date=weekly_off.effective_from,
            end_date=weekly_off.effective_to,
            employee_id=weekly_off.employee_id,
            day_of_week=weekly_off.day_of_week,
        )
    else:
        impacts = []
    notifications = create_schedule_impact_notifications(db, impacts)
    db.commit()
    db.refresh(weekly_off)
    queue_notification_emails(background_tasks, db, notifications)
    return weekly_off


@router.put(
    "/weekly-offs/{weekly_off_id}",
    response_model=EmployeeWeeklyOffResponse,
)
def update_weekly_off(
    weekly_off_id: UUID,
    payload: EmployeeWeeklyOffInput,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
    current_user: Employee = Depends(get_current_user),
) -> EmployeeWeeklyOff:
    weekly_off = db.get(EmployeeWeeklyOff, weekly_off_id)
    if weekly_off is None:
        raise HTTPException(status_code=404, detail="Weekly-off record not found")
    existing_employee = require_active_employee(db, weekly_off.employee_id)
    require_employee_access(current_user, existing_employee)
    employee = require_active_employee(db, payload.employee_id)
    require_employee_access(current_user, employee)
    impacts = []
    if weekly_off.is_active:
        impacts.extend(
            record_roster_change_impact(
                db,
                change_type="EMPLOYEE_WEEKLY_OFF_CHANGED",
                source_record_id=weekly_off.id,
                changed_by_employee_id=current_user.id,
                start_date=weekly_off.effective_from,
                end_date=weekly_off.effective_to,
                employee_id=weekly_off.employee_id,
                day_of_week=weekly_off.day_of_week,
            )
        )
    if payload.is_active:
        ensure_employee_weekly_off_no_overlap(
            db,
            payload.employee_id,
            payload.day_of_week,
            payload.effective_from,
            payload.effective_to,
            exclude_id=weekly_off.id,
        )
    for key, value in payload.model_dump().items():
        setattr(weekly_off, key, value)
    if weekly_off.is_active:
        impacts.extend(
            record_roster_change_impact(
                db,
                change_type="EMPLOYEE_WEEKLY_OFF_CHANGED",
                source_record_id=weekly_off.id,
                changed_by_employee_id=current_user.id,
                start_date=weekly_off.effective_from,
                end_date=weekly_off.effective_to,
                employee_id=weekly_off.employee_id,
                day_of_week=weekly_off.day_of_week,
            )
        )
    notifications = create_schedule_impact_notifications(db, impacts)
    db.commit()
    db.refresh(weekly_off)
    queue_notification_emails(background_tasks, db, notifications)
    return weekly_off


@router.get(
    "/weekly-off-preferences/{employee_id}",
    response_model=list[WeeklyOffPreferenceResponse],
)
def list_weekly_off_preferences(
    employee_id: UUID,
    db: Session = Depends(get_db),
    current_user: Employee = Depends(get_current_user),
) -> list[WeeklyOffPreference]:
    employee = require_active_employee(db, employee_id)
    require_employee_access(current_user, employee)
    return list(
        db.scalars(
            select(WeeklyOffPreference)
            .where(WeeklyOffPreference.employee_id == employee_id)
            .order_by(WeeklyOffPreference.preference_rank)
        ).all()
    )


@router.put(
    "/weekly-off-preferences/{employee_id}",
    response_model=list[WeeklyOffPreferenceResponse],
)
def replace_weekly_off_preferences(
    employee_id: UUID,
    payload: WeeklyOffPreferencesInput,
    db: Session = Depends(get_db),
    current_user: Employee = Depends(get_current_user),
) -> list[WeeklyOffPreference]:
    employee = require_active_employee(db, employee_id)
    require_employee_access(current_user, employee)
    db.query(WeeklyOffPreference).filter(
        WeeklyOffPreference.employee_id == employee_id
    ).delete()
    preferences = [
        WeeklyOffPreference(
            employee_id=employee_id,
            day_of_week=item.day_of_week,
            preference_rank=item.preference_rank,
        )
        for item in payload.preferences
    ]
    db.add_all(preferences)
    db.commit()
    return preferences
