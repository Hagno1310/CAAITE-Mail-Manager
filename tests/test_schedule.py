"""Hẹn giờ gửi (SPEC mục 4.2 — Bước 6, 4.3, 6 — Worker)."""

from datetime import datetime, timedelta

import pytest

from app import worker
from app.render import VN_TZ
from tests.moodle_fakes import FakeMoodle, make_client
from tests.support import BASE_ENV
from tests.test_checks_route import sql
from tests.test_mailer import FakeSMTP
from tests.test_send_campaign import (
    draft_after_test_send,
    launch,
    recipient_statuses,
    run_worker,
    status,
)


@pytest.fixture
def client(signed_in_client):
    signed_in_client.app.state.moodle = make_client(FakeMoodle())
    signed_in_client.app.state.smtp_factory = FakeSMTP
    FakeSMTP.sent, FakeSMTP.error = [], None
    yield signed_in_client
    assert all(m["To"] == BASE_ENV["DEV_MAIL_REDIRECT"] for m in FakeSMTP.sent)


def vn_local(dt: datetime) -> str:
    """Giá trị ô datetime-local theo giờ Việt Nam."""
    return dt.astimezone(VN_TZ).strftime("%Y-%m-%dT%H:%M")


def schedule(client, cid, count, when: datetime):
    return client.post(f"/campaigns/{cid}/launch",
                       data={"confirm_count": str(count), "reply_to": "", "send_at": vn_local(when)})


def scheduled_at(client, cid):
    return sql(client, "SELECT scheduled_at FROM campaigns WHERE id = :c", c=cid).scalar_one()


def move_schedule(client, cid, hours_ago: float):
    sql(client, f"UPDATE campaigns SET scheduled_at = now() - interval '{hours_ago} hours' WHERE id = :c", c=cid)


def test_schedule_in_vietnam_time_waits_until_then(client):
    cid = draft_after_test_send(client, 2)
    when = datetime.now(VN_TZ).replace(second=0, microsecond=0) + timedelta(hours=3)
    assert schedule(client, cid, 2, when).status_code == 303
    assert status(client, cid).status == "scheduled"
    assert scheduled_at(client, cid) == when
    run_worker(client)
    assert FakeSMTP.sent == []
    move_schedule(client, cid, 0)  # tới giờ
    run_worker(client)
    assert status(client, cid) == ("done", 2, 2, 0)


def test_time_in_the_past_is_refused(client):
    cid = draft_after_test_send(client, 1)
    r = schedule(client, cid, 1, datetime.now(VN_TZ) - timedelta(hours=1))
    assert status(client, cid).status == "draft"
    assert "Thời điểm hẹn phải ở tương lai" in client.get(r.headers["location"]).text


@pytest.mark.parametrize("hours_late, expected", [(1.9, "done"), (2.1, "paused")])
def test_late_less_than_two_hours_sends_more_pauses(client, hours_late, expected):
    cid = draft_after_test_send(client, 1)
    schedule(client, cid, 1, datetime.now(VN_TZ) + timedelta(hours=1))
    move_schedule(client, cid, hours_late)  # như app tắt lúc tới giờ hẹn
    run_worker(client)
    row = sql(client, "SELECT status, status_note FROM campaigns WHERE id = :c", c=cid).one()
    assert row.status == expected
    if expected == "paused":
        assert row.status_note == "Quá giờ hẹn" and FakeSMTP.sent == []


def test_waiting_behind_a_long_campaign_is_not_late(client):
    cid = draft_after_test_send(client, 1)
    launch(client, cid, 1)
    move_schedule(client, cid, 3)  # hẹn từ 3 giờ trước nhưng một đợt khác vừa gửi xong
    sql(client, "INSERT INTO campaigns (name, status, env, finished_at) VALUES ('đợt dài', 'done', 'dev', now())")
    run_worker(client)
    assert status(client, cid).status == "done"


def test_scheduled_campaigns_go_in_scheduled_at_order(client):
    later, sooner = draft_after_test_send(client, 1), draft_after_test_send(client, 1)
    schedule(client, later, 1, datetime.now(VN_TZ) + timedelta(hours=2))
    schedule(client, sooner, 1, datetime.now(VN_TZ) + timedelta(hours=1))
    sql(client, "UPDATE campaigns SET scheduled_at = now() - interval '10 minutes' WHERE id = :c", c=later)
    sql(client, "UPDATE campaigns SET scheduled_at = now() - interval '20 minutes' WHERE id = :c", c=sooner)
    worker.tick(client.app, sleep=lambda s: None)
    assert (status(client, sooner).status, status(client, later).status) == ("done", "scheduled")


def test_unschedule_returns_to_draft_and_keeps_test_send_valid(client):
    cid = draft_after_test_send(client, 8)  # dev: 5 gửi, 3 bỏ qua khi bấm gửi
    schedule(client, cid, 8, datetime.now(VN_TZ) + timedelta(hours=1))
    assert recipient_statuses(client, cid) == {"pending": 5, "skipped": 3}
    assert "Huỷ hẹn" in client.get(f"/campaigns/{cid}").text
    assert client.post(f"/campaigns/{cid}/unschedule").status_code == 303
    row = sql(client, "SELECT status, subject_snapshot, html_snapshot, mapping_snapshot, scheduled_at, total "
                      "FROM campaigns WHERE id = :c", c=cid).one()
    assert tuple(row) == ("draft", None, None, None, None, 0)
    assert recipient_statuses(client, cid) == {"pending": 8}
    page = client.get(f"/campaigns/{cid}").text
    assert "Nội dung đã thay đổi kể từ lần gửi thử" not in page and "Gửi ngay" in page


def test_overdue_campaign_can_be_unscheduled_but_started_one_cannot(client):
    cid = draft_after_test_send(client, 1)
    schedule(client, cid, 1, datetime.now(VN_TZ) + timedelta(hours=1))
    move_schedule(client, cid, 3)
    run_worker(client)
    assert status(client, cid).status == "paused"
    assert client.post(f"/campaigns/{cid}/unschedule").status_code == 303

    started = draft_after_test_send(client, 1)
    launch(client, started, 1)
    run_worker(client)
    assert client.post(f"/campaigns/{started}/unschedule").status_code == 409


def test_waiting_behind_a_campaign_that_was_just_paused_is_not_late(client):
    blocker, queued = draft_after_test_send(client, 3), draft_after_test_send(client, 1)
    launch(client, blocker, 3)
    worker.tick(client.app, sleep=lambda s: None, limit=0)  # blocker bắt đầu gửi
    schedule(client, queued, 1, datetime.now(VN_TZ) + timedelta(hours=1))
    move_schedule(client, queued, 3)  # hẹn từ 3 giờ trước, chờ sau blocker
    worker.tick(client.app, sleep=lambda s: None, limit=0)  # worker thấy blocker còn đang gửi
    client.post(f"/campaigns/{blocker}/pause")
    worker.tick(client.app, sleep=lambda s: None, limit=0)
    assert status(client, queued).status == "sending"
