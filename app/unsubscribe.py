"""Token huỷ đăng ký (SPEC mục 7): `base64url(email).base64url(HMAC-SHA256(SECRET_KEY, email))`.

Email viết thường; token không hết hạn.
"""

import base64
import binascii
import hashlib
import hmac

from fastapi import APIRouter, Request
from fastapi.templating import Jinja2Templates
from sqlalchemy.dialects.postgresql import insert

from app.db import suppressions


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


# --- Trang public huỷ nhận mail (SPEC mục 7, #17) ---




def build_router(templates: Jinja2Templates) -> APIRouter:
    router = APIRouter(prefix="/unsubscribe")

    def page(request: Request, token: str, state: str, status: int = 200):
        email = verify_token(token, request.app.state.settings.secret_key)
        if email is None:
            return templates.TemplateResponse(request, "unsubscribe.html", {"state": "invalid"}, status_code=400)
        settings = request.app.state.settings
        contact = settings.mail_reply_to  # không có địa chỉ trả lời thật thì không hiện dòng liên hệ (tránh noreply)
        return templates.TemplateResponse(request, "unsubscribe.html",
                                          {"state": state, "email": email, "token": token, "contact": contact},
                                          status_code=status)

    @router.get("/{token}")
    def confirm(request: Request, token: str):
        """Chỉ hỏi xác nhận: máy quét link / trang xem trước mở link cũng không làm huỷ."""
        return page(request, token, "confirm")

    @router.post("/{token}")
    def unsubscribe(request: Request, token: str):
        """Nút xác nhận, và one-click của Gmail (body `List-Unsubscribe=One-Click`, RFC 8058)."""
        email = verify_token(token, request.app.state.settings.secret_key)
        if email is not None:
            with request.app.state.engine.begin() as c:  # đã có (vd. bounce) thì giữ lý do cũ
                c.execute(insert(suppressions).values(email=email, reason="unsubscribe").on_conflict_do_nothing())
        return page(request, token, "done")

    return router
