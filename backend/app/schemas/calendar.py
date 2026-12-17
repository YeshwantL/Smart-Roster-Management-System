from datetime import date, time
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.models.enums import HolidayPolicy


class BrandInput(BaseModel):
    code: str = Field(min_length=2, max_length=32)
    name: str = Field(min_length=2, max_length=120)
    client_name: str = Field(default="", max_length=120)

    @model_validator(mode="after")
    def normalize_fields(self) -> "BrandInput":
        self.code = self.code.strip().upper()
        self.name = self.name.strip()
        self.client_name = self.client_name.strip() or self.name
        if not self.code or not self.name:
            raise ValueError("Brand code and name are required")
        return self


class BrandResponse(BaseModel):
    id: UUID
    code: str
    name: str
    client_name: str
    is_active: bool

    model_config = ConfigDict(from_attributes=True)


class ProcessInput(BaseModel):
    brand_id: UUID
    code: str = Field(min_length=2, max_length=32)
    name: str = Field(min_length=2, max_length=120)
    description: str = Field(default="", max_length=500)

    @model_validator(mode="after")
    def normalize_fields(self) -> "ProcessInput":
        self.code = self.code.strip().upper()
        self.name = self.name.strip()
        self.description = self.description.strip()
        if not self.code or not self.name:
            raise ValueError("Process code and name are required")
        return self


class ProcessChoice(BaseModel):
    id: UUID
    brand_id: UUID
    brand_name: str
    brand_code: str
    process_name: str
    process_code: str


class OperatingCalendarInput(BaseModel):
    process_id: UUID
    effective_from: date
    effective_to: date | None = None
    public_holiday_policy: HolidayPolicy = HolidayPolicy.CLOSED

    @model_validator(mode="after")
    def validate_effective_range(self) -> "OperatingCalendarInput":
        if self.effective_to is not None and self.effective_to < self.effective_from:
            raise ValueError("effective_to must not be before effective_from")
        return self


class OperatingCalendarResponse(OperatingCalendarInput):
    id: UUID
    is_active: bool

    model_config = ConfigDict(from_attributes=True)


class OperatingRuleInput(BaseModel):
    process_id: UUID
    day_of_week: int = Field(ge=0, le=6)
    shift_code: str = Field(min_length=1, max_length=32)
    start_time: time
    end_time: time
    min_staff: int = Field(ge=0)
    max_staff: int | None = Field(default=None, ge=0)
    effective_from: date
    effective_to: date | None = None
    is_active: bool = True

    @model_validator(mode="after")
    def validate_rule(self) -> "OperatingRuleInput":
        if self.end_time <= self.start_time:
            raise ValueError("end_time must be after start_time")
        if self.max_staff is not None and self.max_staff < self.min_staff:
            raise ValueError("max_staff must be at least min_staff")
        if self.effective_to is not None and self.effective_to < self.effective_from:
            raise ValueError("effective_to must not be before effective_from")
        self.shift_code = self.shift_code.strip().upper()
        return self


class OperatingRuleResponse(OperatingRuleInput):
    id: UUID

    model_config = ConfigDict(from_attributes=True)


class OperatingDayResponse(BaseModel):
    process_id: UUID
    operating_date: date
    is_public_holiday: bool
    holiday_name: str | None
    requires_coverage: bool
    public_holiday_policy: HolidayPolicy | None
    shifts: list[OperatingRuleResponse]


class HolidayInput(BaseModel):
    date: date
    name: str = Field(min_length=1, max_length=120)
    description: str = Field(default="", max_length=300)

    @model_validator(mode="after")
    def normalize_fields(self) -> "HolidayInput":
        self.name = self.name.strip()
        self.description = self.description.strip()
        if not self.name:
            raise ValueError("Holiday name cannot be blank")
        return self


class HolidayResponse(HolidayInput):
    id: UUID

    model_config = ConfigDict(from_attributes=True)


class HolidayProcessOverrideInput(BaseModel):
    process_id: UUID
    holiday_id: UUID
    requires_coverage: bool
    notes: str = Field(default="", max_length=300)


class HolidayProcessOverrideResponse(HolidayProcessOverrideInput):
    id: UUID

    model_config = ConfigDict(from_attributes=True)
