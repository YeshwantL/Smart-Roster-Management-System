from uuid import UUID

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.database import get_db
from app.dependencies import require_roles
from app.models import (
    Brand,
    Employee,
    EmployeeRole,
    Process,
    Pod,
    RosterChangeImpact,
    RosterApproval,
    RosterApprovalStatus,
    RosterConflict,
    RosterConflictSeverity,
    RosterConflictStatus,
    RosterConflictType,
    RosterEditAudit,
    RosterEntry,
    RosterSolverStatus,
    RosterVersion,
)
from app.schemas.rosters import (
    RosterCoverageResponse,
    RosterChangeImpactResponse,
    RosterDetailResponse,
    RosterEditAuditResponse,
    RosterEditInput,
    RosterEntryResponse,
    RosterGenerateInput,
    RosterGenerationResponse,
    RosterRegenerationInput,
    RosterConflictResponse,
    RosterConflictExplanationInput,
    RosterConflictExplanationResponse,
    RosterSummary,
    ResolveRosterConflictInput,
)
from app.services.roster_generation import (
    generate_roster,
    generate_roster_alternatives,
)
from app.services.roster_conflicts import (
    detect_roster_conflicts,
)
from app.services.ai_explanations import explain_roster_conflict
from app.services.roster_editing import (
    RosterEditValidationError,
    apply_roster_edit,
)
from app.services.notifications import queue_notification_emails
from app.services.roster_approvals import (
    create_important_conflict_notifications,
    create_roster_publication_notifications,
    submit_roster_for_pod_review,
)

router = APIRouter(prefix="/api/rosters", tags=["rosters"])
ROSTER_ACCESS = require_roles(EmployeeRole.ADMIN, EmployeeRole.OPERATIONS_MANAGER)


def _summary(db: Session, roster: RosterVersion) -> RosterSummary:
    entry_count = db.scalar(
        select(func.count()).select_from(RosterEntry).where(
            RosterEntry.roster_version_id == roster.id
        )
    ) or 0
    return RosterSummary(
        id=roster.id,
        month=roster.month,
        year=roster.year,
        version_number=roster.version_number,
        generation_group_id=roster.generation_group_id,
        fairness_score=roster.fairness_score,
        fairness_summary=roster.fairness_summary,
        solver_status=roster.solver_status,
        is_published=roster.is_published,
        requires_review=roster.requires_review,
        objective_value=roster.objective_value,
        solver_wall_time_seconds=roster.solver_wall_time_seconds,
        entry_count=entry_count,
        diagnostics=roster.diagnostics,
        created_at=roster.created_at,
    )


def _detail_response(db: Session, roster: RosterVersion) -> RosterDetailResponse:
    summary = _summary(db, roster)
    rows = db.execute(
        select(RosterEntry, Employee, Process, Brand)
        .join(Employee, Employee.id == RosterEntry.employee_id)
        .join(Process, Process.id == RosterEntry.process_id)
        .join(Brand, Brand.id == RosterEntry.brand_id)
        .where(RosterEntry.roster_version_id == roster.id)
        .order_by(
            RosterEntry.work_date,
            RosterEntry.start_time,
            Brand.code,
            Process.code,
            Employee.full_name,
        )
    ).all()
    return RosterDetailResponse(
        **summary.model_dump(),
        entries=[
            RosterEntryResponse(
                id=entry.id,
                employee_id=employee.id,
                employee_name=employee.full_name,
                work_date=entry.work_date,
                brand_id=brand.id,
                brand_name=brand.name,
                process_id=process.id,
                process_name=process.name,
                operating_rule_id=entry.operating_rule_id,
                shift_code=entry.shift_code,
                start_time=entry.start_time,
                end_time=entry.end_time,
                status=entry.status,
            )
            for entry, employee, process, brand in rows
        ],
        coverage_summary=roster.coverage_summary,
    )


@router.post("/generate", response_model=RosterSummary)
def generate_monthly_roster(
    payload: RosterGenerateInput,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
    current_user: Employee = Depends(ROSTER_ACCESS),
) -> RosterSummary:
    roster = generate_roster(
        db, payload.year, payload.month, current_user.id, publish=False
    )
    notifications = []
    conflicts = detect_roster_conflicts(db, roster)
    notifications.extend(
        create_important_conflict_notifications(db, roster, conflicts)
    )
    if roster.solver_status in {
        RosterSolverStatus.OPTIMAL,
        RosterSolverStatus.FEASIBLE,
    } and all(item["covered"] for item in roster.coverage_summary):
        try:
            notifications.extend(
                submit_roster_for_pod_review(db, roster, current_user.id)
            )
        except ValueError as exc:
            db.rollback()
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=str(exc),
            ) from exc
    db.commit()
    db.refresh(roster)
    queue_notification_emails(background_tasks, db, notifications)
    return _summary(db, roster)


@router.post("/generate-alternatives", response_model=RosterGenerationResponse)
def generate_monthly_roster_alternatives(
    payload: RosterGenerateInput,
    db: Session = Depends(get_db),
    current_user: Employee = Depends(ROSTER_ACCESS),
) -> RosterGenerationResponse:
    versions = generate_roster_alternatives(
        db, payload.year, payload.month, current_user.id
    )
    valid_versions = [
        version for version in versions
        if version.solver_status in {
            RosterSolverStatus.OPTIMAL,
            RosterSolverStatus.FEASIBLE,
        }
    ]
    selected = next(
        (version for version in valid_versions if version.is_published),
        None,
    )
    primary = selected or versions[0]
    return RosterGenerationResponse(
        **_summary(db, primary).model_dump(),
        alternatives=[_summary(db, version) for version in valid_versions],
        selected_alternative_id=selected.id if selected is not None else None,
    )


@router.get("", response_model=list[RosterSummary])
def list_rosters(
    db: Session = Depends(get_db),
    _: Employee = Depends(ROSTER_ACCESS),
) -> list[RosterSummary]:
    rosters = db.scalars(
        select(RosterVersion).order_by(
            RosterVersion.year.desc(),
            RosterVersion.month.desc(),
            RosterVersion.version_number.desc(),
        )
    ).all()
    return [_summary(db, roster) for roster in rosters]


@router.get("/impacts", response_model=list[RosterChangeImpactResponse])
def list_pending_roster_impacts(
    db: Session = Depends(get_db),
    _: Employee = Depends(ROSTER_ACCESS),
) -> list[RosterChangeImpactResponse]:
    impacts = db.scalars(
        select(RosterChangeImpact)
        .where(RosterChangeImpact.status.in_(["PENDING", "FAILED"]))
        .order_by(RosterChangeImpact.created_at.desc())
        .limit(100)
    ).all()
    return [
        RosterChangeImpactResponse(
            id=impact.id,
            roster_version_id=impact.roster_version_id,
            change_type=impact.change_type,
            source_record_id=impact.source_record_id,
            employee_id=impact.employee_id,
            process_id=impact.process_id,
            start_date=impact.start_date,
            end_date=impact.end_date,
            affected_entries=impact.affected_entries,
            status=impact.status,
            generated_roster_version_id=impact.generated_roster_version_id,
            created_at=impact.created_at,
        )
        for impact in impacts
    ]


@router.post("/{roster_id}/select", response_model=RosterSummary)
def select_roster_alternative(
    roster_id: UUID,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
    current_user: Employee = Depends(ROSTER_ACCESS),
) -> RosterSummary:
    roster = db.get(RosterVersion, roster_id)
    if roster is None:
        raise HTTPException(status_code=404, detail="Roster version not found")
    conflicts = detect_roster_conflicts(db, roster)
    if any(conflict.is_hard_constraint for conflict in conflicts):
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This roster has hard-constraint violations and cannot be published.",
        )
    if roster.is_published:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This roster version is already published.",
        )
    if (
        roster.solver_status not in {
            RosterSolverStatus.OPTIMAL,
            RosterSolverStatus.FEASIBLE,
        }
        or any(not item["covered"] for item in roster.coverage_summary)
    ):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Only valid roster versions can be selected",
        )

    if roster.generation_group_id is not None and not roster.requires_review:
        another_submitted = db.scalar(
            select(RosterVersion.id).where(
                RosterVersion.generation_group_id == roster.generation_group_id,
                RosterVersion.requires_review.is_(True),
                RosterVersion.id != roster.id,
            )
        )
        if another_submitted is not None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Another alternative from this generation is already under pod review.",
            )
        notifications = create_important_conflict_notifications(
            db, roster, conflicts
        )
        try:
            notifications.extend(
                submit_roster_for_pod_review(db, roster, current_user.id)
            )
        except ValueError as exc:
            db.rollback()
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=str(exc),
            ) from exc
        db.commit()
        db.refresh(roster)
        queue_notification_emails(background_tasks, db, notifications)
        return _summary(db, roster)

    if not roster.requires_review:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This roster was not submitted for approval.",
        )
    approvals = db.scalars(
        select(RosterApproval).where(RosterApproval.roster_version_id == roster.id)
    ).all()
    required_pod_ids = set(
        db.scalars(
            select(Employee.pod_id)
            .join(RosterEntry, RosterEntry.employee_id == Employee.id)
            .where(RosterEntry.roster_version_id == roster.id)
            .distinct()
        ).all()
    )
    approved_pod_ids: set[UUID] = set()
    for approval in approvals:
        if approval.status != RosterApprovalStatus.APPROVED:
            continue
        pod = db.get(Pod, approval.pod_id)
        reviewer = db.get(Employee, approval.reviewer_employee_id)
        if (
            pod is not None
            and reviewer is not None
            and pod.lead_employee_id == approval.reviewer_employee_id
            and reviewer.is_active
            and reviewer.role == EmployeeRole.POD_LEAD
        ):
            approved_pod_ids.add(approval.pod_id)
    if not required_pod_ids.issubset(approved_pod_ids):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="All assigned Pod Leads must approve this roster before publishing.",
        )

    previous_published = db.scalar(
        select(RosterVersion).where(
            RosterVersion.year == roster.year,
            RosterVersion.month == roster.month,
            RosterVersion.is_published.is_(True),
            RosterVersion.id != roster.id,
        )
    )
    for existing in db.scalars(
        select(RosterVersion).where(
            RosterVersion.year == roster.year,
            RosterVersion.month == roster.month,
        )
    ).all():
        existing.is_published = existing.id == roster.id
    roster.requires_review = False
    db.add(
        RosterEditAudit(
            source_roster_version_id=(
                previous_published.id if previous_published is not None else roster.id
            ),
            roster_version_id=roster.id,
            changed_by_employee_id=current_user.id,
            action="REVIEW_AND_PUBLISH",
            changes={"published": True, "requires_review": False},
        )
    )
    notifications = create_roster_publication_notifications(
        db, roster, previous_published
    )
    db.commit()
    db.refresh(roster)
    queue_notification_emails(background_tasks, db, notifications)
    return _summary(db, roster)


@router.post("/{roster_id}/edits", response_model=RosterDetailResponse)
def edit_roster(
    roster_id: UUID,
    payload: RosterEditInput,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
    current_user: Employee = Depends(ROSTER_ACCESS),
) -> RosterDetailResponse:
    source = db.get(RosterVersion, roster_id)
    if source is None:
        raise HTTPException(status_code=404, detail="Roster version not found")
    try:
        draft = apply_roster_edit(db, source, payload, current_user.id)
        notifications = submit_roster_for_pod_review(db, draft, current_user.id)
        conflicts = detect_roster_conflicts(db, draft)
        notifications.extend(
            create_important_conflict_notifications(db, draft, conflicts)
        )
        db.commit()
        db.refresh(draft)
    except RosterEditValidationError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"message": str(exc), "violations": exc.violations},
        ) from exc
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    queue_notification_emails(background_tasks, db, notifications)
    return _detail_response(db, draft)


@router.get(
    "/{roster_id}/history",
    response_model=list[RosterEditAuditResponse],
)
def get_roster_history(
    roster_id: UUID,
    db: Session = Depends(get_db),
    _: Employee = Depends(ROSTER_ACCESS),
) -> list[RosterEditAuditResponse]:
    roster = db.get(RosterVersion, roster_id)
    if roster is None:
        raise HTTPException(status_code=404, detail="Roster version not found")
    version_ids = select(RosterVersion.id).where(
        RosterVersion.year == roster.year,
        RosterVersion.month == roster.month,
    )
    audits = db.scalars(
        select(RosterEditAudit)
        .where(
            RosterEditAudit.roster_version_id.in_(version_ids)
            | RosterEditAudit.source_roster_version_id.in_(version_ids)
        )
        .order_by(RosterEditAudit.created_at.desc())
    ).all()
    return [
        RosterEditAuditResponse(
            id=audit.id,
            source_roster_version_id=audit.source_roster_version_id,
            roster_version_id=audit.roster_version_id,
            changed_by_employee_id=audit.changed_by_employee_id,
            changed_by_name=(
                audit.changed_by.full_name if audit.changed_by is not None else None
            ),
            action=audit.action,
            changes=audit.changes,
            created_at=audit.created_at,
        )
        for audit in audits
    ]


@router.post(
    "/{roster_id}/regenerate",
    response_model=RosterSummary,
)
def regenerate_affected_roster(
    roster_id: UUID,
    payload: RosterRegenerationInput,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
    current_user: Employee = Depends(ROSTER_ACCESS),
) -> RosterSummary:
    source = db.get(RosterVersion, roster_id)
    impact = db.get(RosterChangeImpact, payload.impact_id)
    if source is None:
        raise HTTPException(status_code=404, detail="Roster version not found")
    if (
        impact is None
        or impact.roster_version_id != source.id
        or impact.status not in {"PENDING", "FAILED"}
    ):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This change-impact recommendation is no longer pending.",
        )
    if not source.is_published:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Regeneration must start from the currently published roster.",
        )
    draft = generate_roster(
        db,
        source.year,
        source.month,
        current_user.id,
        publish=False,
    )
    notifications = []
    conflicts = detect_roster_conflicts(db, draft)
    notifications.extend(
        create_important_conflict_notifications(db, draft, conflicts)
    )
    if draft.solver_status in {
        RosterSolverStatus.OPTIMAL,
        RosterSolverStatus.FEASIBLE,
    } and all(item["covered"] for item in draft.coverage_summary):
        try:
            notifications.extend(
                submit_roster_for_pod_review(db, draft, current_user.id)
            )
        except ValueError as exc:
            db.rollback()
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=str(exc),
            ) from exc
    impact.status = (
        "REGENERATED"
        if draft.solver_status
        in {RosterSolverStatus.OPTIMAL, RosterSolverStatus.FEASIBLE}
        else "FAILED"
    )
    impact.generated_roster_version_id = draft.id
    db.add(
        RosterEditAudit(
            source_roster_version_id=source.id,
            roster_version_id=draft.id,
            changed_by_employee_id=current_user.id,
            action="REGENERATE",
            changes={
                "impact_id": str(impact.id),
                "change_type": impact.change_type,
                "preserved_from_version": source.version_number,
                "solver_status": draft.solver_status.value,
            },
        )
    )
    db.commit()
    db.refresh(draft)
    queue_notification_emails(background_tasks, db, notifications)
    return _summary(db, draft)


@router.get("/{roster_id}", response_model=RosterDetailResponse)
def get_roster(
    roster_id: UUID,
    db: Session = Depends(get_db),
    _: Employee = Depends(ROSTER_ACCESS),
) -> RosterDetailResponse:
    roster = db.get(RosterVersion, roster_id)
    if roster is None:
        raise HTTPException(status_code=404, detail="Roster version not found")
    return _detail_response(db, roster)


@router.get("/{roster_id}/coverage", response_model=RosterCoverageResponse)
def get_roster_coverage(
    roster_id: UUID,
    db: Session = Depends(get_db),
    _: Employee = Depends(ROSTER_ACCESS),
) -> RosterCoverageResponse:
    roster = db.get(RosterVersion, roster_id)
    if roster is None:
        raise HTTPException(status_code=404, detail="Roster version not found")
    requirements = roster.coverage_summary
    return RosterCoverageResponse(
        roster_id=roster.id,
        solver_status=roster.solver_status,
        is_published=roster.is_published,
        total_requirements=len(requirements),
        met_requirements=sum(1 for item in requirements if item["covered"]),
        total_required_staff=sum(item["minimum_staff"] for item in requirements),
        total_assigned_staff=sum(item["assigned_staff"] for item in requirements),
        requirements=requirements,
        diagnostics=roster.diagnostics,
    )


@router.post(
    "/{roster_id}/conflicts/scan",
    response_model=list[RosterConflictResponse],
)
def scan_roster_conflicts(
    roster_id: UUID,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
    _: Employee = Depends(ROSTER_ACCESS),
) -> list[RosterConflictResponse]:
    roster = db.get(RosterVersion, roster_id)
    if roster is None:
        raise HTTPException(status_code=404, detail="Roster version not found")
    conflicts = detect_roster_conflicts(db, roster)
    notifications = create_important_conflict_notifications(db, roster, conflicts)
    db.commit()
    queue_notification_emails(background_tasks, db, notifications)
    return conflicts


@router.get(
    "/{roster_id}/conflicts",
    response_model=list[RosterConflictResponse],
)
def list_roster_conflicts(
    roster_id: UUID,
    conflict_type: RosterConflictType | None = Query(default=None),
    severity: RosterConflictSeverity | None = Query(default=None),
    resolution_status: RosterConflictStatus | None = Query(default=None),
    is_hard_constraint: bool | None = Query(default=None),
    db: Session = Depends(get_db),
    _: Employee = Depends(ROSTER_ACCESS),
) -> list[RosterConflictResponse]:
    if db.get(RosterVersion, roster_id) is None:
        raise HTTPException(status_code=404, detail="Roster version not found")
    query = select(RosterConflict).where(
        RosterConflict.roster_version_id == roster_id
    )
    if conflict_type is not None:
        query = query.where(RosterConflict.conflict_type == conflict_type)
    if severity is not None:
        query = query.where(RosterConflict.severity == severity)
    if resolution_status is not None:
        query = query.where(RosterConflict.resolution_status == resolution_status)
    if is_hard_constraint is not None:
        query = query.where(
            RosterConflict.is_hard_constraint.is_(is_hard_constraint)
        )
    return db.scalars(
        query.order_by(
            RosterConflict.work_date,
            RosterConflict.severity,
            RosterConflict.conflict_type,
        )
    ).all()


@router.post(
    "/{roster_id}/conflicts/{conflict_id}/explain",
    response_model=RosterConflictExplanationResponse,
)
def explain_conflict(
    roster_id: UUID,
    conflict_id: UUID,
    payload: RosterConflictExplanationInput,
    db: Session = Depends(get_db),
    _: Employee = Depends(ROSTER_ACCESS),
) -> RosterConflictExplanationResponse:
    roster = db.get(RosterVersion, roster_id)
    if roster is None:
        raise HTTPException(status_code=404, detail="Roster version not found")
    conflict = db.get(RosterConflict, conflict_id)
    if conflict is None or conflict.roster_version_id != roster_id:
        raise HTTPException(status_code=404, detail="Roster conflict not found")
    return explain_roster_conflict(
        db,
        roster,
        conflict,
        payload.proposed_backup_employee_id,
    )


@router.post(
    "/{roster_id}/conflicts/{conflict_id}/resolve",
    response_model=RosterDetailResponse,
)
def resolve_roster_conflict(
    roster_id: UUID,
    conflict_id: UUID,
    payload: ResolveRosterConflictInput,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
    current_user: Employee = Depends(ROSTER_ACCESS),
) -> RosterDetailResponse:
    conflict = db.get(RosterConflict, conflict_id)
    if conflict is None or conflict.roster_version_id != roster_id:
        raise HTTPException(status_code=404, detail="Roster conflict not found")
    roster = db.get(RosterVersion, roster_id)
    if roster is None:
        raise HTTPException(status_code=404, detail="Roster version not found")
    if conflict.affected_entry_id is None and conflict.operating_rule_id is None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This conflict does not identify a shift that can be manually covered.",
        )
    edit = (
        RosterEditInput(
            action="REPLACE",
            entry_id=conflict.affected_entry_id,
            employee_id=payload.backup_employee_id,
            note=payload.resolution_note,
        )
        if conflict.affected_entry_id is not None
        else RosterEditInput(
            action="ASSIGN",
            employee_id=payload.backup_employee_id,
            work_date=conflict.work_date,
            operating_rule_id=conflict.operating_rule_id,
            note=payload.resolution_note,
        )
    )
    try:
        draft = apply_roster_edit(db, roster, edit, current_user.id)
        notifications = submit_roster_for_pod_review(db, draft, current_user.id)
        conflicts = detect_roster_conflicts(db, draft)
        notifications.extend(
            create_important_conflict_notifications(db, draft, conflicts)
        )
        db.commit()
        db.refresh(draft)
    except RosterEditValidationError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"message": str(exc), "violations": exc.violations},
        ) from exc
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        ) from exc
    queue_notification_emails(background_tasks, db, notifications)
    return _detail_response(db, draft)
