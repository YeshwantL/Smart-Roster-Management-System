from uuid import UUID
from typing import TYPE_CHECKING

from sqlalchemy import (
    Boolean,
    ForeignKey,
    ForeignKeyConstraint,
    String,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, TimestampMixin, UUIDPrimaryKey

if TYPE_CHECKING:
    from app.models.calendar import HolidayProcessOverride, OperatingCalendar, OperatingRule
    from app.models.people import Employee, EmployeeAssignment


class Pod(UUIDPrimaryKey, TimestampMixin, Base):
    __tablename__ = "pods"
    __table_args__ = (
        UniqueConstraint("code", name="uq_pods_code"),
        UniqueConstraint("name", name="uq_pods_name"),
        ForeignKeyConstraint(
            ["lead_employee_id", "id"],
            ["employees.id", "employees.pod_id"],
            name="fk_pods_lead_in_same_pod",
            deferrable=True,
            initially="DEFERRED",
            use_alter=True,
        ),
    )

    code: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    lead_employee_id: Mapped[UUID] = mapped_column(nullable=False, unique=True)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)

    employees: Mapped[list["Employee"]] = relationship(
        back_populates="pod", foreign_keys="Employee.pod_id"
    )
    lead_employee: Mapped["Employee"] = relationship(
        primaryjoin="Pod.lead_employee_id == Employee.id",
        viewonly=True,
        uselist=False,
    )


class Brand(UUIDPrimaryKey, TimestampMixin, Base):
    __tablename__ = "brands"
    __table_args__ = (
        UniqueConstraint("code", name="uq_brands_code"),
        UniqueConstraint("name", name="uq_brands_name"),
    )

    code: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    client_name: Mapped[str] = mapped_column(String(120), nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)

    processes: Mapped[list["Process"]] = relationship(
        back_populates="brand", cascade="all, delete-orphan"
    )


class Process(UUIDPrimaryKey, TimestampMixin, Base):
    __tablename__ = "processes"
    __table_args__ = (
        UniqueConstraint("brand_id", "code", name="uq_processes_brand_code"),
        UniqueConstraint("brand_id", "name", name="uq_processes_brand_name"),
        UniqueConstraint("id", "brand_id", name="uq_processes_id_brand"),
    )

    brand_id: Mapped[UUID] = mapped_column(
        ForeignKey("brands.id", ondelete="CASCADE"), nullable=False, index=True
    )
    code: Mapped[str] = mapped_column(String(32), nullable=False)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    description: Mapped[str] = mapped_column(String(500), nullable=False, default="")
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)

    brand: Mapped["Brand"] = relationship(back_populates="processes")
    assignments: Mapped[list["EmployeeAssignment"]] = relationship(
        back_populates="process"
    )
    operating_rules: Mapped[list["OperatingRule"]] = relationship(
        back_populates="process", cascade="all, delete-orphan"
    )
    operating_calendars: Mapped[list["OperatingCalendar"]] = relationship(
        back_populates="process", cascade="all, delete-orphan"
    )
    holiday_overrides: Mapped[list["HolidayProcessOverride"]] = relationship(
        back_populates="process", cascade="all, delete-orphan"
    )
