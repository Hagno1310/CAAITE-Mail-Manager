"""Xác nhận gửi + worker gửi (SPEC mục 4.2 — Bước 6, mục 6 — Worker; ADR 0002)."""

import smtplib

import pytest

from app import worker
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
    assert all(m["To"] == DEV for m in FakeSMTP.sent)  # dev: không mail nào lọt ra ngoài


def students(n: int) -> str:
    return "".join(f"sv{i}@stu.ptit.edu.vn,Sinh viên {i}\n" for i in range(1, n + 1))


def draft_after_test_send(client, n: int) -> int:
    cid = mapped_draft(client, students(n))
    assert client.post(f"/campaigns/{cid}/test", data={"emails": "x@ptit.edu.vn"}).status_code == 303
    FakeSMTP.sent.clear()
    return cid


def launch(client, cid, count, reply_to="tuyensinh@ptitai.org"):
    return client.post(f"/campaigns/{cid}/launch", data={"confirm_count": str(count), "reply_to": reply_to})


def run_worker(client, ticks=20):
    for _ in range(ticks):
        worker.tick(client.app, sleep=lambda s: None)


def status(client, cid):
    return sql(client, "SELECT status, total, sent, failed FROM campaigns WHERE id = :c", c=cid).one()


def recipient_statuses(client, cid):
    return dict(sql(client, "SELECT status, count(*) FROM campaign_recipients WHERE campaign_id = :c GROUP BY status",
                    c=cid).all())


def test_launch_requires_a_matching_test_send(client):
    cid = mapped_draft(client, students(2))
    r = launch(client, cid, 2)
    assert status(client, cid).status == "draft"
    assert "Gửi thử ít nhất một lần" in client.get(r.headers["location"]).text


def test_launch_refuses_when_content_changed_since_test(client):
    cid = draft_after_test_send(client, 2)
    sql(client, "INSERT INTO suppressions (email, reason) VALUES ('sv2@stu.ptit.edu.vn', 'manual')")
    r = launch(client, cid, 2)
    assert status(client, cid).status == "draft"
    assert "Nội dung đã thay đổi kể từ lần gửi thử" in client.get(r.headers["location"]).text


def test_launch_requires_typing_the_recipient_count(client):
    cid = draft_after_test_send(client, 3)
    r = launch(client, cid, 2)
    assert status(client, cid).status == "draft"
    assert "Gõ đúng số người nhận (3)" in client.get(r.headers["location"]).text


def test_launch_snapshots_content_and_dev_sends_only_first_five(client):
    cid = draft_after_test_send(client, 20)
    assert launch(client, cid, 20).status_code == 303
    snap = sql(client, "SELECT subject_snapshot, html_snapshot, mapping_snapshot, reply_to FROM campaigns WHERE id = :c",
               c=cid).one()
    assert snap.subject_snapshot == "Khoá {{ten_khoa}}" and "{{ho_ten}}" in snap.html_snapshot
    assert snap.mapping_snapshot["email_column"] == "Email" and snap.reply_to == "tuyensinh@ptitai.org"
    assert recipient_statuses(client, cid) == {"pending": 5, "skipped": 15}
    assert sql(client, "SELECT DISTINCT last_error FROM campaign_recipients WHERE campaign_id = :c AND status = 'skipped'",
               c=cid).scalar_one() == "dev mode"

    run_worker(client)
    assert status(client, cid) == ("done", 5, 5, 0)
    assert recipient_statuses(client, cid) == {"sent": 5, "skipped": 15}
    assert len(FakeSMTP.sent) == 5
    first = FakeSMTP.sent[0]
    assert first["Subject"].startswith("[DEV → sv1@stu.ptit.edu.vn] Khoá ") and "[TEST]" not in first["Subject"]
    assert first["Reply-To"] == "tuyensinh@ptitai.org" and first["X-MailTools-Campaign"] == str(cid)


def test_template_edited_after_launch_does_not_change_what_is_sent(client):
    cid = draft_after_test_send(client, 1)
    launch(client, cid, 1)
    tid = sql(client, "SELECT template_id FROM campaigns WHERE id = :c", c=cid).scalar_one()
    client.post(f"/templates/{tid}", data={"name": "x", "subject": "ĐỔI {{ten_khoa}}",
                                           "html": '<p>đổi</p><a href="{{unsubscribe_url}}">x</a>'})
    run_worker(client)
    assert "ĐỔI" not in FakeSMTP.sent[0]["Subject"]


def test_only_one_campaign_sends_at_a_time(client):
    a, b = draft_after_test_send(client, 1), draft_after_test_send(client, 1)
    launch(client, a, 1)
    launch(client, b, 1)
    worker.tick(client.app, sleep=lambda s: None)
    assert {status(client, a).status, status(client, b).status} == {"done", "scheduled"}
    run_worker(client)
    assert status(client, a).status == status(client, b).status == "done"


def test_rejected_mail_is_failed_with_smtp_error_verbatim(client):
    cid = draft_after_test_send(client, 1)
    launch(client, cid, 1)
    FakeSMTP.error = smtplib.SMTPResponseException(554, b"Message rejected")
    run_worker(client)
    assert status(client, cid) == ("done", 1, 0, 1)
    assert sql(client, "SELECT last_error FROM campaign_recipients WHERE campaign_id = :c", c=cid).scalar_one() \
        == "554 Message rejected"


def test_smtp_connection_failure_pauses_campaign_and_keeps_recipients_pending(client):
    class Down(FakeSMTP):
        def __init__(self, host, port, timeout):
            raise OSError("Connection refused")

    cid = draft_after_test_send(client, 2)
    launch(client, cid, 2)
    client.app.state.smtp_factory = Down
    run_worker(client)
    row = sql(client, "SELECT status, status_note FROM campaigns WHERE id = :c", c=cid).one()
    assert row.status == "paused" and "Connection refused" in row.status_note
    assert recipient_statuses(client, cid) == {"pending": 2}


def test_restart_puts_interrupted_recipients_back_to_pending_and_continues(client):
    cid = draft_after_test_send(client, 3)
    launch(client, cid, 3)
    worker.tick(client.app, sleep=lambda s: None, limit=0)  # chỉ chuyển sang sending
    sql(client, "UPDATE campaign_recipients SET status = 'sending' WHERE campaign_id = :c AND row_number = 2", c=cid)
    worker.recover(client.app.state.engine)  # như lúc app khởi động lại
    assert recipient_statuses(client, cid) == {"pending": 3}
    run_worker(client)
    assert status(client, cid) == ("done", 3, 3, 0)


def test_connection_lost_mid_batch_requeues_the_rest_and_reconnects(client):
    class DropsOnce(FakeSMTP):
        dropped = False

        def send_message(self, msg):
            if len(FakeSMTP.sent) == 1 and not DropsOnce.dropped:
                DropsOnce.dropped = True
                raise smtplib.SMTPServerDisconnected("Connection unexpectedly closed")
            super().send_message(msg)

    cid = draft_after_test_send(client, 3)
    launch(client, cid, 3)
    client.app.state.smtp_factory = DropsOnce
    run_worker(client)
    assert status(client, cid) == ("done", 3, 3, 0)
    assert len(FakeSMTP.sent) == 3


def test_recipient_suppressed_after_launch_is_not_sent(client):
    cid = draft_after_test_send(client, 2)
    launch(client, cid, 2)
    sql(client, "INSERT INTO suppressions (email, reason) VALUES ('sv2@stu.ptit.edu.vn', 'unsubscribe')")
    run_worker(client)
    assert len(FakeSMTP.sent) == 1
    assert recipient_statuses(client, cid) == {"sent": 1, "skipped": 1}
    assert status(client, cid) == ("done", 1, 1, 0)


def test_worker_never_sends_a_campaign_created_in_another_env(client):
    cid = draft_after_test_send(client, 1)
    launch(client, cid, 1)
    sql(client, "UPDATE campaigns SET env = 'prod' WHERE id = :c", c=cid)  # app này chạy dev
    run_worker(client)
    assert FakeSMTP.sent == [] and status(client, cid).status == "scheduled"


def test_cleared_reply_to_falls_back_to_default(client):
    cid = draft_after_test_send(client, 1)
    launch(client, cid, 1, reply_to="")
    assert sql(client, "SELECT reply_to FROM campaigns WHERE id = :c", c=cid).scalar_one() \
        == (client.app.state.settings.mail_reply_to or None)
