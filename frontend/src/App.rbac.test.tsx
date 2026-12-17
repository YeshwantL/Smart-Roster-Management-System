import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type {
  CurrentUser,
  EmployeeChoice,
  EmployeeRecord,
  PodChoice,
} from "./api";
import App from "./App";

const pod: PodChoice = {
  id: "pod-1",
  code: "POD-01",
  name: "Pod 01",
  lead_employee_id: "lead-1",
  member_count: 1,
};

const employee: EmployeeRecord = {
  id: "employee-1",
  full_name: "Test Employee",
  email: "employee@example.test",
  role: "EMPLOYEE",
  pod_id: pod.id,
  pod_name: pod.name,
  is_active: true,
};

function response(body: unknown): Response {
  return {
    ok: true,
    status: 200,
    json: async () => body,
    blob: async () => new Blob(),
  } as Response;
}

function mockApi(role: CurrentUser["role"]) {
  const user: CurrentUser = {
    id: `${role.toLowerCase()}-1`,
    full_name: "Test User",
    email: "test@example.test",
    role,
    pod_id: pod.id,
  };

  const selfChoice: EmployeeChoice = {
    id: user.id,
    full_name: user.full_name,
    email: user.email,
    pod_id: user.pod_id,
    role: user.role,
  };
  const teamChoice: EmployeeChoice = {
    id: "employee-2",
    full_name: "Selected Employee",
    email: "selected@example.test",
    pod_id: pod.id,
    role: "EMPLOYEE",
  };

  const fetchMock = vi.fn(async (
    request: RequestInfo | URL,
    _init?: RequestInit,
  ) => {
    const url = new URL(String(request), "http://localhost:8000");
    if (url.pathname === "/api/auth/login") {
      return response({ access_token: "test-token", expires_in: 1800 });
    }
    if (url.pathname === "/api/auth/me") return response(user);
    if (url.pathname === "/api/health") return response({ status: "ok" });
    if (url.pathname === "/api/notifications") {
      return response({ unread_count: 0, items: [] });
    }
    if (url.pathname === "/api/dashboard") {
      return response({
        metrics: {},
        entries: [],
        workload_by_employee: [],
        coverage_by_process: [],
        conflicts: [],
        filters: { employees: [], pods: [], brands: [], processes: [] },
      });
    }
    if (url.pathname === "/api/employees") return response([employee]);
    if (url.pathname === "/api/schedules/employees") {
      return response(
        role === "EMPLOYEE" ? [selfChoice] : [selfChoice, teamChoice],
      );
    }
    if (url.pathname === "/api/pods") return response([pod]);
    return response([]);
  });
  vi.stubGlobal("fetch", fetchMock);
  return fetchMock;
}

async function signIn(
  role: CurrentUser["role"],
  url = "/",
): Promise<ReturnType<typeof mockApi>> {
  window.history.replaceState({}, "", url);
  const fetchMock = mockApi(role);
  render(<App />);
  fireEvent.change(screen.getByLabelText("Work email"), {
    target: { value: "test@example.test" },
  });
  fireEvent.change(screen.getByLabelText("Password"), {
    target: { value: "test-password" },
  });
  fireEvent.click(screen.getByRole("button", { name: "Sign in" }));
  await screen.findByRole("heading", { name: "Team dashboard" });
  return fetchMock;
}

describe("role-based navigation and employee actions", () => {
  beforeEach(() => {
    window.history.replaceState({}, "", "/");
  });

  afterEach(() => {
    cleanup();
    vi.unstubAllGlobals();
    window.history.replaceState({}, "", "/");
    window.localStorage.clear();
    delete document.documentElement.dataset.theme;
  });

  it.each(["ADMIN", "OPERATIONS_MANAGER"] as const)(
    "%s can open employee management and manager roster pages",
    async (role) => {
      await signIn(role);

      expect(screen.getByRole("button", { name: "Employees" })).toBeTruthy();
      expect(screen.getByRole("button", { name: "Monthly roster" })).toBeTruthy();
      expect(screen.getByRole("button", { name: "Conflicts" })).toBeTruthy();

      fireEvent.click(screen.getByRole("button", { name: "Employees" }));
      await screen.findByRole("heading", { name: "Employees" });
      expect(screen.getByRole("button", { name: /Add employee/ })).toBeTruthy();
      expect(screen.getByText(employee.email)).toBeTruthy();
    },
  );

  it("limits a Pod Lead to employee management in the UI without manager actions", async () => {
    await signIn("POD_LEAD");

    expect(screen.queryByRole("button", { name: "Monthly roster" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Conflicts" })).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Employees" }));
    await screen.findByRole("heading", { name: "Employees" });
    expect(screen.queryByRole("button", { name: /Add employee/ })).toBeNull();
    expect(screen.queryByRole("button", { name: "Deactivate" })).toBeNull();
  });

  it("does not expose restricted pages to employees through navigation or URL", async () => {
    await signIn("EMPLOYEE", "/?page=employees");

    expect(screen.getByRole("heading", { name: "Team dashboard" })).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Employees" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Monthly roster" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Conflicts" })).toBeNull();
    expect(screen.queryByRole("heading", { name: "Employees" })).toBeNull();
  });

  it("lets employees see their request status but not approve or reject requests", async () => {
    await signIn("EMPLOYEE");

    fireEvent.click(screen.getByRole("button", { name: "Approvals" }));
    await screen.findByRole("heading", { name: "Leave approval queue" });
    expect(
      screen.getByText("Your role can submit leave requests but cannot review them."),
    ).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Approve" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Reject" })).toBeNull();
  });

  it.each(["ADMIN", "OPERATIONS_MANAGER", "POD_LEAD"] as const)(
    "%s can select an employee and submit an administrative leave request",
    async (role) => {
      const fetchMock = await signIn(role);
      fireEvent.click(screen.getByRole("button", { name: "Time off" }));
      await screen.findByRole("heading", {
        name: "Request time off for employee",
      });

      fireEvent.change(screen.getByLabelText("Employee"), {
        target: { value: "employee-2" },
      });
      fireEvent.change(screen.getByLabelText("From"), {
        target: { value: "2045-01-10" },
      });
      fireEvent.change(screen.getByLabelText("To"), {
        target: { value: "2045-01-10" },
      });
      fireEvent.click(screen.getByRole("button", { name: "Submit request" }));
      await screen.findByText("Changes saved.");

      const request = fetchMock.mock.calls.find(([input, init]) => (
        new URL(String(input), "http://localhost:8000").pathname === "/api/leaves"
        && init?.method === "POST"
      ));
      expect(request).toBeTruthy();
      expect(JSON.parse(String(request?.[1]?.body))).toMatchObject({
        employee_id: "employee-2",
      });
      expect(JSON.parse(String(request?.[1]?.body))).not.toHaveProperty(
        "created_by_employee_id",
      );
    },
  );

  it("keeps employee leave requests bound to the signed-in employee", async () => {
    const fetchMock = await signIn("EMPLOYEE");
    fireEvent.click(screen.getByRole("button", { name: "Time off" }));
    await screen.findByRole("heading", { name: "Request time off" });
    expect(screen.queryByLabelText("Employee")).toBeNull();

    fireEvent.change(screen.getByLabelText("From"), {
      target: { value: "2045-01-11" },
    });
    fireEvent.change(screen.getByLabelText("To"), {
      target: { value: "2045-01-11" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Submit request" }));
    await screen.findByText("Changes saved.");

    const request = fetchMock.mock.calls.find(([input, init]) => (
      new URL(String(input), "http://localhost:8000").pathname === "/api/leaves"
      && init?.method === "POST"
    ));
    expect(JSON.parse(String(request?.[1]?.body))).toMatchObject({
      employee_id: "employee-1",
    });
  });

  it("toggles dark mode from the sidebar menu button", async () => {
    await signIn("EMPLOYEE");
    expect(document.documentElement.dataset.theme).toBe("light");

    const toggleToDark = screen.getByRole("button", { name: "Switch to dark mode" });
    expect(toggleToDark.getAttribute("aria-pressed")).toBe("false");
    fireEvent.click(toggleToDark);

    expect(document.documentElement.dataset.theme).toBe("dark");
    const toggleToLight = screen.getByRole("button", { name: "Switch to light mode" });
    expect(toggleToLight.getAttribute("aria-pressed")).toBe("true");
    fireEvent.click(toggleToLight);

    expect(document.documentElement.dataset.theme).toBe("light");
  });

  it("shows Assignments and Brands & Pods tabs to managers while hiding Brands & Pods from employees", async () => {
    await signIn("OPERATIONS_MANAGER");
    fireEvent.click(screen.getByRole("button", { name: "Schedule" }));
    await screen.findByRole("heading", { name: "Schedule management" });

    expect(screen.getByRole("tab", { name: "Assignments" })).toBeTruthy();
    expect(screen.getByRole("tab", { name: "Brands & Pods" })).toBeTruthy();

    fireEvent.click(screen.getByRole("tab", { name: "Assignments" }));
    await screen.findByRole("heading", { name: /Employee assignments/ });

    fireEvent.click(screen.getByRole("tab", { name: "Brands & Pods" }));
    await screen.findByRole("heading", { name: "Add brand" });
    await screen.findByRole("heading", { name: "Add operational pod" });

    cleanup();
    window.localStorage.clear();
    await signIn("EMPLOYEE");
    fireEvent.click(screen.getByRole("button", { name: "Schedule" }));
    await screen.findByRole("heading", { name: "Schedule management" });
    expect(screen.getByRole("tab", { name: "Assignments" })).toBeTruthy();
    expect(screen.queryByRole("tab", { name: "Brands & Pods" })).toBeNull();
  });

  it("navigates from dashboard metric cards to their respective pages", async () => {
    await signIn("OPERATIONS_MANAGER");

    fireEvent.click(screen.getByRole("button", { name: /Active brands/ }));
    await screen.findByRole("heading", { name: "Add brand" });

    fireEvent.click(screen.getByRole("button", { name: "Overview" }));
    fireEvent.click(screen.getByRole("button", { name: /Active processes/ }));
    await screen.findByRole("heading", { name: "Operating shifts" });

    fireEvent.click(screen.getByRole("button", { name: "Overview" }));
    fireEvent.click(screen.getByRole("button", { name: /Upcoming weekly offs/ }));
    await screen.findByRole("heading", { name: "Assigned days off & preferences" });

    fireEvent.click(screen.getByRole("button", { name: "Overview" }));
    fireEvent.click(screen.getByRole("button", { name: /Employees on leave/ }));
    await screen.findByRole("heading", { name: "Request time off for employee" });

    fireEvent.click(screen.getByRole("button", { name: "Overview" }));
    fireEvent.click(screen.getByRole("button", { name: /Unresolved conflicts/ }));
    await screen.findByRole("heading", { name: /Conflict/i });

    fireEvent.click(screen.getByRole("button", { name: "Overview" }));
    fireEvent.click(screen.getByRole("button", { name: /Staffing coverage/ }));
    await screen.findByRole("heading", { name: "Process-wise" });

    fireEvent.click(screen.getByRole("button", { name: "Overview" }));
    fireEvent.click(screen.getByRole("button", { name: /Pending approvals/ }));
    await screen.findByRole("heading", { name: "Roster approvals" });
  });

  it("restores previously opened pages when browser back navigation fires popstate", async () => {
    const pushSpy = vi.spyOn(window.history, "pushState");
    await signIn("OPERATIONS_MANAGER");

    fireEvent.click(screen.getByRole("button", { name: /Active brands/ }));
    await screen.findByRole("heading", { name: "Add brand" });
    expect(window.location.search).toContain("page=calendars");
    expect(window.location.search).toContain("tab=organization");

    fireEvent.click(screen.getByRole("button", { name: "Employees" }));
    await screen.findByRole("heading", { name: "Employees" });
    expect(pushSpy.mock.calls.length).toBeGreaterThanOrEqual(2);

    const previousState = pushSpy.mock.calls[0]?.[0];
    const previousUrl = String(pushSpy.mock.calls[0]?.[2] ?? "/");
    window.history.replaceState(previousState, "", previousUrl);
    fireEvent(window, new PopStateEvent("popstate", { state: previousState }));
    await screen.findByRole("heading", { name: "Add brand" });

    window.history.replaceState({ page: "overview", panel: "calendars" }, "", "/");
    fireEvent(
      window,
      new PopStateEvent("popstate", { state: { page: "overview", panel: "calendars" } }),
    );
    await screen.findByRole("heading", { name: "Team dashboard" });
    pushSpy.mockRestore();
  });

  it("keeps the user signed in and on the same page across a simulated reload", async () => {
    await signIn("OPERATIONS_MANAGER");
    fireEvent.click(screen.getByRole("button", { name: /Active brands/ }));
    await screen.findByRole("heading", { name: "Add brand" });

    cleanup();
    render(<App />);
    await screen.findByRole("heading", { name: "Add brand" });

    fireEvent.click(screen.getAllByRole("button", { name: "Sign out" })[0]);
    await screen.findByRole("heading", { name: "Welcome back" });
    expect(window.localStorage.getItem("datastraw-session")).toBeNull();
  });

  it("renders Approve pod roster and Request changes buttons above shifts for Pod Leads", async () => {
    const fetchMock = await signIn("POD_LEAD");
    const baseImpl = fetchMock.getMockImplementation()!;
    fetchMock.mockImplementation(async (request, init) => {
      const url = new URL(String(request), "http://localhost:8000");
      if (url.pathname === "/api/roster-approvals") {
        return response([
          {
            id: "appr-1",
            roster_version_id: "ver-1",
            year: 2027,
            month: 1,
            version_number: 1,
            pod_id: pod.id,
            pod_name: pod.name,
            reviewer_employee_id: "pod_lead-1",
            reviewer_name: "Test User",
            status: "PENDING",
            requested_at: "2026-12-17T10:00:00Z",
            reviewed_at: null,
            reviewed_by_name: null,
            comment: "",
            entries: [
              {
                id: "entry-1",
                employee_id: "employee-1",
                employee_name: "Taylor Finch",
                work_date: "2027-01-04",
                brand_id: "brand-1",
                brand_name: "Juniper Outfitters",
                process_id: "proc-1",
                process_name: "Customer Support",
                shift_code: "DAY",
                start_time: "08:00",
                end_time: "13:00",
              },
            ],
          },
        ]);
      }
      return baseImpl(request, init);
    });

    fireEvent.click(screen.getByRole("button", { name: "Approvals" }));
    await screen.findByRole("heading", { name: "Roster approvals" });
    const approveButton = await screen.findByRole("button", { name: "Approve pod roster" });
    const requestChangesButton = screen.getByRole("button", { name: "Request changes" });
    const shiftItem = screen.getByText(/Taylor Finch/);
    expect(
      approveButton.compareDocumentPosition(shiftItem)
      & Node.DOCUMENT_POSITION_FOLLOWING,
    ).toBeTruthy();
    expect(requestChangesButton).toBeTruthy();
  });
});
