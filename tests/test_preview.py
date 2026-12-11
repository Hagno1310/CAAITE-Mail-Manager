"""Bước 6a: xem trước mail từng người nhận (SPEC mục 4.2 — Bước 6).

Mẫu mail test: tiêu đề "Khoá {{ten_khoa}}", HTML "Chào {{ho_ten}}" + link {{unsubscribe_url}}.
"""

import html

import pytest

from tests.moodle_fakes import COURSES, FakeMoodle, make_client
from tests.test_checks_route import mapped_draft, sql

COURSE_NAME = next(c["fullname"] for c in COURSES["courses"] if c["id"] == 7)


@pytest.fixture
def client(signed_in_client):
    signed_in_client.app.state.moodle = make_client(FakeMoodle())
    return signed_in_client


def preview_of(page: str) -> str:
    """HTML mail trong iframe srcdoc (đã bỏ escape thuộc tính)."""
    return html.unescape(page.split('srcdoc="', 1)[1].split('"', 1)[0])


def test_preview_renders_subject_and_body_with_real_data(client):
    cid = mapped_draft(client, "a@stu.ptit.edu.vn,Nguyễn Văn An\nb@stu.ptit.edu.vn,Trần Bình\n")
    page = client.get(f"/campaigns/{cid}").text
    assert "Bước 6: xem trước" in page
    assert "Người nhận 1/2" in page and "a@stu.ptit.edu.vn" in page
    assert f"Khoá {html.escape(COURSE_NAME)}" in page
    assert '<iframe class="mail-preview" sandbox srcdoc=' in page  # script trong mail không chạy
    mail = preview_of(page)
    assert "<h1>Chào Nguyễn Văn An</h1>" in mail
    assert "/unsubscribe/" in mail

    page2 = client.get(f"/campaigns/{cid}?i=2").text
    assert "Người nhận 2/2" in page2 and "Chào Trần Bình" in preview_of(page2)
    assert "Người nhận 2/2" in client.get(f"/campaigns/{cid}?i=99").text  # ngoài phạm vi → người cuối


def test_values_from_excel_are_escaped_in_preview(client):
    cid = mapped_draft(client, "a@stu.ptit.edu.vn,<img src=x onerror=alert(1)>\n")
    mail = preview_of(client.get(f"/campaigns/{cid}").text)
    assert "<img" not in mail and "&lt;img src=x onerror=alert(1)&gt;" in mail


def test_skipped_recipients_are_not_previewed(client):
    old = mapped_draft(client, "a@stu.ptit.edu.vn,An\n")
    sql(client, "UPDATE campaigns SET status = 'done' WHERE id = :c", c=old)
    sql(client, "UPDATE campaign_recipients SET status = 'sent' WHERE campaign_id = :c", c=old)
    cid = mapped_draft(client, "a@stu.ptit.edu.vn,An\nb@stu.ptit.edu.vn,Bình\n")
    client.post(f"/campaigns/{cid}/check", data={"skip_sent": "1"})
    page = client.get(f"/campaigns/{cid}").text
    assert "Người nhận 1/1" in page and "Chào Bình" in preview_of(page)


def test_no_preview_while_rows_are_missing_data(client):
    cid = mapped_draft(client, "a@stu.ptit.edu.vn,An\nb@stu.ptit.edu.vn,\n")
    page = client.get(f"/campaigns/{cid}").text
    assert "Chưa sang được bước 6" in page and "Bước 6: xem trước" not in page


def test_no_preview_while_saved_recipients_are_out_of_date(client):
    cid = mapped_draft(client, "a@stu.ptit.edu.vn,An\nb@stu.ptit.edu.vn,Bình\n")
    sql(client, "INSERT INTO suppressions (email, reason) VALUES ('b@stu.ptit.edu.vn', 'manual')")
    assert "Bước 6: xem trước" not in client.get(f"/campaigns/{cid}").text


def test_blank_course_field_cannot_be_mapped_and_sends_user_back_to_step4(client):
    cid = mapped_draft(client, "a@stu.ptit.edu.vn,An\n")  # ten_khoa ← course_fullname
    sql(client, "UPDATE campaigns SET course_snapshot = jsonb_set(course_snapshot, '{fields,course_fullname}', '\"\"') "
                "WHERE id = :c", c=cid)  # như khi lấy lại dữ liệu từ Moodle mà trường đã bị xoá trống
    page = client.get(f"/campaigns/{cid}").text
    assert "“Tên khoá học” chưa chọn lấy từ đâu" in page
    assert "Bước 6: xem trước" not in page
    assert 'value="course:course_fullname"' not in page  # không cho chọn trường trống


def test_going_back_to_an_earlier_step_hides_steps_5_and_6(client):
    cid = mapped_draft(client, "a@stu.ptit.edu.vn,An\n")
    page = client.get(f"/campaigns/{cid}?step=3").text
    assert "Bước 5: kiểm tra dữ liệu" not in page and "Bước 6: xem trước" not in page
