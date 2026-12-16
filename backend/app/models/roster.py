from datetime import date, datetime, time
from typing import Any
from uuid import UUID

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    Enum as SAEnum,
    ForeignKey,
    ForeignKeyConstraint,
    Float,
    Index,
    Integer,
    JSON,
    String,
    Text,
    Time,
    UniqueConstraint,
    false,
    true,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, TimestampMixin, UUIDPrimaryKey
from app.models.calendar import OperatingRule
from app.models.enums import (
    RosterConflictSeverity,
    RosterConflictStatus,
    RosterConflictType,
    RosterEntryStatus,
    RosterSolverStatus,
)
from app.models.organization import Brand, Process
from app.models.people import Employee


class RosterVersion(UUIDPrimaryKey, TimestampMixin, Base):
    __tablename__ = "roster_versions"
    __table_args__ = (
        UniqueConstraint("year", "month", "version_number", name="uq_roster_version_number"),
        CheckConstraint("month BETWEEN 1 AND 12", name="ck_roster_versions_month"),
        CheckConstraint("year BETWEEN 2000 AND 2100", name="ck_roster_versions_year"),
        CheckConstraint("version_number >= 1", name="ck_roster_versions_version_number"),
        CheckConstraint(
            "solver_wall_time_seconds >= 0",
            name="ck_roster_versions_solver_wall_time",
        ),
    )

    year: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    month: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    version_number: Mapped[int] = mapped_column(Integer, nullable=False)
    generation_group_id: Mapped[UUID | None] = mapped_column(index=True)
    fairness_score: Mapped[float | None] = mapped_column(Float)
    fairness_summary: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    solver_status: Mapped[RosterSolverStatus] = mapped_column(
        SAEnum(
            RosterSolverStatus,
            name="roster_solver_status",
            native_enum=False,
            values_callable=lambda enum: [item.value for item in enum],
            length=16,
        ),
        nullable=False,
    )
    is_published: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=false()
    )
    requires_review: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=false()
    )
    objective_value: Mapped[int | None] = mapped_column(Integer)
    solver_wall_time_seconds: Mapped[float] = mapped_column(nullable=False, default=0.0)
    diagnostics: Mapped[list[dict[str, Any]]] = mapped_column(JSON, nullable=False, default=list)
    coverage_summary: Mapped[list[dict[str, Any]]] = mapped_column(
        JSON, nullable=False, default=list
    )
    generated_by_employee_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("employees.id", ondelete="SET NULL"), index=True
    )

    generated_by: Mapped["Employee | None"] = relationship()
    entries: Mapped[list["RosterEntry"]] = relationship(
        back_populates="roster_version", cascade="all, delete-orphan"
    )
    conflicts: Mapped[list["RosterConflict"]] = relationship(
        back_populates="roster_version", cascade="all, delete-orphan"
    )


class RosterEntry(UUIDPrimaryKey, TimestampMixin, Base):
    __tablename__ = "roster_entries"
    __table_args__ = (
        UniqueConstraint(
            "roster_version_id",
            "employee_id",
            "work_date",
            "process_id",
            "operating_rule_id",
            name="uq_roster_entry_employee_shift",
        ),
        ForeignKeyConstraint(
            ["process_id", "brand_id"],
            ["processes.id", "processes.brand_id"],
            name="fk_roster_entries_process_brand",
            ondelete="CASCADE",
        ),
        CheckConstraint("end_time > start_time", name="ck_roster_entries_time_range"),
    )

    roster_version_id: Mapped[UUID] = mapped_column(
        ForeignKey("roster_versions.id", ondelete="CASCADE"), nullable=False, index=True
    )
    employee_id: Mapped[UUID] = mapped_column(
        ForeignKey("employees.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    work_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    brand_id: Mapped[UUID] = mapped_column(nullable=False, index=True)
    process_id: Mapped[UUID] = mapped_column(nullable=False, index=True)
    operating_rule_id: Mapped[UUID] = mapped_column(
        ForeignKey("operating_rules.id", ondelete="RESTRICT"), nullable=False
    )
    shift_code: Mapped[str] = mapped_column(String(32), nullable=False)
    start_time: Mapped[time] = mapped_column(Time, nullable=False)
    end_time: Mapped[time] = mapped_column(Time, nullable=False)
    status: Mapped[RosterEntryStatus] = mapped_column(
        SAEnum(
            RosterEntryStatus,
            name="roster_entry_status",
            native_enum=False,
            values_callable=lambda enum: [item.value for item in enum],
            length=16,
        ),
        nullable=False,
        default=RosterEntryStatus.SCHEDULED,
        server_default=RosterEntryStatus.SCHEDULED.value,
    )

    roster_version: Mapped["RosterVersion"] = relationship(back_populates="entries")
    employee: Mapped["Employee"] = relationship()
    process: Mapped["Process"] = relationship()
    operating_rule: Mapped["OperatingRule"] = relationship()


class RosterConflict(UUIDPrimaryKey, TimestampMixin, Base):
    __tablename__ = "roster_conflicts"
    __table_args__ = (
        UniqueConstraint(
            "roster_version_id", "fingerprint", name="uq_roster_conflict_fingerprint"
        ),
        CheckConstraint(
            "resolution_status != 'RESOLVED' OR resolved_at IS NOT NULL",
            name="ck_roster_conflict_resolved_timestamp",
        ),
        Index("ix_roster_conflicts_version_status", "roster_version_id", "resolution_status"),
        Index("ix_roster_conflicts_version_date", "roster_version_id", "work_date"),
        Index("ix_roster_conflicts_type_severity", "conflict_type", "severity"),
    )

    roster_version_id: Mapped[UUID] = mapped_column(
        ForeignKey("roster_versions.id", ondelete="CASCADE"), nullable=False, index=True
    )
    fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    conflict_type: Mapped[RosterConflictType] = mapped_column(
        SAEnum(
            RosterConflictType,
            name="roster_conflict_type",
            native_enum=False,
            values_callable=lambda enum: [item.value for item in enum],
            length=32,
        ),
        nullable=False,
    )
    severity: Mapped[RosterConflictSeverity] = mapped_column(
        SAEnum(
            RosterConflictSeverity,
            name="roster_conflict_severity",
            native_enum=False,
            values_callable=lambda enum: [item.value for item in enum],
            length=16,
        ),
        nullable=False,
    )
    resolution_status: Mapped[RosterConflictStatus] = mapped_column(
        SAEnum(
            RosterConflictStatus,
            name="roster_conflict_status",
            native_enum=False,
            values_callable=lambda enum: [item.value for item in enum],
            length=16,
        ),
        nullable=False,
        default=RosterConflictStatus.OPEN,
        server_default=RosterConflictStatus.OPEN.value,
    )
    is_hard_constraint: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=true()
    )
    work_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    brand_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("brands.id", ondelete="SET NULL"), index=True
    )
    process_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("processes.id", ondelete="SET NULL"), index=True
    )
    employee_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("employees.id", ondelete="SET NULL"), index=True
    )
    affected_entry_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("roster_entries.id", ondelete="SET NULL"), index=True
    )
    related_entry_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("roster_entries.id", ondelete="SET NULL")
    )
    operating_rule_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("operating_rules.id", ondelete="SET NULL")
    )
    explanation: Mapped[str] = mapped_column(Text, nullable=False)
    suggested_resolution: Mapped[str] = mapped_column(Text, nullable=False)
    backup_recommendations: Mapped[list[dict[str, Any]]] = mapped_column(
        JSON, nullable=False, default=list
    )
    details: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    resolution_note: Mapped[str | None] = mapped_column(String(500))
    resolved_by_employee_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("employees.id", ondelete="SET NULL")
    )
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    roster_version: Mapped["RosterVersion"] = relationship(back_populates="conflicts")
    brand: Mapped["Brand | None"] = relationship()
    process: Mapped["Process | None"] = relationship()
    employee: Mapped["Employee | None"] = relationship(
        foreign_keys=[employee_id]
    )

    @property
    def brand_name(self) -> str | None:
        return self.brand.name if self.brand is not None else None

    @property
    def process_name(self) -> str | None:
        return self.process.name if self.process is not None else None

    @property
    def employee_name(self) -> str | None:
        return self.employee.full_name if self.employee is not None else None


class RosterEditAudit(UUIDPrimaryKey, TimestampMixin, Base):
    __tablename__ = "roster_edit_audits"
    __table_args__ = (
        Index("ix_roster_edit_audits_version_created", "roster_version_id", "created_at"),
    )

    source_roster_version_id: Mapped[UUID] = mapped_column(
        ForeignKey("roster_versions.id", ondelete="CASCADE"), nullable=False, index=True
    )
    roster_version_id: Mapped[UUID] = mapped_column(
        ForeignKey("roster_versions.id", ondelete="CASCADE"), nullable=False, index=True
    )
    changed_by_employee_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("employees.id", ondelete="SET NULL"), index=True
    )
    action: Mapped[str] = mapped_column(String(32), nullable=False)
    changes: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)

    source_roster: Mapped["RosterVersion"] = relationship(
        foreign_keys=[source_roster_version_id]
    )
    roster: Mapped["RosterVersion"] = relationship(
        foreign_keys=[roster_version_id]
    )
    changed_by: Mapped["Employee | None"] = relationship()


class RosterChangeImpact(UUIDPrimaryKey, TimestampMixin, Base):
    __tablename__ = "roster_change_impacts"
    __table_args__ = (
        Index("ix_roster_change_impacts_status_created", "status", "created_at"),
        Index("ix_roster_change_impacts_roster_status", "roster_version_id", "status"),
    )

    roster_version_id: Mapped[UUID] = mapped_column(
        ForeignKey("roster_versions.id", ondelete="CASCADE"), nullable=False, index=True
    )
    change_type: Mapped[str] = mapped_column(String(40), nullable=False)
    source_record_id: Mapped[UUID] = mapped_column(nullable=False)
    employee_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("employees.id", ondelete="SET NULL"), index=True
    )
    process_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("processes.id", ondelete="SET NULL"), index=True
    )
    start_date: Mapped[date] = mapped_column(Date, nullable=False)
    end_date: Mapped[date] = mapped_column(Date, nullable=False)
    affected_entries: Mapped[list[dict[str, Any]]] = mapped_column(
        JSON, nullable=False, default=list
    )
    status: Mapped[str] = mapped_column(
        String(16), nullable=False, default="PENDING", server_default="PENDING"
    )
    generated_roster_version_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("roster_versions.id", ondelete="SET NULL")
    )
    created_by_employee_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("employees.id", ondelete="SET NULL")
    )

    roster: Mapped["RosterVersion"] = relationship(
        foreign_keys=[roster_version_id]
    )
    generated_roster: Mapped["RosterVersion | None"] = relationship(
        foreign_keys=[generated_roster_version_id]
    )
    employee: Mapped["Employee | None"] = relationship(
        foreign_keys=[employee_id]
    )
    process: Mapped["Process | None"] = relationship()
    created_by: Mapped["Employee | None"] = relationship(
        foreign_keys=[created_by_employee_id]
    )
