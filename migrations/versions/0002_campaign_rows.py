"""Dòng người nhận đọc từ file (bước 3), trước khi map email (bước 4)

Revision ID: 0002
Revises: 0001
"""
from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
    ALTER TABLE campaigns
      ADD COLUMN upload_name    text,
      ADD COLUMN upload_sheet   text,
      ADD COLUMN upload_columns jsonb;

    -- Giữ nguyên từng dòng của file (đã bỏ dòng trống). campaign_recipients chỉ tạo sau bước kiểm tra (#10).
    CREATE TABLE campaign_rows (
      campaign_id int NOT NULL REFERENCES campaigns ON DELETE CASCADE,
      row_number  int NOT NULL,
      data        jsonb NOT NULL,
      PRIMARY KEY (campaign_id, row_number)
    );
    """)


def downgrade():
    op.execute("""
    DROP TABLE campaign_rows;
    ALTER TABLE campaigns DROP COLUMN upload_name, DROP COLUMN upload_sheet, DROP COLUMN upload_columns;
    """)
