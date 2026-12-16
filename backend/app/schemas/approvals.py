from datetime import date, datetime, time
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field, model_validator

from app.models.enums import RosterApprovalStatus


class RosterApprovalDecisionInput(BaseModel):
    decision: Literal["APPROVE", "REQUEST_CHANGES"]
    comment: str = Field(default="", max_length=500)

    @model_validator(mode="after")
    def require_change_comment(self) -> "RosterApprovalDecisionInput":
        self.comment = self.comment.strip()
        if self.decision == "REQUEST_CHANGES" and not self.comment:
            raise ValueError("A comment is required when requesting changes.")
        return self


class PodRosterEntry(BaseModel):
    id: UUID
    employee_id: UUID
    employee_name: str
    work_date: date
    brand_id: UUID
    brand_name: str
    process_id: UUID
    process_name: str
    shift_code: str
    start_time: time
    end_time: time


class RosterApprovalQueueItem(BaseModel):
    id: UUID
    roster_version_id: UUID
    year: int
    month: int
    version_number: int
    pod_id: UUID
    pod_name: str
    reviewer_employee_id: UUID
    reviewer_name: str
    status: RosterApprovalStatus
    requested_at: datetime
    reviewed_at: datetime | None
    reviewed_by_name: str | None
    comment: str
    entries: list[PodRosterEntry]


class RosterApprovalResponse(BaseModel):
    id: UUID
    roster_version_id: UUID
    year: int
    month: int
    version_number: int
    pod_id: UUID
    pod_name: str
    reviewer_employee_id: UUID
    reviewer_name: str
    status: RosterApprovalStatus
    requested_at: datetime
    reviewed_at: datetime | None
    reviewed_by_name: str | None
    comment: str
