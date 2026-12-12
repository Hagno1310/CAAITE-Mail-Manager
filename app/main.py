import asyncio
import logging
import threading
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from sqlalchemy import create_engine, text

from app import (
    accounts_page,
    auth,
    campaigns,
    course_images,
    mail_templates,
    mapping,
    moodle,
    render,
    ses_webhook,
    suppressions_page,
    unsubscribe,
    worker,
)
from app.config import Settings, load_settings

log = logging.getLogger("mailtools")


def create_app(settings: Settings | None = None, start_worker: bool = True) -> FastAPI:
    settings = settings or load_settings()
    engine = create_engine(settings.database_url, pool_pre_ping=True, connect_args={"connect_timeout": 3})

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        if not settings.is_dev:
            log.warning("APP_ENV=PROD — mail sẽ được gửi tới NGƯỜI NHẬN THẬT")
        task, stop = None, threading.Event()
        if start_worker:  # ADR 0002: worker chạy chung process — chỉ chạy 1 process uvicorn
            task = asyncio.create_task(worker.run(app, stop))
        yield
        stop.set()  # mail đang gửi dở thì gửi nốt, người còn lại về pending
        if task:
            await task
        engine.dispose()

    app = FastAPI(title="MailTools", lifespan=lifespan)
    app.state.settings = settings
    app.state.engine = engine

    app.mount("/static", StaticFiles(directory=Path(__file__).parent / "static"), name="static")  # CSS, logo
    templates = Jinja2Templates(directory=Path(__file__).parent / "templates")
    templates.env.globals["settings"] = settings
    # Đổi CSS là đổi số này → trình duyệt tải lại, không giữ giao diện cũ sau khi cập nhật.
    # Phiên bản tài nguyên tĩnh (CSS, ảnh hướng dẫn…): file mới nhất trong static/ — đổi file là trình duyệt tải lại.
    templates.env.globals["css_version"] = int(max(f.stat().st_mtime for f in (Path(__file__).parent / "static").rglob("*") if f.is_file()))
    templates.env.filters["vn_datetime"] = render.format_datetime
    templates.env.filters["label"] = mapping.label
    templates.env.filters["sample_subject"] = mail_templates.sample_subject  # tên dễ hiểu cho biến / trường khoá học
    templates.env.globals["signed_in_email"] = auth.signed_in_email
    templates.env.globals["is_admin"] = auth.is_admin

    auth.install(app, settings, templates)
    app.include_router(mail_templates.build_router(templates))
    moodle.install(app, settings)
    campaigns.install(app, templates)
    app.include_router(unsubscribe.build_router(templates))
    app.include_router(suppressions_page.build_router(templates))
    app.include_router(accounts_page.build_router(templates))
    app.include_router(ses_webhook.build_router())
    course_images.install(app, settings)

    @app.get("/healthz")
    def healthz():
        try:
            with engine.connect() as c:
                c.execute(text("SELECT 1"))
        except Exception:
            log.exception("healthz: DB không kết nối được")
            return JSONResponse({"status": "error", "db": "unreachable"}, status_code=503)
        return {"status": "ok", "db": "ok"}

    @app.get("/")
    def home(request: Request, user: auth.CurrentUser):
        """Bảng điều khiển: việc đang dở, đang gửi, gửi gần đây. Lần đầu dùng: 3 bước bắt đầu."""
        from sqlalchemy import func, select

        from app.db import suppressions, templates as mail_templates_table
        launched = campaigns.list_launched(engine)
        with engine.connect() as c:
            template_count = c.execute(select(func.count()).select_from(mail_templates_table)
                                       .where(mail_templates_table.c.archived_at.is_(None))).scalar()
            suppression_count = c.execute(select(func.count()).select_from(suppressions)).scalar()
        return templates.TemplateResponse(request, "home.html", {
            "user": user, "drafts": campaigns.list_drafts(engine)[:3],
            "active": [c for c in launched if c["status"] in ("sending", "scheduled", "paused")],
            "recent": [c for c in launched if c["status"] in ("done", "cancelled")][:3],
            "template_count": template_count, "suppression_count": suppression_count})

    from starlette.exceptions import HTTPException as StarletteHTTPException
    from fastapi.exception_handlers import http_exception_handler

    ERROR_TITLES = {403: "Bạn không có quyền xem trang này", 404: "Không tìm thấy trang",
                    409: "Đợt gửi này không còn sửa được"}

    @app.exception_handler(StarletteHTTPException)
    async def friendly_errors(request: Request, exc: StarletteHTTPException):
        """Trình duyệt: trang lỗi có hình và nút về trang chủ. Request khác (fetch, webhook): JSON như mặc định."""
        if exc.status_code not in ERROR_TITLES or "text/html" not in request.headers.get("accept", ""):
            return await http_exception_handler(request, exc)
        detail = exc.detail if isinstance(exc.detail, str) and exc.detail not in ("Not Found", "Forbidden", "Conflict") else ""
        return templates.TemplateResponse(request, "error.html", {"title": ERROR_TITLES[exc.status_code], "detail": detail},
                                          status_code=exc.status_code)

    from fastapi.exceptions import RequestValidationError
    from fastapi.exception_handlers import request_validation_exception_handler

    @app.exception_handler(RequestValidationError)
    async def friendly_validation(request: Request, exc: RequestValidationError):
        """Form gửi thiếu / sai ô từ trình duyệt: trang lỗi dễ hiểu thay vì JSON 422."""
        if "text/html" not in request.headers.get("accept", ""):
            return await request_validation_exception_handler(request, exc)
        return templates.TemplateResponse(request, "error.html", {
            "title": "Thiếu thông tin", "detail": "Ô cần điền còn trống hoặc sai. Bấm nút Quay lại của trình duyệt, điền đủ rồi thử lại.",
        }, status_code=422)

    @app.get("/guide")
    def guide(request: Request, user: auth.CurrentUser):
        return templates.TemplateResponse(request, "guide.html", {"user": user})

    return app
