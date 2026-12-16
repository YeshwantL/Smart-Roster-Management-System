import { useEffect, useMemo, useState } from "react";
import {
  apiRequest,
  downloadApiFile,
  type CurrentUser,
  type DashboardView,
  type GoogleSheetsExportResult,
  type ReportRosterOption,
  type RosterAnalytics,
} from "./api";

type Props = {
  token: string;
  user: CurrentUser;
  view: DashboardView;
  year: number;
  month: number;
  dateFrom: string;
  dateTo: string;
  employeeId: string;
  podId: string;
  brandId: string;
  processId: string;
};

type TableColumn = { key: string; label: string };
type AnalyticsKey =
  | "employee_workload"
  | "weekly_off_distribution"
  | "weekend_assignments"
  | "brand_coverage"
  | "process_coverage"
  | "conflict_trends"
  | "roster_changes";

function AnalyticsTable({
  title,
  rows,
  columns,
}: {
  title: string;
  rows: Record<string, unknown>[];
  columns: TableColumn[];
}) {
  return (
    <article className="reporting-analytics-card">
      <h3>{title}</h3>
      {rows.length ? (
        <div className="reporting-table-wrap">
          <table className="reporting-table">
            <thead>
              <tr>{columns.map((column) => <th key={column.key}>{column.label}</th>)}</tr>
            </thead>
            <tbody>
              {rows.map((row, index) => (
                <tr key={`${title}-${index}`}>
                  {columns.map((column) => (
                    <td key={column.key}>{String(row[column.key] ?? "—")}</td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : <p className="reporting-empty">No records for this scope.</p>}
    </article>
  );
}

function ReportingPanel({
  token,
  user,
  view,
  year,
  month,
  dateFrom,
  dateTo,
  employeeId,
  podId,
  brandId,
  processId,
}: Props) {
  const [rosters, setRosters] = useState<ReportRosterOption[]>([]);
  const [rosterId, setRosterId] = useState("");
  const [analytics, setAnalytics] = useState<RosterAnalytics | null>(null);
  const [isLoadingRosters, setIsLoadingRosters] = useState(true);
  const [isLoadingAnalytics, setIsLoadingAnalytics] = useState(false);
  const [busyAction, setBusyAction] = useState("");
  const [error, setError] = useState("");
  const [sheetsResult, setSheetsResult] = useState<GoogleSheetsExportResult | null>(null);

  const isManager = user.role === "ADMIN" || user.role === "OPERATIONS_MANAGER";
  const needsEmployee = view === "employee" && !employeeId && user.role !== "EMPLOYEE";
  const selectedRoster = rosters.find((roster) => roster.id === rosterId);

  const scope = useMemo(() => {
    const params = new URLSearchParams({ view });
    const effectiveEmployeeId = employeeId || (
      view === "employee" && user.role === "EMPLOYEE" ? user.id : ""
    );
    const effectivePodId = podId || (
      user.role === "POD_LEAD" ? user.pod_id : ""
    );
    if (effectiveEmployeeId) params.set("employee_id", effectiveEmployeeId);
    if (effectivePodId) params.set("pod_id", effectivePodId);
    if (brandId) params.set("brand_id", brandId);
    if (processId) params.set("process_id", processId);
    if (dateFrom) params.set("date_from", dateFrom);
    if (dateTo) params.set("date_to", dateTo);
    return {
      query: params.toString(),
      payload: {
        view,
        employee_id: effectiveEmployeeId || null,
        pod_id: effectivePodId || null,
        brand_id: brandId || null,
        process_id: processId || null,
        date_from: dateFrom || null,
        date_to: dateTo || null,
      },
    };
  }, [brandId, dateFrom, dateTo, employeeId, podId, processId, user.id, user.pod_id, user.role, view]);

  useEffect(() => {
    let active = true;
    setIsLoadingRosters(true);
    setError("");
    const params = new URLSearchParams({ year: String(year), month: String(month) });
    void apiRequest<ReportRosterOption[]>(token, `/api/reports/rosters?${params}`)
      .then((result) => {
        if (!active) return;
        const options = result ?? [];
        setRosters(options);
        setRosterId((current) => (
          options.some((roster) => roster.id === current)
            ? current
            : options.find((roster) => roster.is_published)?.id ?? options[0]?.id ?? ""
        ));
      })
      .catch((requestError: unknown) => {
        if (active) {
          setError(requestError instanceof Error ? requestError.message : "Unable to load reportable rosters.");
        }
      })
      .finally(() => {
        if (active) setIsLoadingRosters(false);
      });
    return () => {
      active = false;
    };
  }, [month, token, year]);

  useEffect(() => {
    if (!rosterId || needsEmployee) {
      setAnalytics(null);
      return;
    }
    let active = true;
    setIsLoadingAnalytics(true);
    setError("");
    void apiRequest<RosterAnalytics>(
      token,
      `/api/reports/rosters/${rosterId}/analytics?${scope.query}`,
    )
      .then((result) => {
        if (active) setAnalytics(result ?? null);
      })
      .catch((requestError: unknown) => {
        if (active) {
          setAnalytics(null);
          setError(requestError instanceof Error ? requestError.message : "Unable to load roster analytics.");
        }
      })
      .finally(() => {
        if (active) setIsLoadingAnalytics(false);
      });
    return () => {
      active = false;
    };
  }, [needsEmployee, rosterId, scope.query, token]);

  const exportFile = async (format: "csv" | "excel") => {
    if (!rosterId) return;
    setBusyAction(format);
    setError("");
    setSheetsResult(null);
    try {
      const extension = format === "csv" ? "csv" : "xlsx";
      await downloadApiFile(
        token,
        `/api/reports/rosters/${rosterId}/${format}?${scope.query}`,
        `datastraw-roster-${year}-${String(month).padStart(2, "0")}-${view}.${extension}`,
      );
    } catch (requestError) {
      setError(requestError instanceof Error ? requestError.message : `Unable to export ${format.toUpperCase()}.`);
    } finally {
      setBusyAction("");
    }
  };

  const exportGoogleSheet = async () => {
    if (!rosterId) return;
    setBusyAction("sheets");
    setError("");
    setSheetsResult(null);
    try {
      const result = await apiRequest<GoogleSheetsExportResult>(
        token,
        "/api/reports/google-sheets",
        { method: "POST", body: { roster_id: rosterId, ...scope.payload } },
      );
      if (!result) throw new Error("Google Sheets export returned no result.");
      setSheetsResult(result);
    } catch (requestError) {
      setError(requestError instanceof Error ? requestError.message : "Unable to export to Google Sheets.");
    } finally {
      setBusyAction("");
    }
  };

  const exportDisabled = !rosterId || needsEmployee || busyAction !== "";
  const reportTables: { key: AnalyticsKey; title: string; columns: TableColumn[] }[] = [
    { key: "employee_workload", title: "Employee workload", columns: [
      { key: "employee", label: "Employee" }, { key: "pod", label: "Pod" },
      { key: "shift_count", label: "Shifts" }, { key: "work_hours", label: "Hours" },
      { key: "weekend_assignments", label: "Weekend shifts" },
    ] },
    { key: "weekly_off_distribution", title: "Weekly-off distribution", columns: [
      { key: "weekday_name", label: "Day" }, { key: "configured_off_occurrences", label: "Configured offs" },
      { key: "employees", label: "Employees" },
    ] },
    { key: "weekend_assignments", title: "Weekend assignments", columns: [
      { key: "date", label: "Date" }, { key: "brand", label: "Brand" },
      { key: "process", label: "Process" }, { key: "assignment_count", label: "Assignments" },
    ] },
    { key: "brand_coverage", title: "Brand coverage", columns: [
      { key: "brand_name", label: "Brand" }, { key: "total_shifts", label: "Shifts" },
      { key: "covered_shifts", label: "Covered" }, { key: "coverage_percent", label: "Coverage %" },
      { key: "shortage", label: "Shortage" },
    ] },
    { key: "process_coverage", title: "Process coverage", columns: [
      { key: "process_name", label: "Process" }, { key: "total_shifts", label: "Shifts" },
      { key: "covered_shifts", label: "Covered" }, { key: "coverage_percent", label: "Coverage %" },
      { key: "shortage", label: "Shortage" },
    ] },
    { key: "conflict_trends", title: "Conflict trends", columns: [
      { key: "date", label: "Date" }, { key: "conflict_type", label: "Type" },
      { key: "severity", label: "Severity" }, { key: "resolution_status", label: "Status" },
      { key: "count", label: "Count" },
    ] },
    { key: "roster_changes", title: "Roster changes", columns: [
      { key: "changed_at", label: "Changed at" }, { key: "action", label: "Action" },
      { key: "changed_by", label: "Changed by" }, { key: "summary", label: "Summary" },
    ] },
  ];

  return (
    <section className="panel reporting-panel">
      <div className="dashboard-section-heading">
        <div>
          <h2>Reports &amp; exports</h2>
          <p>Export the selected roster version or review data-backed analytics.</p>
        </div>
        {!isManager && <span className="reporting-scope-note">Role-scoped results</span>}
      </div>
      <div className="reporting-controls">
        <label>
          Roster version
          <select
            value={rosterId}
            onChange={(event) => setRosterId(event.target.value)}
            disabled={isLoadingRosters || !rosters.length}
          >
            {!rosters.length && <option value="">{isLoadingRosters ? "Loading rosters…" : "No reportable roster"}</option>}
            {rosters.map((roster) => (
              <option value={roster.id} key={roster.id}>
                {roster.year}-{String(roster.month).padStart(2, "0")} · v{roster.version_number}
                {roster.is_published ? " · Published" : " · Draft"}
                {` · ${roster.entry_count} shifts`}
              </option>
            ))}
          </select>
        </label>
        <div className="reporting-actions">
          <button type="button" disabled={exportDisabled} onClick={() => void exportFile("csv")}>
            {busyAction === "csv" ? "Exporting…" : "Download CSV"}
          </button>
          <button type="button" disabled={exportDisabled} onClick={() => void exportFile("excel")}>
            {busyAction === "excel" ? "Exporting…" : "Download Excel"}
          </button>
          <button type="button" disabled={exportDisabled} onClick={() => void exportGoogleSheet()}>
            {busyAction === "sheets" ? "Connecting…" : "Export to Sheets"}
          </button>
        </div>
      </div>
      {needsEmployee && <p className="reporting-empty">Select an employee above to export an employee schedule.</p>}
      {error && <div className="error-message" role="alert">{error}</div>}
      {sheetsResult && (
        <p className="reporting-success" role="status">
          Exported “{sheetsResult.title}”: <a href={sheetsResult.spreadsheet_url} target="_blank" rel="noreferrer">Open Google Sheet</a>
        </p>
      )}
      <div className="reporting-analytics-heading">
        <h3>{selectedRoster ? `Analytics · ${selectedRoster.year}-${String(selectedRoster.month).padStart(2, "0")} v${selectedRoster.version_number}` : "Roster analytics"}</h3>
        {analytics && <span>{analytics.date_from} to {analytics.date_to}</span>}
      </div>
      {isLoadingAnalytics ? (
        <p className="reporting-empty">Loading analytics…</p>
      ) : analytics ? (
        <div className="reporting-analytics-grid">
          {reportTables.map((table) => (
            <AnalyticsTable
              key={table.key}
              title={table.title}
              rows={analytics[table.key]}
              columns={table.columns}
            />
          ))}
        </div>
      ) : !error && !isLoadingRosters ? (
        <p className="reporting-empty">
          {rosters.length ? "Select an employee to view this employee-wise report." : "No valid roster versions are available for this month."}
        </p>
      ) : null}
    </section>
  );
}

export default ReportingPanel;
