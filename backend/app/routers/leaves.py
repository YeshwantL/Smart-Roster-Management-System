from datetime import date
from uuid import UUID

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database import get_db
from app.dependencies import get_current_user, require_employee_access, require_roles
from app.models import (
    CompOffRecord,
    CompOffStatus,
    Employee,
    EmployeeRole,
    Leave,
    LeaveStatus,
    Pod,
)
from app.schemas.leaves import (
    CompOffCreateInput,
    CompOffResponse,
    LeaveDecisionInput,
    LeaveRequestInput,
    LeaveResponse,
)
from app.services.scheduling import (
    ensure_leave_no_overlap,
    mark_comp_off_expired,
    mark_leave_reviewed,
    require_active_employee,
    require_leave_reviewer_access,
)
from app.services.roster_impacts import record_roster_change_impact
from app.services.notifications import (
    create_notification,
    create_schedule_impact_notifications,
    queue_notification_emails,
)
from app.services.roster_approvals import create_manager_notifications

router = APIRouter(prefix="/api", tags=["leaves"])
MANAGER = require_roles(EmployeeRole.ADMIN, EmployeeRole.OPERATIONS_MANAGER)
REVIEWER = require_roles(
    EmployeeRole.ADMIN, EmployeeRole.OPERATIONS_MANAGER, EmployeeRole.POD_LEAD
)


def _leave_response(leave: Leave) -> LeaveResponse:
    return LeaveResponse(
        id=leave.id,
        employee_id=leave.employee_id,
        employee_name=leave.employee.full_name,
        start_date=leave.start_date,
        end_date=leave.end_date,
        leave_type=leave.leave_type,
        status=leave.status,
        reason=leave.reason,
        created_by_employee_id=leave.created_by_employee_id,
        reviewed_by_employee_id=leave.reviewed_by_employee_id,
        reviewed_at=leave.reviewed_at,
        review_comment=leave.review_comment,
        comp_off_record_id=leave.comp_off_record_id,
    )


@router.get("/leaves", response_model=list[LeaveResponse])
def list_leaves(
    employee_id: UUID | None = None,
    leave_status: LeaveStatus | None = Query(default=None, alias="status"),
    db: Session = Depends(get_db),
    current_user: Employee = Depends(get_current_user),
) -> list[LeaveResponse]:
    query = select(Leave).join(Employee, Employee.id == Leave.employee_id)
    if employee_id is not None:
        employee = require_active_employee(db, employee_id)
        require_employee_access(current_user, employee)
        query = query.where(Leave.employee_id == employee_id)
    elif current_user.role == EmployeeRole.POD_LEAD:
        query = query.where(Employee.pod_id == current_user.pod_id)
    elif current_user.role == EmployeeRole.EMPLOYEE:
        query = query.where(Leave.employee_id == current_user.id)
    if leave_status is not None:
        query = query.where(Leave.status == leave_status)
    leaves = db.scalars(query.order_by(Leave.start_date.desc())).all()
    return [_leave_response(leave) for leave in leaves]


@router.post(
    "/leaves",
    response_model=LeaveResponse,
    status_code=status.HTTP_201_CREATED,
)
def request_leave(
    payload: LeaveRequestInput,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
    current_user: Employee = Depends(get_current_user),
) -> LeaveResponse:
    if current_user.role == EmployeeRole.EMPLOYEE:
        if payload.employee_id is not None and payload.employee_id != current_user.id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Employees can only request leave for themselves",
            )
        employee_id = current_user.id
    else:
        if payload.employee_id is None:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="Select an employee for an administrative leave request",
            )
        employee_id = payload.employee_id

    employee = require_active_employee(db, employee_id)
    require_employee_access(current_user, employee)
    ensure_leave_no_overlap(db, employee_id, payload.start_date, payload.end_date)

    comp_off: CompOffRecord | None = None
    if payload.comp_off_record_id is not None:
        comp_off = db.get(CompOffRecord, payload.comp_off_record_id)
        if (
            comp_off is None
            or comp_off.employee_id != employee_id
            or comp_off.status != CompOffStatus.AVAILABLE
            or (
                comp_off.expires_on is not None
                and comp_off.expires_on < payload.end_date
            )
        ):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="Comp-off record is unavailable or does not cover the requested dates",
            )
        already_requested = db.scalar(
            select(Leave.id).where(
                Leave.comp_off_record_id == comp_off.id,
                Leave.status.in_([LeaveStatus.PENDING, LeaveStatus.APPROVED]),
            )
        )
        if already_requested is not None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Comp-off record is already linked to a pending or approved leave",
            )

    leave = Leave(
        employee_id=employee_id,
        created_by_employee_id=current_user.id,
        start_date=payload.start_date,
        end_date=payload.end_date,
        leave_type=payload.leave_type,
        reason=payload.reason,
        comp_off_record_id=payload.comp_off_record_id,
        status=LeaveStatus.PENDING,
    )
    db.add(leave)
    db.flush()
    pod = db.get(Pod, employee.pod_id)
    notifications = create_manager_notifications(
        db,
        notification_type="LEAVE_PENDING",
        title="Leave request awaiting review",
        message=(
            f"{employee.full_name} requested leave from {leave.start_date} "
            f"through {leave.end_date}."
        ),
        data={"leave_id": str(leave.id), "employee_id": str(employee.id)},
        deduplication_key=f"leave-pending:{leave.id}",
    )
    if pod is not None and pod.lead_employee_id != employee.id:
        notifications.append(
            create_notification(
                db,
                pod.lead_employee_id,
                notification_type="LEAVE_PENDING",
                title="Leave request awaiting review",
                message=(
                    f"{employee.full_name} requested leave from {leave.start_date} "
                    f"through {leave.end_date}."
                ),
                data={"leave_id": str(leave.id), "employee_id": str(employee.id)},
                deduplication_key=f"leave-pending:{leave.id}",
            )
        )
    db.commit()
    db.refresh(leave)
    queue_notification_emails(background_tasks, db, notifications)
    return _leave_response(leave)


@router.post(
    "/leaves/{leave_id}/decision",
    response_model=LeaveResponse,
)
def decide_leave(
    leave_id: UUID,
    payload: LeaveDecisionInput,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
    reviewer: Employee = Depends(REVIEWER),
) -> LeaveResponse:
    leave = db.get(Leave, leave_id)
    if leave is None:
        raise HTTPException(status_code=404, detail="Leave request not found")
    employee = require_active_employee(db, leave.employee_id)
    require_leave_reviewer_access(reviewer, employee)
    if leave.status != LeaveStatus.PENDING:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Only pending leave requests can be reviewed",
        )

    comp_off: CompOffRecord | None = None
    if payload.approved and leave.comp_off_record_id is not None:
        comp_off = db.get(CompOffRecord, leave.comp_off_record_id)
        if comp_off is None or comp_off.status != CompOffStatus.AVAILABLE:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="The linked comp-off record is no longer available",
            )
        mark_comp_off_expired(comp_off, leave.end_date)
        if comp_off.status != CompOffStatus.AVAILABLE:
            db.commit()
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="The linked comp-off record has expired",
            )
        comp_off.status = CompOffStatus.USED
        comp_off.used_on = leave.start_date

    mark_leave_reviewed(leave, reviewer, payload.approved, payload.comment)
    notifications = []
    if payload.approved:
        impacts = record_roster_change_impact(
            db,
            change_type="APPROVED_LEAVE",
            source_record_id=leave.id,
            changed_by_employee_id=reviewer.id,
            start_date=leave.start_date,
            end_date=leave.end_date,
            employee_id=leave.employee_id,
        )
        notifications.extend(create_schedule_impact_notifications(db, impacts))
    decision = "approved" if payload.approved else "rejected"
    notifications.append(
        create_notification(
            db,
            employee.id,
            notification_type="LEAVE_DECISION",
            title=f"Leave request {decision}",
            message=(
                f"Your leave request from {leave.start_date} through {leave.end_date} "
                f"was {decision}."
                + (f" Reviewer comment: {leave.review_comment}" if leave.review_comment else "")
            ),
            data={"leave_id": str(leave.id), "status": leave.status.value},
            deduplication_key=f"leave-decision:{leave.id}:{leave.status.value}",
        )
    )
    db.commit()
    db.refresh(leave)
    queue_notification_emails(background_tasks, db, notifications)
    return _leave_response(leave)


@router.get(
    "/comp-offs/{employee_id}",
    response_model=list[CompOffResponse],
)
def list_comp_offs(
    employee_id: UUID,
    db: Session = Depends(get_db),
    current_user: Employee = Depends(get_current_user),
) -> list[CompOffRecord]:
    employee = require_active_employee(db, employee_id)
    require_employee_access(current_user, employee)
    records = db.scalars(
        select(CompOffRecord)
        .where(CompOffRecord.employee_id == employee_id)
        .order_by(CompOffRecord.earned_on.desc())
    ).all()
    today = date.today()
    changed = False
    for record in records:
        original_status = record.status
        mark_comp_off_expired(record, today)
        changed = changed or original_status != record.status
    if changed:
        db.commit()
    return list(records)


@router.post(
    "/comp-offs",
    response_model=CompOffResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_comp_off(
    payload: CompOffCreateInput,
    db: Session = Depends(get_db),
    _: Employee = Depends(MANAGER),
) -> CompOffRecord:
    require_active_employee(db, payload.employee_id)
    record = CompOffRecord(**payload.model_dump())
    db.add(record)
    db.commit()
    db.refresh(record)
    return record
