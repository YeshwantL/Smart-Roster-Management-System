from uuid import UUID

from pydantic import BaseModel, Field, field_validator, model_validator

from app.models import EmployeeRole


def _normalize_name(value: str) -> str:
    normalized = value.strip()
    if not normalized:
        raise ValueError("A name is required")
    return normalized


def _normalize_email(value: str) -> str:
    normalized = value.strip().casefold()
    if (
        "@" not in normalized
        or normalized.startswith("@")
        or normalized.endswith("@")
        or len(normalized) > 320
    ):
        raise ValueError("A valid email address is required")
    return normalized


class EmployeeCreate(BaseModel):
    full_name: str = Field(min_length=1, max_length=120)
    email: str = Field(min_length=3, max_length=320)
    password: str = Field(min_length=12, max_length=128)
    pod_id: UUID

    @field_validator("full_name")
    @classmethod
    def normalize_full_name(cls, value: str) -> str:
        return _normalize_name(value)

    @field_validator("email")
    @classmethod
    def normalize_email(cls, value: str) -> str:
        return _normalize_email(value)


class EmployeeUpdate(BaseModel):
    full_name: str | None = Field(default=None, min_length=1, max_length=120)
    email: str | None = Field(default=None, min_length=3, max_length=320)
    pod_id: UUID | None = None
    is_active: bool | None = None

    @field_validator("full_name")
    @classmethod
    def normalize_full_name(cls, value: str | None) -> str | None:
        return _normalize_name(value) if value is not None else None

    @field_validator("email")
    @classmethod
    def normalize_email(cls, value: str | None) -> str | None:
        return _normalize_email(value) if value is not None else None

    @model_validator(mode="after")
    def validate_changes(self) -> "EmployeeUpdate":
        if not self.model_fields_set:
            raise ValueError("At least one employee field must be provided")
        if any(getattr(self, field) is None for field in self.model_fields_set):
            raise ValueError("Employee fields cannot be null")
        return self


class EmployeeResponse(BaseModel):
    id: UUID
    full_name: str
    email: str
    role: EmployeeRole
    pod_id: UUID
    pod_name: str
    is_active: bool
