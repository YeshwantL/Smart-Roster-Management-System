from datetime import date


def _token(client, email: str, password: str) -> str:
    response = client.post(
        "/api/auth/login", json={"email": email, "password": password}
    )
    assert response.status_code == 200
    return response.json()["access_token"]


def _headers(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def _process_id(client, headers: dict[str, str], brand_code: str, process_code: str) -> str:
    response = client.get("/api/scheduling/processes", headers=headers)
    assert response.status_code == 200
    return next(
        row["id"]
        for row in response.json()
        if row["brand_code"] == brand_code and row["process_code"] == process_code
    )


def _employee_id(client, headers: dict[str, str], email: str) -> str:
    response = client.get("/api/schedules/employees", headers=headers)
    assert response.status_code == 200
    return next(row["id"] for row in response.json() if row["email"] == email)


def test_sunday_operation_and_process_specific_holiday_calendars(client) -> None:
    token = _token(client, "admin@datastraw.test", "DemoAdmin!234")
    headers = _headers(token)
    support_id = _process_id(client, headers, "JUNIPER", "SUPPORT")
    claims_id = _process_id(client, headers, "JUNIPER", "CLAIMS")

    sunday = client.get(
        "/api/scheduling/operating-day",
        params={"process_id": support_id, "date": "2027-01-03"},
        headers=headers,
    )
    assert sunday.status_code == 200
    assert sunday.json()["is_public_holiday"] is False
    assert sunday.json()["requires_coverage"] is True
    assert [rule["day_of_week"] for rule in sunday.json()["shifts"]] == [6]

    support_holiday = client.get(
        "/api/scheduling/operating-day",
        params={"process_id": support_id, "date": "2026-12-25"},
        headers=headers,
    )
    claims_holiday = client.get(
        "/api/scheduling/operating-day",
        params={"process_id": claims_id, "date": "2026-12-25"},
        headers=headers,
    )
    assert support_holiday.status_code == claims_holiday.status_code == 200
    assert support_holiday.json()["requires_coverage"] is True
    assert support_holiday.json()["public_holiday_policy"] == "CLOSED"
    assert support_holiday.json()["shifts"]
    assert claims_holiday.json()["requires_coverage"] is False
    assert claims_holiday.json()["shifts"] == []

    monday_support = client.get(
        "/api/scheduling/operating-day",
        params={"process_id": support_id, "date": "2027-01-04"},
        headers=headers,
    ).json()
    monday_claims = client.get(
        "/api/scheduling/operating-day",
        params={"process_id": claims_id, "date": "2027-01-04"},
        headers=headers,
    ).json()
    assert monday_support["shifts"][0]["min_staff"] != monday_claims["shifts"][0]["min_staff"]


def test_weekly_off_preferences_exceptions_and_assignment_validation(client) -> None:
    admin_headers = _headers(_token(client, "admin@datastraw.test", "DemoAdmin!234"))
    employee_id = _employee_id(
        client, admin_headers, "employee01@datastraw.test"
    )
    support_id = _process_id(client, admin_headers, "JUNIPER", "SUPPORT")
    unassigned_process_id = _process_id(client, admin_headers, "HARBOR", "SUPPORT")

    weekly_off = {
        "employee_id": employee_id,
        "day_of_week": 2,
        "effective_from": "2028-01-01",
        "effective_to": None,
        "is_active": True,
    }
    created_off = client.post(
        "/api/schedules/weekly-offs", json=weekly_off, headers=admin_headers
    )
    assert created_off.status_code == 201
    duplicate_off = client.post(
        "/api/schedules/weekly-offs", json=weekly_off, headers=admin_headers
    )
    assert duplicate_off.status_code == 409

    preferences = client.put(
        f"/api/schedules/weekly-off-preferences/{employee_id}",
        headers=admin_headers,
        json={
            "preferences": [
                {"day_of_week": 2, "preference_rank": 1},
                {"day_of_week": 4, "preference_rank": 2},
            ]
        },
    )
    assert preferences.status_code == 200
    assert [item["preference_rank"] for item in preferences.json()] == [1, 2]

    availability_payload = {
        "employee_id": employee_id,
        "day_of_week": 5,
        "start_time": "09:00",
        "end_time": "12:00",
        "is_available": True,
    }
    availability = client.post(
        "/api/schedules/availability",
        json=availability_payload,
        headers=admin_headers,
    )
    assert availability.status_code == 201
    overlapping_availability = client.post(
        "/api/schedules/availability",
        json={**availability_payload, "start_time": "11:00", "end_time": "13:00"},
        headers=admin_headers,
    )
    assert overlapping_availability.status_code == 409

    exception_payload = {
        "employee_id": employee_id,
        "process_id": support_id,
        "exception_date": "2028-04-04",
        "start_time": None,
        "end_time": None,
        "is_available": False,
        "reason": "Personal day",
    }
    created_exception = client.post(
        "/api/schedules/exceptions",
        json=exception_payload,
        headers=admin_headers,
    )
    assert created_exception.status_code == 201
    overlapping_exception = client.post(
        "/api/schedules/exceptions",
        json={
            **exception_payload,
            "start_time": "09:00",
            "end_time": "12:00",
        },
        headers=admin_headers,
    )
    assert overlapping_exception.status_code == 409
    cross_process_overlap = client.post(
        "/api/schedules/exceptions",
        headers=admin_headers,
        json={**exception_payload, "process_id": None},
    )
    assert cross_process_overlap.status_code == 409

    invalid_assignment = client.post(
        "/api/schedules/exceptions",
        headers=admin_headers,
        json={**exception_payload, "process_id": unassigned_process_id},
    )
    assert invalid_assignment.status_code == 422


def test_leave_validation_approval_overlap_and_rejected_resubmission(client) -> None:
    admin_headers = _headers(_token(client, "admin@datastraw.test", "DemoAdmin!234"))
    employee_id = _employee_id(
        client, admin_headers, "employee02@datastraw.test"
    )
    invalid_range = client.post(
        "/api/leaves",
        headers=admin_headers,
        json={
            "employee_id": employee_id,
            "start_date": "2028-05-04",
            "end_date": "2028-05-03",
            "leave_type": "PLANNED",
        },
    )
    assert invalid_range.status_code == 422

    request_payload = {
        "employee_id": employee_id,
        "start_date": "2028-05-01",
        "end_date": "2028-05-03",
        "leave_type": "PLANNED",
        "reason": "Assessment test",
    }
    request = client.post("/api/leaves", headers=admin_headers, json=request_payload)
    assert request.status_code == 201
    leave_id = request.json()["id"]

    overlap = client.post(
        "/api/leaves",
        headers=admin_headers,
        json={**request_payload, "start_date": "2028-05-03", "end_date": "2028-05-05"},
    )
    assert overlap.status_code == 409

    decision = client.post(
        f"/api/leaves/{leave_id}/decision",
        headers=admin_headers,
        json={"approved": True, "comment": "Approved for test"},
    )
    assert decision.status_code == 200
    assert decision.json()["status"] == "APPROVED"
    approved_overlap = client.post(
        "/api/leaves",
        headers=admin_headers,
        json={**request_payload, "start_date": "2028-05-02", "end_date": "2028-05-02"},
    )
    assert approved_overlap.status_code == 409

    rejected_payload = {
        **request_payload,
        "employee_id": _employee_id(
            client, admin_headers, "employee03@datastraw.test"
        ),
        "start_date": "2028-06-10",
        "end_date": "2028-06-10",
    }
    rejected_request = client.post(
        "/api/leaves", headers=admin_headers, json=rejected_payload
    )
    assert rejected_request.status_code == 201
    rejected = client.post(
        f"/api/leaves/{rejected_request.json()['id']}/decision",
        headers=admin_headers,
        json={"approved": False, "comment": "Please resubmit later"},
    )
    assert rejected.status_code == 200
    assert rejected.json()["status"] == "REJECTED"
    resubmitted = client.post(
        "/api/leaves", headers=admin_headers, json=rejected_payload
    )
    assert resubmitted.status_code == 201


def test_employee_leave_requests_are_self_scoped_and_record_the_creator(client) -> None:
    employee_headers = _headers(
        _token(client, "employee01@datastraw.test", "DemoEmployee!234")
    )
    employee = client.get("/api/auth/me", headers=employee_headers).json()
    admin_headers = _headers(_token(client, "admin@datastraw.test", "DemoAdmin!234"))
    other_employee_id = _employee_id(
        client, admin_headers, "employee02@datastraw.test"
    )

    own_request = client.post(
        "/api/leaves",
        headers=employee_headers,
        json={
            "start_date": "2043-01-01",
            "end_date": "2043-01-01",
            "leave_type": "PLANNED",
            "reason": "Employee self-service",
            "created_by_employee_id": other_employee_id,
        },
    )
    assert own_request.status_code == 201
    assert own_request.json()["employee_id"] == employee["id"]
    assert own_request.json()["created_by_employee_id"] == employee["id"]

    impersonation_attempt = client.post(
        "/api/leaves",
        headers=employee_headers,
        json={
            "employee_id": other_employee_id,
            "start_date": "2043-01-02",
            "end_date": "2043-01-02",
            "leave_type": "PLANNED",
        },
    )
    assert impersonation_attempt.status_code == 403


def test_pod_lead_leave_creation_is_limited_to_their_pod(client) -> None:
    pod_lead_headers = _headers(
        _token(client, "lead-01@datastraw.test", "DemoLead!234")
    )
    pod_lead = client.get("/api/auth/me", headers=pod_lead_headers).json()
    manager_headers = _headers(
        _token(client, "admin@datastraw.test", "DemoAdmin!234")
    )
    employees = client.get(
        "/api/schedules/employees", headers=manager_headers
    ).json()
    in_pod_employee = next(
        employee
        for employee in employees
        if employee["pod_id"] == pod_lead["pod_id"]
        and employee["id"] != pod_lead["id"]
    )
    other_pod_employee = next(
        employee for employee in employees if employee["pod_id"] != pod_lead["pod_id"]
    )

    created = client.post(
        "/api/leaves",
        headers=pod_lead_headers,
        json={
            "employee_id": in_pod_employee["id"],
            "start_date": "2043-02-01",
            "end_date": "2043-02-01",
            "leave_type": "PLANNED",
            "reason": "Pod Lead administrative request",
            "created_by_employee_id": other_pod_employee["id"],
        },
    )
    assert created.status_code == 201
    assert created.json()["employee_id"] == in_pod_employee["id"]
    assert created.json()["created_by_employee_id"] == pod_lead["id"]

    missing_target = client.post(
        "/api/leaves",
        headers=pod_lead_headers,
        json={
            "start_date": "2043-02-02",
            "end_date": "2043-02-02",
            "leave_type": "PLANNED",
        },
    )
    assert missing_target.status_code == 422

    cross_pod_attempt = client.post(
        "/api/leaves",
        headers=pod_lead_headers,
        json={
            "employee_id": other_pod_employee["id"],
            "start_date": "2043-02-03",
            "end_date": "2043-02-03",
            "leave_type": "PLANNED",
        },
    )
    assert cross_pod_attempt.status_code == 403


def test_operations_manager_and_admin_can_create_leave_for_any_employee(client) -> None:
    admin_headers = _headers(_token(client, "admin@datastraw.test", "DemoAdmin!234"))
    employee = client.get(
        "/api/schedules/employees", headers=admin_headers
    ).json()[0]

    for index, (email, password) in enumerate(
        [
            ("operations@datastraw.test", "DemoOps!234"),
            ("admin@datastraw.test", "DemoAdmin!234"),
        ]
    ):
        actor_headers = _headers(_token(client, email, password))
        actor = client.get("/api/auth/me", headers=actor_headers).json()
        created = client.post(
            "/api/leaves",
            headers=actor_headers,
            json={
                "employee_id": employee["id"],
                "start_date": f"2043-03-0{index + 1}",
                "end_date": f"2043-03-0{index + 1}",
                "leave_type": "PLANNED",
                "reason": "Organization-wide administrative request",
                "created_by_employee_id": employee["id"],
            },
        )
        assert created.status_code == 201
        assert created.json()["employee_id"] == employee["id"]
        assert created.json()["created_by_employee_id"] == actor["id"]

    missing_target = client.post(
        "/api/leaves",
        headers=_headers(_token(client, "operations@datastraw.test", "DemoOps!234")),
        json={
            "start_date": "2043-03-03",
            "end_date": "2043-03-03",
            "leave_type": "PLANNED",
        },
    )
    assert missing_target.status_code == 422


def test_schedule_employee_choices_follow_role_visibility(client) -> None:
    admin_headers = _headers(_token(client, "admin@datastraw.test", "DemoAdmin!234"))
    admin_rows = client.get(
        "/api/schedules/employees", headers=admin_headers
    ).json()
    admin_ids = {row["id"] for row in admin_rows}
    assert len({row["pod_id"] for row in admin_rows}) > 1

    operations_headers = _headers(
        _token(client, "operations@datastraw.test", "DemoOps!234")
    )
    operations_rows = client.get(
        "/api/schedules/employees", headers=operations_headers
    ).json()
    assert {row["id"] for row in operations_rows} == admin_ids

    lead_headers = _headers(_token(client, "lead-01@datastraw.test", "DemoLead!234"))
    lead = client.get("/api/auth/me", headers=lead_headers).json()
    lead_rows = client.get("/api/schedules/employees", headers=lead_headers).json()
    assert lead_rows
    assert all(row["pod_id"] == lead["pod_id"] for row in lead_rows)
    assert {row["id"] for row in lead_rows}.issubset(admin_ids)

    employee_headers = _headers(
        _token(client, "employee01@datastraw.test", "DemoEmployee!234")
    )
    employee = client.get("/api/auth/me", headers=employee_headers).json()
    employee_rows = client.get(
        "/api/schedules/employees", headers=employee_headers
    ).json()
    assert [row["id"] for row in employee_rows] == [employee["id"]]


def test_management_roles_and_employee_comp_off_records(client) -> None:
    employee_headers = _headers(
        _token(client, "employee01@datastraw.test", "DemoEmployee!234")
    )
    denied = client.post(
        "/api/scheduling/holidays",
        headers=employee_headers,
        json={
            "date": date(2029, 1, 1).isoformat(),
            "name": "Unauthorized test holiday",
            "description": "",
        },
    )
    assert denied.status_code == 403

    comp_off_headers = _headers(
        _token(client, "employee05@datastraw.test", "DemoEmployee!234")
    )
    employee_id = _employee_id(
        client, comp_off_headers, "employee05@datastraw.test"
    )
    comp_off_response = client.get(
        f"/api/comp-offs/{employee_id}", headers=comp_off_headers
    )
    assert comp_off_response.status_code == 200
    assert len(comp_off_response.json()) == 1
    assert comp_off_response.json()[0]["status"] == "AVAILABLE"


def test_manager_can_add_edit_holidays_and_set_process_override(client) -> None:
    headers = _headers(_token(client, "operations@datastraw.test", "DemoOps!234"))
    holiday = client.post(
        "/api/scheduling/holidays",
        headers=headers,
        json={
            "date": "2029-01-01",
            "name": "Assessment observance",
            "description": "Initial description",
        },
    )
    assert holiday.status_code == 201
    holiday_id = holiday.json()["id"]
    edited = client.put(
        f"/api/scheduling/holidays/{holiday_id}",
        headers=headers,
        json={
            "date": "2029-01-02",
            "name": "Updated observance",
            "description": "Updated description",
        },
    )
    assert edited.status_code == 200
    assert edited.json()["date"] == "2029-01-02"
    assert edited.json()["name"] == "Updated observance"

    process_id = _process_id(client, headers, "JUNIPER", "SUPPORT")
    override = client.put(
        "/api/scheduling/holiday-overrides",
        headers=headers,
        json={
            "process_id": process_id,
            "holiday_id": holiday_id,
            "requires_coverage": False,
            "notes": "No client coverage for this fictional observance.",
        },
    )
    assert override.status_code == 200
    assert override.json()["requires_coverage"] is False
    resolved = client.get(
        "/api/scheduling/operating-day",
        headers=headers,
        params={"process_id": process_id, "date": "2029-01-02"},
    )
    assert resolved.status_code == 200
    assert resolved.json()["requires_coverage"] is False
    assert resolved.json()["shifts"] == []


def test_employee_schedule_records_are_scoped_to_the_record_owner(client) -> None:
    admin_headers = _headers(_token(client, "admin@datastraw.test", "DemoAdmin!234"))
    employee_one_id = _employee_id(client, admin_headers, "employee01@datastraw.test")
    employee_two_id = _employee_id(client, admin_headers, "employee02@datastraw.test")
    assert employee_one_id != employee_two_id

    availability = client.post(
        "/api/schedules/availability",
        headers=admin_headers,
        json={
            "employee_id": employee_two_id,
            "day_of_week": 6,
            "start_time": "00:01",
            "end_time": "00:02",
            "is_available": True,
        },
    )
    assert availability.status_code == 201
    exception = client.post(
        "/api/schedules/exceptions",
        headers=admin_headers,
        json={
            "employee_id": employee_two_id,
            "process_id": None,
            "exception_date": "2040-04-04",
            "start_time": None,
            "end_time": None,
            "is_available": False,
            "reason": "RBAC ownership test",
        },
    )
    assert exception.status_code == 201
    weekly_offs = client.get(
        f"/api/schedules/weekly-offs/{employee_two_id}", headers=admin_headers
    )
    assert weekly_offs.status_code == 200
    occupied_days = {
        row["day_of_week"] for row in weekly_offs.json() if row["is_active"]
    }
    available_day = next(day for day in range(7) if day not in occupied_days)
    weekly_off = client.post(
        "/api/schedules/weekly-offs",
        headers=admin_headers,
        json={
            "employee_id": employee_two_id,
            "day_of_week": available_day,
            "effective_from": "2040-01-01",
            "effective_to": None,
            "is_active": True,
        },
    )
    assert weekly_off.status_code == 201
    preferences = client.put(
        f"/api/schedules/weekly-off-preferences/{employee_two_id}",
        headers=admin_headers,
        json={"preferences": [{"day_of_week": available_day, "preference_rank": 1}]},
    )
    assert preferences.status_code == 200
    comp_off = client.post(
        "/api/comp-offs",
        headers=admin_headers,
        json={
            "employee_id": employee_two_id,
            "earned_on": "2040-01-01",
            "expires_on": "2040-12-31",
            "reason": "RBAC ownership test",
        },
    )
    assert comp_off.status_code == 201

    lead_one_headers = _headers(
        _token(client, "lead-01@datastraw.test", "DemoLead!234")
    )
    lead_two_headers = _headers(
        _token(client, "lead-02@datastraw.test", "DemoLead!234")
    )
    employee_two_headers = _headers(
        _token(client, "employee02@datastraw.test", "DemoEmployee!234")
    )

    assert client.get(
        f"/api/schedules/availability/{employee_two_id}", headers=lead_one_headers
    ).status_code == 403
    assert client.get(
        f"/api/schedules/exceptions?employee_id={employee_two_id}",
        headers=lead_one_headers,
    ).status_code == 403
    assert client.get(
        f"/api/schedules/weekly-offs/{employee_two_id}", headers=lead_one_headers
    ).status_code == 403
    assert client.get(
        f"/api/schedules/weekly-off-preferences/{employee_two_id}",
        headers=lead_one_headers,
    ).status_code == 403
    assert client.get(
        f"/api/comp-offs/{employee_two_id}", headers=lead_one_headers
    ).status_code == 403

    assert client.post(
        "/api/schedules/availability",
        headers=lead_one_headers,
        json={
            "employee_id": employee_two_id,
            "day_of_week": 6,
            "start_time": "00:03",
            "end_time": "00:04",
            "is_available": True,
        },
    ).status_code == 403
    assert client.delete(
        f"/api/schedules/availability/{availability.json()['id']}",
        headers=lead_one_headers,
    ).status_code == 403
    assert client.post(
        "/api/schedules/exceptions",
        headers=lead_one_headers,
        json={
            "employee_id": employee_two_id,
            "exception_date": "2040-04-05",
            "start_time": None,
            "end_time": None,
            "is_available": False,
            "reason": "Forbidden cross-pod update",
        },
    ).status_code == 403
    assert client.delete(
        f"/api/schedules/exceptions/{exception.json()['id']}",
        headers=lead_one_headers,
    ).status_code == 403
    assert client.post(
        "/api/schedules/weekly-offs",
        headers=lead_one_headers,
        json={
            "employee_id": employee_two_id,
            "day_of_week": available_day,
            "effective_from": "2041-01-01",
            "effective_to": None,
            "is_active": True,
        },
    ).status_code == 403
    assert client.put(
        f"/api/schedules/weekly-offs/{weekly_off.json()['id']}",
        headers=lead_one_headers,
        json={
            **weekly_off.json(),
            "employee_id": employee_one_id,
            "day_of_week": 3,
        },
    ).status_code == 403
    assert client.put(
        f"/api/schedules/weekly-off-preferences/{employee_two_id}",
        headers=lead_one_headers,
        json={"preferences": [{"day_of_week": 3, "preference_rank": 1}]},
    ).status_code == 403

    original_weekly_offs = client.get(
        f"/api/schedules/weekly-offs/{employee_two_id}", headers=admin_headers
    ).json()
    assert any(row["id"] == weekly_off.json()["id"] for row in original_weekly_offs)

    assert client.get(
        f"/api/schedules/availability/{employee_two_id}", headers=lead_two_headers
    ).status_code == 200
    assert client.get(
        f"/api/schedules/availability/{employee_two_id}",
        headers=employee_two_headers,
    ).status_code == 200
    own_availability = client.post(
        "/api/schedules/availability",
        headers=employee_two_headers,
        json={
            "employee_id": employee_two_id,
            "day_of_week": 6,
            "start_time": "00:05",
            "end_time": "00:06",
            "is_available": True,
        },
    )
    assert own_availability.status_code == 201
    own_preferences = client.put(
        f"/api/schedules/weekly-off-preferences/{employee_two_id}",
        headers=employee_two_headers,
        json={"preferences": [{"day_of_week": 4, "preference_rank": 1}]},
    )
    assert own_preferences.status_code == 200
    pod_lead_schedule_change = client.post(
        "/api/schedules/exceptions",
        headers=lead_two_headers,
        json={
            "employee_id": employee_two_id,
            "exception_date": "2040-04-06",
            "start_time": None,
            "end_time": None,
            "is_available": False,
            "reason": "Authorized in-pod schedule change",
        },
    )
    assert pod_lead_schedule_change.status_code == 201


def test_leave_review_is_not_available_to_employees_or_other_pods(client) -> None:
    employee_headers = _headers(
        _token(client, "employee02@datastraw.test", "DemoEmployee!234")
    )
    created = client.post(
        "/api/leaves",
        headers=employee_headers,
        json={
            "start_date": "2040-05-01",
            "end_date": "2040-05-01",
            "leave_type": "PLANNED",
            "reason": "RBAC leave review test",
        },
    )
    assert created.status_code == 201
    leave_id = created.json()["id"]
    decision = {"approved": True, "comment": "Review test"}

    lead_one_headers = _headers(
        _token(client, "lead-01@datastraw.test", "DemoLead!234")
    )
    lead_two_headers = _headers(
        _token(client, "lead-02@datastraw.test", "DemoLead!234")
    )
    assert client.post(
        f"/api/leaves/{leave_id}/decision",
        headers=lead_one_headers,
        json=decision,
    ).status_code == 403
    assert client.post(
        f"/api/leaves/{leave_id}/decision",
        headers=employee_headers,
        json=decision,
    ).status_code == 403
    approved = client.post(
        f"/api/leaves/{leave_id}/decision",
        headers=lead_two_headers,
        json=decision,
    )
    assert approved.status_code == 200
    assert approved.json()["status"] == "APPROVED"

    next_request = client.post(
        "/api/leaves",
        headers=employee_headers,
        json={
            "start_date": "2040-05-02",
            "end_date": "2040-05-02",
            "leave_type": "PLANNED",
            "reason": "Operations Manager review test",
        },
    )
    assert next_request.status_code == 201
    operations_headers = _headers(
        _token(client, "operations@datastraw.test", "DemoOps!234")
    )
    operations_decision = client.post(
        f"/api/leaves/{next_request.json()['id']}/decision",
        headers=operations_headers,
        json=decision,
    )
    assert operations_decision.status_code == 200
    assert operations_decision.json()["status"] == "APPROVED"


def test_assignment_crud_and_dynamic_org_creation_require_manager(client) -> None:
    ops_headers = _headers(_token(client, "operations@datastraw.test", "DemoOps!234"))
    employee_headers = _headers(
        _token(client, "employee01@datastraw.test", "DemoEmployee!234")
    )
    lead_headers = _headers(_token(client, "lead-01@datastraw.test", "DemoLead!234"))

    # Employees only see their own assignments; Pod Leads see their pod; Managers see all.
    own_assignments = client.get("/api/schedules/assignments", headers=employee_headers)
    assert own_assignments.status_code == 200
    assert own_assignments.json()
    assert all(
        row["employee_email"] == "employee01@datastraw.test"
        for row in own_assignments.json()
    )

    pod_assignments = client.get("/api/schedules/assignments", headers=lead_headers)
    assert pod_assignments.status_code == 200
    assert pod_assignments.json()

    # Non-managers cannot create brands, processes, pods, or assignments.
    assert (
        client.post(
            "/api/scheduling/brands",
            headers=lead_headers,
            json={"code": "NOPE", "name": "Blocked Brand", "client_name": "Blocked"},
        ).status_code
        == 403
    )
    assert (
        client.post(
            "/api/pods",
            headers=employee_headers,
            json={
                "code": "POD-99",
                "name": "Blocked Pod",
                "lead_employee_id": _employee_id(
                    client, ops_headers, "employee20@datastraw.test"
                ),
            },
        ).status_code
        == 403
    )

    # Manager creates a new Pod, Brand, Process, and Employee Assignment, edits, then removes it.
    lead_candidate_id = _employee_id(client, ops_headers, "employee20@datastraw.test")
    created_pod = client.post(
        "/api/pods",
        headers=ops_headers,
        json={"code": "POD-06", "name": "Horizon Pod", "lead_employee_id": lead_candidate_id},
    )
    assert created_pod.status_code == 201, created_pod.text
    assert created_pod.json()["code"] == "POD-06"

    created_brand = client.post(
        "/api/scheduling/brands",
        headers=ops_headers,
        json={"code": "SOLARIS", "name": "Solaris Goods", "client_name": "Solaris Inc."},
    )
    assert created_brand.status_code == 201, created_brand.text
    brand_id = created_brand.json()["id"]

    created_process = client.post(
        "/api/scheduling/processes",
        headers=ops_headers,
        json={
            "brand_id": brand_id,
            "code": "ACC",
            "name": "Abandoned Cart Conversions",
            "description": "Recover abandoned checkouts",
        },
    )
    assert created_process.status_code == 201, created_process.text
    process_id = created_process.json()["id"]

    assignee_id = _employee_id(client, ops_headers, "employee21@datastraw.test")
    created_assignment = client.post(
        "/api/schedules/assignments",
        headers=ops_headers,
        json={
            "employee_id": assignee_id,
            "process_id": process_id,
            "is_active": True,
            "effective_from": "2026-01-01",
            "effective_to": None,
        },
    )
    assert created_assignment.status_code == 201, created_assignment.text
    assignment_id = created_assignment.json()["id"]

    listed = client.get(
        "/api/schedules/assignments",
        headers=ops_headers,
        params={"process_id": process_id},
    )
    assert listed.status_code == 200
    assert len(listed.json()) == 1
    assert listed.json()[0]["brand_code"] == "SOLARIS"

    updated = client.put(
        f"/api/schedules/assignments/{assignment_id}",
        headers=ops_headers,
        json={
            "employee_id": assignee_id,
            "process_id": process_id,
            "is_active": True,
            "effective_from": "2026-02-01",
            "effective_to": "2026-12-31",
        },
    )
    assert updated.status_code == 200
    assert updated.json()["effective_to"] == "2026-12-31"

    removed = client.delete(
        f"/api/schedules/assignments/{assignment_id}",
        headers=ops_headers,
    )
    assert removed.status_code == 204
    listed_after = client.get(
        "/api/schedules/assignments",
        headers=ops_headers,
        params={"process_id": process_id},
    )
    assert listed_after.status_code == 200
    assert listed_after.json() == []


def test_seeded_demo_dataset_generates_feasible_monthly_roster(client) -> None:
    ops_headers = _headers(_token(client, "operations@datastraw.test", "DemoOps!234"))
    generated = client.post(
        "/api/rosters/generate-alternatives",
        headers=ops_headers,
        json={"year": 2027, "month": 1},
    )
    assert generated.status_code == 200, generated.text
    body = generated.json()
    assert body["solver_status"] in {"OPTIMAL", "FEASIBLE"}
    assert body["entry_count"] > 0
    assert len(body["alternatives"]) == 3
