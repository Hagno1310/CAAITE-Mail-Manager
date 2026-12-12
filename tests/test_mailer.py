"""Gửi mail qua SMTP (SPEC mục 6): cấu trúc mail, header, chuyển hướng ở chế độ dev."""

import smtplib
from typing import ClassVar

import pytest

from app import mailer
from app.config import load_settings
from app.render import RenderedMail
from tests.support import BASE_ENV

MAIL = RenderedMail("Khoá AI cơ bản", "<p>Chào An</p>", "Chào An")
UNSUB = "http://localhost:8000/unsubscribe/tok"


def settings(env="dev", **extra):
    from tests.support import PROD_ENV

    return load_settings({**BASE_ENV, "APP_ENV": env, **(PROD_ENV if env == "prod" else {}), **extra})


class FakeSMTP:
    """Thay smtplib.SMTP: ghi lại mail, hoặc ném lỗi đặt sẵn."""

    sent: ClassVar[list] = []
    error: ClassVar[Exception | None] = None

    def __init__(self, host, port, timeout):
        self.host = host

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def starttls(self, context=None):
        assert context is not None and context.verify_mode.name == "CERT_REQUIRED"  # không bỏ qua chứng chỉ

    def login(self, user, password):
        pass

    def close(self):
        pass

    def quit(self):
        pass

    def send_message(self, msg):
        if FakeSMTP.error:
            raise FakeSMTP.error
        FakeSMTP.sent.append(msg)


@pytest.fixture(autouse=True)
def reset_fake():
    FakeSMTP.sent, FakeSMTP.error = [], None


def test_prod_mail_has_structure_and_headers_from_spec():
    msg = mailer.build_message(MAIL, to="an@stu.ptit.edu.vn", campaign_id=12, reply_to="tuyensinh@ptitai.org",
                               unsubscribe_url=UNSUB, settings=settings("prod"))
    assert msg["To"] == "an@stu.ptit.edu.vn"
    assert msg["From"] == BASE_ENV["MAIL_FROM"]
    assert msg["Reply-To"] == "tuyensinh@ptitai.org"
    assert msg["Subject"] == "Khoá AI cơ bản"
    assert msg["List-Unsubscribe"] == f"<{UNSUB}>, <mailto:tuyensinh@ptitai.org?subject=unsubscribe>"
    assert msg["List-Unsubscribe-Post"] == "List-Unsubscribe=One-Click"
    assert msg["X-SES-CONFIGURATION-SET"] == "mailtools"
    assert msg["X-MailTools-Campaign"] == "12"
    assert msg.get_content_type() == "multipart/alternative"
    assert [p.get_content_type() for p in msg.iter_parts()] == ["text/plain", "text/html"]


def test_without_reply_to_the_mailto_unsubscribe_is_left_out():
    msg = mailer.build_message(MAIL, to="an@stu.ptit.edu.vn", campaign_id=1, reply_to="",
                               unsubscribe_url=UNSUB, settings=settings("prod"))
    assert msg["Reply-To"] is None
    assert msg["List-Unsubscribe"] == f"<{UNSUB}>"


def test_dev_redirects_to_dev_address_and_names_original_in_subject():
    msg = mailer.build_message(MAIL, to="an@stu.ptit.edu.vn", campaign_id=1, reply_to="",
                               unsubscribe_url=UNSUB, settings=settings("dev"), test=True)
    assert msg["To"] == BASE_ENV["DEV_MAIL_REDIRECT"]
    assert msg["Subject"] == "[DEV → an@stu.ptit.edu.vn] [TEST] Khoá AI cơ bản"


def test_send_logs_in_and_sends_every_message_over_one_connection():
    s = settings("prod")
    msgs = [mailer.build_message(MAIL, to=to, campaign_id=1, reply_to="", unsubscribe_url=UNSUB, settings=s)
            for to in ("a@ptit.edu.vn", "b@ptit.edu.vn")]
    mailer.send(msgs, s, smtp_factory=FakeSMTP)
    assert [m["To"] for m in FakeSMTP.sent] == ["a@ptit.edu.vn", "b@ptit.edu.vn"]


def test_dev_never_sends_to_anyone_but_dev_redirect():
    prod_msg = mailer.build_message(MAIL, to="an@stu.ptit.edu.vn", campaign_id=1, reply_to="",
                                    unsubscribe_url=UNSUB, settings=settings("prod"))
    with pytest.raises(mailer.MailError, match="DEV"):
        mailer.send([prod_msg], settings("dev"), smtp_factory=FakeSMTP)
    assert FakeSMTP.sent == []


def test_smtp_error_is_reported_verbatim():
    FakeSMTP.error = smtplib.SMTPResponseException(554, b"Message rejected: Email address is not verified.")
    with pytest.raises(mailer.MailError, match="554 Message rejected: Email address is not verified."):
        mailer.send([mailer.build_message(MAIL, to="a@ptit.edu.vn", campaign_id=1, reply_to="", unsubscribe_url=UNSUB,
                                          settings=settings("dev"))], settings("dev"), smtp_factory=FakeSMTP)


def test_bad_mail_from_is_a_mail_error_not_a_crash():
    with pytest.raises(mailer.MailError, match="Không tạo được mail"):
        mailer.build_message(MAIL, to="a@ptit.edu.vn", campaign_id=1, reply_to="x@y.z\r\nBcc: evil@x.com",
                             unsubscribe_url=UNSUB, settings=settings("prod"))


@pytest.mark.parametrize("error, kind", [
    (smtplib.SMTPResponseException(421, b"Service not available"), "retry"),
    (smtplib.SMTPResponseException(451, b"Temporary local problem"), "retry"),
    (smtplib.SMTPServerDisconnected("Connection unexpectedly closed"), "retry"),
    (TimeoutError("timed out"), "retry"),
    (smtplib.SMTPResponseException(554, b"Message rejected"), "fail"),
    (smtplib.SMTPResponseException(454, b"Throttling failure: Maximum sending rate exceeded."), "throttle"),
])
def test_send_errors_are_classified(error, kind):
    class Raises(FakeSMTP):
        def send_message(self, msg):
            raise error

    msg = mailer.build_message(MAIL, to=BASE_ENV["DEV_MAIL_REDIRECT"], campaign_id=1, reply_to="",
                               unsubscribe_url=UNSUB, settings=settings("dev"))
    with pytest.raises(mailer.MailError) as caught, mailer.connect(settings("dev"), Raises) as conn:
        conn.send(msg)
    assert caught.value.kind == kind


@pytest.mark.parametrize("attempts, delay", [(1, 30), (2, 120), (3, 600), (4, None)])
def test_retry_schedule_is_30s_2min_10min_then_give_up(attempts, delay):
    assert mailer.retry_delay(attempts) == delay


@pytest.mark.parametrize("code, kind", [(451, "retry"), (550, "fail")])
def test_refusal_at_rcpt_is_classified_by_its_code(code, kind):
    class Refuses(FakeSMTP):
        def send_message(self, msg):
            raise smtplib.SMTPRecipientsRefused({"a@x.vn": (code, b"refused")})

    msg = mailer.build_message(MAIL, to=BASE_ENV["DEV_MAIL_REDIRECT"], campaign_id=1, reply_to="",
                               unsubscribe_url=UNSUB, settings=settings("dev"))
    with pytest.raises(mailer.MailError) as caught, mailer.connect(settings("dev"), Refuses) as conn:
        conn.send(msg)
    assert caught.value.kind == kind


def test_daily_quota_is_its_own_kind():
    class Quota(FakeSMTP):
        def send_message(self, msg):
            raise smtplib.SMTPResponseException(454, b"Throttling failure: Daily message quota exceeded.")

    msg = mailer.build_message(MAIL, to=BASE_ENV["DEV_MAIL_REDIRECT"], campaign_id=1, reply_to="",
                               unsubscribe_url=UNSUB, settings=settings("dev"))
    with pytest.raises(mailer.MailError) as caught, mailer.connect(settings("dev"), Quota) as conn:
        conn.send(msg)
    assert caught.value.kind == "quota"


def test_course_image_is_inlined_only_when_app_runs_on_localhost(tmp_path):
    (tmp_path / "course-images").mkdir()
    (tmp_path / "course-images" / "3-ab.png").write_bytes(b"\x89PNG fake")
    html = '<img src="http://localhost:8000/public/course-images/3-ab.png"><img src="http://localhost:8000/public/course-images/../x.png">'
    mail = RenderedMail("S", html, "t")
    kw = {"to": "a@b.vn", "campaign_id": 1, "reply_to": "", "unsubscribe_url": "u"}
    msg = mailer.build_message(mail, settings=settings(DATA_DIR=str(tmp_path)), **kw)
    html_part = msg.get_body(("html",))
    assert 'src="cid:' in html_part.get_content() and "../x.png" in html_part.get_content()
    image = next(p for p in msg.walk() if p.get_content_maintype() == "image")
    assert image.get_content() == b"\x89PNG fake" and image["Content-ID"].strip("<>") in html_part.get_content()
    prod = mailer.build_message(RenderedMail("S", html.replace("http://localhost:8000", "https://mail.example.org"), "t"),
                                settings=settings("prod", DATA_DIR=str(tmp_path)), **kw)
    assert not any(p.get_content_maintype() == "image" for p in prod.walk())
