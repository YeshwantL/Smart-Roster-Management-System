import { useEffect, useState, type FormEvent } from "react";
import { getCurrentUser, login, type CurrentUser } from "./api";
import RosterGeneration from "./RosterGeneration";
import SchedulingManagement from "./SchedulingManagement";

type HealthStatus = "checking" | "online" | "offline";
type DashboardPage = "overview" | "calendars" | "availability" | "leave" | "approvals" | "rosters";
type DashboardProps = {
  token: string;
  user: CurrentUser;
  onLogout: () => void;
};

const navigation = [
  { icon: "▦", label: "Overview", page: "overview" as const },
  { icon: "▤", label: "Schedule", page: "calendars" as const },
  { icon: "♙", label: "Team", page: "availability" as const },
  { icon: "◷", label: "Time off", page: "leave" as const },
  { icon: "✓", label: "Approvals", page: "approvals" as const },
  { icon: "▦", label: "Monthly roster", page: "rosters" as const },
];

const shifts = [
  { time: "07:00 – 15:00", name: "Morning shift", team: "12 team members", coverage: "92%", color: "mint" },
  { time: "15:00 – 23:00", name: "Evening shift", team: "9 team members", coverage: "78%", color: "lavender" },
  { time: "23:00 – 07:00", name: "Night shift", team: "6 team members", coverage: "100%", color: "peach" },
];

function App() {
  const [token, setToken] = useState<string | null>(null);
  const [user, setUser] = useState<CurrentUser | null>(null);
  const [expiresAt, setExpiresAt] = useState<number | null>(null);
  const [loginError, setLoginError] = useState("");

  const handleLogout = () => {
    setToken(null);
    setUser(null);
    setExpiresAt(null);
  };

  useEffect(() => {
    if (expiresAt === null) return;
    const timeout = window.setTimeout(() => {
      setToken(null);
      setUser(null);
      setExpiresAt(null);
      setLoginError("Your session has expired. Please sign in again.");
    }, Math.max(0, expiresAt - Date.now()));
    return () => window.clearTimeout(timeout);
  }, [expiresAt]);

  const handleLogin = async (email: string, password: string) => {
    setLoginError("");
    try {
      const result = await login(email, password);
      const currentUser = await getCurrentUser(result.accessToken);
      setToken(result.accessToken);
      setUser(currentUser);
      setExpiresAt(Date.now() + result.expiresIn * 1000);
    } catch (error) {
      handleLogout();
      setLoginError(error instanceof Error ? error.message : "Unable to sign in");
    }
  };

  if (!token || !user) {
    return <LoginPage error={loginError} onLogin={handleLogin} />;
  }

  return (
    <Dashboard
      token={token}
      user={user}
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

function Dashboard({ token, user, onLogout }: DashboardProps) {
  const [health, setHealth] = useState<HealthStatus>("checking");
  const [activePage, setActivePage] = useState<DashboardPage>("overview");
  const canGenerateRoster = user.role === "ADMIN" || user.role === "OPERATIONS_MANAGER";
  const availableNavigation = canGenerateRoster
    ? navigation
    : navigation.filter((item) => item.page !== "rosters");
  const apiBaseUrl = import.meta.env.VITE_API_BASE_URL ?? "http://localhost:8000";
  const firstName = user.full_name.split(" ")[0];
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
        <a className="brand" href="#" aria-label="DataStraw home">
          <span className="brand-mark">d</span>
          <span>datastraw<span className="brand-period">.</span></span>
        </a>
        <div className="workspace-label">WORKSPACE</div>
        <button className="workspace-switcher">
          <span className="workspace-avatar">N</span>
          <span className="workspace-name">Northstar Care<small>Organization</small></span>
          <span className="chevron">⌄</span>
        </button>
        <div className="nav-label">MENU</div>
        <nav aria-label="Main navigation">
          {availableNavigation.map((item) => (
            <button
              className={`nav-item${activePage === item.page ? " active" : ""}`}
              type="button"
              onClick={() => setActivePage(item.page)}
              key={item.label}
            >
              <span className="nav-icon" aria-hidden="true">{item.icon}</span>
              {item.label}
            </button>
          ))}
        </nav>
        <div className="sidebar-bottom">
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
            <button className="icon-button" aria-label="Notifications">♧<span className="notification-dot" /></button>
            <span className="role-badge">{roleLabel}</span>
            <span className="topbar-avatar" title={`${user.full_name} · ${roleLabel}`}>{initials}</span>
            <button className="logout-topbar" onClick={onLogout}>Sign out</button>
          </div>
        </header>

        <div className="page-content">
          {activePage === "overview" ? (
            <>
          <section className="welcome-row">
            <div>
              <div className="eyebrow">
                {new Intl.DateTimeFormat("en-US", {
                  weekday: "long",
                  month: "long",
                  day: "numeric",
                  year: "numeric",
                }).format(new Date()).toUpperCase()}
              </div>
              <h1>Good morning, {firstName} <span>✦</span></h1>
              <p className="welcome-copy">Here’s what’s happening with your team today.</p>
            </div>
            <button className="primary-button" onClick={() => setActivePage("calendars")}>Manage calendars <span>→</span></button>
          </section>

          <section className="metrics-grid" aria-label="Team overview">
            <article className="metric-card">
              <div className="metric-heading"><span>Team members</span><span className="metric-icon green">♙</span></div>
              <div className="metric-value">48 <span className="metric-change">↑ 4.2%</span></div>
              <div className="metric-caption">Compared to last month</div>
              <div className="mini-avatars"><i>JD</i><i>SK</i><i>ML</i><i>+45</i></div>
            </article>
            <article className="metric-card">
              <div className="metric-heading"><span>Shifts this week</span><span className="metric-icon lilac">◷</span></div>
              <div className="metric-value">126 <span className="metric-change">↑ 8.1%</span></div>
              <div className="metric-caption">Across all departments</div>
              <div className="metric-bar"><span /></div>
            </article>
            <article className="metric-card">
              <div className="metric-heading"><span>Coverage rate</span><span className="metric-icon amber">▤</span></div>
              <div className="metric-value">94.8<span className="metric-unit">%</span> <span className="metric-change">↑ 2.4%</span></div>
              <div className="metric-caption">Target is 95% coverage</div>
              <div className="metric-bar amber-bar"><span /></div>
            </article>
            <article className="metric-card">
              <div className="metric-heading"><span>Pending requests</span><span className="metric-icon pink">♧</span></div>
              <div className="metric-value">7 <span className="metric-note">needs review</span></div>
              <div className="metric-caption">Time off and shift swaps</div>
              <a className="review-link" href="#">Review requests <span>→</span></a>
            </article>
          </section>

          <section className="content-grid">
            <article className="panel schedule-panel">
              <div className="panel-heading">
                <div><h2>Today’s schedule</h2><p>All departments · 3 shifts</p></div>
                <button className="text-button">View schedule <span>→</span></button>
              </div>
              <div className="shift-list">
                {shifts.map((shift) => (
                  <div className="shift-row" key={shift.name}>
                    <span className={`shift-indicator ${shift.color}`} />
                    <div className="shift-info"><strong>{shift.name}</strong><span>{shift.time}</span></div>
                    <div className="shift-team"><span className="tiny-avatars">● ● ●</span><span>{shift.team}</span></div>
                    <div className="coverage"><strong>{shift.coverage}</strong><span>coverage</span></div>
                    <span className="row-arrow">›</span>
                  </div>
                ))}
              </div>
              <div className="schedule-footer"><span><i className="legend-dot green-dot" /> On track</span><span><i className="legend-dot amber-dot" /> Needs attention</span></div>
            </article>

            <article className="panel activity-panel">
              <div className="panel-heading">
                <div><h2>Team activity</h2><p>Latest updates from your team</p></div>
                <button className="more-button" aria-label="More activity options">···</button>
              </div>
              <div className="activity-list">
                <div className="activity-item"><span className="activity-avatar blue">JD</span><div><p><strong>Jamie Davis</strong> requested time off</p><span>Today, 9:42 AM · Oct 28 – 30</span></div><span className="activity-tag pending">Pending</span></div>
                <div className="activity-item"><span className="activity-avatar orange">SK</span><div><p><strong>Sam Kim</strong> swapped a shift with <strong>Riley</strong></p><span>Today, 8:16 AM · Evening shift</span></div><span className="activity-tag approved">Approved</span></div>
                <div className="activity-item"><span className="activity-avatar purple">ML</span><div><p><strong>Morgan Lee</strong> completed onboarding</p><span>Yesterday, 4:30 PM · New team member</span></div></div>
              </div>
              <button className="activity-footer">View all activity <span>→</span></button>
            </article>
          </section>

          <footer className="page-footer"><span>© 2024 DataStraw</span><span>Smart scheduling, made simple.</span><a href="mailto:support@datastraw.example">Help & support</a></footer>
            </>
          ) : activePage === "rosters" && canGenerateRoster ? (
            <RosterGeneration token={token} user={user} />
          ) : (
            <SchedulingManagement
              token={token}
              user={user}
              initialPanel={activePage === "availability"
                ? "availability"
                : activePage === "leave"
                  ? "leave"
                  : activePage === "approvals"
                    ? "approvals"
                    : "calendars"}
            />
          )}
        </div>
      </main>
    </div>
  );
}

export default App;
