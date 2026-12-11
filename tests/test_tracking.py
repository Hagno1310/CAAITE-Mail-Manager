"""#16: theo dõi đợt gửi (SPEC mục 4.3)."""

import smtplib

import pytest

from tests.conftest import STAFF_EMAIL
from tests.moodle_fakes import FakeMoodle, make_client
from tests.test_checks_route import sql
from tests.test_mailer import FakeSMTP
from tests.test_send_campaign import Fails, draft_after_test_send, launch, run_worker


@pytest.fixture
def client(signed_in_client):
    signed_in_client.app.state.moodle = make_client(FakeMoodle())
    signed_in_client.app.state.smtp_factory = FakeSMTP
    FakeSMTP.sent, FakeSMTP.error = [], None
    return signed_in_client


@pytest.fixture
def sent_campaign(client):
    cid = draft_after_test_send(client, 3)
    launch(client, cid, 3)
    client.app.state.smtp_factory = Fails
    Fails.errors = [smtplib.SMTPResponseException(554, b"Message rejected: blacklisted")]
    run_worker(client)
    sql(client, "UPDATE campaign_recipients SET status = 'bounced' WHERE campaign_id = :c AND row_number = 3", c=cid)
    return cid


def test_list_shows_launched_campaigns_with_sender_progress_bounces_and_errors(client, sent_campaign):
    page = client.get("/campaigns").text
    assert "Đã gửi / đang gửi" in page and f'href="/campaigns/{sent_campaign}"' in page
    assert STAFF_EMAIL in page  # người bấm gửi
    assert "1/3" in page  # đã gửi / tổng (dòng 3 đã chuyển sang địa chỉ hỏng)
    row = page.split(f'href="/campaigns/{sent_campaign}"')[1].split("</tr>")[0]
    assert '<td class="num">1</td>' in row  # 1 địa chỉ hỏng, 1 lỗi


def test_drafts_live_in_their_own_tab(client, sent_campaign):
    draft = draft_after_test_send(client, 1)
    assert f'href="/campaigns/{draft}"' not in client.get("/campaigns").text
    assert f'href="/campaigns/{draft}"' in client.get("/campaigns?tab=drafts").text


def test_detail_filters_recipients_and_shows_smtp_error_verbatim(client, sent_campaign):
    page = client.get(f"/campaigns/{sent_campaign}?status=failed").text
    assert "554 Message rejected: blacklisted" in page
    assert "sv1@stu.ptit.edu.vn" in page and "sv2@stu.ptit.edu.vn" not in page
    assert "Địa chỉ hỏng (bounce) (1)" in client.get(f"/campaigns/{sent_campaign}").text


def test_detail_shows_the_mail_rebuilt_from_the_snapshot(client, sent_campaign):
    tid = sql(client, "SELECT template_id FROM campaigns WHERE id = :c", c=sent_campaign).scalar_one()
    client.post(f"/templates/{tid}", data={"name": "x", "subject": "ĐỔI", "html": '<a href="{{unsubscribe_url}}">x</a>'})
    page = client.get(f"/campaigns/{sent_campaign}").text
    assert "Mail đã gửi trông như thế nào" in page and "Chào Sinh viên" in page and "ĐỔI" not in page


def test_progress_endpoint_for_polling(client):
    cid = draft_after_test_send(client, 2)
    launch(client, cid, 2)
    data = client.get(f"/campaigns/{cid}/progress").json()
    assert data["status"] == "scheduled" and data["total"] == 2 and data["counts"] == {"pending": 2}
    assert "setInterval" in client.get(f"/campaigns/{cid}").text
