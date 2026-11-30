"""add recurring schedules

Revision ID: f6a7b8c9d0e1
Revises: e5f6a7b8c9d0
Create Date: 2026-11-30 00:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'f6a7b8c9d0e1'
down_revision: Union[str, None] = 'e5f6a7b8c9d0'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "recurring_schedules",
        sa.Column("id", sa.String(), nullable=False),
        sa.Column("student_id", sa.String(), nullable=False),
        sa.Column("weekday", sa.Integer(), nullable=False),
        sa.Column("lesson_time", sa.String(), nullable=False),
        sa.Column("duration_minutes", sa.Integer(), nullable=False, server_default="60"),
        sa.Column("lesson_rate", sa.Numeric(10, 2), nullable=True),
        sa.Column("starts_on", sa.DateTime(), nullable=False),
        sa.Column("ends_on", sa.DateTime(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.ForeignKeyConstraint(["student_id"], ["students.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_recurring_schedules_student_id", "recurring_schedules", ["student_id"])

    with op.batch_alter_table("lessons") as batch_op:
        batch_op.add_column(sa.Column("schedule_id", sa.String(), nullable=True))
        batch_op.create_foreign_key(
            "fk_lessons_schedule_id",
            "recurring_schedules",
            ["schedule_id"],
            ["id"],
            ondelete="SET NULL",
        )


def downgrade() -> None:
    with op.batch_alter_table("lessons") as batch_op:
        batch_op.drop_constraint("fk_lessons_schedule_id", type_="foreignkey")
        batch_op.drop_column("schedule_id")
    op.drop_index("ix_recurring_schedules_student_id", table_name="recurring_schedules")
    op.drop_table("recurring_schedules")
