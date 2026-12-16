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
  solver_status: RosterSolverStatus;
  is_published: boolean;
  objective_value: number | null;
  solver_wall_time_seconds: number;
  entry_count: number;
  diagnostics: Record<string, unknown>[];
  created_at: string;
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
  detail?: string;
}

const apiBaseUrl = import.meta.env.VITE_API_BASE_URL ?? "http://localhost:8000";

async function getErrorMessage(response: Response): Promise<string> {
  const body: ApiError = await response.json().catch(() => ({}));
  return body.detail ?? `Request failed (${response.status})`;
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
