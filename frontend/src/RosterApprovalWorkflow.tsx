import { useCallback, useEffect, useState } from "react";
import {
  apiRequest,
  type CurrentUser,
  type RosterApprovalQueueItem,
} from "./api";

function RosterApprovalWorkflow({
  token,
  user,
}: {
  token: string;
  user: CurrentUser;
}) {
  const [approvals, setApprovals] = useState<RosterApprovalQueueItem[]>([]);
  const [comments, setComments] = useState<Record<string, string>>({});
  const [busyId, setBusyId] = useState("");
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [loading, setLoading] = useState(true);
  const canDecide = user.role === "POD_LEAD";

  const loadApprovals = useCallback(async () => {
    setError("");
    try {
      const rows = await apiRequest<RosterApprovalQueueItem[]>(
        token,
        "/api/roster-approvals",
      );
      setApprovals(rows ?? []);
    } catch (requestError) {
      setError(
        requestError instanceof Error
          ? requestError.message
          : "Unable to load roster approvals",
      );
    } finally {
      setLoading(false);
    }
  }, [token]);

  useEffect(() => {
    void loadApprovals();
  }, [loadApprovals]);

  const decide = async (
    item: RosterApprovalQueueItem,
    decision: "APPROVE" | "REQUEST_CHANGES",
  ) => {
    setBusyId(item.id);
    setError("");
    setNotice("");
    try {
      await apiRequest(
        token,
        `/api/roster-approvals/${item.id}/decision`,
        {
          method: "POST",
          body: { decision, comment: comments[item.id] ?? "" },
        },
      );
      setNotice(
        decision === "APPROVE"
          ? `${item.pod_name} approved version ${item.version_number}.`
          : `Changes requested for ${item.pod_name}, version ${item.version_number}.`,
      );
      await loadApprovals();
    } catch (requestError) {
      setError(
        requestError instanceof Error
          ? requestError.message
          : "Unable to submit the roster review",
      );
    } finally {
      setBusyId("");
    }
  };

  const pending = approvals.filter((item) => item.status === "PENDING");
  const history = approvals.filter((item) => item.status !== "PENDING");

  return (
    <section className="roster-approval-workflow">
      <div className="management-heading">
        <div>
          <div className="eyebrow">POD REVIEW WORKFLOW</div>
          <h1>Roster approvals</h1>
          <p>
            Pod leads review only their own pod schedules. Operations Managers
            publish after every assigned pod has approved.
          </p>
        </div>
        <button
          className="secondary-button"
          type="button"
          onClick={() => void loadApprovals()}
          disabled={loading}
        >
          Refresh
        </button>
      </div>
      {error && <div className="management-message error-message" role="alert">{error}</div>}
      {notice && <div className="management-message success-message" role="status">{notice}</div>}
      {loading ? (
        <div className="management-empty">Loading roster approvals…</div>
      ) : (
        <>
          <section className="management-card roster-approval-section">
            <div className="management-toolbar">
              <div>
                <h2>{canDecide ? "Your pending pod reviews" : "Pending pod reviews"}</h2>
                <p>
                  {canDecide
                    ? "Review the shifts shown for your pod, then approve or request changes."
                    : "Pod leads must complete their review before a draft can be published."}
                </p>
              </div>
              <span className="status-pill pending">{pending.length} pending</span>
            </div>
            {pending.length === 0 ? (
              <div className="management-empty">No pending roster approvals.</div>
            ) : pending.map((item) => (
              <article className="roster-approval-card" key={item.id}>
                <header className="roster-approval-card-header">
                  <div>
                    <strong>{item.year}-{String(item.month).padStart(2, "0")} · Version {item.version_number}</strong>
                    <span>{item.pod_name} · Reviewer: {item.reviewer_name} · {item.entries.length} shifts</span>
                  </div>
                  <span className="status-pill pending">Pending</span>
                </header>
                {canDecide && (
                  <div className="roster-approval-actions">
                    <label>
                      Review comment
                      <textarea
                        value={comments[item.id] ?? ""}
                        onChange={(event) => setComments((current) => ({
                          ...current,
                          [item.id]: event.target.value,
                        }))}
                        placeholder="Optional for approval; required when requesting changes"
                        maxLength={500}
                      />
                    </label>
                    <div className="approval-actions">
                      <button
                        className="secondary-button"
                        type="button"
                        disabled={Boolean(busyId)}
                        onClick={() => void decide(item, "REQUEST_CHANGES")}
                      >
                        {busyId === item.id ? "Submitting…" : "Request changes"}
                      </button>
                      <button
                        className="primary-button"
                        type="button"
                        disabled={Boolean(busyId)}
                        onClick={() => void decide(item, "APPROVE")}
                      >
                        {busyId === item.id ? "Submitting…" : "Approve pod roster"}
                      </button>
                    </div>
                  </div>
                )}
                <div className="roster-approval-shifts">
                  {item.entries.length === 0 ? (
                    <span className="muted">No scheduled shifts for this pod.</span>
                  ) : item.entries.map((entry) => (
                    <div className="roster-approval-shift" key={entry.id}>
                      <strong>{entry.work_date} · {entry.employee_name}</strong>
                      <span>
                        {entry.brand_name} / {entry.process_name} · {entry.shift_code} ·{" "}
                        {entry.start_time}–{entry.end_time}
                      </span>
                    </div>
                  ))}
                </div>
              </article>
            ))}
          </section>

          <section className="management-card roster-approval-section">
            <div className="management-toolbar">
              <div>
                <h2>Approval history</h2>
                <p>Recorded decisions and review timestamps.</p>
              </div>
            </div>
            {history.length === 0 ? (
              <div className="management-empty">No completed reviews yet.</div>
            ) : history.map((item) => (
              <article className="approval-row roster-approval-history" key={item.id}>
                <div>
                  <strong>
                    {item.year}-{String(item.month).padStart(2, "0")} · Version {item.version_number} · {item.pod_name}
                  </strong>
                  <span>
                    {item.status === "APPROVED" ? "Approved" : "Changes requested"}
                    {" by "}{item.reviewed_by_name ?? item.reviewer_name}
                    {item.reviewed_at ? ` · ${new Date(item.reviewed_at).toLocaleString()}` : ""}
                  </span>
                  {item.comment && <span>Comment: {item.comment}</span>}
                </div>
                <span className={`status-pill ${item.status === "APPROVED" ? "approved" : "rejected"}`}>
                  {item.status === "APPROVED" ? "Approved" : "Changes requested"}
                </span>
              </article>
            ))}
          </section>
        </>
      )}
    </section>
  );
}

export default RosterApprovalWorkflow;
