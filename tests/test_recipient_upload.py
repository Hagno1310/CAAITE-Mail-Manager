"""Bước 3 qua HTTP: upload file người nhận (SPEC mục 4.2)."""

import re

import pytest

from tests.moodle_fakes import FakeMoodle, make_client
from tests.recipient_files import csv_bytes, xlsx
from tests.test_campaigns import new_draft, new_template

HEADER = ["Email", "Họ và tên"]


@pytest.fixture
def client(signed_in_client):
    signed_in_client.app.state.moodle = make_client(FakeMoodle())
    return signed_in_client


@pytest.fixture
def cid(client):
    cid = new_draft(client, new_template(client))
    client.post(f"/campaigns/{cid}/course", data={"course_id": 7})
    return cid


def upload(client, cid, name, content):
    return client.post(f"/campaigns/{cid}/upload", files={"file": (name, content)})


def summary(client, cid):
    return client.get(f"/campaigns/{cid}?step=3").text


def test_csv_upload_shows_row_count_and_columns(client, cid):
    r = upload(client, cid, "ds.csv", csv_bytes("Email,Họ và tên\na@x.vn,Nguyễn Ân\nb@x.vn,Lê Bình\n"))
    assert r.status_code == 303
    page = summary(client, cid)  # như mở lại nháp
    assert "Bước 3" in page
    assert "ds.csv" in page and "2 người nhận" in page
    assert "Họ và tên" in page and "Nguyễn Ân" in page


def test_xlsx_with_two_sheets_asks_for_sheet_then_saves_chosen_one(client, cid):
    content = xlsx({"K21": [HEADER, ["a@x.vn", "A"]], "K22": [HEADER, ["b@x.vn", "B"], ["c@x.vn", "C"]]})
    r = upload(client, cid, "ds.xlsx", content)
    assert r.status_code == 303  # Post/Redirect/Get: F5 không gửi lại file
    page = summary(client, cid)
    assert "K21" in page and "K22" in page
    token = re.search(r'name="token" value="([^"]+)"', page)[1]
    r = client.post(f"/campaigns/{cid}/upload/sheet", data={"token": token, "sheet": "K22"})
    assert r.status_code == 303
    page = summary(client, cid)
    assert "Sheet K22" in page and "2 người nhận" in page


def test_reupload_replaces_all_rows(client, cid):
    upload(client, cid, "lan1.csv", csv_bytes("Email\na@x.vn\nb@x.vn\nc@x.vn\n"))
    upload(client, cid, "lan2.csv", csv_bytes("Email\nz@x.vn\n"))
    page = summary(client, cid)
    assert "lan2.csv" in page and "1 người nhận" in page and "a@x.vn" not in page


def test_too_many_rows_is_refused_and_previous_upload_kept(client, cid):
    upload(client, cid, "cu.csv", csv_bytes("Email\na@x.vn\n"))
    big = "Email\n" + "".join(f"sv{i}@x.vn\n" for i in range(10_001))
    r = upload(client, cid, "lon.csv", csv_bytes(big))
    assert r.status_code == 303
    page = summary(client, cid)
    assert "10.000 dòng người nhận" in page and "cu.csv" in page
    assert "10.000 dòng người nhận" not in summary(client, cid)  # thông báo chỉ hiện một lần


def test_bad_file_shows_error_on_step3(client, cid):
    r = upload(client, cid, "ds.xls", b"\xd0\xcf\x11\xe0")
    assert r.status_code == 303
    page = summary(client, cid)
    assert "Bước 3" in page and "Chỉ nhận file .xlsx" in page


def test_expired_or_unknown_sheet_choice_asks_to_upload_again(client, cid):
    r = client.post(f"/campaigns/{cid}/upload/sheet", data={"token": "khong-co", "sheet": "K21"})
    assert r.status_code == 303 and "upload lại" in summary(client, cid)


def test_sheet_chooser_survives_page_reload(client, cid):
    content = xlsx({"K21": [HEADER, ["a@x.vn", "A"]], "K22": [HEADER, ["b@x.vn", "B"]]})
    upload(client, cid, "ds.xlsx", content)
    assert "K22" in summary(client, cid)
    assert "K22" in summary(client, cid)  # F5 vẫn còn màn chọn sheet (file còn trong RAM)


def test_can_go_back_to_step2(client, cid):
    page = client.get(f"/campaigns/{cid}", params={"step": 2}).text
    assert "Bước 2" in page and "Lấy lại dữ liệu từ Moodle" in page


def test_oversized_request_is_refused_before_parsing(client, cid):
    r = upload(client, cid, "lon.csv", b"Email\n" + b"a" * (11 * 1024 * 1024))
    assert r.status_code == 413 and "10 MB" in r.text


def test_uploaded_file_is_never_spooled_to_disk():
    from starlette.formparsers import MultiPartParser

    from app import recipients
    assert MultiPartParser.spool_max_size > recipients.MAX_BYTES


def test_file_uploaded_before_course_is_chosen_still_lets_user_continue(client):
    """Hai tab: tab cũ còn form tải file khi bản nháp mới ở bước 2. Chọn khoá sau đó không được kẹt ở bước 3."""
    cid = new_draft(client, new_template(client))
    upload(client, cid, "ds.csv", csv_bytes("Email,Họ và tên\nan@stu.ptit.edu.vn,An\n"))
    client.post(f"/campaigns/{cid}/course", data={"course_id": 7})
    page = client.get(f"/campaigns/{cid}?step=3").text
    assert "Tiếp tục →" in page


def test_sample_file_downloads_and_uploads_cleanly(client, cid):
    """Nút "Tải file mẫu": file Excel đọc được ngay bằng chính bộ đọc của bước 3."""
    from app.recipients import read_recipient_file

    r = client.get("/campaigns/sample.xlsx")
    assert r.status_code == 200 and "spreadsheetml" in r.headers["content-type"]
    assert "attachment" in r.headers["content-disposition"]
    parsed = read_recipient_file("mau.xlsx", r.content)
    assert parsed.columns[:2] == ["Email", "Họ và tên"] and len(parsed.rows) == 2
    assert 'href="/campaigns/sample.xlsx"' in summary(client, cid)
