import { useCallback, useEffect, useMemo, useState } from "react";
import {
  apiRequest,
  type CurrentUser,
  type EmployeeChoice,
  type EmployeeWeeklyOff,
  type Holiday,
  type LeaveRequest,
  type ProcessChoice,
  type RosterChangeImpact,
  type RosterCoverage,
  type RosterDetail,
  type RosterEditAudit,
  type RosterEntry,
  type RosterGenerationResponse,
  type RosterApprovalRecord,
  type RosterSummary,
} from "./api";

const monthNames = [
  "January", "February", "March", "April", "May", "June",
  "July", "August", "September", "October", "November", "December",
];
const weekdayNames = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"];
const fairnessMetricLabels: Record<string, string> = {
  weekly_off_fairness: "Weekly offs",
  working_days_balance: "Working days",
  workload_balance: "Workload",
  weekend_balance: "Weekends",
  holiday_balance: "Holidays",
  shift_balance: "Shift distribution",
  preference_adherence: "Preferences",
  coverage: "Coverage",
};

function RosterGeneration({ token, user }: { token: string; user: CurrentUser }) {
  const today = new Date();
  const [month, setMonth] = useState(today.getMonth() + 1);
  const [year, setYear] = useState(today.getFullYear());
  const [versions, setVersions] = useState<RosterSummary[]>([]);
  const [selectedRosterId, setSelectedRosterId] = useState("");
  const [roster, setRoster] = useState<RosterDetail | null>(null);
  const [coverage, setCoverage] = useState<RosterCoverage | null>(null);
  const [alternatives, setAlternatives] = useState<RosterSummary[]>([]);
  const [changeImpacts, setChangeImpacts] = useState<RosterChangeImpact[]>([]);
  const [history, setHistory] = useState<RosterEditAudit[]>([]);
  const [rosterApprovals, setRosterApprovals] = useState<RosterApprovalRecord[]>([]);
  const [employees, setEmployees] = useState<EmployeeChoice[]>([]);
  const [processes, setProcesses] = useState<ProcessChoice[]>([]);
  const [holidays, setHolidays] = useState<Holiday[]>([]);
  const [selectedEmployeeId, setSelectedEmployeeId] = useState(user.id);
  const [selectedProcessId, setSelectedProcessId] = useState("");
  const [weeklyOffs, setWeeklyOffs] = useState<EmployeeWeeklyOff[]>([]);
  const [approvedLeaves, setApprovedLeaves] = useState<LeaveRequest[]>([]);
  const [isGenerating, setIsGenerating] = useState(false);
  const [selectingAlternativeId, setSelectingAlternativeId] = useState("");
  const [isEditing, setIsEditing] = useState(false);
  const [regeneratingImpactId, setRegeneratingImpactId] = useState("");
  const [replacementByEntry, setReplacementByEntry] = useState<Record<string, string>>({});
  const [assignmentEmployeeId, setAssignmentEmployeeId] = useState("");
  const [assignmentRequirement, setAssignmentRequirement] = useState("");
  const [comparison, setComparison] = useState<{
    action: string;
    before: RosterEntry | null;
    after: RosterEntry | null;
  } | null>(null);
  const [isLoading, setIsLoading] = useState(true);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const isManager = user.role === "ADMIN" || user.role === "OPERATIONS_MANAGER";

  const loadReferenceData = useCallback(async () => {
    setError("");
    try {
      const [versionRows, employeeRows, processRows, holidayRows, impactRows] = await Promise.all([
        apiRequest<RosterSummary[]>(token, "/api/rosters"),
        apiRequest<EmployeeChoice[]>(token, "/api/schedules/employees"),
        apiRequest<ProcessChoice[]>(token, "/api/scheduling/processes"),
        apiRequest<Holiday[]>(token, "/api/scheduling/holidays"),
        apiRequest<RosterChangeImpact[]>(token, "/api/rosters/impacts"),
      ]);
      const fetchedVersions = versionRows ?? [];
      setVersions(fetchedVersions);
      setEmployees(employeeRows ?? []);
      setProcesses(processRows ?? []);
      setHolidays(holidayRows ?? []);
      setChangeImpacts(impactRows ?? []);
      setAssignmentEmployeeId((current) => current || employeeRows?.[0]?.id || "");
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
      setHistory([]);
      setRosterApprovals([]);
      return;
    }
    try {
      const [detail, coverageData, historyRows, approvalRows] = await Promise.all([
        apiRequest<RosterDetail>(token, `/api/rosters/${selectedRosterId}`),
        apiRequest<RosterCoverage>(token, `/api/rosters/${selectedRosterId}/coverage`),
        apiRequest<RosterEditAudit[]>(token, `/api/rosters/${selectedRosterId}/history`),
        apiRequest<RosterApprovalRecord[]>(
          token,
          `/api/rosters/${selectedRosterId}/approvals`,
        ),
      ]);
      setRoster(detail ?? null);
      setCoverage(coverageData ?? null);
      setHistory(historyRows ?? []);
      setRosterApprovals(approvalRows ?? []);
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
    setAlternatives([]);
    setSelectedRosterId("");
    setRoster(null);
    setCoverage(null);
    try {
      const generated = await apiRequest<RosterGenerationResponse>(
        token,
        "/api/rosters/generate-alternatives",
        {
        method: "POST",
        body: { month, year },
        },
      );
      if (!generated) throw new Error("The API did not return a roster generation result.");
      setAlternatives(generated.alternatives);
      await loadReferenceData();
      setSelectedRosterId(generated.selected_alternative_id ?? generated.id);
    } catch (requestError) {
      setError(requestError instanceof Error ? requestError.message : "Roster generation failed");
    } finally {
      setIsGenerating(false);
    }
  };

  const selectAlternative = async (rosterId: string) => {
    setSelectingAlternativeId(rosterId);
    setError("");
    try {
      const selected = await apiRequest<RosterSummary>(
        token,
        `/api/rosters/${rosterId}/select`,
        { method: "POST" },
      );
      if (!selected) throw new Error("The API did not return the selected roster.");
      setAlternatives((current) =>
        current.map((alternative) => ({
          ...alternative,
          requires_review: alternative.id === rosterId,
        })),
      );
      setSelectedRosterId(rosterId);
      await loadReferenceData();
      setNotice(`Version ${selected.version_number} was submitted for Pod Lead review.`);
    } catch (requestError) {
      setError(requestError instanceof Error ? requestError.message : "Unable to select this roster");
    } finally {
      setSelectingAlternativeId("");
    }
  };

  const submitEdit = async (
    payload: {
      action: "ASSIGN" | "REPLACE" | "REMOVE";
      entry_id?: string;
      employee_id?: string;
      work_date?: string;
      operating_rule_id?: string;
    },
    before: RosterEntry | null,
    expectedEmployeeId?: string,
    expectedRuleId?: string,
    expectedDate?: string,
  ) => {
    if (!roster || !isManager) return;
    setIsEditing(true);
    setError("");
    setNotice("");
    try {
      const updated = await apiRequest<RosterDetail>(
        token,
        `/api/rosters/${roster.id}/edits`,
        { method: "POST", body: payload },
      );
      if (!updated) throw new Error("The API did not return the edited roster.");
      const after = expectedRuleId && expectedDate
        ? updated.entries.find((entry) => (
          entry.operating_rule_id === expectedRuleId
          && entry.work_date === expectedDate
          && (!expectedEmployeeId || entry.employee_id === expectedEmployeeId)
        )) ?? null
        : null;
      setComparison({ action: payload.action, before, after });
      setRoster(updated);
      setSelectedRosterId(updated.id);
      const updatedCoverage = await apiRequest<RosterCoverage>(
        token,
        `/api/rosters/${updated.id}/coverage`,
      );
      setCoverage(updatedCoverage ?? null);
      await loadReferenceData();
      setSelectedRosterId(updated.id);
      setNotice(`Saved version ${updated.version_number} and submitted it for Pod Lead review.`);
    } catch (requestError) {
      setError(requestError instanceof Error ? requestError.message : "Unable to apply roster edit");
    } finally {
      setIsEditing(false);
    }
  };

  const publishDraft = async () => {
    if (!roster || !isManager) return;
    setSelectingAlternativeId(roster.id);
    setError("");
    setNotice("");
    try {
      const published = await apiRequest<RosterSummary>(
        token,
        `/api/rosters/${roster.id}/select`,
        { method: "POST" },
      );
      if (!published) throw new Error("The API did not return the published version.");
      setRoster((current) => current ? { ...current, ...published } : current);
      await loadReferenceData();
      const historyRows = await apiRequest<RosterEditAudit[]>(
        token,
        `/api/rosters/${published.id}/history`,
      );
      setHistory(historyRows ?? []);
      setSelectedRosterId(published.id);
      setNotice(
        published.is_published
          ? `Version ${published.version_number} was reviewed and published.`
          : `Version ${published.version_number} was submitted for Pod Lead review.`,
      );
    } catch (requestError) {
      setError(requestError instanceof Error ? requestError.message : "Unable to publish roster");
    } finally {
      setSelectingAlternativeId("");
    }
  };

  const regenerateImpact = async (impact: RosterChangeImpact) => {
    setRegeneratingImpactId(impact.id);
    setError("");
    setNotice("");
    try {
      const generated = await apiRequest<RosterSummary>(
        token,
        `/api/rosters/${impact.roster_version_id}/regenerate`,
        { method: "POST", body: { impact_id: impact.id } },
      );
      if (!generated) throw new Error("The API did not return a regeneration result.");
      setComparison(null);
      setMonth(generated.month);
      setYear(generated.year);
      await loadReferenceData();
      setSelectedRosterId(generated.id);
      setNotice(
        generated.solver_status === "OPTIMAL" || generated.solver_status === "FEASIBLE"
          ? `Version ${generated.version_number} is ready for review; the published roster was not changed.`
          : `Regeneration returned ${generated.solver_status}. The published roster remains unchanged.`,
      );
    } catch (requestError) {
      setError(requestError instanceof Error ? requestError.message : "Unable to regenerate roster");
    } finally {
      setRegeneratingImpactId("");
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
  const allPodApprovalsComplete = rosterApprovals.every(
    (approval) => approval.status === "APPROVED",
  );
  const changesWereRequested = rosterApprovals.some(
    (approval) => approval.status === "CHANGES_REQUESTED",
  );
  const currentAlternativeGroup = roster?.generation_group_id;
  const storedAlternatives = currentAlternativeGroup
    ? versions.filter(
      (version) => version.generation_group_id === currentAlternativeGroup
        && version.solver_status !== "INFEASIBLE"
        && version.solver_status !== "UNKNOWN"
        && version.solver_status !== "MODEL_INVALID",
    )
    : [];
  const comparisonAlternatives = alternatives[0]?.generation_group_id === currentAlternativeGroup
    ? alternatives
    : storedAlternatives;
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
  const assignmentOptions = coverage?.requirements ?? [];
  const describeEntry = (entry: RosterEntry | null) => entry
    ? `${entry.work_date} · ${entry.employee_name} · ${entry.brand_name} / ${entry.process_name} · ${entry.shift_code}`
    : "No assignment";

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
          <select value={selectedRosterId} onChange={(event) => {
            setComparison(null);
            setAssignmentRequirement("");
            setReplacementByEntry({});
            setSelectedRosterId(event.target.value);
          }}>
            <option value="">No roster version</option>
            {selectedVersionChoices.map((version) => (
              <option value={version.id} key={version.id}>
                v{version.version_number} · {version.solver_status} · {version.is_published ? "Published" : version.requires_review ? "Review required" : "Not published"}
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
      {notice && <div className="management-message success-message" role="status">{notice}</div>}
      {isManager && changeImpacts.length > 0 && (
        <section className="management-card roster-impact-panel">
          <div className="management-toolbar">
            <div>
              <h2>Changes affecting published rosters</h2>
              <p>These schedules are unchanged. Generate a draft to revalidate them against current rules.</p>
            </div>
            <span className="status-pill pending">{changeImpacts.length} action required</span>
          </div>
          {changeImpacts.map((impact) => (
            <article className="roster-impact-item" key={impact.id}>
              <div>
                <strong>{impact.change_type.replaceAll("_", " ")} · {impact.start_date}–{impact.end_date} · {impact.status}</strong>
                <p>
                  {impact.affected_entries.map((entry) => [
                    entry.work_date,
                    entry.employee_name,
                    entry.brand_name,
                    entry.process_name,
                    entry.shift_code,
                  ].filter(Boolean).join(" · ")).join(" / ")}
                </p>
              </div>
              <button
                className="primary-button"
                type="button"
                disabled={Boolean(regeneratingImpactId)}
                onClick={() => void regenerateImpact(impact)}
              >
                {regeneratingImpactId === impact.id ? "Regenerating…" : "Generate review draft"}
              </button>
            </article>
          ))}
        </section>
      )}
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
                      : roster.requires_review
                        ? allPodApprovalsComplete
                          ? `Version ${roster.version_number} has all pod approvals and is awaiting final manager publication.`
                          : changesWereRequested
                            ? `A Pod Lead requested changes to version ${roster.version_number}. Create a revised draft for another review.`
                            : `Version ${roster.version_number} is awaiting Pod Lead review.`
                        : roster.generation_group_id
                          ? "A valid alternative is ready. Send an option to the Pod Leads for review."
                          : "No roster was published. Review the coverage conflicts below."}
                    {" "}Solved in {roster.solver_wall_time_seconds.toFixed(2)} seconds.
                  </p>
                </div>
                {isManager && roster.requires_review && (
                  <button
                    className="primary-button review-roster-button"
                    type="button"
                    disabled={Boolean(selectingAlternativeId) || !allPodApprovalsComplete}
                    onClick={() => void publishDraft()}
                  >
                    {selectingAlternativeId === roster.id
                      ? "Publishing…"
                      : allPodApprovalsComplete
                        ? "Review & publish roster"
                        : "Awaiting Pod Lead approvals"}
                  </button>
                )}
                {roster.requires_review && (
                  <span className="roster-pod-approval-status">
                    {rosterApprovals.length === 0
                      ? "No pod schedules require review"
                      : rosterApprovals.map((approval) => (
                        `${approval.pod_name}: ${approval.status.replaceAll("_", " ")}`
                      )).join(" · ")}
                  </span>
                )}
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

          {comparisonAlternatives.length > 0 && (
            <section className="management-card roster-alternatives">
              <div className="management-toolbar">
                <div>
                  <h2>Alternative roster comparison</h2>
                  <p>Only solver-validated schedules are listed. Submit one for Pod Lead review.</p>
                </div>
                <span className="status-pill approved">
                  {comparisonAlternatives.length} valid option(s)
                </span>
              </div>
              {comparisonAlternatives.length < 3 && (
                <p className="alternative-note">
                  The solver found {comparisonAlternatives.length} distinct valid option(s); no invalid roster is included.
                </p>
              )}
              <div className="alternative-grid">
                {comparisonAlternatives.map((alternative, index) => {
                  const breakdown = alternative.fairness_summary?.score_breakdown ?? {};
                  const weights = alternative.fairness_summary?.score_weights ?? {};
                  const submittedForReview = alternative.requires_review;
                  const selectedOption = alternative.is_published || submittedForReview;
                  return (
                    <article className={`alternative-card${selectedOption ? " selected" : ""}`} key={alternative.id}>
                      <div className="alternative-card-heading">
                        <div>
                          <span className="eyebrow">OPTION {index + 1} · VERSION {alternative.version_number}</span>
                          <h3>{alternative.fairness_score?.toFixed(1) ?? "—"}<small>/100</small></h3>
                        </div>
                        <span className={`status-pill ${selectedOption ? "approved" : "neutral"}`}>
                          {alternative.is_published ? "Published" : submittedForReview ? "In pod review" : alternative.solver_status}
                        </span>
                      </div>
                      <p className="alternative-explanation">
                        {alternative.fairness_summary?.explanation ?? "No fairness explanation is available."}
                      </p>
                      <div className="alternative-score-grid">
                        {Object.entries(fairnessMetricLabels).map(([key, label]) => (
                          <div key={key}>
                            <span>{label} {key === "coverage" ? "(hard gate)" : `(${weights[key] ?? 0}%)`}</span>
                            <strong>{typeof breakdown[key] === "number" ? `${breakdown[key].toFixed(1)}` : "—"}</strong>
                          </div>
                        ))}
                      </div>
                      <p className="alternative-difference">
                        {Number(alternative.fairness_summary?.difference_count_from_best ?? 0)} assignment changes vs. top-scoring option
                      </p>
                      <button
                        className={selectedOption ? "secondary-button" : "primary-button"}
                        type="button"
                        disabled={selectedOption || Boolean(selectingAlternativeId)}
                        onClick={() => void selectAlternative(alternative.id)}
                      >
                        {selectingAlternativeId === alternative.id
                          ? "Submitting…"
                          : selectedOption
                            ? alternative.is_published ? "Published" : "Submitted for review"
                            : "Send for Pod Lead review"}
                      </button>
                    </article>
                  );
                })}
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

          {roster
            && isManager
            && (roster.solver_status === "OPTIMAL" || roster.solver_status === "FEASIBLE")
            && (
            <section className="management-card roster-edit-panel">
              <div className="management-toolbar">
                <div>
                  <h2>Manual roster edits</h2>
                  <p>Every change creates a separate draft version and is rejected if it breaks a hard constraint.</p>
                </div>
              </div>
              <div className="roster-assignment-form">
                <label>
                  Employee
                  <select value={assignmentEmployeeId} onChange={(event) => setAssignmentEmployeeId(event.target.value)}>
                    {employees.map((employee) => <option value={employee.id} key={employee.id}>{employee.full_name}</option>)}
                  </select>
                </label>
                <label>
                  Date and shift
                  <select value={assignmentRequirement} onChange={(event) => setAssignmentRequirement(event.target.value)}>
                    <option value="">Select a coverage requirement</option>
                    {assignmentOptions.map((item) => {
                      const key = `${item.date}|${item.operating_rule_id}`;
                      return (
                        <option value={key} key={key}>
                          {item.date} · {item.brand_name} / {item.process_name} · {item.shift_code}
                        </option>
                      );
                    })}
                  </select>
                </label>
                <button
                  className="primary-button"
                  type="button"
                  disabled={!assignmentEmployeeId || !assignmentRequirement || isEditing}
                  onClick={() => {
                    const [workDate, ruleId] = assignmentRequirement.split("|");
                    if (!workDate || !ruleId) return;
                    void submitEdit(
                      {
                        action: "ASSIGN",
                        employee_id: assignmentEmployeeId,
                        work_date: workDate,
                        operating_rule_id: ruleId,
                      },
                      null,
                      assignmentEmployeeId,
                      ruleId,
                      workDate,
                    );
                  }}
                >
                  {isEditing ? "Saving…" : "Assign employee"}
                </button>
              </div>
              <div className="roster-edit-table-wrap">
                <table className="roster-edit-table">
                  <thead>
                    <tr><th>Date / shift</th><th>Current employee</th><th>Brand / process</th><th>Replace with</th><th>Actions</th></tr>
                  </thead>
                  <tbody>
                    {roster.entries.map((entry) => (
                      <tr key={entry.id}>
                        <td>{entry.work_date} · {entry.shift_code} · {entry.start_time.slice(0, 5)}</td>
                        <td>{entry.employee_name}</td>
                        <td>{entry.brand_name} / {entry.process_name}</td>
                        <td>
                          <select
                            aria-label={`Replacement employee for ${entry.employee_name} on ${entry.work_date}`}
                            value={replacementByEntry[entry.id] ?? ""}
                            onChange={(event) => setReplacementByEntry((current) => ({
                              ...current,
                              [entry.id]: event.target.value,
                            }))}
                          >
                            <option value="">Choose employee</option>
                            {employees.map((employee) => <option value={employee.id} key={employee.id}>{employee.full_name}</option>)}
                          </select>
                        </td>
                        <td className="roster-edit-actions">
                          <button
                            className="secondary-button"
                            type="button"
                            disabled={!replacementByEntry[entry.id] || isEditing}
                            onClick={() => void submitEdit(
                              {
                                action: "REPLACE",
                                entry_id: entry.id,
                                employee_id: replacementByEntry[entry.id],
                              },
                              entry,
                              replacementByEntry[entry.id],
                              entry.operating_rule_id,
                              entry.work_date,
                            )}
                          >
                            Replace
                          </button>
                          <button
                            className="text-button"
                            type="button"
                            disabled={isEditing}
                            onClick={() => void submitEdit(
                              { action: "REMOVE", entry_id: entry.id },
                              entry,
                            )}
                          >
                            Remove
                          </button>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              {comparison && (
                <div className="roster-before-after">
                  <strong>Before / after · {comparison.action}</strong>
                  <span>Before: {describeEntry(comparison.before)}</span>
                  <span>After: {describeEntry(comparison.after)}</span>
                </div>
              )}
            </section>
          )}

          {roster && (
            <>
              <section className="management-card">
                <div className="management-toolbar">
                  <div>
                    <h2>{selectedEmployee?.full_name ?? "Employee"} · {monthNames[month - 1]} {year}</h2>
                    <p>
                      Version {roster.version_number}
                      {roster.is_published ? " · Published" : roster.requires_review ? " · Draft awaiting review" : " · Historical version"}
                    </p>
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
              {history.length > 0 && (
                <section className="management-card roster-history-panel">
                  <div className="management-toolbar">
                    <div>
                      <h2>Version history & audit</h2>
                      <p>Prior roster versions remain unchanged; edits and publication reviews are recorded here.</p>
                    </div>
                  </div>
                  {history.map((item) => {
                    const changes = item.changes as {
                      before?: Record<string, unknown> | null;
                      after?: Record<string, unknown> | null;
                      [key: string]: unknown;
                    };
                    const before = changes.before;
                    const after = changes.after;
                    const changeSummary = before || after
                      ? `${String(before?.employee_name ?? "No assignment")} → ${String(after?.employee_name ?? "No assignment")}`
                      : JSON.stringify(changes);
                    const note = String(changes.note ?? "");
                    return (
                      <article className="management-list-row" key={item.id}>
                        <div>
                          <strong>{item.action.replaceAll("_", " ")} · Version {versions.find((version) => version.id === item.roster_version_id)?.version_number ?? "—"}</strong>
                          <span>{item.changed_by_name ?? "Former manager"} · {new Date(item.created_at).toLocaleString()}</span>
                          <span>{changeSummary}</span>
                          {note && <span>{note}</span>}
                        </div>
                      </article>
                    );
                  })}
                </section>
              )}
            </>
          )}
          {!roster && !isLoading && <div className="management-empty">Select a month and year, then generate a roster to see the solver result.</div>}
        </>
      )}
    </section>
  );
}

export default RosterGeneration;
