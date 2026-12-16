import { useCallback, useEffect, useMemo, useState } from "react";
import {
  apiRequest,
  type CurrentUser,
  type RosterConflict,
  type RosterConflictExplanation,
  type RosterConflictSeverity,
  type RosterConflictStatus,
  type RosterDetail,
  type RosterSummary,
} from "./api";

type Props = { token: string; user: CurrentUser };
type SeverityFilter = "ALL" | RosterConflictSeverity;
type StatusFilter = "ALL" | RosterConflictStatus;

const severityOrder: Record<RosterConflictSeverity, number> = {
  CRITICAL: 0,
  HIGH: 1,
  MEDIUM: 2,
  LOW: 3,
};

function RosterConflicts({ token, user }: Props) {
  const canResolve = user.role === "ADMIN" || user.role === "OPERATIONS_MANAGER";
  const [rosters, setRosters] = useState<RosterSummary[]>([]);
  const [selectedRosterId, setSelectedRosterId] = useState("");
  const [conflicts, setConflicts] = useState<RosterConflict[]>([]);
  const [severityFilter, setSeverityFilter] = useState<SeverityFilter>("ALL");
  const [statusFilter, setStatusFilter] = useState<StatusFilter>("OPEN");
  const [hardFilter, setHardFilter] = useState<"ALL" | "HARD" | "SOFT">("ALL");
  const [isLoading, setIsLoading] = useState(true);
  const [isScanning, setIsScanning] = useState(false);
  const [resolvingId, setResolvingId] = useState("");
  const [selectedBackups, setSelectedBackups] = useState<Record<string, string>>({});
  const [explanations, setExplanations] = useState<Record<string, RosterConflictExplanation>>({});
  const [explanationErrors, setExplanationErrors] = useState<Record<string, string>>({});
  const [explainingId, setExplainingId] = useState("");
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  const loadConflicts = useCallback(async (rosterId: string) => {
    if (!rosterId) {
      setConflicts([]);
      return;
    }
    const result = await apiRequest<RosterConflict[]>(
      token,
      `/api/rosters/${rosterId}/conflicts`,
    );
    setConflicts(result ?? []);
  }, [token]);

  const loadRosters = useCallback(async () => {
    setIsLoading(true);
    setError("");
    try {
      const result = await apiRequest<RosterSummary[]>(token, "/api/rosters");
      const valid = (result ?? []).filter(
        (roster) => roster.solver_status === "OPTIMAL" || roster.solver_status === "FEASIBLE",
      );
      setRosters(valid);
      setSelectedRosterId((current) => {
        const currentRoster = valid.find((roster) => roster.id === current);
        if (currentRoster) return current;
        return valid.find((roster) => roster.is_published)?.id ?? valid[0]?.id ?? "";
      });
    } catch (requestError) {
      setError(requestError instanceof Error ? requestError.message : "Unable to load rosters");
    } finally {
      setIsLoading(false);
    }
  }, [token]);

  useEffect(() => {
    void loadRosters();
  }, [loadRosters]);

  useEffect(() => {
    setError("");
    setExplanations({});
    setExplanationErrors({});
    void loadConflicts(selectedRosterId).catch((requestError: unknown) => {
      setError(requestError instanceof Error ? requestError.message : "Unable to load conflicts");
    });
  }, [loadConflicts, selectedRosterId]);

  const scan = async () => {
    if (!selectedRosterId) return;
    setIsScanning(true);
    setError("");
    setNotice("");
    try {
      const result = await apiRequest<RosterConflict[]>(
        token,
        `/api/rosters/${selectedRosterId}/conflicts/scan`,
        { method: "POST" },
      );
      setConflicts(result ?? []);
      setExplanations({});
      setExplanationErrors({});
      setNotice("Conflict scan completed against current assignments, availability, and operating rules.");
    } catch (requestError) {
      setError(requestError instanceof Error ? requestError.message : "Unable to scan roster");
    } finally {
      setIsScanning(false);
    }
  };

  const explain = async (conflict: RosterConflict) => {
    setExplainingId(conflict.id);
    setExplanations((current) => {
      const next = { ...current };
      delete next[conflict.id];
      return next;
    });
    setExplanationErrors((current) => ({ ...current, [conflict.id]: "" }));
    try {
      const result = await apiRequest<RosterConflictExplanation>(
        token,
        `/api/rosters/${selectedRosterId}/conflicts/${conflict.id}/explain`,
        {
          method: "POST",
          body: {
            proposed_backup_employee_id: selectedBackups[conflict.id] ?? null,
          },
        },
      );
      if (!result) throw new Error("The API did not return a conflict explanation.");
      setExplanations((current) => ({ ...current, [conflict.id]: result }));
    } catch (requestError) {
      setExplanationErrors((current) => ({
        ...current,
        [conflict.id]: requestError instanceof Error
          ? requestError.message
          : "Unable to explain this conflict",
      }));
    } finally {
      setExplainingId("");
    }
  };

  const resolve = async (conflict: RosterConflict) => {
    const backupEmployeeId = selectedBackups[conflict.id];
    if (!backupEmployeeId) return;
    setResolvingId(conflict.id);
    setError("");
    setNotice("");
    try {
      const draft = await apiRequest<RosterDetail>(
        token,
        `/api/rosters/${selectedRosterId}/conflicts/${conflict.id}/resolve`,
        {
          method: "POST",
          body: {
            backup_employee_id: backupEmployeeId,
            resolution_note: `Backup selected by ${user.full_name}`,
          },
        },
      );
      if (!draft) throw new Error("The API did not return the review draft.");
      await loadRosters();
      setSelectedRosterId(draft.id);
      setNotice(`Version ${draft.version_number} is a validated draft. Review and publish it from Monthly roster.`);
    } catch (requestError) {
      setError(requestError instanceof Error ? requestError.message : "Unable to apply backup");
    } finally {
      setResolvingId("");
    }
  };

  const visibleConflicts = useMemo(
    () => conflicts
      .filter((conflict) => severityFilter === "ALL" || conflict.severity === severityFilter)
      .filter((conflict) => statusFilter === "ALL" || conflict.resolution_status === statusFilter)
      .filter((conflict) => (
        hardFilter === "ALL"
        || (hardFilter === "HARD" ? conflict.is_hard_constraint : !conflict.is_hard_constraint)
      ))
      .sort((first, second) => (
        severityOrder[first.severity] - severityOrder[second.severity]
        || first.work_date.localeCompare(second.work_date)
      )),
    [conflicts, hardFilter, severityFilter, statusFilter],
  );
  const openCount = conflicts.filter((conflict) => conflict.resolution_status === "OPEN").length;
  const hardCount = conflicts.filter(
    (conflict) => conflict.resolution_status === "OPEN" && conflict.is_hard_constraint,
  ).length;
  const softCount = conflicts.filter(
    (conflict) => conflict.resolution_status === "OPEN" && !conflict.is_hard_constraint,
  ).length;

  return (
    <section className="conflict-page">
      <div className="welcome-row">
        <div>
          <div className="eyebrow">ROSTER QUALITY</div>
          <h1>Conflicts & backups</h1>
          <p className="welcome-copy">Review hard-constraint violations and soft preference warnings before changing a roster.</p>
        </div>
        <button className="primary-button" type="button" disabled={!selectedRosterId || isScanning} onClick={() => void scan()}>
          {isScanning ? "Scanning…" : "Scan roster"}
        </button>
      </div>

      {error && <div className="error-message" role="alert">{error}</div>}
      {notice && <div className="conflict-notice" role="status">{notice}</div>}

      <div className="roster-controls conflict-controls">
        <label>
          Roster version
          <select value={selectedRosterId} onChange={(event) => setSelectedRosterId(event.target.value)} disabled={isLoading}>
            {rosters.map((roster) => (
              <option key={roster.id} value={roster.id}>
                {roster.year}-{String(roster.month).padStart(2, "0")} · Version {roster.version_number}{roster.is_published ? " · Published" : ""}
              </option>
            ))}
          </select>
        </label>
        <label>
          Severity
          <select value={severityFilter} onChange={(event) => setSeverityFilter(event.target.value as SeverityFilter)}>
            <option value="ALL">All severities</option>
            <option value="CRITICAL">Critical</option>
            <option value="HIGH">High</option>
            <option value="MEDIUM">Medium</option>
            <option value="LOW">Low</option>
          </select>
        </label>
        <label>
          Resolution
          <select value={statusFilter} onChange={(event) => setStatusFilter(event.target.value as StatusFilter)}>
            <option value="OPEN">Open</option>
            <option value="RESOLVED">Resolved</option>
            <option value="ALL">All</option>
          </select>
        </label>
        <label>
          Constraint
          <select value={hardFilter} onChange={(event) => setHardFilter(event.target.value as typeof hardFilter)}>
            <option value="ALL">Hard & soft</option>
            <option value="HARD">Hard constraints</option>
            <option value="SOFT">Preference warnings</option>
          </select>
        </label>
      </div>

      <div className="roster-metrics conflict-metrics">
        <article className="metric-card"><span>Open conflicts</span><strong>{openCount}</strong></article>
        <article className="metric-card"><span>Hard violations</span><strong>{hardCount}</strong></article>
        <article className="metric-card"><span>Soft warnings</span><strong>{softCount}</strong></article>
        <article className="metric-card"><span>Showing</span><strong>{visibleConflicts.length}</strong></article>
      </div>

      {isLoading ? (
        <div className="panel conflict-empty">Loading roster versions…</div>
      ) : !rosters.length ? (
        <div className="panel conflict-empty">No valid roster versions are available to inspect.</div>
      ) : !visibleConflicts.length ? (
        <div className="panel conflict-empty">
          {conflicts.length ? "No conflicts match the selected filters." : "No conflicts are recorded. Run a scan to compare the roster with current scheduling rules."}
        </div>
      ) : (
        <div className="conflict-list">
          {visibleConflicts.map((conflict) => {
            const canUseBackup = canResolve && conflict.resolution_status === "OPEN" && conflict.backup_recommendations.length > 0;
            const explanation = explanations[conflict.id];
            return (
              <article className={`panel conflict-card severity-${conflict.severity.toLowerCase()}`} key={conflict.id}>
                <div className="conflict-card-heading">
                  <div className="conflict-heading-copy">
                    <span className={`conflict-severity severity-${conflict.severity.toLowerCase()}`}>{conflict.severity}</span>
                    <span className={`status-pill ${conflict.is_hard_constraint ? "rejected" : "pending"}`}>
                      {conflict.is_hard_constraint ? "Hard constraint" : "Soft preference"}
                    </span>
                    <span className="conflict-type">{conflict.conflict_type.replaceAll("_", " ")}</span>
                  </div>
                  <span className={`status-pill ${conflict.resolution_status === "RESOLVED" ? "approved" : "neutral"}`}>
                    {conflict.resolution_status}
                  </span>
                </div>
                <div className="conflict-context">
                  <strong>{conflict.work_date}</strong>
                  <span>{conflict.brand_name ?? "Unknown brand"} / {conflict.process_name ?? "Unknown process"}</span>
                  {conflict.employee_name && <span>Employee: {conflict.employee_name}</span>}
                </div>
                <div className="conflict-original">
                  <strong>Original deterministic conflict</strong>
                  <p className="conflict-explanation">{conflict.explanation}</p>
                </div>
                <section className="conflict-ai-panel" aria-label="Conflict explanation">
                  <div className="conflict-ai-heading">
                    <div>
                      <strong>Conflict explanation</strong>
                      <span>AI is advisory only; solver status and deterministic validation remain authoritative.</span>
                    </div>
                    <button
                      className="secondary-button"
                      type="button"
                      disabled={!canResolve || explainingId === conflict.id}
                      onClick={() => void explain(conflict)}
                    >
                      {explainingId === conflict.id ? "Explaining…" : "Explain conflict"}
                    </button>
                  </div>
                  {explanationErrors[conflict.id] && (
                    <div className="error-message" role="alert">{explanationErrors[conflict.id]}</div>
                  )}
                  {explanation && (
                      <div className="conflict-ai-content">
                        <div className="conflict-ai-source">
                          <span className={`status-pill ${explanation.explanation_source === "AI" ? "approved" : "pending"}`}>
                            {explanation.explanation_source === "AI" ? "AI-assisted" : "Deterministic fallback"}
                          </span>
                          <span>Solver status: {explanation.solver_status}</span>
                          {explanation.fallback_reason && <span>Reason: {explanation.fallback_reason.replaceAll("_", " ").toLowerCase()}</span>}
                        </div>
                        {explanation.solver_status !== "OPTIMAL" && explanation.solver_status !== "FEASIBLE" && (
                          <div className="no-backup-message">
                            This roster is not valid for publication. The explanation does not change its solver status.
                          </div>
                        )}
                        <div className="conflict-ai-section">
                          <strong>{explanation.explanation_source === "AI" ? "AI-generated explanation" : "Deterministic explanation"}</strong>
                          <p>{explanation.ai_explanation}</p>
                        </div>
                        <div className="conflict-ai-section">
                          <strong>Coverage</strong>
                          <p>{explanation.coverage_explanation}</p>
                        </div>
                        <div className="conflict-ai-section">
                          <strong>Affected employees and assignments</strong>
                          {explanation.affected_assignments.length ? (
                            <ul>{explanation.affected_assignments.map((assignment, index) => <li key={`${conflict.id}-affected-${index}`}>{assignment}</li>)}</ul>
                          ) : <p>No employee assignment is directly linked to this conflict.</p>}
                        </div>
                        {explanation.backup_assessments.length > 0 && (
                          <div className="conflict-ai-section">
                            <strong>Backup suitability (based on recorded checks)</strong>
                            <ul>
                              {explanation.backup_assessments.map((assessment) => {
                                const backup = conflict.backup_recommendations[assessment.candidate_number - 1];
                                return (
                                  <li key={`${conflict.id}-candidate-${assessment.candidate_number}`}>
                                    <b>{backup?.employee_name ?? `Candidate #${assessment.candidate_number}`}:</b> {assessment.explanation}
                                  </li>
                                );
                              })}
                            </ul>
                          </div>
                        )}
                        {explanation.proposed_backup_assessment && (
                          <div className="conflict-ai-section">
                            <strong>Selected replacement</strong>
                            <p>{explanation.proposed_backup_assessment}</p>
                          </div>
                        )}
                        <div className="conflict-ai-section">
                          <strong>Possible next steps</strong>
                          <ul>{explanation.next_steps.map((step, index) => <li key={`${conflict.id}-step-${index}`}>{step}</li>)}</ul>
                        </div>
                        <div className="conflict-ai-section">
                          <strong>Roster changes</strong>
                          <p>{explanation.change_summary}</p>
                        </div>
                      </div>
                  )}
                </section>
                <div className="conflict-resolution-copy"><strong>Suggested resolution:</strong> {conflict.suggested_resolution}</div>
                {conflict.resolution_note && <div className="conflict-resolution-copy"><strong>Resolution:</strong> {conflict.resolution_note}</div>}
                {conflict.resolution_status === "OPEN" && (
                  conflict.backup_recommendations.length ? (
                    <div className="backup-section">
                      <h3>Qualified backup recommendations</h3>
                      <div className="backup-list">
                        {conflict.backup_recommendations.map((backup) => (
                          <label className="backup-option" key={backup.employee_id}>
                            <input
                              type="radio"
                              name={`backup-${conflict.id}`}
                              value={backup.employee_id}
                              checked={selectedBackups[conflict.id] === backup.employee_id}
                              onChange={() => {
                                setSelectedBackups((current) => ({ ...current, [conflict.id]: backup.employee_id }));
                                setExplanations((current) => {
                                  const next = { ...current };
                                  delete next[conflict.id];
                                  return next;
                                });
                                setExplanationErrors((current) => ({
                                  ...current,
                                  [conflict.id]: "",
                                }));
                              }}
                              disabled={!canResolve || resolvingId === conflict.id}
                            />
                            <span className="backup-option-body">
                              <span className="backup-option-title">
                                <strong>{backup.employee_name}</strong>
                                <span>Score {backup.score.toFixed(1)}</span>
                                <span>{backup.action === "ADD" ? "Add to shift" : "Replace assignment"}</span>
                              </span>
                              <span className="backup-reasons">{backup.reasons.join(" · ")}</span>
                              <span className="backup-capacity">
                                After selection: {backup.daily_minutes_after} daily minutes / {backup.weekly_minutes_after} weekly minutes
                              </span>
                            </span>
                          </label>
                        ))}
                      </div>
                      {canResolve && (
                        <button
                          className="primary-button conflict-resolve-button"
                          type="button"
                          disabled={!selectedBackups[conflict.id] || resolvingId === conflict.id}
                          onClick={() => void resolve(conflict)}
                        >
                          {resolvingId === conflict.id ? "Revalidating…" : "Create review draft"}
                        </button>
                      )}
                    </div>
                  ) : (
                    <div className="no-backup-message">
                      {String(conflict.details.backup_message ?? "No suitable backup is available.")}
                    </div>
                  )
                )}
              </article>
            );
          })}
        </div>
      )}
    </section>
  );
}

export default RosterConflicts;
