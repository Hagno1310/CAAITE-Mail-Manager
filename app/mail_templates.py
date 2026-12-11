"""Mẫu mail: tạo, sửa, lưu trữ, kiểm tra khi lưu, xem trước (SPEC mục 4.1)."""

import re
from dataclasses import asdict, dataclass, field
from html.parser import HTMLParser
from typing import Annotated

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import RedirectResponse
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel
from sqlalchemy import Engine, func, select

from app import email_layout, mapping, render
from app.auth import CurrentUser
from app.db import templates as mail_templates_table

DATA_URI_LIMIT = 10 * 1024
CSS_URL = re.compile(r"""url\(\s*["']?([^"')]+)""", re.IGNORECASE)


@dataclass
class TemplateCheck:
    variables: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)  # chặn lưu
    warnings: list[str] = field(default_factory=list)  # vẫn cho lưu


class _ImageRefs(HTMLParser):
    """Gom đường dẫn ảnh: src, srcset, background=, và url() trong style/<style>."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.refs: list[str] = []
        self.in_style = False

    def handle_starttag(self, tag, attrs):
        if tag == "style":
            self.in_style = True
        for name, value in attrs:
            if not value:
                continue
            if name in ("src", "background"):
                self.refs.append(value)
            elif name == "srcset":
                self.refs += [part.split()[0] for part in value.split(",") if part.strip()]
            elif name == "style":
                self.refs += CSS_URL.findall(value)

    def handle_endtag(self, tag):
        if tag == "style":
            self.in_style = False

    def handle_data(self, data):
        if self.in_style:
            self.refs += CSS_URL.findall(data)


def _image_warning(ref: str) -> str | None:
    ref = "".join(ref.split())  # base64 có thể bị xuống dòng
    lower = ref.lower()
    if ref.startswith("{{") or lower.startswith(("http://", "https://", "//")):
        return None
    if lower.startswith("data:"):
        size_kb = len(ref) // 1024
        return f"Ảnh nhúng data: {size_kb} KB — mail nặng, dễ vào spam. Nên dùng URL https://" if len(ref) > DATA_URI_LIMIT else None
    if lower.startswith("file:"):
        return f"Ảnh '{ref[:60]}' là file trên máy, người nhận không xem được. Dùng URL https://"
    if lower.startswith("cid:"):
        return f"Ảnh '{ref[:60]}' cần file đính kèm, tool không gửi đính kèm. Dùng URL https://"
    return f"Ảnh '{ref[:60]}' dùng đường dẫn tương đối, người nhận không xem được. Dùng URL https://"


def check_template(subject: str, html: str) -> TemplateCheck:
    check = TemplateCheck()
    try:
        variables = render.find_variables(subject, html)
    except render.TemplateError as e:
        check.errors.append(str(e))
    else:
        check.variables = sorted(variables)
        if "unsubscribe_url" not in variables:
            check.errors.append("Mẫu mail phải có link huỷ đăng ký {{unsubscribe_url}}")
    parser = _ImageRefs()
    parser.feed(html)
    parser.close()
    for ref in dict.fromkeys(r.strip() for r in parser.refs):  # bỏ trùng, giữ thứ tự
        if warning := _image_warning(ref):
            check.warnings.append(warning)
    return check


def list_templates(engine: Engine, archived: bool = False) -> list[dict]:
    """Mẫu mail mới sửa lên đầu. Mặc định chỉ mẫu đang dùng (danh sách chọn ở bước 1 đợt gửi)."""
    table = mail_templates_table
    query = select(table).where(table.c.archived_at.is_not(None) if archived else table.c.archived_at.is_(None))
    with engine.connect() as c:
        return [dict(r._mapping) for r in c.execute(query.order_by(table.c.updated_at.desc()))]


def get_template(engine: Engine, template_id: int) -> dict:
    with engine.connect() as c:
        row = c.execute(select(mail_templates_table).where(mail_templates_table.c.id == template_id)).first()
    if row is None:
        raise HTTPException(404, "Không tìm thấy mẫu mail")
    return dict(row._mapping)


@dataclass
class TemplateForm:
    """Dữ liệu form tạo/sửa mẫu mail. File upload (nếu có) thay cho HTML dán vào."""

    values: dict
    upload_error: str | None = None


async def read_template_form(
    request: Request,
    name: Annotated[str, Form()] = "", subject: Annotated[str, Form()] = "", html: Annotated[str, Form()] = "",
    file: Annotated[UploadFile | None, File()] = None, kind: Annotated[str, Form()] = "html",
) -> TemplateForm:
    """`kind=layout`: mẫu bố cục chuẩn — HTML dựng từ các ô `layout_*` (#24); còn lại: HTML tự viết."""
    upload_error, layout = None, None
    if kind == "layout":
        form = await request.form()
        layout = {k: str(form.get(f"layout_{k}", "")).strip() for k in email_layout.TEXT_FIELDS}
        layout.update({k: form.get(f"layout_{k}") == "1" for k in email_layout.SWITCHES})
        html = email_layout.build_html(layout, request.app.state.settings.app_base_url)
    elif file is not None and file.filename:
        try:
            html = (await file.read()).decode("utf-8-sig")
        except UnicodeDecodeError:
            upload_error = "File HTML phải mã hoá UTF-8 (khi lưu file, chọn UTF-8)"
    return TemplateForm({"name": name.strip(), "subject": subject.strip(), "html": html, "layout": layout}, upload_error)


# Dữ liệu mẫu cho xem trước: người dùng non-tech thấy mail "thật", không thấy «ten_bien».
SAMPLE = {
    "ho_ten": "Nguyễn Văn An", "ten": "An", "course_fullname": "Học máy cơ bản", "ten_khoa": "Học máy cơ bản",
    "course_shortname": "ML101", "course_startdate": "02/03/2027", "course_enddate": "24/04/2027",
    "course_category": "Trí tuệ nhân tạo", "course_url": "#",
    "course_summary": "Khoá học nhập môn học máy: hồi quy, phân loại, đánh giá mô hình — có bài tập thực hành.",
    "course_image_url": "data:image/svg+xml;utf8," + "<svg xmlns='http://www.w3.org/2000/svg' width='600' height='240'>"
    "<rect width='100%' height='100%' fill='%23e8eefa'/><text x='50%' y='50%' text-anchor='middle' dominant-baseline='middle' "
    "font-family='Arial' font-size='22' fill='%230f47ad'>Ảnh khoá học</text></svg>",
}


def sample_value(name: str) -> str:
    return SAMPLE.get(name) or f"«{mapping.label(name)}»"


def sample_subject(subject: str) -> str:
    """Tiêu đề với dữ liệu mẫu cho danh sách (không hiện mã {{...}}); lỗi thì trả nguyên văn."""
    try:
        names = render.find_variables(subject, "")
        return render.render_mail(subject, "", {n: sample_value(n) for n in names}, unsubscribe_url="#").subject
    except (render.TemplateError, render.MissingValues):
        return subject


def make_preview(subject: str, html: str, layout: dict | None, base_url: str) -> dict:
    """Mail mẫu (tiêu đề, HTML) + kết quả kiểm tra. Mẫu lỗi thì trả HTML gốc kèm lỗi."""
    if layout is not None:
        html = email_layout.build_html({**email_layout.DEFAULTS, **layout}, base_url)
    check = check_template(subject, html)
    if not check.errors:
        mail = render.render_mail(subject, html, {v: sample_value(v) for v in check.variables}, unsubscribe_url="#")
        subject, html = mail.subject, mail.html
    return {"subject": subject, "html": html, **asdict(check)}


TemplateFormData = Annotated[TemplateForm, Depends(read_template_form)]


def build_router(templates: Jinja2Templates) -> APIRouter:
    router = APIRouter(prefix="/templates")
    table = mail_templates_table

    def form_page(request: Request, values: dict, check: TemplateCheck, status: int = 200):
        preview = make_preview(values["subject"], values["html"], values.get("layout"),
                               request.app.state.settings.app_base_url)
        context = {"tpl": values, "check": check, "preview_html": preview["html"]}
        return templates.TemplateResponse(request, "mail_template_form.html", context, status_code=status)

    def validate(form: TemplateForm) -> TemplateCheck:
        check = check_template(form.values["subject"], form.values["html"])
        if not form.values["name"]:
            check.errors.insert(0, "Cần đặt tên cho mẫu mail")
        if form.upload_error:
            check.errors.insert(0, form.upload_error)
        return check

    @router.get("")
    def index(request: Request, archived: bool = False):
        rows = list_templates(request.app.state.engine, archived=archived)
        return templates.TemplateResponse(request, "mail_template_list.html", {"rows": rows, "archived": archived})

    @router.get("/new")
    def new(request: Request, kind: str = "layout"):
        """Mẫu mới mặc định là bố cục chuẩn; `?kind=html` để tự viết HTML."""
        layout = dict(email_layout.DEFAULTS) if kind != "html" else None
        return form_page(request, {"name": "", "subject": "", "html": "", "layout": layout}, TemplateCheck())

    class PreviewIn(BaseModel):
        subject: str = ""
        html: str = ""
        layout: dict | None = None

    @router.post("/preview")
    def preview(request: Request, body: PreviewIn):
        """Xem trước với dữ liệu mẫu (tên, khoá học giả)."""
        return make_preview(body.subject, body.html, body.layout, request.app.state.settings.app_base_url)

    @router.post("")
    def create(request: Request, user: CurrentUser, form: TemplateFormData):
        check = validate(form)
        if check.errors:
            return form_page(request, form.values, check, 400)
        with request.app.state.engine.begin() as c:
            new_id = c.execute(table.insert().values(**form.values, created_by=user).returning(table.c.id)).scalar_one()
        return RedirectResponse(f"/templates/{new_id}", status_code=303)

    # `:int` để id không phải số trả 404 thay vì 422.
    @router.get("/{template_id:int}")
    def edit(request: Request, template_id: int):
        values = get_template(request.app.state.engine, template_id)
        return form_page(request, values, validate(TemplateForm(values)))

    @router.post("/{template_id:int}")
    def save(request: Request, template_id: int, form: TemplateFormData):
        current = get_template(request.app.state.engine, template_id)
        check = validate(form)
        if check.errors:
            return form_page(request, {**current, **form.values}, check, 400)
        # Không khoá: bản lưu sau ghi đè bản trước (SPEC 4.1)
        with request.app.state.engine.begin() as c:
            c.execute(table.update().where(table.c.id == template_id).values(**form.values, updated_at=func.now()))
        return RedirectResponse(f"/templates/{template_id}", status_code=303)

    def set_archived(request: Request, template_id: int, archived: bool):
        with request.app.state.engine.begin() as c:
            result = c.execute(
                table.update().where(table.c.id == template_id).values(archived_at=func.now() if archived else None)
            )
        if result.rowcount == 0:
            raise HTTPException(404, "Không tìm thấy mẫu mail")
        return RedirectResponse("/templates", status_code=303)

    @router.post("/{template_id:int}/archive")
    def archive(request: Request, template_id: int):
        return set_archived(request, template_id, True)

    @router.post("/{template_id:int}/restore")
    def restore(request: Request, template_id: int):
        return set_archived(request, template_id, False)

    return router
