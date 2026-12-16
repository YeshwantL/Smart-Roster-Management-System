"""add roster alternative metadata

Revision ID: cda79261c635
Revises: 4ceda0baf346
Create Date: 2026-12-16 11:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "cda79261c635"
down_revision: Union[str, Sequence[str], None] = "4ceda0baf346"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "roster_versions",
        sa.Column("generation_group_id", sa.Uuid(), nullable=True),
    )
    op.add_column(
        "roster_versions",
        sa.Column("fairness_score", sa.Float(), nullable=True),
    )
    op.add_column(
        "roster_versions",
        sa.Column("fairness_summary", sa.JSON(), nullable=True),
    )
    op.create_index(
        op.f("ix_roster_versions_generation_group_id"),
        "roster_versions",
        ["generation_group_id"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(
        op.f("ix_roster_versions_generation_group_id"),
        table_name="roster_versions",
    )
    op.drop_column("roster_versions", "fairness_summary")
    op.drop_column("roster_versions", "fairness_score")
    op.drop_column("roster_versions", "generation_group_id")
