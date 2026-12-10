"""Bảng ban đầu theo SPEC mục 8

Revision ID: 0001
Revises:
"""
from alembic import op

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
    CREATE TABLE templates (
      id            serial PRIMARY KEY,
      name          text NOT NULL,
      subject       text NOT NULL,
      html          text NOT NULL,
      last_mapping  jsonb,
      archived_at   timestamptz,
      created_by    text,
      created_at    timestamptz NOT NULL DEFAULT now(),
      updated_at    timestamptz NOT NULL DEFAULT now()
    );

    CREATE TABLE campaigns (
      id               serial PRIMARY KEY,
      name             text NOT NULL,
      template_id      int REFERENCES templates,
      course_id        int,
      course_snapshot  jsonb,
      mapping          jsonb,
      wizard_step      int NOT NULL DEFAULT 1,
      subject_snapshot text,
      html_snapshot    text,
      mapping_snapshot jsonb,
      tested_at        timestamptz,
      tested_by        text,
      test_hash        text,
      reply_to         text,
      status           text NOT NULL DEFAULT 'draft'
        CHECK (status IN ('draft','scheduled','sending','paused','done','cancelled')),
      status_note      text,
      scheduled_at     timestamptz,
      started_at       timestamptz,
      finished_at      timestamptz,
      total            int NOT NULL DEFAULT 0,
      sent             int NOT NULL DEFAULT 0,
      failed           int NOT NULL DEFAULT 0,
      env              text NOT NULL CHECK (env IN ('dev','prod')),
      created_by       text,
      created_at       timestamptz NOT NULL DEFAULT now()
    );
    -- mỗi lúc chỉ một đợt gửi đang gửi (ADR 0002)
    CREATE UNIQUE INDEX one_sending_campaign ON campaigns ((true)) WHERE status = 'sending';

    CREATE TABLE campaign_recipients (
      id              bigserial PRIMARY KEY,
      campaign_id     int NOT NULL REFERENCES campaigns ON DELETE CASCADE,
      email           text NOT NULL,
      row_number      int,
      data            jsonb NOT NULL,
      status          text NOT NULL DEFAULT 'pending'
        CHECK (status IN ('pending','sending','sent','failed','skipped','cancelled','bounced','complained')),
      attempts        int NOT NULL DEFAULT 0,
      next_attempt_at timestamptz,
      last_error      text,
      sent_at         timestamptz,
      smtp_message_id text,
      UNIQUE (campaign_id, email)
    );
    CREATE INDEX campaign_recipients_queue ON campaign_recipients (campaign_id, status);

    CREATE TABLE suppressions (
      email      text PRIMARY KEY CHECK (email = lower(email)),
      reason     text NOT NULL CHECK (reason IN ('unsubscribe','bounce','complaint','manual')),
      detail     text,
      created_at timestamptz NOT NULL DEFAULT now()
    );
    """)


def downgrade():
    op.execute("DROP TABLE campaign_recipients, campaigns, templates, suppressions")
