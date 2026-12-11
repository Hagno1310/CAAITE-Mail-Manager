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

    @property
    def blocked(self) -> bool:
        """Còn dòng thiếu dữ liệu thì không qua được bước 6."""
        return bool(self.missing)

    @property
    def summary(self) -> str:
        """Vd. "1987 hợp lệ · 8 trùng · 3 sai định dạng · 2 trong danh sách chặn · 5 ngoài domain PTIT · 4 thiếu dữ liệu"."""
        parts = [
            (len(self.duplicates), "trùng"), (len(self.invalid), "sai định dạng"),
            (len(self.suppressed), "trong danh sách chặn"), (len(self.outside_domain), "ngoài domain PTIT"),
            (len({row for row, _, _ in self.missing}), "thiếu dữ liệu"),
        ]
        return " · ".join([f"{len(self.valid)} hợp lệ"] + [f"{n} {label}" for n, label in parts if n])

    def problem_lists(self) -> list[tuple[str, list[str]]]:
        """Các dòng bị loại / cảnh báo để hiện trên trang (thiếu dữ liệu hiện riêng vì chặn gửi)."""
        lists = [
            ("Đã loại — email sai định dạng", [f"dòng {n}: {e}" for n, e in self.invalid]),
            ("Đã loại — email trùng (giữ dòng đầu)", [f"dòng {n}: {e} (trùng dòng {first})" for n, e, first in self.duplicates]),
            ("Đã loại — trong danh sách chặn", [f"dòng {n}: {e}" for n, e in self.suppressed]),
            ("Cảnh báo — ngoài domain PTIT (vẫn gửi)", [f"dòng {n}: {e}" for n, e in self.outside_domain]),
        ]
        return [(title, lines) for title, lines in lists if lines]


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
        + [(row, email, "Trong danh sách chặn") for row, email in report.suppressed]
    )
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\n")
    writer.writerow(["Dòng Excel", "Email", "Lỗi"])
    for row, email, error in sorted(errors, key=lambda e: e[0]):
        writer.writerow([row, _cell(email), _cell(error)])
    return out.getvalue().encode("utf-8-sig")
