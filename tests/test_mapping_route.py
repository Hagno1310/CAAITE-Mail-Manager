"""Bước 4 qua HTTP: map biến, lưu vào đợt gửi và nhớ theo mẫu mail (SPEC mục 4.2).

Mẫu mail test có biến ho_ten, ten_khoa và unsubscribe_url (tests/test_mail_templates.GOOD).
"""

import pytest

from tests.moodle_fakes import FakeMoodle, make_client
from tests.recipient_files import csv_bytes
from tests.test_campaigns import new_draft, new_template

FILE = csv_bytes("Email,Họ và tên\na@stu.ptit.edu.vn,Nguyễn Văn A\n")


@pytest.fixture
def client(signed_in_client):
    signed_in_client.app.state.moodle = make_client(FakeMoodle())
    return signed_in_client


def draft_with_upload(client, tid, content=FILE):
    cid = new_draft(client, tid)
    client.post(f"/campaigns/{cid}/course", data={"course_id": 7})
    assert client.post(f"/campaigns/{cid}/upload", files={"file": ("ds.csv", content)}).status_code == 303
    return cid


def selected(page: str, value: str) -> bool:
    return f'value="{value}" selected' in page


def test_column_ho_va_ten_is_auto_mapped_to_ho_ten_and_email_column_preselected(client):
    page = client.get(f"/campaigns/{draft_with_upload(client, new_template(client))}").text
    assert "Bước 4: ghép thông tin vào mail" in page
    assert selected(page, "column:Họ và tên")
    assert selected(page, "Email")
    assert "Hệ thống tự tạo link huỷ nhận mail" in page  # unsubscribe_url không chọn được


def test_saved_mapping_is_reused_by_next_campaign_of_same_template(client):
    tid = new_template(client)
    cid = draft_with_upload(client, tid)
    r = client.post(f"/campaigns/{cid}/mapping", data={
        "email_column": "Email", "var:ho_ten": "column:Họ và tên", "var:ten_khoa": "fixed", "fixed:ten_khoa": "AI cơ bản",
    })
    assert r.status_code == 303
    assert "Đã lưu" in client.get(f"/campaigns/{cid}?step=4").text

    other = draft_with_upload(client, tid, csv_bytes("Tên đầy đủ,Họ và tên,Email\nx,y,b@ptit.edu.vn\n"))
    page = client.get(f"/campaigns/{other}").text
    assert selected(page, "fixed") and 'value="AI cơ bản"' in page
    assert selected(page, "column:Họ và tên") and selected(page, "Email")


def test_missing_email_column_is_refused(client):
    cid = draft_with_upload(client, new_template(client))
    r = client.post(f"/campaigns/{cid}/mapping", data={"var:ho_ten": "column:Họ và tên", "var:ten_khoa": "course:course_fullname"})
    assert r.status_code == 400
    assert "Chưa chọn cột email người nhận" in r.text
    assert selected(r.text, "course:course_fullname")  # giữ lựa chọn đã nhập


def test_draft_page_speaks_plain_language(client):
    """#22: người dùng non-tech không gặp tên kỹ thuật trên màn hình."""
    import re

    page = client.get(f"/campaigns/{draft_with_upload(client, new_template(client))}").text
    visible = re.sub(r"<[^>]+>", " ", re.sub(r"<(script|style)\b.*?</\1>", " ", page, flags=re.S))
    assert "course_" not in visible
    assert "map biến" not in visible.lower() and "bảng map" not in visible.lower()
    assert "Họ tên" in visible and "Tên khoá học" in visible
