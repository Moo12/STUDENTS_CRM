"""add tymeslot integration fields

Revision ID: 3ae1f2a3b4c5
Revises: 29d0e1f2a3b4
Create Date: 2026-12-07 00:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = '3ae1f2a3b4c5'
down_revision: Union[str, None] = '29d0e1f2a3b4'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table("lessons") as batch_op:
        batch_op.add_column(sa.Column("tymeslot_booking_id", sa.String(), nullable=True))
        batch_op.add_column(sa.Column("zoom_link", sa.String(), nullable=True))
        batch_op.add_column(sa.Column("reminder_sent_at", sa.DateTime(timezone=True), nullable=True))

    op.create_unique_index(
        "ix_lessons_tymeslot_booking_id", "lessons", ["tymeslot_booking_id"]
    )

    op.create_table(
        "notification_settings",
        sa.Column("id", sa.String(), nullable=False),
        sa.Column("reminder_minutes_before", sa.Integer(), nullable=False, server_default="30"),
        sa.Column("booking_confirmation_template", sa.String(), nullable=True),
        sa.Column("reminder_template", sa.String(), nullable=True),
        sa.Column("post_trial_template", sa.String(), nullable=True),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id"),
    )


def downgrade() -> None:
    op.drop_table("notification_settings")
    op.drop_index("ix_lessons_tymeslot_booking_id", table_name="lessons")
    with op.batch_alter_table("lessons") as batch_op:
        batch_op.drop_column("reminder_sent_at")
        batch_op.drop_column("zoom_link")
        batch_op.drop_column("tymeslot_booking_id")
