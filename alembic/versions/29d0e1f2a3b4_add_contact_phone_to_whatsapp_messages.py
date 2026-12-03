"""add_contact_phone_to_whatsapp_messages

Revision ID: 29d0e1f2a3b4
Revises: 18c9d0e1f2a3
Create Date: 2026-12-03 00:00:00.000000
"""
from alembic import op
import sqlalchemy as sa

revision = '29d0e1f2a3b4'
down_revision = '18c9d0e1f2a3'
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("whatsapp_messages") as batch_op:
        batch_op.add_column(sa.Column("contact_phone", sa.String(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("whatsapp_messages") as batch_op:
        batch_op.drop_column("contact_phone")
