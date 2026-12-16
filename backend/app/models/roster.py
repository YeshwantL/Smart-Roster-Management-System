from datetime import date, time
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
    Integer,
    JSON,
    String,
    Time,
    UniqueConstraint,
    false,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, TimestampMixin, UUIDPrimaryKey
from app.models.calendar import OperatingRule
from app.models.enums import RosterEntryStatus, RosterSolverStatus
from app.models.organization import Process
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
