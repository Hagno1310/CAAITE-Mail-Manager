"""Render mail dùng chung cho xem trước, gửi thử và gửi thật (SPEC mục 4.1, 5).

Mẫu mail v1 chỉ gồm HTML thuần và biến `{{ten_bien}}` (chữ thường, số, `_`).
Biến được tìm bằng cách duyệt cây cú pháp Jinja thay vì `jinja2.meta`, vì còn phải
từ chối dấu chấm, filter, `{% %}`, `{# #}`.

Giá trị chữ được escape HTML. Lưu ý: escape không chặn được URL `javascript:` đặt trong
`href="{{...}}"`; chấp nhận vì dữ liệu do nhân viên Trung tâm cung cấp.
"""

import math
import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from decimal import ROUND_HALF_UP, Decimal
from html.parser import HTMLParser

import jinja2
from jinja2 import nodes
from markupsafe import Markup, escape

VARIABLE_NAME = re.compile(r"[a-z0-9_]+")
# Việt Nam cố định UTC+7, không có giờ mùa hè — không cần tzdata.
VN_TZ = timezone(timedelta(hours=7))


class TemplateError(Exception):
    """Mẫu mail không hợp lệ; thông điệp dành cho người dùng."""


class MissingValues(Exception):
    def __init__(self, names: set[str]):
        self.names = names
        super().__init__(f"Thiếu giá trị cho biến: {', '.join(sorted(names))}")


@dataclass(frozen=True)
class RenderedMail:
    subject: str
    html: str
    text: str


_html_env = jinja2.Environment(autoescape=True, undefined=jinja2.StrictUndefined)
_subject_env = jinja2.Environment(autoescape=False, undefined=jinja2.StrictUndefined)
FORBIDDEN_TOKENS = {"block_begin": "{% ... %}", "comment_begin": "{# ... #}", "raw_begin": "{% raw %}"}


def _variables_in(source: str, where: str) -> set[str]:
    """Tên các biến trong `source`; báo TemplateError nếu dùng gì khác ngoài `{{ten_bien}}`."""
    try:
        for lineno, kind, _ in _html_env.lex(source):
            if kind in FORBIDDEN_TOKENS:
                raise TemplateError(f"{where} dòng {lineno}: chỉ được dùng biến {{{{ten_bien}}}}, không dùng {FORBIDDEN_TOKENS[kind]}")
        tree = _html_env.parse(source)
    except jinja2.TemplateSyntaxError as e:
        raise TemplateError(f"{where}: lỗi cú pháp ở dòng {e.lineno}: {e.message}") from None
    found = set()
    for output in tree.body:
        for node in output.nodes:
            if isinstance(node, nodes.TemplateData):
                continue
            if not isinstance(node, nodes.Name):
                raise TemplateError(f"{where} dòng {node.lineno}: chỉ được dùng biến đơn {{{{ten_bien}}}} (không dấu chấm, filter, phép tính)")
            if not VARIABLE_NAME.fullmatch(node.name):
                raise TemplateError(f"{where} dòng {node.lineno}: tên biến '{node.name}' chỉ được gồm chữ thường, số và dấu _")
            found.add(node.name)
    return found


def find_variables(subject: str, html: str) -> set[str]:
    return _variables_in(subject, "Tiêu đề") | _variables_in(html, "HTML")


def render_mail(subject: str, html: str, values: dict[str, str | Markup | None], unsubscribe_url: str) -> RenderedMail:
    """Thay biến bằng giá trị. Giá trị chữ được escape; giá trị `Markup` giữ nguyên HTML.

    Giá trị None/rỗng coi như thiếu. `unsubscribe_url` luôn là giá trị hệ thống.
    """
    values = {k: v for k, v in values.items() if v is not None and str(v).strip()}
    values["unsubscribe_url"] = unsubscribe_url
    missing = find_variables(subject, html) - values.keys()
    if missing:
        raise MissingValues(missing)
    rendered_html = _html_env.from_string(html).render(values)
    # splitlines() tách cả , \x85, \x0b... — chặn chèn header
    rendered_subject = " ".join(_subject_env.from_string(subject).render(values).splitlines())
    return RenderedMail(" ".join(rendered_subject.split()), rendered_html, html_to_text(rendered_html))


BLOCK_TAGS = {"p", "div", "br", "tr", "li", "h1", "h2", "h3", "h4", "h5", "h6", "table", "ul", "ol", "hr"}
CELL_TAGS = {"td", "th"}
SKIP_TAGS = {"head", "style", "script", "title"}
TEXT_LINK_SCHEMES = ("http://", "https://", "mailto:")


class _TextExtractor(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.skip = 0
        self.href: str | None = None
        self.link_text: list[str] = []

    def handle_starttag(self, tag, attrs):
        if tag in SKIP_TAGS:
            self.skip += 1
        elif tag in BLOCK_TAGS:
            self.parts.append("\n")
        elif tag in CELL_TAGS:
            self.parts.append(" ")
        elif tag == "a":
            href = (dict(attrs).get("href") or "").strip()
            self.href = href if href.lower().startswith(TEXT_LINK_SCHEMES) else None
            self.link_text = []

    def handle_endtag(self, tag):
        if tag in SKIP_TAGS:
            self.skip = max(0, self.skip - 1)
        elif tag in BLOCK_TAGS:
            self.parts.append("\n")
        elif tag == "a" and self.href:
            if "".join(self.link_text).strip() != self.href:
                self.parts.append(f" ({self.href})")
            self.href = None

    def handle_data(self, data):
        if not self.skip:
            self.parts.append(data)
            self.link_text.append(data)


def html_to_text(html: str) -> str:
    """Bản text cho multipart/alternative: giữ chữ và URL http(s)/mailto của link, bỏ style/script."""
    extractor = _TextExtractor()
    extractor.feed(html)
    extractor.close()
    lines = (" ".join(line.split()) for line in "".join(extractor.parts).split("\n"))
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()


def format_date(unix_ts: int | str | None) -> str:
    """`dd/mm/yyyy` theo giờ Việt Nam; 0/rỗng (Moodle: không đặt ngày) → chuỗi rỗng."""
    ts = int(unix_ts or 0)
    return datetime.fromtimestamp(ts, VN_TZ).strftime("%d/%m/%Y") if ts else ""


def format_datetime(value: datetime | None) -> str:
    """`dd/mm/yyyy HH:MM` theo giờ Việt Nam."""
    return value.astimezone(VN_TZ).strftime("%d/%m/%Y %H:%M") if value else ""


GROUPED_NUMBER = re.compile(r"-?\d{1,3}([.,]\d{3})+")


def format_money(amount: int | float | str) -> str:
    """3500000 / "3.500.000" / "1,200,000 VND" → `3.500.000đ`. Không phải số → ValueError."""
    if isinstance(amount, str):
        amount = re.sub(r"(?i)\s|đ|vnd", "", amount)
        if GROUPED_NUMBER.fullmatch(amount):
            amount = re.sub(r"[.,]", "", amount)
    if isinstance(amount, float) and not math.isfinite(amount):
        raise ValueError(f"Số tiền không hợp lệ: {amount}")
    try:
        value = Decimal(str(amount)).quantize(Decimal(1), rounding=ROUND_HALF_UP)
    except ArithmeticError:
        raise ValueError(f"Số tiền không hợp lệ: {amount!r}") from None
    return f"{int(value):,}".replace(",", ".") + "đ"


_TOKEN = re.compile(r"@@MT(\d+)@@")
HIGHLIGHT_CSS = ("<style>mark.mt-val{background:#fff1b8;color:inherit;border-radius:3px;padding:0 2px;"
                 "box-shadow:0 0 0 1px #f5d565}mark.mt-miss{background:#fde2e2;color:#b42318;border-radius:3px;"
                 "padding:0 3px;font-weight:600}</style>")


def render_highlighted(subject: str, html: str, values: dict, label) -> tuple[str, str]:
    """Bước 4 — xem trước khi đang ghép: giá trị ghép vào được tô vàng, chỗ chưa ghép hiện «Tên» tô đỏ.

    Chỉ để xem trên trang (không dùng gửi đi). Giá trị nằm trong thuộc tính thẻ (href, src…) thì thay thẳng, không tô.
    """
    names = sorted(find_variables(subject, html))
    vals = {k: v for k, v in values.items() if v is not None and str(v).strip()}
    rendered = _html_env.from_string(html).render({n: f"@@MT{i}@@" for i, n in enumerate(names)})

    def fill(m: re.Match) -> str:
        name = names[int(m.group(1))]
        value = "#" if name == "unsubscribe_url" else vals.get(name)
        if rendered.rfind("<", 0, m.start()) > rendered.rfind(">", 0, m.start()):  # trong thẻ: thuộc tính
            return str(escape(value)) if value is not None else "#"
        if value is None:
            return f'<mark class="mt-miss">«{escape(label(name))}»</mark>'
        if name == "unsubscribe_url":
            return "#"
        return f'<mark class="mt-val" title="{escape(label(name))}">{escape(value)}</mark>'

    out = _TOKEN.sub(fill, rendered)
    out = out.replace("</head>", HIGHLIGHT_CSS + "</head>", 1) if "</head>" in out else HIGHLIGHT_CSS + out
    subj = _subject_env.from_string(subject).render({n: vals.get(n) or f"«{label(n)}»" for n in names})
    return " ".join(subj.split()), out
