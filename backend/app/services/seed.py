import argparse
import json
from datetime import date, time
from pathlib import Path
from uuid import NAMESPACE_URL, UUID, uuid5

from dotenv import load_dotenv
from sqlalchemy import delete, func, select, text
from sqlalchemy.orm import Session

load_dotenv(Path(__file__).resolve().parents[2] / ".env")

from app.database import SessionLocal
from app.models import (
    Base,
    Brand,
    CompOffRecord,
    CompOffStatus,
    Employee,
    EmployeeAssignment,
    EmployeeAvailability,
    EmployeeRole,
    EmployeeScheduleException,
    EmployeeWeeklyOff,
    Holiday,
    HolidayPolicy,
    HolidayProcessOverride,
    InAppNotification,
    Leave,
    LeaveStatus,
    OperatingCalendar,
    OperatingRule,
    Pod,
    Process,
    RosterApproval,
    RosterChangeImpact,
    RosterConflict,
    RosterEditAudit,
    RosterEntry,
    RosterVersion,
    WeeklyOffPreference,
)
from app.services.security import hash_password

PODS = (
    ("POD-01", "Northstar Pod", "lead-01@datastraw.test", "Morgan Reed"),
    ("POD-02", "Cedar Pod", "lead-02@datastraw.test", "Ellis Quinn"),
    ("POD-03", "Harbor Pod", "lead-03@datastraw.test", "Jordan Bell"),
    ("POD-04", "Willow Pod", "lead-04@datastraw.test", "Remy Sloane"),
    ("POD-05", "Summit Pod", "lead-05@datastraw.test", "Devon Park"),
)

BRANDS = (
    ("JUNIPER", "Juniper Outfitters"),
    ("HARBOR", "Harbor Home"),
    ("CLOUDLINE", "Cloudline Travel"),
    ("NORTHWIND", "Northwind Market"),
    ("EMBEROAK", "Ember & Oak"),
    ("ASTER", "Aster Learning"),
    ("BLUEBIRD", "Bluebird Goods"),
    ("COPPERFIELD", "Copperfield Supply"),
    ("WILLOWWEST", "Willow & West"),
    ("SUNCREST", "Suncrest Wellness"),
)

PROCESSES = (
    ("SUPPORT", "Customer Support", "Respond to customer questions and service cases."),
    ("CLAIMS", "Claims Processing", "Review and process incoming customer claims."),
    ("ORDERS", "Order Management", "Coordinate order updates, returns, and fulfillment."),
    ("QUALITY", "Quality Assurance", "Review service quality and process accuracy."),
)

STAFF_NAMES = (
    "Taylor Finch", "Alex Rowan", "Skylar Moss", "River Lane", "Jamie Alder",
    "Rory Ellis", "Sage Monroe", "Cameron Wren", "Jules Hart", "Dakota Fern",
    "Avery Ash", "Rowan Hollis", "Emery Vale", "Parker Wynn", "Charlie North",
    "Micah Snow", "Finley Gray", "Blair Cedar", "Reese Lark", "Lennox Stone",
    "Drew Marlow", "Kit Rivers", "Arden Birch",
)

PROCESS_HOURS = (
    (time(9, 0), time(12, 0)),
    (time(13, 0), time(15, 0)),
    (time(15, 0), time(17, 0)),
    (time(17, 0), time(18, 0)),
)

MULTI_BRAND_RULES: dict[tuple[str, str], tuple[time, time, int, int]] = {
    ("JUNIPER", "SUPPORT"): (time(8, 0), time(13, 0), 2, 4),
    ("JUNIPER", "CLAIMS"): (time(13, 0), time(17, 0), 1, 3),
    ("JUNIPER", "ORDERS"): (time(13, 0), time(17, 0), 1, 3),
    ("JUNIPER", "QUALITY"): (time(17, 0), time(19, 0), 1, 3),
    ("HARBOR", "SUPPORT"): (time(9, 0), time(13, 0), 1, 3),
    ("HARBOR", "CLAIMS"): (time(13, 0), time(17, 0), 1, 3),
    ("HARBOR", "ORDERS"): (time(13, 0), time(17, 0), 1, 3),
    ("HARBOR", "QUALITY"): (time(9, 0), time(12, 0), 1, 3),
}

MULTI_BRAND_STAFFING: dict[tuple[str, str], tuple[str, ...]] = {
    ("JUNIPER", "SUPPORT"): (
        "employee01@datastraw.test",
        "employee02@datastraw.test",
        "employee03@datastraw.test",
    ),
    ("JUNIPER", "CLAIMS"): ("employee02@datastraw.test",),
    ("JUNIPER", "ORDERS"): ("employee03@datastraw.test",),
    ("JUNIPER", "QUALITY"): (
        "employee01@datastraw.test",
        "employee120@datastraw.test",
    ),
    ("HARBOR", "SUPPORT"): (
        "employee04@datastraw.test",
        "employee05@datastraw.test",
    ),
    ("HARBOR", "CLAIMS"): ("employee05@datastraw.test",),
    ("HARBOR", "ORDERS"): ("employee04@datastraw.test",),
    ("HARBOR", "QUALITY"): (
        "employee06@datastraw.test",
        "employee120@datastraw.test",
    ),
}

PASSWORDS = {
    "admin": "DemoAdmin!234",
    "operations": "DemoOps!234",
    "lead": "DemoLead!234",
    "employee": "DemoEmployee!234",
}
STAFF_COUNT = 120
SUNDAY_WORKER_EMAILS = {
    "employee01@datastraw.test",
    "employee02@datastraw.test",
    "employee07@datastraw.test",
}


def stable_id(entity: str, key: str) -> UUID:
    return uuid5(NAMESPACE_URL, f"datastraw-smart-roster:{entity}:{key}")


def employee_specs() -> list[tuple[str, str, EmployeeRole, str, str]]:
    specs = [
        (
            "admin@datastraw.test",
            "Ari Vale",
            EmployeeRole.ADMIN,
            "POD-01",
            "admin",
        ),
        (
            "operations@datastraw.test",
            "Casey Rowan",
            EmployeeRole.OPERATIONS_MANAGER,
            "POD-01",
            "operations",
        ),
    ]
    for pod_code, _, lead_email, lead_name in PODS:
        specs.append(
            (lead_email, lead_name, EmployeeRole.POD_LEAD, pod_code, "lead")
        )
    for index in range(STAFF_COUNT):
        pod_code = PODS[index % len(PODS)][0]
        specs.append(
            (
                f"employee{index + 1:02d}@datastraw.test",
                STAFF_NAMES[index]
                if index < len(STAFF_NAMES)
                else f"Roster Associate {index + 1:03d}",
                EmployeeRole.EMPLOYEE,
                pod_code,
                "employee",
            )
        )
    return specs


def seed_data(db: Session) -> dict[str, int]:
    pod_by_code = {pod.code: pod for pod in db.scalars(select(Pod)).all()}
    for code, name, lead_email, _ in PODS:
        if code not in pod_by_code:
            pod = Pod(
                id=stable_id("pod", code),
                code=code,
                name=name,
                lead_employee_id=stable_id("employee", lead_email),
            )
            db.add(pod)
            pod_by_code[code] = pod

    seeded_password_hashes: dict[str, str] = {}
    employee_by_email = {
        employee.email: employee
        for employee in db.scalars(select(Employee)).all()
    }
    for email, full_name, role, pod_code, password_group in employee_specs():
        if email in employee_by_email:
            continue
        if password_group not in seeded_password_hashes:
            seeded_password_hashes[password_group] = hash_password(
                PASSWORDS[password_group]
            )
        password_hash = seeded_password_hashes[password_group]
        employee = Employee(
            id=stable_id("employee", email),
            full_name=full_name,
            email=email,
            password_hash=password_hash,
            role=role,
            pod=pod_by_code[pod_code],
        )
        db.add(employee)
        employee_by_email[email] = employee
    db.flush()

    brand_by_code = {brand.code: brand for brand in db.scalars(select(Brand)).all()}
    for code, name in BRANDS:
        if code not in brand_by_code:
            brand = Brand(
                id=stable_id("brand", code),
                code=code,
                name=name,
                client_name=f"{name} Group",
            )
            db.add(brand)
            brand_by_code[code] = brand
    db.flush()

    process_by_key = {
        (process.brand_id, process.code): process
        for process in db.scalars(select(Process)).all()
    }
    for brand_code, _ in BRANDS:
        brand = brand_by_code[brand_code]
        for process_code, name, description in PROCESSES:
            key = (brand.id, process_code)
            if key not in process_by_key:
                process = Process(
                    id=stable_id("process", f"{brand_code}:{process_code}"),
                    brand=brand,
                    code=process_code,
                    name=name,
                    description=description,
                )
                db.add(process)
                process_by_key[key] = process
    db.flush()

    staff_emails = [
        f"employee{index + 1:02d}@datastraw.test"
        for index in range(STAFF_COUNT)
    ]
    target_assignments: dict[UUID, tuple[Employee, Process]] = {}
    for brand_index, (brand_code, _) in enumerate(BRANDS):
        brand = brand_by_code[brand_code]
        for process_index, (process_code, _, _) in enumerate(PROCESSES):
            process = process_by_key[(brand.id, process_code)]
            if (brand_code, process_code) in MULTI_BRAND_STAFFING:
                assigned_staff = MULTI_BRAND_STAFFING[(brand_code, process_code)]
            else:
                assigned_staff = (staff_emails[4 + brand_index],)
            for email in assigned_staff:
                assignment_id = stable_id(
                    "assignment", f"{email}:{brand_code}:{process_code}"
                )
                target_assignments[assignment_id] = (
                    employee_by_email[email],
                    process,
                )

    all_legacy_seeded_assignment_ids = {
        stable_id("assignment", f"{email}:{brand_code}:{process_code}")
        for email in staff_emails
        for brand_code, _ in BRANDS
        for process_code, _, _ in PROCESSES
    }
    for assignment in list(db.scalars(select(EmployeeAssignment)).all()):
        if (
            assignment.id in all_legacy_seeded_assignment_ids
            and assignment.id not in target_assignments
        ):
            db.delete(assignment)
    db.flush()

    existing_assignments = set(
        db.execute(
            select(EmployeeAssignment.employee_id, EmployeeAssignment.process_id)
        ).all()
    )
    for assignment_id, (employee, process) in target_assignments.items():
        assignment_key = (employee.id, process.id)
        if assignment_key not in existing_assignments:
            db.add(
                EmployeeAssignment(
                    id=assignment_id,
                    employee=employee,
                    process=process,
                )
            )
            existing_assignments.add(assignment_key)

    for brand_index, (brand_code, _) in enumerate(BRANDS):
        brand = brand_by_code[brand_code]
        for process_index, (process_code, _, _) in enumerate(PROCESSES):
            process = process_by_key[(brand.id, process_code)]
            if (brand_code, process_code) in MULTI_BRAND_RULES:
                start_time, end_time, min_staff, max_staff = MULTI_BRAND_RULES[
                    (brand_code, process_code)
                ]
            else:
                start_time, end_time = PROCESS_HOURS[process_index]
                min_staff = 1
                max_staff = 2
            existing_rules = {
                rule.day_of_week: rule
                for rule in db.scalars(
                    select(OperatingRule).where(
                        OperatingRule.process_id == process.id,
                        OperatingRule.shift_code == "DAY",
                    )
                ).all()
            }
            for weekday in range(5):
                existing_rule = existing_rules.get(weekday)
                if existing_rule is not None and existing_rule.id == stable_id(
                    "operating-rule",
                    f"{brand_code}:{process_code}:{weekday}:DAY",
                ):
                    existing_rule.min_staff = min_staff
                    existing_rule.max_staff = max_staff
                    existing_rule.start_time = start_time
                    existing_rule.end_time = end_time
                    existing_rule.is_active = True
                elif existing_rule is None:
                    db.add(
                        OperatingRule(
                            id=stable_id(
                                "operating-rule",
                                f"{brand_code}:{process_code}:{weekday}:DAY",
                            ),
                            process=process,
                            day_of_week=weekday,
                            shift_code="DAY",
                            start_time=start_time,
                            end_time=end_time,
                            min_staff=min_staff,
                            max_staff=max_staff,
                            effective_from=date(2026, 1, 1),
                        )
                    )

            sunday_rule = existing_rules.get(6)
            if (brand_index, process_index) in ((0, 0), (2, 0)):
                if sunday_rule is not None and sunday_rule.id == stable_id(
                    "operating-rule", f"{brand_code}:{process_code}:6:DAY"
                ):
                    sunday_rule.min_staff = 1
                    sunday_rule.max_staff = 2
                    sunday_rule.start_time = start_time
                    sunday_rule.end_time = end_time
                    sunday_rule.is_active = True
                elif sunday_rule is None:
                    db.add(
                        OperatingRule(
                            id=stable_id(
                                "operating-rule",
                                f"{brand_code}:{process_code}:6:DAY",
                            ),
                            process=process,
                            day_of_week=6,
                            shift_code="DAY",
                            start_time=start_time,
                            end_time=end_time,
                            min_staff=1,
                            max_staff=2,
                            effective_from=date(2026, 1, 1),
                        )
                    )
            elif sunday_rule is not None and sunday_rule.id == stable_id(
                "operating-rule", f"{brand_code}:{process_code}:6:DAY"
            ):
                db.delete(sunday_rule)

    existing_calendars = {
        (calendar.process_id, calendar.effective_from): calendar
        for calendar in db.scalars(select(OperatingCalendar)).all()
    }
    for brand_index, (brand_code, _) in enumerate(BRANDS):
        brand = brand_by_code[brand_code]
        for process_index, (process_code, _, _) in enumerate(PROCESSES):
            process = process_by_key[(brand.id, process_code)]
            effective_from = date(2026, 1, 1)
            key = (process.id, effective_from)
            policy = (
                HolidayPolicy.OPERATE
                if (brand_index + process_index) % 3 == 2
                else HolidayPolicy.CLOSED
            )
            if key not in existing_calendars:
                db.add(
                    OperatingCalendar(
                        id=stable_id(
                            "operating-calendar", f"{brand_code}:{process_code}:2026"
                        ),
                        process=process,
                        effective_from=date(2026, 1, 1),
                        public_holiday_policy=policy,
                    )
                )
            elif existing_calendars[key].id == stable_id(
                "operating-calendar", f"{brand_code}:{process_code}:2026"
            ):
                existing_calendars[key].public_holiday_policy = policy

    existing_availability = {
        (row.employee_id, row.day_of_week): row
        for row in db.scalars(select(EmployeeAvailability)).all()
    }
    for email, *_ in employee_specs():
        employee = employee_by_email[email]
        for weekday in range(5):
            key = (employee.id, weekday)
            if key not in existing_availability:
                db.add(
                    EmployeeAvailability(
                        id=stable_id("availability", f"{email}:{weekday}"),
                        employee=employee,
                        day_of_week=weekday,
                        start_time=time(7, 0),
                        end_time=time(20, 0),
                        is_available=True,
                    )
                )
            elif existing_availability[key].id == stable_id(
                "availability", f"{email}:{weekday}"
            ):
                existing_availability[key].start_time = time(7, 0)
                existing_availability[key].end_time = time(20, 0)

        sunday_avail_key = (employee.id, 6)
        if email in SUNDAY_WORKER_EMAILS:
            if sunday_avail_key not in existing_availability:
                db.add(
                    EmployeeAvailability(
                        id=stable_id("availability", f"{email}:6"),
                        employee=employee,
                        day_of_week=6,
                        start_time=time(7, 0),
                        end_time=time(20, 0),
                        is_available=True,
                    )
                )
        elif (
            sunday_avail_key in existing_availability
            and existing_availability[sunday_avail_key].id
            == stable_id("availability", f"{email}:6")
        ):
            db.delete(existing_availability[sunday_avail_key])

    existing_preferences = set(
        db.execute(
            select(
                WeeklyOffPreference.employee_id,
                WeeklyOffPreference.day_of_week,
            )
        ).all()
    )
    for email, *_ in employee_specs():
        employee = employee_by_email[email]
        for weekday, rank in ((6, 1), (5, 2)):
            key = (employee.id, weekday)
            if key not in existing_preferences:
                db.add(
                    WeeklyOffPreference(
                        id=stable_id("weekly-off", f"{email}:{weekday}"),
                        employee=employee,
                        day_of_week=weekday,
                        preference_rank=rank,
                    )
                )
                existing_preferences.add(key)

    existing_weekly_offs = {
        (row.employee_id, row.day_of_week, row.effective_from): row
        for row in db.scalars(select(EmployeeWeeklyOff)).all()
    }
    for index, (email, *_rest) in enumerate(employee_specs()):
        employee = employee_by_email[email]
        week_off_days = (
            (5,)
            if email in SUNDAY_WORKER_EMAILS
            else (6, 5)
            if index % 2
            else (6,)
        )
        sunday_key = (employee.id, 6, date(2026, 1, 1))
        existing_sunday_off = existing_weekly_offs.get(sunday_key)
        if (
            existing_sunday_off is not None
            and existing_sunday_off.id
            == stable_id("employee-weekly-off", f"{email}:6:2026")
        ):
            existing_sunday_off.is_active = email not in SUNDAY_WORKER_EMAILS
        for weekday in week_off_days:
            key = (employee.id, weekday, date(2026, 1, 1))
            if key not in existing_weekly_offs:
                weekly_off = EmployeeWeeklyOff(
                    id=stable_id(
                        "employee-weekly-off", f"{email}:{weekday}:2026"
                    ),
                    employee=employee,
                    day_of_week=weekday,
                    effective_from=date(2026, 1, 1),
                )
                db.add(weekly_off)
                existing_weekly_offs[key] = weekly_off

    leave_specs = (
        ("employee01@datastraw.test", date(2027, 1, 11), date(2027, 1, 12), LeaveStatus.PENDING),
        ("employee08@datastraw.test", date(2027, 2, 3), date(2027, 2, 5), LeaveStatus.APPROVED),
        ("employee16@datastraw.test", date(2027, 3, 19), date(2027, 3, 19), LeaveStatus.PENDING),
    )
    existing_leaves = set(
        db.execute(
            select(Leave.employee_id, Leave.start_date, Leave.end_date)
        ).all()
    )
    for email, start_date, end_date, leave_status in leave_specs:
        employee = employee_by_email[email]
        key = (employee.id, start_date, end_date)
        if key not in existing_leaves:
            db.add(
                Leave(
                    id=stable_id("leave", f"{email}:{start_date}:{end_date}"),
                    employee=employee,
                    start_date=start_date,
                    end_date=end_date,
                    status=leave_status,
                    reason="Personal time",
                )
            )
            existing_leaves.add(key)

    holiday_specs = (
        (date(2026, 12, 25), "Winter Closure"),
        (date(2027, 1, 1), "New Year Closure"),
        (date(2027, 7, 5), "Summer Observance"),
    )
    existing_holidays = set(
        db.scalars(select(Holiday.date)).all()
    )
    for holiday_date, name in holiday_specs:
        if holiday_date not in existing_holidays:
            db.add(
                Holiday(
                    id=stable_id("holiday", str(holiday_date)),
                    date=holiday_date,
                    name=name,
                    description="Fictional client calendar closure",
                )
            )
            existing_holidays.add(holiday_date)

    db.flush()
    existing_overrides = set(
        db.execute(
            select(
                HolidayProcessOverride.process_id,
                HolidayProcessOverride.holiday_id,
            )
        ).all()
    )
    winter_holiday = db.scalar(
        select(Holiday).where(Holiday.date == date(2026, 12, 25))
    )
    if winter_holiday is not None:
        process = process_by_key[
            (brand_by_code["JUNIPER"].id, "SUPPORT")
        ]
        key = (process.id, winter_holiday.id)
        if key not in existing_overrides:
            db.add(
                HolidayProcessOverride(
                    id=stable_id("holiday-override", "JUNIPER:SUPPORT:2026-12-25"),
                    process=process,
                    holiday=winter_holiday,
                    requires_coverage=True,
                    notes="Fictional support process maintains holiday coverage.",
                )
            )

    exception_employee = employee_by_email["employee01@datastraw.test"]
    exception_process = process_by_key[
        (brand_by_code["JUNIPER"].id, "SUPPORT")
    ]
    exception_id = stable_id(
        "schedule-exception", "employee01:2027-02-14:unavailable"
    )
    if db.get(EmployeeScheduleException, exception_id) is None:
        db.add(
            EmployeeScheduleException(
                id=exception_id,
                employee=exception_employee,
                process=exception_process,
                exception_date=date(2027, 2, 14),
                is_available=False,
                reason="Fictional scheduled personal day",
            )
        )

    comp_off_id = stable_id("comp-off", "employee05:2026-01-08")
    if db.get(CompOffRecord, comp_off_id) is None:
        db.add(
            CompOffRecord(
                id=comp_off_id,
                employee=employee_by_email["employee05@datastraw.test"],
                earned_on=date(2026, 1, 8),
                expires_on=date(2027, 12, 31),
                status=CompOffStatus.AVAILABLE,
                reason="Fictional approved weekend coverage.",
            )
        )

    db.flush()
    models = (
        Employee,
        Pod,
        Brand,
        Process,
        EmployeeAssignment,
        OperatingRule,
        OperatingCalendar,
        EmployeeAvailability,
        EmployeeWeeklyOff,
        EmployeeScheduleException,
        Leave,
        Holiday,
        HolidayProcessOverride,
        WeeklyOffPreference,
        CompOffRecord,
    )
    return {
        model.__tablename__: db.scalar(select(func.count()).select_from(model)) or 0
        for model in models
    }


def seed_database() -> dict[str, int]:
    with SessionLocal.begin() as db:
        return seed_data(db)


def reset_and_seed_data(db: Session) -> dict[str, int]:
    bind = db.get_bind()
    if bind is not None and bind.dialect.name == "postgresql":
        table_names = ", ".join(
            f'"{table.name}"' for table in Base.metadata.sorted_tables
        )
        db.execute(text(f"TRUNCATE TABLE {table_names} RESTART IDENTITY CASCADE"))
    else:
        for model in (
            InAppNotification,
            RosterApproval,
            RosterChangeImpact,
            RosterEditAudit,
            RosterConflict,
            RosterEntry,
            RosterVersion,
            Leave,
            CompOffRecord,
            EmployeeScheduleException,
            EmployeeWeeklyOff,
            WeeklyOffPreference,
            EmployeeAvailability,
            EmployeeAssignment,
            HolidayProcessOverride,
            Holiday,
            OperatingRule,
            OperatingCalendar,
            Process,
            Brand,
            Employee,
            Pod,
        ):
            db.execute(delete(model))
    db.flush()
    return seed_data(db)


def reset_and_seed_database() -> dict[str, int]:
    with SessionLocal.begin() as db:
        return reset_and_seed_data(db)


def main() -> None:
    parser = argparse.ArgumentParser(description="Seed or reset DataStraw demo data.")
    parser.add_argument(
        "--reset",
        action="store_true",
        help="Clear all application tables and re-seed default demo data.",
    )
    args = parser.parse_args()
    counts = reset_and_seed_database() if args.reset else seed_database()
    print(json.dumps(counts, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
