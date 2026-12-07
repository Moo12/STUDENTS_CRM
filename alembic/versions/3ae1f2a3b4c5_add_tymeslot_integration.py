"""add tymeslot integration fields

Revision ID: 3ae1f2a3b4c5
Revises: 29d0e1f2a3b4
Create Date: 2026-12-07 00:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect, text


revision: str = '3ae1f2a3b4c5'
down_revision: Union[str, None] = '29d0e1f2a3b4'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _existing_columns(table: str) -> set:
    conn = op.get_bind()
    rows = conn.execute(text(f"PRAGMA table_info({table})")).fetchall()
    return {row[1] for row in rows}


def _table_exists(table: str) -> bool:
    conn = op.get_bind()
    result = conn.execute(
        text("SELECT name FROM sqlite_master WHERE type='table' AND name=:t"),
        {"t": table},
    ).fetchone()
    return result is not None


def upgrade() -> None:
    existing = _existing_columns("lessons")

    cols_to_add = []
    if "tymeslot_booking_id" not in existing:
        cols_to_add.append(sa.Column("tymeslot_booking_id", sa.String(), nullable=True))
    if "zoom_link" not in existing:
        cols_to_add.append(sa.Column("zoom_link", sa.String(), nullable=True))
    if "reminder_sent_at" not in existing:
        cols_to_add.append(sa.Column("reminder_sent_at", sa.DateTime(timezone=True), nullable=True))

    if cols_to_add:
        with op.batch_alter_table("lessons") as batch_op:
            for col in cols_to_add:
                batch_op.add_column(col)

    # Create unique index only if it doesn't exist
    conn = op.get_bind()
    indexes = conn.execute(text("PRAGMA index_list(lessons)")).fetchall()
    index_names = {row[1] for row in indexes}
    if "ix_lessons_tymeslot_booking_id" not in index_names:
        op.create_index(
            "ix_lessons_tymeslot_booking_id", "lessons", ["tymeslot_booking_id"], unique=True
        )

    if not _table_exists("notification_settings"):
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
    if _table_exists("notification_settings"):
        op.drop_table("notification_settings")
    conn = op.get_bind()
    indexes = conn.execute(text("PRAGMA index_list(lessons)")).fetchall()
    if "ix_lessons_tymeslot_booking_id" in {r[1] for r in indexes}:
        op.drop_index("ix_lessons_tymeslot_booking_id", table_name="lessons")
    with op.batch_alter_table("lessons") as batch_op:
        existing = _existing_columns("lessons")
        if "reminder_sent_at" in existing:
            batch_op.drop_column("reminder_sent_at")
        if "zoom_link" in existing:
            batch_op.drop_column("zoom_link")
        if "tymeslot_booking_id" in existing:
            batch_op.drop_column("tymeslot_booking_id")
