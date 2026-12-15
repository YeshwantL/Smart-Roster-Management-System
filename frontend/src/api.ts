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
