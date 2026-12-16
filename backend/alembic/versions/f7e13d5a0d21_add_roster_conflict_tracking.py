"""add roster conflict tracking

Revision ID: f7e13d5a0d21
Revises: cda79261c635
Create Date: 2026-12-17 10:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "f7e13d5a0d21"
down_revision: Union[str, Sequence[str], None] = "cda79261c635"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table("employee_assignments") as batch_op:
        batch_op.add_column(sa.Column(
            "effective_from",
            sa.Date(),
            nullable=False,
            server_default=sa.text("'1900-01-01'"),
        ))
        batch_op.add_column(sa.Column("effective_to", sa.Date(), nullable=True))
        batch_op.create_check_constraint(
            "ck_employee_assignment_effective_range",
            "effective_to IS NULL OR effective_to >= effective_from",
        )
    op.create_index(
        "ix_employee_assignments_effective_to",
        "employee_assignments",
        ["effective_to"],
        unique=False,
    )

    conflict_type = sa.Enum(
        "UNCOVERED_SHIFT",
        "INSUFFICIENT_STAFFING",
        "APPROVED_LEAVE",
        "UNAVAILABLE",
        "WEEKLY_OFF",
        "HOLIDAY_VIOLATION",
        "OVERLAPPING_ASSIGNMENT",
        "CROSS_BRAND_CONFLICT",
        "INVALID_ASSIGNMENT",
        "EXPIRED_ASSIGNMENT",
        "CAPACITY_EXCEEDED",
        "PREFERENCE_VIOLATION",
        "COVERAGE_IMPACT",
        name="roster_conflict_type",
        native_enum=False,
        length=32,
    )
    severity = sa.Enum(
        "CRITICAL",
        "HIGH",
        "MEDIUM",
        "LOW",
        name="roster_conflict_severity",
        native_enum=False,
        length=16,
    )
    resolution_status = sa.Enum(
        "OPEN",
        "RESOLVED",
        name="roster_conflict_status",
        native_enum=False,
        length=16,
    )
    op.create_table(
        "roster_conflicts",
        sa.Column("roster_version_id", sa.Uuid(), nullable=False),
        sa.Column("fingerprint", sa.String(length=64), nullable=False),
        sa.Column("conflict_type", conflict_type, nullable=False),
        sa.Column("severity", severity, nullable=False),
        sa.Column(
            "resolution_status",
            resolution_status,
            server_default="OPEN",
            nullable=False,
        ),
        sa.Column(
            "is_hard_constraint", sa.Boolean(), server_default=sa.true(), nullable=False
        ),
        sa.Column("work_date", sa.Date(), nullable=False),
        sa.Column("brand_id", sa.Uuid(), nullable=True),
        sa.Column("process_id", sa.Uuid(), nullable=True),
        sa.Column("employee_id", sa.Uuid(), nullable=True),
        sa.Column("affected_entry_id", sa.Uuid(), nullable=True),
        sa.Column("related_entry_id", sa.Uuid(), nullable=True),
        sa.Column("operating_rule_id", sa.Uuid(), nullable=True),
        sa.Column("explanation", sa.Text(), nullable=False),
        sa.Column("suggested_resolution", sa.Text(), nullable=False),
        sa.Column("backup_recommendations", sa.JSON(), nullable=False),
        sa.Column("details", sa.JSON(), nullable=False),
        sa.Column("resolution_note", sa.String(length=500), nullable=True),
        sa.Column("resolved_by_employee_id", sa.Uuid(), nullable=True),
        sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.CheckConstraint(
            "resolution_status != 'RESOLVED' OR resolved_at IS NOT NULL",
            name="ck_roster_conflict_resolved_timestamp",
        ),
        sa.ForeignKeyConstraint(
            ["affected_entry_id"], ["roster_entries.id"], ondelete="SET NULL"
        ),
        sa.ForeignKeyConstraint(["brand_id"], ["brands.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["employee_id"], ["employees.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(
            ["operating_rule_id"], ["operating_rules.id"], ondelete="SET NULL"
        ),
        sa.ForeignKeyConstraint(["process_id"], ["processes.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(
            ["related_entry_id"], ["roster_entries.id"], ondelete="SET NULL"
        ),
        sa.ForeignKeyConstraint(
            ["resolved_by_employee_id"], ["employees.id"], ondelete="SET NULL"
        ),
        sa.ForeignKeyConstraint(
            ["roster_version_id"], ["roster_versions.id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "roster_version_id", "fingerprint", name="uq_roster_conflict_fingerprint"
        ),
    )
    op.create_index(
        op.f("ix_roster_conflicts_roster_version_id"),
        "roster_conflicts",
        ["roster_version_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_roster_conflicts_work_date"),
        "roster_conflicts",
        ["work_date"],
        unique=False,
    )
    op.create_index(
        op.f("ix_roster_conflicts_brand_id"),
        "roster_conflicts",
        ["brand_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_roster_conflicts_process_id"),
        "roster_conflicts",
        ["process_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_roster_conflicts_employee_id"),
        "roster_conflicts",
        ["employee_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_roster_conflicts_affected_entry_id"),
        "roster_conflicts",
        ["affected_entry_id"],
        unique=False,
    )
    op.create_index(
        "ix_roster_conflicts_version_status",
        "roster_conflicts",
        ["roster_version_id", "resolution_status"],
        unique=False,
    )
    op.create_index(
        "ix_roster_conflicts_version_date",
        "roster_conflicts",
        ["roster_version_id", "work_date"],
        unique=False,
    )
    op.create_index(
        "ix_roster_conflicts_type_severity",
        "roster_conflicts",
        ["conflict_type", "severity"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_roster_conflicts_type_severity", table_name="roster_conflicts")
    op.drop_index("ix_roster_conflicts_version_date", table_name="roster_conflicts")
    op.drop_index("ix_roster_conflicts_version_status", table_name="roster_conflicts")
    op.drop_index(
        op.f("ix_roster_conflicts_affected_entry_id"), table_name="roster_conflicts"
    )
    op.drop_index(op.f("ix_roster_conflicts_employee_id"), table_name="roster_conflicts")
    op.drop_index(op.f("ix_roster_conflicts_process_id"), table_name="roster_conflicts")
    op.drop_index(op.f("ix_roster_conflicts_brand_id"), table_name="roster_conflicts")
    op.drop_index(op.f("ix_roster_conflicts_work_date"), table_name="roster_conflicts")
    op.drop_index(
        op.f("ix_roster_conflicts_roster_version_id"), table_name="roster_conflicts"
    )
    op.drop_table("roster_conflicts")
    op.drop_index(
        "ix_employee_assignments_effective_to", table_name="employee_assignments"
    )
    with op.batch_alter_table("employee_assignments") as batch_op:
        batch_op.drop_constraint(
            "ck_employee_assignment_effective_range", type_="check"
        )
        batch_op.drop_column("effective_to")
        batch_op.drop_column("effective_from")
