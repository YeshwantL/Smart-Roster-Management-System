"""record the authenticated leave request creator

Revision ID: d8e537a12bf4
Revises: a6c12e30f74b
Create Date: 2026-12-17 13:02:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "d8e537a12bf4"
down_revision: Union[str, Sequence[str], None] = "a6c12e30f74b"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table("leaves") as batch_op:
        batch_op.add_column(sa.Column("created_by_employee_id", sa.Uuid(), nullable=True))
        batch_op.create_foreign_key(
            "fk_leaves_created_by_employee_id_employees",
            "employees",
            ["created_by_employee_id"],
            ["id"],
            ondelete="SET NULL",
        )
        batch_op.create_index(
            "ix_leaves_created_by_employee_id",
            ["created_by_employee_id"],
            unique=False,
        )


def downgrade() -> None:
    with op.batch_alter_table("leaves") as batch_op:
        batch_op.drop_index("ix_leaves_created_by_employee_id")
        batch_op.drop_constraint(
            "fk_leaves_created_by_employee_id_employees",
            type_="foreignkey",
        )
        batch_op.drop_column("created_by_employee_id")
