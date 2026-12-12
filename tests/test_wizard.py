"""#23: wizard 7 bước, mỗi màn một bước (SPEC mục 4.2)."""

import pytest

from tests.moodle_fakes import FakeMoodle, make_client
from tests.test_campaigns import new_draft, new_template
from tests.test_checks_route import mapped_draft
from tests.test_mailer import FakeSMTP


@pytest.fixture
def client(signed_in_client):
    signed_in_client.app.state.moodle = make_client(FakeMoodle())
    signed_in_client.app.state.smtp_factory = FakeSMTP
    FakeSMTP.sent, FakeSMTP.error = [], None
    return signed_in_client


def shown_steps(page: str) -> list[int]:
    return [n for n in range(2, 8) if f'id="step-{n}"' in page]


def test_each_screen_shows_exactly_one_step_and_opens_at_the_furthest(client):
    cid = new_draft(client, new_template(client))
    assert shown_steps(client.get(f"/campaigns/{cid}").text) == [2]
    client.post(f"/campaigns/{cid}/course", data={"course_id": 7})
    page = client.get(f"/campaigns/{cid}").text
    assert shown_steps(page) == [3]
    assert "Khoá học máy cơ bản" in page and f'href="/campaigns/{cid}?step=2" aria-label="Sửa khoá học">Sửa' in page  # tóm tắt bước đã xong
    assert shown_steps(client.get(f"/campaigns/{cid}?step=2").text) == [2]  # quay lại


def test_cannot_jump_ahead_of_the_furthest_step(client):
    cid = new_draft(client, new_template(client))
    assert shown_steps(client.get(f"/campaigns/{cid}?step=6").text) == [2]


def test_saving_the_mapping_shows_the_check_results_next(client):
    cid = new_draft(client, new_template(client))
    client.post(f"/campaigns/{cid}/course", data={"course_id": 7})
    client.post(f"/campaigns/{cid}/upload", files={"file": ("ds.csv", "Email,Họ và tên\na@stu.ptit.edu.vn,An\n".encode())})
    r = client.post(f"/campaigns/{cid}/mapping", data={
        "email_column": "Email", "var:ho_ten": "column:Họ và tên", "var:ten_khoa": "course:course_fullname"})
    assert r.headers["location"].endswith("?step=5")


def test_step7_opens_only_after_a_valid_test_send(client):
    cid = mapped_draft(client, "a@stu.ptit.edu.vn,An\n")
    assert shown_steps(client.get(f"/campaigns/{cid}?step=7").text) == [6]
    assert "Cần gửi thử ít nhất một lần" in client.get(f"/campaigns/{cid}").text
    client.post(f"/campaigns/{cid}/test", data={"emails": "x@ptit.edu.vn"})
    page = client.get(f"/campaigns/{cid}").text
    assert shown_steps(page) == [7] and "Gõ <strong>1</strong>" in page


def test_step4_mapping_table_is_open_after_upload(client):
    cid = new_draft(client, new_template(client))
    client.post(f"/campaigns/{cid}/course", data={"course_id": 7})
    client.post(f"/campaigns/{cid}/upload", files={"file": ("ds.csv", "Email,Họ và tên,Tên khoá\na@x.vn,An,AI\n".encode())})
    page = client.get(f"/campaigns/{cid}?step=4").text
    assert "Đã tự ghép đủ 2/2 thông tin" in page and '<details class="mapping card" open>' in page  # mở sẵn để kiểm tra ngay
    assert "Ghép thử với người nhận đầu tiên" in page
