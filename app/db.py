"""Bảng dùng trong code (SQLAlchemy Core). Schema thật do Alembic quản lý (migrations/)."""

from sqlalchemy import Boolean, JSON, Column, DateTime, Integer, MetaData, Table, Text, func

metadata = MetaData()

templates = Table(
    "templates", metadata,
    Column("id", Integer, primary_key=True),
    Column("name", Text, nullable=False),
    Column("subject", Text, nullable=False),
    Column("html", Text, nullable=False),
    Column("last_mapping", JSON),
    Column("layout", JSON),  # mẫu bố cục chuẩn: các ô đã điền; NULL = HTML tự viết
    Column("archived_at", DateTime(timezone=True)),
    Column("created_by", Text),
    Column("created_at", DateTime(timezone=True), server_default=func.now()),
    Column("updated_at", DateTime(timezone=True), server_default=func.now()),
)

campaigns = Table(
    "campaigns", metadata,
    Column("id", Integer, primary_key=True),
    Column("name", Text, nullable=False),
    Column("template_id", Integer),
    Column("course_id", Integer),
    Column("course_snapshot", JSON),
    Column("mapping", JSON),
    Column("wizard_step", Integer, nullable=False, server_default="1"),
    Column("subject_snapshot", Text),
    Column("html_snapshot", Text),
    Column("mapping_snapshot", JSON),
    Column("tested_at", DateTime(timezone=True)),
    Column("tested_by", Text),
    Column("test_hash", Text),
    Column("skip_missing", Boolean, nullable=False, server_default="false"),  # #27: bỏ qua dòng thiếu dữ liệu
    Column("reply_to", Text),
    Column("status", Text, nullable=False, server_default="draft"),
    Column("status_note", Text),
    Column("scheduled_at", DateTime(timezone=True)),
    Column("started_at", DateTime(timezone=True)),
    Column("finished_at", DateTime(timezone=True)),
    Column("total", Integer, nullable=False, server_default="0"),
    Column("sent", Integer, nullable=False, server_default="0"),
    Column("failed", Integer, nullable=False, server_default="0"),
    Column("env", Text, nullable=False),
    Column("created_by", Text),
    Column("created_at", DateTime(timezone=True), server_default=func.now()),
    Column("sent_by", Text),
    Column("upload_name", Text),
    Column("upload_sheet", Text),
    Column("upload_columns", JSON),
)

campaign_rows = Table(
    "campaign_rows", metadata,
    Column("campaign_id", Integer, primary_key=True),
    Column("row_number", Integer, primary_key=True),
    Column("data", JSON, nullable=False),
)

campaign_recipients = Table(
    "campaign_recipients", metadata,
    Column("id", Integer, primary_key=True),
    Column("campaign_id", Integer, nullable=False),
    Column("email", Text, nullable=False),
    Column("row_number", Integer),
    Column("data", JSON, nullable=False),
    Column("status", Text, nullable=False, server_default="pending"),
    Column("attempts", Integer, nullable=False, server_default="0"),
    Column("next_attempt_at", DateTime(timezone=True)),
    Column("last_error", Text),
    Column("sent_at", DateTime(timezone=True)),
    Column("smtp_message_id", Text),
)

suppressions = Table(
    "suppressions", metadata,
    Column("email", Text, primary_key=True),
    Column("reason", Text, nullable=False),
    Column("detail", Text),
    Column("created_at", DateTime(timezone=True), server_default=func.now()),
)

# Người được quản trị viên cấp quyền dùng MailTools. Quản trị viên (ALLOWED_EMAILS) không nằm ở đây.
users = Table(
    "users", metadata,
    Column("email", Text, primary_key=True),
    Column("note", Text),
    Column("added_by", Text),
    Column("created_at", DateTime(timezone=True), server_default=func.now()),
)
