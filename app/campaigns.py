"""Đợt gửi — wizard tạo đợt gửi nháp (SPEC mục 4.2). Ticket #6: bước 1 (mẫu mail), bước 2 (khoá học)."""

from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Form, HTTPException, Request
from fastapi.responses import RedirectResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy import Engine, select

from app import course_images, moodle, render
from app.auth import CurrentUser
from app.db import campaigns as campaigns_table
from app.db import templates as mail_templates_table
from app.mail_templates import get_template, list_templates

DRAFT = "draft"


def get_campaign(engine: Engine, campaign_id: int) -> dict:
    with engine.connect() as c:
        row = c.execute(select(campaigns_table).where(campaigns_table.c.id == campaign_id)).first()
    if row is None:
        raise HTTPException(404, "Không tìm thấy đợt gửi")
    return dict(row._mapping)


def list_drafts(engine: Engine) -> list[dict]:
    camp, tpl = campaigns_table, mail_templates_table
    query = (
        select(camp, tpl.c.name.label("template_name"))
        .select_from(camp.outerjoin(tpl, camp.c.template_id == tpl.c.id))
        .where(camp.c.status == DRAFT)
        .order_by(camp.c.created_at.desc())
    )
    with engine.connect() as c:
        return [dict(r._mapping) for r in c.execute(query)]


def build_router(templates: Jinja2Templates) -> APIRouter:
    router = APIRouter(prefix="/campaigns")
    table = campaigns_table

    def draft_or_409(request: Request, campaign_id: int) -> dict:
        campaign = get_campaign(request.app.state.engine, campaign_id)
        if campaign["status"] != DRAFT:
            raise HTTPException(409, "Đợt gửi không còn là nháp")
        return campaign

    def step2_page(request: Request, campaign: dict, error: str | None = None, status: int = 200):
        template = get_template(request.app.state.engine, campaign["template_id"])
        snapshot = campaign["course_snapshot"]
        context = {
            "campaign": campaign,
            "template": template,
            "course": moodle.snapshot_values(snapshot) if snapshot else None,
            "moodle_ready": request.app.state.moodle is not None,
            "not_configured": moodle.NOT_CONFIGURED,
            "error": error or request.session.pop("flash_error", None),
        }
        return templates.TemplateResponse(request, "campaign_step2.html", context, status_code=status)

    @router.get("")
    def index(request: Request):
        return templates.TemplateResponse(request, "campaign_list.html", {"drafts": list_drafts(request.app.state.engine)})

    def step1_page(request: Request, error: str | None = None, status: int = 200):
        context = {"mail_templates": list_templates(request.app.state.engine), "error": error}
        return templates.TemplateResponse(request, "campaign_new.html", context, status_code=status)

    def update_draft(request: Request, campaign_id: int, *conditions, **values) -> None:
        """Chỉ sửa khi vẫn là nháp — kiểm tra và ghi trong cùng một câu lệnh, tránh ghi đè đợt gửi vừa được bấm gửi."""
        with request.app.state.engine.begin() as c:
            result = c.execute(
                table.update().where(table.c.id == campaign_id, table.c.status == DRAFT, *conditions).values(**values)
            )
        if result.rowcount == 0:
            raise HTTPException(409, "Đợt gửi không còn là nháp hoặc vừa được thay đổi — tải lại trang")

    @router.get("/new")
    def new(request: Request):
        return step1_page(request)

    @router.post("")
    def create(
        request: Request, user: CurrentUser,
        template_id: Annotated[int, Form()], name: Annotated[str, Form()] = "",
    ):
        engine = request.app.state.engine
        try:
            template = get_template(engine, template_id)
        except HTTPException:
            template = None
        if template is None or template["archived_at"] is not None:
            return step1_page(request, "Mẫu mail không tồn tại hoặc đã lưu trữ — chọn mẫu khác", 400)
        today = datetime.now(render.VN_TZ).strftime("%d/%m/%Y")
        values = {
            "name": name.strip() or f"{template['name']} – {today}",
            "template_id": template_id,
            "wizard_step": 2,
            "status": DRAFT,
            "env": request.app.state.settings.app_env,
            "created_by": user,
        }
        with engine.begin() as c:
            new_id = c.execute(table.insert().values(**values).returning(table.c.id)).scalar_one()
        return RedirectResponse(f"/campaigns/{new_id}", status_code=303)

    @router.get("/{campaign_id:int}")
    def show(request: Request, campaign_id: int):
        campaign = get_campaign(request.app.state.engine, campaign_id)
        # Mở lại nháp → đúng bước đang làm. Các bước sau bước 2 thêm ở #8–#11.
        return step2_page(request, campaign)

    def save_course(request: Request, campaign: dict, course_id: int, *conditions):
        client = request.app.state.moodle
        if client is None:
            return step2_page(request, campaign, moodle.NOT_CONFIGURED, 503)
        try:
            course = client.course(course_id)
        except moodle.MoodleError as e:
            return step2_page(request, campaign, str(e), 502)
        if course is None:
            return step2_page(request, campaign, "Không tìm thấy khoá học (đã xoá hoặc đang ẩn trên Moodle)", 400)
        # Lỗi tải ảnh không chặn việc chọn khoá: course_image_url rỗng, trang ghi chú lỗi.
        image_url, image_error = course_images.store_course_image(
            client, course, request.app.state.images_dir, request.app.state.settings.app_base_url
        )
        snapshot = moodle.course_snapshot(course, image_url)
        if image_error:  # thông báo một lần, không lưu vào dữ liệu khoá học đã chốt
            request.session["flash_error"] = f"Không tải được ảnh khoá học: {image_error} — biến course_image_url sẽ rỗng."
        update_draft(request, campaign["id"], *conditions, course_id=course.id, course_snapshot=snapshot)
        return RedirectResponse(f"/campaigns/{campaign['id']}", status_code=303)

    @router.post("/{campaign_id:int}/course")
    def choose_course(request: Request, campaign_id: int, course_id: Annotated[int, Form()]):
        return save_course(request, draft_or_409(request, campaign_id), course_id)

    @router.post("/{campaign_id:int}/course/refresh")
    def refresh_course(request: Request, campaign_id: int):
        """Nút "Lấy lại dữ liệu từ Moodle": bỏ cache, chụp lại khoá đã chọn."""
        campaign = draft_or_409(request, campaign_id)
        if campaign["course_id"] is None:
            return RedirectResponse(f"/campaigns/{campaign_id}", status_code=303)
        if request.app.state.moodle is not None:
            request.app.state.moodle.refresh()
        # Chỉ ghi nếu người dùng chưa chọn khoá khác trong lúc chờ Moodle.
        return save_course(request, campaign, campaign["course_id"], table.c.course_id == campaign["course_id"])

    @router.post("/{campaign_id:int}/delete")
    def delete(request: Request, campaign_id: int):
        draft_or_409(request, campaign_id)
        with request.app.state.engine.begin() as c:  # nháp: xoá thật (SPEC 4.2); chỉ xoá nếu vẫn là nháp
            result = c.execute(table.delete().where(table.c.id == campaign_id, table.c.status == DRAFT))
        if result.rowcount == 0:
            raise HTTPException(409, "Đợt gửi không còn là nháp")
        return RedirectResponse("/campaigns", status_code=303)

    return router
