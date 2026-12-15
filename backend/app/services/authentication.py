from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Employee
from app.schemas.auth import LoginRequest
from app.services.security import create_access_token, verify_password


def authenticate_employee(db: Session, credentials: LoginRequest) -> Employee:
    employee = db.scalar(
        select(Employee).where(Employee.email == credentials.email)
    )
    if (
        employee is None
        or not employee.is_active
        or not verify_password(credentials.password, employee.password_hash)
    ):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Incorrect email or password",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return employee


def issue_access_token(employee: Employee) -> str:
    return create_access_token(str(employee.id))
