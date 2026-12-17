import csv
import io
import json
from collections.abc import Generator
from datetime import date, time
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from openpyxl import load_workbook
from sqlalchemy import update
from sqlalchemy.orm import Session, sessionmaker

from app.database import create_database_engine, get_db
from app.main import app
from app.models import (
    Brand,
    Base,
    Employee,
    EmployeeAssignment,
    EmployeeAvailability,
    EmployeeScheduleException,
    EmployeeWeeklyOff,
    Holiday,
    HolidayPolicy,
    Leave,
    LeaveStatus,
    OperatingCalendar,
    OperatingRule,
    Process,
    RosterConflict,
    RosterConflictSeverity,
    RosterConflictStatus,
    RosterConflictType,
    RosterEntry,
    RosterSolverStatus,
    RosterVersion,
    WeeklyOffPreference,
)
from app.services.seed import seed_data
from app.services.roster_generation import _balance_score

MONTH = 1
YEAR = 2028


@pytest.fixture
def roster_system() -> Generator[tuple[TestClient, sessionmaker[Session]], None, None]:
    engine = create_database_engine("sqlite+pysqlite:///:memory:")
    Base.metadata.create_all(engine)
    session_factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    with session_factory.begin() as db:
        seed_data(db)
    with session_factory.begin() as db:
        db.execute(update(Process).values(is_active=False))
        db.execute(update(EmployeeAssignment).values(is_active=False))
        db.execute(update(OperatingRule).values(is_active=False))
        db.execute(update(OperatingCalendar).values(is_active=False))
        db.execute(update(EmployeeWeeklyOff).values(is_active=False))

    def override_get_db() -> Generator[Session, None, None]:
        with session_factory() as db:
            yield db

    app.dependency_overrides[get_db] = override_get_db
    try:
        with TestClient(app) as client:
            yield client, session_factory
    finally:
        app.dependency_overrides.pop(get_db, None)
        engine.dispose()


def _admin_headers(client: TestClient) -> dict[str, str]:
    return _login_headers(client, "admin@datastraw.test", "DemoAdmin!234")


def _login_headers(
    client: TestClient, email: str, password: str
) -> dict[str, str]:
    response = client.post(
        "/api/auth/login",
        json={"email": email, "password": password},
    )
    assert response.status_code == 200
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


def _approve_and_publish(
    client: TestClient,
    session_factory: sessionmaker[Session],
    manager_headers: dict[str, str],
    roster_id: str,
) -> dict:
    queue = client.get("/api/roster-approvals", headers=manager_headers)
    assert queue.status_code == 200, queue.text
    for approval in queue.json():
        if approval["roster_version_id"] != roster_id or approval["status"] != "PENDING":
            continue
        with session_factory() as db:
            lead = db.get(Employee, UUID(approval["reviewer_employee_id"]))
            assert lead is not None
            lead_email = lead.email
        lead_headers = _login_headers(
            client,
            lead_email,
            "DemoLead!234",
        )
        decision = client.post(
            f"/api/roster-approvals/{approval['id']}/decision",
            headers=lead_headers,
            json={"decision": "APPROVE"},
        )
        assert decision.status_code == 200, decision.text

    published = client.post(
        f"/api/rosters/{roster_id}/select",
        headers=manager_headers,
    )
    assert published.status_code == 200, published.text
    return published.json()


def _employee(session_factory: sessionmaker[Session], email: str) -> Employee:
    with session_factory() as db:
        employee = db.query(Employee).filter(Employee.email == email).one()
        db.expunge(employee)
        return employee


def _add_process(
    session_factory: sessionmaker[Session],
    code: str,
    employees: list[Employee],
    weekday: int = 0,
    minimum: int = 1,
    start: time = time(9, 0),
    end: time = time(17, 0),
) -> tuple[Brand, Process]:
    with session_factory.begin() as db:
        suffix = uuid4().hex[:8].upper()
        brand = Brand(
            id=uuid4(),
            code=f"{code[:20]}{suffix}",
            name=f"{code} Fictional Brand",
            client_name=f"{code} Fictional Client",
        )
        process = Process(
            id=uuid4(),
            brand=brand,
            code="PROCESS",
            name=f"{code} Process",
            description="Generated roster test process.",
        )
        db.add_all([brand, process])
        for employee in employees:
            db.add(
                EmployeeAssignment(
                    id=uuid4(),
                    employee_id=employee.id,
                    process_id=process.id,
                    is_active=True,
                )
            )
        db.add(
            OperatingRule(
                id=uuid4(),
                process=process,
                day_of_week=weekday,
                shift_code="DAY",
                start_time=start,
                end_time=end,
                min_staff=minimum,
                max_staff=minimum + 2,
                effective_from=date(YEAR, 1, 1),
                is_active=True,
            )
        )
        brand_id, process_id = brand.id, process.id
    with session_factory() as db:
        return db.get(Brand, brand_id), db.get(Process, process_id)


def _generate(client: TestClient, headers: dict[str, str]) -> dict:
    response = client.post(
        "/api/rosters/generate",
        headers=headers,
        json={"month": MONTH, "year": YEAR},
    )
    assert response.status_code == 200
    return response.json()


def _create_manual_roster(
    session_factory: sessionmaker[Session],
    entry_specs: list[tuple[UUID, UUID, date]],
) -> UUID:
    with session_factory.begin() as db:
        roster = RosterVersion(
            year=YEAR,
            month=MONTH,
            version_number=100,
            solver_status=RosterSolverStatus.FEASIBLE,
            is_published=True,
        )
        db.add(roster)
        db.flush()
        for employee_id, process_id, work_date in entry_specs:
            process = db.get(Process, process_id)
            rule = db.query(OperatingRule).filter_by(
                process_id=process_id,
                day_of_week=work_date.weekday(),
            ).order_by(OperatingRule.start_time).first()
            assert process is not None and rule is not None
            db.add(
                RosterEntry(
                    roster_version_id=roster.id,
                    employee_id=employee_id,
                    work_date=work_date,
                    brand_id=process.brand_id,
                    process_id=process.id,
                    operating_rule_id=rule.id,
                    shift_code=rule.shift_code,
                    start_time=rule.start_time,
                    end_time=rule.end_time,
                )
            )
        roster_id = roster.id
    return roster_id


def test_single_resource_approved_leave_fails_without_publishing(roster_system) -> None:
    client, session_factory = roster_system
    headers = _admin_headers(client)
    employee = _employee(session_factory, "employee01@datastraw.test")
    _add_process(session_factory, "ONE-RESOURCE", [employee])
    with session_factory.begin() as db:
        db.add(
            Leave(
                employee_id=employee.id,
                start_date=date(2028, 1, 3),
                end_date=date(2028, 1, 3),
                status=LeaveStatus.APPROVED,
                reason="Test leave",
            )
        )

    result = _generate(client, headers)

    assert result["solver_status"] == "INFEASIBLE"
    assert result["is_published"] is False
    assert result["entry_count"] == 0
    notifications = client.get("/api/notifications", headers=headers)
    assert notifications.status_code == 200
    assert any(
        item["notification_type"] == "IMPORTANT_ROSTER_CONFLICT"
        and item["data"]["roster_version_id"] == result["id"]
        for item in notifications.json()["items"]
    ), notifications.json()
    assert any(item["date"] == "2028-01-03" for item in result["diagnostics"])
    selection = client.post(
        f"/api/rosters/{result['id']}/select",
        headers=headers,
    )
    assert selection.status_code == 409


def test_one_of_three_assigned_employees_on_leave_keeps_minimum_coverage(roster_system) -> None:
    client, session_factory = roster_system
    headers = _admin_headers(client)
    employees = [
        _employee(session_factory, f"employee{index:02d}@datastraw.test")
        for index in (1, 2, 3)
    ]
    _add_process(session_factory, "THREE-RESOURCE", employees, minimum=2)
    with session_factory.begin() as db:
        db.add(
            Leave(
                employee_id=employees[0].id,
                start_date=date(2028, 1, 3),
                end_date=date(2028, 1, 3),
                status=LeaveStatus.APPROVED,
                reason="Test leave",
            )
        )

    result = _generate(client, headers)
    detail = client.get(f"/api/rosters/{result['id']}", headers=headers).json()
    day_entries = [
        entry for entry in detail["entries"] if entry["work_date"] == "2028-01-03"
    ]

    assert result["solver_status"] in {"OPTIMAL", "FEASIBLE"}, result
    assert len(day_entries) == 2
    assert employees[0].id not in {entry["employee_id"] for entry in day_entries}


def test_sunday_operating_rule_is_scheduled(roster_system) -> None:
    client, session_factory = roster_system
    headers = _admin_headers(client)
    employee = _employee(session_factory, "employee01@datastraw.test")
    _add_process(
        session_factory,
        "SUNDAY-OPS",
        [employee],
        weekday=6,
        minimum=1,
        start=time(9, 0),
        end=time(17, 0),
    )

    result = _generate(client, headers)
    detail = client.get(f"/api/rosters/{result['id']}", headers=headers).json()

    assert result["solver_status"] in {"OPTIMAL", "FEASIBLE"}
    assert detail["entries"]
    assert all(date.fromisoformat(item["work_date"]).weekday() == 6 for item in detail["entries"])


def test_public_holiday_closed_process_has_no_coverage_requirement(roster_system) -> None:
    client, session_factory = roster_system
    headers = _admin_headers(client)
    employee = _employee(session_factory, "employee01@datastraw.test")
    _, process = _add_process(
        session_factory, "HOLIDAY-CLOSED", [employee], weekday=0
    )
    with session_factory.begin() as db:
        db.add(
            OperatingCalendar(
                process_id=process.id,
                effective_from=date(YEAR, 1, 1),
                public_holiday_policy=HolidayPolicy.CLOSED,
                is_active=True,
            )
        )
        db.add(
            Holiday(
                date=date(YEAR, 1, 3),
                name="Fictional test holiday",
                description="Closed for this process.",
            )
        )

    result = _generate(client, headers)
    coverage = client.get(
        f"/api/rosters/{result['id']}/coverage", headers=headers
    ).json()

    assert result["solver_status"] in {"OPTIMAL", "FEASIBLE"}
    assert not any(
        row["date"] == "2028-01-03" and row["process_id"] == str(process.id)
        for row in coverage["requirements"]
    )


def test_employee_can_cover_non_overlapping_brands_on_same_date(roster_system) -> None:
    client, session_factory = roster_system
    headers = _admin_headers(client)
    employee = _employee(session_factory, "employee01@datastraw.test")
    _, first_process = _add_process(
        session_factory,
        "CROSS-BRAND-A",
        [employee],
        weekday=0,
        start=time(8, 0),
        end=time(12, 0),
    )
    _, second_process = _add_process(
        session_factory,
        "CROSS-BRAND-B",
        [employee],
        weekday=0,
        start=time(13, 0),
        end=time(17, 0),
    )

    result = _generate(client, headers)
    detail = client.get(f"/api/rosters/{result['id']}", headers=headers).json()
    monday_entries = [
        entry for entry in detail["entries"] if entry["work_date"] == "2028-01-03"
    ]

    assert result["solver_status"] in {"OPTIMAL", "FEASIBLE"}
    assert {entry["process_id"] for entry in monday_entries} == {
        str(first_process.id),
        str(second_process.id),
    }


def test_insufficient_staffing_reports_shortage_and_does_not_publish(roster_system) -> None:
    client, session_factory = roster_system
    headers = _admin_headers(client)
    employee = _employee(session_factory, "employee01@datastraw.test")
    _add_process(session_factory, "INSUFFICIENT", [employee], minimum=2)

    result = _generate(client, headers)
    coverage = client.get(
        f"/api/rosters/{result['id']}/coverage", headers=headers
    ).json()

    assert result["solver_status"] == "INFEASIBLE"
    assert result["is_published"] is False
    assert result["entry_count"] == 0
    assert any(item["shortage"] > 0 for item in result["diagnostics"])
    assert coverage["met_requirements"] < coverage["total_requirements"]


def test_overlapping_assignments_are_identified_as_capacity_conflicts(roster_system) -> None:
    client, session_factory = roster_system
    headers = _admin_headers(client)
    employee = _employee(session_factory, "employee01@datastraw.test")
    _add_process(
        session_factory,
        "CONFLICT-A",
        [employee],
        weekday=0,
        start=time(9, 0),
        end=time(17, 0),
    )
    _add_process(
        session_factory,
        "CONFLICT-B",
        [employee],
        weekday=0,
        start=time(12, 0),
        end=time(20, 0),
    )

    result = _generate(client, headers)

    assert result["solver_status"] == "INFEASIBLE"
    assert any(
        "overlapping shifts" in item.get("reason", "")
        for item in result["diagnostics"]
    )
    assert result["is_published"] is False


def test_valid_month_creates_review_draft_and_publishes_after_approval(roster_system) -> None:
    client, session_factory = roster_system
    headers = _admin_headers(client)
    employees = [
        _employee(session_factory, f"employee{index:02d}@datastraw.test")
        for index in (1, 2, 3)
    ]
    brand, process = _add_process(
        session_factory, "VALID-MONTH", employees, minimum=2
    )

    result = _generate(client, headers)
    detail_response = client.get(
        f"/api/rosters/{result['id']}", headers=headers
    )
    coverage_response = client.get(
        f"/api/rosters/{result['id']}/coverage", headers=headers
    )
    list_response = client.get("/api/rosters", headers=headers)

    assert result["solver_status"] in {"OPTIMAL", "FEASIBLE"}
    assert result["is_published"] is False
    assert result["requires_review"] is True
    assert result["entry_count"] > 0
    assert detail_response.status_code == 200
    assert all(
        entry["brand_id"] == str(brand.id)
        and entry["process_id"] == str(process.id)
        for entry in detail_response.json()["entries"]
    )
    assert coverage_response.status_code == 200
    assert coverage_response.json()["met_requirements"] == coverage_response.json()["total_requirements"]
    assert any(item["id"] == result["id"] for item in list_response.json())
    published = _approve_and_publish(
        client, session_factory, headers, result["id"]
    )
    assert published["is_published"] is True


def test_pod_approval_scope_transitions_and_notification_delivery(roster_system) -> None:
    client, session_factory = roster_system
    manager_headers = _login_headers(
        client,
        "operations@datastraw.test",
        "DemoOps!234",
    )
    employee_one = _employee(session_factory, "employee01@datastraw.test")
    employee_two = _employee(session_factory, "employee02@datastraw.test")
    _, _ = _add_process(
        session_factory,
        "POD-APPROVAL-WORKFLOW",
        [employee_one, employee_two],
        minimum=2,
    )

    draft = _generate(client, manager_headers)
    assert draft["is_published"] is False
    assert draft["requires_review"] is True
    approvals = client.get("/api/roster-approvals", headers=manager_headers)
    assert approvals.status_code == 200, approvals.text
    approvals_for_draft = [
        item
        for item in approvals.json()
        if item["roster_version_id"] == draft["id"]
    ]
    assert len(approvals_for_draft) == 2
    assert {item["status"] for item in approvals_for_draft} == {"PENDING"}

    lead_one_headers = _login_headers(
        client, "lead-01@datastraw.test", "DemoLead!234"
    )
    lead_two_headers = _login_headers(
        client, "lead-02@datastraw.test", "DemoLead!234"
    )
    employee_headers = _login_headers(
        client, employee_one.email, "DemoEmployee!234"
    )
    lead_one_queue = client.get(
        "/api/roster-approvals", headers=lead_one_headers
    )
    assert lead_one_queue.status_code == 200
    lead_one_items = [
        item
        for item in lead_one_queue.json()
        if item["roster_version_id"] == draft["id"]
    ]
    assert len(lead_one_items) == 1
    with session_factory() as db:
        lead_one = db.query(Employee).filter_by(
            email="lead-01@datastraw.test"
        ).one()
        lead_two = db.query(Employee).filter_by(
            email="lead-02@datastraw.test"
        ).one()
    assert lead_one_items[0]["pod_id"] == str(lead_one.pod_id)
    assert {
        entry["employee_id"] for entry in lead_one_items[0]["entries"]
    } == {str(employee_one.id)}
    lead_one_history = client.get(
        f"/api/rosters/{draft['id']}/approvals",
        headers=lead_one_headers,
    )
    lead_two_history = client.get(
        f"/api/rosters/{draft['id']}/approvals",
        headers=lead_two_headers,
    )
    assert lead_one_history.status_code == lead_two_history.status_code == 200
    assert {item["pod_id"] for item in lead_one_history.json()} == {
        str(lead_one.pod_id)
    }
    assert {item["pod_id"] for item in lead_two_history.json()} == {
        str(lead_two.pod_id)
    }
    lead_notifications = client.get(
        "/api/notifications", headers=lead_one_headers
    ).json()
    assert any(
        item["notification_type"] == "ROSTER_REVIEW_REQUESTED"
        and item["data"]["roster_version_id"] == draft["id"]
        for item in lead_notifications["items"]
    )

    assert client.get(
        "/api/roster-approvals", headers=employee_headers
    ).status_code == 403
    assert client.post(
        f"/api/rosters/{draft['id']}/select",
        headers=employee_headers,
    ).status_code == 403
    assert client.post(
        f"/api/rosters/{draft['id']}/select",
        headers=lead_one_headers,
    ).status_code == 403
    assert client.post(
        f"/api/roster-approvals/{approvals_for_draft[0]['id']}/decision",
        headers=manager_headers,
        json={"decision": "APPROVE"},
    ).status_code == 403

    lead_two_approval = next(
        item for item in approvals_for_draft
        if item["pod_id"] == str(lead_two.pod_id)
    )
    wrong_pod_decision = client.post(
        f"/api/roster-approvals/{lead_two_approval['id']}/decision",
        headers=lead_one_headers,
        json={"decision": "APPROVE"},
    )
    assert wrong_pod_decision.status_code == 404
    assert client.post(
        f"/api/rosters/{draft['id']}/select",
        headers=manager_headers,
    ).status_code == 409

    lead_one_decision = client.post(
        f"/api/roster-approvals/{lead_one_items[0]['id']}/decision",
        headers=lead_one_headers,
        json={"decision": "APPROVE"},
    )
    assert lead_one_decision.status_code == 200
    assert lead_one_decision.json()["reviewed_at"] is not None
    assert client.post(
        f"/api/rosters/{draft['id']}/select",
        headers=manager_headers,
    ).status_code == 409
    lead_two_decision = client.post(
        f"/api/roster-approvals/{lead_two_approval['id']}/decision",
        headers=lead_two_headers,
        json={"decision": "APPROVE"},
    )
    assert lead_two_decision.status_code == 200
    manager_notifications = client.get(
        "/api/notifications", headers=manager_headers
    ).json()
    assert any(
        item["notification_type"] == "ROSTER_READY_TO_PUBLISH"
        and item["data"]["roster_version_id"] == draft["id"]
        for item in manager_notifications["items"]
    )

    published = client.post(
        f"/api/rosters/{draft['id']}/select",
        headers=manager_headers,
    )
    assert published.status_code == 200, published.text
    assert published.json()["is_published"] is True
    history = client.get(
        f"/api/rosters/{draft['id']}/approvals",
        headers=manager_headers,
    )
    assert history.status_code == 200
    assert {item["status"] for item in history.json()} == {"APPROVED"}
    assert all(item["reviewed_at"] for item in history.json())

    employee_notifications = client.get(
        "/api/notifications", headers=employee_headers
    )
    assert employee_notifications.status_code == 200
    notification = next(
        item for item in employee_notifications.json()["items"]
        if item["notification_type"] == "ROSTER_PUBLISHED"
    )
    assert employee_notifications.json()["unread_count"] == 1
    assert client.post(
        f"/api/notifications/{notification['id']}/read",
        headers=lead_one_headers,
    ).status_code == 404
    marked_read = client.post(
        f"/api/notifications/{notification['id']}/read",
        headers=employee_headers,
    )
    assert marked_read.status_code == 200
    assert marked_read.json()["read_at"] is not None
    assert client.get(
        "/api/notifications", headers=employee_headers
    ).json()["unread_count"] == 0


def test_pod_lead_can_request_changes_with_comment(roster_system) -> None:
    client, session_factory = roster_system
    manager_headers = _admin_headers(client)
    employee = _employee(session_factory, "employee01@datastraw.test")
    _add_process(session_factory, "POD-REQUEST-CHANGES", [employee])
    draft = _generate(client, manager_headers)
    approvals = client.get("/api/roster-approvals", headers=manager_headers).json()
    approval = next(
        item for item in approvals if item["roster_version_id"] == draft["id"]
    )
    lead_headers = _login_headers(
        client,
        "lead-01@datastraw.test",
        "DemoLead!234",
    )

    missing_comment = client.post(
        f"/api/roster-approvals/{approval['id']}/decision",
        headers=lead_headers,
        json={"decision": "REQUEST_CHANGES"},
    )
    assert missing_comment.status_code == 422
    decision = client.post(
        f"/api/roster-approvals/{approval['id']}/decision",
        headers=lead_headers,
        json={"decision": "REQUEST_CHANGES", "comment": "Review shift coverage"},
    )
    assert decision.status_code == 200
    assert decision.json()["status"] == "CHANGES_REQUESTED"
    assert decision.json()["comment"] == "Review shift coverage"
    assert client.post(
        f"/api/rosters/{draft['id']}/select",
        headers=manager_headers,
    ).status_code == 409


def test_leave_decisions_create_and_deliver_notifications(roster_system) -> None:
    client, _ = roster_system
    employee_headers = _login_headers(
        client,
        "employee01@datastraw.test",
        "DemoEmployee!234",
    )
    manager_headers = _admin_headers(client)
    created = client.post(
        "/api/leaves",
        headers=employee_headers,
        json={
            "start_date": "2030-03-11",
            "end_date": "2030-03-11",
            "leave_type": "PLANNED",
            "reason": "Fictional workflow test",
        },
    )
    assert created.status_code == 201, created.text
    leave_id = created.json()["id"]

    manager_notifications = client.get(
        "/api/notifications", headers=manager_headers
    ).json()
    assert any(
        item["notification_type"] == "LEAVE_PENDING"
        and item["data"]["leave_id"] == leave_id
        for item in manager_notifications["items"]
    )
    approved = client.post(
        f"/api/leaves/{leave_id}/decision",
        headers=manager_headers,
        json={"approved": True, "comment": "Approved for test"},
    )
    assert approved.status_code == 200
    employee_notifications = client.get(
        "/api/notifications", headers=employee_headers
    ).json()
    assert any(
        item["notification_type"] == "LEAVE_DECISION"
        and item["data"]["status"] == "APPROVED"
        for item in employee_notifications["items"]
    )

    rejected_request = client.post(
        "/api/leaves",
        headers=employee_headers,
        json={
            "start_date": "2030-03-14",
            "end_date": "2030-03-14",
            "leave_type": "PLANNED",
            "reason": "Another fictional workflow test",
        },
    )
    assert rejected_request.status_code == 201
    rejected = client.post(
        f"/api/leaves/{rejected_request.json()['id']}/decision",
        headers=manager_headers,
        json={"approved": False, "comment": "Coverage is unavailable"},
    )
    assert rejected.status_code == 200
    employee_notifications = client.get(
        "/api/notifications", headers=employee_headers
    ).json()
    assert any(
        item["notification_type"] == "LEAVE_DECISION"
        and item["data"]["status"] == "REJECTED"
        for item in employee_notifications["items"]
    )


def test_workload_objective_balances_coverage_across_pods(roster_system) -> None:
    client, session_factory = roster_system
    headers = _admin_headers(client)
    employees = [
        _employee(session_factory, f"employee{index:02d}@datastraw.test")
        for index in (1, 2, 3)
    ]
    with session_factory.begin() as db:
        db.get(Employee, employees[1].id).pod_id = employees[0].pod_id
    _add_process(session_factory, "POD-BALANCE", employees, minimum=1)

    result = _generate(client, headers)
    detail = client.get(f"/api/rosters/{result['id']}", headers=headers).json()
    with session_factory() as db:
        pod_by_employee = {
            str(employee.id): str(db.get(Employee, employee.id).pod_id)
            for employee in employees
        }
    workload_by_pod = {
        pod_id: sum(
            1
            for entry in detail["entries"]
            if pod_by_employee[entry["employee_id"]] == pod_id
        )
        for pod_id in set(pod_by_employee.values())
    }

    assert result["solver_status"] in {"OPTIMAL", "FEASIBLE"}
    assert sorted(workload_by_pod.values()) == [2, 3]


def test_fairness_balance_calculation() -> None:
    assert _balance_score([2, 2, 2]) == 100.0
    assert _balance_score([1, 2]) == 50.0
    assert _balance_score([0, 2]) == 0.0


def test_preferred_weekday_is_softly_avoided_when_staffing_allows(roster_system) -> None:
    client, session_factory = roster_system
    headers = _admin_headers(client)
    preferred_employee = _employee(session_factory, "employee01@datastraw.test")
    other_employee = _employee(session_factory, "employee02@datastraw.test")
    _, process = _add_process(
        session_factory, "PREFERENCE-SOFT", [preferred_employee, other_employee]
    )
    with session_factory.begin() as db:
        preference = db.query(WeeklyOffPreference).filter_by(
            employee_id=preferred_employee.id,
            day_of_week=6,
        ).one()
        preference.day_of_week = 0
        rule = db.query(OperatingRule).filter_by(process_id=process.id).one()
        rule.effective_to = date(YEAR, 1, 3)

    result = _generate(client, headers)
    detail = client.get(f"/api/rosters/{result['id']}", headers=headers).json()

    assert result["solver_status"] in {"OPTIMAL", "FEASIBLE"}
    assert len(detail["entries"]) == 1
    assert detail["entries"][0]["employee_id"] == str(other_employee.id)


def test_alternatives_are_distinct_valid_and_manager_selectable(roster_system) -> None:
    client, session_factory = roster_system
    headers = _admin_headers(client)
    employees = [
        _employee(session_factory, f"employee{index:02d}@datastraw.test")
        for index in (1, 2, 3)
    ]
    _add_process(session_factory, "ROSTER-ALTERNATIVES", employees, minimum=1)
    with session_factory.begin() as db:
        db.add(
            Leave(
                employee_id=employees[0].id,
                start_date=date(YEAR, 1, 3),
                end_date=date(YEAR, 1, 3),
                status=LeaveStatus.APPROVED,
                reason="Approved test leave",
            )
        )

    response = client.post(
        "/api/rosters/generate-alternatives",
        headers=headers,
        json={"month": MONTH, "year": YEAR},
    )
    assert response.status_code == 200
    result = response.json()
    alternatives = result["alternatives"]

    assert len(alternatives) >= 3
    assert result["selected_alternative_id"] is None
    assert all(not alternative["is_published"] for alternative in alternatives)
    signatures = []
    for alternative in alternatives:
        assert alternative["solver_status"] in {"OPTIMAL", "FEASIBLE"}
        assert alternative["fairness_score"] is not None
        assert alternative["fairness_summary"]["explanation"]
        assert sum(alternative["fairness_summary"]["score_weights"].values()) == 100
        detail_response = client.get(
            f"/api/rosters/{alternative['id']}", headers=headers
        )
        coverage_response = client.get(
            f"/api/rosters/{alternative['id']}/coverage", headers=headers
        )
        assert detail_response.status_code == coverage_response.status_code == 200
        detail = detail_response.json()
        coverage = coverage_response.json()
        assert coverage["met_requirements"] == coverage["total_requirements"]
        assert not any(
            entry["employee_id"] == str(employees[0].id)
            and entry["work_date"] == "2028-01-03"
            for entry in detail["entries"]
        )
        signatures.append(
            frozenset(
                (entry["work_date"], entry["process_id"], entry["employee_id"])
                for entry in detail["entries"]
            )
        )

    assert len(set(signatures)) == len(signatures)
    assert all(
        len(signatures[0].symmetric_difference(signature)) > 0
        for signature in signatures[1:]
    )
    assert [
        alternative["fairness_summary"]["difference_count_from_best"]
        for alternative in alternatives
    ] == [
        len(signatures[0].symmetric_difference(signature))
        for signature in signatures
    ]

    selected_id = alternatives[1]["id"]
    selection = client.post(
        f"/api/rosters/{selected_id}/select",
        headers=headers,
    )
    assert selection.status_code == 200
    assert selection.json()["is_published"] is False, selection.json()
    assert selection.json()["requires_review"] is True
    published_roster = _approve_and_publish(
        client, session_factory, headers, selected_id
    )
    assert published_roster["is_published"] is True
    listing = client.get("/api/rosters", headers=headers).json()
    published = [
        version for version in listing
        if version["month"] == MONTH
        and version["year"] == YEAR
        and version["generation_group_id"] == result["generation_group_id"]
        and version["is_published"]
    ]
    assert len(published) == 1
    employee_login = client.post(
        "/api/auth/login",
        json={
            "email": "employee01@datastraw.test",
            "password": "DemoEmployee!234",
        },
    )
    employee_headers = {
        "Authorization": f"Bearer {employee_login.json()['access_token']}"
    }
    forbidden = client.post(
        f"/api/rosters/{alternatives[0]['id']}/select",
        headers=employee_headers,
    )
    assert forbidden.status_code == 403


def test_employee_role_cannot_generate_or_read_rosters(roster_system) -> None:
    client, _ = roster_system
    response = client.post(
        "/api/auth/login",
        json={
            "email": "employee01@datastraw.test",
            "password": "DemoEmployee!234",
        },
    )
    headers = {"Authorization": f"Bearer {response.json()['access_token']}"}

    generate = client.post(
        "/api/rosters/generate",
        headers=headers,
        json={"month": MONTH, "year": YEAR},
    )
    listing = client.get("/api/rosters", headers=headers)

    assert generate.status_code == 403
    assert listing.status_code == 403


def test_complete_development_seed_produces_three_valid_alternatives(client) -> None:
    headers = _admin_headers(client)
    response = client.post(
        "/api/rosters/generate-alternatives",
        headers=headers,
        json={"month": 1, "year": 2027},
    )

    assert response.status_code == 200
    result = response.json()
    assert result["solver_status"] in {"OPTIMAL", "FEASIBLE"}, result
    assert result["is_published"] is False
    assert result["selected_alternative_id"] is None
    assert result["entry_count"] > 0
    assert result["diagnostics"] == []
    alternatives = result["alternatives"]
    assert len(alternatives) >= 3
    assert len({alternative["id"] for alternative in alternatives}) == len(alternatives)
    assert all(
        alternative["solver_status"] in {"OPTIMAL", "FEASIBLE"}
        and alternative["fairness_summary"]["score_breakdown"]["coverage"] == 100
        for alternative in alternatives
    )
    conflicts = client.post(
        f"/api/rosters/{result['id']}/conflicts/scan",
        headers=headers,
    )
    assert conflicts.status_code == 200
    assert not any(
        item["is_hard_constraint"] for item in conflicts.json()
    ), conflicts.json()


def test_conflict_scan_classifies_schedule_and_assignment_violations(roster_system) -> None:
    client, session_factory = roster_system
    headers = _admin_headers(client)
    employees = [
        _employee(session_factory, f"employee{index:02d}@datastraw.test")
        for index in range(1, 8)
    ]
    processes = [
        _add_process(session_factory, f"SCAN-{index}", [employee])[1]
        for index, employee in enumerate(employees, start=1)
    ]
    work_date = date(YEAR, 1, 3)
    with session_factory.begin() as db:
        db.add(
            Leave(
                employee_id=employees[0].id,
                start_date=work_date,
                end_date=work_date,
                status=LeaveStatus.APPROVED,
                reason="Fictional test leave",
            )
        )
        db.add(
            EmployeeScheduleException(
                employee_id=employees[1].id,
                process_id=processes[1].id,
                exception_date=work_date,
                is_available=False,
                reason="Fictional unavailable date",
            )
        )
        db.add(
            EmployeeWeeklyOff(
                employee_id=employees[2].id,
                day_of_week=work_date.weekday(),
                effective_from=date(YEAR, 1, 1),
                is_active=True,
            )
        )
        db.add(
            Holiday(
                date=work_date,
                name="Fictional closure",
                description="Conflict scan test",
            )
        )
        db.add(
            OperatingCalendar(
                process_id=processes[3].id,
                effective_from=date(YEAR, 1, 1),
                public_holiday_policy=HolidayPolicy.CLOSED,
                is_active=True,
            )
        )
        expired_assignment = db.query(EmployeeAssignment).filter_by(
            employee_id=employees[4].id,
            process_id=processes[4].id,
        ).one()
        expired_assignment.effective_to = date(YEAR, 1, 2)
        db.get(Employee, employees[5].id).is_active = False
        db.query(WeeklyOffPreference).filter_by(
            employee_id=employees[6].id
        ).delete()
        db.add(
            WeeklyOffPreference(
                employee_id=employees[6].id,
                day_of_week=work_date.weekday(),
                preference_rank=1,
            )
        )
    roster_id = _create_manual_roster(
        session_factory,
        [
            (employee.id, process.id, work_date)
            for employee, process in zip(employees, processes)
        ],
    )

    response = client.post(
        f"/api/rosters/{roster_id}/conflicts/scan",
        headers=headers,
    )
    assert response.status_code == 200
    conflicts = response.json()
    conflict_types = {item["conflict_type"] for item in conflicts}

    assert {
        "APPROVED_LEAVE",
        "UNAVAILABLE",
        "WEEKLY_OFF",
        "HOLIDAY_VIOLATION",
        "EXPIRED_ASSIGNMENT",
        "INVALID_ASSIGNMENT",
        "PREFERENCE_VIOLATION",
        "UNCOVERED_SHIFT",
    }.issubset(conflict_types)
    preference = next(
        item for item in conflicts if item["conflict_type"] == "PREFERENCE_VIOLATION"
    )
    assert preference["is_hard_constraint"] is False
    assert all(
        item["is_hard_constraint"]
        for item in conflicts
        if item["conflict_type"] != "PREFERENCE_VIOLATION"
    )


def test_backup_recommendations_exclude_hard_conflicts_and_manager_can_apply(roster_system) -> None:
    client, session_factory = roster_system
    headers = _admin_headers(client)
    primary = _employee(session_factory, "employee01@datastraw.test")
    backup = _employee(session_factory, "employee02@datastraw.test")
    unavailable = _employee(session_factory, "employee03@datastraw.test")
    _, process = _add_process(
        session_factory, "BACKUP-SAFETY", [primary, backup, unavailable]
    )
    work_date = date(YEAR, 1, 3)
    with session_factory.begin() as db:
        db.add_all(
            [
                Leave(
                    employee_id=primary.id,
                    start_date=work_date,
                    end_date=work_date,
                    status=LeaveStatus.APPROVED,
                    reason="Fictional approved leave",
                ),
                Leave(
                    employee_id=unavailable.id,
                    start_date=work_date,
                    end_date=work_date,
                    status=LeaveStatus.APPROVED,
                    reason="Fictional unavailable backup",
                ),
            ]
        )
    roster_id = _create_manual_roster(
        session_factory,
        [
            (primary.id, process.id, date(YEAR, 1, day))
            for day in (3, 10, 17, 24, 31)
        ],
    )
    scan = client.post(
        f"/api/rosters/{roster_id}/conflicts/scan",
        headers=headers,
    )
    leave_conflict = next(
        item for item in scan.json() if item["conflict_type"] == "APPROVED_LEAVE"
    )
    candidates = {
        item["employee_id"] for item in leave_conflict["backup_recommendations"]
    }

    assert str(backup.id) in candidates
    assert str(unavailable.id) not in candidates

    employee_login = client.post(
        "/api/auth/login",
        json={"email": "employee08@datastraw.test", "password": "DemoEmployee!234"},
    )
    employee_headers = {
        "Authorization": f"Bearer {employee_login.json()['access_token']}"
    }
    unauthorized = client.post(
        f"/api/rosters/{roster_id}/conflicts/scan",
        headers=employee_headers,
    )
    assert unauthorized.status_code == 403
    unauthorized_resolution = client.post(
        f"/api/rosters/{roster_id}/conflicts/{leave_conflict['id']}/resolve",
        headers=employee_headers,
        json={"backup_employee_id": str(backup.id)},
    )
    assert unauthorized_resolution.status_code == 403

    invalid_resolution = client.post(
        f"/api/rosters/{roster_id}/conflicts/{leave_conflict['id']}/resolve",
        headers=headers,
        json={"backup_employee_id": str(unavailable.id)},
    )
    assert invalid_resolution.status_code == 409
    resolution = client.post(
        f"/api/rosters/{roster_id}/conflicts/{leave_conflict['id']}/resolve",
        headers=headers,
        json={
            "backup_employee_id": str(backup.id),
            "resolution_note": "Approved test backup",
        },
    )
    assert resolution.status_code == 200, resolution.text
    draft = resolution.json()
    assert draft["is_published"] is False
    assert draft["requires_review"] is True
    source = client.get(f"/api/rosters/{roster_id}", headers=headers).json()
    assert source["is_published"] is True
    with session_factory() as db:
        edited_entry = (
            db.query(RosterEntry)
            .filter_by(
                roster_version_id=UUID(draft["id"]),
                work_date=work_date,
                process_id=process.id,
            )
            .one()
        )
        assert edited_entry.employee_id == backup.id


def test_insufficient_staffing_recommends_add_and_applies_valid_backup(roster_system) -> None:
    client, session_factory = roster_system
    headers = _admin_headers(client)
    first = _employee(session_factory, "employee01@datastraw.test")
    backup = _employee(session_factory, "employee02@datastraw.test")
    _, process = _add_process(
        session_factory, "ADD-BACKUP", [first, backup], minimum=2
    )
    work_date = date(YEAR, 1, 3)
    roster_id = _create_manual_roster(
        session_factory,
        [
            (employee.id, process.id, date(YEAR, 1, day))
            for day in (3, 10, 17, 24, 31)
            for employee in ([first] if day == 3 else [first, backup])
        ],
    )

    scan = client.post(
        f"/api/rosters/{roster_id}/conflicts/scan",
        headers=headers,
    )
    shortage = next(
        item for item in scan.json()
        if item["conflict_type"] == "INSUFFICIENT_STAFFING"
        and item["work_date"] == work_date.isoformat()
    )
    assert any(
        item["employee_id"] == str(backup.id) and item["action"] == "ADD"
        for item in shortage["backup_recommendations"]
    )
    applied = client.post(
        f"/api/rosters/{roster_id}/conflicts/{shortage['id']}/resolve",
        headers=headers,
        json={"backup_employee_id": str(backup.id)},
    )
    assert applied.status_code == 200, applied.text
    coverage = client.get(
        f"/api/rosters/{applied.json()['id']}/coverage", headers=headers
    ).json()
    jan3_requirement = next(
        item for item in coverage["requirements"]
        if item["process_id"] == str(process.id)
        and item["date"] == work_date.isoformat()
    )
    assert jan3_requirement["assigned_staff"] == 2
    assert jan3_requirement["covered"] is True
    with session_factory() as db:
        entries = db.query(RosterEntry).filter_by(roster_version_id=roster_id).all()
        assert {entry.employee_id for entry in entries} == {first.id, backup.id}


def test_cross_brand_conflict_reports_coverage_impact(roster_system) -> None:
    client, session_factory = roster_system
    headers = _admin_headers(client)
    employee = _employee(session_factory, "employee01@datastraw.test")
    _, first_process = _add_process(
        session_factory, "CROSS-IMPACT-A", [employee], start=time(9), end=time(17)
    )
    _, second_process = _add_process(
        session_factory, "CROSS-IMPACT-B", [employee], start=time(12), end=time(20)
    )
    work_date = date(YEAR, 1, 3)
    roster_id = _create_manual_roster(
        session_factory,
        [
            (employee.id, first_process.id, work_date),
            (employee.id, second_process.id, work_date),
        ],
    )

    response = client.post(
        f"/api/rosters/{roster_id}/conflicts/scan",
        headers=headers,
    )
    types = {item["conflict_type"] for item in response.json()}

    assert RosterConflictType.CROSS_BRAND_CONFLICT.value in types
    assert RosterConflictType.COVERAGE_IMPACT.value in types


def test_same_brand_overlaps_and_daily_capacity_are_detected(roster_system) -> None:
    client, session_factory = roster_system
    headers = _admin_headers(client)
    employee = _employee(session_factory, "employee01@datastraw.test")
    _, process = _add_process(
        session_factory, "SAME-BRAND-OVERLAP", [employee], start=time(9), end=time(17)
    )
    work_date = date(YEAR, 1, 3)
    with session_factory.begin() as db:
        db.get(Employee, employee.id).max_daily_work_minutes = 600
        db.add(
            OperatingRule(
                process_id=process.id,
                day_of_week=work_date.weekday(),
                shift_code="LATE",
                start_time=time(12),
                end_time=time(20),
                min_staff=1,
                max_staff=2,
                effective_from=date(YEAR, 1, 1),
                is_active=True,
            )
        )
        db.flush()
        roster = RosterVersion(
            year=YEAR,
            month=MONTH,
            version_number=100,
            solver_status=RosterSolverStatus.FEASIBLE,
            is_published=True,
        )
        db.add(roster)
        db.flush()
        for rule in db.query(OperatingRule).filter_by(process_id=process.id).all():
            db.add(
                RosterEntry(
                    roster_version_id=roster.id,
                    employee_id=employee.id,
                    work_date=work_date,
                    brand_id=process.brand_id,
                    process_id=process.id,
                    operating_rule_id=rule.id,
                    shift_code=rule.shift_code,
                    start_time=rule.start_time,
                    end_time=rule.end_time,
                )
            )
        roster_id = roster.id

    response = client.post(
        f"/api/rosters/{roster_id}/conflicts/scan",
        headers=headers,
    )
    types = {item["conflict_type"] for item in response.json()}
    assert RosterConflictType.OVERLAPPING_ASSIGNMENT.value in types
    assert RosterConflictType.CAPACITY_EXCEEDED.value in types


def test_expired_assignments_are_excluded_from_generation(roster_system) -> None:
    client, session_factory = roster_system
    headers = _admin_headers(client)
    expired = _employee(session_factory, "employee01@datastraw.test")
    active = _employee(session_factory, "employee02@datastraw.test")
    _, process = _add_process(
        session_factory, "EXPIRED-GENERATION", [expired, active]
    )
    with session_factory.begin() as db:
        assignment = db.query(EmployeeAssignment).filter_by(
            employee_id=expired.id,
            process_id=process.id,
        ).one()
        assignment.effective_to = date(YEAR, 1, 2)

    result = _generate(client, headers)
    detail = client.get(
        f"/api/rosters/{result['id']}", headers=headers
    ).json()
    jan3_entries = [
        entry for entry in detail["entries"] if entry["work_date"] == "2028-01-03"
    ]

    assert result["solver_status"] in {"OPTIMAL", "FEASIBLE"}
    assert jan3_entries
    assert all(entry["employee_id"] == str(active.id) for entry in jan3_entries)


def test_dashboard_metrics_filters_and_role_scoping_use_published_roster(roster_system) -> None:
    client, session_factory = roster_system
    headers = _admin_headers(client)
    first_employee = _employee(session_factory, "employee01@datastraw.test")
    second_employee = _employee(session_factory, "employee02@datastraw.test")
    _, first_process = _add_process(
        session_factory, "DASHBOARD-ONE", [first_employee, second_employee]
    )
    _, second_process = _add_process(
        session_factory, "DASHBOARD-TWO", [second_employee]
    )
    generated = _generate(client, headers)
    assert generated["solver_status"] in {"OPTIMAL", "FEASIBLE"}
    generated = _approve_and_publish(
        client, session_factory, headers, generated["id"]
    )

    with session_factory.begin() as db:
        target_entry = db.query(RosterEntry).filter_by(
            roster_version_id=UUID(generated["id"]),
            employee_id=first_employee.id,
        ).order_by(RosterEntry.work_date).first()
        assert target_entry is not None
        db.add_all(
            [
                Leave(
                    employee_id=first_employee.id,
                    start_date=target_entry.work_date,
                    end_date=target_entry.work_date,
                    status=LeaveStatus.APPROVED,
                    reason="Dashboard approved leave",
                ),
                Leave(
                    employee_id=first_employee.id,
                    start_date=date(YEAR, 1, 28),
                    end_date=date(YEAR, 1, 28),
                    status=LeaveStatus.PENDING,
                    reason="Dashboard pending leave",
                ),
                EmployeeWeeklyOff(
                    employee_id=first_employee.id,
                    day_of_week=0,
                    effective_from=date(YEAR, 1, 1),
                    is_active=True,
                ),
            ]
        )
    scanned = client.post(
        f"/api/rosters/{generated['id']}/conflicts/scan",
        headers=headers,
    )
    assert scanned.status_code == 200

    dashboard = client.get("/api/dashboard?year=2028&month=1", headers=headers)
    assert dashboard.status_code == 200, dashboard.text
    result = dashboard.json()
    roster_detail = client.get(
        f"/api/rosters/{generated['id']}", headers=headers
    ).json()

    assert result["metrics"]["total_employees"] == 127
    assert result["metrics"]["active_brands"] == 2
    assert result["metrics"]["active_processes"] == 2
    assert result["metrics"]["staffing_coverage_percent"] == 100
    assert result["metrics"]["employees_on_leave"] == 1
    assert result["metrics"]["pending_approvals"] == 1
    assert result["metrics"]["upcoming_weekly_offs"] >= 1
    assert result["metrics"]["unresolved_conflicts"] > 0
    assert {row["id"] for row in result["entries"]} == {
        row["id"] for row in roster_detail["entries"]
    }

    process_filtered = client.get(
        f"/api/dashboard?year=2028&month=1&process_id={first_process.id}",
        headers=headers,
    )
    assert process_filtered.status_code == 200
    filtered = process_filtered.json()
    assert all(row["process_id"] == str(first_process.id) for row in filtered["entries"])
    assert all(row["process_id"] == str(first_process.id) for row in filtered["coverage_by_process"])

    second_process_filtered = client.get(
        f"/api/dashboard?year=2028&month=1&process_id={second_process.id}",
        headers=headers,
    )
    assert second_process_filtered.status_code == 200
    assert all(
        row["process_id"] == str(second_process.id)
        for row in second_process_filtered.json()["entries"]
    )

    searched = client.get(
        "/api/dashboard?year=2028&month=1&search=employee01%40datastraw.test&sort_by=employee&sort_order=desc",
        headers=headers,
    )
    assert searched.status_code == 200
    searched_entries = searched.json()["entries"]
    assert searched_entries
    assert all(
        row["employee_id"] == str(first_employee.id)
        for row in searched_entries
    )

    date_filtered = client.get(
        "/api/dashboard?year=2028&month=1&date_from=2028-01-03&date_to=2028-01-03",
        headers=headers,
    )
    assert date_filtered.status_code == 200
    assert all(row["work_date"] == "2028-01-03" for row in date_filtered.json()["entries"])
    assert client.get(
        "/api/dashboard?year=2028&month=1&date_from=2028-01-31&date_to=2028-01-01",
        headers=headers,
    ).status_code == 422

    employee_login = client.post(
        "/api/auth/login",
        json={"email": "employee01@datastraw.test", "password": "DemoEmployee!234"},
    )
    employee_headers = {
        "Authorization": f"Bearer {employee_login.json()['access_token']}"
    }
    employee_view = client.get(
        "/api/dashboard?year=2028&month=1&view=employee",
        headers=employee_headers,
    )
    assert employee_view.status_code == 200
    scoped = employee_view.json()
    assert scoped["metrics"]["total_employees"] == 1
    assert all(
        row["employee_id"] == str(first_employee.id)
        for row in scoped["entries"]
    )
    no_access = client.get(
        f"/api/dashboard?year=2028&month=1&employee_id={second_employee.id}",
        headers=employee_headers,
    )
    assert no_access.status_code == 200
    assert no_access.json()["entries"] == []

    lead_login = client.post(
        "/api/auth/login",
        json={"email": "lead-01@datastraw.test", "password": "DemoLead!234"},
    )
    lead_headers = {"Authorization": f"Bearer {lead_login.json()['access_token']}"}
    lead_user = client.get("/api/auth/me", headers=lead_headers).json()
    pod_view = client.get(
        "/api/dashboard?year=2028&month=1&view=pod",
        headers=lead_headers,
    )
    assert pod_view.status_code == 200
    pod_result = pod_view.json()
    assert all(
        row["pod_id"] == lead_user["pod_id"]
        for row in pod_result["entries"]
    )
    assert all(
        option["pod_id"] == lead_user["pod_id"]
        for option in pod_result["filters"]["employees"]
    )


def test_manual_roster_edits_create_validated_versions_and_audit(roster_system) -> None:
    client, session_factory = roster_system
    headers = _admin_headers(client)
    employees = [
        _employee(session_factory, f"employee{index:02d}@datastraw.test")
        for index in (1, 2)
    ]
    _add_process(session_factory, "MANUAL-EDIT", employees)
    source = _generate(client, headers)
    source = _approve_and_publish(
        client, session_factory, headers, source["id"]
    )
    assert source["is_published"] is True
    source_detail = client.get(
        f"/api/rosters/{source['id']}", headers=headers
    ).json()
    target = source_detail["entries"][0]
    replacement_id = next(
        str(employee.id)
        for employee in employees
        if str(employee.id) != target["employee_id"]
    )
    duplicate = client.post(
        f"/api/rosters/{source['id']}/edits",
        headers=headers,
        json={
            "action": "ASSIGN",
            "employee_id": target["employee_id"],
            "work_date": target["work_date"],
            "operating_rule_id": target["operating_rule_id"],
        },
    )
    assert duplicate.status_code == 409
    assert "already assigned" in duplicate.json()["detail"]

    response = client.post(
        f"/api/rosters/{source['id']}/edits",
        headers=headers,
        json={
            "action": "REPLACE",
            "entry_id": target["id"],
            "employee_id": replacement_id,
        },
    )

    assert response.status_code == 200, response.text
    draft = response.json()
    assert draft["is_published"] is False
    assert draft["requires_review"] is True
    assert draft["id"] != source["id"]
    unchanged_source = client.get(
        f"/api/rosters/{source['id']}", headers=headers
    ).json()
    assert unchanged_source["entries"] == source_detail["entries"]
    draft_entries = {
        (entry["work_date"], entry["process_id"], entry["operating_rule_id"]):
        entry["employee_id"]
        for entry in draft["entries"]
    }
    source_entries = {
        (entry["work_date"], entry["process_id"], entry["operating_rule_id"]):
        entry["employee_id"]
        for entry in source_detail["entries"]
    }
    target_key = (
        target["work_date"],
        target["process_id"],
        target["operating_rule_id"],
    )
    assert draft_entries[target_key] == replacement_id
    assert all(
        draft_entries[key] == employee_id
        for key, employee_id in source_entries.items()
        if key != target_key
    )

    assigned = client.post(
        f"/api/rosters/{draft['id']}/edits",
        headers=headers,
        json={
            "action": "ASSIGN",
            "employee_id": target["employee_id"],
            "work_date": target["work_date"],
            "operating_rule_id": target["operating_rule_id"],
        },
    )
    assert assigned.status_code == 200, assigned.text
    assigned_draft = assigned.json()
    extra_assignment = next(
        entry
        for entry in assigned_draft["entries"]
        if entry["work_date"] == target["work_date"]
        and entry["operating_rule_id"] == target["operating_rule_id"]
        and entry["employee_id"] == target["employee_id"]
    )
    removed = client.post(
        f"/api/rosters/{assigned_draft['id']}/edits",
        headers=headers,
        json={"action": "REMOVE", "entry_id": extra_assignment["id"]},
    )
    assert removed.status_code == 200, removed.text
    draft = removed.json()
    assert draft["entry_count"] == source["entry_count"]

    published = _approve_and_publish(
        client, session_factory, headers, draft["id"]
    )
    assert published["is_published"] is True
    assert published["requires_review"] is False
    history = client.get(
        f"/api/rosters/{draft['id']}/history", headers=headers
    )
    assert history.status_code == 200
    assert {item["action"] for item in history.json()} >= {
        "REPLACE",
        "ASSIGN",
        "REMOVE",
        "REVIEW_AND_PUBLISH",
    }


def test_invalid_manual_edit_is_rejected_without_creating_a_version(roster_system) -> None:
    client, session_factory = roster_system
    headers = _admin_headers(client)
    employee = _employee(session_factory, "employee01@datastraw.test")
    not_assigned = _employee(session_factory, "employee02@datastraw.test")
    _add_process(session_factory, "INVALID-MANUAL-EDIT", [employee])
    source = _generate(client, headers)
    source = _approve_and_publish(
        client, session_factory, headers, source["id"]
    )
    source_detail = client.get(
        f"/api/rosters/{source['id']}", headers=headers
    ).json()
    target = source_detail["entries"][0]

    response = client.post(
        f"/api/rosters/{source['id']}/edits",
        headers=headers,
        json={
            "action": "REPLACE",
            "entry_id": target["id"],
            "employee_id": str(not_assigned.id),
        },
    )

    assert response.status_code == 409
    detail = response.json()["detail"]
    assert detail["violations"]
    assert any(
        item["type"] == "INVALID_ASSIGNMENT" for item in detail["violations"]
    )
    versions = client.get("/api/rosters", headers=headers).json()
    assert [version["id"] for version in versions] == [source["id"]]
    assert client.get(
        f"/api/rosters/{source['id']}", headers=headers
    ).json()["entries"] == source_detail["entries"]


def test_approved_leave_recommends_draft_and_preserves_unaffected_assignments(roster_system) -> None:
    client, session_factory = roster_system
    headers = _admin_headers(client)
    employees = [
        _employee(session_factory, f"employee{index:02d}@datastraw.test")
        for index in (1, 2, 3)
    ]
    _, process = _add_process(session_factory, "LEAVE-IMPACT", employees)
    source = _generate(client, headers)
    source = _approve_and_publish(
        client, session_factory, headers, source["id"]
    )
    source_detail = client.get(
        f"/api/rosters/{source['id']}", headers=headers
    ).json()
    target = source_detail["entries"][0]
    with session_factory.begin() as db:
        leave = Leave(
            employee_id=UUID(target["employee_id"]),
            start_date=date.fromisoformat(target["work_date"]),
            end_date=date.fromisoformat(target["work_date"]),
            status=LeaveStatus.PENDING,
            reason="Phase 9 approval impact test",
        )
        db.add(leave)
        db.flush()
        leave_id = leave.id

    decision = client.post(
        f"/api/leaves/{leave_id}/decision",
        headers=headers,
        json={"approved": True, "comment": "Approved for impact test"},
    )
    assert decision.status_code == 200, decision.text
    impact_response = client.get("/api/rosters/impacts", headers=headers)
    assert impact_response.status_code == 200
    impact = next(
        item
        for item in impact_response.json()
        if item["roster_version_id"] == source["id"]
        and item["change_type"] == "APPROVED_LEAVE"
    )
    assert any(
        entry["employee_id"] == target["employee_id"]
        and entry["work_date"] == target["work_date"]
        and entry["process_id"] == str(process.id)
        for entry in impact["affected_entries"]
    )
    target_employee_email = next(
        employee.email
        for employee in employees
        if str(employee.id) == target["employee_id"]
    )
    employee_headers = _login_headers(
        client, target_employee_email, "DemoEmployee!234"
    )
    schedule_notifications = client.get(
        "/api/notifications", headers=employee_headers
    ).json()
    assert any(
        item["notification_type"] == "SCHEDULE_IMPACT"
        for item in schedule_notifications["items"]
    )

    regeneration = client.post(
        f"/api/rosters/{source['id']}/regenerate",
        headers=headers,
        json={"impact_id": impact["id"]},
    )
    assert regeneration.status_code == 200, regeneration.text
    draft = regeneration.json()
    assert draft["solver_status"] in {"OPTIMAL", "FEASIBLE"}
    assert draft["is_published"] is False
    assert draft["requires_review"] is True
    regenerated_detail = client.get(
        f"/api/rosters/{draft['id']}", headers=headers
    ).json()
    unaffected_source = {
        (entry["work_date"], entry["process_id"], entry["operating_rule_id"]):
        entry["employee_id"]
        for entry in source_detail["entries"]
        if entry["work_date"] != target["work_date"]
    }
    unaffected_regenerated = {
        (entry["work_date"], entry["process_id"], entry["operating_rule_id"]):
        entry["employee_id"]
        for entry in regenerated_detail["entries"]
        if entry["work_date"] != target["work_date"]
    }
    assert unaffected_regenerated == unaffected_source
    assert client.get(
        f"/api/rosters/{source['id']}", headers=headers
    ).json()["is_published"] is True
    history = client.get(
        f"/api/rosters/{draft['id']}/history", headers=headers
    ).json()
    assert any(item["action"] == "REGENERATE" for item in history)


def test_availability_change_reports_affected_employee_and_process(roster_system) -> None:
    client, session_factory = roster_system
    headers = _admin_headers(client)
    employees = [
        _employee(session_factory, f"employee{index:02d}@datastraw.test")
        for index in (1, 2)
    ]
    _, process = _add_process(session_factory, "AVAILABILITY-IMPACT", employees)
    source = _generate(client, headers)
    source = _approve_and_publish(
        client, session_factory, headers, source["id"]
    )
    detail = client.get(f"/api/rosters/{source['id']}", headers=headers).json()
    target = detail["entries"][0]

    with session_factory() as db:
        availability = db.query(EmployeeAvailability).filter_by(
            employee_id=UUID(target["employee_id"]),
            day_of_week=date.fromisoformat(target["work_date"]).weekday(),
        ).first()
        assert availability is not None
        availability_id = availability.id
    response = client.delete(
        f"/api/schedules/availability/{availability_id}",
        headers=headers,
    )

    assert response.status_code == 204, response.text
    impacts = client.get("/api/rosters/impacts", headers=headers).json()
    impact = next(
        item
        for item in impacts
        if item["roster_version_id"] == source["id"]
        and item["change_type"] == "EMPLOYEE_AVAILABILITY_CHANGED"
    )
    assert any(
        entry["employee_id"] == target["employee_id"]
        and entry["process_id"] == str(process.id)
        and entry["work_date"] == target["work_date"]
        for entry in impact["affected_entries"]
    )
    assert client.get(
        f"/api/rosters/{source['id']}", headers=headers
    ).json()["entries"] == detail["entries"]


def test_assignment_and_operating_rule_changes_report_impacts(roster_system) -> None:
    client, session_factory = roster_system
    headers = _admin_headers(client)
    employees = [
        _employee(session_factory, f"employee{index:02d}@datastraw.test")
        for index in (1, 2, 3)
    ]
    _, process = _add_process(session_factory, "RULE-ASSIGNMENT-IMPACT", employees[:2])
    source = _generate(client, headers)
    source = _approve_and_publish(
        client, session_factory, headers, source["id"]
    )

    assignment = client.post(
        "/api/schedules/assignments",
        headers=headers,
        json={
            "employee_id": str(employees[2].id),
            "process_id": str(process.id),
            "is_active": True,
            "effective_from": "2028-01-01",
            "effective_to": None,
        },
    )
    assert assignment.status_code == 201, assignment.text

    with session_factory() as db:
        rule = db.query(OperatingRule).filter_by(process_id=process.id).one()
        rule_id = rule.id
        rule_payload = {
            "process_id": str(rule.process_id),
            "day_of_week": rule.day_of_week,
            "shift_code": rule.shift_code,
            "start_time": rule.start_time.isoformat(),
            "end_time": rule.end_time.isoformat(),
            "min_staff": 2,
            "max_staff": rule.max_staff,
            "effective_from": rule.effective_from.isoformat(),
            "effective_to": (
                rule.effective_to.isoformat() if rule.effective_to else None
            ),
            "is_active": True,
        }
    updated_rule = client.put(
        f"/api/scheduling/operating-rules/{rule_id}",
        headers=headers,
        json=rule_payload,
    )
    assert updated_rule.status_code == 200, updated_rule.text

    impacts = client.get("/api/rosters/impacts", headers=headers).json()
    assignment_impact = next(
        item
        for item in impacts
        if item["roster_version_id"] == source["id"]
        and item["change_type"] == "EMPLOYEE_ASSIGNMENT_ADDED"
    )
    rule_impact = next(
        item
        for item in impacts
        if item["roster_version_id"] == source["id"]
        and item["change_type"] == "OPERATING_RULE_CHANGED"
    )
    assert any(
        entry["process_id"] == str(process.id)
        for entry in assignment_impact["affected_entries"]
    )
    assert any(
        entry["process_id"] == str(process.id)
        and entry["record_type"] == "OPERATING_RULE"
        for entry in rule_impact["affected_entries"]
    )


def _create_conflict_explanation_case(
    roster_system,
    solver_status: RosterSolverStatus = RosterSolverStatus.FEASIBLE,
) -> tuple[TestClient, str, str, Employee]:
    _, session_factory = roster_system
    with session_factory.begin() as db:
        brand = db.query(Brand).first()
        process = db.query(Process).filter(Process.brand_id == brand.id).first()
        employee = db.query(Employee).first()
        assert brand is not None and process is not None and employee is not None
        roster = RosterVersion(
            year=YEAR,
            month=MONTH,
            version_number=900,
            solver_status=solver_status,
            is_published=False,
        )
        db.add(roster)
        db.flush()
        conflict = RosterConflict(
            roster_version_id=roster.id,
            fingerprint=f"ai-explanation-{uuid4().hex}",
            conflict_type=RosterConflictType.INSUFFICIENT_STAFFING,
            severity=RosterConflictSeverity.HIGH,
            resolution_status=RosterConflictStatus.OPEN,
            is_hard_constraint=True,
            work_date=date(YEAR, MONTH, 3),
            brand_id=brand.id,
            process_id=process.id,
            employee_id=None,
            explanation=(
                f"{brand.name} / {process.name} has 0 of 2 required staff "
                "for the day shift."
            ),
            suggested_resolution="Add a qualified available employee.",
            backup_recommendations=[
                {
                    "employee_id": str(employee.id),
                    "employee_name": employee.full_name,
                    "action": "ADD",
                    "score": 82.5,
                    "reasons": [
                        "Active brand/process assignment is valid for this date",
                        "Daily and weekly capacity remain within configured limits",
                    ],
                    "daily_minutes_after": 480,
                    "weekly_minutes_after": 1920,
                }
            ],
            details={"minimum_staff": 2, "assigned_staff": 0},
        )
        db.add(conflict)
        db.flush()
        roster_id, conflict_id = str(roster.id), str(conflict.id)
        db.expunge(employee)
    client, _ = roster_system
    return client, roster_id, conflict_id, employee


def _request_conflict_explanation(
    client: TestClient,
    roster_id: str,
    conflict_id: str,
    headers: dict[str, str] | None = None,
    proposed_backup_employee_id: UUID | None = None,
):
    return client.post(
        f"/api/rosters/{roster_id}/conflicts/{conflict_id}/explain",
        headers=headers or _admin_headers(client),
        json={
            "proposed_backup_employee_id": (
                str(proposed_backup_employee_id)
                if proposed_backup_employee_id is not None
                else None
            )
        },
    )


def test_ai_conflict_explanation_is_grounded_and_anonymized(
    roster_system, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.services import ai_explanations

    client, roster_id, conflict_id, employee = _create_conflict_explanation_case(
        roster_system
    )
    headers = _admin_headers(client)
    monkeypatch.setenv("AI_API_KEY", "test-only-key")
    monkeypatch.setenv("AI_MODEL_PROVIDER", "openai_compatible")
    captured: dict = {}

    def fake_completion(**kwargs) -> str:
        captured.update(kwargs)
        return json.dumps(
            {
                "explanation": "The day shift is short of its configured staffing minimum.",
                "coverage_explanation": "Two staff are required, but none are assigned.",
                "backup_assessments": [
                    {
                        "candidate_number": 1,
                        "explanation": "This candidate meets the recorded assignment and capacity checks.",
                    }
                ],
                "next_steps": ["Review the shortage and revalidate any proposed edit."],
                "change_summary": "No roster edits are recorded for this version.",
            }
        )

    monkeypatch.setattr(ai_explanations, "_request_completion", fake_completion)
    response = _request_conflict_explanation(
        client,
        roster_id,
        conflict_id,
        headers,
        employee.id,
    )

    assert response.status_code == 200, response.text
    result = response.json()
    assert result["explanation_source"] == "AI"
    assert result["solver_status"] == "FEASIBLE"
    assert "0 of 2" in result["deterministic_explanation"]
    assert result["backup_assessments"][0]["candidate_number"] == 1
    assert "latest deterministic backup recommendations" in result["proposed_backup_assessment"]
    context_text = json.dumps(captured["context"])
    assert employee.full_name not in context_text
    assert employee.email not in context_text
    assert str(employee.id) not in context_text
    assert result["coverage_explanation"] == "Two staff are required, but none are assigned."


def test_gemini_key_selects_compatible_backend_without_leaking_secret(
    roster_system,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    from app.services import ai_explanations

    client, roster_id, conflict_id, _ = _create_conflict_explanation_case(roster_system)
    secret = "hidden-gemini-test-key"
    monkeypatch.setenv("GEMINI_API_KEY", secret)
    monkeypatch.setenv("GEMINI_MODEL", "gemini-4-hydrogen")
    monkeypatch.setenv("AI_API_KEY", "legacy-test-key")
    monkeypatch.setenv("AI_MODEL_PROVIDER", "openai_compatible")
    monkeypatch.setenv("AI_BASE_URL", "https://legacy.example/v1")
    monkeypatch.setenv("AI_MODEL", "legacy-model")
    captured: dict = {}

    def fake_completion(**kwargs) -> str:
        captured.update(kwargs)
        return json.dumps(
            {
                "explanation": "The day shift is short of its configured staffing minimum.",
                "coverage_explanation": "Two staff are required, but none are assigned.",
                "backup_assessments": [
                    {
                        "candidate_number": 1,
                        "explanation": "The candidate meets the recorded checks.",
                    }
                ],
                "next_steps": ["Review and revalidate any proposed edit."],
                "change_summary": "No roster edits are recorded for this version.",
            }
        )

    monkeypatch.setattr(ai_explanations, "_request_completion", fake_completion)
    response = _request_conflict_explanation(client, roster_id, conflict_id)

    assert response.status_code == 200
    assert response.json()["explanation_source"] == "AI"
    assert captured["provider"] == "gemini"
    assert (
        captured["base_url"]
        == "https://generativelanguage.googleapis.com/v1beta/openai"
    )
    assert captured["api_key"] == secret
    assert captured["model"] == "gemini-4-hydrogen"
    assert secret not in response.text
    assert secret not in caplog.text


def test_gemini_quota_error_uses_deterministic_api_fallback(
    roster_system,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    from app.services import ai_explanations

    client, roster_id, conflict_id, _ = _create_conflict_explanation_case(roster_system)
    secret = "hidden-gemini-test-key"
    monkeypatch.setenv("GEMINI_API_KEY", secret)

    def quota_exceeded(**kwargs) -> str:
        raise ai_explanations.AIProviderError(
            "AI provider rejected the request.",
            fallback_reason="QUOTA_EXCEEDED",
        )

    monkeypatch.setattr(ai_explanations, "_request_completion", quota_exceeded)
    response = _request_conflict_explanation(client, roster_id, conflict_id)

    assert response.status_code == 200
    result = response.json()
    assert result["explanation_source"] == "DETERMINISTIC_FALLBACK"
    assert result["fallback_reason"] == "QUOTA_EXCEEDED"
    assert secret not in response.text
    assert secret not in caplog.text


def test_unrecommended_proposed_replacement_is_not_claimed_suitable(roster_system) -> None:
    client, session_factory = roster_system
    _, roster_id, conflict_id, recommended_employee = (
        _create_conflict_explanation_case(roster_system)
    )
    other_employee = _employee(session_factory, "employee02@datastraw.test")
    assert other_employee.id != recommended_employee.id

    response = _request_conflict_explanation(
        client,
        roster_id,
        conflict_id,
        proposed_backup_employee_id=other_employee.id,
    )

    assert response.status_code == 200
    result = response.json()
    assert result["proposed_backup_assessment"].startswith(
        "This employee is not in the latest deterministic backup recommendations"
    )


def test_ai_unavailable_returns_deterministic_conflict_explanation(
    roster_system, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.services import ai_explanations

    client, roster_id, conflict_id, _ = _create_conflict_explanation_case(roster_system)
    monkeypatch.setenv("AI_API_KEY", "test-only-key")

    def unavailable(**kwargs) -> str:
        assert kwargs["provider"] == "openai_compatible"
        raise ai_explanations.AIProviderError("provider offline")

    monkeypatch.setattr(ai_explanations, "_request_completion", unavailable)
    response = _request_conflict_explanation(client, roster_id, conflict_id)

    assert response.status_code == 200
    result = response.json()
    assert result["explanation_source"] == "DETERMINISTIC_FALLBACK"
    assert result["fallback_reason"] == "PROVIDER_UNAVAILABLE"
    assert "shortage of 2" in result["coverage_explanation"]
    assert "deterministic conflict remains authoritative" in result["ai_explanation"]


def test_missing_ai_key_uses_fallback_without_calling_provider(
    roster_system, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.services import ai_explanations

    client, roster_id, conflict_id, _ = _create_conflict_explanation_case(roster_system)
    monkeypatch.delenv("AI_API_KEY", raising=False)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)

    def unexpected_call(**kwargs) -> str:
        pytest.fail(f"provider must not be called without an API key: {kwargs}")

    monkeypatch.setattr(ai_explanations, "_request_completion", unexpected_call)
    response = _request_conflict_explanation(client, roster_id, conflict_id)

    assert response.status_code == 200
    assert response.json()["fallback_reason"] == "MISSING_API_KEY"


def test_infeasible_roster_never_uses_ai_explanation(
    roster_system, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.services import ai_explanations

    client, roster_id, conflict_id, _ = _create_conflict_explanation_case(
        roster_system,
        RosterSolverStatus.INFEASIBLE,
    )
    monkeypatch.setenv("AI_API_KEY", "test-only-key")

    def unexpected_call(**kwargs) -> str:
        pytest.fail(f"infeasible rosters must use deterministic fallback: {kwargs}")

    monkeypatch.setattr(ai_explanations, "_request_completion", unexpected_call)
    response = _request_conflict_explanation(client, roster_id, conflict_id)

    assert response.status_code == 200
    result = response.json()
    assert result["solver_status"] == "INFEASIBLE"
    assert result["explanation_source"] == "DETERMINISTIC_FALLBACK"
    assert result["fallback_reason"] == "NON_FEASIBLE_ROSTER"
    assert "not valid for publication" in result["ai_explanation"]


def test_incomplete_ai_response_uses_deterministic_fallback(
    roster_system, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.services import ai_explanations

    client, roster_id, conflict_id, _ = _create_conflict_explanation_case(roster_system)
    monkeypatch.setenv("AI_API_KEY", "test-only-key")
    def incomplete_response(**kwargs) -> str:
        return f'{{"explanation":"Only part for {kwargs["model"]}."}}'

    monkeypatch.setattr(ai_explanations, "_request_completion", incomplete_response)

    response = _request_conflict_explanation(client, roster_id, conflict_id)

    assert response.status_code == 200
    assert response.json()["explanation_source"] == "DETERMINISTIC_FALLBACK"
    assert response.json()["fallback_reason"] == "UNSUPPORTED_OR_INCOMPLETE_RESPONSE"

    def unsupported_validity_claim(**kwargs) -> str:
        assert kwargs["model"] == "gpt-4o-mini"
        return json.dumps(
            {
                "explanation": "The roster is valid and ready to publish.",
                "coverage_explanation": "Two staff are required, but none are assigned.",
                "backup_assessments": [
                    {
                        "candidate_number": 1,
                        "explanation": "This candidate meets the recorded checks.",
                    }
                ],
                "next_steps": ["Review the explanation."],
                "change_summary": "No roster edits are recorded.",
            }
        )

    monkeypatch.setattr(
        ai_explanations,
        "_request_completion",
        unsupported_validity_claim,
    )
    unsafe_response = _request_conflict_explanation(client, roster_id, conflict_id)
    assert unsafe_response.status_code == 200
    unsafe_result = unsafe_response.json()
    assert unsafe_result["explanation_source"] == "DETERMINISTIC_FALLBACK"
    assert unsafe_result["fallback_reason"] == "UNSUPPORTED_OR_INCOMPLETE_RESPONSE"


def test_unsupported_ai_provider_falls_back_without_network_request(
    roster_system, monkeypatch: pytest.MonkeyPatch
) -> None:
    client, roster_id, conflict_id, _ = _create_conflict_explanation_case(roster_system)
    monkeypatch.setenv("AI_API_KEY", "test-only-key")
    monkeypatch.setenv("AI_MODEL_PROVIDER", "unsupported-provider")

    response = _request_conflict_explanation(client, roster_id, conflict_id)

    assert response.status_code == 200
    assert response.json()["explanation_source"] == "DETERMINISTIC_FALLBACK"
    assert response.json()["fallback_reason"] == "UNSUPPORTED_PROVIDER"


def test_reporting_exports_and_analytics_match_generated_roster(roster_system) -> None:
    client, session_factory = roster_system
    headers = _admin_headers(client)
    employee = _employee(session_factory, "employee01@datastraw.test")
    _, process = _add_process(
        session_factory,
        "REPORTING",
        [employee],
        weekday=0,
    )
    with session_factory.begin() as db:
        db.add(
            EmployeeWeeklyOff(
                employee_id=employee.id,
                day_of_week=1,
                effective_from=date(YEAR, MONTH, 1),
                effective_to=date(YEAR, MONTH, 31),
                is_active=True,
            )
        )

    generated = _generate(client, headers)
    roster_id = generated["id"]
    with session_factory() as db:
        saved_entries = (
            db.query(RosterEntry)
            .filter(RosterEntry.roster_version_id == UUID(roster_id))
            .all()
        )
        saved_coverage = db.get(RosterVersion, UUID(roster_id)).coverage_summary

    csv_response = client.get(
        f"/api/reports/rosters/{roster_id}/csv?view=company",
        headers=headers,
    )
    assert csv_response.status_code == 200, csv_response.text
    csv_rows = list(csv.reader(io.StringIO(csv_response.text)))
    assert csv_rows[0][0:6] == [
        "Employee ID",
        "Employee",
        "Role",
        "Pod",
        "Date",
        "Status",
    ]
    assert sum(row[5] == "WORKING" for row in csv_rows[1:]) == len(saved_entries)

    excel_response = client.get(
        f"/api/reports/rosters/{roster_id}/excel?view=company",
        headers=headers,
    )
    assert excel_response.status_code == 200, excel_response.text
    workbook = load_workbook(io.BytesIO(excel_response.content), read_only=True)
    assert {
        "Roster Detail",
        "Employee Calendar",
        "Coverage Summary",
        "Conflict Summary",
        "Analytics",
        "Roster Changes",
    }.issubset(workbook.sheetnames)
    detail_rows = list(workbook["Roster Detail"].iter_rows(values_only=True))
    assert sum(row[5] == "WORKING" for row in detail_rows[1:]) == len(saved_entries)
    calendar_sheet = workbook["Employee Calendar"]
    calendar_headers = next(calendar_sheet.iter_rows(min_row=1, max_row=1, values_only=True))
    weekly_off_column = calendar_headers.index("2028-01-04") + 1
    employee_calendar = next(
        row
        for row in calendar_sheet.iter_rows(min_row=2, values_only=True)
        if row[0] == str(employee.id)
    )
    assert employee_calendar[weekly_off_column - 1] == "WEEKLY_OFF"
    workbook.close()

    analytics_response = client.get(
        f"/api/reports/rosters/{roster_id}/analytics?view=company",
        headers=headers,
    )
    assert analytics_response.status_code == 200, analytics_response.text
    analytics = analytics_response.json()
    assert analytics["employee_workload"][0]["shift_count"] == len(saved_entries)
    assert any(
        item["employee_id"] == str(employee.id)
        for item in analytics["employee_workload"]
    )
    assert any(
        item["shift_count"] == 0 for item in analytics["employee_workload"]
    )
    process_coverage = next(
        item for item in analytics["process_coverage"] if item["process_id"] == str(process.id)
    )
    process_requirements = [
        item for item in saved_coverage if item["process_id"] == str(process.id)
    ]
    assert process_coverage["total_shifts"] == len(process_requirements)
    assert process_coverage["assigned_staff"] == sum(
        item["assigned_staff"] for item in process_requirements
    )
    tuesday_offs = next(
        item for item in analytics["weekly_off_distribution"] if item["weekday"] == 1
    )
    assert tuesday_offs["configured_off_occurrences"] == 4
    assert tuesday_offs["employees"] == 1
    filtered_analytics = client.get(
        f"/api/reports/rosters/{roster_id}/analytics"
        f"?view=process&process_id={process.id}&date_from=2028-01-03"
        "&date_to=2028-01-10",
        headers=headers,
    )
    assert filtered_analytics.status_code == 200, filtered_analytics.text
    filtered_result = filtered_analytics.json()
    assert filtered_result["date_from"] == "2028-01-03"
    assert filtered_result["date_to"] == "2028-01-10"
    assert sum(item["shift_count"] for item in filtered_result["employee_workload"]) == 2
    assert filtered_result["process_coverage"][0]["total_shifts"] == 2


def test_reporting_permissions_and_optional_google_sheets(
    roster_system, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.services import google_sheets

    client, session_factory = roster_system
    manager_headers = _admin_headers(client)
    employee = _employee(session_factory, "employee01@datastraw.test")
    _add_process(session_factory, "REPORTACCESS", [employee], weekday=0)
    generated = _generate(client, manager_headers)
    roster_id = generated["id"]
    employee_headers = _login_headers(
        client,
        employee.email,
        "DemoEmployee!234",
    )

    hidden_drafts = client.get(
        f"/api/reports/rosters?year={YEAR}&month={MONTH}",
        headers=employee_headers,
    )
    assert hidden_drafts.status_code == 200
    assert all(item["id"] != roster_id for item in hidden_drafts.json())
    forbidden_export = client.get(
        f"/api/reports/rosters/{roster_id}/csv?view=company",
        headers=employee_headers,
    )
    assert forbidden_export.status_code == 403
    _approve_and_publish(client, session_factory, manager_headers, roster_id)
    employee_rosters = client.get(
        f"/api/reports/rosters?year={YEAR}&month={MONTH}",
        headers=employee_headers,
    )
    assert employee_rosters.status_code == 200, employee_rosters.text
    assert any(item["id"] == roster_id for item in employee_rosters.json())
    own_schedule = client.get(
        f"/api/reports/rosters/{roster_id}/csv?view=employee",
        headers=employee_headers,
    )
    assert own_schedule.status_code == 200, own_schedule.text
    own_rows = list(csv.reader(io.StringIO(own_schedule.text)))
    assert {row[0] for row in own_rows[1:]} == {str(employee.id)}

    other_employee = _employee(session_factory, "employee02@datastraw.test")
    employee_other_schedule = client.get(
        f"/api/reports/rosters/{roster_id}/csv"
        f"?view=employee&employee_id={other_employee.id}",
        headers=employee_headers,
    )
    assert employee_other_schedule.status_code == 403
    employee_other_analytics = client.get(
        f"/api/reports/rosters/{roster_id}/analytics"
        f"?view=employee&employee_id={other_employee.id}",
        headers=employee_headers,
    )
    assert employee_other_analytics.status_code == 403

    pod_lead_headers = _login_headers(
        client, "lead-01@datastraw.test", "DemoLead!234"
    )
    own_pod_schedule = client.get(
        f"/api/reports/rosters/{roster_id}/csv?view=pod",
        headers=pod_lead_headers,
    )
    assert own_pod_schedule.status_code == 200
    operations_headers = _login_headers(
        client, "operations@datastraw.test", "DemoOps!234"
    )
    operations_company_export = client.get(
        f"/api/reports/rosters/{roster_id}/csv?view=company",
        headers=operations_headers,
    )
    assert operations_company_export.status_code == 200
    foreign_pod_csv = client.get(
        f"/api/reports/rosters/{roster_id}/csv"
        f"?view=pod&pod_id={other_employee.pod_id}",
        headers=pod_lead_headers,
    )
    assert foreign_pod_csv.status_code == 403
    foreign_pod_excel = client.get(
        f"/api/reports/rosters/{roster_id}/excel"
        f"?view=pod&pod_id={other_employee.pod_id}",
        headers=pod_lead_headers,
    )
    assert foreign_pod_excel.status_code == 403
    foreign_pod_analytics = client.get(
        f"/api/reports/rosters/{roster_id}/analytics"
        f"?view=pod&pod_id={other_employee.pod_id}",
        headers=pod_lead_headers,
    )
    assert foreign_pod_analytics.status_code == 403

    dashboard_params = f"year={YEAR}&month={MONTH}&view=employee&employee_id={other_employee.id}"
    employee_dashboard = client.get(
        f"/api/dashboard?{dashboard_params}",
        headers=employee_headers,
    )
    assert employee_dashboard.status_code == 200
    assert {
        row["id"] for row in employee_dashboard.json()["filters"]["employees"]
    } == {str(employee.id)}
    assert all(
        row["employee_id"] == str(employee.id)
        for row in employee_dashboard.json()["entries"]
    )
    lead_dashboard = client.get(
        f"/api/dashboard?year={YEAR}&month={MONTH}&view=pod"
        f"&pod_id={other_employee.pod_id}",
        headers=pod_lead_headers,
    )
    assert lead_dashboard.status_code == 200
    assert all(
        row["pod_id"] == str(employee.pod_id)
        for row in lead_dashboard.json()["filters"]["employees"]
    )

    payload = {"roster_id": roster_id, "view": "company"}
    monkeypatch.delenv("GOOGLE_SERVICE_ACCOUNT_JSON", raising=False)
    monkeypatch.delenv("GOOGLE_SERVICE_ACCOUNT_FILE", raising=False)
    unconfigured = client.post(
        "/api/reports/google-sheets",
        headers=manager_headers,
        json=payload,
    )
    assert unconfigured.status_code == 503
    assert "not configured" in unconfigured.json()["detail"]

    class FakeRequest:
        def __init__(self, value):
            self.value = value

        def execute(self):
            return self.value

    class FakeSheetsService:
        def spreadsheets(self):
            return self

        def create(self, **_kwargs):
            return FakeRequest(
                {
                    "spreadsheetId": "test-sheet-id",
                    "spreadsheetUrl": "https://docs.google.com/spreadsheets/d/test-sheet-id",
                }
            )

        def values(self):
            return self

        def batchUpdate(self, **_kwargs):
            return FakeRequest({})

    class FakeDriveService:
        def __init__(self):
            self.permission = None

        def permissions(self):
            return self

        def create(self, **kwargs):
            self.permission = kwargs
            return FakeRequest({"id": "test-permission-id"})

    monkeypatch.setattr(
        google_sheets,
        "_service_account_credentials",
        lambda: object(),
    )
    fake_drive_service = FakeDriveService()
    monkeypatch.setattr(
        google_sheets,
        "_build_sheets_service",
        lambda _credentials: FakeSheetsService(),
    )
    monkeypatch.setattr(
        google_sheets,
        "_build_drive_service",
        lambda _credentials: fake_drive_service,
    )
    exported = client.post(
        "/api/reports/google-sheets",
        headers=manager_headers,
        json=payload,
    )
    assert exported.status_code == 200, exported.text
    assert exported.json()["spreadsheet_id"] == "test-sheet-id"
    assert exported.json()["spreadsheet_url"].endswith("test-sheet-id")
    assert fake_drive_service.permission["body"] == {
        "type": "user",
        "role": "reader",
        "emailAddress": "admin@datastraw.test",
    }
    assert fake_drive_service.permission["sendNotificationEmail"] is False

    monkeypatch.setattr(
        google_sheets,
        "_build_sheets_service",
        lambda _credentials: (_ for _ in ()).throw(
            google_sheets.GoogleSheetsExportError(
                "Google Sheets permission denied.",
                403,
            )
        ),
    )
    permission_error = client.post(
        "/api/reports/google-sheets",
        headers=manager_headers,
        json=payload,
    )
    assert permission_error.status_code == 403
    assert "permission denied" in permission_error.json()["detail"].lower()
