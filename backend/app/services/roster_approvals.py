from uuid import UUID
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import (
    Employee,
    EmployeeRole,
    InAppNotification,
    Pod,
    RosterApproval,
    RosterApprovalStatus,
    RosterConflict,
    RosterConflictSeverity,
    RosterConflictStatus,
    RosterEditAudit,
    RosterEntry,
    RosterSolverStatus,
    RosterVersion,
)
from app.services.notifications import create_notification


VALID_SOLVER_STATUSES = {
    RosterSolverStatus.OPTIMAL,
    RosterSolverStatus.FEASIBLE,
}


def submit_roster_for_pod_review(
    db: Session,
    roster: RosterVersion,
    actor_employee_id: UUID,
) -> list[InAppNotification | None]:
    if roster.solver_status not in VALID_SOLVER_STATUSES:
        raise ValueError("Only a feasible roster can be submitted for pod review.")
    if any(not item["covered"] for item in roster.coverage_summary):
        raise ValueError("A roster with uncovered staffing requirements cannot be reviewed.")

    existing = db.scalars(
        select(RosterApproval).where(RosterApproval.roster_version_id == roster.id)
    ).all()
    if existing:
        return []

    pod_ids = db.scalars(
        select(Employee.pod_id)
        .join(RosterEntry, RosterEntry.employee_id == Employee.id)
        .where(RosterEntry.roster_version_id == roster.id)
        .distinct()
        .order_by(Employee.pod_id)
    ).all()
    notifications: list[InAppNotification | None] = []
    approvals: list[RosterApproval] = []
    for pod_id in pod_ids:
        pod = db.get(Pod, pod_id)
        lead = db.get(Employee, pod.lead_employee_id) if pod is not None else None
        if (
            pod is None
            or lead is None
            or not lead.is_active
            or lead.role != EmployeeRole.POD_LEAD
        ):
            pod_label = pod.name if pod is not None else str(pod_id)
            raise ValueError(
                f"{pod_label} does not have an active designated pod lead."
            )
        approval = RosterApproval(
            roster_version_id=roster.id,
            pod_id=pod.id,
            reviewer_employee_id=lead.id,
            status=RosterApprovalStatus.PENDING,
        )
        db.add(approval)
        db.flush()
        approvals.append(approval)
        notifications.append(
            create_notification(
                db,
                lead.id,
                notification_type="ROSTER_REVIEW_REQUESTED",
                title="Roster review requested",
                message=(
                    f"Review the {roster.year}-{roster.month:02d} roster "
                    f"for {pod.name} (version {roster.version_number})."
                ),
                data={
                    "roster_version_id": str(roster.id),
                    "approval_id": str(approval.id),
                    "pod_id": str(pod.id),
                },
                deduplication_key=f"roster-review:{approval.id}",
            )
        )

    roster.is_published = False
    roster.requires_review = True
    db.add(
        RosterEditAudit(
            source_roster_version_id=roster.id,
            roster_version_id=roster.id,
            changed_by_employee_id=actor_employee_id,
            action="SUBMIT_FOR_POD_REVIEW",
            changes={
                "pod_ids": [str(pod_id) for pod_id in pod_ids],
                "approval_count": len(approvals),
            },
        )
    )
    db.flush()
    return notifications


def create_manager_notifications(
    db: Session,
    *,
    notification_type: str,
    title: str,
    message: str,
    data: dict[str, Any],
    deduplication_key: str,
) -> list[InAppNotification | None]:
    managers = db.scalars(
        select(Employee).where(
            Employee.is_active.is_(True),
            Employee.role.in_(
                [EmployeeRole.ADMIN, EmployeeRole.OPERATIONS_MANAGER]
            ),
        )
    ).all()
    return [
        create_notification(
            db,
            manager.id,
            notification_type=notification_type,
            title=title,
            message=message,
            data=data,
            deduplication_key=f"{deduplication_key}:{manager.id}",
        )
        for manager in managers
    ]


def create_roster_publication_notifications(
    db: Session,
    roster: RosterVersion,
    previous_roster: RosterVersion | None,
) -> list[InAppNotification | None]:
    employee_ids = set(
        db.scalars(
            select(RosterEntry.employee_id).where(
                RosterEntry.roster_version_id == roster.id
            )
        ).all()
    )
    if previous_roster is not None:
        employee_ids.update(
            db.scalars(
                select(RosterEntry.employee_id).where(
                    RosterEntry.roster_version_id == previous_roster.id
                )
            ).all()
        )

    changed = previous_roster is not None
    title = "Roster updated" if changed else "Roster published"
    message = (
        f"The roster for {roster.year}-{roster.month:02d} has been "
        f"{'updated' if changed else 'published'} as version {roster.version_number}."
    )
    return [
        create_notification(
            db,
            employee_id,
            notification_type="ROSTER_CHANGED" if changed else "ROSTER_PUBLISHED",
            title=title,
            message=message,
            data={
                "roster_version_id": str(roster.id),
                "previous_roster_version_id": (
                    str(previous_roster.id) if previous_roster is not None else None
                ),
                "year": roster.year,
                "month": roster.month,
            },
            deduplication_key=f"roster-published:{roster.id}",
        )
        for employee_id in sorted(employee_ids, key=str)
    ]


def create_important_conflict_notifications(
    db: Session,
    roster: RosterVersion,
    conflicts: list[RosterConflict],
) -> list[InAppNotification | None]:
    important = [
        conflict
        for conflict in conflicts
        if conflict.resolution_status == RosterConflictStatus.OPEN
        and conflict.severity in {
            RosterConflictSeverity.CRITICAL,
            RosterConflictSeverity.HIGH,
        }
    ]
    notifications: list[InAppNotification | None] = []
    for conflict in important:
        notifications.extend(
            create_manager_notifications(
                db,
                notification_type="IMPORTANT_ROSTER_CONFLICT",
                title=f"Important roster conflict: {conflict.conflict_type.value}",
                message=conflict.explanation,
                data={
                    "roster_version_id": str(roster.id),
                    "conflict_id": str(conflict.id),
                    "work_date": conflict.work_date.isoformat(),
                    "severity": conflict.severity.value,
                },
                deduplication_key=f"roster-conflict:{conflict.id}",
            )
        )
    return notifications
