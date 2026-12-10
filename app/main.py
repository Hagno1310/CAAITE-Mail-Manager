import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy import create_engine, text

from app import auth, campaigns, course_images, mail_templates, moodle, render
from app.config import Settings, load_settings

log = logging.getLogger("mailtools")


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or load_settings()
    engine = create_engine(settings.database_url, pool_pre_ping=True, connect_args={"connect_timeout": 3})

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        if not settings.is_dev:
            log.warning("APP_ENV=PROD — mail sẽ được gửi tới NGƯỜI NHẬN THẬT")
        yield
        engine.dispose()

    app = FastAPI(title="MailTools", lifespan=lifespan)
    app.state.settings = settings
    app.state.engine = engine

    templates = Jinja2Templates(directory=Path(__file__).parent / "templates")
    templates.env.globals["settings"] = settings
    templates.env.filters["vn_datetime"] = render.format_datetime
    templates.env.globals["signed_in_email"] = auth.signed_in_email

    auth.install(app, settings, templates)
    app.include_router(mail_templates.build_router(templates))
    moodle.install(app, settings)
    app.include_router(campaigns.build_router(templates))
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
