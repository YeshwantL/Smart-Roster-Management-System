from datetime import date, time
from typing import TYPE_CHECKING
from uuid import UUID

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    ForeignKey,
    Integer,
    String,
    Time,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, TimestampMixin, UUIDPrimaryKey

if TYPE_CHECKING:
    from app.models.organization import Process


class OperatingRule(UUIDPrimaryKey, TimestampMixin, Base):
    __tablename__ = "operating_rules"
    __table_args__ = (
        UniqueConstraint(
            "process_id", "day_of_week", "shift_code",
            name="uq_operating_rules_process_day_shift",
        ),
        CheckConstraint("day_of_week BETWEEN 0 AND 6", name="ck_operating_rules_weekday"),
        CheckConstraint("end_time > start_time", name="ck_operating_rules_time_range"),
        CheckConstraint(
            "min_staff >= 0 AND (max_staff IS NULL OR max_staff >= min_staff)",
            name="ck_operating_rules_staff_bounds",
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

    process: Mapped["Process"] = relationship(back_populates="operating_rules")


class Holiday(UUIDPrimaryKey, TimestampMixin, Base):
    __tablename__ = "holidays"
    __table_args__ = (UniqueConstraint("date", name="uq_holidays_date"),)

    date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    description: Mapped[str] = mapped_column(String(300), nullable=False, default="")
