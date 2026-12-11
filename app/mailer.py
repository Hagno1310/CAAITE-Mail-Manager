"""Gửi mail qua SMTP SES (SPEC mục 6 — Cấu trúc mỗi mail, Chế độ dev).

Chuyển hướng dev nằm ở `build_message`; `send` kiểm tra lại lần nữa để ở dev không mail nào lọt ra ngoài.
"""

import smtplib
import ssl
from email.message import EmailMessage
from email.utils import formatdate

from app.config import Settings
from app.render import RenderedMail

SMTP_TIMEOUT = 30
# ponytail: chỉ STARTTLS (cổng 587/25/2587 của SES); cổng 465 (TLS ngay từ đầu) cần smtplib.SMTP_SSL.


class MailError(Exception):
    """Gửi không được; thông điệp là lỗi SMTP nguyên văn."""


def build_message(mail: RenderedMail, *, to: str, campaign_id: int, reply_to: str, unsubscribe_url: str,
                  settings: Settings, test: bool = False) -> EmailMessage:
    subject = f"[TEST] {mail.subject}" if test else mail.subject
    if settings.is_dev:
        subject, to = f"[DEV → {to}] {subject}", settings.dev_mail_redirect
    msg = EmailMessage()
    try:
        _fill(msg, mail, to, subject, campaign_id, reply_to, unsubscribe_url, settings)
    except ValueError as e:  # MAIL_FROM / MAIL_REPLY_TO sai dạng, header có xuống dòng…
        raise MailError(f"Không tạo được mail: {e}") from None
    return msg


def _fill(msg, mail, to, subject, campaign_id, reply_to, unsubscribe_url, settings) -> None:
    msg["From"] = settings.mail_from
    msg["To"] = to
    if reply_to:
        msg["Reply-To"] = reply_to
    msg["Subject"] = subject
    msg["Date"] = formatdate(localtime=True)
    unsubscribe = f"<{unsubscribe_url}>" + (f", <mailto:{reply_to}?subject=unsubscribe>" if reply_to else "")
    msg["List-Unsubscribe"] = unsubscribe
    msg["List-Unsubscribe-Post"] = "List-Unsubscribe=One-Click"
    msg["X-SES-CONFIGURATION-SET"] = settings.ses_configuration_set
    msg["X-MailTools-Campaign"] = str(campaign_id)
    msg.set_content(mail.text)
    msg.add_alternative(mail.html, subtype="html")


def send(messages: list[EmailMessage], settings: Settings, smtp_factory=smtplib.SMTP) -> None:
    """Gửi qua một kết nối SMTP (STARTTLS + đăng nhập). Lỗi → MailError với lỗi SMTP nguyên văn."""
    if settings.is_dev:
        stray = [m["To"] for m in messages if m["To"] != settings.dev_mail_redirect]
        if stray:  # chốt chặn cuối: ở dev chỉ được gửi tới DEV_MAIL_REDIRECT
            raise MailError(f"DEV MODE: chặn mail tới {', '.join(stray)} (chỉ được gửi tới DEV_MAIL_REDIRECT)")
    try:
        with smtp_factory(settings.smtp_host, settings.smtp_port, timeout=SMTP_TIMEOUT) as smtp:
            smtp.starttls(context=ssl.create_default_context())  # kiểm tra chứng chỉ: không lộ SMTP_PASS
            smtp.login(settings.smtp_user, settings.smtp_pass)
            for msg in messages:
                smtp.send_message(msg)
    except smtplib.SMTPResponseException as e:
        error = e.smtp_error.decode(errors="replace") if isinstance(e.smtp_error, bytes) else str(e.smtp_error)
        raise MailError(f"{e.smtp_code} {error}") from None
    except (smtplib.SMTPException, OSError) as e:
        raise MailError(f"{type(e).__name__}: {e}") from None
