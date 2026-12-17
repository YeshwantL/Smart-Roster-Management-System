export type EmployeeRole =
  | "ADMIN"
  | "OPERATIONS_MANAGER"
  | "POD_LEAD"
  | "EMPLOYEE";

export interface CurrentUser {
  id: string;
  full_name: string;
  email: string;
  role: EmployeeRole;
  pod_id: string;
}

export type HolidayPolicy = "OPERATE" | "CLOSED";
export type LeaveStatus = "PENDING" | "APPROVED" | "REJECTED";
export type LeaveType = "PLANNED" | "SICK" | "COMP_OFF";

export interface ProcessChoice {
  id: string;
  brand_id: string;
  brand_name: string;
  brand_code: string;
  process_name: string;
  process_code: string;
}

export interface EmployeeChoice {
  id: string;
  full_name: string;
  email: string;
  pod_id: string;
  role: EmployeeRole;
}

export interface EmployeeRecord extends EmployeeChoice {
  pod_name: string;
  is_active: boolean;
}

export interface PodChoice {
  id: string;
  code: string;
  name: string;
  lead_employee_id: string;
  member_count: number;
}

export interface BrandRecord {
  id: string;
  code: string;
  name: string;
  client_name: string;
  is_active: boolean;
}

export interface EmployeeAssignmentRecord {
  id: string;
  employee_id: string;
  employee_name: string;
  employee_email: string;
  pod_id: string;
  process_id: string;
  brand_id: string;
  brand_name: string;
  brand_code: string;
  process_name: string;
  process_code: string;
  is_active: boolean;
  effective_from: string;
  effective_to: string | null;
}

export interface Holiday {
  id: string;
  date: string;
  name: string;
  description: string;
}

export interface OperatingCalendar {
  id: string;
  process_id: string;
  effective_from: string;
  effective_to: string | null;
  public_holiday_policy: HolidayPolicy;
  is_active: boolean;
}

export interface OperatingRule {
  id: string;
  process_id: string;
  day_of_week: number;
  shift_code: string;
  start_time: string;
  end_time: string;
  min_staff: number;
  max_staff: number | null;
  effective_from: string;
  effective_to: string | null;
  is_active: boolean;
}

export interface HolidayOverride {
  id: string;
  process_id: string;
  holiday_id: string;
  requires_coverage: boolean;
  notes: string;
}

export interface WeeklyAvailability {
  id: string;
  employee_id: string;
  day_of_week: number;
  start_time: string;
  end_time: string;
  is_available: boolean;
}

export interface ScheduleException {
  id: string;
  employee_id: string;
  process_id: string | null;
  exception_date: string;
  start_time: string | null;
  end_time: string | null;
  is_available: boolean;
  reason: string;
}

export interface EmployeeWeeklyOff {
  id: string;
  employee_id: string;
  day_of_week: number;
  effective_from: string;
  effective_to: string | null;
  is_active: boolean;
}

export interface WeeklyOffPreference {
  id: string;
  employee_id: string;
  day_of_week: number;
  preference_rank: number;
}

export interface CompOffRecord {
  id: string;
  employee_id: string;
  earned_on: string;
  expires_on: string | null;
  used_on: string | null;
  status: "AVAILABLE" | "USED" | "EXPIRED";
  reason: string;
}

export interface LeaveRequest {
  id: string;
  employee_id: string;
  employee_name: string;
  start_date: string;
  end_date: string;
  leave_type: LeaveType;
  status: LeaveStatus;
  reason: string;
  created_by_employee_id: string | null;
  reviewed_by_employee_id: string | null;
  reviewed_at: string | null;
  review_comment: string;
  comp_off_record_id: string | null;
}

export type RosterSolverStatus =
  | "OPTIMAL"
  | "FEASIBLE"
  | "INFEASIBLE"
  | "UNKNOWN"
  | "MODEL_INVALID";

export interface RosterSummary {
  id: string;
  month: number;
  year: number;
  version_number: number;
  generation_group_id: string | null;
  fairness_score: number | null;
  fairness_summary: {
    score_breakdown?: Record<string, number>;
    score_weights?: Record<string, number>;
    explanation?: string;
    difference_count_from_best?: number;
    [key: string]: unknown;
  } | null;
  solver_status: RosterSolverStatus;
  is_published: boolean;
  requires_review: boolean;
  objective_value: number | null;
  solver_wall_time_seconds: number;
  entry_count: number;
  diagnostics: Record<string, unknown>[];
  created_at: string;
}

export interface RosterGenerationResponse extends RosterSummary {
  alternatives: RosterSummary[];
  selected_alternative_id: string | null;
}

export interface RosterEntry {
  id: string;
  employee_id: string;
  employee_name: string;
  work_date: string;
  brand_id: string;
  brand_name: string;
  process_id: string;
  process_name: string;
  operating_rule_id: string;
  shift_code: string;
  start_time: string;
  end_time: string;
  status: "SCHEDULED";
}

export interface RosterDetail extends RosterSummary {
  entries: RosterEntry[];
  coverage_summary: RosterCoverageRequirement[];
}

export interface RosterEditAudit {
  id: string;
  source_roster_version_id: string;
  roster_version_id: string;
  changed_by_employee_id: string | null;
  changed_by_name: string | null;
  action: string;
  changes: Record<string, unknown>;
  created_at: string;
}

export type RosterApprovalStatus = "PENDING" | "APPROVED" | "CHANGES_REQUESTED";

export interface PodRosterEntry {
  id: string;
  employee_id: string;
  employee_name: string;
  work_date: string;
  brand_id: string;
  brand_name: string;
  process_id: string;
  process_name: string;
  shift_code: string;
  start_time: string;
  end_time: string;
}

export interface RosterApprovalRecord {
  id: string;
  roster_version_id: string;
  year: number;
  month: number;
  version_number: number;
  pod_id: string;
  pod_name: string;
  reviewer_employee_id: string;
  reviewer_name: string;
  status: RosterApprovalStatus;
  requested_at: string;
  reviewed_at: string | null;
  reviewed_by_name: string | null;
  comment: string;
}

export interface RosterApprovalQueueItem extends RosterApprovalRecord {
  entries: PodRosterEntry[];
}

export interface InAppNotification {
  id: string;
  notification_type: string;
  title: string;
  message: string;
  data: Record<string, unknown>;
  created_at: string;
  read_at: string | null;
}

export interface NotificationList {
  unread_count: number;
  items: InAppNotification[];
}

export interface RosterChangeImpact {
  id: string;
  roster_version_id: string;
  change_type: string;
  source_record_id: string;
  employee_id: string | null;
  process_id: string | null;
  start_date: string;
  end_date: string;
  affected_entries: Array<Record<string, string | null>>;
  status: string;
  generated_roster_version_id: string | null;
  created_at: string;
}

export interface RosterCoverageRequirement {
  date: string;
  brand_id: string;
  brand_name: string;
  process_id: string;
  process_name: string;
  operating_rule_id: string;
  shift_code: string;
  start_time: string;
  end_time: string;
  minimum_staff: number;
  maximum_staff: number | null;
  eligible_employee_count: number;
  assigned_staff: number;
  shortage: number;
  covered: boolean;
}

export interface RosterCoverage {
  roster_id: string;
  solver_status: RosterSolverStatus;
  is_published: boolean;
  total_requirements: number;
  met_requirements: number;
  total_required_staff: number;
  total_assigned_staff: number;
  requirements: RosterCoverageRequirement[];
  diagnostics: Record<string, unknown>[];
}

export type RosterConflictType =
  | "UNCOVERED_SHIFT"
  | "INSUFFICIENT_STAFFING"
  | "APPROVED_LEAVE"
  | "UNAVAILABLE"
  | "WEEKLY_OFF"
  | "HOLIDAY_VIOLATION"
  | "OVERLAPPING_ASSIGNMENT"
  | "CROSS_BRAND_CONFLICT"
  | "INVALID_ASSIGNMENT"
  | "EXPIRED_ASSIGNMENT"
  | "CAPACITY_EXCEEDED"
  | "PREFERENCE_VIOLATION"
  | "COVERAGE_IMPACT";

export type RosterConflictSeverity = "CRITICAL" | "HIGH" | "MEDIUM" | "LOW";
export type RosterConflictStatus = "OPEN" | "RESOLVED";

export interface BackupRecommendation {
  employee_id: string;
  employee_name: string;
  pod_id: string;
  action: "ADD" | "REPLACE";
  score: number;
  reasons: string[];
  daily_minutes_after: number;
  weekly_minutes_after: number;
}

export interface RosterConflict {
  id: string;
  roster_version_id: string;
  conflict_type: RosterConflictType;
  severity: RosterConflictSeverity;
  resolution_status: RosterConflictStatus;
  is_hard_constraint: boolean;
  work_date: string;
  brand_id: string | null;
  brand_name: string | null;
  process_id: string | null;
  process_name: string | null;
  employee_id: string | null;
  employee_name: string | null;
  affected_entry_id: string | null;
  related_entry_id: string | null;
  operating_rule_id: string | null;
  explanation: string;
  suggested_resolution: string;
  backup_recommendations: BackupRecommendation[];
  details: Record<string, unknown>;
  resolution_note: string | null;
  resolved_by_employee_id: string | null;
  resolved_at: string | null;
  created_at: string;
}

export interface RosterConflictExplanation {
  conflict_id: string;
  roster_id: string;
  solver_status: RosterSolverStatus;
  deterministic_explanation: string;
  ai_explanation: string;
  coverage_explanation: string;
  affected_assignments: string[];
  backup_assessments: { candidate_number: number; explanation: string }[];
  proposed_backup_assessment: string | null;
  next_steps: string[];
  change_summary: string;
  explanation_source: "AI" | "DETERMINISTIC_FALLBACK";
  fallback_reason: string | null;
}

export type DashboardView = "company" | "pod" | "brand" | "process" | "employee";

export interface DashboardRosterEntry extends RosterEntry {
  employee_email: string;
  pod_id: string;
  pod_name: string;
}

export interface DashboardConflict {
  id: string;
  conflict_type: RosterConflictType;
  severity: RosterConflictSeverity;
  resolution_status: RosterConflictStatus;
  is_hard_constraint: boolean;
  work_date: string;
  brand_name: string | null;
  process_name: string | null;
  employee_name: string | null;
  explanation: string;
}

export interface DashboardMetrics {
  total_employees: number;
  active_brands: number;
  active_processes: number;
  staffing_coverage_percent: number;
  unresolved_conflicts: number;
  employees_on_leave: number;
  upcoming_weekly_offs: number;
  pending_approvals: number;
}

export interface DashboardCoverageByProcess {
  process_id: string;
  process_name: string;
  brand_name: string;
  required_staff: number;
  assigned_staff: number;
  total_shifts: number;
  covered_shifts: number;
  coverage_percent: number;
}

export interface DashboardEmployeeWorkload {
  employee_id: string;
  employee_name: string;
  pod_name: string;
  shift_count: number;
  work_minutes: number;
}

export interface DashboardFilterOptions {
  employees: Array<Pick<EmployeeChoice, "id" | "full_name" | "pod_id" | "role">>;
  pods: Array<{ id: string; code: string; name: string }>;
  brands: Array<{ id: string; code: string; name: string }>;
  processes: Array<{
    id: string;
    brand_id: string;
    brand_name: string;
    code: string;
    name: string;
  }>;
}

export interface DashboardResponse {
  year: number;
  month: number;
  date_from: string;
  date_to: string;
  view: DashboardView;
  metrics: DashboardMetrics;
  entries: DashboardRosterEntry[];
  coverage_by_process: DashboardCoverageByProcess[];
  workload_by_employee: DashboardEmployeeWorkload[];
  conflicts: DashboardConflict[];
  filters: DashboardFilterOptions;
}

export interface ReportRosterOption {
  id: string;
  year: number;
  month: number;
  version_number: number;
  solver_status: RosterSolverStatus;
  is_published: boolean;
  entry_count: number;
  created_at: string;
}

export interface RosterAnalytics {
  roster_id: string;
  year: number;
  month: number;
  version_number: number;
  view: DashboardView;
  date_from: string;
  date_to: string;
  employee_workload: Record<string, unknown>[];
  weekly_off_distribution: Record<string, unknown>[];
  weekend_assignments: Record<string, unknown>[];
  brand_coverage: Record<string, unknown>[];
  process_coverage: Record<string, unknown>[];
  conflict_trends: Record<string, unknown>[];
  roster_changes: Record<string, unknown>[];
}

export interface GoogleSheetsExportResult {
  spreadsheet_id: string;
  spreadsheet_url: string;
  title: string;
}

interface TokenResponse {
  access_token: string;
  token_type: "bearer";
  expires_in: number;
}

export interface LoginResult {
  accessToken: string;
  expiresIn: number;
}

interface ApiError {
  detail?: unknown;
}

const apiBaseUrl = import.meta.env.VITE_API_BASE_URL ?? "http://localhost:8000";

async function getErrorMessage(response: Response): Promise<string> {
  const body: ApiError = await response.json().catch(() => ({}));
  if (typeof body.detail === "string") return body.detail;
  if (body.detail !== undefined && body.detail !== null) {
    return JSON.stringify(body.detail);
  }
  return `Request failed (${response.status})`;
}

export async function login(email: string, password: string): Promise<LoginResult> {
  const response = await fetch(`${apiBaseUrl}/api/auth/login`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ email, password }),
  });
  if (!response.ok) throw new Error(await getErrorMessage(response));

  const body: TokenResponse = await response.json();
  return { accessToken: body.access_token, expiresIn: body.expires_in };
}

export async function getCurrentUser(token: string): Promise<CurrentUser> {
  const response = await fetch(`${apiBaseUrl}/api/auth/me`, {
    headers: { Authorization: `Bearer ${token}` },
  });
  if (!response.ok) throw new Error(await getErrorMessage(response));
  return response.json();
}

export async function apiRequest<T>(
  token: string,
  path: string,
  options: { method?: string; body?: unknown } = {},
): Promise<T | undefined> {
  const response = await fetch(`${apiBaseUrl}${path}`, {
    method: options.method ?? "GET",
    headers: {
      Authorization: `Bearer ${token}`,
      ...(options.body === undefined ? {} : { "Content-Type": "application/json" }),
    },
    ...(options.body === undefined ? {} : { body: JSON.stringify(options.body) }),
  });
  if (!response.ok) throw new Error(await getErrorMessage(response));
  if (response.status === 204) return undefined;
  return response.json();
}

export async function downloadApiFile(
  token: string,
  path: string,
  filename: string,
): Promise<void> {
  const response = await fetch(`${apiBaseUrl}${path}`, {
    headers: { Authorization: `Bearer ${token}` },
  });
  if (!response.ok) throw new Error(await getErrorMessage(response));
  const objectUrl = URL.createObjectURL(await response.blob());
  const anchor = document.createElement("a");
  anchor.href = objectUrl;
  anchor.download = filename;
  document.body.appendChild(anchor);
  anchor.click();
  anchor.remove();
  window.setTimeout(() => URL.revokeObjectURL(objectUrl), 0);
}
