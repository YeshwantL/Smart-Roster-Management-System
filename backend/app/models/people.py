from datetime import date, time
from typing import TYPE_CHECKING
from uuid import UUID

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    Enum as SAEnum,
    ForeignKey,
    Integer,
    String,
    Time,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, TimestampMixin, UUIDPrimaryKey
from app.models.enums import EmployeeRole, LeaveStatus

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
        back_populates="employee", cascade="all, delete-orphan"
    )
    weekly_off_preferences: Mapped[list["WeeklyOffPreference"]] = relationship(
        back_populates="employee", cascade="all, delete-orphan"
    )


class EmployeeAssignment(UUIDPrimaryKey, TimestampMixin, Base):
    __tablename__ = "employee_assignments"
    __table_args__ = (
        UniqueConstraint(
            "employee_id", "process_id", name="uq_employee_assignments_employee_process"
        ),
    )

    employee_id: Mapped[UUID] = mapped_column(
        ForeignKey("employees.id", ondelete="CASCADE"), nullable=False, index=True
    )
    process_id: Mapped[UUID] = mapped_column(
        ForeignKey("processes.id", ondelete="CASCADE"), nullable=False, index=True
    )
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)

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
        UniqueConstraint(
            "employee_id", "start_date", "end_date", name="uq_leaves_employee_dates"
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
    reason: Mapped[str] = mapped_column(String(300), nullable=False, default="")

    employee: Mapped["Employee"] = relationship(back_populates="leaves")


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
