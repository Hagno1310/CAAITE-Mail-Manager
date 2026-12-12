"""Bỏ qua dòng thiếu dữ liệu (#27): người dùng chủ động bấm ở bước 5

Revision ID: 0006
Revises: 0005
"""
from alembic import op

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("ALTER TABLE campaigns ADD COLUMN skip_missing boolean NOT NULL DEFAULT false")


def downgrade():
    op.execute("ALTER TABLE campaigns DROP COLUMN skip_missing")
