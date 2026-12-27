"""add_payment_fields_to_lessons_and_students

Revision ID: 1a2b3c4d5e6f
Revises: f9a0b1c2d3e4
Create Date: 2026-12-27 00:00:00.000000
"""
from alembic import op
import sqlalchemy as sa

revision = '1a2b3c4d5e6f'
down_revision = 'f9a0b1c2d3e4'
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("lessons") as batch_op:
        batch_op.add_column(
            sa.Column("payment_status", sa.String(), nullable=False, server_default="unpaid")
        )
        batch_op.add_column(
            sa.Column("payment_method", sa.String(), nullable=True)
        )
    with op.batch_alter_table("students") as batch_op:
        batch_op.add_column(
            sa.Column("default_payment_method", sa.String(), nullable=True)
        )


def downgrade() -> None:
    with op.batch_alter_table("students") as batch_op:
        batch_op.drop_column("default_payment_method")
    with op.batch_alter_table("lessons") as batch_op:
        batch_op.drop_column("payment_method")
        batch_op.drop_column("payment_status")
