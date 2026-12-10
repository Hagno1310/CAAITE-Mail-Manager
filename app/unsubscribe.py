"""Token huỷ đăng ký (SPEC mục 7): `base64url(email).base64url(HMAC-SHA256(SECRET_KEY, email))`.

Email viết thường; token không hết hạn.
"""

import base64
import binascii
import hashlib
import hmac


def _b64(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def _unb64(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def _signature(email: str, secret: str) -> bytes:
    return hmac.new(secret.encode(), email.encode(), hashlib.sha256).digest()


def make_token(email: str, secret: str) -> str:
    email = email.strip().lower()
    return f"{_b64(email.encode())}.{_b64(_signature(email, secret))}"


def verify_token(token: object, secret: str) -> str | None:
    """Email nếu token hợp lệ, ngược lại None (không bao giờ ném lỗi)."""
    if not isinstance(token, str):
        return None
    try:
        email_part, sig_part = token.split(".")
        email = _unb64(email_part).decode()
        sig = _unb64(sig_part)
    except (ValueError, binascii.Error, UnicodeDecodeError):
        return None
    if not email or not hmac.compare_digest(sig, _signature(email, secret)):
        return None
    return email


def url_for(base_url: str, email: str, secret: str) -> str:
    """Giá trị của biến hệ thống `unsubscribe_url`."""
    return f"{base_url.rstrip('/')}/unsubscribe/{make_token(email, secret)}"
