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
from app.models.enums import HolidayPolicy

if TYPE_CHECKING:
    from app.models.organization import Process


class OperatingRule(UUIDPrimaryKey, TimestampMixin, Base):
    __tablename__ = "operating_rules"
    __table_args__ = (
        UniqueConstraint(
            "process_id", "day_of_week", "shift_code", "effective_from",
            name="uq_operating_rules_process_day_shift",
        ),
        CheckConstraint("day_of_week BETWEEN 0 AND 6", name="ck_operating_rules_weekday"),
        CheckConstraint("end_time > start_time", name="ck_operating_rules_time_range"),
        CheckConstraint(
            "min_staff >= 0 AND (max_staff IS NULL OR max_staff >= min_staff)",
            name="ck_operating_rules_staff_bounds",
        ),
        CheckConstraint(
            "effective_to IS NULL OR effective_to >= effective_from",
            name="ck_operating_rules_effective_range",
        ),
    )

    process_id: Mapped[UUID] = mapped_column(
        ForeignKey("processes.id", ondelete="CASCADE"), nullable=False, index=True
    )
    day_of_week: Mapped[int] = mapped_column(Integer, nullable=False)
    shift_code: Mapped[str] = mapped_column(String(32), nullable=False)
    start_time: Mapped[time] = mapped_column(Time, nullable=False)
    end_time: Mapped[time] = mapped_column(Time, nullable=False)
    min_staff: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    max_staff: Mapped[int | None] = mapped_column(Integer)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    effective_from: Mapped[date] = mapped_column(
        Date, nullable=False, server_default="1900-01-01"
    )
    effective_to: Mapped[date | None] = mapped_column(Date)

    process: Mapped["Process"] = relationship(back_populates="operating_rules")


class OperatingCalendar(UUIDPrimaryKey, TimestampMixin, Base):
    __tablename__ = "operating_calendars"
    __table_args__ = (
        UniqueConstraint(
            "process_id", "effective_from", name="uq_operating_calendars_process_start"
        ),
        CheckConstraint(
            "effective_to IS NULL OR effective_to >= effective_from",
            name="ck_operating_calendars_effective_range",
        ),
    )

    process_id: Mapped[UUID] = mapped_column(
        ForeignKey("processes.id", ondelete="CASCADE"), nullable=False, index=True
    )
    effective_from: Mapped[date] = mapped_column(Date, nullable=False)
    effective_to: Mapped[date | None] = mapped_column(Date)
    public_holiday_policy: Mapped[HolidayPolicy] = mapped_column(
        SAEnum(
            HolidayPolicy,
            name="holiday_policy",
            native_enum=False,
            values_callable=lambda enum: [item.value for item in enum],
            length=16,
        ),
        nullable=False,
        default=HolidayPolicy.CLOSED,
    )
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)

    process: Mapped["Process"] = relationship(back_populates="operating_calendars")


class Holiday(UUIDPrimaryKey, TimestampMixin, Base):
    __tablename__ = "holidays"
    __table_args__ = (UniqueConstraint("date", name="uq_holidays_date"),)

    date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    description: Mapped[str] = mapped_column(String(300), nullable=False, default="")

    process_overrides: Mapped[list["HolidayProcessOverride"]] = relationship(
        back_populates="holiday", cascade="all, delete-orphan"
    )


class HolidayProcessOverride(UUIDPrimaryKey, TimestampMixin, Base):
    __tablename__ = "holiday_process_overrides"
    __table_args__ = (
        UniqueConstraint(
            "process_id", "holiday_id", name="uq_holiday_override_process_date"
        ),
    )

    process_id: Mapped[UUID] = mapped_column(
        ForeignKey("processes.id", ondelete="CASCADE"), nullable=False, index=True
    )
    holiday_id: Mapped[UUID] = mapped_column(
        ForeignKey("holidays.id", ondelete="CASCADE"), nullable=False, index=True
    )
    requires_coverage: Mapped[bool] = mapped_column(Boolean, nullable=False)
    notes: Mapped[str] = mapped_column(String(300), nullable=False, default="")

    process: Mapped["Process"] = relationship(
        back_populates="holiday_overrides"
    )
    holiday: Mapped["Holiday"] = relationship(back_populates="process_overrides")
