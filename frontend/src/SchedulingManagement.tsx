import { useCallback, useEffect, useMemo, useState, type FormEvent } from "react";
import {
  apiRequest,
  type BrandRecord,
  type CompOffRecord,
  type CurrentUser,
  type EmployeeAssignmentRecord,
  type EmployeeChoice,
  type EmployeeWeeklyOff,
  type Holiday,
  type HolidayOverride,
  type LeaveRequest,
  type LeaveType,
  type OperatingCalendar,
  type OperatingRule,
  type PodChoice,
  type ProcessChoice,
  type ScheduleException,
  type WeeklyAvailability,
  type WeeklyOffPreference,
} from "./api";

type Panel =
  | "calendars"
  | "availability"
  | "leave"
  | "approvals"
  | "weekly-offs"
  | "holidays"
  | "operating-rules"
  | "assignments"
  | "organization";

const panels: { id: Panel; label: string }[] = [
  { id: "calendars", label: "Calendars" },
  { id: "availability", label: "Availability" },
  { id: "leave", label: "Leave" },
  { id: "approvals", label: "Approvals" },
  { id: "weekly-offs", label: "Weekly offs" },
  { id: "holidays", label: "Public holidays" },
  { id: "operating-rules", label: "Operating rules" },
  { id: "assignments", label: "Assignments" },
  { id: "organization", label: "Brands & Pods" },
];

const weekdays = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"];
const today = new Date().toISOString().slice(0, 10);

function rows<T>(value: T[] | undefined): T[] {
  return value ?? [];
}

function SchedulingManagement({
  token,
  user,
  initialPanel,
  panelRequestKey = 0,
  onPanelChange,
}: {
  token: string;
  user: CurrentUser;
  initialPanel: Panel;
  panelRequestKey?: number;
  onPanelChange?: (panel: Panel) => void;
}) {
  const canManage = user.role === "ADMIN" || user.role === "OPERATIONS_MANAGER";
  const canCreateLeaveOnBehalf = canManage || user.role === "POD_LEAD";
  const canReview = canManage || user.role === "POD_LEAD";
  const [panel, setPanel] = useState<Panel>(initialPanel);
  const [employees, setEmployees] = useState<EmployeeChoice[]>([]);
  const [processes, setProcesses] = useState<ProcessChoice[]>([]);
  const [calendars, setCalendars] = useState<OperatingCalendar[]>([]);
  const [rules, setRules] = useState<OperatingRule[]>([]);
  const [holidays, setHolidays] = useState<Holiday[]>([]);
  const [overrides, setOverrides] = useState<HolidayOverride[]>([]);
  const [availability, setAvailability] = useState<WeeklyAvailability[]>([]);
  const [exceptions, setExceptions] = useState<ScheduleException[]>([]);
  const [weeklyOffs, setWeeklyOffs] = useState<EmployeeWeeklyOff[]>([]);
  const [preferences, setPreferences] = useState<WeeklyOffPreference[]>([]);
  const [compOffs, setCompOffs] = useState<CompOffRecord[]>([]);
  const [leaves, setLeaves] = useState<LeaveRequest[]>([]);
  const [assignments, setAssignments] = useState<EmployeeAssignmentRecord[]>([]);
  const [brands, setBrands] = useState<BrandRecord[]>([]);
  const [pods, setPods] = useState<PodChoice[]>([]);
  const [selectedEmployeeId, setSelectedEmployeeId] = useState(user.id);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [isLoading, setIsLoading] = useState(true);

  useEffect(() => {
    setPanel(initialPanel);
  }, [initialPanel, panelRequestKey]);

  const loadReferenceData = useCallback(async () => {
    setIsLoading(true);
    setError("");
    try {
      const [
        employeeRows,
        processRows,
        calendarRows,
        ruleRows,
        holidayRows,
        overrideRows,
        leaveRows,
        assignmentRows,
        brandRows,
        podRows,
      ] = await Promise.all([
        apiRequest<EmployeeChoice[]>(token, "/api/schedules/employees"),
        apiRequest<ProcessChoice[]>(token, "/api/scheduling/processes"),
        apiRequest<OperatingCalendar[]>(token, "/api/scheduling/operating-calendars"),
        apiRequest<OperatingRule[]>(token, "/api/scheduling/operating-rules"),
        apiRequest<Holiday[]>(token, "/api/scheduling/holidays"),
        apiRequest<HolidayOverride[]>(token, "/api/scheduling/holiday-overrides"),
        apiRequest<LeaveRequest[]>(token, "/api/leaves"),
        apiRequest<EmployeeAssignmentRecord[]>(token, "/api/schedules/assignments?include_inactive=true"),
        apiRequest<BrandRecord[]>(token, "/api/scheduling/brands"),
        canManage ? apiRequest<PodChoice[]>(token, "/api/pods") : Promise.resolve([]),
      ]);
      setEmployees(rows(employeeRows));
      setProcesses(rows(processRows));
      setCalendars(rows(calendarRows));
      setRules(rows(ruleRows));
      setHolidays(rows(holidayRows));
      setOverrides(rows(overrideRows));
      setLeaves(rows(leaveRows));
      setAssignments(rows(assignmentRows));
      setBrands(rows(brandRows));
      setPods(rows(podRows));
    } catch (requestError) {
      setError(requestError instanceof Error ? requestError.message : "Unable to load scheduling data");
    } finally {
      setIsLoading(false);
    }
  }, [canManage, token]);

  const loadEmployeeData = useCallback(async () => {
    if (!selectedEmployeeId) return;
    try {
      const [
        availabilityRows,
        exceptionRows,
        offRows,
        preferenceRows,
        compOffRows,
      ] = await Promise.all([
        apiRequest<WeeklyAvailability[]>(token, `/api/schedules/availability/${selectedEmployeeId}`),
        apiRequest<ScheduleException[]>(token, `/api/schedules/exceptions?employee_id=${selectedEmployeeId}`),
        apiRequest<EmployeeWeeklyOff[]>(token, `/api/schedules/weekly-offs/${selectedEmployeeId}`),
        apiRequest<WeeklyOffPreference[]>(token, `/api/schedules/weekly-off-preferences/${selectedEmployeeId}`),
        apiRequest<CompOffRecord[]>(token, `/api/comp-offs/${selectedEmployeeId}`),
      ]);
      setAvailability(rows(availabilityRows));
      setExceptions(rows(exceptionRows));
      setWeeklyOffs(rows(offRows));
      setPreferences(rows(preferenceRows));
      setCompOffs(rows(compOffRows));
    } catch (requestError) {
      setError(requestError instanceof Error ? requestError.message : "Unable to load employee schedules");
    }
  }, [selectedEmployeeId, token]);

  useEffect(() => {
    void loadReferenceData();
  }, [loadReferenceData]);

  useEffect(() => {
    void loadEmployeeData();
  }, [loadEmployeeData]);

  const refresh = async () => {
    await Promise.all([loadReferenceData(), loadEmployeeData()]);
  };

  const submit = async (
    event: FormEvent<HTMLFormElement>,
    action: () => Promise<unknown>,
  ) => {
    event.preventDefault();
    setError("");
    setNotice("");
    try {
      await action();
      await refresh();
      setNotice("Changes saved.");
    } catch (requestError) {
      setError(requestError instanceof Error ? requestError.message : "Unable to save changes");
    }
  };

  const runAction = async (action: () => Promise<unknown>) => {
    setError("");
    setNotice("");
    try {
      await action();
      await refresh();
      setNotice("Changes saved.");
    } catch (requestError) {
      setError(requestError instanceof Error ? requestError.message : "Unable to save changes");
    }
  };

  const selectedEmployee = employees.find((employee) => employee.id === selectedEmployeeId);
  const employeeOptions = canManage || user.role === "POD_LEAD"
    ? employees
    : employees.filter((employee) => employee.id === user.id);
  const processLabel = (processId: string) => {
    const process = processes.find((item) => item.id === processId);
    return process ? `${process.brand_name} · ${process.process_name}` : "Unknown process";
  };

  return (
    <section className="management-page">
      <div className="management-heading">
        <div>
          <div className="eyebrow">PEOPLE & OPERATIONS</div>
          <h1>Schedule management</h1>
          <p>Manage operating calendars, team availability, weekly offs and leave.</p>
        </div>
        <button className="secondary-button" onClick={() => void refresh()}>Refresh data</button>
      </div>
      <div className="management-tabs" role="tablist" aria-label="Schedule management sections">
        {panels
          .filter((item) => item.id !== "organization" || canManage)
          .map((item) => (
            <button
              type="button"
              role="tab"
              aria-selected={panel === item.id}
              className={panel === item.id ? "management-tab selected" : "management-tab"}
              key={item.id}
              onClick={() => {
                setPanel(item.id);
                onPanelChange?.(item.id);
              }}
            >
              {item.label}
            </button>
          ))}
      </div>
      {error && <div className="management-message error-message" role="alert">{error}</div>}
      {notice && <div className="management-message success-message" role="status">{notice}</div>}
      {isLoading ? (
        <div className="management-empty">Loading scheduling data…</div>
      ) : (
        <>
          {panel === "calendars" && (
            <CalendarsPanel
              canManage={canManage}
              calendars={calendars}
              processes={processes}
              token={token}
              onSubmit={submit}
              processLabel={processLabel}
            />
          )}
          {panel === "availability" && (
            <AvailabilityPanel
              token={token}
              employees={employeeOptions}
              selectedEmployeeId={selectedEmployeeId}
              setSelectedEmployeeId={setSelectedEmployeeId}
              availability={availability}
              exceptions={exceptions}
              processes={processes}
              onSubmit={submit}
              runAction={runAction}
              processLabel={processLabel}
            />
          )}
          {panel === "leave" && (
            <LeavePanel
              token={token}
              user={user}
              canCreateOnBehalf={canCreateLeaveOnBehalf}
              employees={employeeOptions}
              selectedEmployeeId={selectedEmployeeId}
              setSelectedEmployeeId={setSelectedEmployeeId}
              compOffs={compOffs}
              leaves={leaves}
              onSubmit={submit}
            />
          )}
          {panel === "approvals" && (
            <ApprovalsPanel
              canReview={canReview}
              leaves={leaves}
              onDecision={async (leaveId, approved) => {
                setError("");
                try {
                  await apiRequest(token, `/api/leaves/${leaveId}/decision`, {
                    method: "POST",
                    body: { approved, comment: "" },
                  });
                  await refresh();
                  setNotice(`Leave request ${approved ? "approved" : "rejected"}.`);
                } catch (requestError) {
                  setError(requestError instanceof Error ? requestError.message : "Unable to review leave");
                }
              }}
            />
          )}
          {panel === "weekly-offs" && (
            <WeeklyOffPanel
              token={token}
              employees={employeeOptions}
              selectedEmployeeId={selectedEmployeeId}
              setSelectedEmployeeId={setSelectedEmployeeId}
              weeklyOffs={weeklyOffs}
              preferences={preferences}
              onSubmit={submit}
              runAction={runAction}
              selectedEmployeeName={selectedEmployee?.full_name ?? user.full_name}
            />
          )}
          {panel === "holidays" && (
            <HolidaysPanel
              canManage={canManage}
              token={token}
              holidays={holidays}
              processes={processes}
              overrides={overrides}
              onSubmit={submit}
              runAction={runAction}
              processLabel={processLabel}
            />
          )}
          {panel === "operating-rules" && (
            <OperatingRulesPanel
              canManage={canManage}
              token={token}
              processes={processes}
              rules={rules}
              onSubmit={submit}
              processLabel={processLabel}
            />
          )}
          {panel === "assignments" && (
            <AssignmentsPanel
              canManage={canManage}
              token={token}
              employees={employeeOptions}
              processes={processes}
              assignments={assignments}
              onSubmit={submit}
              runAction={runAction}
            />
          )}
          {panel === "organization" && canManage && (
            <OrganizationPanel
              token={token}
              employees={employees}
              pods={pods}
              brands={brands}
              processes={processes}
              onSubmit={submit}
            />
          )}
        </>
      )}
    </section>
  );
}

function EmployeeSelect({
  employees,
  value,
  onChange,
}: {
  employees: EmployeeChoice[];
  value: string;
  onChange: (value: string) => void;
}) {
  return (
    <label>
      Employee
      <select value={value} onChange={(event) => onChange(event.target.value)} required>
        {employees.map((employee) => (
          <option value={employee.id} key={employee.id}>{employee.full_name}</option>
        ))}
      </select>
    </label>
  );
}

function ProcessSelect({ processes, value }: { processes: ProcessChoice[]; value?: string }) {
  return (
    <select name="process_id" required defaultValue={value ?? processes[0]?.id ?? ""}>
      {processes.map((process) => (
        <option value={process.id} key={process.id}>
          {process.brand_name} · {process.process_name}
        </option>
      ))}
    </select>
  );
}

function CalendarsPanel({
  canManage,
  calendars,
  processes,
  token,
  onSubmit,
  processLabel,
}: {
  canManage: boolean;
  calendars: OperatingCalendar[];
  processes: ProcessChoice[];
  token: string;
  onSubmit: (event: FormEvent<HTMLFormElement>, action: () => Promise<unknown>) => Promise<void>;
  processLabel: (processId: string) => string;
}) {
  const [editingCalendar, setEditingCalendar] = useState<OperatingCalendar | null>(null);
  return (
    <div className="management-columns">
      {canManage && (
        <form key={editingCalendar?.id ?? "new-calendar"} className="management-card management-form" onSubmit={(event) => void onSubmit(event, async () => {
          const form = new FormData(event.currentTarget);
          await apiRequest(token, editingCalendar ? `/api/scheduling/operating-calendars/${editingCalendar.id}` : "/api/scheduling/operating-calendars", {
            method: editingCalendar ? "PUT" : "POST",
            body: {
              process_id: form.get("process_id"),
              effective_from: form.get("effective_from"),
              effective_to: form.get("effective_to") || null,
              public_holiday_policy: form.get("public_holiday_policy"),
            },
          });
          setEditingCalendar(null);
        })}>
          <h2>{editingCalendar ? "Edit process calendar" : "Operating calendar"}</h2>
          <p>Set holiday policy for one brand process and date range.</p>
          <label>Brand process <ProcessSelect processes={processes} value={editingCalendar?.process_id} /></label>
          <label>Public holiday policy
            <select name="public_holiday_policy" defaultValue={editingCalendar?.public_holiday_policy ?? "CLOSED"}>
              <option value="CLOSED">Closed unless overridden</option>
              <option value="OPERATE">Operate on public holidays</option>
            </select>
          </label>
          <label>Effective from<input name="effective_from" type="date" defaultValue={editingCalendar?.effective_from ?? today} required /></label>
          <label>Effective to<input name="effective_to" type="date" defaultValue={editingCalendar?.effective_to ?? ""} /></label>
          <button className="primary-button" type="submit">{editingCalendar ? "Save calendar" : "Create calendar"}</button>
          {editingCalendar && <button className="secondary-button" type="button" onClick={() => setEditingCalendar(null)}>Cancel edit</button>}
        </form>
      )}
      <div className="management-card">
        <h2>Process calendars</h2>
        <p>Holiday policy is configured independently for every process.</p>
        {calendars.length === 0 ? <p className="muted">No process calendars configured.</p> : (
          <div className="management-list">
            {calendars.map((calendar) => (
              <article className="management-list-row" key={calendar.id}>
                <div><strong>{processLabel(calendar.process_id)}</strong>
                  <span>{calendar.effective_from} – {calendar.effective_to ?? "Ongoing"}</span>
                </div>
                <div className="management-row-actions">
                  <span className={`status-pill ${calendar.public_holiday_policy === "OPERATE" ? "approved" : "neutral"}`}>
                    {calendar.public_holiday_policy}
                  </span>
                  {canManage && <button className="inline-action" type="button" onClick={() => setEditingCalendar(calendar)}>Edit</button>}
                </div>
              </article>
            ))}
          </div>
        )}
      </div>
    </div>
  );
}

function AvailabilityPanel({
  token,
  employees,
  selectedEmployeeId,
  setSelectedEmployeeId,
  availability,
  exceptions,
  processes,
  onSubmit,
  runAction,
  processLabel,
}: {
  token: string;
  employees: EmployeeChoice[];
  selectedEmployeeId: string;
  setSelectedEmployeeId: (value: string) => void;
  availability: WeeklyAvailability[];
  exceptions: ScheduleException[];
  processes: ProcessChoice[];
  onSubmit: (event: FormEvent<HTMLFormElement>, action: () => Promise<unknown>) => Promise<void>;
  runAction: (action: () => Promise<unknown>) => Promise<void>;
  processLabel: (processId: string) => string;
}) {
  const availabilityByDay = useMemo(
    () => weekdays.map((_, day) => availability.filter((item) => item.day_of_week === day)),
    [availability],
  );
  return (
    <>
      <div className="management-toolbar">
        <h2>Employee availability calendar</h2>
        <EmployeeSelect employees={employees} value={selectedEmployeeId} onChange={setSelectedEmployeeId} />
      </div>
      <div className="weekday-grid">
        {weekdays.map((day, index) => (
          <article className="weekday-card" key={day}>
            <strong>{day}</strong>
            {availabilityByDay[index].length === 0 ? <span className="muted">No weekly hours</span> : (
              availabilityByDay[index].map((slot) => (
                <div className="availability-slot" key={slot.id}>
                  <span>{slot.start_time.slice(0, 5)}–{slot.end_time.slice(0, 5)}</span>
                  <span>{slot.is_available ? "Available" : "Unavailable"}</span>
                  <button type="button" className="inline-action" onClick={() => void runAction(async () => {
                    await apiRequest(token, `/api/schedules/availability/${slot.id}`, { method: "DELETE" });
                  })}>Remove</button>
                </div>
              ))
            )}
          </article>
        ))}
      </div>
      <div className="management-columns">
        <form className="management-card management-form" onSubmit={(event) => void onSubmit(event, async () => {
          const form = new FormData(event.currentTarget);
          await apiRequest(token, "/api/schedules/availability", {
            method: "POST",
            body: {
              employee_id: selectedEmployeeId,
              day_of_week: Number(form.get("day_of_week")),
              start_time: form.get("start_time"),
              end_time: form.get("end_time"),
              is_available: form.get("is_available") === "on",
            },
          });
        })}>
          <h2>Weekly availability</h2>
          <label>Weekday<select name="day_of_week">{weekdays.map((day, i) => <option value={i} key={day}>{day}</option>)}</select></label>
          <div className="form-pair">
            <label>From<input name="start_time" type="time" defaultValue="09:00" required /></label>
            <label>To<input name="end_time" type="time" defaultValue="17:00" required /></label>
          </div>
          <label className="checkbox-label"><input name="is_available" type="checkbox" defaultChecked /> Available during this time</label>
          <button className="primary-button" type="submit">Add availability</button>
        </form>
        <form className="management-card management-form" onSubmit={(event) => void onSubmit(event, async () => {
          const form = new FormData(event.currentTarget);
          const start = String(form.get("start_time") ?? "");
          const end = String(form.get("end_time") ?? "");
          await apiRequest(token, "/api/schedules/exceptions", {
            method: "POST",
            body: {
              employee_id: selectedEmployeeId,
              process_id: form.get("process_id") || null,
              exception_date: form.get("exception_date"),
              start_time: start || null,
              end_time: end || null,
              is_available: form.get("is_available") === "on",
              reason: form.get("reason"),
            },
          });
        })}>
          <h2>Date-specific exception</h2>
          <label>Process (optional)<select name="process_id" defaultValue="">
            <option value="">All processes</option>
            {processes.map((process) => <option value={process.id} key={process.id}>{process.brand_name} · {process.process_name}</option>)}
          </select></label>
          <label>Date<input name="exception_date" type="date" defaultValue={today} required /></label>
          <div className="form-pair">
            <label>From (blank for all day)<input name="start_time" type="time" /></label>
            <label>To<input name="end_time" type="time" /></label>
          </div>
          <label className="checkbox-label"><input name="is_available" type="checkbox" /> Available for this exception</label>
          <label>Reason<input name="reason" maxLength={300} placeholder="Optional note" /></label>
          <button className="primary-button" type="submit">Add exception</button>
        </form>
      </div>
      <div className="management-card">
        <h2>Dated exceptions</h2>
        <div className="management-list">
          {exceptions.map((exception) => (
            <article className="management-list-row" key={exception.id}>
              <div><strong>{exception.exception_date} · {exception.is_available ? "Available" : "Unavailable"}</strong>
                <span>{exception.process_id ? processLabel(exception.process_id) : "All processes"} · {exception.reason || "No note"}</span>
              </div>
              <button type="button" className="inline-action" onClick={() => void runAction(async () => {
                await apiRequest(token, `/api/schedules/exceptions/${exception.id}`, { method: "DELETE" });
              })}>Remove</button>
            </article>
          ))}
          {exceptions.length === 0 && <p className="muted">No date-specific exceptions.</p>}
        </div>
      </div>
    </>
  );
}

function LeavePanel({
  token,
  user,
  canCreateOnBehalf,
  employees,
  selectedEmployeeId,
  setSelectedEmployeeId,
  compOffs,
  leaves,
  onSubmit,
}: {
  token: string;
  user: CurrentUser;
  canCreateOnBehalf: boolean;
  employees: EmployeeChoice[];
  selectedEmployeeId: string;
  setSelectedEmployeeId: (value: string) => void;
  compOffs: CompOffRecord[];
  leaves: LeaveRequest[];
  onSubmit: (event: FormEvent<HTMLFormElement>, action: () => Promise<unknown>) => Promise<void>;
}) {
  const ownOrSelectedLeaves = leaves.filter((leave) => leave.employee_id === selectedEmployeeId);
  const availableCompOffs = compOffs.filter((record) => record.status === "AVAILABLE");
  return (
    <div className="management-columns">
      <form className="management-card management-form" onSubmit={(event) => void onSubmit(event, async () => {
        const form = new FormData(event.currentTarget);
        const leaveType = String(form.get("leave_type")) as LeaveType;
        const compOffRecordId = form.get("comp_off_record_id");
        if (leaveType === "COMP_OFF" && !compOffRecordId) {
          throw new Error("Select an available comp-off record first.");
        }
        await apiRequest(token, "/api/leaves", {
          method: "POST",
          body: {
            employee_id: canCreateOnBehalf ? selectedEmployeeId : user.id,
            start_date: form.get("start_date"),
            end_date: form.get("end_date"),
            leave_type: leaveType,
            reason: form.get("reason"),
            comp_off_record_id: leaveType === "COMP_OFF" ? compOffRecordId : null,
          },
        });
      })}>
        <h2>{canCreateOnBehalf ? "Request time off for employee" : "Request time off"}</h2>
        {canCreateOnBehalf && <EmployeeSelect employees={employees} value={selectedEmployeeId} onChange={setSelectedEmployeeId} />}
        <label>Leave type<select name="leave_type" defaultValue="PLANNED">
          <option value="PLANNED">Planned leave</option>
          <option value="SICK">Sick leave</option>
          <option value="COMP_OFF" disabled={availableCompOffs.length === 0}>Comp-off</option>
        </select></label>
        {availableCompOffs.length > 0 && (
          <label>Comp-off record<select name="comp_off_record_id" defaultValue="">
            <option value="">Select for comp-off request</option>
            {availableCompOffs.map((record) => (
              <option value={record.id} key={record.id}>{record.earned_on} · expires {record.expires_on ?? "never"}</option>
            ))}
          </select></label>
        )}
        <div className="form-pair">
          <label>From<input name="start_date" type="date" min={today} required /></label>
          <label>To<input name="end_date" type="date" min={today} required /></label>
        </div>
        <label>Reason<textarea name="reason" maxLength={300} rows={3} placeholder="Add context for your reviewer" /></label>
        <button className="primary-button" type="submit">Submit request</button>
      </form>
      <div className="management-card">
        <h2>{canCreateOnBehalf ? "Selected employee requests" : "My leave requests"}</h2>
        <LeaveList leaves={ownOrSelectedLeaves} />
      </div>
    </div>
  );
}

function LeaveList({ leaves }: { leaves: LeaveRequest[] }) {
  if (leaves.length === 0) return <p className="muted">No leave requests yet.</p>;
  return (
    <div className="management-list">
      {leaves.map((leave) => (
        <article className="management-list-row" key={leave.id}>
          <div><strong>{leave.start_date} – {leave.end_date}</strong>
            <span>{leave.leave_type.replaceAll("_", " ")} · {leave.reason || "No reason provided"}</span>
            {leave.review_comment && <span>Reviewer note: {leave.review_comment}</span>}
          </div>
          <span className={`status-pill ${leave.status.toLowerCase()}`}>{leave.status}</span>
        </article>
      ))}
    </div>
  );
}

function ApprovalsPanel({
  canReview,
  leaves,
  onDecision,
}: {
  canReview: boolean;
  leaves: LeaveRequest[];
  onDecision: (leaveId: string, approved: boolean) => Promise<void>;
}) {
  const pending = leaves.filter((leave) => leave.status === "PENDING");
  return (
    <div className="management-card">
      <div className="management-toolbar">
        <div><h2>Leave approval queue</h2><p>Review pending requests for your team.</p></div>
        <span className="status-pill neutral">{pending.length} pending</span>
      </div>
      {!canReview && <p className="muted">Your role can submit leave requests but cannot review them.</p>}
      {canReview && pending.length === 0 && <p className="muted">No pending leave requests.</p>}
      {canReview && pending.map((leave) => (
        <article className="approval-row" key={leave.id}>
          <div><strong>{leave.employee_name}</strong>
            <span>{leave.start_date} – {leave.end_date} · {leave.leave_type.replaceAll("_", " ")}</span>
            <span>{leave.reason || "No reason provided"}</span>
          </div>
          <div className="approval-actions">
            <button type="button" className="secondary-button" onClick={() => void onDecision(leave.id, false)}>Reject</button>
            <button type="button" className="primary-button" onClick={() => void onDecision(leave.id, true)}>Approve</button>
          </div>
        </article>
      ))}
      <div className="management-list"><h3>Recent decisions</h3><LeaveList leaves={leaves.filter((leave) => leave.status !== "PENDING")} /></div>
    </div>
  );
}

function WeeklyOffPanel({
  token,
  employees,
  selectedEmployeeId,
  setSelectedEmployeeId,
  weeklyOffs,
  preferences,
  onSubmit,
  runAction,
  selectedEmployeeName,
}: {
  token: string;
  employees: EmployeeChoice[];
  selectedEmployeeId: string;
  setSelectedEmployeeId: (value: string) => void;
  weeklyOffs: EmployeeWeeklyOff[];
  preferences: WeeklyOffPreference[];
  onSubmit: (event: FormEvent<HTMLFormElement>, action: () => Promise<unknown>) => Promise<void>;
  runAction: (action: () => Promise<unknown>) => Promise<void>;
  selectedEmployeeName: string;
}) {
  const [firstPreference, setFirstPreference] = useState("6");
  const [secondPreference, setSecondPreference] = useState("5");
  useEffect(() => {
    setFirstPreference(String(preferences.find((item) => item.preference_rank === 1)?.day_of_week ?? 6));
    setSecondPreference(String(preferences.find((item) => item.preference_rank === 2)?.day_of_week ?? 5));
  }, [preferences]);
  return (
    <>
      <div className="management-toolbar"><h2>Weekly-off configuration</h2>
        <EmployeeSelect employees={employees} value={selectedEmployeeId} onChange={setSelectedEmployeeId} />
      </div>
      <div className="management-columns">
        <form className="management-card management-form" onSubmit={(event) => void onSubmit(event, async () => {
          const form = new FormData(event.currentTarget);
          await apiRequest(token, "/api/schedules/weekly-offs", {
            method: "POST",
            body: {
              employee_id: selectedEmployeeId,
              day_of_week: Number(form.get("day_of_week")),
              effective_from: form.get("effective_from"),
              effective_to: form.get("effective_to") || null,
              is_active: true,
            },
          });
        })}>
          <h2>Assign recurring day off</h2>
          <label>Weekday<select name="day_of_week">{weekdays.map((day, i) => <option value={i} key={day}>{day}</option>)}</select></label>
          <label>Effective from<input name="effective_from" type="date" defaultValue={today} required /></label>
          <label>Effective to<input name="effective_to" type="date" /></label>
          <button className="primary-button" type="submit">Add weekly off</button>
        </form>
        <form className="management-card management-form" onSubmit={(event) => void onSubmit(event, async () => {
          await apiRequest(token, `/api/schedules/weekly-off-preferences/${selectedEmployeeId}`, {
            method: "PUT",
            body: {
              preferences: [
                { day_of_week: Number(firstPreference), preference_rank: 1 },
                { day_of_week: Number(secondPreference), preference_rank: 2 },
              ],
            },
          });
        })}>
          <h2>Preferred days · {selectedEmployeeName}</h2>
          <label>First choice<select value={firstPreference} onChange={(event) => setFirstPreference(event.target.value)}>{weekdays.map((day, i) => <option value={i} key={day}>{day}</option>)}</select></label>
          <label>Second choice<select value={secondPreference} onChange={(event) => setSecondPreference(event.target.value)}>{weekdays.map((day, i) => <option value={i} key={day}>{day}</option>)}</select></label>
          <button className="primary-button" type="submit">Save preferences</button>
        </form>
      </div>
      <div className="management-card">
        <h2>Assigned days off & preferences</h2>
        <div className="management-list">
          {weeklyOffs.map((off) => (
            <article className="management-list-row" key={off.id}>
              <div><strong>{weekdays[off.day_of_week]} · {off.is_active ? "Active" : "Inactive"}</strong>
                <span>{off.effective_from} – {off.effective_to ?? "Ongoing"}</span>
              </div>
              {off.is_active && <button className="inline-action" type="button" onClick={() => void runAction(async () => {
                await apiRequest(token, `/api/schedules/weekly-offs/${off.id}`, {
                  method: "PUT",
                  body: { ...off, is_active: false },
                });
              })}>Deactivate</button>}
            </article>
          ))}
          {preferences.map((preference) => (
            <article className="management-list-row" key={preference.id}>
              <div><strong>Preference {preference.preference_rank}: {weekdays[preference.day_of_week]}</strong><span>Requested day off</span></div>
            </article>
          ))}
          {weeklyOffs.length === 0 && preferences.length === 0 && <p className="muted">No weekly-off configuration yet.</p>}
        </div>
      </div>
    </>
  );
}

function HolidaysPanel({
  canManage,
  token,
  holidays,
  processes,
  overrides,
  onSubmit,
  runAction,
  processLabel,
}: {
  canManage: boolean;
  token: string;
  holidays: Holiday[];
  processes: ProcessChoice[];
  overrides: HolidayOverride[];
  onSubmit: (event: FormEvent<HTMLFormElement>, action: () => Promise<unknown>) => Promise<void>;
  runAction: (action: () => Promise<unknown>) => Promise<void>;
  processLabel: (processId: string) => string;
}) {
  const [selectedHolidayId, setSelectedHolidayId] = useState("");
  useEffect(() => {
    if (!selectedHolidayId && holidays.length > 0) setSelectedHolidayId(holidays[0].id);
  }, [holidays, selectedHolidayId]);
  return (
    <div className="management-columns">
      {canManage && (
        <form className="management-card management-form" onSubmit={(event) => void onSubmit(event, async () => {
          const form = new FormData(event.currentTarget);
          await apiRequest(token, "/api/scheduling/holidays", {
            method: "POST",
            body: { date: form.get("date"), name: form.get("name"), description: form.get("description") },
          });
        })}>
          <h2>Add public holiday</h2>
          <label>Date<input name="date" type="date" required /></label>
          <label>Name<input name="name" maxLength={120} required /></label>
          <label>Description<input name="description" maxLength={300} /></label>
          <button className="primary-button" type="submit">Add holiday</button>
        </form>
      )}
      <div className="management-card">
        <h2>Public holidays</h2>
        <div className="management-list">
          {holidays.map((holiday) => (
            <article className="management-list-row" key={holiday.id}>
              <div><strong>{holiday.name}</strong><span>{holiday.date} · {holiday.description}</span></div>
              {canManage && <button type="button" className="inline-action" onClick={() => {
                const date = window.prompt("Update holiday date (YYYY-MM-DD)", holiday.date);
                if (date === null) return;
                const name = window.prompt("Update holiday name", holiday.name);
                if (name === null || !name.trim()) return;
                const description = window.prompt("Update holiday description", holiday.description);
                if (description === null) return;
                void runAction(async () => apiRequest(token, `/api/scheduling/holidays/${holiday.id}`, {
                    method: "PUT",
                    body: { date, name, description },
                  }));
              }}>Edit</button>}
            </article>
          ))}
          {holidays.length === 0 && <p className="muted">No public holidays configured.</p>}
        </div>
      </div>
      {canManage && (
        <div className="management-card management-form">
          <h2>Process holiday override</h2>
          <p>Override holiday coverage for one process only.</p>
          <label>Holiday<select value={selectedHolidayId} onChange={(event) => setSelectedHolidayId(event.target.value)} required>
            {holidays.map((holiday) => <option value={holiday.id} key={holiday.id}>{holiday.date} · {holiday.name}</option>)}
          </select></label>
          <HolidayOverrideEditor
            token={token}
            processes={processes}
            holidayId={selectedHolidayId}
            overrides={overrides}
            onSubmit={onSubmit}
            processLabel={processLabel}
          />
        </div>
      )}
    </div>
  );
}

function HolidayOverrideEditor({
  token,
  processes,
  holidayId,
  overrides,
  onSubmit,
  processLabel,
}: {
  token: string;
  processes: ProcessChoice[];
  holidayId: string;
  overrides: HolidayOverride[];
  onSubmit: (event: FormEvent<HTMLFormElement>, action: () => Promise<unknown>) => Promise<void>;
  processLabel: (processId: string) => string;
}) {
  const [processId, setProcessId] = useState(processes[0]?.id ?? "");
  const existing = overrides.find((item) => item.holiday_id === holidayId && item.process_id === processId);
  return (
    <>
      <label>Brand process<select value={processId} onChange={(event) => setProcessId(event.target.value)}>
        {processes.map((process) => <option value={process.id} key={process.id}>{process.brand_name} · {process.process_name}</option>)}
      </select></label>
      <form key={`${holidayId}:${processId}:${existing?.requires_coverage ?? false}`} className="management-form" onSubmit={(event) => void onSubmit(event, async () => {
        const form = new FormData(event.currentTarget);
        await apiRequest(token, "/api/scheduling/holiday-overrides", {
          method: "PUT",
          body: {
            holiday_id: holidayId,
            process_id: processId,
            requires_coverage: form.get("requires_coverage") === "on",
            notes: form.get("notes"),
          },
        });
      })}>
        <label className="checkbox-label"><input name="requires_coverage" type="checkbox" defaultChecked={existing?.requires_coverage ?? false} /> Requires coverage on this holiday</label>
        <label>Notes<input name="notes" maxLength={300} defaultValue={existing?.notes ?? ""} /></label>
        <button className="primary-button" type="submit" disabled={!holidayId}>Save override</button>
      </form>
      <div className="management-list">
        {overrides.filter((item) => item.holiday_id === holidayId).map((item) => (
          <article className="management-list-row" key={item.id}>
            <div><strong>{processLabel(item.process_id)}</strong><span>{item.requires_coverage ? "Coverage required" : "Closed"} · {item.notes}</span></div>
          </article>
        ))}
      </div>
    </>
  );
}

function OperatingRulesPanel({
  canManage,
  token,
  processes,
  rules,
  onSubmit,
  processLabel,
}: {
  canManage: boolean;
  token: string;
  processes: ProcessChoice[];
  rules: OperatingRule[];
  onSubmit: (event: FormEvent<HTMLFormElement>, action: () => Promise<unknown>) => Promise<void>;
  processLabel: (processId: string) => string;
}) {
  const [editingRule, setEditingRule] = useState<OperatingRule | null>(null);
  return (
    <div className="management-columns">
      {canManage && (
        <form key={editingRule?.id ?? "new-rule"} className="management-card management-form" onSubmit={(event) => void onSubmit(event, async () => {
          const form = new FormData(event.currentTarget);
          await apiRequest(token, editingRule ? `/api/scheduling/operating-rules/${editingRule.id}` : "/api/scheduling/operating-rules", {
            method: editingRule ? "PUT" : "POST",
            body: {
              process_id: form.get("process_id"),
              day_of_week: Number(form.get("day_of_week")),
              shift_code: form.get("shift_code"),
              start_time: form.get("start_time"),
              end_time: form.get("end_time"),
              min_staff: Number(form.get("min_staff")),
              max_staff: form.get("max_staff") ? Number(form.get("max_staff")) : null,
              effective_from: form.get("effective_from"),
              effective_to: form.get("effective_to") || null,
              is_active: form.get("is_active") === "on",
            },
          });
          setEditingRule(null);
        })}>
          <h2>{editingRule ? "Edit operating rule" : "Brand-process operating rule"}</h2>
          <label>Brand process<ProcessSelect processes={processes} value={editingRule?.process_id} /></label>
          <label>Weekday<select name="day_of_week" defaultValue={editingRule?.day_of_week ?? 0}>{weekdays.map((day, i) => <option value={i} key={day}>{day}</option>)}</select></label>
          <label>Shift code<input name="shift_code" defaultValue={editingRule?.shift_code ?? "DAY"} maxLength={32} required /></label>
          <div className="form-pair">
            <label>Start<input name="start_time" type="time" defaultValue={editingRule?.start_time.slice(0, 5) ?? "09:00"} required /></label>
            <label>End<input name="end_time" type="time" defaultValue={editingRule?.end_time.slice(0, 5) ?? "17:00"} required /></label>
          </div>
          <div className="form-pair">
            <label>Minimum staff<input name="min_staff" type="number" min="0" defaultValue={editingRule?.min_staff ?? 1} required /></label>
            <label>Maximum staff<input name="max_staff" type="number" min="0" defaultValue={editingRule?.max_staff ?? ""} /></label>
          </div>
          <label>Effective from<input name="effective_from" type="date" defaultValue={editingRule?.effective_from ?? today} required /></label>
          <label>Effective to<input name="effective_to" type="date" defaultValue={editingRule?.effective_to ?? ""} /></label>
          <label className="checkbox-label"><input name="is_active" type="checkbox" defaultChecked={editingRule?.is_active ?? true} /> Active rule</label>
          <button className="primary-button" type="submit">{editingRule ? "Save rule" : "Add operating rule"}</button>
          {editingRule && <button className="secondary-button" type="button" onClick={() => setEditingRule(null)}>Cancel edit</button>}
        </form>
      )}
      <div className="management-card">
        <h2>Operating shifts</h2>
        <p>Schedules are maintained separately for each brand and process.</p>
        <div className="management-list">
          {rules.map((rule) => (
            <article className="management-list-row" key={rule.id}>
              <div><strong>{processLabel(rule.process_id)} · {weekdays[rule.day_of_week]}</strong>
                <span>{rule.shift_code} · {rule.start_time.slice(0, 5)}–{rule.end_time.slice(0, 5)} · min {rule.min_staff}{rule.max_staff === null ? "" : ` / max ${rule.max_staff}`}</span>
                <span>{rule.effective_from} – {rule.effective_to ?? "Ongoing"}</span>
              </div>
              <div className="management-row-actions">
                <span className={`status-pill ${rule.is_active ? "approved" : "neutral"}`}>{rule.is_active ? "Active" : "Inactive"}</span>
                {canManage && <button className="inline-action" type="button" onClick={() => setEditingRule(rule)}>Edit</button>}
              </div>
            </article>
          ))}
          {rules.length === 0 && <p className="muted">No operating shifts configured.</p>}
        </div>
      </div>
    </div>
  );
}

function AssignmentsPanel({
  canManage,
  token,
  employees,
  processes,
  assignments,
  onSubmit,
  runAction,
}: {
  canManage: boolean;
  token: string;
  employees: EmployeeChoice[];
  processes: ProcessChoice[];
  assignments: EmployeeAssignmentRecord[];
  onSubmit: (event: FormEvent<HTMLFormElement>, action: () => Promise<unknown>) => Promise<void>;
  runAction: (action: () => Promise<unknown>) => Promise<void>;
}) {
  const [editing, setEditing] = useState<EmployeeAssignmentRecord | null>(null);
  const [filterText, setFilterText] = useState("");
  const filtered = useMemo(() => {
    const q = filterText.trim().toLocaleLowerCase();
    if (!q) return assignments;
    return assignments.filter((item) => (
      item.employee_name.toLocaleLowerCase().includes(q)
      || item.brand_name.toLocaleLowerCase().includes(q)
      || item.process_name.toLocaleLowerCase().includes(q)
    ));
  }, [assignments, filterText]);

  return (
    <div className="management-columns">
      {canManage && (
        <form
          key={editing?.id ?? "new-assignment"}
          className="management-card management-form"
          onSubmit={(event) => void onSubmit(event, async () => {
            const form = new FormData(event.currentTarget);
            await apiRequest(
              token,
              editing ? `/api/schedules/assignments/${editing.id}` : "/api/schedules/assignments",
              {
                method: editing ? "PUT" : "POST",
                body: {
                  employee_id: form.get("employee_id"),
                  process_id: form.get("process_id"),
                  effective_from: form.get("effective_from"),
                  effective_to: form.get("effective_to") || null,
                  is_active: form.get("is_active") === "on",
                },
              },
            );
            setEditing(null);
          })}
        >
          <h2>{editing ? "Edit brand-process assignment" : "Assign employee to brand process"}</h2>
          <p>Grant or update an employee&apos;s eligibility to cover a brand and process.</p>
          <label>
            Employee
            <select name="employee_id" required defaultValue={editing?.employee_id ?? employees[0]?.id ?? ""}>
              {employees.map((employee) => (
                <option value={employee.id} key={employee.id}>
                  {employee.full_name} ({employee.email})
                </option>
              ))}
            </select>
          </label>
          <label>
            Brand process
            <ProcessSelect processes={processes} value={editing?.process_id} />
          </label>
          <div className="form-pair">
            <label>
              Effective from
              <input name="effective_from" type="date" defaultValue={editing?.effective_from ?? "2026-01-01"} required />
            </label>
            <label>
              Effective to
              <input name="effective_to" type="date" defaultValue={editing?.effective_to ?? ""} />
            </label>
          </div>
          <label className="checkbox-label">
            <input name="is_active" type="checkbox" defaultChecked={editing?.is_active ?? true} /> Active assignment
          </label>
          <button className="primary-button" type="submit" disabled={!employees.length || !processes.length}>
            {editing ? "Save assignment" : "Add assignment"}
          </button>
          {editing && (
            <button className="secondary-button" type="button" onClick={() => setEditing(null)}>
              Cancel edit
            </button>
          )}
        </form>
      )}
      <div className="management-card">
        <h2>Employee assignments ({filtered.length})</h2>
        <p>Employees can only be scheduled for processes where they hold an active assignment.</p>
        <div className="management-toolbar">
          <label>
            Filter assignments
            <input
              type="search"
              placeholder="Search employee, brand, or process…"
              value={filterText}
              onChange={(event) => setFilterText(event.target.value)}
            />
          </label>
        </div>
        <div className="management-list">
          {filtered.map((item) => (
            <article className="management-list-row" key={item.id}>
              <div>
                <strong>{item.employee_name} · {item.brand_name} ({item.process_name})</strong>
                <span>{item.effective_from} – {item.effective_to ?? "Ongoing"}</span>
              </div>
              <div className="management-row-actions">
                <span className={`status-pill ${item.is_active ? "approved" : "neutral"}`}>
                  {item.is_active ? "Active" : "Inactive"}
                </span>
                {canManage && (
                  <>
                    <button className="inline-action" type="button" onClick={() => setEditing(item)}>
                      Edit
                    </button>
                    <button
                      className="inline-action"
                      type="button"
                      onClick={() => void runAction(() => apiRequest(token, `/api/schedules/assignments/${item.id}`, { method: "DELETE" }))}
                    >
                      Remove
                    </button>
                  </>
                )}
              </div>
            </article>
          ))}
          {filtered.length === 0 && <p className="muted">No assignments match your filter.</p>}
        </div>
      </div>
    </div>
  );
}

function OrganizationPanel({
  token,
  employees,
  pods,
  brands,
  processes,
  onSubmit,
}: {
  token: string;
  employees: EmployeeChoice[];
  pods: PodChoice[];
  brands: BrandRecord[];
  processes: ProcessChoice[];
  onSubmit: (event: FormEvent<HTMLFormElement>, action: () => Promise<unknown>) => Promise<void>;
}) {
  const eligibleLeads = employees.filter(
    (employee) => employee.role === "EMPLOYEE",
  );

  return (
    <div className="management-columns">
      <div className="management-card">
        <form
          className="management-form"
          onSubmit={(event) => void onSubmit(event, async () => {
            const form = new FormData(event.currentTarget);
            const target = event.currentTarget;
            await apiRequest(token, "/api/scheduling/brands", {
              method: "POST",
              body: {
                code: form.get("code"),
                name: form.get("name"),
                client_name: form.get("client_name"),
              },
            });
            target.reset();
          })}
        >
          <h2>Add brand</h2>
          <p>Register a new D2C brand so processes, calendars, and staff can be configured.</p>
          <div className="form-pair">
            <label>Brand code<input name="code" placeholder="SOLARIS" maxLength={32} required /></label>
            <label>Brand name<input name="name" placeholder="Solaris Botanicals" maxLength={120} required /></label>
          </div>
          <label>Client name<input name="client_name" placeholder="Solaris Botanicals Ltd." maxLength={120} /></label>
          <button className="primary-button" type="submit">Create brand</button>
        </form>

        <form
          className="management-form"
          style={{ marginTop: "20px", paddingTop: "18px", borderTop: "1px solid var(--border-subtle)" }}
          onSubmit={(event) => void onSubmit(event, async () => {
            const form = new FormData(event.currentTarget);
            const target = event.currentTarget;
            await apiRequest(token, "/api/scheduling/processes", {
              method: "POST",
              body: {
                brand_id: form.get("brand_id"),
                code: form.get("code"),
                name: form.get("name"),
                description: form.get("description"),
              },
            });
            target.reset();
          })}
        >
          <h2>Add process to brand</h2>
          <label>
            Brand
            <select name="brand_id" required defaultValue={brands[0]?.id ?? ""}>
              {brands.map((brand) => (
                <option value={brand.id} key={brand.id}>{brand.name} ({brand.code})</option>
              ))}
            </select>
          </label>
          <div className="form-pair">
            <label>Process code<input name="code" placeholder="ACC" maxLength={32} required /></label>
            <label>Process name<input name="name" placeholder="Abandoned Cart Conversions" maxLength={120} required /></label>
          </div>
          <label>Description<input name="description" placeholder="Process scope and SLA" maxLength={500} /></label>
          <button className="primary-button" type="submit" disabled={!brands.length}>Create process</button>
        </form>

        <form
          className="management-form"
          style={{ marginTop: "20px", paddingTop: "18px", borderTop: "1px solid var(--border-subtle)" }}
          onSubmit={(event) => void onSubmit(event, async () => {
            const form = new FormData(event.currentTarget);
            const target = event.currentTarget;
            await apiRequest(token, "/api/pods", {
              method: "POST",
              body: {
                code: form.get("code"),
                name: form.get("name"),
                lead_employee_id: form.get("lead_employee_id"),
              },
            });
            target.reset();
          })}
        >
          <h2>Add operational pod</h2>
          <p>Creates a new pod and promotes the selected employee to lead it.</p>
          <div className="form-pair">
            <label>Pod code<input name="code" placeholder="POD-06" maxLength={32} required /></label>
            <label>Pod name<input name="name" placeholder="Horizon Pod" maxLength={120} required /></label>
          </div>
          <label>
            Pod lead
            <select name="lead_employee_id" required defaultValue={eligibleLeads[0]?.id ?? ""}>
              {eligibleLeads.map((employee) => (
                <option value={employee.id} key={employee.id}>{employee.full_name} ({employee.email})</option>
              ))}
            </select>
          </label>
          <button className="primary-button" type="submit" disabled={!eligibleLeads.length}>Create pod</button>
        </form>
      </div>

      <div className="management-card">
        <h2>Operational pods ({pods.length})</h2>
        <div className="management-list">
          {pods.map((pod) => (
            <article className="management-list-row" key={pod.id}>
              <div>
                <strong>{pod.name} ({pod.code})</strong>
                <span>{pod.member_count} members</span>
              </div>
              <span className="status-pill approved">Active</span>
            </article>
          ))}
        </div>

        <h3 style={{ marginTop: "20px" }}>Brands &amp; processes ({brands.length} brands · {processes.length} processes)</h3>
        <div className="management-list">
          {brands.map((brand) => {
            const brandProcesses = processes.filter((process) => process.brand_id === brand.id);
            return (
              <article className="management-list-row" key={brand.id}>
                <div>
                  <strong>{brand.name} ({brand.code})</strong>
                  <span>
                    {brandProcesses.length
                      ? brandProcesses.map((process) => process.process_name).join(", ")
                      : "No processes configured yet"}
                  </span>
                </div>
                <span className="status-pill neutral">{brandProcesses.length} processes</span>
              </article>
            );
          })}
        </div>
      </div>
    </div>
  );
}

export default SchedulingManagement;
