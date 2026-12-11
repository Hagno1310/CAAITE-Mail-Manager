"""Trang "Không nhận mail nữa" — danh sách chặn (SPEC mục 4.4, #18): xem, tìm, lọc lý do, thêm tay, gỡ."""

import re
from typing import Annotated

from fastapi import APIRouter, Form, Request
from fastapi.responses import RedirectResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy import delete, func, select
from sqlalchemy.dialects.postgresql import insert

from app import checks
from app.db import suppressions as table

REASON_LABELS = {"unsubscribe": "Tự huỷ nhận mail", "bounce": "Địa chỉ hỏng", "complaint": "Báo spam", "manual": "Thêm tay"}
PAGE_SIZE = 200


def build_router(templates: Jinja2Templates) -> APIRouter:
    router = APIRouter(prefix="/suppressions")

    @router.get("")
    def index(request: Request, q: str = "", reason: str = ""):
        where = []
        if q.strip():
            where.append(table.c.email.contains(q.strip().lower(), autoescape=True))
        if reason in REASON_LABELS:
            where.append(table.c.reason == reason)
        with request.app.state.engine.connect() as c:
            rows = c.execute(select(table).where(*where).order_by(table.c.created_at.desc()).limit(PAGE_SIZE)).all()
            counts = dict(c.execute(select(table.c.reason, func.count()).group_by(table.c.reason)).all())
        context = {"rows": rows, "q": q, "reason": reason, "labels": REASON_LABELS, "counts": counts,
                   "page_size": PAGE_SIZE, "notice": request.session.pop("flash_notice", None),
                   "error": request.session.pop("flash_error", None)}
        return templates.TemplateResponse(request, "suppressions.html", context)

    @router.post("")
    def add(request: Request, emails: Annotated[str, Form()] = "", detail: Annotated[str, Form()] = ""):
        """Thêm tay nhiều email (mỗi dòng / cách nhau bởi dấu phẩy). Email đã có giữ nguyên lý do cũ."""
        candidates = [e.strip().lower() for e in re.split(r"[\s,;]+", emails) if e.strip()]
        good = list(dict.fromkeys(e for e in candidates if checks.EMAIL.fullmatch(e)))
        bad = [e for e in candidates if not checks.EMAIL.fullmatch(e)]
        added = 0
        if good:
            with request.app.state.engine.begin() as c:
                # rowcount không tin được với INSERT nhiều dòng → đếm qua RETURNING
                added = len(c.execute(insert(table).values([{"email": e, "reason": "manual", "detail": detail.strip() or None}
                                                            for e in good]).on_conflict_do_nothing()
                                      .returning(table.c.email)).all())
        request.session["flash_notice"] = f"Đã thêm {added} email" + (
            f" ({len(good) - added} email đã có trong danh sách)" if len(good) > added else "")
        if bad:
            request.session["flash_error"] = "Bỏ qua vì không phải email: " + ", ".join(bad[:20])
        return RedirectResponse("/suppressions", status_code=303)

    @router.post("/delete")
    def remove(request: Request, email: Annotated[str, Form()]):
        with request.app.state.engine.begin() as c:
            c.execute(delete(table).where(table.c.email == email.strip().lower()))
        request.session["flash_notice"] = f"Đã gỡ {email.strip().lower()} — địa chỉ này sẽ nhận mail ở các đợt gửi sau."
        return RedirectResponse("/suppressions", status_code=303)

    return router
