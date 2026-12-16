from datetime import datetime, timezone
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.database import get_db
from app.dependencies import get_current_user
from app.models import Employee, InAppNotification
from app.schemas.notifications import NotificationListResponse, NotificationResponse

router = APIRouter(prefix="/api/notifications", tags=["notifications"])


def _response(notification: InAppNotification) -> NotificationResponse:
    return NotificationResponse(
        id=notification.id,
        notification_type=notification.notification_type,
        title=notification.title,
        message=notification.message,
        data=notification.data,
        created_at=notification.created_at,
        read_at=notification.read_at,
    )


@router.get("", response_model=NotificationListResponse)
def list_notifications(
    unread_only: bool = Query(default=False),
    limit: int = Query(default=50, ge=1, le=100),
    db: Session = Depends(get_db),
    current_user: Employee = Depends(get_current_user),
) -> NotificationListResponse:
    unread_count = db.scalar(
        select(func.count(InAppNotification.id)).where(
            InAppNotification.recipient_employee_id == current_user.id,
            InAppNotification.read_at.is_(None),
        )
    ) or 0
    query = select(InAppNotification).where(
        InAppNotification.recipient_employee_id == current_user.id
    )
    if unread_only:
        query = query.where(InAppNotification.read_at.is_(None))
    items = db.scalars(
        query.order_by(InAppNotification.created_at.desc()).limit(limit)
    ).all()
    return NotificationListResponse(
        unread_count=unread_count,
        items=[_response(item) for item in items],
    )


@router.post("/{notification_id}/read", response_model=NotificationResponse)
def mark_notification_read(
    notification_id: UUID,
    db: Session = Depends(get_db),
    current_user: Employee = Depends(get_current_user),
) -> NotificationResponse:
    notification = db.scalar(
        select(InAppNotification).where(
            InAppNotification.id == notification_id,
            InAppNotification.recipient_employee_id == current_user.id,
        )
    )
    if notification is None:
        raise HTTPException(status_code=404, detail="Notification not found")
    if notification.read_at is None:
        notification.read_at = datetime.now(timezone.utc)
        db.commit()
        db.refresh(notification)
    return _response(notification)


@router.post("/read-all", status_code=204)
def mark_all_notifications_read(
    db: Session = Depends(get_db),
    current_user: Employee = Depends(get_current_user),
) -> None:
    db.execute(
        update(InAppNotification)
        .where(
            InAppNotification.recipient_employee_id == current_user.id,
            InAppNotification.read_at.is_(None),
        )
        .values(read_at=datetime.now(timezone.utc))
    )
    db.commit()
