from uuid import UUID

from pydantic import BaseModel, ConfigDict, field_validator

from app.models.enums import EmployeeRole


class LoginRequest(BaseModel):
    email: str
    password: str

    @field_validator("email")
    @classmethod
    def normalize_email(cls, value: str) -> str:
        normalized = value.strip().casefold()
        if "@" not in normalized or len(normalized) > 320:
            raise ValueError("A valid email address is required")
        return normalized


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in: int


class CurrentUserResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    full_name: str
    email: str
    role: EmployeeRole
    pod_id: UUID
