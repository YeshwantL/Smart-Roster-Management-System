from datetime import date, time, datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.models.enums import RosterEntryStatus, RosterSolverStatus


class RosterGenerateInput(BaseModel):
    month: int = Field(ge=1, le=12)
    year: int = Field(ge=2000, le=2100)


class RosterSummary(BaseModel):
    id: UUID
    month: int
    year: int
    version_number: int
    solver_status: RosterSolverStatus
    is_published: bool
    objective_value: int | None
    solver_wall_time_seconds: float
    entry_count: int
    diagnostics: list[dict[str, Any]]
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class RosterEntryResponse(BaseModel):
    id: UUID
    employee_id: UUID
    employee_name: str
    work_date: date
    brand_id: UUID
    brand_name: str
    process_id: UUID
    process_name: str
    operating_rule_id: UUID
    shift_code: str
    start_time: time
    end_time: time
    status: RosterEntryStatus


class RosterDetailResponse(RosterSummary):
    entries: list[RosterEntryResponse]
    coverage_summary: list[dict[str, Any]]


class RosterCoverageResponse(BaseModel):
    roster_id: UUID
    solver_status: RosterSolverStatus
    is_published: bool
    total_requirements: int
    met_requirements: int
    total_required_staff: int
    total_assigned_staff: int
    requirements: list[dict[str, Any]]
    diagnostics: list[dict[str, Any]]
