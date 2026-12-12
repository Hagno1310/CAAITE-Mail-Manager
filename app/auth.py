"""Đăng nhập Google: chỉ quản trị viên (ALLOWED_EMAILS) và người được cấp quyền ở trang Tài khoản (SPEC mục 2 — Truy cập)."""

import asyncio
import logging
import time
from typing import Annotated
from urllib.parse import urlsplit

from authlib.integrations.starlette_client import OAuth, OAuthError
from fastapi import APIRouter, Depends, FastAPI, HTTPException, Request
from fastapi.responses import PlainTextResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.middleware.sessions import SessionMiddleware

from sqlalchemy import select

from app.config import Settings
from app.db import users

log = logging.getLogger("mailtools")
now = time.time  # test thay được để kiểm tra hết hạn

# Mặc định chặn: chỉ các đường dẫn này không cần đăng nhập (đường dẫn và mọi thứ bên dưới nó).
PUBLIC_PATHS = ("/login", "/auth/callback", "/healthz", "/unsubscribe", "/webhooks/ses", "/public/course-images", "/static")


def is_public(path: str) -> bool:
    return any(path == p or path.startswith(p + "/") for p in PUBLIC_PATHS)


SESSION_MAX_AGE = 12 * 3600


class LoginFailed(Exception):
    """Google không trả về được người dùng (người dùng từ chối, state sai, lỗi mạng...)."""


def is_allowed(app, email: str | None) -> bool:
    """Quản trị viên, hoặc người đang có trong bảng users (xoá là mất quyền ngay, kể cả phiên đang mở)."""
    if not email:
        return False
    if email in app.state.settings.allowed_emails:
        return True
    with app.state.engine.connect() as c:
        return c.execute(select(users.c.email).where(users.c.email == email)).first() is not None


def is_admin(request: Request) -> bool:
    return request.session.get("user") in request.app.state.settings.allowed_emails


def require_admin(request: Request) -> None:
    if not is_admin(request):
        raise HTTPException(403, "Chỉ quản trị viên được quản lý tài khoản")


async def is_signed_in(request: Request) -> bool:
    """Còn hiệu lực khi email vẫn được phép và đăng nhập chưa quá 12 giờ (hạn cứng, không gia hạn)."""
    user, login_at = request.session.get("user"), request.session.get("login_at", 0)
    if now() - login_at > SESSION_MAX_AGE:
        return False
    return await asyncio.to_thread(is_allowed, request.app, user)


def _origin(url: str) -> str:
    parts = urlsplit(url)
    return f"{parts.scheme}://{parts.netloc}"


class LoginRequired(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        # Chống CSRF từ subdomain khác: POST từ trình duyệt phải cùng nguồn với APP_BASE_URL.
        origin = request.headers.get("origin")
        if request.method not in ("GET", "HEAD", "OPTIONS") and origin is not None                 and origin != _origin(request.app.state.settings.app_base_url):
            return PlainTextResponse("Yêu cầu khác nguồn bị từ chối", status_code=403)
        if is_public(request.url.path) or await is_signed_in(request):
            return await call_next(request)
        request.session.clear()
        return RedirectResponse("/login", status_code=303)


def signed_in_email(request: Request) -> str | None:
    """Email người đang đăng nhập, hoặc None (dùng trong layout)."""
    return request.session.get("user")


def current_user(request: Request) -> str:
    """Email người đang đăng nhập, dùng cho created_by/sent_by."""
    user = signed_in_email(request)
    if not user:
        raise HTTPException(401)
    return user


CurrentUser = Annotated[str, Depends(current_user)]


async def google_identity(request: Request) -> dict:
    """Adapter: đổi code của Google lấy thông tin người dùng. Test thay bằng fake qua dependency_overrides."""
    try:
        token = await request.app.state.oauth.google.authorize_access_token(request)
    except OAuthError as e:
        raise LoginFailed(e.error) from None
    except Exception:  # lỗi mạng, ID token không hợp lệ...
        log.exception("Google callback lỗi")
        raise LoginFailed("lỗi kết nối Google") from None
    return token.get("userinfo") or {}


def make_oauth(settings: Settings) -> OAuth:
    oauth = OAuth()
    oauth.register(
        "google",
        client_id=settings.google_client_id,
        client_secret=settings.google_client_secret,
        server_metadata_url="https://accounts.google.com/.well-known/openid-configuration",
        client_kwargs={"scope": "openid email profile"},
    )
    return oauth


def build_router(settings: Settings, templates: Jinja2Templates) -> APIRouter:
    router = APIRouter()

    @router.get("/login")
    def login_page(request: Request):
        return templates.TemplateResponse(request, "login.html")

    @router.get("/login/google")
    async def login_google(request: Request):
        return await request.app.state.oauth.google.authorize_redirect(request, f"{settings.app_base_url}/auth/callback")

    @router.get("/auth/callback")
    def callback(request: Request, identity: Annotated[dict, Depends(google_identity)]):
        email = (identity.get("email") or "").strip().lower()
        request.session.clear()
        if not identity.get("email_verified") or not is_allowed(request.app, email):
            return templates.TemplateResponse(
                request, "login.html", {"error": f"Email {email or '(không rõ)'} không có quyền dùng MailTools."},
                status_code=403,
            )
        request.session.update(user=email, login_at=now())
        return RedirectResponse("/", status_code=303)

    @router.post("/logout")
    def logout(request: Request):
        request.session.clear()
        return RedirectResponse("/login", status_code=303)

    return router


def install(app: FastAPI, settings: Settings, templates: Jinja2Templates) -> None:
    """Gắn toàn bộ phần đăng nhập vào app."""
    # Middleware thêm sau nằm ngoài, nên session phải thêm sau LoginRequired.
    app.add_middleware(LoginRequired)
    app.add_middleware(
        SessionMiddleware,
        secret_key=settings.secret_key,
        max_age=SESSION_MAX_AGE,
        same_site="lax",
        https_only=not settings.is_dev,
    )
    app.state.oauth = make_oauth(settings)
    app.include_router(build_router(settings, templates))

    @app.exception_handler(LoginFailed)
    def login_failed(request: Request, e: LoginFailed):
        return templates.TemplateResponse(
            request, "login.html", {"error": f"Đăng nhập Google thất bại ({e}). Thử lại."}, status_code=400
        )
