"""Mẫu mail bố cục chuẩn (#24): nội dung các ô nhân viên điền; NULL = mẫu HTML tự viết

Revision ID: 0003
Revises: 0002
"""
from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("ALTER TABLE templates ADD COLUMN layout jsonb")


def downgrade():
    op.execute("ALTER TABLE templates DROP COLUMN layout")
