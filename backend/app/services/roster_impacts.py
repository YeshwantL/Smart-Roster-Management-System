import calendar
from datetime import date, timedelta
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import (
    Brand,
    Employee,
    Process,
    RosterChangeImpact,
    RosterEntry,
    RosterVersion,
)


def record_roster_change_impact(
    db: Session,
    *,
    change_type: str,
    source_record_id: UUID,
    changed_by_employee_id: UUID | None,
    start_date: date | None = None,
    end_date: date | None = None,
    employee_id: UUID | None = None,
    process_id: UUID | None = None,
    day_of_week: int | None = None,
    restrict_employee_to_coverage: bool = True,
) -> list[RosterChangeImpact]:
    versions = db.scalars(
        select(RosterVersion).where(RosterVersion.is_published.is_(True))
    ).all()
    impacts: list[RosterChangeImpact] = []
    for version in versions:
        statement = (
            select(RosterEntry, Employee, Brand, Process)
            .join(Employee, Employee.id == RosterEntry.employee_id)
            .join(Brand, Brand.id == RosterEntry.brand_id)
            .join(Process, Process.id == RosterEntry.process_id)
            .where(RosterEntry.roster_version_id == version.id)
        )
        if start_date is not None:
            statement = statement.where(RosterEntry.work_date >= start_date)
        if end_date is not None:
            statement = statement.where(RosterEntry.work_date <= end_date)
        if employee_id is not None:
            statement = statement.where(RosterEntry.employee_id == employee_id)
        if process_id is not None:
            statement = statement.where(RosterEntry.process_id == process_id)

        rows = db.execute(statement.order_by(RosterEntry.work_date)).all()
        affected = [
            (entry, employee, brand, process)
            for entry, employee, brand, process in rows
            if day_of_week is None or entry.work_date.weekday() == day_of_week
        ]
        affected_requirements = [
            requirement
            for requirement in version.coverage_summary
            if (start_date is None or date.fromisoformat(requirement["date"]) >= start_date)
            and (end_date is None or date.fromisoformat(requirement["date"]) <= end_date)
            and (
                process_id is None
                or UUID(requirement["process_id"]) == process_id
            )
            and (
                day_of_week is None
                or date.fromisoformat(requirement["date"]).weekday() == day_of_week
            )
        ]
        if employee_id is not None and restrict_employee_to_coverage:
            affected_requirements = [
                requirement
                for requirement in affected_requirements
                if any(
                    entry.employee_id == employee_id
                    and entry.work_date.isoformat() == requirement["date"]
                    and str(entry.operating_rule_id)
                    == requirement["operating_rule_id"]
                    for entry, _, _, _ in affected
                )
            ]
        if change_type == "OPERATING_RULE_CHANGED" and process_id is not None:
            month_start = date(version.year, version.month, 1)
            month_end = date(
                version.year,
                version.month,
                calendar.monthrange(version.year, version.month)[1],
            )
            first = max(month_start, start_date or month_start)
            last = min(month_end, end_date or month_end)
            if first <= last:
                operating_dates = [
                    first + timedelta(days=offset)
                    for offset in range((last - first).days + 1)
                    if day_of_week is None
                    or (first + timedelta(days=offset)).weekday() == day_of_week
                ]
                process = db.get(Process, process_id)
                brand = db.get(Brand, process.brand_id) if process is not None else None
                affected_entry_data = []
                if process is not None and brand is not None:
                    affected_entry_data = [
                        {
                            "entry_id": None,
                            "work_date": operating_date.isoformat(),
                            "employee_id": None,
                            "employee_name": None,
                            "brand_id": str(brand.id),
                            "brand_name": brand.name,
                            "process_id": str(process.id),
                            "process_name": process.name,
                            "shift_code": None,
                            "record_type": "OPERATING_RULE",
                        }
                        for operating_date in operating_dates
                    ]
                affected_requirements.extend(
                    {
                        "date": operating_date.isoformat(),
                        "brand_id": str(brand.id) if brand is not None else None,
                        "brand_name": brand.name if brand is not None else "Brand",
                        "process_id": str(process.id) if process is not None else str(process_id),
                        "process_name": process.name if process is not None else "Process",
                        "operating_rule_id": str(source_record_id),
                        "shift_code": "UPDATED",
                    }
                    for operating_date in operating_dates
                )
            else:
                affected_entry_data = []
        else:
            affected_entry_data = []
        if not affected and not affected_requirements:
            continue
        impacted_dates = [
            entry.work_date for entry, _, _, _ in affected
        ] + [
            date.fromisoformat(requirement["date"])
            for requirement in affected_requirements
        ]
        affected_entry_data.extend([
            {
                "entry_id": str(entry.id),
                "work_date": entry.work_date.isoformat(),
                "employee_id": str(employee.id),
                "employee_name": employee.full_name,
                "brand_id": str(brand.id),
                "brand_name": brand.name,
                "process_id": str(process.id),
                "process_name": process.name,
                "shift_code": entry.shift_code,
                "record_type": "ROSTER_ENTRY",
            }
            for entry, employee, brand, process in affected
        ])
        affected_entry_data.extend(
            {
                "entry_id": None,
                "work_date": requirement["date"],
                "employee_id": None,
                "employee_name": None,
                "brand_id": requirement["brand_id"],
                "brand_name": requirement["brand_name"],
                "process_id": requirement["process_id"],
                "process_name": requirement["process_name"],
                "shift_code": requirement["shift_code"],
                "record_type": "COVERAGE_REQUIREMENT",
            }
            for requirement in affected_requirements
        )
        impacts.append(
            RosterChangeImpact(
                roster_version_id=version.id,
                change_type=change_type,
                source_record_id=source_record_id,
                employee_id=employee_id,
                process_id=process_id,
                start_date=min(impacted_dates),
                end_date=max(impacted_dates),
                affected_entries=affected_entry_data,
                created_by_employee_id=changed_by_employee_id,
            )
        )
    db.add_all(impacts)
    db.flush()
    return impacts
