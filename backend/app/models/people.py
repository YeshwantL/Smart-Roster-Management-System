from datetime import date, datetime, time
from typing import TYPE_CHECKING
from uuid import UUID

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    Enum as SAEnum,
    ForeignKey,
    Integer,
    String,
    Time,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, TimestampMixin, UUIDPrimaryKey
from app.models.enums import CompOffStatus, EmployeeRole, LeaveStatus, LeaveType

if TYPE_CHECKING:
    from app.models.organization import Pod, Process


class Employee(UUIDPrimaryKey, TimestampMixin, Base):
    __tablename__ = "employees"
    __table_args__ = (
        UniqueConstraint("email", name="uq_employees_email"),
        UniqueConstraint("id", "pod_id", name="uq_employees_id_pod"),
    )

    full_name: Mapped[str] = mapped_column(String(120), nullable=False)
    email: Mapped[str] = mapped_column(String(320), nullable=False, index=True)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    role: Mapped[EmployeeRole] = mapped_column(
        SAEnum(
            EmployeeRole,
            name="employee_role",
            native_enum=False,
            values_callable=lambda enum: [item.value for item in enum],
            length=32,
        ),
        nullable=False,
        default=EmployeeRole.EMPLOYEE,
        index=True,
    )
    pod_id: Mapped[UUID] = mapped_column(
        ForeignKey(
            "pods.id",
            name="fk_employees_pod_id_pods",
            ondelete="RESTRICT",
            deferrable=True,
            initially="DEFERRED",
            use_alter=True,
        ),
        nullable=False,
        index=True,
    )
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    max_daily_work_minutes: Mapped[int] = mapped_column(
        Integer, nullable=False, default=720, server_default=text("720")
    )
    max_weekly_work_minutes: Mapped[int] = mapped_column(
        Integer, nullable=False, default=3600, server_default=text("3600")
    )
    max_consecutive_work_days: Mapped[int] = mapped_column(
        Integer, nullable=False, default=6, server_default=text("6")
    )

    pod: Mapped["Pod"] = relationship(
        back_populates="employees", foreign_keys=[pod_id]
    )
    assignments: Mapped[list["EmployeeAssignment"]] = relationship(
        back_populates="employee", cascade="all, delete-orphan"
    )
    availability: Mapped[list["EmployeeAvailability"]] = relationship(
        back_populates="employee", cascade="all, delete-orphan"
    )
    leaves: Mapped[list["Leave"]] = relationship(
        back_populates="employee",
        cascade="all, delete-orphan",
        foreign_keys="Leave.employee_id",
    )
    weekly_off_preferences: Mapped[list["WeeklyOffPreference"]] = relationship(
        back_populates="employee", cascade="all, delete-orphan"
    )
    weekly_offs: Mapped[list["EmployeeWeeklyOff"]] = relationship(
        back_populates="employee", cascade="all, delete-orphan"
    )
    schedule_exceptions: Mapped[list["EmployeeScheduleException"]] = relationship(
        back_populates="employee", cascade="all, delete-orphan"
    )
    comp_off_records: Mapped[list["CompOffRecord"]] = relationship(
        back_populates="employee", cascade="all, delete-orphan"
    )


class EmployeeAssignment(UUIDPrimaryKey, TimestampMixin, Base):
    __tablename__ = "employee_assignments"
    __table_args__ = (
        UniqueConstraint(
            "employee_id", "process_id", name="uq_employee_assignments_employee_process"
        ),
        CheckConstraint(
            "effective_to IS NULL OR effective_to >= effective_from",
            name="ck_employee_assignment_effective_range",
        ),
    )

    employee_id: Mapped[UUID] = mapped_column(
        ForeignKey("employees.id", ondelete="CASCADE"), nullable=False, index=True
    )
    process_id: Mapped[UUID] = mapped_column(
        ForeignKey("processes.id", ondelete="CASCADE"), nullable=False, index=True
    )
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    effective_from: Mapped[date] = mapped_column(
        Date, nullable=False, server_default=text("'1900-01-01'")
    )
    effective_to: Mapped[date | None] = mapped_column(Date, index=True)

    employee: Mapped["Employee"] = relationship(back_populates="assignments")
    process: Mapped["Process"] = relationship(back_populates="assignments")


class EmployeeAvailability(UUIDPrimaryKey, TimestampMixin, Base):
    __tablename__ = "employee_availability"
    __table_args__ = (
        UniqueConstraint(
            "employee_id", "day_of_week", "start_time", "end_time",
            name="uq_employee_availability_slot",
        ),
        CheckConstraint(
            "day_of_week BETWEEN 0 AND 6", name="ck_employee_availability_weekday"
        ),
        CheckConstraint(
            "end_time > start_time", name="ck_employee_availability_time_range"
        ),
    )

    employee_id: Mapped[UUID] = mapped_column(
        ForeignKey("employees.id", ondelete="CASCADE"), nullable=False, index=True
    )
    day_of_week: Mapped[int] = mapped_column(Integer, nullable=False)
    start_time: Mapped[time] = mapped_column(Time, nullable=False)
    end_time: Mapped[time] = mapped_column(Time, nullable=False)
    is_available: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)

    employee: Mapped["Employee"] = relationship(back_populates="availability")


class Leave(UUIDPrimaryKey, TimestampMixin, Base):
    __tablename__ = "leaves"
    __table_args__ = (
        CheckConstraint("end_date >= start_date", name="ck_leaves_date_range"),
        CheckConstraint(
            "comp_off_record_id IS NULL OR leave_type = 'COMP_OFF'",
            name="ck_leaves_comp_off_type",
        ),
    )

    employee_id: Mapped[UUID] = mapped_column(
        ForeignKey("employees.id", ondelete="CASCADE"), nullable=False, index=True
    )
    start_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    end_date: Mapped[date] = mapped_column(Date, nullable=False)
    status: Mapped[LeaveStatus] = mapped_column(
        SAEnum(
            LeaveStatus,
            name="leave_status",
            native_enum=False,
            values_callable=lambda enum: [item.value for item in enum],
            length=16,
        ),
        nullable=False,
        default=LeaveStatus.PENDING,
    )
    leave_type: Mapped[LeaveType] = mapped_column(
        SAEnum(
            LeaveType,
            name="leave_type",
            native_enum=False,
            values_callable=lambda enum: [item.value for item in enum],
            length=16,
        ),
        nullable=False,
        default=LeaveType.PLANNED,
        server_default=LeaveType.PLANNED.value,
    )
    reason: Mapped[str] = mapped_column(String(300), nullable=False, default="")
    created_by_employee_id: Mapped[UUID | None] = mapped_column(
        ForeignKey(
            "employees.id",
            name="fk_leaves_created_by_employee_id_employees",
            ondelete="SET NULL",
        ),
        index=True,
    )
    reviewed_by_employee_id: Mapped[UUID | None] = mapped_column(
        ForeignKey(
            "employees.id",
            name="fk_leaves_reviewed_by_employee_id_employees",
            ondelete="SET NULL",
        ),
        index=True,
    )
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    review_comment: Mapped[str] = mapped_column(
        String(300), nullable=False, default="", server_default=""
    )
    comp_off_record_id: Mapped[UUID | None] = mapped_column(
        ForeignKey(
            "comp_off_records.id",
            name="fk_leaves_comp_off_record_id_comp_off_records",
            ondelete="RESTRICT",
        ),
        index=True,
    )

    employee: Mapped["Employee"] = relationship(
        back_populates="leaves", foreign_keys=[employee_id]
    )
    created_by: Mapped["Employee | None"] = relationship(
        foreign_keys=[created_by_employee_id]
    )
    reviewed_by: Mapped["Employee | None"] = relationship(
        foreign_keys=[reviewed_by_employee_id]
    )
    comp_off_record: Mapped["CompOffRecord | None"] = relationship(
        back_populates="leave_requests"
    )


class WeeklyOffPreference(UUIDPrimaryKey, TimestampMixin, Base):
    __tablename__ = "weekly_off_preferences"
    __table_args__ = (
        UniqueConstraint(
            "employee_id", "day_of_week", name="uq_weekly_off_employee_day"
        ),
        UniqueConstraint(
            "employee_id", "preference_rank", name="uq_weekly_off_employee_rank"
        ),
        CheckConstraint("day_of_week BETWEEN 0 AND 6", name="ck_weekly_off_weekday"),
        CheckConstraint("preference_rank >= 1", name="ck_weekly_off_rank"),
    )

    employee_id: Mapped[UUID] = mapped_column(
        ForeignKey("employees.id", ondelete="CASCADE"), nullable=False, index=True
    )
    day_of_week: Mapped[int] = mapped_column(Integer, nullable=False)
    preference_rank: Mapped[int] = mapped_column(Integer, nullable=False)

    employee: Mapped["Employee"] = relationship(
        back_populates="weekly_off_preferences"
    )


class EmployeeWeeklyOff(UUIDPrimaryKey, TimestampMixin, Base):
    __tablename__ = "employee_weekly_offs"
    __table_args__ = (
        UniqueConstraint(
            "employee_id", "day_of_week", "effective_from",
            name="uq_employee_weekly_off_start",
        ),
        CheckConstraint(
            "day_of_week BETWEEN 0 AND 6", name="ck_employee_weekly_off_weekday"
        ),
        CheckConstraint(
            "effective_to IS NULL OR effective_to >= effective_from",
            name="ck_employee_weekly_off_effective_range",
        ),
    )

    employee_id: Mapped[UUID] = mapped_column(
        ForeignKey("employees.id", ondelete="CASCADE"), nullable=False, index=True
    )
    day_of_week: Mapped[int] = mapped_column(Integer, nullable=False)
    effective_from: Mapped[date] = mapped_column(Date, nullable=False)
    effective_to: Mapped[date | None] = mapped_column(Date)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)

    employee: Mapped["Employee"] = relationship(back_populates="weekly_offs")


class EmployeeScheduleException(UUIDPrimaryKey, TimestampMixin, Base):
    __tablename__ = "employee_schedule_exceptions"
    __table_args__ = (
        CheckConstraint(
            "(start_time IS NULL AND end_time IS NULL) OR "
            "(start_time IS NOT NULL AND end_time IS NOT NULL AND end_time > start_time)",
            name="ck_schedule_exception_time_range",
        ),
    )

    employee_id: Mapped[UUID] = mapped_column(
        ForeignKey("employees.id", ondelete="CASCADE"), nullable=False, index=True
    )
    process_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("processes.id", ondelete="CASCADE"), index=True
    )
    exception_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    start_time: Mapped[time | None] = mapped_column(Time)
    end_time: Mapped[time | None] = mapped_column(Time)
    is_available: Mapped[bool] = mapped_column(Boolean, nullable=False)
    reason: Mapped[str] = mapped_column(String(300), nullable=False, default="")

    employee: Mapped["Employee"] = relationship(back_populates="schedule_exceptions")
    process: Mapped["Process | None"] = relationship()


class CompOffRecord(UUIDPrimaryKey, TimestampMixin, Base):
    __tablename__ = "comp_off_records"
    __table_args__ = (
        CheckConstraint(
            "expires_on IS NULL OR expires_on >= earned_on",
            name="ck_comp_off_expiry_range",
        ),
    )

    employee_id: Mapped[UUID] = mapped_column(
        ForeignKey("employees.id", ondelete="CASCADE"), nullable=False, index=True
    )
    earned_on: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    expires_on: Mapped[date | None] = mapped_column(Date)
    used_on: Mapped[date | None] = mapped_column(Date)
    status: Mapped[CompOffStatus] = mapped_column(
        SAEnum(
            CompOffStatus,
            name="comp_off_status",
            native_enum=False,
            values_callable=lambda enum: [item.value for item in enum],
            length=16,
        ),
        nullable=False,
        default=CompOffStatus.AVAILABLE,
    )
    reason: Mapped[str] = mapped_column(String(300), nullable=False, default="")

    employee: Mapped["Employee"] = relationship(back_populates="comp_off_records")
    leave_requests: Mapped[list["Leave"]] = relationship(
        back_populates="comp_off_record"
    )
