"""Bước 6: gửi thử (SPEC mục 4.2 — Bước 6, mục 6 — Chế độ dev)."""

import email.policy

import pytest

from tests.conftest import STAFF_EMAIL
from tests.moodle_fakes import FakeMoodle, make_client
from tests.support import BASE_ENV
from tests.test_checks_route import mapped_draft, sql
from tests.test_mailer import FakeSMTP

DEV = BASE_ENV["DEV_MAIL_REDIRECT"]


@pytest.fixture
def client(signed_in_client):
    signed_in_client.app.state.moodle = make_client(FakeMoodle())
    signed_in_client.app.state.smtp_factory = FakeSMTP
    FakeSMTP.sent, FakeSMTP.error = [], None
    yield signed_in_client
    # Chế độ dev: không mail nào đi tới địa chỉ khác DEV_MAIL_REDIRECT (SPEC mục 10 — Kiểm thử tối thiểu)
    assert all(m["To"] == DEV for m in FakeSMTP.sent)


def body(msg) -> str:
    msg = email.message_from_bytes(msg.as_bytes(), policy=email.policy.default)
    return msg.get_body(("html",)).get_content()


def campaign(client, cid):
    return sql(client, "SELECT tested_at, tested_by, test_hash FROM campaigns WHERE id = :c", c=cid).one()


def test_form_defaults_to_signed_in_user(client):
    cid = mapped_draft(client, "a@stu.ptit.edu.vn,An\n")
    assert f'name="emails" value="{STAFF_EMAIL}"' in client.get(f"/campaigns/{cid}").text


def test_test_send_goes_to_dev_redirect_with_prefixes_and_is_recorded(client):
    cid = mapped_draft(client, "a@stu.ptit.edu.vn,Nguyễn Văn An\nb@stu.ptit.edu.vn,Trần Bình\n")
    r = client.post(f"/campaigns/{cid}/test", data={"emails": "x@ptit.edu.vn, Y@ptit.edu.vn", "i": "2"})
    assert r.status_code == 303
    assert [m["Subject"].split("] [TEST] ")[0] for m in FakeSMTP.sent] == ["[DEV → x@ptit.edu.vn", "[DEV → y@ptit.edu.vn"]
    assert "Chào Trần Bình" in body(FakeSMTP.sent[0])  # mail của người nhận đang xem trước
    tested_at, tested_by, test_hash = campaign(client, cid)
    assert tested_at is not None and tested_by == STAFF_EMAIL and test_hash
    assert "Đã gửi thử tới x@ptit.edu.vn, y@ptit.edu.vn" in client.get(f"/campaigns/{cid}").text
    count = sql(client, "SELECT count(*) FROM campaign_recipients WHERE campaign_id = :c", c=cid).scalar_one()
    assert count == 2  # gửi thử không tạo người nhận


def test_unsubscribe_links_in_dev_test_mail_belong_to_the_dev_mailbox_not_the_student(client):
    from app import unsubscribe

    cid = mapped_draft(client, "a@stu.ptit.edu.vn,An\n")
    client.post(f"/campaigns/{cid}/test", data={"emails": "x@ptit.edu.vn"})
    msg = FakeSMTP.sent[0]
    student = unsubscribe.make_token("a@stu.ptit.edu.vn", BASE_ENV["SECRET_KEY"])
    tester = unsubscribe.make_token(DEV, BASE_ENV["SECRET_KEY"])
    assert student not in msg["List-Unsubscribe"] and student not in body(msg)
    assert tester in msg["List-Unsubscribe"] and tester in body(msg)


@pytest.mark.parametrize("emails", ["", "khong-phai-email", "a@ptit.edu.vn b@ptit.edu.vn c@ptit.edu.vn d@ptit.edu.vn"])
def test_test_addresses_must_be_one_to_three_valid_emails(client, emails):
    cid = mapped_draft(client, "a@stu.ptit.edu.vn,An\n")
    client.post(f"/campaigns/{cid}/test", data={"emails": emails})
    assert FakeSMTP.sent == []
    assert "Nhập 1–3 email" in client.get(f"/campaigns/{cid}").text
    assert campaign(client, cid).tested_at is None


def test_smtp_error_is_shown_verbatim_and_nothing_recorded(client):
    import smtplib

    FakeSMTP.error = smtplib.SMTPResponseException(554, b"Message rejected: Email address is not verified.")
    cid = mapped_draft(client, "a@stu.ptit.edu.vn,An\n")
    client.post(f"/campaigns/{cid}/test", data={"emails": "x@ptit.edu.vn"})
    assert "554 Message rejected: Email address is not verified." in client.get(f"/campaigns/{cid}").text
    assert campaign(client, cid).tested_at is None


def test_no_test_send_while_rows_are_missing_data(client):
    cid = mapped_draft(client, "a@stu.ptit.edu.vn,An\nb@stu.ptit.edu.vn,\n")
    client.post(f"/campaigns/{cid}/test", data={"emails": "x@ptit.edu.vn"})
    assert FakeSMTP.sent == [] and campaign(client, cid).tested_at is None
    assert "Chưa gửi thử được: còn dòng thiếu dữ liệu" in client.get(f"/campaigns/{cid}").text


def test_changing_recipients_after_test_send_invalidates_it(client):
    old = mapped_draft(client, "a@stu.ptit.edu.vn,An\n")
    sql(client, "UPDATE campaigns SET status = 'done' WHERE id = :c", c=old)
    sql(client, "UPDATE campaign_recipients SET status = 'sent' WHERE campaign_id = :c", c=old)
    cid = mapped_draft(client, "a@stu.ptit.edu.vn,An\nb@stu.ptit.edu.vn,Bình\n")
    client.post(f"/campaigns/{cid}/test", data={"emails": "x@ptit.edu.vn"})
    assert "Nội dung đã thay đổi kể từ lần gửi thử" not in client.get(f"/campaigns/{cid}").text
    client.post(f"/campaigns/{cid}/check", data={"skip_sent": "1"})  # chỉ đổi trạng thái người nhận
    assert "Nội dung đã thay đổi kể từ lần gửi thử" in client.get(f"/campaigns/{cid}").text
