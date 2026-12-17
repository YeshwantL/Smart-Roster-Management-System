import { useEffect, useState, type FormEvent } from "react";
import { getCurrentUser, login, type CurrentUser, type DashboardView } from "./api";
import DashboardViews from "./DashboardViews";
import EmployeeManagement from "./EmployeeManagement";
import NotificationPanel from "./NotificationPanel";
import RosterApprovalWorkflow from "./RosterApprovalWorkflow";
import RosterConflicts from "./RosterConflicts";
import RosterGeneration from "./RosterGeneration";
import SchedulingManagement from "./SchedulingManagement";

type HealthStatus = "checking" | "online" | "offline";
type ThemeMode = "light" | "dark";
type DashboardPage = "overview" | "roster-views" | "calendars" | "availability" | "leave" | "approvals" | "rosters" | "conflicts" | "employees";
type SchedulePanel =
  | "calendars"
  | "availability"
  | "leave"
  | "approvals"
  | "weekly-offs"
  | "holidays"
  | "operating-rules"
  | "assignments"
  | "organization";
type DashboardProps = {
  token: string;
  user: CurrentUser;
  theme: ThemeMode;
  onToggleTheme: () => void;
  onLogout: () => void;
};

function getInitialTheme(): ThemeMode {
  try {
    const saved = window.localStorage.getItem("datastraw-theme");
    if (saved === "light" || saved === "dark") return saved;
  } catch {
    // Ignore storage errors in restricted environments.
  }
  return "light";
}

const navigation = [
  { icon: "▦", label: "Overview", page: "overview" as const },
  { icon: "▧", label: "Roster views", page: "roster-views" as const },
  { icon: "▤", label: "Schedule", page: "calendars" as const },
  { icon: "♙", label: "Team", page: "availability" as const },
  { icon: "♙", label: "Employees", page: "employees" as const },
  { icon: "◷", label: "Time off", page: "leave" as const },
  { icon: "✓", label: "Approvals", page: "approvals" as const },
  { icon: "▦", label: "Monthly roster", page: "rosters" as const },
  { icon: "⚑", label: "Conflicts", page: "conflicts" as const },
];

const SESSION_STORAGE_KEY = "datastraw-session";

type StoredSession = {
  accessToken: string;
  expiresAt: number;
};

function readStoredSession(): StoredSession | null {
  try {
    const raw = window.localStorage.getItem(SESSION_STORAGE_KEY);
    if (!raw) return null;
    const parsed = JSON.parse(raw) as Partial<StoredSession>;
    if (
      typeof parsed.accessToken !== "string"
      || !parsed.accessToken
      || typeof parsed.expiresAt !== "number"
      || parsed.expiresAt <= Date.now()
    ) {
      window.localStorage.removeItem(SESSION_STORAGE_KEY);
      return null;
    }
    return { accessToken: parsed.accessToken, expiresAt: parsed.expiresAt };
  } catch {
    return null;
  }
}

function writeStoredSession(session: StoredSession | null): void {
  try {
    if (session === null) {
      window.localStorage.removeItem(SESSION_STORAGE_KEY);
    } else {
      window.localStorage.setItem(SESSION_STORAGE_KEY, JSON.stringify(session));
    }
  } catch {
    // Ignore storage errors in restricted environments.
  }
}

function App() {
  const [initialSession] = useState<StoredSession | null>(readStoredSession);
  const [token, setToken] = useState<string | null>(initialSession?.accessToken ?? null);
  const [user, setUser] = useState<CurrentUser | null>(null);
  const [expiresAt, setExpiresAt] = useState<number | null>(initialSession?.expiresAt ?? null);
  const [isRestoringSession, setIsRestoringSession] = useState<boolean>(initialSession !== null);
  const [loginError, setLoginError] = useState("");
  const [theme, setTheme] = useState<ThemeMode>(getInitialTheme);

  useEffect(() => {
    document.documentElement.dataset.theme = theme;
    document.documentElement.style.colorScheme = theme;
    try {
      window.localStorage.setItem("datastraw-theme", theme);
    } catch {
      // Ignore storage errors in restricted environments.
    }
  }, [theme]);

  const toggleTheme = () => {
    setTheme((current) => (current === "dark" ? "light" : "dark"));
  };

  const handleLogout = () => {
    setToken(null);
    setUser(null);
    setExpiresAt(null);
    setIsRestoringSession(false);
    writeStoredSession(null);
    window.history.replaceState(null, "", "/");
  };

  useEffect(() => {
    if (!token || user) return;
    let active = true;
    setIsRestoringSession(true);
    void getCurrentUser(token)
      .then((currentUser) => {
        if (!active) return;
        setUser(currentUser);
      })
      .catch(() => {
        if (!active) return;
        setToken(null);
        setUser(null);
        setExpiresAt(null);
        writeStoredSession(null);
      })
      .finally(() => {
        if (active) setIsRestoringSession(false);
      });
    return () => {
      active = false;
    };
  }, [token, user]);

  useEffect(() => {
    if (expiresAt === null) return;
    const timeout = window.setTimeout(() => {
      setToken(null);
      setUser(null);
      setExpiresAt(null);
      writeStoredSession(null);
      setLoginError("Your session has expired. Please sign in again.");
    }, Math.max(0, expiresAt - Date.now()));
    return () => window.clearTimeout(timeout);
  }, [expiresAt]);

  const handleLogin = async (email: string, password: string) => {
    setLoginError("");
    try {
      const result = await login(email, password);
      const currentUser = await getCurrentUser(result.accessToken);
      const nextExpiresAt = Date.now() + result.expiresIn * 1000;
      writeStoredSession({ accessToken: result.accessToken, expiresAt: nextExpiresAt });
      setToken(result.accessToken);
      setUser(currentUser);
      setExpiresAt(nextExpiresAt);
    } catch (error) {
      handleLogout();
      setLoginError(error instanceof Error ? error.message : "Unable to sign in");
    }
  };

  if (isRestoringSession) {
    return (
      <main className="login-page">
        <section className="login-card" role="status" aria-live="polite">
          <div className="eyebrow">SMART ROSTER MANAGEMENT</div>
          <h1>Restoring session…</h1>
          <p className="login-copy">Checking your workspace session.</p>
        </section>
      </main>
    );
  }

  if (!token || !user) {
    return <LoginPage error={loginError} onLogin={handleLogin} />;
  }

  return (
    <Dashboard
      token={token}
      user={user}
      theme={theme}
      onToggleTheme={toggleTheme}
      onLogout={handleLogout}
    />
  );
}

function LoginPage({
  error,
  onLogin,
}: {
  error: string;
  onLogin: (email: string, password: string) => Promise<void>;
}) {
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [isSubmitting, setIsSubmitting] = useState(false);

  const submit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    setIsSubmitting(true);
    try {
      await onLogin(email, password);
    } finally {
      setIsSubmitting(false);
    }
  };

  return (
    <main className="login-page">
      <section className="login-card">
        <a className="brand login-brand" href="#" aria-label="DataStraw home">
          <span className="brand-mark">d</span>
          <span>datastraw<span className="brand-period">.</span></span>
        </a>
        <div className="eyebrow">SMART ROSTER MANAGEMENT</div>
        <h1>Welcome back</h1>
        <p className="login-copy">Sign in to continue to your workspace.</p>
        <form className="login-form" onSubmit={(event) => void submit(event)}>
          <label htmlFor="email">Work email</label>
          <input
            id="email"
            autoComplete="username"
            type="email"
            value={email}
            onChange={(event) => setEmail(event.target.value)}
            placeholder="you@company.com"
            required
          />
          <label htmlFor="password">Password</label>
          <input
            id="password"
            autoComplete="current-password"
            type="password"
            value={password}
            onChange={(event) => setPassword(event.target.value)}
            placeholder="Enter your password"
            required
          />
          {error && <div className="login-error" role="alert">{error}</div>}
          <button className="primary-button login-submit" type="submit" disabled={isSubmitting}>
            {isSubmitting ? "Signing in…" : "Sign in"}
          </button>
        </form>
        <div className="login-note">Access is provided by your organization administrator.</div>
      </section>
    </main>
  );
}

const VALID_PAGES = new Set<DashboardPage>([
  "overview",
  "roster-views",
  "calendars",
  "availability",
  "leave",
  "approvals",
  "rosters",
  "conflicts",
  "employees",
]);
const VALID_PANELS = new Set<SchedulePanel>([
  "calendars",
  "availability",
  "leave",
  "approvals",
  "weekly-offs",
  "holidays",
  "operating-rules",
  "assignments",
  "organization",
]);
const VALID_VIEWS = new Set<DashboardView>([
  "company",
  "pod",
  "brand",
  "process",
  "employee",
]);

type RouteState = {
  page: DashboardPage;
  panel: SchedulePanel;
  view?: DashboardView;
};

function sanitizeRoute(
  role: CurrentUser["role"],
  rawPage?: string | null,
  rawPanel?: string | null,
  rawView?: string | null,
): RouteState {
  const canGenerateRoster = role === "ADMIN" || role === "OPERATIONS_MANAGER";
  let page: DashboardPage = VALID_PAGES.has(rawPage as DashboardPage)
    ? (rawPage as DashboardPage)
    : "overview";
  if (!canGenerateRoster && (page === "rosters" || page === "conflicts")) {
    page = "overview";
  }
  if (role === "EMPLOYEE" && page === "employees") {
    page = "overview";
  }

  let panel: SchedulePanel = VALID_PANELS.has(rawPanel as SchedulePanel)
    ? (rawPanel as SchedulePanel)
    : page === "availability" || page === "leave" || page === "approvals"
      ? page
      : "calendars";
  if (panel === "organization" && !canGenerateRoster) {
    panel = "calendars";
  }

  let view: DashboardView | undefined = VALID_VIEWS.has(rawView as DashboardView)
    ? (rawView as DashboardView)
    : undefined;
  if (view) {
    if (role === "EMPLOYEE") view = "employee";
    else if (role === "POD_LEAD" && view === "company") view = "pod";
  }

  return { page, panel, view };
}

function readRouteFromLocation(role: CurrentUser["role"], state?: unknown): RouteState {
  if (state && typeof state === "object" && "page" in state) {
    const route = state as Partial<RouteState>;
    return sanitizeRoute(role, route.page, route.panel, route.view);
  }
  const params = new URLSearchParams(window.location.search);
  return sanitizeRoute(role, params.get("page"), params.get("tab"), params.get("view"));
}

function buildRouteUrl(route: RouteState): string {
  if (route.page === "overview") return "/";
  const params = new URLSearchParams({ page: route.page });
  if (
    route.page === "calendars"
    || route.page === "availability"
    || route.page === "leave"
    || route.page === "approvals"
  ) {
    params.set("tab", route.panel);
  }
  if (route.page === "roster-views" && route.view) {
    params.set("view", route.view);
  }
  return `/?${params.toString()}`;
}

function Dashboard({ token, user, theme, onToggleTheme, onLogout }: DashboardProps) {
  const [initialRoute] = useState<RouteState>(() => readRouteFromLocation(user.role));
  const [health, setHealth] = useState<HealthStatus>("checking");
  const [activePage, setActivePage] = useState<DashboardPage>(initialRoute.page);
  const [schedulePanel, setSchedulePanel] = useState<SchedulePanel>(initialRoute.panel);
  const [panelRequestKey, setPanelRequestKey] = useState(0);
  const [rosterView, setRosterView] = useState<DashboardView | undefined>(initialRoute.view);
  const canGenerateRoster = user.role === "ADMIN" || user.role === "OPERATIONS_MANAGER";
  const availableNavigation = navigation.filter((item) => (
    (canGenerateRoster || (item.page !== "rosters" && item.page !== "conflicts"))
    && (user.role !== "EMPLOYEE" || item.page !== "employees")
  ));

  useEffect(() => {
    window.history.replaceState(initialRoute, "", buildRouteUrl(initialRoute));
    const handlePopState = (event: PopStateEvent) => {
      const next = readRouteFromLocation(user.role, event.state);
      setActivePage(next.page);
      setSchedulePanel(next.panel);
      setPanelRequestKey((count) => count + 1);
      setRosterView(next.view);
    };
    window.addEventListener("popstate", handlePopState);
    return () => window.removeEventListener("popstate", handlePopState);
  }, [initialRoute, user.role]);

  const commitRoute = (next: RouteState) => {
    if (
      next.page === activePage
      && next.panel === schedulePanel
      && next.view === rosterView
    ) {
      return;
    }
    window.history.pushState(next, "", buildRouteUrl(next));
  };

  const openPage = (page: DashboardPage, panel?: SchedulePanel, view?: DashboardView) => {
    const nextPanel: SchedulePanel = panel ?? (
      page === "availability" || page === "leave" || page === "approvals" || page === "calendars"
        ? page
        : schedulePanel
    );
    const nextView = view ?? (page === "roster-views" ? undefined : rosterView);
    const sanitized = sanitizeRoute(user.role, page, nextPanel, nextView);
    commitRoute(sanitized);
    setActivePage(sanitized.page);
    if (
      panel
      || sanitized.page === "calendars"
      || sanitized.page === "availability"
      || sanitized.page === "leave"
      || sanitized.page === "approvals"
    ) {
      setSchedulePanel(sanitized.panel);
      setPanelRequestKey((count) => count + 1);
    }
    setRosterView(sanitized.view);
  };

  const handleScheduleTabChange = (nextPanel: SchedulePanel) => {
    const sanitized = sanitizeRoute(user.role, activePage, nextPanel, rosterView);
    commitRoute(sanitized);
    setSchedulePanel(sanitized.panel);
  };

  const handleRosterViewChange = (nextView: DashboardView) => {
    const sanitized = sanitizeRoute(user.role, "roster-views", schedulePanel, nextView);
    commitRoute(sanitized);
    setRosterView(sanitized.view);
  };
  const apiBaseUrl = import.meta.env.VITE_API_BASE_URL ?? "http://localhost:8000";
  const initials = user.full_name
    .split(" ")
    .map((part) => part[0])
    .slice(0, 2)
    .join("")
    .toUpperCase();
  const roleLabel = user.role.replaceAll("_", " ");

  useEffect(() => {
    const controller = new AbortController();
    const checkHealth = async () => {
      try {
        const response = await fetch(`${apiBaseUrl}/api/health`, { signal: controller.signal });
        if (!response.ok) throw new Error(`Backend returned ${response.status}`);
        const body: { status?: string } = await response.json();
        setHealth(body.status === "ok" ? "online" : "offline");
      } catch (error) {
        if (error instanceof Error && error.name === "AbortError") return;
        setHealth("offline");
      }
    };

    void checkHealth();
    return () => controller.abort();
  }, [apiBaseUrl]);

  return (
    <div className="app-shell">
      <aside className="sidebar">
        <a
          className="brand"
          href="/"
          aria-label="DataStraw home"
          onClick={(event) => {
            event.preventDefault();
            openPage("overview");
          }}
        >
          <span className="brand-mark">d</span>
          <span>datastraw<span className="brand-period">.</span></span>
        </a>
        <div className="workspace-label">WORKSPACE</div>
        <button className="workspace-switcher">
          <span className="workspace-avatar">N</span>
          <span className="workspace-name">DataStraw<small>Workspace</small></span>
          <span className="chevron">⌄</span>
        </button>
        <div className="nav-label">MENU</div>
        <nav aria-label="Main navigation">
          {availableNavigation.map((item) => (
            <button
              className={`nav-item${activePage === item.page ? " active" : ""}`}
              type="button"
              onClick={() => openPage(item.page)}
              key={item.label}
            >
              <span className="nav-icon" aria-hidden="true">{item.icon}</span>
              {item.label}
            </button>
          ))}
        </nav>
        <div className="sidebar-bottom">
          <button
            className="theme-toggle"
            type="button"
            onClick={onToggleTheme}
            aria-pressed={theme === "dark"}
            aria-label={theme === "dark" ? "Switch to light mode" : "Switch to dark mode"}
          >
            <span className="theme-toggle-icon" aria-hidden="true">{theme === "dark" ? "☀" : "☾"}</span>
            <span className="theme-toggle-label">{theme === "dark" ? "Light mode" : "Dark mode"}</span>
            <span className={`theme-toggle-pill${theme === "dark" ? " is-dark" : ""}`} aria-hidden="true" />
          </button>
          <div className="help-card">
            <div className="help-icon">?</div>
            <strong>Need a hand?</strong>
            <p>Visit our help center to get started.</p>
            <a href="mailto:support@datastraw.example">Visit help center <span>↗</span></a>
          </div>
          <button className="profile-button" onClick={onLogout} aria-label="Sign out">
            <span className="profile-avatar">{initials}</span>
            <span className="profile-name">{user.full_name}<small>{roleLabel}</small></span>
            <span className="logout-label">Sign out</span>
          </button>
        </div>
      </aside>

      <main className="main-content">
        <header className="topbar">
          <div className="breadcrumbs">Workspace <span>/</span> <strong>{availableNavigation.find((item) => item.page === activePage)?.label}</strong></div>
          <div className="topbar-actions">
            <div className={`connection-status ${health}`} role="status">
              <span className="status-dot" />
              {health === "checking" ? "Connecting…" : health === "online" ? "System online" : "API offline"}
            </div>
            <NotificationPanel token={token} />
            <span className="role-badge">{roleLabel}</span>
            <span className="topbar-avatar" title={`${user.full_name} · ${roleLabel}`}>{initials}</span>
            <button className="logout-topbar" onClick={onLogout}>Sign out</button>
          </div>
        </header>

        <div className="page-content">
          {activePage === "overview" ? (
            <DashboardViews
              token={token}
              user={user}
              mode="overview"
              onOpenRosterViews={() => openPage("roster-views")}
              onOpenConflicts={() => openPage(canGenerateRoster ? "conflicts" : "roster-views")}
              onOpenEmployees={() => openPage(user.role === "EMPLOYEE" ? "roster-views" : "employees")}
              onOpenBrands={() => (
                canGenerateRoster
                  ? openPage("calendars", "organization")
                  : openPage("roster-views", undefined, user.role === "POD_LEAD" ? "brand" : "employee")
              )}
              onOpenProcesses={() => (
                user.role === "EMPLOYEE"
                  ? openPage("roster-views", undefined, "employee")
                  : openPage("calendars", "operating-rules")
              )}
              onOpenCoverage={() => openPage("roster-views", undefined, user.role === "EMPLOYEE" ? "employee" : "process")}
              onOpenLeaves={() => openPage("leave", "leave")}
              onOpenWeeklyOffs={() => openPage("availability", "weekly-offs")}
              onOpenApprovals={() => (
                user.role === "EMPLOYEE" ? openPage("leave", "leave") : openPage("approvals", "approvals")
              )}
            />
          ) : activePage === "roster-views" ? (
            <DashboardViews
              token={token}
              user={user}
              mode="views"
              initialView={rosterView}
              onViewChange={handleRosterViewChange}
              onOpenRosterViews={() => openPage("roster-views")}
              onOpenConflicts={() => openPage(canGenerateRoster ? "conflicts" : "roster-views")}
              onOpenEmployees={() => openPage(user.role === "EMPLOYEE" ? "roster-views" : "employees")}
              onOpenBrands={() => (
                canGenerateRoster
                  ? openPage("calendars", "organization")
                  : openPage("roster-views", undefined, user.role === "POD_LEAD" ? "brand" : "employee")
              )}
              onOpenProcesses={() => (
                user.role === "EMPLOYEE"
                  ? openPage("roster-views", undefined, "employee")
                  : openPage("calendars", "operating-rules")
              )}
              onOpenCoverage={() => openPage("roster-views", undefined, user.role === "EMPLOYEE" ? "employee" : "process")}
              onOpenLeaves={() => openPage("leave", "leave")}
              onOpenWeeklyOffs={() => openPage("availability", "weekly-offs")}
              onOpenApprovals={() => (
                user.role === "EMPLOYEE" ? openPage("leave", "leave") : openPage("approvals", "approvals")
              )}
            />
          ) : activePage === "employees" ? (
            <EmployeeManagement token={token} user={user} />
          ) : activePage === "rosters" && canGenerateRoster ? (
            <RosterGeneration token={token} user={user} />
          ) : activePage === "conflicts" && canGenerateRoster ? (
            <RosterConflicts token={token} user={user} />
          ) : activePage === "approvals" ? (
            <>
              {user.role !== "EMPLOYEE" && (
                <RosterApprovalWorkflow token={token} user={user} />
              )}
              <SchedulingManagement
                token={token}
                user={user}
                initialPanel={schedulePanel}
                panelRequestKey={panelRequestKey}
                onPanelChange={handleScheduleTabChange}
              />
            </>
          ) : (
            <SchedulingManagement
              token={token}
              user={user}
              initialPanel={schedulePanel}
              panelRequestKey={panelRequestKey}
              onPanelChange={handleScheduleTabChange}
            />
          )}
        </div>
      </main>
    </div>
  );
}

export default App;
