from collections.abc import Generator
from datetime import date, time
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import update
from sqlalchemy.orm import Session, sessionmaker

from app.database import create_database_engine, get_db
from app.main import app
from app.models import (
    Brand,
    Base,
    Employee,
    EmployeeAssignment,
    EmployeeWeeklyOff,
    Holiday,
    HolidayPolicy,
    Leave,
    LeaveStatus,
    OperatingCalendar,
    OperatingRule,
    Process,
)
from app.services.seed import seed_data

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
    response = client.post(
        "/api/auth/login",
        json={"email": "admin@datastraw.test", "password": "DemoAdmin!234"},
    )
    assert response.status_code == 200
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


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
    assert any(item["date"] == "2028-01-03" for item in result["diagnostics"])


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


def test_valid_month_publishes_version_entries_and_coverage(roster_system) -> None:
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
    assert result["is_published"] is True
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


def test_complete_development_seed_produces_a_published_month(client) -> None:
    headers = _admin_headers(client)
    response = client.post(
        "/api/rosters/generate",
        headers=headers,
        json={"month": 1, "year": 2027},
    )

    assert response.status_code == 200
    result = response.json()
    assert result["solver_status"] in {"OPTIMAL", "FEASIBLE"}, result
    assert result["is_published"] is True
    assert result["entry_count"] > 0
    assert result["diagnostics"] == []
