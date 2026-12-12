"""#27: bỏ qua dòng thiếu dữ liệu (phương án A) — mặc định vẫn chặn, người dùng bấm chủ động."""

import pytest

from tests.test_checks_route import MAP_FORM, mapped_draft, sql
from tests.test_send_campaign import DEV, client, launch  # noqa: F401
from tests.test_mailer import FakeSMTP
from tests.recipient_files import csv_bytes

LINES = "a@stu.ptit.edu.vn,An\nb@stu.ptit.edu.vn,\nc@stu.ptit.edu.vn,Chi\n"


def skip(client, cid, on=True):  # noqa: F811
    return client.post(f"/campaigns/{cid}/skip-missing", data={"on": "1" if on else ""})


def test_default_still_blocks_and_offers_skip_button(client):  # noqa: F811
    cid = mapped_draft(client, LINES)
    page = client.get(f"/campaigns/{cid}").text
    assert "Chưa sang được bước 6" in page and "Bỏ qua 1 dòng thiếu dữ liệu" in page and "gửi cho 2 người còn lại" in page


def test_skip_unblocks_steps_6_and_7_and_sends_only_complete_rows(client):  # noqa: F811
    cid = mapped_draft(client, LINES)
    assert skip(client, cid).status_code == 303
    page = client.get(f"/campaigns/{cid}?step=5").text
    assert "Chưa sang được bước 6" not in page and "Đã bỏ qua 1 dòng thiếu dữ liệu" in page
    assert "Bước 6" in client.get(f"/campaigns/{cid}?step=6").text
    assert client.post(f"/campaigns/{cid}/test", data={"emails": "x@ptit.edu.vn"}).status_code == 303
    assert len(FakeSMTP.sent) == 1
    FakeSMTP.sent.clear()
    assert launch(client, cid, 2).status_code == 303
    got = sql(client, "SELECT email FROM campaign_recipients WHERE campaign_id = :c ORDER BY row_number", c=cid).scalars().all()
    assert got == ["a@stu.ptit.edu.vn", "c@stu.ptit.edu.vn"]
    assert sql(client, "SELECT status FROM campaigns WHERE id = :c", c=cid).scalar() == "scheduled"


def test_undo_blocks_again(client):  # noqa: F811
    cid = mapped_draft(client, LINES)
    skip(client, cid)
    skip(client, cid, on=False)
    assert "Chưa sang được bước 6" in client.get(f"/campaigns/{cid}?step=5").text
    client.post(f"/campaigns/{cid}/test", data={"emails": "x@ptit.edu.vn"})
    assert FakeSMTP.sent == []


@pytest.mark.parametrize("redo", ["upload", "mapping"])
def test_new_file_or_mapping_resets_the_choice(client, redo):  # noqa: F811
    cid = mapped_draft(client, LINES)
    skip(client, cid)
    if redo == "upload":
        client.post(f"/campaigns/{cid}/upload", files={"file": ("ds.csv", csv_bytes("Email,Họ và tên\n" + LINES))})
    client.post(f"/campaigns/{cid}/mapping", data=MAP_FORM)
    assert "Chưa sang được bước 6" in client.get(f"/campaigns/{cid}?step=5").text


def test_skip_on_a_launched_campaign_is_refused(client):  # noqa: F811
    cid = mapped_draft(client, "a@stu.ptit.edu.vn,An\n")
    client.post(f"/campaigns/{cid}/test", data={"emails": "x@ptit.edu.vn"})
    launch(client, cid, 1)
    assert skip(client, cid).status_code == 409
