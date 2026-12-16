from datetime import date, time
from typing import Literal
from uuid import UUID

from pydantic import BaseModel

from app.models.enums import RosterConflictSeverity, RosterConflictStatus, RosterConflictType

DashboardView = Literal["company", "pod", "brand", "process", "employee"]


class DashboardEmployeeOption(BaseModel):
    id: UUID
    full_name: str
    pod_id: UUID
    role: str


class DashboardPodOption(BaseModel):
    id: UUID
    code: str
    name: str


class DashboardBrandOption(BaseModel):
    id: UUID
    code: str
    name: str


class DashboardProcessOption(BaseModel):
    id: UUID
    brand_id: UUID
    brand_name: str
    code: str
    name: str


class DashboardRosterEntry(BaseModel):
    id: UUID
    employee_id: UUID
    employee_name: str
    employee_email: str
    pod_id: UUID
    pod_name: str
    work_date: date
    brand_id: UUID
    brand_name: str
    process_id: UUID
    process_name: str
    operating_rule_id: UUID
    shift_code: str
    start_time: time
    end_time: time
    status: str


class DashboardCoverageByProcess(BaseModel):
    process_id: UUID
    process_name: str
    brand_name: str
    required_staff: int
    assigned_staff: int
    total_shifts: int
    covered_shifts: int
    coverage_percent: float


class DashboardEmployeeWorkload(BaseModel):
    employee_id: UUID
    employee_name: str
    pod_name: str
    shift_count: int
    work_minutes: int


class DashboardConflict(BaseModel):
    id: UUID
    conflict_type: RosterConflictType
    severity: RosterConflictSeverity
    resolution_status: RosterConflictStatus
    is_hard_constraint: bool
    work_date: date
    brand_name: str | None
    process_name: str | None
    employee_name: str | None
    explanation: str


class DashboardMetrics(BaseModel):
    total_employees: int
    active_brands: int
    active_processes: int
    staffing_coverage_percent: float
    unresolved_conflicts: int
    employees_on_leave: int
    upcoming_weekly_offs: int
    pending_approvals: int


class DashboardFilterOptions(BaseModel):
    employees: list[DashboardEmployeeOption]
    pods: list[DashboardPodOption]
    brands: list[DashboardBrandOption]
    processes: list[DashboardProcessOption]


class DashboardResponse(BaseModel):
    year: int
    month: int
    date_from: date
    date_to: date
    view: DashboardView
    metrics: DashboardMetrics
    entries: list[DashboardRosterEntry]
    coverage_by_process: list[DashboardCoverageByProcess]
    workload_by_employee: list[DashboardEmployeeWorkload]
    conflicts: list[DashboardConflict]
    filters: DashboardFilterOptions
