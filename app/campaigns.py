"""Đợt gửi — wizard tạo đợt gửi nháp (SPEC mục 4.2): bước 1 mẫu mail, bước 2 khoá học, bước 3 người nhận, bước 4 map biến."""

from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Form, HTTPException, Request
from starlette.datastructures import UploadFile
from fastapi.responses import RedirectResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy import Engine, case, func, null, select

from app import course_images, mapping, moodle, recipients, render
from app.auth import CurrentUser
from app.db import campaign_rows as campaign_rows_table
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


def install(app, templates: Jinja2Templates) -> None:
    app.state.pending_uploads = recipients.PendingUploads()
    app.include_router(build_router(templates))


def rows_summary(engine: Engine, campaign_id: int, preview_size: int = 5) -> tuple[int, list]:
    """(số dòng người nhận đã upload, vài dòng đầu để xem trước)."""
    rows = campaign_rows_table
    with engine.connect() as c:
        count = c.execute(select(func.count()).where(rows.c.campaign_id == campaign_id)).scalar_one()
        preview = c.execute(
            select(rows.c.row_number, rows.c.data).where(rows.c.campaign_id == campaign_id)
            .order_by(rows.c.row_number).limit(preview_size)
        ).all()
    return count, preview


def mapping_inputs(template: dict, campaign: dict) -> tuple[list[str], list[str], list[str]]:
    """(biến cần map, cột Excel, trường khoá học) cho bước 4."""
    variables = render.find_variables(template["subject"], template["html"]) - mapping.SYSTEM_VARIABLES
    snapshot = campaign["course_snapshot"]
    return sorted(variables), campaign["upload_columns"] or [], sorted(snapshot["fields"]) if snapshot else []


def build_router(templates: Jinja2Templates) -> APIRouter:
    router = APIRouter(prefix="/campaigns")
    table = campaigns_table

    def draft_or_409(request: Request, campaign_id: int) -> dict:
        campaign = get_campaign(request.app.state.engine, campaign_id)
        if campaign["status"] != DRAFT:
            raise HTTPException(409, "Đợt gửi không còn là nháp")
        return campaign

    def draft_page(request: Request, campaign: dict, step: int | None = None, *, error: str | None = None,
                   status: int = 200, sheet_choice: dict | None = None, mapping_form: dict | None = None):
        """Trang nháp: các bước đã làm + bước đang làm (mặc định là wizard_step)."""
        engine = request.app.state.engine
        template = get_template(engine, campaign["template_id"])
        snapshot = campaign["course_snapshot"]
        step = min(step or campaign["wizard_step"], campaign["wizard_step"])
        row_count, preview = rows_summary(engine, campaign["id"])
        choice = request.session.get("sheet_choice")
        if sheet_choice is None and choice and choice["campaign_id"] == campaign["id"]:
            pending = request.app.state.pending_uploads.get(choice["token"], campaign["id"])
            if pending is not None:
                sheet_choice = {"token": choice["token"], "filename": pending.filename, "sheets": pending.sheets}
                step = 3
        variables, course_fields = [], []
        if campaign["wizard_step"] >= 4:
            variables, columns, course_fields = mapping_inputs(template, campaign)
            if mapping_form is None:  # đợt gửi đã map thì dùng lại, chưa thì lấy bảng map lần trước của mẫu mail
                mapping_form = mapping.suggest(variables, columns, course_fields,
                                               campaign["mapping"] or template["last_mapping"])
        context = {
            "campaign": campaign,
            "variables": variables,
            "course_fields": course_fields,
            "mapping": mapping_form,
            "template": template,
            "step": step,
            "course": moodle.snapshot_values(snapshot) if snapshot else None,
            "moodle_ready": request.app.state.moodle is not None,
            "not_configured": moodle.NOT_CONFIGURED,
            "error": error or request.session.pop("flash_error", None),
            "row_count": row_count,
            "preview": preview,
            "sheet_choice": sheet_choice,
            "limits": {"rows": recipients.MAX_ROWS_TEXT, "size": recipients.MAX_BYTES_TEXT,
                       "pending": recipients.PENDING_MINUTES_TEXT},
        }
        return templates.TemplateResponse(request, "campaign_draft.html", context, status_code=status)

    @router.get("")
    def index(request: Request):
        return templates.TemplateResponse(request, "campaign_list.html", {"drafts": list_drafts(request.app.state.engine)})

    def step1_page(request: Request, error: str | None = None, status: int = 200):
        context = {"mail_templates": list_templates(request.app.state.engine), "error": error}
        return templates.TemplateResponse(request, "campaign_new.html", context, status_code=status)

    def update_draft(request: Request, campaign_id: int, *conditions, conn=None, **values) -> None:
        """Chỉ sửa khi vẫn là nháp — kiểm tra và ghi trong cùng một câu lệnh, tránh ghi đè đợt gửi vừa được bấm gửi.

        Truyền `conn` để chạy trong transaction có sẵn.
        """
        statement = table.update().where(table.c.id == campaign_id, table.c.status == DRAFT, *conditions).values(**values)
        if conn is None:
            with request.app.state.engine.begin() as c:
                result = c.execute(statement)
        else:
            result = conn.execute(statement)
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
    def show(request: Request, campaign_id: int, step: int | None = None):
        """Mở lại nháp → đúng bước đang làm; `?step=` để quay lại bước trước."""
        return draft_page(request, get_campaign(request.app.state.engine, campaign_id), step)

    def save_course(request: Request, campaign: dict, course_id: int, *conditions):
        client = request.app.state.moodle
        if client is None:
            return draft_page(request, campaign, 2, error=moodle.NOT_CONFIGURED, status=503)
        try:
            course = client.course(course_id)
        except moodle.MoodleError as e:
            return draft_page(request, campaign, 2, error=str(e), status=502)
        if course is None:
            return draft_page(request, campaign, 2, error="Không tìm thấy khoá học (đã xoá hoặc đang ẩn trên Moodle)", status=400)
        # Lỗi tải ảnh không chặn việc chọn khoá: course_image_url rỗng, trang ghi chú lỗi.
        image_url, image_error = course_images.store_course_image(
            client, course, request.app.state.images_dir, request.app.state.settings.app_base_url
        )
        snapshot = moodle.course_snapshot(course, image_url)
        if image_error:  # thông báo một lần, không lưu vào dữ liệu khoá học đã chốt
            request.session["flash_error"] = f"Không tải được ảnh khoá học: {image_error} — biến course_image_url sẽ rỗng."
        update_draft(request, campaign["id"], *conditions, course_id=course.id, course_snapshot=snapshot,
                     wizard_step=func.greatest(table.c.wizard_step, 3))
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

    def save_upload(request: Request, campaign: dict, upload: recipients.Upload, filename: str):
        """Upload lại thì thay toàn bộ dòng cũ (SPEC 4.2 bước 3)."""
        rows = campaign_rows_table
        with request.app.state.engine.begin() as c:  # một transaction: thay dữ liệu cũ hoặc không đổi gì
            # File mới: bỏ bảng map cũ, phải map lại ở bước 4 — gợi ý lấy từ templates.last_mapping, cột nhớ theo tên.
            update_draft(request, campaign["id"], conn=c, mapping=null(),
                         wizard_step=case((table.c.wizard_step >= 3, 4), else_=table.c.wizard_step),
                         upload_name=filename, upload_sheet=upload.sheet, upload_columns=upload.columns)
            c.execute(rows.delete().where(rows.c.campaign_id == campaign["id"]))
            if upload.rows:
                c.execute(rows.insert(), [
                    {"campaign_id": campaign["id"], "row_number": n, "data": data} for n, data in upload.rows
                ])

    def back_to_step3(request: Request, campaign_id: int, error: str | None = None):
        """Post/Redirect/Get: lỗi đi qua session, F5 chỉ tải lại trang chứ không gửi lại file."""
        if error:
            request.session["flash_error"] = error
        return RedirectResponse(f"/campaigns/{campaign_id}", status_code=303)

    def read_and_save(request: Request, campaign: dict, filename: str, content: bytes, sheet: str | None = None):
        try:
            upload = recipients.read_recipient_file(filename, content, sheet)
        except recipients.SheetChoiceNeeded as e:
            token = request.app.state.pending_uploads.put(campaign["id"], filename, content, e.sheets)
            request.session["sheet_choice"] = {"campaign_id": campaign["id"], "token": token}
            return back_to_step3(request, campaign["id"])
        except recipients.UploadError as e:
            return back_to_step3(request, campaign["id"], str(e))
        save_upload(request, campaign, upload, filename)
        request.session.pop("sheet_choice", None)
        return back_to_step3(request, campaign["id"])

    @router.post("/{campaign_id:int}/upload")
    async def upload_file(request: Request, campaign_id: int):
        campaign = draft_or_409(request, campaign_id)
        # Chặn trước khi đọc form: file chỉ nằm trong RAM (recipients.py nâng ngưỡng spool), không ghi đĩa.
        size = int(request.headers.get("content-length") or 0)
        if not size or size > recipients.MAX_BYTES + 64 * 1024:
            return draft_page(request, campaign, 3, error=f"File lớn hơn {recipients.MAX_BYTES_TEXT}", status=413)
        form = await request.form(max_files=1, max_fields=5)
        file = form.get("file")
        if not isinstance(file, UploadFile):
            return back_to_step3(request, campaign_id, "Chưa chọn file")
        content = await file.read(recipients.MAX_BYTES + 1)
        return read_and_save(request, campaign, file.filename or "", content)

    @router.post("/{campaign_id:int}/upload/sheet")
    def choose_sheet(request: Request, campaign_id: int, token: Annotated[str, Form()], sheet: Annotated[str, Form()]):
        campaign = draft_or_409(request, campaign_id)
        pending = request.app.state.pending_uploads.get(token, campaign_id)
        if pending is None:
            request.session.pop("sheet_choice", None)
            return back_to_step3(request, campaign_id,
                                 f"File đã hết hạn chọn sheet ({recipients.PENDING_MINUTES_TEXT}) — upload lại")
        try:
            upload = recipients.read_recipient_file(pending.filename, pending.content, sheet)
        except recipients.UploadError as e:  # giữ file: người dùng chọn sheet khác được
            return back_to_step3(request, campaign_id, str(e))
        save_upload(request, campaign, upload, pending.filename)
        request.app.state.pending_uploads.discard(token)  # lưu xong mới bỏ file khỏi RAM
        request.session.pop("sheet_choice", None)
        return back_to_step3(request, campaign_id)

    @router.post("/{campaign_id:int}/mapping")
    async def save_mapping(request: Request, campaign_id: int):
        """Lưu bảng map vào đợt gửi và vào mẫu mail (templates.last_mapping) để lần sau dùng lại."""
        campaign = draft_or_409(request, campaign_id)
        if campaign["wizard_step"] < 4:
            return RedirectResponse(f"/campaigns/{campaign_id}", status_code=303)
        engine = request.app.state.engine
        template = get_template(engine, campaign["template_id"])
        result, errors = mapping.from_form(await request.form(), *mapping_inputs(template, campaign))
        if errors:
            return draft_page(request, campaign, 4, error="; ".join(errors), status=400, mapping_form=result)
        with engine.begin() as c:
            update_draft(request, campaign_id, conn=c, mapping=result, wizard_step=func.greatest(table.c.wizard_step, 5))
            c.execute(mail_templates_table.update().where(mail_templates_table.c.id == template["id"])
                      .values(last_mapping=result))
        return RedirectResponse(f"/campaigns/{campaign_id}", status_code=303)

    @router.post("/{campaign_id:int}/delete")
    def delete(request: Request, campaign_id: int):
        draft_or_409(request, campaign_id)
        with request.app.state.engine.begin() as c:  # nháp: xoá thật (SPEC 4.2); chỉ xoá nếu vẫn là nháp
            result = c.execute(table.delete().where(table.c.id == campaign_id, table.c.status == DRAFT))
        if result.rowcount == 0:
            raise HTTPException(409, "Đợt gửi không còn là nháp")
        return RedirectResponse("/campaigns", status_code=303)

    return router
