"""Người dùng được quản trị viên cấp quyền qua trang Tài khoản

Revision ID: 0005
Revises: 0004
"""
from alembic import op

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""CREATE TABLE users (
        email text PRIMARY KEY,
        note text,
        added_by text,
        created_at timestamptz DEFAULT now()
    )""")


def downgrade():
    op.execute("DROP TABLE users")
