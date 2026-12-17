from datetime import date, time
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator


class EmployeeChoice(BaseModel):
    id: UUID
    full_name: str
    email: str
    pod_id: UUID
    role: str


class EmployeeAssignmentInput(BaseModel):
    employee_id: UUID
    process_id: UUID
    is_active: bool = True
    effective_from: date
    effective_to: date | None = None

    @model_validator(mode="after")
    def validate_effective_range(self) -> "EmployeeAssignmentInput":
        if self.effective_to is not None and self.effective_to < self.effective_from:
            raise ValueError("effective_to must not be before effective_from")
        return self


class EmployeeAssignmentResponse(EmployeeAssignmentInput):
    id: UUID

    model_config = ConfigDict(from_attributes=True)


class EmployeeAssignmentDetail(EmployeeAssignmentResponse):
    employee_name: str
    employee_email: str
    pod_id: UUID
    brand_id: UUID
    brand_name: str
    brand_code: str
    process_name: str
    process_code: str


class WeeklyAvailabilityInput(BaseModel):
    employee_id: UUID
    day_of_week: int = Field(ge=0, le=6)
    start_time: time
    end_time: time
    is_available: bool = True

    @model_validator(mode="after")
    def validate_time_range(self) -> "WeeklyAvailabilityInput":
        if self.end_time <= self.start_time:
            raise ValueError("end_time must be after start_time")
        return self


class WeeklyAvailabilityResponse(WeeklyAvailabilityInput):
    id: UUID

    model_config = ConfigDict(from_attributes=True)


class ScheduleExceptionInput(BaseModel):
    employee_id: UUID
    process_id: UUID | None = None
    exception_date: date
    start_time: time | None = None
    end_time: time | None = None
    is_available: bool
    reason: str = Field(default="", max_length=300)

    @model_validator(mode="after")
    def validate_exception(self) -> "ScheduleExceptionInput":
        if (self.start_time is None) != (self.end_time is None):
            raise ValueError("start_time and end_time must both be set or both be empty")
        if (
            self.start_time is not None
            and self.end_time is not None
            and self.end_time <= self.start_time
        ):
            raise ValueError("end_time must be after start_time")
        self.reason = self.reason.strip()
        return self


class ScheduleExceptionResponse(ScheduleExceptionInput):
    id: UUID

    model_config = ConfigDict(from_attributes=True)


class WeeklyOffPreferenceItem(BaseModel):
    day_of_week: int = Field(ge=0, le=6)
    preference_rank: int = Field(ge=1)


class WeeklyOffPreferencesInput(BaseModel):
    preferences: list[WeeklyOffPreferenceItem]

    @model_validator(mode="after")
    def validate_preferences(self) -> "WeeklyOffPreferencesInput":
        days = [item.day_of_week for item in self.preferences]
        ranks = [item.preference_rank for item in self.preferences]
        if len(days) != len(set(days)):
            raise ValueError("A weekday may only be selected once")
        if len(ranks) != len(set(ranks)):
            raise ValueError("Preference ranks must be unique")
        return self


class WeeklyOffPreferenceResponse(WeeklyOffPreferenceItem):
    id: UUID
    employee_id: UUID

    model_config = ConfigDict(from_attributes=True)


class EmployeeWeeklyOffInput(BaseModel):
    employee_id: UUID
    day_of_week: int = Field(ge=0, le=6)
    effective_from: date
    effective_to: date | None = None
    is_active: bool = True

    @model_validator(mode="after")
    def validate_effective_range(self) -> "EmployeeWeeklyOffInput":
        if self.effective_to is not None and self.effective_to < self.effective_from:
            raise ValueError("effective_to must not be before effective_from")
        return self


class EmployeeWeeklyOffResponse(EmployeeWeeklyOffInput):
    id: UUID

    model_config = ConfigDict(from_attributes=True)
