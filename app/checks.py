"""Kiểm tra danh sách người nhận (SPEC mục 4.2 — Bước 5). Hàm thuần: dòng Excel + bảng map → báo cáo."""

import csv
import io
import re
from collections.abc import Set as AbstractSet
from dataclasses import dataclass, field
from typing import NamedTuple

PTIT_DOMAINS = {"stu.ptit.edu.vn", "ptit.edu.vn"}
# ponytail: chỉ nhận email ASCII (SES không gửi được địa chỉ có dấu); đủ cho mail sinh viên/giảng viên.
EMAIL = re.compile(r"[A-Za-z0-9_%+'-]+(\.[A-Za-z0-9_%+'-]+)*@([A-Za-z0-9]([A-Za-z0-9-]*[A-Za-z0-9])?\.)+[A-Za-z]{2,}")


class Recipient(NamedTuple):
    row_number: int
    email: str  # chữ thường
    data: dict[str, str]  # giá trị các biến lấy từ cột Excel


@dataclass
class Report:
    valid: list[Recipient] = field(default_factory=list)
    duplicates: list[tuple[int, str, int]] = field(default_factory=list)  # (dòng, email, dòng giữ lại)
    suppressed: list[tuple[int, str]] = field(default_factory=list)  # trong danh sách chặn
    invalid: list[tuple[int, str]] = field(default_factory=list)  # (dòng, email) sai định dạng
    missing: list[tuple[int, str, str]] = field(default_factory=list)  # (dòng, cột trống, email) — chặn gửi
    outside_domain: list[tuple[int, str]] = field(default_factory=list)  # chỉ cảnh báo, vẫn nằm trong valid
    skip_missing: bool = False  # #27: người dùng đã bấm "Bỏ qua các dòng thiếu dữ liệu"

    @property
    def missing_rows(self) -> int:
        return len({row for row, _, _ in self.missing})

    @property
    def blocked(self) -> bool:
        """Còn dòng thiếu dữ liệu thì không qua được bước 6 — trừ khi người dùng chọn bỏ qua các dòng đó."""
        return bool(self.missing) and not self.skip_missing

    @property
    def summary(self) -> str:
        """Tổng cộng khớp số dòng file, vd. "Sẽ gửi 1987 người (5 người ngoài PTIT — vẫn gửi) ·
        Đã loại 13: 8 trùng, 3 sai định dạng, 2 không nhận mail nữa · 4 dòng thiếu dữ liệu"."""
        text = f"Sẽ gửi {len(self.valid)} người"
        if self.outside_domain:
            text += f" ({len(self.outside_domain)} người ngoài PTIT — vẫn gửi)"
        removed = [(len(self.duplicates), "trùng"), (len(self.invalid), "sai định dạng"),
                   (len(self.suppressed), "không nhận mail nữa")]
        if total := sum(n for n, _ in removed):
            text += f" · Đã loại {total}: " + ", ".join(f"{n} {label}" for n, label in removed if n)
        if missing := self.missing_rows:
            text += f" · {missing} dòng thiếu dữ liệu" + (" (bỏ qua)" if self.skip_missing else "")
        return text

    def problem_lists(self) -> list[tuple[str, list[str], str]]:
        """Các dòng bị loại / cảnh báo để hiện trên trang (thiếu dữ liệu hiện riêng vì chặn gửi)."""
        lists = [
            ("Đã loại — email sai định dạng", [f"dòng Excel số {n}: {e}" for n, e in self.invalid], ""),
            ("Đã loại — email trùng (giữ dòng đầu)",
             [f"dòng Excel số {n}: {e} (trùng dòng {first})" for n, e, first in self.duplicates], ""),
            ("Đã loại — không nhận mail nữa", [f"dòng Excel số {n}: {e}" for n, e in self.suppressed], ""),
            ("Lưu ý — ngoài PTIT (vẫn gửi)", [f"dòng Excel số {n}: {e}" for n, e in self.outside_domain], "warning"),
        ]
        return [item for item in lists if item[1]]


def check_rows(rows, mapping: dict, suppressed: AbstractSet[str] = frozenset()) -> Report:
    """`rows` = [(số dòng, {cột: giá trị})] như campaign_rows."""
    columns = {var: m["value"] for var, m in mapping["variables"].items() if m["source"] == "column"}
    mapped_columns = list(dict.fromkeys(columns.values()))  # một cột map vào nhiều biến chỉ báo một lần
    report = Report()
    first_row: dict[str, int] = {}
    for row_number, data in rows:
        raw = data.get(mapping["email_column"], "")
        email = raw.strip().lower()
        if not email:
            report.missing.append((row_number, mapping["email_column"], raw))
            continue
        if not EMAIL.fullmatch(email):
            report.invalid.append((row_number, raw))
            continue
        if email in first_row:
            report.duplicates.append((row_number, raw, first_row[email]))
            continue
        first_row[email] = row_number
        if email in suppressed:
            report.suppressed.append((row_number, raw))
            continue
        blanks = [col for col in mapped_columns if not data.get(col, "").strip()]
        if blanks:
            report.missing += [(row_number, col, raw) for col in blanks]
            continue
        if email.rsplit("@", 1)[1] not in PTIT_DOMAINS:
            report.outside_domain.append((row_number, raw))
        report.valid.append(Recipient(row_number, email, {var: data.get(col, "") for var, col in columns.items()}))
    return report


def _cell(value: str) -> str:
    """Chặn formula injection khi mở CSV bằng Excel."""
    return "'" + value if value[:1] in ("=", "+", "-", "@", "\t", "\r") else value


def errors_csv(report: Report) -> bytes:
    """CSV các dòng bị loại hoặc thiếu dữ liệu (không gồm cảnh báo), UTF-8 có BOM để Excel đọc đúng dấu."""
    errors = (
        [(row, email, f'Thiếu cột "{col}"') for row, col, email in report.missing]
        + [(row, email, "Email sai định dạng") for row, email in report.invalid]
        + [(row, email, f"Trùng email với dòng {first}") for row, email, first in report.duplicates]
        + [(row, email, "Không nhận mail nữa") for row, email in report.suppressed]
    )
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\n")
    writer.writerow(["Dòng Excel", "Email", "Lỗi"])
    for row, email, error in sorted(errors, key=lambda e: e[0]):
        writer.writerow([row, _cell(email), _cell(error)])
    return out.getvalue().encode("utf-8-sig")
