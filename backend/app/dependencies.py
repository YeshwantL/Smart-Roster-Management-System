from collections.abc import Callable
from uuid import UUID

import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import Employee, EmployeeRole
from app.services.security import decode_access_token

bearer_scheme = HTTPBearer(auto_error=False)


def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    db: Session = Depends(get_db),
) -> Employee:
    unauthorized = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Invalid or expired authentication token",
        headers={"WWW-Authenticate": "Bearer"},
    )
    if credentials is None:
        raise unauthorized

    try:
        payload = decode_access_token(credentials.credentials)
        employee_id = UUID(payload["sub"])
    except (jwt.InvalidTokenError, KeyError, TypeError, ValueError):
        raise unauthorized from None

    employee = db.scalar(select(Employee).where(Employee.id == employee_id))
    if employee is None or not employee.is_active:
        raise unauthorized
    return employee


def require_roles(*allowed_roles: EmployeeRole) -> Callable[..., Employee]:
    def role_dependency(
        current_user: Employee = Depends(get_current_user),
    ) -> Employee:
        if current_user.role not in allowed_roles:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Your role does not have access to this resource",
            )
        return current_user

    return role_dependency


def require_employee_access(current_user: Employee, employee: Employee) -> None:
    if current_user.role in {EmployeeRole.ADMIN, EmployeeRole.OPERATIONS_MANAGER}:
        return
    if current_user.id == employee.id:
        return
    if (
        current_user.role == EmployeeRole.POD_LEAD
        and current_user.pod_id == employee.pod_id
    ):
        return
    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail="You do not have access to this employee's schedule",
    )
