"""Đợt gửi — wizard tạo đợt gửi nháp (SPEC mục 4.2): bước 1 mẫu mail, bước 2 khoá học, bước 3 người nhận, bước 4 map biến,
bước 5 kiểm tra danh sách người nhận,
bước 6 xem trước, gửi thử, xác nhận gửi."""

import hashlib
import json
import re
import smtplib
from contextlib import contextmanager
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Form, HTTPException, Query, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import RedirectResponse, Response
from fastapi.templating import Jinja2Templates
from sqlalchemy import (
    ARRAY,
    BindParameter,
    Engine,
    Text,
    any_,
    bindparam,
    case,
    func,
    null,
    select,
)
from starlette.datastructures import UploadFile

from app import (
    auth,
    checks,
    course_images,
    mailer,
    mapping,
    moodle,
    recipients,
    render,
    unsubscribe,
)
from app.auth import CurrentUser
from app.db import campaign_recipients as recipients_table
from app.db import campaign_rows as campaign_rows_table
from app.db import campaigns as campaigns_table
from app.db import suppressions as suppressions_table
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


RECIPIENT_STATUS_LABELS = {
    "pending": "Chờ gửi", "sending": "Đang gửi", "sent": "Đã gửi", "failed": "Lỗi", "skipped": "Bỏ qua",
    "cancelled": "Đã huỷ", "bounced": "Địa chỉ hỏng", "complained": "Báo spam",
}


def explain_error(raw: str | None) -> str:
    """Lỗi gửi mail (nguyên văn SMTP, tiếng Anh) → một câu tiếng Việt người dùng hiểu được; nguyên văn vẫn hiện bên dưới."""
    text = (raw or "").lower()
    rules = [
        ("dev mode", "Bỏ qua ở chế độ dev (chỉ gửi vài mail đầu để thử)"),
        ("không nhận mail nữa", "Người này đã huỷ nhận mail / địa chỉ hỏng — không gửi"),
        ("not verified", "Địa chỉ chưa được xác minh trên Amazon SES (tài khoản còn ở chế độ thử) — báo quản trị nâng cấp tài khoản SES; gửi lại sẽ không được"),
        ("blacklist", "Máy chủ nhận chặn mail (địa chỉ hoặc tên miền bị đưa vào danh sách đen)"),
        ("5.1.1", "Địa chỉ email không tồn tại"),
        ("user unknown", "Địa chỉ email không tồn tại"),
        ("mailbox full", "Hộp thư người nhận đã đầy"),
        ("throttl", "Gửi quá nhanh, máy chủ yêu cầu chậm lại"),
        ("disconnected", "Mất kết nối tới máy chủ gửi mail"),
        ("timed out", "Máy chủ gửi mail không phản hồi kịp"),
        ("thiếu", "Mail thiếu nội dung cho một chỗ trống"),
    ]
    for needle, message in rules:
        if needle in text:
            return message
    if text[:1] == "4":
        return "Lỗi tạm thời ở máy chủ nhận, đã thử gửi lại nhưng không được"
    if text[:1] == "5":
        return "Máy chủ nhận từ chối mail"
    return "Không gửi được mail" if text else ""


def list_launched(engine: Engine) -> list[dict]:
    """Đợt gửi đã bấm gửi, mới nhất trước, kèm số bounce (SPEC 4.3)."""
    camp, tpl, r = campaigns_table, mail_templates_table, recipients_table
    def count(*statuses):  # đếm theo trạng thái người nhận: "đã gửi" chuyển sang "địa chỉ hỏng" thì không đếm trùng
        return (select(func.count()).where(r.c.campaign_id == camp.c.id, r.c.status.in_(statuses))
                .scalar_subquery())

    query = (
        select(camp, tpl.c.name.label("template_name"), count("bounced", "complained").label("bounced"),
               count("sent").label("delivered"))
        .select_from(camp.outerjoin(tpl, camp.c.template_id == tpl.c.id))
        .where(camp.c.status != DRAFT)
        .order_by(func.coalesce(camp.c.started_at, camp.c.scheduled_at, camp.c.created_at).desc())
    )
    with engine.connect() as c:
        return [dict(r._mapping) for r in c.execute(query)]


def status_counts(engine: Engine, campaign_id: int) -> dict[str, int]:
    r = recipients_table
    with engine.connect() as c:
        return dict(c.execute(select(r.c.status, func.count()).where(r.c.campaign_id == campaign_id)
                              .group_by(r.c.status)).all())


def install(app, templates: Jinja2Templates) -> None:
    app.state.pending_uploads = recipients.PendingUploads()
    app.state.smtp_factory = smtplib.SMTP  # test thay bằng SMTP giả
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
    """(biến cần map, cột Excel, trường khoá học có giá trị) cho bước 4."""
    variables = render.find_variables(template["subject"], template["html"]) - mapping.SYSTEM_VARIABLES
    snapshot = campaign["course_snapshot"]
    # Trường khoá học trống (chưa đặt ngày, ảnh tải lỗi…) không chọn được: render sẽ báo thiếu giá trị.
    course_fields = sorted(k for k, v in snapshot["fields"].items() if str(v).strip()) if snapshot else []
    return sorted(variables), campaign["upload_columns"] or [], course_fields


def email_array(emails) -> BindParameter:
    return bindparam(None, list(emails), type_=ARRAY(Text))


def check_recipients(conn, campaign: dict, mapping_: dict) -> tuple[checks.Report, dict[int, set[str]]]:
    """Bước 5: (báo cáo kiểm tra, {id đợt gửi trước: email đã `sent` mail về cùng khoá học})."""
    rows = campaign_rows_table
    data = conn.execute(select(rows.c.row_number, rows.c.data).where(rows.c.campaign_id == campaign["id"])
                        .order_by(rows.c.row_number)).all()
    emails = {d.get(mapping_["email_column"], "").strip().lower() for _, d in data}
    sup = suppressions_table
    # Một tham số mảng thay vì IN (...) 10.000 tham số (Postgres giới hạn 65.535 tham số mỗi câu lệnh).
    suppressed = set(conn.execute(select(sup.c.email).where(sup.c.email == any_(email_array(emails)))).scalars())
    tpl = mail_templates_table
    subject, html = conn.execute(select(tpl.c.subject, tpl.c.html).where(tpl.c.id == campaign["template_id"])).one()
    current = render.find_variables(subject, html)  # biến đã bỏ khỏi mẫu mail không còn bắt buộc có dữ liệu
    mapping_ = {**mapping_, "variables": {v: m for v, m in mapping_["variables"].items() if v in current}}
    report = checks.check_rows(data, mapping_, suppressed)
    report.skip_missing = bool(campaign.get("skip_missing"))
    already: dict[int, set[str]] = {}
    if campaign["course_id"] is not None and report.valid:
        r, camp = recipients_table, campaigns_table
        # Cùng môi trường: đợt gửi dev chỉ tới DEV_MAIL_REDIRECT, không tính là đã gửi thật.
        query = (select(r.c.campaign_id, r.c.email).join(camp, camp.c.id == r.c.campaign_id)
                 .where(camp.c.course_id == campaign["course_id"], camp.c.id != campaign["id"],
                        camp.c.env == campaign["env"], r.c.status == "sent",
                        r.c.email == any_(email_array([rec.email for rec in report.valid]))))
        for cid, email in conn.execute(query):
            already.setdefault(cid, set()).add(email)
    return report, already


def recipient_statuses(report: checks.Report, already: dict[int, set[str]], skip_sent: bool) -> dict[str, str]:
    """Người nhận cần có: email → `pending`, hoặc `skipped` nếu tick "Bỏ qua" và đã được gửi mail về khoá này."""
    skip = set().union(*already.values()) if skip_sent else set()
    return {rec.email: "skipped" if rec.email in skip else "pending" for rec in report.valid}


def stored_statuses(conn, campaign_id: int) -> dict[str, str]:
    r = recipients_table
    return dict(conn.execute(select(r.c.email, r.c.status).where(r.c.campaign_id == campaign_id)).all())


def save_recipients(conn, campaign_id: int, skip_sent: bool | None = None) -> checks.Report:
    """Chạy lại kiểm tra rồi thay toàn bộ người nhận của nháp bằng các dòng hợp lệ.

    Gọi trong transaction, sau update_draft (đã khoá dòng nháp) — đọc lại đợt gửi để không dùng bảng map/khoá học cũ.
    `skip_sent=None`: giữ lựa chọn "Bỏ qua những người này" đang có.
    """
    campaign = conn.execute(select(campaigns_table).where(campaigns_table.c.id == campaign_id)).mappings().one()
    if skip_sent is None:
        skip_sent = "skipped" in stored_statuses(conn, campaign_id).values()
    report, already = check_recipients(conn, campaign, campaign["mapping"])
    statuses = recipient_statuses(report, already, skip_sent)
    r = recipients_table
    conn.execute(r.delete().where(r.c.campaign_id == campaign_id))
    if report.valid:
        conn.execute(r.insert(), [
            {"campaign_id": campaign_id, "email": rec.email, "row_number": rec.row_number, "data": rec.data,
             "status": statuses[rec.email]}
            for rec in report.valid
        ])
    return report


def mapping_gaps(engine: Engine, campaign: dict) -> list[str]:
    """Bảng map đã lưu còn dùng được với mẫu mail, file và khoá học hiện tại không (rỗng = dùng được)."""
    if not campaign["mapping"]:
        return ["Chưa ghép thông tin (bước 4)"]
    return mapping.gaps(campaign["mapping"], *mapping_inputs(get_template(engine, campaign["template_id"]), campaign))


def render_recipient(template: dict, campaign: dict, data: dict, unsubscribe_url: str) -> render.RenderedMail:
    """Mail của một người nhận — một chỗ duy nhất cho xem trước, gửi thử và gửi thật (mail gửi đi giống hệt bản xem trước).

    `template` cần `subject`, `html` (lúc gửi thật: bản chụp). Lỗi: render.MissingValues / render.TemplateError.
    """
    values = mapping.values_for(campaign["mapping"], moodle.snapshot_values(campaign["course_snapshot"]), data)
    return render.render_mail(template["subject"], template["html"], values, unsubscribe_url)


def preview_recipient(engine: Engine, campaign: dict, template: dict, settings, position: int) -> dict:
    """Bước 6: mail của người nhận `pending` ở vị trí `position` (1-based, xếp theo dòng Excel)."""
    r = recipients_table
    pending = (r.c.campaign_id == campaign["id"], r.c.status == "pending")
    with engine.connect() as c:
        total = c.execute(select(func.count()).where(*pending)).scalar_one()
        position = min(max(position, 1), total)
        rec = c.execute(select(r.c.email, r.c.row_number, r.c.data).where(*pending)
                        .order_by(r.c.row_number).offset(position - 1).limit(1)).first() if total else None
    if rec is None:  # không còn ai (hoặc vừa "Kiểm tra lại" ở tab khác giữa hai câu lệnh)
        return {"total": 0}
    result = {"position": position, "total": total, "email": rec.email, "row_number": rec.row_number,
              "data": rec.data, "mail": None, "error": None}
    try:
        result["mail"] = render_recipient(template, campaign, rec.data,
                                          unsubscribe.url_for(settings.app_base_url, rec.email, settings.secret_key))
    except render.MissingValues as e:
        result["error"] = "Thiếu nội dung cho: " + ", ".join(mapping.label(n) for n in sorted(e.names))
    except render.TemplateError as e:
        result["error"] = str(e)
    return result


def content_hash(conn, campaign: dict, template: dict) -> str:
    """`test_hash`: tiêu đề, HTML, bảng map, khoá học đã chốt, danh sách người nhận (kèm trạng thái, dữ liệu).

    Đổi bất kỳ thứ gì trong đó → lần gửi thử hết hiệu lực (SPEC mục 4.2 — Bước 6).
    """
    r = recipients_table
    people = conn.execute(select(r.c.email, r.c.status, r.c.data).where(r.c.campaign_id == campaign["id"])
                          .order_by(r.c.row_number)).all()
    payload = [template["subject"], template["html"], campaign["mapping"], campaign["course_snapshot"],
               [list(p) for p in people]]
    return hashlib.sha256(json.dumps(payload, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


MAX_TEST_ADDRESSES = 3


def parse_test_addresses(text: str) -> list[str] | None:
    """1–3 email cách nhau bởi dấu phẩy/khoảng trắng → danh sách chữ thường; sai thì None."""
    addresses = list(dict.fromkeys(a.lower() for a in re.split(r"[\s,;]+", text) if a))
    if not 1 <= len(addresses) <= MAX_TEST_ADDRESSES or not all(checks.EMAIL.fullmatch(a) for a in addresses):
        return None
    return addresses


SAMPLE_ROWS = [["Email", "Họ và tên", "Lớp"],
               ["sv.nguyenvana@stu.ptit.edu.vn", "Nguyễn Văn A", "D21CQCN01"],
               ["sv.tranthib@stu.ptit.edu.vn", "Trần Thị B", "D22CQAT02"]]


def sample_xlsx() -> bytes:
    """File Excel mẫu cho bước 3: dòng đầu là tên cột, có cột Email."""
    import io

    from openpyxl import Workbook
    wb = Workbook()
    ws = wb.active
    ws.title = "Người nhận"
    for row in SAMPLE_ROWS:
        ws.append(row)
    for col, width in zip("ABC", (34, 22, 14)):
        ws.column_dimensions[col].width = width
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def build_router(templates: Jinja2Templates) -> APIRouter:
    router = APIRouter(prefix="/campaigns")
    table = campaigns_table

    @router.get("/sample.xlsx")
    def sample_file():
        return Response(sample_xlsx(), media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                        headers={"Content-Disposition": "attachment; filename=\"danh-sach-nguoi-nhan-mau.xlsx\""})

    def draft_or_409(request: Request, campaign_id: int) -> dict:
        campaign = get_campaign(request.app.state.engine, campaign_id)
        if campaign["status"] != DRAFT:
            raise HTTPException(409, "Đợt gửi không còn là nháp")
        return campaign

    def draft_page(request: Request, campaign: dict, step: int | None = None, *, error: str | None = None,
                   status: int = 200, sheet_choice: dict | None = None, mapping_form: dict | None = None,
                   preview_index: int = 1):
        """Trang nháp: mỗi màn một bước (SPEC 4.2, 7 bước). `step` = bước muốn xem, mặc định bước xa nhất đã tới.

        Bước đã tới: wizard_step (2–5, lưu trong DB); 6 khi bước 5 đạt; 7 khi đã gửi thử và nội dung chưa đổi.
        """
        engine = request.app.state.engine
        template = get_template(engine, campaign["template_id"])
        snapshot = campaign["course_snapshot"]
        reached = campaign["wizard_step"]
        row_count, preview = rows_summary(engine, campaign["id"])
        choice = request.session.get("sheet_choice")
        if sheet_choice is None and choice and choice["campaign_id"] == campaign["id"]:
            pending = request.app.state.pending_uploads.get(choice["token"], campaign["id"])
            if pending is not None:
                sheet_choice = {"token": choice["token"], "filename": pending.filename, "sheets": pending.sheets}
                step, reached = 3, max(reached, 3)
        variables, columns, course_fields = [], [], []
        if campaign["wizard_step"] >= 4:
            variables, columns, course_fields = mapping_inputs(template, campaign)
            if mapping_form is None:  # đợt gửi đã map thì dùng lại, chưa thì lấy bảng map lần trước của mẫu mail
                mapping_form = mapping.suggest(variables, columns, course_fields,
                                               campaign["mapping"] or template["last_mapping"])
        report, already_sent, skip_sent, out_of_date = None, [], False, False
        gaps = mapping.gaps(campaign["mapping"], variables, columns, course_fields) \
            if campaign["wizard_step"] >= 5 and campaign["mapping"] else []
        if gaps:  # mẫu mail / khoá học / file đổi sau khi ghép → về bước 4
            error = error or "Mẫu mail, khoá học hoặc file người nhận đã đổi — ghép lại thông tin: " + "; ".join(gaps)
            reached = min(reached, 4)
        elif campaign["wizard_step"] >= 5 and campaign["mapping"]:
            with engine.connect() as c:
                report, already = check_recipients(c, campaign, campaign["mapping"])
                stored = stored_statuses(c, campaign["id"])
            already_sent = sorted((cid, len(emails)) for cid, emails in already.items())
            skip_sent = "skipped" in stored.values()
            # Danh sách chặn / lịch sử gửi đổi sau lần kiểm tra → người nhận đã lưu không còn khớp, phải kiểm tra lại.
            out_of_date = stored != recipient_statuses(report, already, skip_sent)
        test_stale = False
        if report and not report.blocked and not out_of_date:  # chỉ người nhận đã qua bước 5
            reached = 6
            if campaign["test_hash"]:
                with engine.connect() as c:
                    test_stale = content_hash(c, campaign, template) != campaign["test_hash"]
                if not test_stale:
                    reached = 7
        current = min(step or reached, reached)
        mail_preview = None
        if current in (6, 7):
            mail_preview = preview_recipient(engine, campaign, template, request.app.state.settings, preview_index)
        context = {
            "campaign": campaign,
            "report": report,
            "already_sent": already_sent,
            "skip_sent": skip_sent,
            "out_of_date": out_of_date,
            "mail_preview": mail_preview,
            "test_stale": test_stale,
            "user": auth.signed_in_email(request),
            "notice": request.session.pop("flash_notice", None),
            "variables": variables,
            "course_fields": course_fields,
            "mapping": mapping_form,
            "template": template,
            "current": current,
            "reached": reached,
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
    def index(request: Request, tab: str | None = None):
        """Tab "Đã gửi" (mặc định): đợt đã bấm gửi; tab "Nháp": đợt đang soạn.
        Chưa gửi đợt nào mà có nháp thì mở thẳng tab Nháp."""
        engine = request.app.state.engine
        drafts = list_drafts(engine)
        launched = list_launched(engine) if tab != "drafts" else []
        if tab is None and not launched and drafts:
            tab = "drafts"
        context = {"tab": "drafts" if tab == "drafts" else "sent", "drafts": drafts, "launched": launched}
        return templates.TemplateResponse(request, "campaign_list.html", context)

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
        today = datetime.now(render.VN_TZ).strftime("%d/%m/%Y %H:%M")  # có giờ: nhiều nháp cùng ngày vẫn phân biệt được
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
    def show(request: Request, campaign_id: int, step: int | None = None, i: int = 1,
             filter_status: Annotated[str | None, Query(alias="status")] = None):
        """Mở lại nháp → đúng bước đang làm; `?step=` để quay lại bước trước, `?i=` người nhận đang xem trước."""
        campaign = get_campaign(request.app.state.engine, campaign_id)
        if campaign["status"] != DRAFT:  # đã bấm gửi: trang theo dõi (SPEC 4.3)
            return status_page(request, campaign, filter_status, i)
        return draft_page(request, campaign, step, preview_index=i)

    PAGE_SIZE = 100

    def status_page(request: Request, campaign: dict, filter_status: str | None, i: int):
        engine, r = request.app.state.engine, recipients_table
        snapshot = campaign["course_snapshot"]
        where = [r.c.campaign_id == campaign["id"]]
        if filter_status in RECIPIENT_STATUS_LABELS:
            where.append(r.c.status == filter_status)
        with engine.connect() as c:
            people = c.execute(select(r.c.email, r.c.row_number, r.c.status, r.c.attempts, r.c.last_error, r.c.sent_at)
                               .where(*where).order_by(r.c.row_number).limit(PAGE_SIZE)).all()
            shown = c.execute(select(r.c.email, r.c.data).where(r.c.campaign_id == campaign["id"],
                                                                r.c.status.in_(("sent", "pending", "sending", "failed")))
                              .order_by(r.c.row_number).offset(max(i, 1) - 1).limit(1)).first()
        mail, mail_error = None, None
        if shown and campaign["subject_snapshot"]:  # xem lại mail từ bản chụp — đúng như đã/sẽ gửi
            settings = request.app.state.settings
            try:
                mail = render_recipient({"subject": campaign["subject_snapshot"], "html": campaign["html_snapshot"]},
                                        {"mapping": campaign["mapping_snapshot"], "course_snapshot": snapshot}, shown.data,
                                        unsubscribe.url_for(settings.app_base_url, shown.email, settings.secret_key))
            except (render.MissingValues, render.TemplateError) as e:
                mail_error = str(e)
        context = {
            "campaign": campaign, "course": moodle.snapshot_values(snapshot) if snapshot else None,
            "counts": status_counts(engine, campaign["id"]), "labels": RECIPIENT_STATUS_LABELS,
            "people": people, "filter_status": filter_status, "page_size": PAGE_SIZE,
            "mail": mail, "mail_error": mail_error, "mail_email": shown.email if shown else None, "mail_i": max(i, 1),
            "retention_days": request.app.state.settings.recipient_retention_days, "explain": explain_error,
        }
        return templates.TemplateResponse(request, "campaign_status.html", context)

    @router.get("/{campaign_id:int}/progress")
    def progress(request: Request, campaign_id: int):
        """Số liệu cho trang theo dõi tự cập nhật (polling)."""
        campaign = get_campaign(request.app.state.engine, campaign_id)
        return {"status": campaign["status"], "total": campaign["total"], "sent": campaign["sent"],
                "failed": campaign["failed"], "counts": status_counts(request.app.state.engine, campaign_id)}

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
            request.session["flash_error"] = f"Không tải được ảnh khoá học: {image_error} — mail sẽ không có ảnh khoá học."
        update_draft(request, campaign["id"], *conditions, course_id=course.id, course_snapshot=snapshot,
                     # Đã có file (tải lên lúc còn ở bước 2, vd. từ tab khác) thì đi tiếp được tới bước 4.
                     wizard_step=func.greatest(table.c.wizard_step,
                                               case((table.c.upload_name.is_not(None), 4), else_=3)))
        if campaign["course_id"] is not None:  # đổi khoá / lấy lại từ Moodle: ở lại bước 2, thấy ngay khoá mới
            request.session.setdefault("flash_notice", f"Đã cập nhật khoá học: {course.fields.get('course_fullname', '')}")
            return RedirectResponse(f"/campaigns/{campaign['id']}?step=2", status_code=303)
        return RedirectResponse(f"/campaigns/{campaign['id']}", status_code=303)

    @router.post("/{campaign_id:int}/course")
    def choose_course(request: Request, campaign_id: int, course_id: Annotated[int | None, Form()] = None):
        campaign = draft_or_409(request, campaign_id)
        if course_id is None:  # danh sách chưa tải xong / Moodle lỗi: báo trên trang thay vì trả JSON 422
            return draft_page(request, campaign, 2, error="Chưa chọn khoá học nào — chọn một khoá trong danh sách", status=400)
        return save_course(request, campaign, course_id)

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
            update_draft(request, campaign["id"], conn=c, mapping=null(), skip_missing=False,
                         wizard_step=case((table.c.wizard_step >= 3, 4), else_=table.c.wizard_step),
                         upload_name=filename, upload_sheet=upload.sheet, upload_columns=upload.columns)
            c.execute(rows.delete().where(rows.c.campaign_id == campaign["id"]))
            c.execute(recipients_table.delete().where(recipients_table.c.campaign_id == campaign["id"]))
            if upload.rows:
                c.execute(rows.insert(), [
                    {"campaign_id": campaign["id"], "row_number": n, "data": data} for n, data in upload.rows
                ])

    def back_to_step3(request: Request, campaign_id: int, error: str | None = None):
        """Post/Redirect/Get: lỗi đi qua session, F5 chỉ tải lại trang chứ không gửi lại file."""
        if error:
            request.session["flash_error"] = error
        return RedirectResponse(f"/campaigns/{campaign_id}" + ("?step=3" if error else ""), status_code=303)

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
        # Đọc Excel 10 MB mất vài giây: chạy ngoài event loop, không làm đứng app của người khác.
        return await run_in_threadpool(read_and_save, request, campaign, file.filename or "", content)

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

        def save():  # kiểm tra 10.000 dòng ~1 giây: chạy ngoài event loop
            with engine.begin() as c:
                update_draft(request, campaign_id, conn=c, mapping=result, skip_missing=False,
                             wizard_step=func.greatest(table.c.wizard_step, 5))
                c.execute(mail_templates_table.update().where(mail_templates_table.c.id == template["id"])
                          .values(last_mapping=result))
                save_recipients(c, campaign_id)  # SPEC: lưu map + chạy kiểm tra (bước 5)

        await run_in_threadpool(save)
        return RedirectResponse(f"/campaigns/{campaign_id}?step=5", status_code=303)

    @router.post("/{campaign_id:int}/mapping/preview")
    async def mapping_preview(request: Request, campaign_id: int):
        """Bước 4: mail của người nhận đầu tiên theo bảng map đang chọn (chưa lưu), chỗ ghép được tô màu."""
        engine = request.app.state.engine
        campaign = get_campaign(engine, campaign_id)
        template = get_template(engine, campaign["template_id"])
        result, _ = mapping.from_form(await request.form(), *mapping_inputs(template, campaign))
        rows = campaign_rows_table
        with engine.connect() as c:
            first = c.execute(select(rows.c.row_number, rows.c.data).where(rows.c.campaign_id == campaign_id)
                              .order_by(rows.c.row_number).limit(1)).first()
        row_number, data = (first.row_number, first.data) if first else (None, {})
        course = moodle.snapshot_values(campaign["course_snapshot"]) if campaign["course_snapshot"] else {}
        values = {var: data.get(m["value"]) if m["source"] == "column" else course.get(m["value"]) if m["source"] == "course"
                  else m["value"] for var, m in result["variables"].items()}
        try:
            subject, html = render.render_highlighted(template["subject"], template["html"], values, mapping.label)
        except render.TemplateError as e:
            return {"error": str(e)}
        return {"subject": subject, "html": html, "row_number": row_number,
                "email": str(data.get(result["email_column"], "")).strip()}

    @router.post("/{campaign_id:int}/test")
    def test_send(request: Request, campaign_id: int, user: CurrentUser,
                  emails: Annotated[str, Form()] = "", i: Annotated[int, Form()] = 1):
        """Gửi thử mail của người nhận đang xem trước tới 1–3 địa chỉ; không tạo người nhận (SPEC 4.2 bước 6)."""
        engine, settings = request.app.state.engine, request.app.state.settings
        back = RedirectResponse(f"/campaigns/{campaign_id}?step=6&i={i}#test-send", status_code=303)
        campaign = draft_or_409(request, campaign_id)
        addresses = parse_test_addresses(emails)
        if addresses is None:
            request.session["flash_error"] = f"Nhập 1–{MAX_TEST_ADDRESSES} email hợp lệ để gửi thử"
            return back
        if campaign["wizard_step"] < 5 or mapping_gaps(engine, campaign):
            request.session["flash_error"] = "Chưa gửi thử được: hoàn thành bước 4 (ghép thông tin) trước"
            return back
        with engine.begin() as c:
            update_draft(request, campaign_id, conn=c, wizard_step=table.c.wizard_step)
            # Chỉ làm mới người nhận (danh sách chặn có thể đã đổi), không tạo thêm ai cho lần gửi thử.
            report = save_recipients(c, campaign_id)
            campaign = dict(c.execute(select(table).where(table.c.id == campaign_id)).mappings().one())
            template = get_template(engine, campaign["template_id"])
            test_hash = content_hash(c, campaign, template)  # đúng nội dung được gửi thử, kể cả khi tab khác vừa đổi
        if report.blocked:
            request.session["flash_error"] = "Chưa gửi thử được: còn dòng thiếu dữ liệu (bước 5)"
            return back
        shown = preview_recipient(engine, campaign, template, settings, i)
        if not shown["total"] or shown["error"]:
            request.session["flash_error"] = shown.get("error") or "Không còn người nhận nào để gửi thử"
            return back
        reply_to = campaign["reply_to"] or settings.mail_reply_to
        messages = []
        for address in addresses:
            # Link huỷ đăng ký trong mail thử thuộc về người nhận mail thử, không phải sinh viên;
            # ở dev thuộc về hộp thư dev — bấm thử nút Unsubscribe không chặn nhầm email nhân viên.
            owner = settings.dev_mail_redirect if settings.is_dev else address
            url = unsubscribe.url_for(settings.app_base_url, owner, settings.secret_key)
            messages.append((render_recipient(template, campaign, shown["data"], url), address, url))
        try:
            messages = [mailer.build_message(mail, to=address, campaign_id=campaign_id, reply_to=reply_to,
                                             unsubscribe_url=url, settings=settings, test=True)
                        for mail, address, url in messages]
            mailer.send(messages, settings, smtp_factory=request.app.state.smtp_factory)
        except mailer.MailError as e:
            request.session["flash_error"] = f"Gửi thử không được: {e}"
            return back
        with engine.begin() as c:
            update_draft(request, campaign_id, conn=c, tested_at=func.now(), tested_by=user, test_hash=test_hash)
        request.session["flash_notice"] = f"Đã gửi thử tới {', '.join(addresses)}"
        return back

    @router.post("/{campaign_id:int}/launch")
    def launch(request: Request, campaign_id: int, user: CurrentUser, confirm_count: Annotated[str, Form()] = "",
               reply_to: Annotated[str, Form()] = "", send_at: Annotated[str, Form()] = ""):
        """Xác nhận gửi ngay / hẹn giờ: kiểm tra lại, đối chiếu lần gửi thử, chụp nội dung, xếp hàng (SPEC 4.2 bước 6).

        `send_at`: ô datetime-local, hiểu theo giờ Việt Nam; trống = gửi ngay.
        """
        engine, settings = request.app.state.engine, request.app.state.settings
        campaign = draft_or_409(request, campaign_id)
        back = RedirectResponse(f"/campaigns/{campaign_id}?step=7", status_code=303)

        def refuse(message: str):
            request.session["flash_error"] = message
            return back

        when = func.now()
        if send_at.strip():
            try:
                when = datetime.fromisoformat(send_at.strip()).replace(tzinfo=render.VN_TZ)
            except ValueError:
                return refuse("Thời điểm hẹn không hợp lệ")
            if when <= datetime.now(render.VN_TZ):
                return refuse("Thời điểm hẹn phải ở tương lai")
        reply_to = reply_to.strip().lower()
        if reply_to and not checks.EMAIL.fullmatch(reply_to):
            return refuse("Email nhận phản hồi không hợp lệ")
        if campaign["wizard_step"] < 5 or mapping_gaps(engine, campaign):
            return refuse("Chưa gửi được: hoàn thành bước 4 (ghép thông tin) trước")
        r = recipients_table
        with engine.begin() as c:  # một transaction đã khoá nháp: kiểm tra lại → đối chiếu → chụp → xếp hàng
            update_draft(request, campaign_id, conn=c, wizard_step=table.c.wizard_step)
            report = save_recipients(c, campaign_id)
            campaign = dict(c.execute(select(table).where(table.c.id == campaign_id)).mappings().one())
            template = get_template(engine, campaign["template_id"])
            if report.blocked:
                return refuse("Chưa gửi được: còn dòng thiếu dữ liệu (bước 5)")
            if not campaign["test_hash"]:
                return refuse("Gửi thử ít nhất một lần trước khi gửi thật")
            # Từ chối ở đây vẫn lưu kết quả kiểm tra lại (như "Kiểm tra lại"); chỉ bước chụp + xếp hàng bị bỏ.
            if content_hash(c, campaign, template) != campaign["test_hash"]:
                return refuse("Nội dung đã thay đổi kể từ lần gửi thử — gửi thử lại")
            pending = c.execute(select(func.count()).where(r.c.campaign_id == campaign_id, r.c.status == "pending")).scalar_one()
            if confirm_count.strip() != str(pending):
                return refuse(f"Gõ đúng số người nhận ({pending}) để xác nhận gửi")
            if not pending:
                return refuse("Không còn người nhận nào để gửi")
            if settings.is_dev:  # SPEC mục 6: dev chỉ gửi DEV_MAX_PER_CAMPAIGN mail đầu
                keep = select(r.c.id).where(r.c.campaign_id == campaign_id, r.c.status == "pending") \
                    .order_by(r.c.row_number).limit(settings.dev_max_per_campaign)
                c.execute(r.update().where(r.c.campaign_id == campaign_id, r.c.status == "pending", r.c.id.not_in(keep))
                          .values(status="skipped", last_error="dev mode"))
                pending = min(pending, settings.dev_max_per_campaign)
            update_draft(request, campaign_id, conn=c, status="scheduled", scheduled_at=when, total=pending, sent_by=user,
                         subject_snapshot=template["subject"], html_snapshot=template["html"],
                         mapping_snapshot=campaign["mapping"], reply_to=reply_to or settings.mail_reply_to or None)
        return RedirectResponse(f"/campaigns/{campaign_id}", status_code=303)

    @contextmanager
    def control(request: Request, campaign_id: int, allowed: tuple[str, ...], **values):
        """Đổi trạng thái đợt gửi đã bấm gửi (SPEC 4.3); trạng thái hiện tại không cho phép → 409."""
        with request.app.state.engine.begin() as c:
            done = c.execute(table.update().where(table.c.id == campaign_id, table.c.status.in_(allowed))
                             .values(**values)).rowcount
            if not done:
                raise HTTPException(409, "Đợt gửi không ở trạng thái cho phép thao tác này — tải lại trang")
            yield c

    def back_to(campaign_id: int):
        return RedirectResponse(f"/campaigns/{campaign_id}", status_code=303)

    @router.post("/{campaign_id:int}/unschedule")
    def unschedule(request: Request, campaign_id: int):
        """Huỷ hẹn: đợt chưa bắt đầu gửi về nháp, bỏ bản chụp. Lần gửi thử vẫn hiệu lực nếu nội dung không đổi."""
        r = recipients_table
        with control(request, campaign_id, ("scheduled", "paused"), status=DRAFT, scheduled_at=None, status_note=None,
                     subject_snapshot=None, html_snapshot=None, mapping_snapshot=None, total=0) as c:
            if c.execute(select(table.c.started_at).where(table.c.id == campaign_id)).scalar_one() is not None:
                raise HTTPException(409, "Đợt gửi đã bắt đầu gửi — dùng Tạm dừng hoặc Huỷ đợt gửi")
            # Người bị bỏ qua vì giới hạn dev lúc bấm gửi trở lại danh sách như lúc gửi thử
            c.execute(r.update().where(r.c.campaign_id == campaign_id, r.c.status == "skipped",
                                       r.c.last_error == "dev mode").values(status="pending", last_error=None))
        return back_to(campaign_id)

    @router.post("/{campaign_id:int}/pause")
    def pause(request: Request, campaign_id: int):
        """Worker kiểm tra trạng thái trước mỗi mail: dừng trong vài giây, mail đang gửi dở thì gửi nốt."""
        with control(request, campaign_id, ("scheduled", "sending"), status="paused", status_note=None):
            pass
        return back_to(campaign_id)

    @router.post("/{campaign_id:int}/resume")
    def resume(request: Request, campaign_id: int):
        """Xếp lại hàng chờ; worker gửi tiếp những người còn `pending` khi không có đợt nào đang gửi."""
        # Giờ hẹn đã qua thì tính từ lúc bấm tiếp tục (luật "trễ quá 2 giờ" ở #15 không chặn lại ngay).
        with control(request, campaign_id, ("paused",), status="scheduled", status_note=None,
                     scheduled_at=func.greatest(table.c.scheduled_at, func.now())):
            pass
        return back_to(campaign_id)

    @router.post("/{campaign_id:int}/cancel")
    def cancel(request: Request, campaign_id: int):
        """Người nhận chưa gửi → `cancelled`. Người worker đang giữ trong lô sẽ được worker chuyển sau."""
        r = recipients_table
        with control(request, campaign_id, ("scheduled", "sending", "paused"),
                     status="cancelled", finished_at=func.now()) as c:
            c.execute(r.update().where(r.c.campaign_id == campaign_id, r.c.status == "pending").values(status="cancelled"))
        return back_to(campaign_id)

    @router.post("/{campaign_id:int}/retry-failed")
    def retry_failed(request: Request, campaign_id: int):
        """`failed` → `pending` (thử lại từ đầu); email đã vào danh sách chặn thì bỏ qua."""
        r, sup = recipients_table, suppressions_table
        failed = (r.c.campaign_id == campaign_id, r.c.status == "failed")
        with control(request, campaign_id, ("done", "paused"),
                     status=case((table.c.status == "done", "scheduled"), else_=table.c.status),
                     scheduled_at=func.coalesce(table.c.scheduled_at, func.now()), finished_at=None) as c:
            blocked = c.execute(r.update().where(*failed, r.c.email.in_(select(sup.c.email)))
                                .values(status="skipped", last_error="Không nhận mail nữa")).rowcount
            retried = c.execute(r.update().where(*failed)
                                .values(status="pending", attempts=0, next_attempt_at=None)).rowcount
            c.execute(table.update().where(table.c.id == campaign_id).values(
                failed=table.c.failed - blocked - retried, total=table.c.total - blocked))
        return back_to(campaign_id)

    @router.post("/{campaign_id:int}/check")
    def recheck(request: Request, campaign_id: int, skip_sent: Annotated[str, Form()] = ""):
        """Kiểm tra lại (danh sách chặn có thể đã đổi) + checkbox "Bỏ qua những người này"."""
        campaign = draft_or_409(request, campaign_id)
        if campaign["wizard_step"] >= 5 and not mapping_gaps(request.app.state.engine, campaign):
            with request.app.state.engine.begin() as c:
                update_draft(request, campaign_id, conn=c, wizard_step=table.c.wizard_step)  # khoá: vẫn là nháp
                save_recipients(c, campaign_id, bool(skip_sent))
        return RedirectResponse(f"/campaigns/{campaign_id}?step=5", status_code=303)

    @router.post("/{campaign_id:int}/skip-missing")
    def skip_missing(request: Request, campaign_id: int, on: Annotated[str, Form()] = ""):
        """#27: bỏ qua (hoặc hoàn tác) các dòng thiếu dữ liệu — không gửi cho các dòng đó, đi tiếp với người còn lại."""
        draft_or_409(request, campaign_id)
        with request.app.state.engine.begin() as c:
            update_draft(request, campaign_id, conn=c, skip_missing=bool(on))
        request.session["flash_notice"] = "Đã bỏ qua các dòng thiếu dữ liệu" if on else "Đã hoàn tác — cần bổ sung dữ liệu"
        return RedirectResponse(f"/campaigns/{campaign_id}?step=5", status_code=303)

    @router.get("/{campaign_id:int}/errors.csv")
    def errors_csv(request: Request, campaign_id: int):
        campaign = get_campaign(request.app.state.engine, campaign_id)
        if gaps := mapping_gaps(request.app.state.engine, campaign):
            raise HTTPException(409, "Bảng map cần làm lại ở bước 4: " + "; ".join(gaps))
        with request.app.state.engine.connect() as c:
            report, _ = check_recipients(c, campaign, campaign["mapping"])
        return Response(checks.errors_csv(report), media_type="text/csv; charset=utf-8",
                        headers={"Content-Disposition": f'attachment; filename="loi-dot-gui-{campaign_id}.csv"'})

    @router.post("/{campaign_id:int}/delete")
    def delete(request: Request, campaign_id: int):
        draft_or_409(request, campaign_id)
        with request.app.state.engine.begin() as c:  # nháp: xoá thật (SPEC 4.2); chỉ xoá nếu vẫn là nháp
            result = c.execute(table.delete().where(table.c.id == campaign_id, table.c.status == DRAFT))
        if result.rowcount == 0:
            raise HTTPException(409, "Đợt gửi không còn là nháp")
        return RedirectResponse("/campaigns", status_code=303)

    return router
