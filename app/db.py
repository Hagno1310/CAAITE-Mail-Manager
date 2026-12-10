"""Bảng dùng trong code (SQLAlchemy Core). Schema thật do Alembic quản lý (migrations/)."""

from sqlalchemy import JSON, Column, DateTime, Integer, MetaData, Table, Text, func

metadata = MetaData()

templates = Table(
    "templates", metadata,
    Column("id", Integer, primary_key=True),
    Column("name", Text, nullable=False),
    Column("subject", Text, nullable=False),
    Column("html", Text, nullable=False),
    Column("last_mapping", JSON),
    Column("archived_at", DateTime(timezone=True)),
    Column("created_by", Text),
    Column("created_at", DateTime(timezone=True), server_default=func.now()),
    Column("updated_at", DateTime(timezone=True), server_default=func.now()),
)
