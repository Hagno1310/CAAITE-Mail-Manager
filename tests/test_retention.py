"""#20: xoá dữ liệu người nhận cũ sau RECIPIENT_RETENTION_DAYS (SPEC mục 8, Nghị định 13/2023)."""

import pytest

from app import worker
from tests.moodle_fakes import FakeMoodle, make_client
from tests.test_checks_route import sql
from tests.test_mailer import FakeSMTP
from tests.test_send_campaign import draft_after_test_send, launch, run_worker


@pytest.fixture
def client(signed_in_client):
    signed_in_client.app.state.moodle = make_client(FakeMoodle())
    signed_in_client.app.state.smtp_factory = FakeSMTP
    FakeSMTP.sent, FakeSMTP.error = [], None
    return signed_in_client


def counts(client, cid):
    return (sql(client, "SELECT count(*) FROM campaign_recipients WHERE campaign_id = :c", c=cid).scalar_one(),
            sql(client, "SELECT count(*) FROM campaign_rows WHERE campaign_id = :c", c=cid).scalar_one())


def test_old_finished_campaign_loses_recipient_data_but_keeps_totals(client):
    old, recent = draft_after_test_send(client, 2), draft_after_test_send(client, 2)
    for cid in (old, recent):
        launch(client, cid, 2)
    run_worker(client)
    sql(client, "UPDATE campaigns SET finished_at = now() - interval '181 days' WHERE id = :c", c=old)
    sql(client, "INSERT INTO suppressions (email, reason) VALUES ('keep@ptit.edu.vn', 'unsubscribe')")

    worker.purge_old_data(client.app.state.engine, 180)

    assert counts(client, old) == (0, 0)
    assert counts(client, recent) == (2, 2)
    assert sql(client, "SELECT status, total, sent FROM campaigns WHERE id = :c", c=old).one() == ("done", 2, 2)
    assert sql(client, "SELECT count(*) FROM suppressions").scalar_one() == 1
    page = client.get(f"/campaigns/{old}").text
    assert "đã được xoá" in page and "180 ngày" in page


def test_abandoned_old_draft_loses_uploaded_rows(client):
    cid = draft_after_test_send(client, 2)
    sql(client, "UPDATE campaigns SET created_at = now() - interval '181 days' WHERE id = :c", c=cid)
    worker.purge_old_data(client.app.state.engine, 180)
    assert counts(client, cid) == (0, 0)
    assert sql(client, "SELECT status FROM campaigns WHERE id = :c", c=cid).scalar_one() == "draft"


def test_sending_campaign_is_never_purged(client):
    cid = draft_after_test_send(client, 1)
    launch(client, cid, 1)
    sql(client, "UPDATE campaigns SET status = 'paused', created_at = now() - interval '400 days' WHERE id = :c", c=cid)
    worker.purge_old_data(client.app.state.engine, 180)
    assert counts(client, cid) == (1, 1)


def test_purge_runs_at_most_daily(client, monkeypatch):
    calls = []
    monkeypatch.setattr(worker, "purge_old_data", lambda engine, days: calls.append(days))
    client.app.state.last_purge = 0
    for _ in range(3):
        worker.maybe_purge(client.app, now=1_000_000)
    worker.maybe_purge(client.app, now=1_000_000 + 25 * 3600)
    assert calls == [180, 180]
