import pytest

from app.config import ConfigError, load_settings
from tests.support import BASE_ENV as BASE



def test_missing_required_vars_are_all_named():
    with pytest.raises(ConfigError) as e:
        load_settings({"APP_ENV": "dev"})
    msg = str(e.value)
    for name in ["APP_BASE_URL", "SECRET_KEY", "DATABASE_URL", "DEV_MAIL_REDIRECT",
                 "GOOGLE_CLIENT_ID", "GOOGLE_CLIENT_SECRET", "ALLOWED_EMAILS"]:
        assert name in msg


def test_blank_value_counts_as_missing():
    with pytest.raises(ConfigError, match="SECRET_KEY"):
        load_settings({**BASE, "SECRET_KEY": "  "})


def test_dev_mail_redirect_only_required_in_dev():
    env = {**BASE, "APP_ENV": "prod", "APP_BASE_URL": "https://mail.ptitai.org"}
    del env["DEV_MAIL_REDIRECT"]
    assert load_settings(env).app_env == "prod"


def test_invalid_app_env_rejected():
    with pytest.raises(ConfigError, match="APP_ENV"):
        load_settings({**BASE, "APP_ENV": "production"})


def test_defaults_from_spec():
    s = load_settings(BASE)
    assert s.smtp_port == 587
    assert s.send_rate_per_sec == 10
    assert s.dev_max_per_campaign == 5
    assert s.recipient_retention_days == 180
    assert s.ses_configuration_set == "mailtools"


def test_non_integer_number_rejected():
    with pytest.raises(ConfigError, match="SEND_RATE_PER_SEC"):
        load_settings({**BASE, "SEND_RATE_PER_SEC": "mười"})


def test_allowed_emails_parsed_lowercase_and_trimmed():
    s = load_settings({**BASE, "ALLOWED_EMAILS": " A@Gmail.com, b@ptitai.org ,,"})
    assert s.allowed_emails == frozenset({"a@gmail.com", "b@ptitai.org"})


def test_allowed_emails_of_only_commas_counts_as_missing():
    with pytest.raises(ConfigError, match="ALLOWED_EMAILS"):
        load_settings({**BASE, "ALLOWED_EMAILS": " , ,"})


def test_prod_requires_a_real_reply_to_address():
    """Người nhận cần một địa chỉ thật để trả lời / xin nhận lại mail — không phải noreply."""
    import pytest

    from app.config import ConfigError, load_settings
    from tests.support import BASE_ENV

    with pytest.raises(ConfigError, match="MAIL_REPLY_TO"):
        load_settings({**BASE_ENV, "APP_ENV": "prod", "MAIL_REPLY_TO": ""})
    assert load_settings({**BASE_ENV, "APP_ENV": "dev", "MAIL_REPLY_TO": ""}).mail_reply_to == ""


PROD = {**BASE, "APP_ENV": "prod", "APP_BASE_URL": "https://mail.ptitai.org", "MAIL_REPLY_TO": "tuyensinh@ptitai.org"}


def test_prod_config_accepted():
    assert load_settings(PROD).app_env == "prod"


def test_prod_requires_https_base_url():
    """Cookie đăng nhập ở prod chỉ gửi qua HTTPS: base URL http:// làm đăng nhập hỏng không báo lỗi."""
    with pytest.raises(ConfigError, match="https://"):
        load_settings({**PROD, "APP_BASE_URL": "http://mail.ptitai.org"})


@pytest.mark.parametrize("key", ['<chạy: python -c "import secrets;print(secrets.token_urlsafe(48))">', "changeme"])
def test_prod_rejects_placeholder_or_short_secret_key(key):
    with pytest.raises(ConfigError, match="SECRET_KEY"):
        load_settings({**PROD, "SECRET_KEY": key})
