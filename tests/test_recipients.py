"""Đọc file người nhận (SPEC mục 4.2 — Bước 3)."""

from datetime import datetime

import pytest

from app import recipients
from tests.recipient_files import csv_bytes, xlsx

HEADER = ["Email", "Họ và tên", "Lớp"]


def test_csv_with_vietnamese_and_bom():
    up = recipients.read_recipient_file("ds.csv", csv_bytes("Email,Họ và tên\nan@stu.ptit.edu.vn,Nguyễn Văn Ân\n", bom=True))
    assert up.columns == ["Email", "Họ và tên"]
    assert up.rows == [(2, {"Email": "an@stu.ptit.edu.vn", "Họ và tên": "Nguyễn Văn Ân"})]


def test_csv_semicolon_delimiter():
    up = recipients.read_recipient_file("ds.csv", csv_bytes("Email;Lớp\na@x.vn;D21\n"))
    assert up.rows == [(2, {"Email": "a@x.vn", "Lớp": "D21"})]


def test_xlsx_with_several_sheets_needs_a_choice():
    content = xlsx({"K21": [HEADER, ["a@x.vn", "A", "D21"]], "K22": [HEADER, ["b@x.vn", "B", "D22"], ["c@x.vn", "C", "D22"]]})
    with pytest.raises(recipients.SheetChoiceNeeded) as e:
        recipients.read_recipient_file("ds.xlsx", content)
    assert e.value.sheets == [("K21", 1), ("K22", 2)]
    up = recipients.read_recipient_file("ds.xlsx", content, sheet="K22")
    assert up.sheet == "K22"
    assert [r[1]["Email"] for r in up.rows] == ["b@x.vn", "c@x.vn"]


def test_xlsx_single_sheet_needs_no_choice():
    up = recipients.read_recipient_file("ds.xlsx", xlsx({"DS": [HEADER, ["a@x.vn", "A", "D21"]]}))
    assert up.sheet == "DS" and len(up.rows) == 1


def test_cell_values_become_text():
    content = xlsx({"DS": [["Email", "Ngày sinh", "Mã", "Học phí", "Trống"],
                           ["a@x.vn", datetime(2004, 3, 9), 21001, 3500000.0, None]]})
    row = recipients.read_recipient_file("ds.xlsx", content).rows[0][1]
    assert row == {"Email": "a@x.vn", "Ngày sinh": "09/03/2004", "Mã": "21001", "Học phí": "3500000", "Trống": ""}


def test_empty_rows_skipped_but_excel_row_numbers_kept():
    content = xlsx({"DS": [HEADER, ["a@x.vn", "A", "D21"], [None, None, None], ["b@x.vn", "B", "D21"]]})
    assert [r[0] for r in recipients.read_recipient_file("ds.xlsx", content).rows] == [2, 4]


def test_blank_and_duplicate_headers_are_named():
    up = recipients.read_recipient_file("ds.csv", csv_bytes("Email,,Email\na,b,c\n"))
    assert up.columns == ["Email", "Cột 2", "Email (2)"]


def test_more_than_10000_rows_is_refused():
    text = "Email\n" + "".join(f"sv{i}@x.vn\n" for i in range(10_001))
    with pytest.raises(recipients.UploadError, match="10.000"):
        recipients.read_recipient_file("ds.csv", csv_bytes(text))


@pytest.mark.parametrize("filename, content, message", [
    ("ds.csv", "Email\nĐinh".encode("cp1258"), "UTF-8"),
    ("ds.xls", b"\xd0\xcf\x11\xe0", ".xlsx"),
    ("ds.pdf", b"%PDF", ".xlsx"),
    ("ds.xlsx", b"not a zip", "(?i)không đọc được"),
    ("ds.csv", b"", "trống"),
])
def test_bad_files_give_clear_errors(filename, content, message):
    with pytest.raises(recipients.UploadError, match=message):
        recipients.read_recipient_file(filename, content)


# --- Lỗi tìm thấy khi review ---

from tests.recipient_files import with_stale_dimension  # noqa: E402


@pytest.mark.parametrize("ref", ["A1", "A1:XFD30000"])
def test_xlsx_wrong_dimension_tag_is_ignored(ref):
    content = with_stale_dimension(xlsx({"DS": [HEADER, ["a@x.vn", "A", "D21"], ["b@x.vn", "B", "D22"]]}), ref)
    up = recipients.read_recipient_file("ds.xlsx", content)
    assert up.columns == HEADER
    assert [r[1]["Email"] for r in up.rows] == ["a@x.vn", "b@x.vn"]


def test_trailing_blank_header_cells_are_not_columns():
    content = xlsx({"DS": [["Email", "Tên", None, None], ["a@x.vn", "A", None, None]]})
    assert recipients.read_recipient_file("ds.xlsx", content).columns == ["Email", "Tên"]


@pytest.mark.parametrize("text, columns, first", [
    ('a;b\n"x;y";1\n', ["a", "b"], {"a": "x;y", "b": "1"}),
    ('"Họ, tên";email\nAn;a@x.vn\n', ["Họ, tên", "email"], {"Họ, tên": "An", "email": "a@x.vn"}),
    ("Email\tTên\na@x.vn\tAn\n", ["Email", "Tên"], {"Email": "a@x.vn", "Tên": "An"}),
])
def test_csv_delimiter_detection(text, columns, first):
    up = recipients.read_recipient_file("ds.csv", csv_bytes(text))
    assert up.columns == columns and up.rows[0][1] == first


def test_row_with_more_cells_than_header_is_refused_with_row_number():
    with pytest.raises(recipients.UploadError, match="dòng 3"):
        recipients.read_recipient_file("ds.csv", csv_bytes("Email,Tên\na@x.vn,A\nb@x.vn,B,thừa\n"))


def test_header_only_file_is_refused():
    with pytest.raises(recipients.UploadError, match="không có dòng dữ liệu"):
        recipients.read_recipient_file("ds.csv", csv_bytes("Email,Tên\n"))


@pytest.mark.parametrize("error_value", ["#N/A", "#VALUE!", "#REF!"])
def test_excel_error_values_count_as_empty(error_value):
    up = recipients.read_recipient_file("ds.csv", csv_bytes(f"Email,Tên\na@x.vn,{error_value}\n"))
    assert up.rows[0][1]["Tên"] == ""


def test_sheet_chooser_stops_counting_at_limit():
    big = [HEADER] + [[f"sv{i}@x.vn", "A", "D"] for i in range(10_050)]
    with pytest.raises(recipients.SheetChoiceNeeded) as e:
        recipients.read_recipient_file("ds.xlsx", xlsx({"Lớn": big, "Nhỏ": [HEADER, ["a@x.vn", "A", "D"]]}))
    assert e.value.sheets == [("Lớn", recipients.MAX_ROWS + 1), ("Nhỏ", 1)]


def test_pending_upload_survives_a_failed_sheet_read_and_has_a_memory_cap():
    pending = recipients.PendingUploads()
    token = pending.put(1, "a.xlsx", b"x")
    assert pending.get(token, 1).content == b"x"
    assert pending.get(token, 1).filename == "a.xlsx"  # chưa xoá cho tới khi đọc thành công
    pending.discard(token)
    assert pending.get(token, 1) is None
    assert pending.get(pending.put(2, "b.xlsx", b"y"), 1) is None  # sai đợt gửi
    tokens = [pending.put(3, "c.xlsx", b"z" * (recipients.PENDING_MAX_BYTES // 3 + 1)) for _ in range(4)]
    assert pending.get(tokens[0], 3) is None  # bản cũ nhất bị bỏ khi vượt giới hạn RAM
    assert pending.get(tokens[-1], 3) is not None


def test_xlsx_that_expands_too_much_is_refused(monkeypatch):
    monkeypatch.setattr(recipients, "MAX_XLSX_UNCOMPRESSED", 200_000)
    content = xlsx({"DS": [["Email", "Ghi chú"]] + [[f"sv{i}@x.vn", "a" * 1000 + str(i)] for i in range(300)]})
    assert len(content) < 200_000  # nén rất nhỏ nhưng giải nén lớn
    with pytest.raises(recipients.UploadError, match="quá lớn khi giải nén"):
        recipients.read_recipient_file("ds.xlsx", content)


@pytest.mark.parametrize("header", ["Số điện thoại", "SĐT", "sdt", "Phone", "Mobile", "Điện thoại"])
def test_phone_numbers_get_back_their_leading_zero(header):
    content = xlsx({"DS": [["Email", header], ["a@x.vn", 912345678], ["b@x.vn", "0987654321"], ["c@x.vn", 2438123456]]})
    phones = [r[1][header] for r in recipients.read_recipient_file("ds.xlsx", content).rows]
    assert phones == ["0912345678", "0987654321", "2438123456"]


def test_nine_digit_numbers_in_other_columns_are_left_alone():
    content = xlsx({"DS": [["Email", "Mã sinh viên"], ["a@x.vn", 912345678]]})
    assert recipients.read_recipient_file("ds.xlsx", content).rows[0][1]["Mã sinh viên"] == "912345678"
