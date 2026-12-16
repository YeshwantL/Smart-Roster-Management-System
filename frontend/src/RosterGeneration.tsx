import { useCallback, useEffect, useMemo, useState } from "react";
import {
  apiRequest,
  type CurrentUser,
  type EmployeeChoice,
  type EmployeeWeeklyOff,
  type Holiday,
  type LeaveRequest,
  type ProcessChoice,
  type RosterCoverage,
  type RosterDetail,
  type RosterSummary,
} from "./api";

const monthNames = [
  "January", "February", "March", "April", "May", "June",
  "July", "August", "September", "October", "November", "December",
];
const weekdayNames = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"];

function RosterGeneration({ token, user }: { token: string; user: CurrentUser }) {
  const today = new Date();
  const [month, setMonth] = useState(today.getMonth() + 1);
  const [year, setYear] = useState(today.getFullYear());
  const [versions, setVersions] = useState<RosterSummary[]>([]);
  const [selectedRosterId, setSelectedRosterId] = useState("");
  const [roster, setRoster] = useState<RosterDetail | null>(null);
  const [coverage, setCoverage] = useState<RosterCoverage | null>(null);
  const [employees, setEmployees] = useState<EmployeeChoice[]>([]);
  const [processes, setProcesses] = useState<ProcessChoice[]>([]);
  const [holidays, setHolidays] = useState<Holiday[]>([]);
  const [selectedEmployeeId, setSelectedEmployeeId] = useState(user.id);
  const [selectedProcessId, setSelectedProcessId] = useState("");
  const [weeklyOffs, setWeeklyOffs] = useState<EmployeeWeeklyOff[]>([]);
  const [approvedLeaves, setApprovedLeaves] = useState<LeaveRequest[]>([]);
  const [isGenerating, setIsGenerating] = useState(false);
  const [isLoading, setIsLoading] = useState(true);
  const [error, setError] = useState("");

  const loadReferenceData = useCallback(async () => {
    setError("");
    try {
      const [versionRows, employeeRows, processRows, holidayRows] = await Promise.all([
        apiRequest<RosterSummary[]>(token, "/api/rosters"),
        apiRequest<EmployeeChoice[]>(token, "/api/schedules/employees"),
        apiRequest<ProcessChoice[]>(token, "/api/scheduling/processes"),
        apiRequest<Holiday[]>(token, "/api/scheduling/holidays"),
      ]);
      const fetchedVersions = versionRows ?? [];
      setVersions(fetchedVersions);
      setEmployees(employeeRows ?? []);
      setProcesses(processRows ?? []);
      setHolidays(holidayRows ?? []);
      setSelectedProcessId((current) => current || processRows?.[0]?.id || "");
      setSelectedEmployeeId((current) => (
        current === user.id
        && !employeeRows?.some((employee) => employee.id === user.id)
        && employeeRows?.length
          ? employeeRows[0].id
          : current
      ));
      const matchingVersion = fetchedVersions.find(
        (version) => version.month === month && version.year === year && version.is_published,
      );
      setSelectedRosterId((current) => {
        const selectedVersion = fetchedVersions.find((version) => version.id === current);
        return selectedVersion?.month === month && selectedVersion.year === year
          ? current
          : matchingVersion?.id ?? "";
      });
    } catch (requestError) {
      setError(requestError instanceof Error ? requestError.message : "Unable to load roster data");
    } finally {
      setIsLoading(false);
    }
  }, [month, token, user.id]);

  const loadSelectedRoster = useCallback(async () => {
    if (!selectedRosterId) {
      setRoster(null);
      setCoverage(null);
      return;
    }
    try {
      const [detail, coverageData] = await Promise.all([
        apiRequest<RosterDetail>(token, `/api/rosters/${selectedRosterId}`),
        apiRequest<RosterCoverage>(token, `/api/rosters/${selectedRosterId}/coverage`),
      ]);
      setRoster(detail ?? null);
      setCoverage(coverageData ?? null);
    } catch (requestError) {
      setError(requestError instanceof Error ? requestError.message : "Unable to load this roster");
    }
  }, [selectedRosterId, token]);

  const loadEmployeeStatusData = useCallback(async () => {
    if (!selectedEmployeeId) return;
    try {
      const [offRows, leaveRows] = await Promise.all([
        apiRequest<EmployeeWeeklyOff[]>(token, `/api/schedules/weekly-offs/${selectedEmployeeId}`),
        apiRequest<LeaveRequest[]>(
          token,
          `/api/leaves?employee_id=${selectedEmployeeId}&status=APPROVED`,
        ),
      ]);
      setWeeklyOffs(offRows ?? []);
      setApprovedLeaves(leaveRows ?? []);
    } catch (requestError) {
      setError(requestError instanceof Error ? requestError.message : "Unable to load employee status");
    }
  }, [selectedEmployeeId, token]);

  useEffect(() => {
    void loadReferenceData();
  }, [loadReferenceData]);

  useEffect(() => {
    void loadSelectedRoster();
  }, [loadSelectedRoster]);

  useEffect(() => {
    void loadEmployeeStatusData();
  }, [loadEmployeeStatusData]);

  const generate = async () => {
    setIsGenerating(true);
    setError("");
    setSelectedRosterId("");
    setRoster(null);
    setCoverage(null);
    try {
      const generated = await apiRequest<RosterSummary>(token, "/api/rosters/generate", {
        method: "POST",
        body: { month, year },
      });
      if (!generated) throw new Error("The API did not return a roster generation result.");
      await loadReferenceData();
      setSelectedRosterId(generated.id);
    } catch (requestError) {
      setError(requestError instanceof Error ? requestError.message : "Roster generation failed");
    } finally {
      setIsGenerating(false);
    }
  };

  const days = useMemo(() => {
    const count = new Date(year, month, 0).getDate();
    const firstWeekday = new Date(year, month - 1, 1).getDay();
    return [
      ...Array.from({ length: firstWeekday }, () => null),
      ...Array.from({ length: count }, (_, index) => index + 1),
    ];
  }, [month, year]);

  const selectedEmployee = employees.find((employee) => employee.id === selectedEmployeeId);
  const selectedProcess = processes.find((process) => process.id === selectedProcessId);
  const selectedVersionChoices = versions.filter(
    (version) => version.month === month && version.year === year,
  );
  const holidayByDate = new Map(holidays.map((holiday) => [holiday.date, holiday]));
  const entriesByDate = new Map<string, RosterDetail["entries"]>();
  for (const entry of roster?.entries ?? []) {
    if (entry.employee_id !== selectedEmployeeId) continue;
    const dateEntries = entriesByDate.get(entry.work_date) ?? [];
    dateEntries.push(entry);
    entriesByDate.set(entry.work_date, dateEntries);
  }
  const requirementsByDate = new Map<string, NonNullable<RosterCoverage>["requirements"]>();
  for (const requirement of coverage?.requirements ?? []) {
    if (requirement.process_id !== selectedProcessId) continue;
    const dateRequirements = requirementsByDate.get(requirement.date) ?? [];
    dateRequirements.push(requirement);
    requirementsByDate.set(requirement.date, dateRequirements);
  }

  return (
    <section className="roster-generation-page">
      <div className="management-heading">
        <div>
          <div className="eyebrow">DETERMINISTIC CP-SAT SCHEDULER</div>
          <h1>Monthly roster</h1>
          <p>Generate and review a constraint-validated roster. Failed schedules are never published.</p>
        </div>
        <button className="primary-button roster-generate-button" type="button" onClick={() => void generate()} disabled={isGenerating}>
          {isGenerating ? "Solving…" : "Generate roster"}
        </button>
      </div>

      <div className="roster-controls management-card">
        <label>Month
          <select value={month} onChange={(event) => setMonth(Number(event.target.value))}>
            {monthNames.map((name, index) => <option value={index + 1} key={name}>{name}</option>)}
          </select>
        </label>
        <label>Year
          <select value={year} onChange={(event) => setYear(Number(event.target.value))}>
            {Array.from({ length: 7 }, (_, index) => today.getFullYear() - 2 + index).map((yearOption) => (
              <option value={yearOption} key={yearOption}>{yearOption}</option>
            ))}
          </select>
        </label>
        <label>Roster version
          <select value={selectedRosterId} onChange={(event) => setSelectedRosterId(event.target.value)}>
            <option value="">No published version</option>
            {selectedVersionChoices.map((version) => (
              <option value={version.id} key={version.id}>
                v{version.version_number} · {version.solver_status} · {version.is_published ? "Published" : "Not published"}
              </option>
            ))}
          </select>
        </label>
        <label>Employee view
          <select value={selectedEmployeeId} onChange={(event) => setSelectedEmployeeId(event.target.value)}>
            {employees.map((employee) => (
              <option value={employee.id} key={employee.id}>{employee.full_name}</option>
            ))}
          </select>
        </label>
        <label>Process coverage
          <select value={selectedProcessId} onChange={(event) => setSelectedProcessId(event.target.value)}>
            {processes.map((process) => (
              <option value={process.id} key={process.id}>
                {process.brand_name} · {process.process_name}
              </option>
            ))}
          </select>
        </label>
      </div>

      {error && <div className="management-message error-message" role="alert">{error}</div>}
      {isLoading ? (
        <div className="management-empty">Loading roster data…</div>
      ) : (
        <>
          {roster && coverage && (
            <section className="roster-result" aria-live="polite">
              <div className={`roster-status-card ${roster.is_published ? "valid" : "invalid"}`}>
                <div>
                  <span className="eyebrow">SOLVER RESULT</span>
                  <h2>{roster.solver_status}</h2>
                  <p>
                    {roster.is_published
                      ? `Version ${roster.version_number} is published.`
                      : "No roster was published. Review the coverage conflicts below."}
                    {" "}Solved in {roster.solver_wall_time_seconds.toFixed(2)} seconds.
                  </p>
                </div>
                <span className={`status-pill ${roster.is_published ? "approved" : "rejected"}`}>
                  {roster.is_published ? "Published" : "Not published"}
                </span>
              </div>
              <div className="roster-metrics">
                <article className="metric-card"><span>Coverage requirements met</span><strong>{coverage.met_requirements} / {coverage.total_requirements}</strong></article>
                <article className="metric-card"><span>Required staff slots</span><strong>{coverage.total_required_staff}</strong></article>
                <article className="metric-card"><span>Scheduled work entries</span><strong>{roster.entry_count}</strong></article>
                <article className="metric-card"><span>Coverage gaps</span><strong>{coverage.requirements.filter((item) => !item.covered).length}</strong></article>
              </div>
            </section>
          )}

          {roster && roster.diagnostics.length > 0 && (
            <section className="management-card roster-conflicts">
              <div className="management-toolbar">
                <div><h2>Conflicts & shortages</h2><p>Unmet coverage found by the CP-SAT relaxed diagnostic solve.</p></div>
                <span className="status-pill rejected">{roster.diagnostics.length} issue(s)</span>
              </div>
              <div className="management-list">
                {roster.diagnostics.map((item, index) => (
                  <article className="management-list-row conflict-row" key={`${String(item.date ?? "model")}-${index}`}>
                    <div>
                      <strong>{[item.date, item.brand_name, item.process_name, item.shift_code].filter(Boolean).join(" · ") || "Model validation"}</strong>
                      <span>{String(item.reason ?? "No additional diagnostic details.")}</span>
                      {typeof item.required_staff === "number" && (
                        <span>Required {item.required_staff}; eligible {String(item.eligible_employee_count ?? 0)}; shortage {String(item.shortage ?? 0)}.</span>
                      )}
                    </div>
                  </article>
                ))}
              </div>
            </section>
          )}

          {roster?.is_published && (
            <>
              <section className="management-card">
                <div className="management-toolbar">
                  <div>
                    <h2>{selectedEmployee?.full_name ?? "Employee"} · {monthNames[month - 1]} {year}</h2>
                    <p>Daily status and assigned shifts for this roster version.</p>
                  </div>
                  <div className="roster-legend">
                    <span><i className="roster-dot working" /> Working</span>
                    <span><i className="roster-dot off" /> Off</span>
                    <span><i className="roster-dot leave" /> Leave</span>
                  </div>
                </div>
                <div className="roster-calendar">
                  {weekdayNames.map((day) => <div className="roster-weekday" key={day}>{day}</div>)}
                  {days.map((day, index) => {
                    if (day === null) return <div className="roster-day empty-day" key={`empty-${index}`} />;
                    const dateKey = `${year}-${String(month).padStart(2, "0")}-${String(day).padStart(2, "0")}`;
                    const entries = entriesByDate.get(dateKey) ?? [];
                    const holiday = holidayByDate.get(dateKey);
                    const approvedLeave = approvedLeaves.find(
                      (leave) => leave.start_date <= dateKey && leave.end_date >= dateKey,
                    );
                    const dayOfWeek = (new Date(year, month - 1, day).getDay() + 6) % 7;
                    const isWeeklyOff = weeklyOffs.some(
                      (off) => off.is_active
                        && off.day_of_week === dayOfWeek
                        && off.effective_from <= dateKey
                        && (!off.effective_to || off.effective_to >= dateKey),
                    );
                    const status = approvedLeave
                      ? "LEAVE"
                      : entries.length
                        ? "WORKING"
                        : isWeeklyOff
                          ? "WEEKLY OFF"
                          : "OFF";
                    const dayRequirements = requirementsByDate.get(dateKey) ?? [];
                    return (
                      <article className={`roster-day ${status === "WORKING" ? "day-working" : status === "LEAVE" ? "day-leave" : "day-off"}`} key={dateKey}>
                        <div className="roster-day-heading">
                          <strong>{day}</strong>
                          {holiday && <span className="holiday-marker" title={holiday.name}>Holiday</span>}
                        </div>
                        <span className="day-status">{status}</span>
                        {entries.map((entry) => (
                          <span className="roster-shift-chip" key={entry.id}>
                            {entry.start_time.slice(0, 5)} · {entry.brand_name} / {entry.process_name}
                          </span>
                        ))}
                        {approvedLeave && <span className="roster-shift-chip leave-chip">{approvedLeave.leave_type.replaceAll("_", " ")} leave</span>}
                        {dayRequirements.length > 0 && (
                          <span className="day-coverage">
                            {dayRequirements.every((item) => item.covered)
                              ? `${dayRequirements.reduce((sum, item) => sum + item.assigned_staff, 0)} scheduled · covered`
                              : `${dayRequirements.reduce((sum, item) => sum + item.shortage, 0)} coverage gap(s)`}
                          </span>
                        )}
                      </article>
                    );
                  })}
                </div>
              </section>
              <section className="management-card roster-coverage-table">
                <div className="management-toolbar">
                  <div>
                    <h2>Process coverage · {selectedProcess ? `${selectedProcess.brand_name} / ${selectedProcess.process_name}` : "Select a process"}</h2>
                    <p>Required staffing versus assignments for each operating shift.</p>
                  </div>
                </div>
                {(coverage?.requirements ?? [])
                  .filter((requirement) => requirement.process_id === selectedProcessId)
                  .map((requirement) => (
                    <article className="management-list-row" key={requirement.operating_rule_id + requirement.date}>
                      <div><strong>{requirement.date} · {requirement.shift_code} · {requirement.start_time.slice(0, 5)}–{requirement.end_time.slice(0, 5)}</strong>
                        <span>Minimum {requirement.minimum_staff} · scheduled {requirement.assigned_staff} · eligible {requirement.eligible_employee_count}</span>
                      </div>
                      <span className={`status-pill ${requirement.covered ? "approved" : "rejected"}`}>{requirement.covered ? "Covered" : `Short ${requirement.shortage}`}</span>
                    </article>
                  ))}
              </section>
            </>
          )}
          {!roster && !isLoading && <div className="management-empty">Select a month and year, then generate a roster to see the solver result.</div>}
        </>
      )}
    </section>
  );
}

export default RosterGeneration;
