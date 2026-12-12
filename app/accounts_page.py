"""Trang "Tài khoản": quản trị viên (ALLOWED_EMAILS) cấp / thu hồi quyền dùng MailTools."""

from typing import Annotated

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import RedirectResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert

from app import checks
from app.auth import CurrentUser, require_admin
from app.db import users


def build_router(templates: Jinja2Templates) -> APIRouter:
    router = APIRouter(prefix="/accounts", dependencies=[Depends(require_admin)])

    def back(request: Request, notice=None, error=None):
        request.session["flash_notice"], request.session["flash_error"] = notice, error
        return RedirectResponse("/accounts", status_code=303)

    @router.get("")
    def index(request: Request):
        with request.app.state.engine.connect() as c:
            rows = c.execute(select(users).order_by(users.c.created_at.desc())).all()
        return templates.TemplateResponse(request, "accounts.html", {
            "rows": rows, "admins": sorted(request.app.state.settings.allowed_emails),
            "notice": request.session.pop("flash_notice", None), "error": request.session.pop("flash_error", None)})

    @router.post("")
    def add(request: Request, user: CurrentUser, email: Annotated[str, Form()] = "", note: Annotated[str, Form()] = ""):
        email = email.strip().lower()
        if not checks.EMAIL.fullmatch(email):
            return back(request, error=f"“{email}” không phải email.")
        if email in request.app.state.settings.allowed_emails:
            return back(request, notice=f"{email} là quản trị viên, đã có quyền.")
        with request.app.state.engine.begin() as c:
            added = c.execute(insert(users).values(email=email, note=note.strip() or None, added_by=user)
                              .on_conflict_do_nothing().returning(users.c.email)).first()
        if not added:
            return back(request, notice=f"{email} đã có quyền từ trước.")
        return back(request, notice=f"Đã cấp quyền cho {email}. Người này đăng nhập bằng tài khoản Google của email đó.")

    @router.post("/delete")
    def remove(request: Request, email: Annotated[str, Form()]):
        email = email.strip().lower()
        with request.app.state.engine.begin() as c:
            removed = c.execute(delete(users).where(users.c.email == email)).rowcount
        if not removed:
            return back(request, error=f"{email} không có trong danh sách người dùng (quản trị viên chỉ đổi được trong file cấu hình).")
        return back(request, notice=f"Đã thu hồi quyền của {email}. Người này bị đăng xuất ngay.")

    return router
