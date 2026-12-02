"""add notify_whatsapp to lessons

Revision ID: 07b8c9d0e1f2
Revises: f6a7b8c9d0e1
Create Date: 2026-12-02 00:00:00.000000

"""
from alembic import op
import sqlalchemy as sa

revision = '07b8c9d0e1f2'
down_revision = 'c9d0e1f2a3b4'
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table("lessons") as batch_op:
        batch_op.add_column(
            sa.Column("notify_whatsapp", sa.Boolean(), nullable=False, server_default="1")
        )


def downgrade():
    with op.batch_alter_table("lessons") as batch_op:
        batch_op.drop_column("notify_whatsapp")
