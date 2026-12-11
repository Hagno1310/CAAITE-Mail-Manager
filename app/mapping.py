"""Bảng map (SPEC mục 4.2 — Bước 4): mỗi biến lấy giá trị từ cột Excel, trường khoá học hoặc giá trị cố định.

Dạng lưu (campaigns.mapping, templates.last_mapping):
    {"email_column": "Email", "variables": {"ho_ten": {"source": "column", "value": "Họ và tên"}, ...}}
`source` là "column" (value = tên cột), "course" (value = tên trường khoá học) hoặc "fixed" (value = giá trị).
`unsubscribe_url` do hệ thống sinh, không nằm trong bảng map.
"""

import re

from app.moodle import fold

SYSTEM_VARIABLES = {"unsubscribe_url"}
EMAIL_KEYS = {"email", "e_mail", "mail", "dia_chi_email"}


def key(name: str) -> str:
    """Tên để so khớp: bỏ dấu, chữ thường, khoảng trắng → `_`.

    Bỏ thêm chữ "và" để cột "Họ và tên" khớp biến `ho_ten` (demo #9).
    ponytail: bỏ mọi từ thành "va" sau khi bỏ dấu (cả "vá", "vả"); thêm danh sách từ bỏ nếu khớp nhầm.
    """
    return "_".join(w for w in re.split(r"[\s_]+", fold(name)) if w and w != "va")


def _still_valid(entry, columns, course_fields) -> bool:
    source, value = entry.get("source"), entry.get("value")
    return (source == "column" and value in columns) or (source == "course" and value in course_fields) \
        or (source == "fixed" and bool(value))


def suggest(variables, columns: list[str], course_fields, saved: dict | None = None) -> dict:
    """Bảng map gợi ý: lấy lại bảng map đã lưu (cột nhớ theo tên đã chuẩn hoá, chỉ khi file còn cột đó),
    biến còn lại tự map khi trùng tên (sau chuẩn hoá) với cột Excel, rồi tới trường khoá học."""
    saved = saved or {}
    saved_vars = saved.get("variables") or {}
    by_column = {key(c): c for c in reversed(columns)}  # trùng key → cột đứng trước thắng
    by_field = {key(f): f for f in course_fields}
    result = {}
    for var in variables:
        entry = dict(saved_vars.get(var) or {})
        if entry.get("source") == "column":  # cột "Ho va ten" đã lưu vẫn khớp cột "Họ và tên" của file mới
            entry["value"] = by_column.get(key(entry.get("value") or ""))
        if _still_valid(entry, columns, course_fields):
            result[var] = entry
        elif (col := by_column.get(key(var))) is not None:
            result[var] = {"source": "column", "value": col}
        elif (field := by_field.get(key(var))) is not None:
            result[var] = {"source": "course", "value": field}
    email = by_column.get(key(saved.get("email_column") or ""))
    if email is None:
        email = next((c for c in columns if key(c) in EMAIL_KEYS), None)
    return {"email_column": email, "variables": result}


def from_form(form, variables, columns: list[str], course_fields) -> tuple[dict, list[str]]:
    """Form bước 4 → (bảng map, lỗi). Mỗi biến: `var:<tên>` = "column:<cột>" | "course:<trường>" | "fixed",
    kèm `fixed:<tên>` khi chọn giá trị cố định."""
    errors = []
    email = form.get("email_column", "")
    if email not in columns:
        errors.append("Chưa chọn cột email người nhận")
    result = {}
    for var in variables:
        source, _, value = form.get(f"var:{var}", "").partition(":")
        if source == "fixed":
            value = form.get(f"fixed:{var}", "").strip()
            if not value:
                errors.append(f"Biến {var} chưa nhập giá trị cố định")
                continue
        entry = {"source": source, "value": value}
        if source not in ("column", "course", "fixed") or not _still_valid(entry, columns, course_fields):
            errors.append(f"Biến {var} chưa chọn nguồn")
            continue
        result[var] = entry
    return {"email_column": email, "variables": result}, errors


def gaps(saved: dict, variables, columns: list[str], course_fields) -> list[str]:
    """Bảng map đã lưu so với mẫu mail / file / khoá học hiện tại: lỗi cần map lại (rỗng = dùng được).

    Mẫu mail thêm biến, khoá học khác thiếu trường, … đều đưa người dùng về bước 4.
    """
    errors = [] if saved.get("email_column") in columns else ["Chưa chọn cột email người nhận"]
    entries = saved.get("variables") or {}
    return errors + [f"Biến {var} chưa chọn nguồn" for var in variables
                     if not _still_valid(entries.get(var) or {}, columns, course_fields)]


def values_for(saved: dict, course_values: dict, recipient_data: dict) -> dict:
    """Giá trị các biến cho một người nhận — dùng chung cho xem trước, gửi thử và gửi thật.

    `recipient_data` = campaign_recipients.data (biến lấy từ cột Excel); `course_values` = moodle.snapshot_values().
    """
    values = {}
    for var, m in saved["variables"].items():
        if m["source"] == "column":
            values[var] = recipient_data.get(var)
        elif m["source"] == "course":
            values[var] = course_values.get(m["value"])
        else:
            values[var] = m["value"]
    return values
