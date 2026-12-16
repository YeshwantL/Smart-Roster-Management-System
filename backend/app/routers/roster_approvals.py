from datetime import datetime, timezone
from typing import Any
from uuid import UUID

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database import get_db
from app.dependencies import get_current_user, require_roles
from app.models import (
    Brand,
    Employee,
    EmployeeRole,
    Pod,
    Process,
    RosterApproval,
    RosterApprovalStatus,
    RosterEditAudit,
    RosterEntry,
    RosterVersion,
)
from app.schemas.approvals import (
    PodRosterEntry,
    RosterApprovalDecisionInput,
    RosterApprovalQueueItem,
    RosterApprovalResponse,
)
from app.services.notifications import queue_notification_emails
from app.services.roster_approvals import create_manager_notifications

router = APIRouter(tags=["roster approvals"])
REVIEWERS = require_roles(
    EmployeeRole.ADMIN, EmployeeRole.OPERATIONS_MANAGER, EmployeeRole.POD_LEAD
)
POD_REVIEWER = require_roles(EmployeeRole.POD_LEAD)


def _approval_fields(
    approval: RosterApproval,
    roster: RosterVersion,
    pod: Pod,
    reviewer: Employee,
) -> dict[str, Any]:
    return {
        "id": approval.id,
        "roster_version_id": roster.id,
        "year": roster.year,
        "month": roster.month,
        "version_number": roster.version_number,
        "pod_id": pod.id,
        "pod_name": pod.name,
        "reviewer_employee_id": reviewer.id,
        "reviewer_name": reviewer.full_name,
        "status": approval.status,
        "requested_at": approval.requested_at,
        "reviewed_at": approval.reviewed_at,
        "reviewed_by_name": (
            approval.reviewed_by.full_name
            if approval.reviewed_by is not None
            else None
        ),
        "comment": approval.comment,
    }


def _approval_rows(
    db: Session,
    current_user: Employee,
) -> list[tuple[RosterApproval, RosterVersion, Pod, Employee]]:
    statement = (
        select(RosterApproval, RosterVersion, Pod, Employee)
        .join(RosterVersion, RosterVersion.id == RosterApproval.roster_version_id)
        .join(Pod, Pod.id == RosterApproval.pod_id)
        .join(Employee, Employee.id == RosterApproval.reviewer_employee_id)
        .order_by(RosterApproval.requested_at.desc(), RosterApproval.id)
        .limit(200)
    )
    if current_user.role == EmployeeRole.POD_LEAD:
        statement = statement.where(
            RosterApproval.reviewer_employee_id == current_user.id,
            Pod.lead_employee_id == current_user.id,
        )
    return list(db.execute(statement).all())


@router.get(
    "/api/roster-approvals",
    response_model=list[RosterApprovalQueueItem],
)
def list_roster_approvals(
    db: Session = Depends(get_db),
    current_user: Employee = Depends(REVIEWERS),
) -> list[RosterApprovalQueueItem]:
    result: list[RosterApprovalQueueItem] = []
    for approval, roster, pod, reviewer in _approval_rows(db, current_user):
        entries = db.execute(
            select(RosterEntry, Employee, Brand, Process)
            .join(Employee, Employee.id == RosterEntry.employee_id)
            .join(Brand, Brand.id == RosterEntry.brand_id)
            .join(Process, Process.id == RosterEntry.process_id)
            .where(
                RosterEntry.roster_version_id == roster.id,
                Employee.pod_id == pod.id,
            )
            .order_by(RosterEntry.work_date, RosterEntry.start_time, Employee.full_name)
        ).all()
        result.append(
            RosterApprovalQueueItem(
                **_approval_fields(approval, roster, pod, reviewer),
                entries=[
                    PodRosterEntry(
                        id=entry.id,
                        employee_id=employee.id,
                        employee_name=employee.full_name,
                        work_date=entry.work_date,
                        brand_id=brand.id,
                        brand_name=brand.name,
                        process_id=process.id,
                        process_name=process.name,
                        shift_code=entry.shift_code,
                        start_time=entry.start_time,
                        end_time=entry.end_time,
                    )
                    for entry, employee, brand, process in entries
                ],
            )
        )
    return result


@router.get(
    "/api/rosters/{roster_id}/approvals",
    response_model=list[RosterApprovalResponse],
)
def get_roster_approval_history(
    roster_id: UUID,
    db: Session = Depends(get_db),
    current_user: Employee = Depends(REVIEWERS),
) -> list[RosterApprovalResponse]:
    if db.get(RosterVersion, roster_id) is None:
        raise HTTPException(status_code=404, detail="Roster version not found")
    statement = (
        select(RosterApproval, RosterVersion, Pod, Employee)
        .join(RosterVersion, RosterVersion.id == RosterApproval.roster_version_id)
        .join(Pod, Pod.id == RosterApproval.pod_id)
        .join(Employee, Employee.id == RosterApproval.reviewer_employee_id)
        .where(RosterApproval.roster_version_id == roster_id)
        .order_by(RosterApproval.requested_at, Pod.name)
    )
    if current_user.role == EmployeeRole.POD_LEAD:
        statement = statement.where(
            RosterApproval.reviewer_employee_id == current_user.id,
            Pod.lead_employee_id == current_user.id,
        )
    rows = db.execute(statement).all()
    return [
        RosterApprovalResponse(**_approval_fields(approval, roster, pod, reviewer))
        for approval, roster, pod, reviewer in rows
    ]


@router.post(
    "/api/roster-approvals/{approval_id}/decision",
    response_model=RosterApprovalResponse,
)
def decide_roster_approval(
    approval_id: UUID,
    payload: RosterApprovalDecisionInput,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
    current_user: Employee = Depends(POD_REVIEWER),
) -> RosterApprovalResponse:
    row = db.execute(
        select(RosterApproval, RosterVersion, Pod, Employee)
        .join(RosterVersion, RosterVersion.id == RosterApproval.roster_version_id)
        .join(Pod, Pod.id == RosterApproval.pod_id)
        .join(Employee, Employee.id == RosterApproval.reviewer_employee_id)
        .where(
            RosterApproval.id == approval_id,
            RosterApproval.reviewer_employee_id == current_user.id,
            Pod.lead_employee_id == current_user.id,
        )
        .with_for_update()
    ).first()
    if row is None:
        raise HTTPException(status_code=404, detail="Roster approval not found")
    approval, roster, pod, reviewer = row
    if (
        roster.is_published
        or not roster.requires_review
        or approval.status != RosterApprovalStatus.PENDING
    ):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This roster approval is no longer pending.",
        )

    approval.status = (
        RosterApprovalStatus.APPROVED
        if payload.decision == "APPROVE"
        else RosterApprovalStatus.CHANGES_REQUESTED
    )
    approval.reviewed_at = datetime.now(timezone.utc)
    approval.reviewed_by_employee_id = current_user.id
    approval.comment = payload.comment.strip()
    db.add(
        RosterEditAudit(
            source_roster_version_id=roster.id,
            roster_version_id=roster.id,
            changed_by_employee_id=current_user.id,
            action="POD_APPROVAL",
            changes={
                "approval_id": str(approval.id),
                "pod_id": str(pod.id),
                "decision": payload.decision,
                "comment": approval.comment,
                "reviewed_at": approval.reviewed_at.isoformat(),
            },
        )
    )
    decision_label = (
        "approved"
        if approval.status == RosterApprovalStatus.APPROVED
        else "requested changes to"
    )
    notifications = create_manager_notifications(
        db,
        notification_type=(
            "ROSTER_POD_APPROVED"
            if approval.status == RosterApprovalStatus.APPROVED
            else "ROSTER_CHANGES_REQUESTED"
        ),
        title=f"{pod.name} {decision_label} a roster",
        message=(
            f"{pod.name} {decision_label} roster version {roster.version_number} "
            f"for {roster.year}-{roster.month:02d}."
            + (f" Comment: {approval.comment}" if approval.comment else "")
        ),
        data={
            "roster_version_id": str(roster.id),
            "approval_id": str(approval.id),
            "pod_id": str(pod.id),
            "decision": payload.decision,
        },
        deduplication_key=f"roster-decision:{approval.id}:{payload.decision}",
    )

    if approval.status == RosterApprovalStatus.APPROVED:
        remaining = db.scalar(
            select(RosterApproval.id).where(
                RosterApproval.roster_version_id == roster.id,
                RosterApproval.status != RosterApprovalStatus.APPROVED,
            )
        )
        if remaining is None:
            notifications.extend(
                create_manager_notifications(
                    db,
                    notification_type="ROSTER_READY_TO_PUBLISH",
                    title="Roster ready for final review",
                    message=(
                        f"All pod leads approved roster version {roster.version_number} "
                        f"for {roster.year}-{roster.month:02d}. Review and publish it."
                    ),
                    data={"roster_version_id": str(roster.id)},
                    deduplication_key=f"roster-ready:{roster.id}",
                )
            )

    db.commit()
    db.refresh(approval)
    queue_notification_emails(background_tasks, db, notifications)
    return RosterApprovalResponse(
        **_approval_fields(approval, roster, pod, reviewer)
    )
