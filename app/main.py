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
    templates.env.globals["css_version"] = int((Path(__file__).parent / "static" / "site.css").stat().st_mtime)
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
    def index(request: Request, user: auth.CurrentUser):
        return templates.TemplateResponse(request, "index.html", {"user": user})

    return app
