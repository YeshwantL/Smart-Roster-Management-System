from uuid import uuid4

from sqlalchemy import func, select, text
from sqlalchemy.exc import IntegrityError

from app.database import create_database_engine, normalize_database_url
from app.models import (
    Brand,
    CompOffRecord,
    Employee,
    EmployeeAssignment,
    EmployeeAvailability,
    EmployeeScheduleException,
    EmployeeWeeklyOff,
    Holiday,
    HolidayProcessOverride,
    Leave,
    OperatingCalendar,
    OperatingRule,
    Pod,
    Process,
    RosterVersion,
    WeeklyOffPreference,
)
from app.services.seed import reset_and_seed_data, seed_data


def test_database_connection_and_seeded_model_counts(db_session) -> None:
    assert db_session.execute(text("SELECT 1")).scalar_one() == 1
    expected_counts = {
        Employee: 127,
        Pod: 5,
        Brand: 10,
        Process: 40,
        EmployeeAssignment: 45,
        OperatingRule: 202,
        OperatingCalendar: 40,
        EmployeeAvailability: 638,
        EmployeeWeeklyOff: 188,
        EmployeeScheduleException: 1,
        CompOffRecord: 1,
        Leave: 3,
        Holiday: 3,
        HolidayProcessOverride: 1,
        WeeklyOffPreference: 254,
    }
    for model, expected in expected_counts.items():
        assert db_session.scalar(select(func.count()).select_from(model)) == expected


def test_postgresql_url_uses_installed_psycopg_driver() -> None:
    assert normalize_database_url("postgresql://user:pass@localhost/db").startswith(
        "postgresql+psycopg://"
    )
    engine = create_database_engine("postgresql://user:pass@localhost/db")
    try:
        assert engine.dialect.driver == "psycopg"
    finally:
        engine.dispose()


def test_pod_leads_and_employee_brand_process_relationships(db_session) -> None:
    pods = db_session.scalars(select(Pod)).all()
    assert len(pods) == 5
    for pod in pods:
        assert pod.lead_employee is not None
        assert pod.lead_employee.pod_id == pod.id

    assignment = db_session.scalar(select(EmployeeAssignment))
    assert assignment is not None
    assert assignment.process.brand in db_session.scalars(select(Brand)).all()
    assert assignment.process in assignment.employee.assignments[0].process.brand.processes
    assert assignment.employee.pod is not None
    assert assignment.process.operating_calendars
    assert assignment.employee.weekly_offs

    holiday = db_session.scalar(select(Holiday))
    assert holiday is not None
    assert holiday.process_overrides
    assert holiday.process_overrides[0].process.brand is not None


def test_duplicate_employee_process_assignment_is_rejected(db_session) -> None:
    original = db_session.scalar(select(EmployeeAssignment))
    assert original is not None
    duplicate = EmployeeAssignment(
        employee_id=original.employee_id,
        process_id=original.process_id,
    )
    db_session.add(duplicate)

    try:
        db_session.commit()
    except IntegrityError:
        db_session.rollback()
    else:
        raise AssertionError("A duplicate employee/process assignment was accepted")


def test_pod_lead_must_belong_to_that_pod(db_session) -> None:
    employee = db_session.scalar(select(Employee))
    assert employee is not None
    db_session.add(
        Pod(
            id=uuid4(),
            code="INVALID",
            name="Invalid lead test pod",
            lead_employee_id=employee.id,
        )
    )

    try:
        db_session.commit()
    except IntegrityError:
        db_session.rollback()
    else:
        raise AssertionError("A pod with another pod's employee as lead was accepted")


def test_seed_data_is_idempotent(db_session) -> None:
    before = seed_data(db_session)
    after = seed_data(db_session)
    db_session.commit()

    assert after == before


def test_seeded_brands_follow_single_and_multi_employee_distribution(db_session) -> None:
    brands = db_session.scalars(select(Brand)).all()
    single_employee_brands = 0
    multi_employee_brands = 0
    for brand in brands:
        process_ids = [process.id for process in brand.processes]
        assigned_employees = set(
            db_session.scalars(
                select(EmployeeAssignment.employee_id).where(
                    EmployeeAssignment.process_id.in_(process_ids),
                    EmployeeAssignment.is_active.is_(True),
                )
            ).all()
        )
        if len(assigned_employees) == 1:
            single_employee_brands += 1
        elif len(assigned_employees) >= 2:
            multi_employee_brands += 1

    assert single_employee_brands == 8
    assert multi_employee_brands == 2


def test_reset_and_seed_data_clears_operations_and_restores_defaults(db_session) -> None:
    db_session.add(
        Brand(
            id=uuid4(),
            code="CUSTOM",
            name="Custom Test Brand",
            client_name="Custom Test Brand",
        )
    )
    db_session.flush()
    assert db_session.scalar(select(func.count()).select_from(Brand)) == 11

    counts = reset_and_seed_data(db_session)
    db_session.commit()

    assert counts["brands"] == 10
    assert counts["employees"] == 127
    assert counts["employee_assignments"] == 45
    assert db_session.scalar(select(func.count()).select_from(RosterVersion)) == 0
