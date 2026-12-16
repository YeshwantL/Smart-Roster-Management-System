from datetime import datetime
from typing import TYPE_CHECKING
from uuid import UUID

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    Enum as SAEnum,
    ForeignKey,
    Index,
    String,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, UUIDPrimaryKey
from app.models.enums import RosterApprovalStatus

if TYPE_CHECKING:
    from app.models.organization import Pod
    from app.models.people import Employee
    from app.models.roster import RosterVersion


class RosterApproval(UUIDPrimaryKey, Base):
    __tablename__ = "roster_approvals"
    __table_args__ = (
        UniqueConstraint(
            "roster_version_id", "pod_id", name="uq_roster_approval_version_pod"
        ),
        CheckConstraint(
            "status IN ('PENDING', 'APPROVED', 'CHANGES_REQUESTED')",
            name="ck_roster_approval_status",
        ),
        Index("ix_roster_approvals_reviewer_status", "reviewer_employee_id", "status"),
        Index("ix_roster_approvals_version_status", "roster_version_id", "status"),
    )

    roster_version_id: Mapped[UUID] = mapped_column(
        ForeignKey("roster_versions.id", ondelete="CASCADE"), nullable=False
    )
    pod_id: Mapped[UUID] = mapped_column(
        ForeignKey("pods.id", ondelete="RESTRICT"), nullable=False
    )
    reviewer_employee_id: Mapped[UUID] = mapped_column(
        ForeignKey("employees.id", ondelete="RESTRICT"), nullable=False
    )
    status: Mapped[RosterApprovalStatus] = mapped_column(
        SAEnum(
            RosterApprovalStatus,
            name="roster_approval_status",
            native_enum=False,
            values_callable=lambda enum: [item.value for item in enum],
            length=24,
        ),
        nullable=False,
        default=RosterApprovalStatus.PENDING,
        server_default=RosterApprovalStatus.PENDING.value,
    )
    requested_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    reviewed_by_employee_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("employees.id", ondelete="SET NULL")
    )
    comment: Mapped[str] = mapped_column(String(500), nullable=False, default="")

    roster_version: Mapped["RosterVersion"] = relationship()
    pod: Mapped["Pod"] = relationship()
    reviewer: Mapped["Employee"] = relationship(foreign_keys=[reviewer_employee_id])
    reviewed_by: Mapped["Employee | None"] = relationship(
        foreign_keys=[reviewed_by_employee_id]
    )
