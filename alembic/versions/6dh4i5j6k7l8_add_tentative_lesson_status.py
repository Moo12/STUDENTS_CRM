"""add tentative lesson status

Revision ID: 6dh4i5j6k7l8
Revises: f9a0b1c2d3e4
Create Date: 2026-12-25 00:00:00.000000
"""
from alembic import op

revision = '6dh4i5j6k7l8'
down_revision = 'f9a0b1c2d3e4'
branch_labels = None
depends_on = None


def upgrade() -> None:
    # LessonStatus is stored as VARCHAR — no schema change needed,
    # the new enum value is accepted by the application layer.
    pass


def downgrade() -> None:
    op.execute(
        "UPDATE lessons SET status = 'scheduled' WHERE status = 'tentative'"
    )
