from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.database import get_db
from app.dependencies import require_roles
from app.models import Employee, EmployeeRole, Pod
from app.schemas.pods import PodCreateInput, PodResponse

router = APIRouter(prefix="/api/pods", tags=["pods"])


@router.get("", response_model=list[PodResponse])
def list_pods(
    db: Session = Depends(get_db),
    _: object = Depends(
        require_roles(EmployeeRole.ADMIN, EmployeeRole.OPERATIONS_MANAGER)
    ),
) -> list[PodResponse]:
    rows = db.execute(
        select(Pod, func.count(Employee.id))
        .outerjoin(Pod.employees)
        .group_by(Pod.id)
        .order_by(Pod.code)
    )
    return [
        PodResponse(
            id=str(pod.id),
            code=pod.code,
            name=pod.name,
            lead_employee_id=str(pod.lead_employee_id),
            member_count=member_count,
        )
        for pod, member_count in rows
    ]


@router.post("", response_model=PodResponse, status_code=status.HTTP_201_CREATED)
def create_pod(
    payload: PodCreateInput,
    db: Session = Depends(get_db),
    _: Employee = Depends(
        require_roles(EmployeeRole.ADMIN, EmployeeRole.OPERATIONS_MANAGER)
    ),
) -> PodResponse:
    existing = db.scalar(
        select(Pod.id).where((Pod.code == payload.code) | (Pod.name == payload.name))
    )
    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A pod with this code or name already exists.",
        )

    lead = db.get(Employee, payload.lead_employee_id)
    if lead is None or not lead.is_active:
        raise HTTPException(status_code=404, detail="Active lead employee not found")
    if lead.role in {EmployeeRole.ADMIN, EmployeeRole.OPERATIONS_MANAGER}:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Select an employee or non-admin team member to lead the new pod.",
        )
    leading_other = db.scalar(select(Pod.id).where(Pod.lead_employee_id == lead.id))
    if leading_other is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Selected employee already leads another pod.",
        )

    pod = Pod(
        id=uuid4(),
        code=payload.code,
        name=payload.name,
        lead_employee_id=lead.id,
    )
    db.add(pod)
    lead.pod_id = pod.id
    lead.role = EmployeeRole.POD_LEAD
    db.commit()
    return PodResponse(
        id=str(pod.id),
        code=pod.code,
        name=pod.name,
        lead_employee_id=str(pod.lead_employee_id),
        member_count=1,
    )
