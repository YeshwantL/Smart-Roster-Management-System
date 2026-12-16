import logging
import smtplib
from email.message import EmailMessage
from typing import Any
from uuid import UUID

from fastapi import BackgroundTasks
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import Settings, get_settings
from app.models import Employee, EmployeeRole, InAppNotification, RosterChangeImpact

logger = logging.getLogger(__name__)


def create_notification(
    db: Session,
    recipient_employee_id: UUID,
    *,
    notification_type: str,
    title: str,
    message: str,
    data: dict[str, Any] | None = None,
    deduplication_key: str | None = None,
) -> InAppNotification | None:
    if deduplication_key is not None:
        existing = db.scalar(
            select(InAppNotification.id).where(
                InAppNotification.recipient_employee_id == recipient_employee_id,
                InAppNotification.deduplication_key == deduplication_key,
            )
        )
        if existing is not None:
            return None

    notification = InAppNotification(
        recipient_employee_id=recipient_employee_id,
        notification_type=notification_type,
        title=title,
        message=message,
        data=data or {},
        deduplication_key=deduplication_key,
    )
    db.add(notification)
    db.flush()
    return notification


def create_schedule_impact_notifications(
    db: Session,
    impacts: list[RosterChangeImpact],
) -> list[InAppNotification | None]:
    if not impacts:
        return []

    managers = db.scalars(
        select(Employee).where(
            Employee.is_active.is_(True),
            Employee.role.in_(
                [EmployeeRole.ADMIN, EmployeeRole.OPERATIONS_MANAGER]
            ),
        )
    ).all()
    notifications: list[InAppNotification | None] = []
    for impact in impacts:
        recipients = {manager.id for manager in managers}
        recipients.update(
            UUID(employee_id)
            for entry in impact.affected_entries
            if (employee_id := entry.get("employee_id")) is not None
        )
        if impact.employee_id is not None:
            recipients.add(impact.employee_id)
        for recipient_id in sorted(recipients, key=str):
            notifications.append(
                create_notification(
                    db,
                    recipient_id,
                    notification_type="SCHEDULE_IMPACT",
                    title="Schedule change may affect a roster",
                    message=(
                        f"{impact.change_type.replace('_', ' ').title()} affects "
                        f"a published roster between {impact.start_date} and "
                        f"{impact.end_date}. Manager review may be required."
                    ),
                    data={
                        "impact_id": str(impact.id),
                        "roster_version_id": str(impact.roster_version_id),
                        "change_type": impact.change_type,
                    },
                    deduplication_key=(
                        f"schedule-impact:{impact.roster_version_id}:"
                        f"{impact.source_record_id}:{impact.start_date}:"
                        f"{impact.end_date}:{impact.change_type}"
                    ),
                )
            )
    return notifications


def queue_notification_emails(
    background_tasks: BackgroundTasks,
    db: Session,
    notifications: list[InAppNotification | None],
) -> None:
    settings = get_settings()
    if not settings.smtp_host or not settings.smtp_from_email:
        return

    for notification in notifications:
        if notification is None:
            continue
        employee = db.get(Employee, notification.recipient_employee_id)
        if employee is not None:
            background_tasks.add_task(
                send_notification_email,
                employee.email,
                notification.title,
                notification.message,
                settings,
            )



def send_notification_email(
    recipient_email: str,
    subject: str,
    body: str,
    settings: Settings,
) -> None:
    if not settings.smtp_host or not settings.smtp_from_email:
        return

    message = EmailMessage()
    message["Subject"] = subject
    message["From"] = settings.smtp_from_email
    message["To"] = recipient_email
    message.set_content(body)

    try:
        with smtplib.SMTP(
            settings.smtp_host,
            settings.smtp_port,
            timeout=settings.smtp_timeout_seconds,
        ) as smtp:
            if settings.smtp_use_tls:
                smtp.starttls()
            if settings.smtp_username:
                smtp.login(settings.smtp_username, settings.smtp_password)
            smtp.send_message(message)
    except (OSError, smtplib.SMTPException):
        logger.exception("Could not send notification email")
