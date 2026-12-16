"""add pending_approval lesson status

Revision ID: 5cg3h4i5j6k7
Revises: 4bf2a3b4c5d6
Create Date: 2026-12-16 00:00:00.000000
"""
from alembic import op

revision = '5cg3h4i5j6k7'
down_revision = '4bf2a3b4c5d6'
branch_labels = None
depends_on = None


def upgrade() -> None:
    # LessonStatus is stored as VARCHAR — no schema change needed,
    # the new enum value is just allowed by the application layer.
    pass


def downgrade() -> None:
    # Set any pending_approval lessons back to scheduled on rollback
    op.execute(
        "UPDATE lessons SET status = 'scheduled' WHERE status = 'pending_approval'"
    )
