"""Token huỷ đăng ký (SPEC mục 7): `base64url(email).base64url(HMAC-SHA256(SECRET_KEY, email))`.

Email viết thường; token không hết hạn.
"""

import base64
import binascii
import hashlib
import hmac

from fastapi import APIRouter, Request
from fastapi.templating import Jinja2Templates
from sqlalchemy import delete, select, update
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

# Lý do huỷ (không bắt buộc) — lưu vào suppressions.detail để Trung tâm biết mà điều chỉnh.
REASONS = {
    "too_many": "Nhận quá nhiều mail",
    "not_relevant": "Nội dung không phù hợp với tôi",
    "graduated": "Tôi đã tốt nghiệp / không còn học ở PTIT",
    "never_signed_up": "Tôi không nhớ đã đăng ký nhận",
    "other": "Lý do khác",
}


def build_router(templates: Jinja2Templates) -> APIRouter:
    router = APIRouter(prefix="/unsubscribe")

    def page(request: Request, token: str, state: str, status: int = 200):
        settings = request.app.state.settings
        email = verify_token(token, settings.secret_key)
        if email is None:
            state, status = "invalid", 400
        contact = settings.mail_reply_to  # không có địa chỉ trả lời thật thì không hiện dòng liên hệ (tránh noreply)
        return templates.TemplateResponse(request, "unsubscribe.html",
                                          {"state": state, "email": email, "token": token, "contact": contact,
                                           "reasons": REASONS}, status_code=status)

    @router.get("/{token}")
    def confirm(request: Request, token: str, keep: bool = False):
        """Chỉ hỏi xác nhận: máy quét link / trang xem trước mở link cũng không làm huỷ.
        `?keep=1`: người dùng bấm "Tôi vẫn muốn nhận" — không đổi gì, chỉ cảm ơn."""
        return page(request, token, "kept" if keep else "confirm")

    @router.post("/{token}")
    def unsubscribe(request: Request, token: str):
        """Nút xác nhận, và one-click của Gmail (body `List-Unsubscribe=One-Click`, RFC 8058)."""
        email = verify_token(token, request.app.state.settings.secret_key)
        if email is not None:
            with request.app.state.engine.begin() as c:  # đã có (vd. bounce) thì giữ lý do cũ
                c.execute(insert(suppressions).values(email=email, reason="unsubscribe").on_conflict_do_nothing())
        return page(request, token, "done")

    @router.post("/{token}/feedback")
    async def feedback(request: Request, token: str):
        """Lý do huỷ — chỉ ghi vào dòng do chính người này huỷ, không đè ghi chú của bounce/admin."""
        email = verify_token(token, request.app.state.settings.secret_key)
        if email is not None:
            form = await request.form()
            if "skip" in form:
                return page(request, token, "thanks")
            picked = [REASONS[k] for k in form.getlist("reason") if k in REASONS]
            note = str(form.get("note") or "").strip()[:500]
            detail = "; ".join(picked + ([note] if note else [])) or None
            if detail:
                with request.app.state.engine.begin() as c:
                    c.execute(update(suppressions).where(suppressions.c.email == email,
                                                         suppressions.c.reason == "unsubscribe").values(detail=detail))
        return page(request, token, "thanks")

    @router.post("/{token}/resubscribe")
    def resubscribe(request: Request, token: str):
        """Bấm nhầm: chỉ gỡ khi chính người này đã tự huỷ (bounce/complaint/admin chặn thì giữ nguyên)."""
        email = verify_token(token, request.app.state.settings.secret_key)
        state = "resubscribed"
        if email is not None:
            with request.app.state.engine.begin() as c:
                c.execute(delete(suppressions).where(suppressions.c.email == email, suppressions.c.reason == "unsubscribe"))
                if c.execute(select(suppressions.c.email).where(suppressions.c.email == email)).first():
                    state = "blocked"  # vẫn bị chặn vì lý do khác → phải liên hệ Trung tâm
        return page(request, token, state)

    return router
