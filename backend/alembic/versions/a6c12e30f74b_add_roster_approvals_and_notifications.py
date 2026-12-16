"""add roster approvals and in-app notifications

Revision ID: a6c12e30f74b
Revises: 3f95a81b8c20
Create Date: 2026-12-16 11:53:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "a6c12e30f74b"
down_revision: Union[str, Sequence[str], None] = "3f95a81b8c20"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "roster_approvals",
        sa.Column("roster_version_id", sa.Uuid(), nullable=False),
        sa.Column("pod_id", sa.Uuid(), nullable=False),
        sa.Column("reviewer_employee_id", sa.Uuid(), nullable=False),
        sa.Column(
            "status",
            sa.String(length=24),
            server_default="PENDING",
            nullable=False,
        ),
        sa.Column(
            "requested_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("reviewed_by_employee_id", sa.Uuid(), nullable=True),
        sa.Column("comment", sa.String(length=500), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.ForeignKeyConstraint(
            ["pod_id"], ["pods.id"], ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(
            ["reviewed_by_employee_id"], ["employees.id"], ondelete="SET NULL"
        ),
        sa.ForeignKeyConstraint(
            ["reviewer_employee_id"], ["employees.id"], ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(
            ["roster_version_id"], ["roster_versions.id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "roster_version_id", "pod_id", name="uq_roster_approval_version_pod"
        ),
        sa.CheckConstraint(
            "status IN ('PENDING', 'APPROVED', 'CHANGES_REQUESTED')",
            name="ck_roster_approval_status",
        ),
    )
    op.create_index(
        "ix_roster_approvals_reviewer_status",
        "roster_approvals",
        ["reviewer_employee_id", "status"],
        unique=False,
    )
    op.create_index(
        "ix_roster_approvals_version_status",
        "roster_approvals",
        ["roster_version_id", "status"],
        unique=False,
    )

    op.create_table(
        "in_app_notifications",
        sa.Column("recipient_employee_id", sa.Uuid(), nullable=False),
        sa.Column("notification_type", sa.String(length=40), nullable=False),
        sa.Column("title", sa.String(length=120), nullable=False),
        sa.Column("message", sa.String(length=500), nullable=False),
        sa.Column("data", sa.JSON(), nullable=False),
        sa.Column("deduplication_key", sa.String(length=180), nullable=True),
        sa.Column("read_at", sa.DateTime(timezone=True), nullable=True),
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
            ["recipient_employee_id"], ["employees.id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "recipient_employee_id",
            "deduplication_key",
            name="uq_notification_recipient_deduplication",
        ),
    )
    op.create_index(
        "ix_notifications_recipient_read_created",
        "in_app_notifications",
        ["recipient_employee_id", "read_at", "created_at"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(
        "ix_notifications_recipient_read_created",
        table_name="in_app_notifications",
    )
    op.drop_table("in_app_notifications")
    op.drop_index(
        "ix_roster_approvals_version_status",
        table_name="roster_approvals",
    )
    op.drop_index(
        "ix_roster_approvals_reviewer_status",
        table_name="roster_approvals",
    )
    op.drop_table("roster_approvals")
