from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from app.database import get_db
from app.dependencies import get_current_user, require_roles
from app.models import Employee, EmployeeRole, Pod
from app.schemas.employees import EmployeeCreate, EmployeeResponse, EmployeeUpdate
from app.services.security import hash_password

router = APIRouter(prefix="/api/employees", tags=["employees"])
MANAGER = require_roles(EmployeeRole.ADMIN, EmployeeRole.OPERATIONS_MANAGER)


def _employee_response(employee: Employee) -> EmployeeResponse:
    return EmployeeResponse(
        id=employee.id,
        full_name=employee.full_name,
        email=employee.email,
        role=employee.role,
        pod_id=employee.pod_id,
        pod_name=employee.pod.name,
        is_active=employee.is_active,
    )


def _find_employee(db: Session, employee_id: UUID) -> Employee:
    employee = db.get(Employee, employee_id)
    if employee is None:
        raise HTTPException(status_code=404, detail="Employee not found")
    return employee


def _ensure_unique_email(
    db: Session, email: str, exclude_employee_id: UUID | None = None
) -> None:
    query = select(Employee.id).where(func.lower(Employee.email) == email)
    if exclude_employee_id is not None:
        query = query.where(Employee.id != exclude_employee_id)
    if db.scalar(query) is not None:
        raise HTTPException(status_code=409, detail="An employee with this email already exists")


def _active_pod(db: Session, pod_id: UUID) -> Pod:
    pod = db.scalar(
        select(Pod).where(Pod.id == pod_id, Pod.is_active.is_(True))
    )
    if pod is None:
        raise HTTPException(status_code=404, detail="Active pod not found")
    return pod


def _ensure_can_deactivate(
    db: Session, employee: Employee, current_user: Employee
) -> None:
    if employee.id == current_user.id:
        raise HTTPException(
            status_code=409, detail="You cannot deactivate your own account"
        )
    is_pod_lead = db.scalar(
        select(Pod.id).where(Pod.lead_employee_id == employee.id)
    )
    if is_pod_lead is not None:
        raise HTTPException(
            status_code=409,
            detail="Reassign this pod's lead before deactivating the employee",
        )
    if employee.role == EmployeeRole.ADMIN:
        active_admins = db.scalar(
            select(func.count(Employee.id)).where(
                Employee.role == EmployeeRole.ADMIN,
                Employee.is_active.is_(True),
            )
        ) or 0
        if active_admins <= 1:
            raise HTTPException(
                status_code=409,
                detail="The last active administrator cannot be deactivated",
            )


@router.get("", response_model=list[EmployeeResponse])
def list_employees(
    include_inactive: bool = Query(default=False),
    db: Session = Depends(get_db),
    current_user: Employee = Depends(get_current_user),
) -> list[EmployeeResponse]:
    is_manager = current_user.role in {
        EmployeeRole.ADMIN,
        EmployeeRole.OPERATIONS_MANAGER,
    }
    if include_inactive and not is_manager:
        raise HTTPException(
            status_code=403, detail="Only managers can view inactive employees"
        )

    query = select(Employee).options(selectinload(Employee.pod))
    if not include_inactive:
        query = query.where(Employee.is_active.is_(True))
    if current_user.role == EmployeeRole.POD_LEAD:
        query = query.where(Employee.pod_id == current_user.pod_id)
    elif current_user.role == EmployeeRole.EMPLOYEE:
        query = query.where(Employee.id == current_user.id)
    employees = db.scalars(query.order_by(Employee.full_name)).all()
    return [_employee_response(employee) for employee in employees]


@router.post(
    "",
    response_model=EmployeeResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_employee(
    payload: EmployeeCreate,
    db: Session = Depends(get_db),
    _: Employee = Depends(MANAGER),
) -> EmployeeResponse:
    pod = _active_pod(db, payload.pod_id)
    _ensure_unique_email(db, payload.email)
    employee = Employee(
        id=uuid4(),
        full_name=payload.full_name,
        email=payload.email,
        password_hash=hash_password(payload.password),
        role=EmployeeRole.EMPLOYEE,
        pod_id=pod.id,
    )
    db.add(employee)
    db.commit()
    db.refresh(employee)
    return _employee_response(employee)


@router.patch("/{employee_id}", response_model=EmployeeResponse)
def update_employee(
    employee_id: UUID,
    payload: EmployeeUpdate,
    db: Session = Depends(get_db),
    current_user: Employee = Depends(MANAGER),
) -> EmployeeResponse:
    employee = _find_employee(db, employee_id)
    if (
        current_user.role == EmployeeRole.OPERATIONS_MANAGER
        and employee.role == EmployeeRole.ADMIN
    ):
        raise HTTPException(
            status_code=403,
            detail="Operations managers cannot edit administrator accounts",
        )
    changes = payload.model_dump(exclude_unset=True)

    if "email" in changes:
        _ensure_unique_email(db, changes["email"], employee.id)
    if "pod_id" in changes and changes["pod_id"] != employee.pod_id:
        _active_pod(db, changes["pod_id"])
        is_pod_lead = db.scalar(
            select(Pod.id).where(Pod.lead_employee_id == employee.id)
        )
        if is_pod_lead is not None:
            raise HTTPException(
                status_code=409,
                detail="Reassign this pod's lead before moving the employee",
            )
    if changes.get("is_active") is False and employee.is_active:
        _ensure_can_deactivate(db, employee, current_user)

    for field, value in changes.items():
        setattr(employee, field, value)
    db.commit()
    db.refresh(employee)
    return _employee_response(employee)
