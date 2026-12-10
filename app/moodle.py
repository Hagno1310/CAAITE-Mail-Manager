"""Lấy khoá học từ Moodle qua REST web service và chuẩn hoá thành trường dùng khi map (SPEC mục 5, ADR 0001)."""

import html
import json
import logging
import re
import time
import unicodedata
from dataclasses import dataclass
from datetime import datetime
from typing import Callable

import httpx
import nh3
from fastapi import APIRouter, FastAPI, HTTPException, Request
from markupsafe import Markup

from app import render
from app.config import Settings

log = logging.getLogger("mailtools")
# httpx log URL đầy đủ (có wstoken) ở mức INFO — không để lộ token ra log.
logging.getLogger("httpx").setLevel(logging.WARNING)

MONEY_SHORTNAMES = re.compile(r"fee|hoc_phi|price", re.IGNORECASE)
# Ảnh/link trỏ tới pluginfile.php cần token Moodle, người nhận không mở được → bỏ.
HTML_TAGS = nh3.ALLOWED_TAGS - {"img"}


def _drop_pluginfile_links(tag: str, attr: str, value: str) -> str | None:
    return None if attr == "href" and "pluginfile.php" in value else value


def _clean_html(value: str) -> Markup:
    """HTML từ Moodle (summary, textarea) → HTML an toàn, đánh dấu safe để không bị escape lại."""
    return Markup(nh3.clean(value or "", tags=HTML_TAGS, attribute_filter=_drop_pluginfile_links))


def _plain_text(value) -> str:
    """Chuỗi Moodle đã qua format_string (`&` → `&amp;`, có thể có thẻ) → chữ thuần; Jinja sẽ escape khi render."""
    return html.unescape(nh3.clean(str(value or ""), tags=set())).strip()


def _custom_field_value(field: dict) -> str | Markup:
    kind = field.get("type")
    if kind == "date":
        return render.format_date(field.get("valueraw"))
    if kind == "textarea":
        return _clean_html(field.get("value"))
    value = _plain_text(field.get("value"))
    if kind == "text" and value and MONEY_SHORTNAMES.search(field.get("shortname", "")):
        try:
            return render.format_money(value)
        except ValueError:
            return value
    return value


@dataclass(frozen=True)
class Course:
    id: int
    category_id: int | None
    startdate_ts: int
    fields: dict  # trường `course_*` dùng khi map, đã định dạng sẵn
    image_source_url: str = ""  # ảnh khoá học trên Moodle (cần token), không dùng để map


def _overview_image_url(raw: dict) -> str:
    """Ảnh khoá học đầu tiên là ảnh bitmap; bỏ SVG (có thể chứa script, nhiều trình đọc mail chặn)."""
    for f in raw.get("overviewfiles") or []:
        mimetype = f.get("mimetype", "")
        if mimetype.startswith("image/") and "svg" not in mimetype and f.get("fileurl"):
            return f["fileurl"]
    return ""


def normalize_course(raw: dict, moodle_url: str) -> Course:
    """Một khoá học Moodle → Course với các trường `course_*` sẵn sàng đổ vào mail."""
    fields = {
        "course_fullname": _plain_text(raw.get("fullname")),
        "course_shortname": _plain_text(raw.get("shortname")),
        "course_summary": _clean_html(raw.get("summary")),
        "course_startdate": render.format_date(raw.get("startdate")),
        "course_enddate": render.format_date(raw.get("enddate")),
        "course_category": _plain_text(raw.get("categoryname")),
        "course_url": f"{moodle_url}/course/view.php?id={raw['id']}",
    }
    for field in raw.get("customfields") or []:
        if not field.get("shortname"):
            continue
        name = "course_cf_" + re.sub(r"[^a-z0-9_]", "_", field["shortname"].lower())
        if name in fields:
            log.warning("Moodle: custom field '%s' trùng tên biến %s sau khi viết thường — bỏ qua", field["shortname"], name)
            continue
        fields[name] = _custom_field_value(field)
    return Course(raw["id"], raw.get("categoryid"), int(raw.get("startdate") or 0), fields, _overview_image_url(raw))


def course_snapshot(course: Course, image_url: str = "") -> dict:
    """Course → dữ liệu khoá học đã chốt (lưu jsonb). Ghi lại trường nào là HTML để đọc lại đúng kiểu."""
    return {
        "id": course.id,
        "category_id": course.category_id,
        "startdate_ts": course.startdate_ts,
        "fields": {**{k: str(v) for k, v in course.fields.items()}, "course_image_url": image_url},
        "html_fields": sorted(k for k, v in course.fields.items() if isinstance(v, Markup)),
    }


def snapshot_values(snapshot: dict) -> dict:
    """Dữ liệu khoá học đã chốt → giá trị để render: trường HTML (đã làm sạch lúc chốt) là Markup, còn lại là chữ thuần.

    Chỉ các khoá server ghi trong `html_fields` lúc chốt mới được coi là HTML an toàn.
    """
    html_fields = set(snapshot.get("html_fields", []))
    return {k: Markup(v) if k in html_fields else v for k, v in snapshot["fields"].items()}


class MoodleError(Exception):
    """Lỗi khi gọi Moodle; thông điệp dành cho người dùng."""


CACHE_SECONDS = 300
ERRORS_BY_CODE = {
    "invalidtoken": "Token Moodle không hợp lệ hoặc đã bị thu hồi (MOODLE_TOKEN). Xem docs/SETUP.md mục 2",
    "accessexception": "Token Moodle không có quyền gọi hàm này. Kiểm tra external service 'mailtools' (docs/SETUP.md mục 2)",
}


DOWNLOAD_ERRORS = {
    "accessexception": "Service 'mailtools' trên Moodle chưa bật \"Can download files\" (docs/SETUP.md mục 2)",
    "invalidtoken": ERRORS_BY_CODE["invalidtoken"],
}


def _download_error(body: bytes) -> str:
    try:
        code = json.loads(body).get("errorcode", "")
    except (ValueError, AttributeError):
        code = ""
    return DOWNLOAD_ERRORS.get(code, f"Moodle báo lỗi khi tải file: {code or 'không rõ'}")


def _start_of_today_vn(ts: float) -> float:
    today = datetime.fromtimestamp(ts, render.VN_TZ).replace(hour=0, minute=0, second=0, microsecond=0)
    return today.timestamp()


class MoodleClient:
    def __init__(self, moodle_url: str, token: str, http: httpx.Client | None = None,
                 clock: Callable[[], float] = time.time):
        self.moodle_url = moodle_url  # đã bỏ "/" cuối trong config
        self.token = token
        self.http = http or httpx.Client(timeout=10)
        self.clock = clock
        # ponytail: cache trong bộ nhớ một process (ADR 0002 chạy 1 process); chạy song song tệ nhất là gọi Moodle 2 lần.
        self._cache: dict[str, tuple[float, object]] = {}

    def _call(self, function: str) -> object:
        cached = self._cache.get(function)
        if cached and self.clock() - cached[0] < CACHE_SECONDS:
            return cached[1]
        try:
            response = self.http.get(
                f"{self.moodle_url}/webservice/rest/server.php",
                params={"wstoken": self.token, "wsfunction": function, "moodlewsrestformat": "json"},
            )
        except httpx.HTTPError as e:
            raise MoodleError(f"Không kết nối được Moodle ({type(e).__name__}). Thử lại sau") from None
        if response.status_code != 200:
            raise MoodleError(f"Moodle trả lỗi HTTP {response.status_code}. Thử lại sau")
        try:
            data = response.json()
        except ValueError:
            raise MoodleError("Moodle trả về dữ liệu không phải JSON — kiểm tra MOODLE_URL và đã bật REST") from None
        if isinstance(data, dict) and "exception" in data:
            code = data.get("errorcode", "")
            raise MoodleError(ERRORS_BY_CODE.get(code, f"Moodle báo lỗi: {data.get('message') or code}"))
        self._cache[function] = (self.clock(), data)
        return data

    def download(self, url: str, max_bytes: int) -> bytes:
        """Tải file từ webservice/pluginfile.php kèm token. Chỉ tải từ đúng host MOODLE_URL để token không lộ."""
        own, target = httpx.URL(self.moodle_url), httpx.URL(url)
        if (target.scheme, target.host, target.port) != (own.scheme, own.host, own.port):
            raise MoodleError("Link file không thuộc MOODLE_URL — không gửi token tới host khác")
        try:
            with self.http.stream("GET", url, params={"token": self.token}) as response:
                if response.status_code != 200:  # gồm cả 3xx: không theo redirect (có thể sang host khác)
                    raise MoodleError(f"Moodle trả lỗi HTTP {response.status_code} khi tải file")
                body = bytearray()
                for chunk in response.iter_bytes():
                    body += chunk
                    if len(body) > max_bytes:
                        raise MoodleError(f"File lớn hơn {max_bytes // (1024 * 1024)} MB")
                if response.headers.get("content-type", "").startswith("application/json"):
                    raise MoodleError(_download_error(bytes(body)))  # Moodle báo lỗi bằng JSON, HTTP 200
                return bytes(body)
        except httpx.HTTPError as e:
            raise MoodleError(f"Không tải được file từ Moodle ({type(e).__name__})") from None

    def refresh(self) -> None:
        """Bỏ cache: lần gọi sau lấy dữ liệu mới từ Moodle."""
        self._cache.clear()

    def courses(self) -> list[Course]:
        """Khoá đang hiển thị (bỏ khoá site id=1): khai giảng từ hôm nay trở đi lên đầu (tăng dần), rồi khoá đã khai giảng (mới trước)."""
        data = self._call("core_course_get_courses_by_field")
        today = _start_of_today_vn(self.clock())
        courses = [
            normalize_course(c, self.moodle_url)
            for c in data.get("courses", [])
            if c.get("visible") == 1 and c.get("id") != 1
        ]
        upcoming = sorted((c for c in courses if c.startdate_ts >= today), key=lambda c: c.startdate_ts)
        started = sorted((c for c in courses if c.startdate_ts < today), key=lambda c: -c.startdate_ts)
        return upcoming + started

    def course(self, course_id: int) -> Course | None:
        """Khoá đang hiển thị có id này, hoặc None (đã xoá/ẩn)."""
        return next((c for c in self.courses() if c.id == course_id), None)

    def categories(self) -> list[dict]:
        return [
            {"id": c["id"], "name": _plain_text(c["name"]), "parent": c.get("parent", 0)}
            for c in self._call("core_course_get_categories")
        ]


def fold(text: str) -> str:
    """Bỏ dấu, chữ thường, gộp khoảng trắng — để tìm "khoa hoc may" ra "Khoá học máy"."""
    text = unicodedata.normalize("NFD", text.replace("đ", "d").replace("Đ", "D"))
    return " ".join("".join(ch for ch in text if not unicodedata.combining(ch)).lower().split())


def _with_subcategories(category_id: int, categories: list[dict]) -> set[int]:
    ids, frontier = {category_id}, [category_id]
    while frontier:
        parent = frontier.pop()
        children = [c["id"] for c in categories if c["parent"] == parent and c["id"] not in ids]
        ids.update(children)
        frontier += children
    return ids


NOT_CONFIGURED = "Chưa cấu hình Moodle (MOODLE_URL, MOODLE_TOKEN) — xem docs/SETUP.md mục 2"


def build_router() -> APIRouter:
    router = APIRouter(prefix="/moodle")

    @router.get("/courses")
    def list_courses(request: Request, q: str = "", category: int | None = None):
        client: MoodleClient | None = request.app.state.moodle
        if client is None:
            raise HTTPException(503, NOT_CONFIGURED)
        try:
            courses, categories = client.courses(), client.categories()
        except MoodleError as e:
            raise HTTPException(502, str(e)) from None
        if q.strip():
            # Khớp khi tên/shortname chứa đủ mọi từ đã gõ, không cần đúng thứ tự.
            words = fold(q).split()
            courses = [
                c for c in courses
                if all(w in fold(f"{c.fields['course_fullname']} {c.fields['course_shortname']}") for w in words)
            ]
        if category is not None:
            wanted = _with_subcategories(category, categories)
            courses = [c for c in courses if c.category_id in wanted]
        return {
            "courses": [{"id": c.id, "category_id": c.category_id, **c.fields} for c in courses],
            "categories": categories,
        }

    return router


def install(app: FastAPI, settings: Settings) -> None:
    """Chưa cấu hình Moodle thì app vẫn chạy; chức năng Moodle báo 503 kèm hướng dẫn."""
    app.state.moodle = (
        MoodleClient(settings.moodle_url, settings.moodle_token)
        if settings.moodle_url and settings.moodle_token else None
    )
    app.include_router(build_router())
