import { useEffect, useMemo, useState } from "react";
import {
  Bar,
  BarChart,
  CartesianGrid,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import {
  apiRequest,
  type CurrentUser,
  type DashboardResponse,
  type DashboardView as ViewKind,
} from "./api";
import ReportingPanel from "./ReportingPanel";

type Props = {
  token: string;
  user: CurrentUser;
  mode: "overview" | "views";
  initialView?: ViewKind;
  onViewChange?: (view: ViewKind) => void;
  onOpenRosterViews: () => void;
  onOpenConflicts: () => void;
  onOpenEmployees: () => void;
  onOpenBrands: () => void;
  onOpenProcesses: () => void;
  onOpenCoverage: () => void;
  onOpenLeaves: () => void;
  onOpenWeeklyOffs: () => void;
  onOpenApprovals: () => void;
};

const viewLabels: Record<ViewKind, string> = {
  company: "Company-wide",
  pod: "Pod-wise",
  brand: "Brand-wise",
  process: "Process-wise",
  employee: "Employee-wise",
};

const monthNames = [
  "January", "February", "March", "April", "May", "June",
  "July", "August", "September", "October", "November", "December",
];
const weekDays = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"];

function getMonthBounds(year: number, month: number) {
  const first = new Date(year, month - 1, 1);
  const last = new Date(year, month, 0);
  return {
    start: `${year}-${String(month).padStart(2, "0")}-01`,
    end: `${year}-${String(month).padStart(2, "0")}-${String(last.getDate()).padStart(2, "0")}`,
    firstWeekday: first.getDay(),
    days: last.getDate(),
  };
}

function DashboardViews({
  token,
  user,
  mode,
  initialView,
  onViewChange,
  onOpenRosterViews,
  onOpenConflicts,
  onOpenEmployees,
  onOpenBrands,
  onOpenProcesses,
  onOpenCoverage,
  onOpenLeaves,
  onOpenWeeklyOffs,
  onOpenApprovals,
}: Props) {
  const today = new Date();
  const [year, setYear] = useState(today.getFullYear());
  const [month, setMonth] = useState(today.getMonth() + 1);
  const initialBounds = getMonthBounds(today.getFullYear(), today.getMonth() + 1);
  const [dateFrom, setDateFrom] = useState(initialBounds.start);
  const [dateTo, setDateTo] = useState(initialBounds.end);
  const [view, setView] = useState<ViewKind>(
    initialView ?? (user.role === "EMPLOYEE" ? "employee" : user.role === "POD_LEAD" ? "pod" : "company"),
  );
  const [employeeId, setEmployeeId] = useState("");
  const [podId, setPodId] = useState("");
  const [brandId, setBrandId] = useState("");
  const [processId, setProcessId] = useState("");
  const [searchText, setSearchText] = useState("");
  const [search, setSearch] = useState("");
  const [sortBy, setSortBy] = useState("date");
  const [sortOrder, setSortOrder] = useState<"asc" | "desc">("asc");
  const [layout, setLayout] = useState<"calendar" | "table">("calendar");
  const [data, setData] = useState<DashboardResponse | null>(null);
  const [isLoading, setIsLoading] = useState(true);
  const [error, setError] = useState("");

  const isManager = user.role === "ADMIN" || user.role === "OPERATIONS_MANAGER";
  const availableViews: ViewKind[] = isManager
    ? ["company", "pod", "brand", "process", "employee"]
    : user.role === "POD_LEAD"
      ? ["pod", "brand", "process", "employee"]
      : ["employee"];
  const monthBounds = getMonthBounds(year, month);

  useEffect(() => {
    const timer = window.setTimeout(() => setSearch(searchText.trim()), 250);
    return () => window.clearTimeout(timer);
  }, [searchText]);

  useEffect(() => {
    if (initialView && availableViews.includes(initialView)) {
      setView(initialView);
    }
  }, [availableViews, initialView]);

  useEffect(() => {
    if (!availableViews.includes(view)) setView(availableViews[0]);
  }, [availableViews, view]);

  useEffect(() => {
    let active = true;
    setIsLoading(true);
    setError("");
    const params = new URLSearchParams({
      year: String(year),
      month: String(month),
      date_from: dateFrom || monthBounds.start,
      date_to: dateTo || monthBounds.end,
      view,
      sort_by: sortBy,
      sort_order: sortOrder,
    });
    if (employeeId) params.set("employee_id", employeeId);
    if (podId) params.set("pod_id", podId);
    if (brandId) params.set("brand_id", brandId);
    if (processId) params.set("process_id", processId);
    if (search) params.set("search", search);
    void apiRequest<DashboardResponse>(token, `/api/dashboard?${params.toString()}`)
      .then((result) => {
        if (active) {
          setData(result ?? null);
          if (!result) setError("The dashboard API returned no data.");
        }
      })
      .catch((requestError: unknown) => {
        if (active) {
          setError(requestError instanceof Error ? requestError.message : "Unable to load dashboard data");
        }
      })
      .finally(() => {
        if (active) setIsLoading(false);
      });
    return () => {
      active = false;
    };
  }, [
    brandId,
    dateFrom,
    dateTo,
    employeeId,
    month,
    monthBounds.end,
    monthBounds.start,
    podId,
    processId,
    search,
    sortBy,
    sortOrder,
    token,
    view,
    year,
  ]);

  const setMonthValue = (value: number) => {
    setMonth(value);
    const bounds = getMonthBounds(year, value);
    setDateFrom(bounds.start);
    setDateTo(bounds.end);
  };

  const setYearValue = (value: number) => {
    if (!Number.isInteger(value) || value < 2000 || value > 2100) return;
    setYear(value);
    const bounds = getMonthBounds(value, month);
    setDateFrom(bounds.start);
    setDateTo(bounds.end);
  };

  const scopedEntries = data?.entries ?? [];
  const dayGroups = useMemo(() => {
    const groups = new Map<string, typeof scopedEntries>();
    for (const entry of scopedEntries) {
      const current = groups.get(entry.work_date) ?? [];
      current.push(entry);
      groups.set(entry.work_date, current);
    }
    return groups;
  }, [scopedEntries]);

  const groupedRows = useMemo(() => {
    const groups = new Map<string, typeof scopedEntries>();
    for (const entry of scopedEntries) {
      const key = view === "pod"
        ? entry.pod_name
        : view === "brand"
          ? entry.brand_name
          : view === "process"
            ? `${entry.brand_name} / ${entry.process_name}`
            : view === "employee"
              ? entry.employee_name
              : entry.work_date;
      const current = groups.get(key) ?? [];
      current.push(entry);
      groups.set(key, current);
    }
    return [...groups.entries()];
  }, [scopedEntries, view]);

  const metrics = data?.metrics;
  const metricCards = [
    { label: user.role === "EMPLOYEE" ? "My roster" : "Total employees", value: metrics?.total_employees ?? 0, icon: "♙", color: "green", onClick: onOpenEmployees },
    { label: "Active brands", value: metrics?.active_brands ?? 0, icon: "◇", color: "lilac", onClick: onOpenBrands },
    { label: "Active processes", value: metrics?.active_processes ?? 0, icon: "▤", color: "amber", onClick: onOpenProcesses },
    { label: "Staffing coverage", value: `${metrics?.staffing_coverage_percent ?? 0}%`, icon: "%", color: "green", onClick: onOpenCoverage },
    { label: "Unresolved conflicts", value: metrics?.unresolved_conflicts ?? 0, icon: "⚑", color: "pink", onClick: onOpenConflicts },
    { label: "Employees on leave", value: metrics?.employees_on_leave ?? 0, icon: "◷", color: "lilac", onClick: onOpenLeaves },
    { label: "Upcoming weekly offs", value: metrics?.upcoming_weekly_offs ?? 0, icon: "◌", color: "amber", onClick: onOpenWeeklyOffs },
    { label: user.role === "EMPLOYEE" ? "Pending requests" : "Pending approvals", value: metrics?.pending_approvals ?? 0, icon: "✓", color: "pink", onClick: onOpenApprovals },
  ];

  const calendarDays = [
    ...Array.from({ length: monthBounds.firstWeekday }, () => ""),
    ...Array.from({ length: monthBounds.days }, (_, index) => (
      `${year}-${String(month).padStart(2, "0")}-${String(index + 1).padStart(2, "0")}`
    )),
  ];
  const workloadChart = (data?.workload_by_employee ?? []).slice(0, 10).map((item) => ({
    name: item.employee_name.split(" ")[0],
    shifts: item.shift_count,
  }));
  const coverageChart = (data?.coverage_by_process ?? []).slice(0, 10).map((item) => ({
    name: item.process_name,
    coverage: item.coverage_percent,
  }));

  return (
    <section className="dashboard-data-page">
      <div className="welcome-row dashboard-heading">
        <div>
          <div className="eyebrow">{mode === "overview" ? "LIVE OPERATIONS" : "ROSTER VIEWS"}</div>
          <h1>{mode === "overview" ? "Team dashboard" : viewLabels[view]}</h1>
          <p className="welcome-copy">
            {mode === "overview"
              ? "Live metrics and roster coverage from the published schedule."
              : "Explore the published roster using company, pod, brand, process, and employee views."}
          </p>
        </div>
        <div className="dashboard-date-controls">
          <label>
            Month
            <select value={month} onChange={(event) => setMonthValue(Number(event.target.value))}>
              {monthNames.map((name, index) => <option value={index + 1} key={name}>{name}</option>)}
            </select>
          </label>
          <label>
            Year
            <input type="number" min={2000} max={2100} value={year} onChange={(event) => setYearValue(Number(event.target.value))} />
          </label>
          {mode === "overview" && (
            <button className="primary-button" type="button" onClick={onOpenRosterViews}>Open roster views <span>→</span></button>
          )}
        </div>
      </div>

      {error && <div className="error-message" role="alert">{error}</div>}

      {mode === "views" && (
        <>
          <div className="dashboard-view-tabs" role="tablist" aria-label="Roster view">
            {availableViews.map((item) => (
              <button
                type="button"
                role="tab"
                aria-selected={view === item}
                className={`dashboard-view-tab${view === item ? " active" : ""}`}
                key={item}
                onClick={() => {
                  setView(item);
                  onViewChange?.(item);
                }}
              >
                {viewLabels[item]}
              </button>
            ))}
          </div>
          <div className="dashboard-filter-grid">
            <label>
              From
              <input type="date" min={monthBounds.start} max={monthBounds.end} value={dateFrom} onChange={(event) => setDateFrom(event.target.value)} />
            </label>
            <label>
              To
              <input type="date" min={monthBounds.start} max={monthBounds.end} value={dateTo} onChange={(event) => setDateTo(event.target.value)} />
            </label>
            {(isManager || view === "pod") && (
              <label>
                Pod
                <select value={podId} onChange={(event) => setPodId(event.target.value)}>
                  <option value="">All accessible pods</option>
                  {(data?.filters.pods ?? []).map((pod) => <option value={pod.id} key={pod.id}>{pod.name}</option>)}
                </select>
              </label>
            )}
            {(isManager || view === "brand" || view === "process") && (
              <label>
                Brand
                <select value={brandId} onChange={(event) => setBrandId(event.target.value)}>
                  <option value="">All accessible brands</option>
                  {(data?.filters.brands ?? []).map((brand) => <option value={brand.id} key={brand.id}>{brand.name}</option>)}
                </select>
              </label>
            )}
            {(isManager || view === "process") && (
              <label>
                Process
                <select value={processId} onChange={(event) => setProcessId(event.target.value)}>
                  <option value="">All accessible processes</option>
                  {(data?.filters.processes ?? [])
                    .filter((process) => !brandId || process.brand_id === brandId)
                    .map((process) => <option value={process.id} key={process.id}>{process.brand_name} / {process.name}</option>)}
                </select>
              </label>
            )}
            {(isManager || view === "employee") && (
              <label>
                Employee
                <select value={employeeId} onChange={(event) => setEmployeeId(event.target.value)}>
                  <option value="">All accessible employees</option>
                  {(data?.filters.employees ?? [])
                    .filter((employee) => !podId || employee.pod_id === podId)
                    .map((employee) => <option value={employee.id} key={employee.id}>{employee.full_name}</option>)}
                </select>
              </label>
            )}
            <label className="dashboard-search">
              Search
              <input type="search" value={searchText} onChange={(event) => setSearchText(event.target.value)} placeholder="Employee, brand, process, shift…" />
            </label>
            <label>
              Sort by
              <select value={sortBy} onChange={(event) => setSortBy(event.target.value)}>
                <option value="date">Date</option>
                <option value="employee">Employee</option>
                <option value="brand">Brand</option>
                <option value="process">Process</option>
                <option value="shift">Shift time</option>
              </select>
            </label>
            <label>
              Direction
              <select value={sortOrder} onChange={(event) => setSortOrder(event.target.value as "asc" | "desc")}>
                <option value="asc">Ascending</option>
                <option value="desc">Descending</option>
              </select>
            </label>
          </div>
          <ReportingPanel
            token={token}
            user={user}
            view={view}
            year={year}
            month={month}
            dateFrom={dateFrom}
            dateTo={dateTo}
            employeeId={employeeId}
            podId={podId}
            brandId={brandId}
            processId={processId}
          />
        </>
      )}

      <section className="dashboard-metric-grid" aria-label="Roster metrics">
        {metricCards.map((card) => (
          <button
            className="dashboard-metric-card dashboard-metric-action"
            type="button"
            key={card.label}
            onClick={card.onClick}
            aria-label={`${card.label}, ${isLoading ? "loading" : card.value}`}
          >
            <span className="metric-heading"><span>{card.label}</span><span className={`metric-icon ${card.color}`}>{card.icon}</span></span>
            <strong>{isLoading ? "—" : card.value}</strong>
          </button>
        ))}
      </section>

      <section className="dashboard-charts-grid">
        <article className="panel dashboard-chart-panel">
          <div className="panel-heading">
            <div><h2>Workload by employee</h2><p>Scheduled shifts in the selected range</p></div>
          </div>
          {workloadChart.length ? (
            <ResponsiveContainer width="100%" height={230}>
              <BarChart data={workloadChart} margin={{ top: 10, right: 12, left: -18, bottom: 4 }}>
                <CartesianGrid stroke="#edf0ed" vertical={false} />
                <XAxis dataKey="name" tick={{ fontSize: 9 }} />
                <YAxis allowDecimals={false} tick={{ fontSize: 9 }} />
                <Tooltip />
                <Bar dataKey="shifts" name="Shifts" fill="#65a978" radius={[4, 4, 0, 0]} />
              </BarChart>
            </ResponsiveContainer>
          ) : <div className="dashboard-chart-empty">{isLoading ? "Loading…" : "No published shifts in this range."}</div>}
        </article>
        <article className="panel dashboard-chart-panel">
          <div className="panel-heading">
            <div><h2>Coverage by process</h2><p>Share of required shifts meeting minimum staffing</p></div>
          </div>
          {coverageChart.length ? (
            <ResponsiveContainer width="100%" height={230}>
              <BarChart data={coverageChart} margin={{ top: 10, right: 12, left: -18, bottom: 4 }}>
                <CartesianGrid stroke="#edf0ed" vertical={false} />
                <XAxis dataKey="name" tick={{ fontSize: 9 }} interval={0} angle={-15} textAnchor="end" height={48} />
                <YAxis domain={[0, 100]} tick={{ fontSize: 9 }} />
                <Tooltip formatter={(value) => [`${value}%`, "Coverage"]} />
                <Bar dataKey="coverage" name="Coverage %" fill="#8d81c3" radius={[4, 4, 0, 0]} />
              </BarChart>
            </ResponsiveContainer>
          ) : <div className="dashboard-chart-empty">{isLoading ? "Loading…" : "No coverage requirements are available for this range."}</div>}
        </article>
      </section>

      {mode === "views" && (
        <section className="panel dashboard-roster-panel">
          <div className="dashboard-section-heading">
            <div><h2>{viewLabels[view]} roster</h2><p>{scopedEntries.length} scheduled shifts from the published roster</p></div>
            <div className="dashboard-layout-switch">
              <button type="button" className={layout === "calendar" ? "selected" : ""} onClick={() => setLayout("calendar")}>Calendar</button>
              <button type="button" className={layout === "table" ? "selected" : ""} onClick={() => setLayout("table")}>Table</button>
            </div>
          </div>
          {!isLoading && !data?.entries.length ? (
            <div className="dashboard-chart-empty">No published roster entries match these filters.</div>
          ) : layout === "calendar" ? (
            <div className="dashboard-calendar-wrap">
              <div className="dashboard-calendar">
                {weekDays.map((day) => <div className="dashboard-calendar-weekday" key={day}>{day}</div>)}
                {calendarDays.map((day, index) => (
                  <div className={`dashboard-calendar-day${day ? "" : " empty"}`} key={day || `blank-${index}`}>
                    {day && (
                      <>
                        <strong>{Number(day.slice(-2))}</strong>
                        <div className="dashboard-calendar-events">
                          {(dayGroups.get(day) ?? []).slice(0, 4).map((entry) => (
                            <div className="dashboard-calendar-event" key={entry.id} title={`${entry.employee_name} · ${entry.brand_name} / ${entry.process_name} · ${entry.shift_code}`}>
                              <b>{entry.start_time.slice(0, 5)}</b> {entry.employee_name}
                            </div>
                          ))}
                          {(dayGroups.get(day)?.length ?? 0) > 4 && (
                            <span className="dashboard-more-events">+{(dayGroups.get(day)?.length ?? 0) - 4} more</span>
                          )}
                        </div>
                      </>
                    )}
                  </div>
                ))}
              </div>
            </div>
          ) : (
            <div className="dashboard-table-wrap">
              {groupedRows.length ? groupedRows.map(([group, groupEntries]) => (
                <section className="dashboard-table-group" key={group}>
                  <h3>{view === "company" ? new Intl.DateTimeFormat("en", { weekday: "long", month: "short", day: "numeric" }).format(new Date(`${group}T00:00:00`)) : group}</h3>
                  <table className="dashboard-roster-table">
                    <thead>
                      <tr>
                        <th><button onClick={() => setSortBy("date")}>Date</button></th>
                        <th><button onClick={() => setSortBy("employee")}>Employee</button></th>
                        <th>Pod</th>
                        <th><button onClick={() => setSortBy("brand")}>Brand</button></th>
                        <th><button onClick={() => setSortBy("process")}>Process</button></th>
                        <th>Shift</th>
                      </tr>
                    </thead>
                    <tbody>
                      {groupEntries.map((entry) => (
                        <tr key={entry.id}>
                          <td>{entry.work_date}</td>
                          <td>{entry.employee_name}</td>
                          <td>{entry.pod_name}</td>
                          <td>{entry.brand_name}</td>
                          <td>{entry.process_name}</td>
                          <td>{entry.shift_code} · {entry.start_time.slice(0, 5)}–{entry.end_time.slice(0, 5)}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </section>
              )) : <div className="dashboard-chart-empty">No rows match the selected filters.</div>}
            </div>
          )}
        </section>
      )}

      <section className="panel dashboard-conflict-panel">
        <div className="dashboard-section-heading">
          <div><h2>Unresolved roster conflicts</h2><p>Persisted conflict scan results for the selected range</p></div>
          {isManager && <button className="text-button" type="button" onClick={onOpenConflicts}>Open conflict manager →</button>}
        </div>
        {(data?.conflicts ?? []).length ? (
          <div className="dashboard-conflict-list">
            {(data?.conflicts ?? []).slice(0, mode === "overview" ? 5 : 20).map((conflict) => (
              <article className="dashboard-conflict-row" key={conflict.id}>
                <span className={`conflict-severity severity-${conflict.severity.toLowerCase()}`}>{conflict.severity}</span>
                <strong>{conflict.work_date}</strong>
                <span>{conflict.brand_name ?? "Brand"} / {conflict.process_name ?? "Process"}</span>
                <span>{conflict.conflict_type.replaceAll("_", " ")}</span>
                <p>{conflict.explanation}</p>
              </article>
            ))}
          </div>
        ) : <div className="dashboard-chart-empty">{isLoading ? "Loading…" : "No unresolved conflicts are recorded for this range."}</div>}
      </section>

      {mode === "overview" && (
        <div className="dashboard-overview-footer">
          <span>{data?.entries.length ?? 0} published shifts · {monthNames[month - 1]} {year}</span>
          <button className="text-button" type="button" onClick={onOpenRosterViews}>Explore roster views →</button>
        </div>
      )}
    </section>
  );
}

export default DashboardViews;
