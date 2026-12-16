from copy import deepcopy
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import (
    Brand,
    Employee,
    OperatingRule,
    Process,
    RosterEditAudit,
    RosterEntry,
    RosterSolverStatus,
    RosterVersion,
)
from app.schemas.rosters import RosterEditInput
from app.services.roster_conflicts import (
    _refresh_coverage_summary,
    detect_roster_conflicts,
)


class RosterEditValidationError(ValueError):
    def __init__(self, violations: list[dict[str, Any]]) -> None:
        self.violations = violations
        super().__init__("The roster edit violates one or more hard constraints.")


def _entry_snapshot(db: Session, entry: RosterEntry) -> dict[str, Any]:
    employee = db.get(Employee, entry.employee_id)
    process = db.get(Process, entry.process_id)
    brand = db.get(Brand, entry.brand_id)
    return {
        "id": str(entry.id),
        "employee_id": str(entry.employee_id),
        "employee_name": employee.full_name if employee is not None else None,
        "work_date": entry.work_date.isoformat(),
        "brand_id": str(entry.brand_id),
        "brand_name": brand.name if brand is not None else None,
        "process_id": str(entry.process_id),
        "process_name": process.name if process is not None else None,
        "operating_rule_id": str(entry.operating_rule_id),
        "shift_code": entry.shift_code,
        "start_time": entry.start_time.isoformat(),
        "end_time": entry.end_time.isoformat(),
    }


def apply_roster_edit(
    db: Session,
    source: RosterVersion,
    payload: RosterEditInput,
    manager_id: UUID,
) -> RosterVersion:
    if source.solver_status not in {
        RosterSolverStatus.OPTIMAL,
        RosterSolverStatus.FEASIBLE,
    }:
        raise ValueError("Only a feasible roster version can be edited.")

    version_number = (
        db.scalar(
            select(func.max(RosterVersion.version_number)).where(
                RosterVersion.year == source.year,
                RosterVersion.month == source.month,
            )
        )
        or 0
    ) + 1
    draft = RosterVersion(
        year=source.year,
        month=source.month,
        version_number=version_number,
        solver_status=source.solver_status,
        is_published=False,
        requires_review=True,
        fairness_score=None,
        fairness_summary={
            "explanation": "Manual changes require review; fairness is not recalculated."
        },
        objective_value=source.objective_value,
        solver_wall_time_seconds=0,
        diagnostics=deepcopy(source.diagnostics),
        coverage_summary=deepcopy(source.coverage_summary),
        generated_by_employee_id=manager_id,
    )
    db.add(draft)
    db.flush()

    source_entries = db.scalars(
        select(RosterEntry)
        .where(RosterEntry.roster_version_id == source.id)
        .order_by(RosterEntry.work_date, RosterEntry.start_time)
    ).all()
    copied_entries: dict[UUID, RosterEntry] = {}
    for entry in source_entries:
        copied = RosterEntry(
            id=uuid4(),
            roster_version_id=draft.id,
            employee_id=entry.employee_id,
            work_date=entry.work_date,
            brand_id=entry.brand_id,
            process_id=entry.process_id,
            operating_rule_id=entry.operating_rule_id,
            shift_code=entry.shift_code,
            start_time=entry.start_time,
            end_time=entry.end_time,
            status=entry.status,
        )
        db.add(copied)
        copied_entries[entry.id] = copied
    db.flush()

    changed_entry: RosterEntry | None = None
    before: dict[str, Any] | None = None
    after: dict[str, Any] | None = None
    if payload.action in {"REPLACE", "REMOVE"}:
        original = next(
            (entry for entry in source_entries if entry.id == payload.entry_id), None
        )
        if original is None:
            raise ValueError("The selected roster entry was not found in this version.")
        changed_entry = copied_entries[original.id]
        before = _entry_snapshot(db, changed_entry)
        if payload.action == "REMOVE":
            db.delete(changed_entry)
            changed_entry = None
        else:
            employee = db.get(Employee, payload.employee_id)
            if employee is None or not employee.is_active:
                raise ValueError("The replacement employee must be active.")
            if changed_entry.employee_id == employee.id:
                raise ValueError("The selected employee is already assigned to this shift.")
            duplicate = db.scalar(
                select(RosterEntry.id).where(
                    RosterEntry.roster_version_id == draft.id,
                    RosterEntry.employee_id == employee.id,
                    RosterEntry.work_date == changed_entry.work_date,
                    RosterEntry.process_id == changed_entry.process_id,
                    RosterEntry.operating_rule_id == changed_entry.operating_rule_id,
                    RosterEntry.id != changed_entry.id,
                )
            )
            if duplicate is not None:
                raise ValueError("The replacement employee is already assigned to this shift.")
            changed_entry.employee_id = employee.id
            after = _entry_snapshot(db, changed_entry)
    else:
        if payload.work_date is None or payload.operating_rule_id is None:
            raise ValueError("ASSIGN requires a date and operating rule.")
        if (payload.work_date.year, payload.work_date.month) != (
            source.year,
            source.month,
        ):
            raise ValueError("The assignment date must be within the roster month.")
        employee = db.get(Employee, payload.employee_id)
        rule = db.get(OperatingRule, payload.operating_rule_id)
        if employee is None or not employee.is_active:
            raise ValueError("The assigned employee must be active.")
        if (
            rule is None
            or not rule.is_active
            or rule.day_of_week != payload.work_date.weekday()
            or rule.effective_from > payload.work_date
            or (rule.effective_to is not None and rule.effective_to < payload.work_date)
        ):
            raise ValueError("The operating rule is not active for the selected date.")
        process = db.get(Process, rule.process_id)
        brand = db.get(Brand, process.brand_id) if process is not None else None
        if process is None or brand is None or not process.is_active or not brand.is_active:
            raise ValueError("The operating rule must belong to an active process and brand.")
        duplicate = db.scalar(
            select(RosterEntry.id).where(
                RosterEntry.roster_version_id == draft.id,
                RosterEntry.employee_id == employee.id,
                RosterEntry.work_date == payload.work_date,
                RosterEntry.process_id == process.id,
                RosterEntry.operating_rule_id == rule.id,
            )
        )
        if duplicate is not None:
            raise ValueError("The employee is already assigned to this shift.")
        changed_entry = RosterEntry(
            id=uuid4(),
            roster_version_id=draft.id,
            employee_id=employee.id,
            work_date=payload.work_date,
            brand_id=brand.id,
            process_id=process.id,
            operating_rule_id=rule.id,
            shift_code=rule.shift_code,
            start_time=rule.start_time,
            end_time=rule.end_time,
        )
        db.add(changed_entry)
        after = _entry_snapshot(db, changed_entry)

    db.flush()
    _refresh_coverage_summary(db, draft)
    conflicts = detect_roster_conflicts(db, draft)
    violations = [
        {
            "type": conflict.conflict_type.value,
            "date": conflict.work_date.isoformat(),
            "brand": conflict.brand_name,
            "process": conflict.process_name,
            "employee": conflict.employee_name,
            "explanation": conflict.explanation,
        }
        for conflict in conflicts
        if conflict.is_hard_constraint
    ]
    if violations:
        db.rollback()
        raise RosterEditValidationError(violations)

    audit = RosterEditAudit(
        source_roster_version_id=source.id,
        roster_version_id=draft.id,
        changed_by_employee_id=manager_id,
        action=payload.action,
        changes={
            "before": before,
            "after": after,
            "note": payload.note,
        },
    )
    db.add(audit)
    db.commit()
    db.refresh(draft)
    return draft
