from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.config import get_settings
from app.database import get_db
from app.dependencies import get_current_user
from app.models import Employee
from app.schemas.auth import CurrentUserResponse, LoginRequest, TokenResponse
from app.services.authentication import authenticate_employee, issue_access_token

router = APIRouter(prefix="/api/auth", tags=["authentication"])


@router.post("/login", response_model=TokenResponse)
def login(
    credentials: LoginRequest,
    db: Session = Depends(get_db),
) -> TokenResponse:
    employee = authenticate_employee(db, credentials)
    settings = get_settings()
    token = issue_access_token(employee)
    return TokenResponse(
        access_token=token,
        expires_in=settings.access_token_expire_minutes * 60,
    )


@router.get("/me", response_model=CurrentUserResponse)
def read_current_user(
    current_user: Employee = Depends(get_current_user),
) -> Employee:
    return current_user
