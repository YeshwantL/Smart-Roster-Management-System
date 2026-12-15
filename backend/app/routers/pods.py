from fastapi import APIRouter, Depends
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.database import get_db
from app.dependencies import require_roles
from app.models import EmployeeRole, Pod
from app.schemas.pods import PodResponse

router = APIRouter(prefix="/api/pods", tags=["pods"])


@router.get("", response_model=list[PodResponse])
def list_pods(
    db: Session = Depends(get_db),
    _: object = Depends(
        require_roles(EmployeeRole.ADMIN, EmployeeRole.OPERATIONS_MANAGER)
    ),
) -> list[PodResponse]:
    rows = db.execute(
        select(Pod, func.count(Pod.id))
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
