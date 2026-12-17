import { useCallback, useEffect, useMemo, useState, type FormEvent } from "react";
import {
  apiRequest,
  type CurrentUser,
  type EmployeeRecord,
  type PodChoice,
} from "./api";

type Props = {
  token: string;
  user: CurrentUser;
};

type EmployeeForm = {
  full_name: string;
  email: string;
  pod_id: string;
  password: string;
};

const emptyForm: EmployeeForm = {
  full_name: "",
  email: "",
  pod_id: "",
  password: "",
};

function EmployeeManagement({ token, user }: Props) {
  const canManage = user.role === "ADMIN" || user.role === "OPERATIONS_MANAGER";
  const [employees, setEmployees] = useState<EmployeeRecord[]>([]);
  const [pods, setPods] = useState<PodChoice[]>([]);
  const [includeInactive, setIncludeInactive] = useState(false);
  const [search, setSearch] = useState("");
  const [isLoading, setIsLoading] = useState(true);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [showForm, setShowForm] = useState(false);
  const [editingEmployee, setEditingEmployee] = useState<EmployeeRecord | null>(null);
  const [form, setForm] = useState<EmployeeForm>(emptyForm);
  const [isSaving, setIsSaving] = useState(false);

  const loadData = useCallback(async () => {
    setIsLoading(true);
    setError("");
    try {
      const employeeRows = await apiRequest<EmployeeRecord[]>(
        token,
        `/api/employees?include_inactive=${includeInactive}`,
      );
      setEmployees(employeeRows ?? []);
      if (canManage) {
        const podRows = await apiRequest<PodChoice[]>(token, "/api/pods");
        setPods(podRows ?? []);
      } else {
        setPods([]);
      }
    } catch (requestError) {
      setError(requestError instanceof Error ? requestError.message : "Unable to load employees");
    } finally {
      setIsLoading(false);
    }
  }, [canManage, includeInactive, token]);

  useEffect(() => {
    void loadData();
  }, [loadData]);

  const filteredEmployees = useMemo(() => {
    const query = search.trim().toLocaleLowerCase();
    if (!query) return employees;
    return employees.filter((employee) => (
      employee.full_name.toLocaleLowerCase().includes(query)
      || employee.email.toLocaleLowerCase().includes(query)
      || employee.pod_name.toLocaleLowerCase().includes(query)
    ));
  }, [employees, search]);

  const startCreate = () => {
    setEditingEmployee(null);
    setForm({ ...emptyForm, pod_id: pods[0]?.id ?? "" });
    setShowForm(true);
    setError("");
    setNotice("");
  };

  const startEdit = (employee: EmployeeRecord) => {
    setEditingEmployee(employee);
    setForm({
      full_name: employee.full_name,
      email: employee.email,
      pod_id: employee.pod_id,
      password: "",
    });
    setShowForm(true);
    setError("");
    setNotice("");
  };

  const closeForm = () => {
    setShowForm(false);
    setEditingEmployee(null);
    setForm(emptyForm);
  };

  const saveEmployee = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    setError("");
    setNotice("");
    setIsSaving(true);
    try {
      const body = editingEmployee
        ? {
            full_name: form.full_name,
            email: form.email,
            pod_id: form.pod_id,
          }
        : form;
      await apiRequest<EmployeeRecord>(
        token,
        editingEmployee ? `/api/employees/${editingEmployee.id}` : "/api/employees",
        { method: editingEmployee ? "PATCH" : "POST", body },
      );
      closeForm();
      await loadData();
      setNotice(editingEmployee ? "Employee details updated." : "Employee added.");
    } catch (requestError) {
      setError(requestError instanceof Error ? requestError.message : "Unable to save employee");
    } finally {
      setIsSaving(false);
    }
  };

  const setEmployeeActive = async (employee: EmployeeRecord, isActive: boolean) => {
    if (!isActive && !window.confirm(
      `Deactivate ${employee.full_name}? Their roster and leave history will be kept.`,
    )) {
      return;
    }
    setError("");
    setNotice("");
    try {
      await apiRequest<EmployeeRecord>(token, `/api/employees/${employee.id}`, {
        method: "PATCH",
        body: { is_active: isActive },
      });
      await loadData();
      setNotice(isActive ? "Employee reactivated." : "Employee deactivated.");
    } catch (requestError) {
      setError(requestError instanceof Error ? requestError.message : "Unable to update employee status");
    }
  };

  return (
    <section className="management-page employee-management">
      <div className="management-heading">
        <div>
          <div className="eyebrow">PEOPLE</div>
          <h1>Employees</h1>
          <p>
            {canManage
              ? "View and manage employee details and access."
              : "Employees in your accessible team."}
          </p>
        </div>
        {canManage && (
          <button className="primary-button" type="button" onClick={startCreate}>
            Add employee <span>+</span>
          </button>
        )}
      </div>

      {error && <div className="error-message" role="alert">{error}</div>}
      {notice && <div className="employee-notice" role="status">{notice}</div>}

      {showForm && canManage && (
        <section className="management-card employee-form-card">
          <div className="employee-form-heading">
            <h2>{editingEmployee ? "Edit employee" : "Add employee"}</h2>
            <button className="secondary-button" type="button" onClick={closeForm}>Cancel</button>
          </div>
          <form className="management-form employee-form-grid" onSubmit={(event) => void saveEmployee(event)}>
            <label>
              Full name
              <input
                autoComplete="name"
                required
                maxLength={120}
                value={form.full_name}
                onChange={(event) => setForm({ ...form, full_name: event.target.value })}
              />
            </label>
            <label>
              Work email
              <input
                autoComplete="email"
                type="email"
                required
                maxLength={320}
                value={form.email}
                onChange={(event) => setForm({ ...form, email: event.target.value })}
              />
            </label>
            <label>
              Pod
              <select
                required
                value={form.pod_id}
                disabled={editingEmployee?.role === "POD_LEAD"}
                onChange={(event) => setForm({ ...form, pod_id: event.target.value })}
              >
                <option value="" disabled>Select a pod</option>
                {pods.map((pod) => <option value={pod.id} key={pod.id}>{pod.name}</option>)}
              </select>
            </label>
            {!editingEmployee && (
              <label>
                Temporary password
                <input
                  autoComplete="new-password"
                  type="password"
                  required
                  minLength={12}
                  maxLength={128}
                  value={form.password}
                  onChange={(event) => setForm({ ...form, password: event.target.value })}
                />
              </label>
            )}
            {editingEmployee?.role === "POD_LEAD" && (
              <p className="employee-form-note">A pod lead must remain in their assigned pod.</p>
            )}
            <div className="employee-form-actions">
              <button className="primary-button" type="submit" disabled={isSaving || !pods.length}>
                {isSaving ? "Saving…" : editingEmployee ? "Save changes" : "Add employee"}
              </button>
            </div>
          </form>
        </section>
      )}

      <section className="management-card employee-directory">
        <div className="management-toolbar employee-directory-toolbar">
          <label>
            Search employees
            <input
              type="search"
              value={search}
              onChange={(event) => setSearch(event.target.value)}
              placeholder="Name, email, or pod"
            />
          </label>
          {canManage && (
            <label className="checkbox-label employee-inactive-toggle">
              <input
                type="checkbox"
                checked={includeInactive}
                onChange={(event) => setIncludeInactive(event.target.checked)}
              />
              Show inactive
            </label>
          )}
        </div>

        <div className="reporting-table-wrap employee-table-wrap">
          <table className="reporting-table employee-table">
            <thead>
              <tr>
                <th scope="col">Employee</th>
                <th scope="col">Role</th>
                <th scope="col">Pod</th>
                <th scope="col">Status</th>
                {canManage && <th scope="col">Actions</th>}
              </tr>
            </thead>
            <tbody>
              {filteredEmployees.map((employee) => (
                <tr key={employee.id}>
                  <td>
                    <strong>{employee.full_name}</strong>
                    <span>{employee.email}</span>
                  </td>
                  <td>{employee.role.replaceAll("_", " ")}</td>
                  <td>{employee.pod_name}</td>
                  <td>
                    <span className={`employee-status ${employee.is_active ? "active" : "inactive"}`}>
                      {employee.is_active ? "Active" : "Inactive"}
                    </span>
                  </td>
                  {canManage && (
                    <td>
                      <div className="employee-row-actions">
                        <button className="inline-action" type="button" onClick={() => startEdit(employee)}>
                          Edit
                        </button>
                        <button
                          className="inline-action"
                          type="button"
                          onClick={() => void setEmployeeActive(employee, !employee.is_active)}
                        >
                          {employee.is_active ? "Deactivate" : "Reactivate"}
                        </button>
                      </div>
                    </td>
                  )}
                </tr>
              ))}
              {!isLoading && filteredEmployees.length === 0 && (
                <tr>
                  <td colSpan={canManage ? 5 : 4} className="employee-empty">
                    {search ? "No employees match your search." : "No employees to display."}
                  </td>
                </tr>
              )}
              {isLoading && (
                <tr>
                  <td colSpan={canManage ? 5 : 4} className="employee-empty">Loading employees…</td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
        <p className="employee-count">{filteredEmployees.length} employees</p>
      </section>
    </section>
  );
}

export default EmployeeManagement;
