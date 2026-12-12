"""Cấu hình từ biến môi trường (SPEC mục 3)."""

import os
from dataclasses import dataclass
from typing import Mapping


class ConfigError(Exception):
    pass


# MOODLE_* không bắt buộc: thiếu thì chức năng Moodle báo 503, app vẫn chạy.
REQUIRED = [
    "APP_ENV", "APP_BASE_URL", "SECRET_KEY", "DATABASE_URL",
    "GOOGLE_CLIENT_ID", "GOOGLE_CLIENT_SECRET", "ALLOWED_EMAILS",
    "SMTP_HOST", "SMTP_USER", "SMTP_PASS", "MAIL_FROM",
]


@dataclass(frozen=True)
class Settings:
    app_env: str
    app_base_url: str
    secret_key: str
    database_url: str
    google_client_id: str
    google_client_secret: str
    allowed_emails: frozenset[str]
    smtp_host: str
    smtp_port: int
    smtp_user: str
    smtp_pass: str
    mail_from: str
    mail_reply_to: str
    ses_configuration_set: str
    send_rate_per_sec: int
    moodle_url: str
    moodle_token: str
    dev_mail_redirect: str
    dev_max_per_campaign: int
    recipient_retention_days: int
    data_dir: str

    @property
    def is_dev(self) -> bool:
        return self.app_env == "dev"


def load_settings(env: Mapping[str, str] | None = None) -> Settings:
    env = os.environ if env is None else env

    def get_str(k: str, d: str = "") -> str:
        return (env.get(k) or d).strip()

    required = REQUIRED + (["DEV_MAIL_REDIRECT"] if get_str("APP_ENV") == "dev" else [])
    missing = [k for k in required if not get_str(k)]
    allowed_emails = frozenset(e.strip().lower() for e in get_str("ALLOWED_EMAILS").split(",") if e.strip())
    if "ALLOWED_EMAILS" not in missing and not allowed_emails:
        missing.append("ALLOWED_EMAILS")
    if missing:
        raise ConfigError(f"Thiếu biến môi trường bắt buộc: {', '.join(missing)}. Xem .env.example và docs/SETUP.md")
    if get_str("APP_ENV") == "prod" and not get_str("MAIL_REPLY_TO"):
        # Địa chỉ thật để người nhận trả lời / xin nhận lại mail (List-Unsubscribe mailto, trang huỷ nhận mail).
        raise ConfigError("Thiếu biến môi trường bắt buộc ở prod: MAIL_REPLY_TO. Xem docs/SETUP.md mục 3")
    if get_str("APP_ENV") == "prod" and not get_str("APP_BASE_URL").startswith("https://"):
        # Cookie đăng nhập ở prod là https_only: base URL http:// làm đăng nhập hỏng mà không báo lỗi.
        raise ConfigError("Ở prod APP_BASE_URL phải bắt đầu bằng https://. Xem docs/DEPLOY.md")
    key = get_str("SECRET_KEY")
    if get_str("APP_ENV") == "prod" and (len(key) < 32 or key.startswith("<")):
        raise ConfigError("Ở prod SECRET_KEY phải là chuỗi ngẫu nhiên ≥ 32 ký tự (chưa thay giá trị mẫu?). Xem .env.example")
    if get_str("APP_ENV") not in ("dev", "prod"):
        raise ConfigError(f"APP_ENV phải là 'dev' hoặc 'prod', đang là {get_str('APP_ENV')!r}")

    def get_int(k: str, d: int) -> int:
        try:
            return int(get_str(k, str(d)))
        except ValueError:
            raise ConfigError(f"{k} phải là số nguyên, đang là {get_str(k)!r}") from None

    return Settings(
        app_env=get_str("APP_ENV"),
        app_base_url=get_str("APP_BASE_URL").rstrip("/"),
        secret_key=get_str("SECRET_KEY"),
        database_url=get_str("DATABASE_URL"),
        google_client_id=get_str("GOOGLE_CLIENT_ID"),
        google_client_secret=get_str("GOOGLE_CLIENT_SECRET"),
        allowed_emails=allowed_emails,
        smtp_host=get_str("SMTP_HOST"),
        smtp_port=get_int("SMTP_PORT", 587),
        smtp_user=get_str("SMTP_USER"),
        smtp_pass=get_str("SMTP_PASS"),
        mail_from=get_str("MAIL_FROM"),
        mail_reply_to=get_str("MAIL_REPLY_TO"),
        ses_configuration_set=get_str("SES_CONFIGURATION_SET", "mailtools"),
        send_rate_per_sec=get_int("SEND_RATE_PER_SEC", 10),
        moodle_url=get_str("MOODLE_URL").rstrip("/"),
        moodle_token=get_str("MOODLE_TOKEN"),
        dev_mail_redirect=get_str("DEV_MAIL_REDIRECT"),
        dev_max_per_campaign=get_int("DEV_MAX_PER_CAMPAIGN", 5),
        recipient_retention_days=get_int("RECIPIENT_RETENTION_DAYS", 180),
        data_dir=get_str("DATA_DIR", "data"),
    )
