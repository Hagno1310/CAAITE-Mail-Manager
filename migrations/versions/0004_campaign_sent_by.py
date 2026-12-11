"""Người bấm gửi (SPEC §2: ghi sent_by) — #16

Revision ID: 0004
Revises: 0003
"""
from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("ALTER TABLE campaigns ADD COLUMN sent_by text")


def downgrade():
    op.execute("ALTER TABLE campaigns DROP COLUMN sent_by")
