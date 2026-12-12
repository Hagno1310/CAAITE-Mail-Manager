from alembic.config import Config

# Prod bắt buộc https:// (cookie đăng nhập https_only).
PROD_ENV = {"APP_ENV": "prod", "APP_BASE_URL": "https://mail.example.org"}

BASE_ENV = {
    "APP_ENV": "dev",
    "APP_BASE_URL": "http://localhost:8000",
    "SECRET_KEY": "x" * 48,
    "DATABASE_URL": "postgresql+psycopg://u:p@db/mailtools",
    "DEV_MAIL_REDIRECT": "dev@example.com",
    "GOOGLE_CLIENT_ID": "test-client-id",
    "GOOGLE_CLIENT_SECRET": "test-client-secret",
    "ALLOWED_EMAILS": "staff@ptitai.org",
    "SMTP_HOST": "smtp.example.com",
    "SMTP_USER": "smtp-user",
    "SMTP_PASS": "smtp-pass",
    "MAIL_FROM": "MailTools <noreply@example.com>",
    "MAIL_REPLY_TO": "tuyensinh@example.com",
}


def alembic_config(url: str) -> Config:
    cfg = Config("alembic.ini")
    cfg.set_main_option("sqlalchemy.url", url.replace("%", "%%"))
    return cfg
