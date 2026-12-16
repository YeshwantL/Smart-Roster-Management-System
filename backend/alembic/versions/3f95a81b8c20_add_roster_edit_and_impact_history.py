"""add roster edit and impact history

Revision ID: 3f95a81b8c20
Revises: f7e13d5a0d21
Create Date: 2026-12-16 11:35:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "3f95a81b8c20"
down_revision: Union[str, Sequence[str], None] = "f7e13d5a0d21"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table("roster_versions") as batch_op:
        batch_op.add_column(
            sa.Column(
                "requires_review",
                sa.Boolean(),
                server_default=sa.false(),
                nullable=False,
            )
        )

    op.create_table(
        "roster_edit_audits",
        sa.Column("source_roster_version_id", sa.Uuid(), nullable=False),
        sa.Column("roster_version_id", sa.Uuid(), nullable=False),
        sa.Column("changed_by_employee_id", sa.Uuid(), nullable=True),
        sa.Column("action", sa.String(length=32), nullable=False),
        sa.Column("changes", sa.JSON(), nullable=False),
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
        sa.ForeignKeyConstraint(
            ["changed_by_employee_id"], ["employees.id"], ondelete="SET NULL"
        ),
        sa.ForeignKeyConstraint(
            ["roster_version_id"], ["roster_versions.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["source_roster_version_id"], ["roster_versions.id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        op.f("ix_roster_edit_audits_changed_by_employee_id"),
        "roster_edit_audits",
        ["changed_by_employee_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_roster_edit_audits_roster_version_id"),
        "roster_edit_audits",
        ["roster_version_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_roster_edit_audits_source_roster_version_id"),
        "roster_edit_audits",
        ["source_roster_version_id"],
        unique=False,
    )
    op.create_index(
        "ix_roster_edit_audits_version_created",
        "roster_edit_audits",
        ["roster_version_id", "created_at"],
        unique=False,
    )

    op.create_table(
        "roster_change_impacts",
        sa.Column("roster_version_id", sa.Uuid(), nullable=False),
        sa.Column("change_type", sa.String(length=40), nullable=False),
        sa.Column("source_record_id", sa.Uuid(), nullable=False),
        sa.Column("employee_id", sa.Uuid(), nullable=True),
        sa.Column("process_id", sa.Uuid(), nullable=True),
        sa.Column("start_date", sa.Date(), nullable=False),
        sa.Column("end_date", sa.Date(), nullable=False),
        sa.Column("affected_entries", sa.JSON(), nullable=False),
        sa.Column(
            "status", sa.String(length=16), server_default="PENDING", nullable=False
        ),
        sa.Column("generated_roster_version_id", sa.Uuid(), nullable=True),
        sa.Column("created_by_employee_id", sa.Uuid(), nullable=True),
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
        sa.ForeignKeyConstraint(
            ["created_by_employee_id"], ["employees.id"], ondelete="SET NULL"
        ),
        sa.ForeignKeyConstraint(
            ["employee_id"], ["employees.id"], ondelete="SET NULL"
        ),
        sa.ForeignKeyConstraint(
            ["generated_roster_version_id"],
            ["roster_versions.id"],
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["process_id"], ["processes.id"], ondelete="SET NULL"
        ),
        sa.ForeignKeyConstraint(
            ["roster_version_id"], ["roster_versions.id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        op.f("ix_roster_change_impacts_employee_id"),
        "roster_change_impacts",
        ["employee_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_roster_change_impacts_process_id"),
        "roster_change_impacts",
        ["process_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_roster_change_impacts_roster_version_id"),
        "roster_change_impacts",
        ["roster_version_id"],
        unique=False,
    )
    op.create_index(
        "ix_roster_change_impacts_status_created",
        "roster_change_impacts",
        ["status", "created_at"],
        unique=False,
    )
    op.create_index(
        "ix_roster_change_impacts_roster_status",
        "roster_change_impacts",
        ["roster_version_id", "status"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(
        "ix_roster_change_impacts_roster_status",
        table_name="roster_change_impacts",
    )
    op.drop_index(
        "ix_roster_change_impacts_status_created",
        table_name="roster_change_impacts",
    )
    op.drop_index(
        op.f("ix_roster_change_impacts_roster_version_id"),
        table_name="roster_change_impacts",
    )
    op.drop_index(
        op.f("ix_roster_change_impacts_process_id"),
        table_name="roster_change_impacts",
    )
    op.drop_index(
        op.f("ix_roster_change_impacts_employee_id"),
        table_name="roster_change_impacts",
    )
    op.drop_table("roster_change_impacts")

    op.drop_index(
        "ix_roster_edit_audits_version_created",
        table_name="roster_edit_audits",
    )
    op.drop_index(
        op.f("ix_roster_edit_audits_source_roster_version_id"),
        table_name="roster_edit_audits",
    )
    op.drop_index(
        op.f("ix_roster_edit_audits_roster_version_id"),
        table_name="roster_edit_audits",
    )
    op.drop_index(
        op.f("ix_roster_edit_audits_changed_by_employee_id"),
        table_name="roster_edit_audits",
    )
    op.drop_table("roster_edit_audits")

    with op.batch_alter_table("roster_versions") as batch_op:
        batch_op.drop_column("requires_review")
