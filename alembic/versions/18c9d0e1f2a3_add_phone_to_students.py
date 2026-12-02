"""add_phone_to_students

Revision ID: 18c9d0e1f2a3
Revises: 07b8c9d0e1f2
Create Date: 2026-12-02 00:00:00.000000
"""
from alembic import op
import sqlalchemy as sa

revision = '18c9d0e1f2a3'
down_revision = '07b8c9d0e1f2'
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("students") as batch_op:
        batch_op.add_column(
            sa.Column("phone_e164", sa.String(), nullable=True)
        )


def downgrade() -> None:
    with op.batch_alter_table("students") as batch_op:
        batch_op.drop_column("phone_e164")
