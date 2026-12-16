from datetime import date, time, datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.models.enums import (
    RosterConflictSeverity,
    RosterConflictStatus,
    RosterConflictType,
    RosterEntryStatus,
    RosterSolverStatus,
)


class RosterGenerateInput(BaseModel):
    month: int = Field(ge=1, le=12)
    year: int = Field(ge=2000, le=2100)


class RosterSummary(BaseModel):
    id: UUID
    month: int
    year: int
    version_number: int
    generation_group_id: UUID | None = None
    fairness_score: float | None = None
    fairness_summary: dict[str, Any] | None = None
    solver_status: RosterSolverStatus
    is_published: bool
    requires_review: bool = False
    objective_value: int | None
    solver_wall_time_seconds: float
    entry_count: int
    diagnostics: list[dict[str, Any]]
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class RosterGenerationResponse(RosterSummary):
    alternatives: list[RosterSummary]
    selected_alternative_id: UUID | None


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


class BackupRecommendation(BaseModel):
    employee_id: UUID
    employee_name: str
    pod_id: UUID
    action: str
    score: float
    reasons: list[str]
    daily_minutes_after: int
    weekly_minutes_after: int


class RosterConflictResponse(BaseModel):
    id: UUID
    roster_version_id: UUID
    conflict_type: RosterConflictType
    severity: RosterConflictSeverity
    resolution_status: RosterConflictStatus
    is_hard_constraint: bool
    work_date: date
    brand_id: UUID | None
    brand_name: str | None = None
    process_id: UUID | None
    process_name: str | None = None
    employee_id: UUID | None
    employee_name: str | None = None
    affected_entry_id: UUID | None
    related_entry_id: UUID | None
    operating_rule_id: UUID | None
    explanation: str
    suggested_resolution: str
    backup_recommendations: list[BackupRecommendation]
    details: dict[str, Any]
    resolution_note: str | None
    resolved_by_employee_id: UUID | None
    resolved_at: datetime | None
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class RosterConflictExplanationInput(BaseModel):
    proposed_backup_employee_id: UUID | None = None


class RosterBackupExplanation(BaseModel):
    candidate_number: int
    explanation: str


class RosterConflictExplanationResponse(BaseModel):
    conflict_id: UUID
    roster_id: UUID
    solver_status: RosterSolverStatus
    deterministic_explanation: str
    ai_explanation: str
    coverage_explanation: str
    affected_assignments: list[str]
    backup_assessments: list[RosterBackupExplanation]
    proposed_backup_assessment: str | None
    next_steps: list[str]
    change_summary: str
    explanation_source: Literal["AI", "DETERMINISTIC_FALLBACK"]
    fallback_reason: str | None


class ResolveRosterConflictInput(BaseModel):
    backup_employee_id: UUID
    resolution_note: str | None = Field(default=None, max_length=500)


class RosterEditInput(BaseModel):
    action: Literal["ASSIGN", "REPLACE", "REMOVE"]
    entry_id: UUID | None = None
    employee_id: UUID | None = None
    work_date: date | None = None
    operating_rule_id: UUID | None = None
    note: str | None = Field(default=None, max_length=500)

    @model_validator(mode="after")
    def validate_action_fields(self) -> "RosterEditInput":
        if self.note is not None:
            self.note = self.note.strip() or None
        if self.action == "ASSIGN":
            if self.employee_id is None or self.work_date is None or self.operating_rule_id is None:
                raise ValueError(
                    "ASSIGN requires employee_id, work_date, and operating_rule_id"
                )
            if self.entry_id is not None:
                raise ValueError("ASSIGN must not include entry_id")
        elif self.action == "REPLACE":
            if self.entry_id is None or self.employee_id is None:
                raise ValueError("REPLACE requires entry_id and employee_id")
        elif self.entry_id is None:
            raise ValueError("REMOVE requires entry_id")
        return self


class RosterEditAuditResponse(BaseModel):
    id: UUID
    source_roster_version_id: UUID
    roster_version_id: UUID
    changed_by_employee_id: UUID | None
    changed_by_name: str | None = None
    action: str
    changes: dict[str, Any]
    created_at: datetime


class RosterChangeImpactResponse(BaseModel):
    id: UUID
    roster_version_id: UUID
    change_type: str
    source_record_id: UUID
    employee_id: UUID | None
    process_id: UUID | None
    start_date: date
    end_date: date
    affected_entries: list[dict[str, Any]]
    status: str
    generated_roster_version_id: UUID | None
    created_at: datetime


class RosterRegenerationInput(BaseModel):
    impact_id: UUID
