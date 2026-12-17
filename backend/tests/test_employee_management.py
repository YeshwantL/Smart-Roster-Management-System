from uuid import uuid4


def _token(client, email: str, password: str) -> str:
    response = client.post(
        "/api/auth/login", json={"email": email, "password": password}
    )
    assert response.status_code == 200
    return response.json()["access_token"]


def _headers(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def test_manager_can_create_edit_deactivate_and_reactivate_employee(client) -> None:
    manager_headers = _headers(
        _token(client, "admin@datastraw.test", "DemoAdmin!234")
    )
    pods = client.get("/api/pods", headers=manager_headers)
    assert pods.status_code == 200
    pod_id = pods.json()[0]["id"]
    email = f"new-{uuid4().hex}@example.test"
    payload = {
        "full_name": " New Employee ",
        "email": email.upper(),
        "password": "Temporary!Pass123",
        "pod_id": pod_id,
        "role": "ADMIN",
    }

    created = client.post("/api/employees", headers=manager_headers, json=payload)
    assert created.status_code == 201
    employee = created.json()
    assert employee["full_name"] == "New Employee"
    assert employee["email"] == email
    assert employee["role"] == "EMPLOYEE"
    assert employee["is_active"] is True
    assert employee["pod_name"] == pods.json()[0]["name"]

    duplicate = client.post("/api/employees", headers=manager_headers, json=payload)
    assert duplicate.status_code == 409

    updated = client.patch(
        f"/api/employees/{employee['id']}",
        headers=manager_headers,
        json={"full_name": "Updated Employee"},
    )
    assert updated.status_code == 200
    assert updated.json()["full_name"] == "Updated Employee"

    deactivated = client.patch(
        f"/api/employees/{employee['id']}",
        headers=manager_headers,
        json={"is_active": False},
    )
    assert deactivated.status_code == 200
    assert deactivated.json()["is_active"] is False
    assert client.post(
        "/api/auth/login",
        json={"email": email, "password": payload["password"]},
    ).status_code == 401

    active_rows = client.get("/api/employees", headers=manager_headers).json()
    assert all(row["id"] != employee["id"] for row in active_rows)
    inactive_rows = client.get(
        "/api/employees?include_inactive=true", headers=manager_headers
    ).json()
    assert any(row["id"] == employee["id"] and not row["is_active"] for row in inactive_rows)

    reactivated = client.patch(
        f"/api/employees/{employee['id']}",
        headers=manager_headers,
        json={"is_active": True},
    )
    assert reactivated.status_code == 200
    assert reactivated.json()["is_active"] is True
    assert client.post(
        "/api/auth/login",
        json={"email": email, "password": payload["password"]},
    ).status_code == 200


def test_employee_directory_is_scoped_and_write_access_is_manager_only(client) -> None:
    employee_headers = _headers(
        _token(client, "employee01@datastraw.test", "DemoEmployee!234")
    )
    own_rows = client.get("/api/employees", headers=employee_headers)
    assert own_rows.status_code == 200
    assert len(own_rows.json()) == 1
    assert own_rows.json()[0]["email"] == "employee01@datastraw.test"

    assert client.get(
        "/api/employees?include_inactive=true", headers=employee_headers
    ).status_code == 403
    assert client.post(
        "/api/employees",
        headers=employee_headers,
        json={
            "full_name": "Not Allowed",
            "email": f"denied-{uuid4().hex}@example.test",
            "password": "Temporary!Pass123",
            "pod_id": own_rows.json()[0]["pod_id"],
        },
    ).status_code == 403


def test_managers_cannot_deactivate_themselves_or_a_pod_lead(client) -> None:
    manager_headers = _headers(
        _token(client, "admin@datastraw.test", "DemoAdmin!234")
    )
    manager = client.get("/api/auth/me", headers=manager_headers).json()
    self_deactivation = client.patch(
        f"/api/employees/{manager['id']}",
        headers=manager_headers,
        json={"is_active": False},
    )
    assert self_deactivation.status_code == 409

    pod_lead_headers = _headers(
        _token(client, "lead-01@datastraw.test", "DemoLead!234")
    )
    pod_lead = client.get("/api/auth/me", headers=pod_lead_headers).json()
    lead_deactivation = client.patch(
        f"/api/employees/{pod_lead['id']}",
        headers=manager_headers,
        json={"is_active": False},
    )
    assert lead_deactivation.status_code == 409
    operations_headers = _headers(
        _token(client, "operations@datastraw.test", "DemoOps!234")
    )
    operations_lead_deactivation = client.patch(
        f"/api/employees/{pod_lead['id']}",
        headers=operations_headers,
        json={"is_active": False},
    )
    assert operations_lead_deactivation.status_code == 409


def test_employee_directory_is_pod_scoped_and_operations_manager_cannot_edit_admin(
    client,
) -> None:
    lead_headers = _headers(
        _token(client, "lead-01@datastraw.test", "DemoLead!234")
    )
    own_rows = client.get("/api/employees", headers=lead_headers)
    assert own_rows.status_code == 200
    own_pod_ids = {row["pod_id"] for row in own_rows.json()}
    assert len(own_pod_ids) == 1
    assert all(
        row["email"] != "employee02@datastraw.test" for row in own_rows.json()
    )

    operations_headers = _headers(
        _token(client, "operations@datastraw.test", "DemoOps!234")
    )
    admin_headers = _headers(_token(client, "admin@datastraw.test", "DemoAdmin!234"))
    admin = client.get("/api/auth/me", headers=admin_headers).json()
    admin_edit = client.patch(
        f"/api/employees/{admin['id']}",
        headers=operations_headers,
        json={"full_name": "Unauthorized administrator edit"},
    )
    assert admin_edit.status_code == 403

    employee = own_rows.json()[0]
    assert client.patch(
        f"/api/employees/{employee['id']}",
        headers=lead_headers,
        json={"full_name": "Unauthorized pod lead edit"},
    ).status_code == 403
    assert client.post(
        "/api/employees",
        headers=lead_headers,
        json={
            "full_name": "Unauthorized pod lead create",
            "email": f"lead-denied-{uuid4().hex}@example.test",
            "password": "Temporary!Pass123",
            "pod_id": employee["pod_id"],
        },
    ).status_code == 403


def test_employee_update_rejects_duplicate_email_and_pod_lead_move(client) -> None:
    admin_headers = _headers(_token(client, "admin@datastraw.test", "DemoAdmin!234"))
    employees = client.get("/api/employees", headers=admin_headers)
    assert employees.status_code == 200
    current = next(
        row for row in employees.json() if row["email"] == "employee01@datastraw.test"
    )
    duplicate_email = client.patch(
        f"/api/employees/{current['id']}",
        headers=admin_headers,
        json={"email": "employee02@datastraw.test"},
    )
    assert duplicate_email.status_code == 409

    lead = client.get(
        "/api/auth/me",
        headers=_headers(_token(client, "lead-01@datastraw.test", "DemoLead!234")),
    ).json()
    pods = client.get("/api/pods", headers=admin_headers).json()
    other_pod_id = next(pod["id"] for pod in pods if pod["id"] != lead["pod_id"])
    move_lead = client.patch(
        f"/api/employees/{lead['id']}",
        headers=admin_headers,
        json={"pod_id": other_pod_id},
    )
    assert move_lead.status_code == 409


def test_operations_manager_can_manage_non_admin_employee_records(client) -> None:
    operations_headers = _headers(
        _token(client, "operations@datastraw.test", "DemoOps!234")
    )
    pods = client.get("/api/pods", headers=operations_headers)
    assert pods.status_code == 200
    email = f"operations-created-{uuid4().hex}@example.test"
    created = client.post(
        "/api/employees",
        headers=operations_headers,
        json={
            "full_name": "Operations Created Employee",
            "email": email,
            "password": "Temporary!Pass123",
            "pod_id": pods.json()[0]["id"],
        },
    )
    assert created.status_code == 201
    employee_id = created.json()["id"]

    updated = client.patch(
        f"/api/employees/{employee_id}",
        headers=operations_headers,
        json={"full_name": "Operations Updated Employee"},
    )
    assert updated.status_code == 200
    assert updated.json()["full_name"] == "Operations Updated Employee"
