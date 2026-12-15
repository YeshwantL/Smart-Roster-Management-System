from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database import get_db
from app.dependencies import get_current_user, require_employee_access, require_roles
from app.models import (
    Employee,
    EmployeeAvailability,
    EmployeeRole,
    EmployeeScheduleException,
    EmployeeWeeklyOff,
    WeeklyOffPreference,
)
from app.schemas.schedules import (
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

router = APIRouter(prefix="/api/schedules", tags=["employee schedules"])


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
    db.commit()
    db.refresh(availability)
    return availability


@router.delete("/availability/{availability_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_availability(
    availability_id: UUID,
    db: Session = Depends(get_db),
    current_user: Employee = Depends(get_current_user),
) -> None:
    availability = db.get(EmployeeAvailability, availability_id)
    if availability is None:
        raise HTTPException(status_code=404, detail="Availability record not found")
    employee = require_active_employee(db, availability.employee_id)
    require_employee_access(current_user, employee)
    db.delete(availability)
    db.commit()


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
    db: Session = Depends(get_db),
    current_user: Employee = Depends(get_current_user),
) -> EmployeeScheduleException:
    employee = require_active_employee(db, payload.employee_id)
    require_employee_access(current_user, employee)
    if payload.process_id is not None:
        require_process_assignment(db, payload.employee_id, payload.process_id)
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
    db.commit()
    db.refresh(exception)
    return exception


@router.delete("/exceptions/{exception_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_schedule_exception(
    exception_id: UUID,
    db: Session = Depends(get_db),
    current_user: Employee = Depends(get_current_user),
) -> None:
    exception = db.get(EmployeeScheduleException, exception_id)
    if exception is None:
        raise HTTPException(status_code=404, detail="Schedule exception not found")
    employee = require_active_employee(db, exception.employee_id)
    require_employee_access(current_user, employee)
    db.delete(exception)
    db.commit()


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
    db.commit()
    db.refresh(weekly_off)
    return weekly_off


@router.put(
    "/weekly-offs/{weekly_off_id}",
    response_model=EmployeeWeeklyOffResponse,
)
def update_weekly_off(
    weekly_off_id: UUID,
    payload: EmployeeWeeklyOffInput,
    db: Session = Depends(get_db),
    current_user: Employee = Depends(get_current_user),
) -> EmployeeWeeklyOff:
    weekly_off = db.get(EmployeeWeeklyOff, weekly_off_id)
    if weekly_off is None:
        raise HTTPException(status_code=404, detail="Weekly-off record not found")
    employee = require_active_employee(db, payload.employee_id)
    require_employee_access(current_user, employee)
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
    db.commit()
    db.refresh(weekly_off)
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
