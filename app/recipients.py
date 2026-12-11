"""Đọc file người nhận Excel/CSV (SPEC mục 4.2 — Bước 3). Chỉ xử lý trong bộ nhớ, không lưu file gốc."""

import csv
import io
import re
import secrets
import threading
import time
import zipfile
from dataclasses import dataclass
from datetime import date, datetime
from typing import NamedTuple

from openpyxl import load_workbook
from starlette.formparsers import MultiPartParser

from app.moodle import fold

MAX_ROWS = 10_000
MAX_BYTES = 10 * 1024 * 1024
MAX_ROWS_TEXT = f"{MAX_ROWS:,}".replace(",", ".")  # 10.000
MAX_BYTES_TEXT = f"{MAX_BYTES // (1024 * 1024)} MB"
# File .xlsx là zip: 10 MB nén có thể thành hàng GB khi giải nén (sharedStrings) → giới hạn trước khi mở.
MAX_XLSX_UNCOMPRESSED = 100 * 1024 * 1024
# Excel lưu số điện thoại dạng số làm mất số 0 đầu (912345678). Cột có tên giống số điện thoại:
# số 9 chữ số → thêm "0" (di động VN 10 số).
# ponytail: đoán theo tên cột; số cố định 9 chữ số hiếm gặp sẽ bị thêm 0 nhầm.
PHONE_COLUMN = re.compile(r"dien thoai|\bs?dt\b|phone|mobile|di dong")
EMPTY_FILE = "File trống — dòng 1 phải là tên cột"
# Ô lỗi công thức Excel coi như trống, để bước kiểm tra (#10) báo thiếu dữ liệu.
EXCEL_ERRORS = {"#N/A", "#VALUE!", "#REF!", "#DIV/0!", "#NAME?", "#NULL!", "#NUM!", "#GETTING_DATA", "#SPILL!", "#CALC!"}

# Starlette mặc định đẩy phần upload > 1 MB ra file tạm trên đĩa. Giữ trong RAM tới giới hạn file
# (request lớn hơn bị chặn trước khi đọc, xem campaigns.upload_file) → file gốc không bao giờ chạm đĩa.
MultiPartParser.spool_max_size = MAX_BYTES + 1024 * 1024


class UploadError(Exception):
    """File người nhận không dùng được; thông điệp dành cho người dùng."""


class SheetChoiceNeeded(Exception):
    """File có nhiều sheet: cần người dùng chọn. `sheets` = [(tên, số dòng dữ liệu — tối đa MAX_ROWS+1)]."""

    def __init__(self, sheets: list[tuple[str, int]]):
        self.sheets = sheets
        super().__init__("Chọn sheet")


@dataclass
class Upload:
    columns: list[str]
    rows: list[tuple[int, dict[str, str]]]  # (số dòng trong file, {cột: giá trị})
    sheet: str | None = None


def _text(value) -> str:
    if value is None:
        return ""
    if isinstance(value, datetime | date):
        return value.strftime("%d/%m/%Y")
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    text = str(value).strip()
    return "" if text in EXCEL_ERRORS else text


def _columns(header: list) -> list[str]:
    texts = [_text(v) for v in header]
    while texts and not texts[-1]:  # ô trống cuối dòng tiêu đề không phải cột
        texts.pop()
    names, seen = [], {}
    for i, text in enumerate(texts, 1):
        name = text or f"Cột {i}"
        seen[name] = seen.get(name, 0) + 1
        names.append(name if seen[name] == 1 else f"{name} ({seen[name]})")
    return names


def _parse_rows(rows_iter, sheet: str | None = None) -> Upload:
    """Dòng 1 là tên cột; bỏ dòng trống nhưng giữ số dòng thật."""
    try:
        columns = _columns(list(next(rows_iter)))
    except StopIteration:
        raise UploadError(EMPTY_FILE) from None
    if not columns:
        raise UploadError(EMPTY_FILE)
    phone_columns = [i for i, name in enumerate(columns) if PHONE_COLUMN.search(fold(name))]
    rows = []
    for row_number, values in enumerate(rows_iter, 2):
        texts = [_text(v) for v in values]
        if any(texts[len(columns):]):
            raise UploadError(f"Ở dòng {row_number} có nhiều ô hơn số cột tiêu đề — kiểm tra lại dòng 1 hoặc dấu phân cách")
        texts = texts[:len(columns)]
        if not any(texts):
            continue
        if len(rows) >= MAX_ROWS:
            raise UploadError(f"File có hơn {MAX_ROWS_TEXT} dòng người nhận (tối đa {MAX_ROWS_TEXT}). Chia nhỏ file rồi gửi nhiều đợt")
        texts += [""] * (len(columns) - len(texts))
        for i in phone_columns:
            if len(texts[i]) == 9 and texts[i].isdigit():
                texts[i] = "0" + texts[i]
        rows.append((row_number, dict(zip(columns, texts))))
    if not rows:
        raise UploadError("File không có dòng dữ liệu nào dưới dòng tên cột")
    return Upload(columns, rows, sheet)


def _delimiter(text: str) -> str:
    try:
        return csv.Sniffer().sniff(text[:64 * 1024], delimiters=",;\t").delimiter
    except csv.Error:
        first_line = text.splitlines()[0]
        return max(",;\t", key=first_line.count)


def _read_csv(content: bytes) -> Upload:
    try:
        text = content.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise UploadError("File CSV phải lưu dạng UTF-8 (Excel: Save As → CSV UTF-8)") from None
    if not text.strip():
        raise UploadError(EMPTY_FILE)
    return _parse_rows(iter(csv.reader(io.StringIO(text), delimiter=_delimiter(text))))


def _count_data_rows(ws) -> int:
    """Đếm tới MAX_ROWS+1 là dừng — chỉ để hiển thị khi chọn sheet."""
    count = 0
    for row in ws.iter_rows(min_row=2, values_only=True):
        if any(_text(v) for v in row):
            count += 1
            if count > MAX_ROWS:
                break
    return count


def _read_xlsx(content: bytes, sheet: str | None) -> Upload:
    try:
        with zipfile.ZipFile(io.BytesIO(content)) as z:
            if sum(info.file_size for info in z.infolist()) > MAX_XLSX_UNCOMPRESSED:
                raise UploadError("File Excel quá lớn khi giải nén — xoá bớt sheet/định dạng không cần, hoặc lưu thành CSV")
        wb = load_workbook(io.BytesIO(content), read_only=True, data_only=True)
    except (zipfile.BadZipFile, KeyError, ValueError, OSError):
        raise UploadError("Không đọc được file Excel — file hỏng hoặc không phải .xlsx") from None
    try:
        for ws in wb.worksheets:
            ws.reset_dimensions()  # không tin thẻ <dimension> (có file ghi sai → mất dòng hoặc 16.384 cột)
        names = wb.sheetnames
        if sheet is None:
            if len(names) > 1:
                raise SheetChoiceNeeded([(n, _count_data_rows(wb[n])) for n in names])
            sheet = names[0]
        if sheet not in names:
            raise UploadError(f"Không có sheet '{sheet}' trong file")
        return _parse_rows(wb[sheet].iter_rows(values_only=True), sheet)
    finally:
        wb.close()


def read_recipient_file(filename: str, content: bytes, sheet: str | None = None) -> Upload:
    """Đọc .xlsx/.csv. File nhiều sheet mà chưa chọn → SheetChoiceNeeded. Lỗi → UploadError.

    Lưu ý: số điện thoại Excel lưu dạng số đã mất số 0 đầu từ trong file — không khôi phục được.
    """
    if len(content) > MAX_BYTES:
        raise UploadError(f"File lớn hơn {MAX_BYTES_TEXT}")
    name = filename.lower()
    if name.endswith(".csv"):
        return _read_csv(content)
    if name.endswith(".xlsx"):
        return _read_xlsx(content, sheet)
    raise UploadError("Chỉ nhận file .xlsx hoặc .csv (file .xls cũ: mở bằng Excel rồi Save As .xlsx)")


PENDING_SECONDS = 600
PENDING_MINUTES_TEXT = f"{PENDING_SECONDS // 60} phút"
PENDING_MAX_BYTES = 50 * 1024 * 1024


class PendingFile(NamedTuple):
    expires_at: float
    campaign_id: int
    filename: str
    content: bytes
    sheets: list  # [(tên sheet, số dòng)] để vẽ lại màn chọn sheet khi tải lại trang


class PendingUploads:
    """File nhiều sheet giữ tạm trong RAM (tối đa 10 phút, tổng 50 MB) trong lúc người dùng chọn sheet. Không ghi đĩa/DB.

    ponytail: một process (ADR 0002); chạy nhiều process thì chuyển sang lưu tạm có mã hoá.
    """

    def __init__(self, clock=time.time):
        self.clock = clock
        self._items: dict[str, PendingFile] = {}
        self._lock = threading.Lock()  # dùng chung giữa event loop và các thread xử lý upload

    def _prune(self) -> None:
        now = self.clock()
        self._items = {t: f for t, f in self._items.items() if f.expires_at >= now}
        while sum(len(f.content) for f in self._items.values()) > PENDING_MAX_BYTES:
            del self._items[next(iter(self._items))]  # bỏ bản cũ nhất

    def put(self, campaign_id: int, filename: str, content: bytes, sheets: list | None = None) -> str:
        token = secrets.token_urlsafe(16)
        with self._lock:
            self._items[token] = PendingFile(self.clock() + PENDING_SECONDS, campaign_id, filename, content, sheets or [])
            self._prune()
        return token

    def get(self, token: str, campaign_id: int) -> PendingFile | None:
        """Vẫn giữ file cho tới khi `discard` (đọc sheet lỗi thì người dùng chọn lại được)."""
        with self._lock:
            self._prune()
            item = self._items.get(token)
        if item is None or item.campaign_id != campaign_id:
            return None
        return item

    def discard(self, token: str) -> None:
        with self._lock:
            self._items.pop(token, None)
