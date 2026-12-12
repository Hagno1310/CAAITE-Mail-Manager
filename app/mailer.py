"""Gửi mail qua SMTP SES (SPEC mục 6 — Cấu trúc mỗi mail, Chế độ dev).

Chuyển hướng dev nằm ở `build_message`; `send` kiểm tra lại lần nữa để ở dev không mail nào lọt ra ngoài.
"""

import re
import smtplib
import ssl
from contextlib import contextmanager
from email.message import EmailMessage
from email.utils import formatdate, make_msgid
from pathlib import Path
from urllib.parse import urlsplit

from app.config import Settings
from app.render import RenderedMail

SMTP_TIMEOUT = 30
# ponytail: chỉ STARTTLS (cổng 587/25/2587 của SES); cổng 465 (TLS ngay từ đầu) cần smtplib.SMTP_SSL.


class MailError(Exception):
    """Gửi không được; thông điệp là lỗi SMTP nguyên văn.

    `kind` (SPEC mục 6 — Gửi lại & phân loại lỗi): "retry" (4xx, timeout, mất kết nối), "fail" (5xx),
    "throttle" (SES báo vượt tốc độ: nghỉ 60 giây, không tính là một lần thử).
    """

    kind = "fail"

    def __init__(self, message: str, kind: str | None = None):
        super().__init__(message)
        if kind:
            self.kind = kind


RETRY_DELAYS = (30, 120, 600)  # giây: gửi lại tối đa 3 lần


def retry_delay(attempts: int) -> int | None:
    """Đã thử `attempts` lần và lỗi tạm thời → chờ bao lâu rồi thử lại; None = hết lượt, đánh `failed`."""
    return RETRY_DELAYS[attempts - 1] if 1 <= attempts <= len(RETRY_DELAYS) else None


def _kind_of(code: int, message: bytes | str) -> str:
    text = message.decode(errors="replace") if isinstance(message, bytes) else str(message)
    if "Daily message quota exceeded" in text:  # SES hết hạn mức 24 giờ: tạm dừng đợt gửi, người dùng tự cho chạy lại
        return "quota"
    if "Throttling" in text or "Maximum sending rate exceeded" in text:
        return "throttle"
    return "retry" if 400 <= code < 500 else "fail"


def _kind(e: Exception) -> str:
    if isinstance(e, smtplib.SMTPResponseException):
        return _kind_of(e.smtp_code, e.smtp_error)
    if isinstance(e, smtplib.SMTPRecipientsRefused):  # từ chối ở bước RCPT TO: mã nằm trong e.recipients
        code, message = next(iter(e.recipients.values()), (550, b""))
        return _kind_of(code, message)
    return "retry"  # mất kết nối, timeout, lỗi socket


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
    html, images = _inline_local_images(mail.html, settings)
    msg.add_alternative(html, subtype="html")
    for cid, data, subtype in images:
        msg.get_payload()[1].add_related(data, maintype="image", subtype=subtype, cid=f"<{cid}>")


def _inline_local_images(html: str, settings: Settings) -> tuple[str, list[tuple[str, bytes, str]]]:
    """App chạy ở localhost (dev): Gmail không tải được ảnh khoá học từ máy mình → đính ảnh vào mail (cid:).
    Server có tên miền thật thì giữ link như cũ (mail nhẹ, gửi hàng nghìn người)."""
    base = settings.app_base_url.rstrip("/")
    if urlsplit(base).hostname not in ("localhost", "127.0.0.1", "::1"):
        return html, []
    images = []
    for name in sorted(set(re.findall(re.escape(base) + r"/public/course-images/([A-Za-z0-9_.-]+)", html))):
        path = Path(settings.data_dir) / "course-images" / name
        if ".." in name or not path.is_file():
            continue
        cid = make_msgid(domain="mailtools.local")[1:-1]
        html = html.replace(f"{base}/public/course-images/{name}", f"cid:{cid}")
        images.append((cid, path.read_bytes(), {"jpg": "jpeg"}.get(path.suffix[1:].lower(), path.suffix[1:].lower() or "png")))
    return html, images


class ConnectError(MailError):
    """Không kết nối / đăng nhập được SMTP (khác với một mail bị từ chối)."""


class Disconnected(MailError):
    """Mất kết nối giữa chừng: mail chưa chắc đã gửi, kết nối lại rồi gửi tiếp."""

    kind = "retry"


def _smtp_error(e: Exception) -> str:
    if isinstance(e, smtplib.SMTPResponseException):
        error = e.smtp_error.decode(errors="replace") if isinstance(e.smtp_error, bytes) else str(e.smtp_error)
        return f"{e.smtp_code} {error}"
    return f"{type(e).__name__}: {e}"


class Connection:
    def __init__(self, smtp, settings: Settings):
        self.smtp, self.settings = smtp, settings

    def send(self, msg: EmailMessage) -> None:
        """Gửi một mail. Lỗi → MailError với lỗi SMTP nguyên văn."""
        if self.settings.is_dev and msg["To"] != self.settings.dev_mail_redirect:  # chốt chặn cuối
            raise MailError(f"DEV MODE: chặn mail tới {msg['To']} (chỉ được gửi tới DEV_MAIL_REDIRECT)")
        try:
            self.smtp.send_message(msg)
        except smtplib.SMTPServerDisconnected as e:
            raise Disconnected(_smtp_error(e)) from None
        except smtplib.SMTPException as e:  # lớp con của OSError: bắt trước OSError
            raise MailError(_smtp_error(e), _kind(e)) from None
        except OSError as e:  # socket timeout, reset…
            raise Disconnected(_smtp_error(e)) from None


@contextmanager
def connect(settings: Settings, smtp_factory=smtplib.SMTP):
    """Một kết nối SMTP (STARTTLS có kiểm tra chứng chỉ + đăng nhập) dùng cho nhiều mail."""
    try:
        smtp = smtp_factory(settings.smtp_host, settings.smtp_port, timeout=SMTP_TIMEOUT)
    except (smtplib.SMTPException, OSError) as e:
        raise ConnectError(_smtp_error(e), _kind(e)) from None
    try:
        smtp.starttls(context=ssl.create_default_context())  # kiểm tra chứng chỉ: không lộ SMTP_PASS
        smtp.login(settings.smtp_user, settings.smtp_pass)
    except (smtplib.SMTPException, OSError) as e:
        smtp.close()
        raise ConnectError(_smtp_error(e), _kind(e)) from None
    try:
        yield Connection(smtp, settings)
    finally:
        try:
            smtp.quit()
        except (smtplib.SMTPException, OSError):  # mail đã gửi rồi: lỗi lúc QUIT không tính
            smtp.close()


def send(messages: list[EmailMessage], settings: Settings, smtp_factory=smtplib.SMTP) -> None:
    """Gửi tất cả qua một kết nối; dừng ở mail lỗi đầu tiên (MailError)."""
    if settings.is_dev:
        stray = [m["To"] for m in messages if m["To"] != settings.dev_mail_redirect]
        if stray:  # kiểm tra cả lô trước khi kết nối
            raise MailError(f"DEV MODE: chặn mail tới {', '.join(stray)} (chỉ được gửi tới DEV_MAIL_REDIRECT)")
    with connect(settings, smtp_factory) as conn:
        for msg in messages:
            conn.send(msg)
