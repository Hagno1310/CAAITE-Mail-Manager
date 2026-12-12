"""#21: lệnh `python -m app.preflight` đối chiếu checklist SPEC mục 10 trên server."""

from app import preflight
from app.config import ConfigError
from tests.test_mailer import settings as make_settings


def test_spf_passes_when_domain_or_mail_from_subdomain_includes_amazonses():
    txt = {"ptitai.org": ["v=spf1 include:_spf.google.com ~all"], "bounce.ptitai.org": ["v=spf1 include:amazonses.com ~all"]}
    check = preflight.spf_check("ptitai.org", txt.get)
    assert check.ok is True and "bounce.ptitai.org" in check.detail
    check = preflight.spf_check("ptitai.org", {"ptitai.org": ["v=spf1 include:_spf.google.com ~all"]}.get)
    assert check.ok is False and "include:amazonses.com" in check.detail


def test_dmarc_needs_a_v_dmarc1_record_at_underscore_dmarc():
    assert preflight.dmarc_check("ptitai.org", {"_dmarc.ptitai.org": ["v=DMARC1; p=none; rua=mailto:a@ptitai.org"]}.get).ok is True
    missing = preflight.dmarc_check("ptitai.org", {}.get)
    assert missing.ok is False and "_dmarc.ptitai.org" in missing.detail


def test_smtp_host_must_be_an_ses_endpoint_and_names_its_region():
    assert preflight.smtp_region_check("email-smtp.ap-southeast-1.amazonaws.com").ok is None  # region phải đối chiếu tay
    assert "ap-southeast-1" in preflight.smtp_region_check("email-smtp.ap-southeast-1.amazonaws.com").detail
    assert preflight.smtp_region_check("smtp.gmail.com").ok is False


GOOD_DNS = {"ptitai.org": ["v=spf1 include:amazonses.com ~all"], "_dmarc.ptitai.org": ["v=DMARC1; p=none; rua=mailto:d@ptitai.org"]}.get


def checks_by_name(**io):
    s = make_settings("prod", MAIL_FROM="Trung tâm AI <no-reply@ptitai.org>", SMTP_HOST="email-smtp.ap-southeast-1.amazonaws.com")
    io = {"txt": GOOD_DNS, "smtp_login": lambda s: None, "moodle_ping": lambda s: 12, "db_ping": lambda s: None,
          "prod_config": lambda: None, "https_ping": lambda s: None, **io}
    return {c.name: c for c in preflight.run(s, **io)}


def test_run_covers_the_section_10_checks_it_can_automate_and_passes_when_all_good():
    checks = checks_by_name()
    assert {"Cấu hình", "Cấu hình prod", "HTTPS", "Database", "SMTP", "SES region", "SPF", "DMARC", "Moodle", "Gửi thử"} <= checks.keys()
    assert not [c for c in checks.values() if c.ok is False]
    assert "12 khoá học" in checks["Moodle"].detail and "@stu.ptit.edu.vn" in checks["Gửi thử"].detail


def test_run_turns_io_failures_into_failed_checks_instead_of_crashing():
    def refuse(s):
        raise OSError("No route to host")
    checks = checks_by_name(smtp_login=refuse, moodle_ping=refuse, txt=lambda name: None)
    assert checks["SMTP"].ok is False and "No route to host" in checks["SMTP"].detail
    assert checks["Moodle"].ok is False and checks["SPF"].ok is False and checks["DMARC"].ok is False
    assert checks["Database"].ok is True


def test_dmarc_typed_with_html_quotes_is_called_out():
    check = preflight.dmarc_check("ptitai.org", {"_dmarc.ptitai.org": ["&quot;v=DMARC1; p=none;&quot;"]}.get)
    assert check.ok is False and "&quot;" in check.detail and "v=DMARC1; p=none;" in check.detail


def test_ses_mail_manager_smtp_endpoint_is_accepted():
    assert preflight.smtp_region_check("6wzm.jd2m.mail-manager-smtp.amazonaws.com").ok is None


def test_a_config_the_app_would_refuse_in_prod_is_a_failed_check():
    def refuse():
        raise ConfigError("Thiếu biến: MAIL_REPLY_TO")
    check = checks_by_name(prod_config=refuse)["Cấu hình prod"]
    assert check.ok is False and "MAIL_REPLY_TO" in check.detail


def test_dmarc_without_a_report_address_is_not_enough():
    check = preflight.dmarc_check("ptitai.org", {"_dmarc.ptitai.org": ["v=DMARC1; p=none"]}.get)
    assert check.ok is False and "rua=" in check.detail
