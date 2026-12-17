from datetime import date, datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.models.enums import CompOffStatus, LeaveStatus, LeaveType


class LeaveRequestInput(BaseModel):
    start_date: date
    end_date: date
    leave_type: LeaveType = LeaveType.PLANNED
    reason: str = Field(default="", max_length=300)
    comp_off_record_id: UUID | None = None
    employee_id: UUID | None = None

    @model_validator(mode="after")
    def validate_request(self) -> "LeaveRequestInput":
        if self.end_date < self.start_date:
            raise ValueError("end_date must not be before start_date")
        if (self.leave_type == LeaveType.COMP_OFF) != (
            self.comp_off_record_id is not None
        ):
            raise ValueError("A comp-off request must include exactly one comp-off record")
        self.reason = self.reason.strip()
        return self


class LeaveDecisionInput(BaseModel):
    approved: bool
    comment: str = Field(default="", max_length=300)


class LeaveResponse(BaseModel):
    id: UUID
    employee_id: UUID
    employee_name: str
    start_date: date
    end_date: date
    leave_type: LeaveType
    status: LeaveStatus
    reason: str
    created_by_employee_id: UUID | None
    reviewed_by_employee_id: UUID | None
    reviewed_at: datetime | None
    review_comment: str
    comp_off_record_id: UUID | None


class CompOffCreateInput(BaseModel):
    employee_id: UUID
    earned_on: date
    expires_on: date | None = None
    reason: str = Field(default="", max_length=300)

    @model_validator(mode="after")
    def validate_dates(self) -> "CompOffCreateInput":
        if self.expires_on is not None and self.expires_on < self.earned_on:
            raise ValueError("expires_on must not be before earned_on")
        self.reason = self.reason.strip()
        return self


class CompOffResponse(BaseModel):
    id: UUID
    employee_id: UUID
    earned_on: date
    expires_on: date | None
    used_on: date | None
    status: CompOffStatus
    reason: str

    model_config = ConfigDict(from_attributes=True)
