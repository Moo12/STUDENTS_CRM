"""add_channel_to_students

Revision ID: a1b2c3d4e5f6
Revises: 9d2e0478fcd9
Create Date: 2026-11-27 00:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'a1b2c3d4e5f6'
down_revision: Union[str, None] = '9d2e0478fcd9'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table("students") as batch_op:
        batch_op.add_column(
            sa.Column(
                "channel",
                sa.Enum("direct", "whatsapp", "facebook_ad", name="lead_channel"),
                nullable=True,
            )
        )


def downgrade() -> None:
    with op.batch_alter_table("students") as batch_op:
        batch_op.drop_column("channel")
