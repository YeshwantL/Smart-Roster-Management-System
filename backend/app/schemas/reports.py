from datetime import date, datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, model_validator

from app.models.enums import RosterSolverStatus

ReportView = Literal["company", "pod", "brand", "process", "employee"]


class ReportRosterOption(BaseModel):
    id: UUID
    year: int
    month: int
    version_number: int
    solver_status: RosterSolverStatus
    is_published: bool
    entry_count: int
    created_at: datetime


class GoogleSheetsExportRequest(BaseModel):
    roster_id: UUID
    view: ReportView = "company"
    employee_id: UUID | None = None
    pod_id: UUID | None = None
    brand_id: UUID | None = None
    process_id: UUID | None = None
    date_from: date | None = None
    date_to: date | None = None

    @model_validator(mode="after")
    def validate_date_range(self) -> "GoogleSheetsExportRequest":
        if (
            self.date_from is not None
            and self.date_to is not None
            and self.date_from > self.date_to
        ):
            raise ValueError("date_from must not be after date_to")
        return self


class GoogleSheetsExportResponse(BaseModel):
    spreadsheet_id: str
    spreadsheet_url: str
    title: str


class RosterAnalyticsResponse(BaseModel):
    roster_id: UUID
    year: int
    month: int
    version_number: int
    view: ReportView
    date_from: date
    date_to: date
    employee_workload: list[dict[str, Any]]
    weekly_off_distribution: list[dict[str, Any]]
    weekend_assignments: list[dict[str, Any]]
    brand_coverage: list[dict[str, Any]]
    process_coverage: list[dict[str, Any]]
    conflict_trends: list[dict[str, Any]]
    roster_changes: list[dict[str, Any]]
