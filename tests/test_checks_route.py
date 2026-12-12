"""Bước 5 qua HTTP: kiểm tra danh sách người nhận sau khi lưu bảng map (SPEC mục 4.2).

Mẫu mail test có biến ho_ten, ten_khoa (tests/test_mail_templates.GOOD).
"""

import pytest
from sqlalchemy import text

from tests.moodle_fakes import FakeMoodle, make_client
from tests.recipient_files import csv_bytes
from tests.test_campaigns import new_draft, new_template

MAP_FORM = {"email_column": "Email", "var:ho_ten": "column:Họ và tên", "var:ten_khoa": "course:course_fullname"}


@pytest.fixture
def client(signed_in_client):
    signed_in_client.app.state.moodle = make_client(FakeMoodle())
    return signed_in_client


def mapped_draft(client, lines: str, tid=None) -> int:
    cid = new_draft(client, tid or new_template(client))
    client.post(f"/campaigns/{cid}/course", data={"course_id": 7})
    client.post(f"/campaigns/{cid}/upload", files={"file": ("ds.csv", csv_bytes("Email,Họ và tên\n" + lines))})
    assert client.post(f"/campaigns/{cid}/mapping", data=MAP_FORM).status_code == 303
    return cid


def sql(client, statement: str, **params):
    with client.app.state.engine.begin() as c:
        return c.execute(text(statement), params)


def test_summary_and_error_lines_after_mapping(client):
    sql(client, "INSERT INTO suppressions (email, reason) VALUES ('chan@ptit.edu.vn', 'unsubscribe')")
    cid = mapped_draft(client, "a@stu.ptit.edu.vn,An\nA@stu.ptit.edu.vn,An\nsai-email,X\n"
                                 "CHAN@ptit.edu.vn,C\ng@gmail.com,G\nb@ptit.edu.vn,\n")
    page = client.get(f"/campaigns/{cid}").text
    assert "Bước 5: kiểm tra dữ liệu" in page
    assert ("Sẽ gửi 2 người (1 người ngoài PTIT — vẫn gửi) · Đã loại 3: 1 trùng, 1 sai định dạng, "
            "1 không nhận mail nữa · 1 dòng thiếu dữ liệu") in page
    assert "dòng Excel số 7 — thiếu cột \"Họ và tên\"" in page
    assert "Chưa sang được bước 6" in page


def test_valid_rows_become_pending_recipients(client):
    cid = mapped_draft(client, "a@stu.ptit.edu.vn,An\nsai,X\n")
    got = sql(client, "SELECT email, row_number, data->>'ho_ten', status FROM campaign_recipients WHERE campaign_id = :c",
              c=cid).all()
    assert got == [("a@stu.ptit.edu.vn", 2, "An", "pending")]


def test_errors_csv_download(client):
    cid = mapped_draft(client, "a@stu.ptit.edu.vn,\n=1+1,X\n")
    r = client.get(f"/campaigns/{cid}/errors.csv")
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("text/csv")
    assert "attachment" in r.headers["content-disposition"]
    assert r.content.decode("utf-8-sig").splitlines()[1:] == ['2,a@stu.ptit.edu.vn,"Thiếu cột ""Họ và tên"""', "3,'=1+1,Email sai định dạng"]


def test_people_already_sent_this_course_are_warned_and_can_be_skipped(client):
    old = mapped_draft(client, "a@stu.ptit.edu.vn,An\n")
    sql(client, "UPDATE campaigns SET status = 'done' WHERE id = :c", c=old)
    sql(client, "UPDATE campaign_recipients SET status = 'sent' WHERE campaign_id = :c", c=old)

    cid = mapped_draft(client, "a@stu.ptit.edu.vn,An\nb@stu.ptit.edu.vn,Bình\n")
    page = client.get(f"/campaigns/{cid}?step=5").text
    assert f"1 người đã được gửi mail về khoá này trong đợt #{old}" in page
    assert 'name="skip_sent"' in page and "checked" not in page.split('name="skip_sent"')[1].split(">")[0]

    assert client.post(f"/campaigns/{cid}/check", data={"skip_sent": "1"}).status_code == 303
    statuses = dict(sql(client, "SELECT email, status FROM campaign_recipients WHERE campaign_id = :c", c=cid).all())
    assert statuses == {"a@stu.ptit.edu.vn": "skipped", "b@stu.ptit.edu.vn": "pending"}
    assert "checked" in client.get(f"/campaigns/{cid}?step=5").text.split('name="skip_sent"')[1].split(">")[0]

    client.post(f"/campaigns/{cid}/mapping", data=MAP_FORM)  # lưu lại bảng map: vẫn giữ lựa chọn bỏ qua
    assert sql(client, "SELECT status FROM campaign_recipients WHERE campaign_id = :c AND email = 'a@stu.ptit.edu.vn'",
               c=cid).scalar_one() == "skipped"


def test_page_says_when_saved_recipients_are_out_of_date(client):
    cid = mapped_draft(client, "a@stu.ptit.edu.vn,An\nb@stu.ptit.edu.vn,B\n")
    assert "Kết quả kiểm tra đã thay đổi" not in client.get(f"/campaigns/{cid}").text
    sql(client, "INSERT INTO suppressions (email, reason) VALUES ('b@stu.ptit.edu.vn', 'manual')")
    assert "Kết quả kiểm tra đã thay đổi" in client.get(f"/campaigns/{cid}").text
    client.post(f"/campaigns/{cid}/check")
    assert "Kết quả kiểm tra đã thay đổi" not in client.get(f"/campaigns/{cid}").text
    emails = sql(client, "SELECT email FROM campaign_recipients WHERE campaign_id = :c", c=cid).scalars().all()
    assert emails == ["a@stu.ptit.edu.vn"]


def test_reupload_drops_recipients_and_goes_back_to_mapping(client):
    cid = mapped_draft(client, "a@stu.ptit.edu.vn,An\n")
    client.post(f"/campaigns/{cid}/upload", files={"file": ("ds.csv", csv_bytes("Email,Họ và tên\nb@ptit.edu.vn,B\n"))})
    assert sql(client, "SELECT count(*) FROM campaign_recipients WHERE campaign_id = :c", c=cid).scalar_one() == 0
    assert "Bước 5: kiểm tra dữ liệu" not in client.get(f"/campaigns/{cid}").text


def test_mapping_preview_uses_first_row_and_unsaved_choices(client):
    cid = mapped_draft(client, "a@stu.ptit.edu.vn,An <b>\nb@stu.ptit.edu.vn,Bình\n")
    r = client.post(f"/campaigns/{cid}/mapping/preview", data={**MAP_FORM, "var:ten_khoa": ""}).json()
    assert r["row_number"] == 2 and r["email"] == "a@stu.ptit.edu.vn"
    assert "An &lt;b&gt;</mark>" in r["html"] and "mt-miss" in r["html"]  # tên khoá chưa ghép → đỏ
    assert sql(client, "SELECT mapping->'variables'->'ten_khoa'->>'source' FROM campaigns WHERE id=:c", c=cid).scalar() == "course"  # không lưu
