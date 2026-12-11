"""Edge case bước 4–5: dữ liệu đổi giữa chừng, input xấu, file lớn (vòng kiểm tra sau #9, #10)."""

import time

import pytest

from tests.moodle_fakes import FakeMoodle, make_client
from tests.test_campaigns import new_template
from tests.test_checks_route import mapped_draft, sql
from tests.test_mail_templates import GOOD


@pytest.fixture
def client(signed_in_client):
    signed_in_client.app.state.moodle = make_client(FakeMoodle())
    return signed_in_client


def test_template_gets_new_variable_after_mapping_sends_user_back_to_step4(client):
    tid = new_template(client)
    cid = mapped_draft(client, "a@stu.ptit.edu.vn,An\n", tid)
    r = client.post(f"/templates/{tid}", data={"name": "Khai giảng", "subject": "Khoá {{ten_khoa}}",
                                               "html": GOOD + "<p>{{lop}}</p>"})
    assert r.status_code == 303
    page = client.get(f"/campaigns/{cid}").text
    assert "“Lớp” chưa chọn lấy từ đâu" in page
    assert "Bước 5: kiểm tra dữ liệu" not in page
    assert client.get(f"/campaigns/{cid}/errors.csv").status_code == 409


def test_course_field_mapped_but_missing_from_new_course_sends_user_back_to_step4(client):
    cid = mapped_draft(client, "a@stu.ptit.edu.vn,An\n")
    sql(client, "UPDATE campaigns SET mapping = jsonb_set(mapping, '{variables,ten_khoa}', "
                "'{\"source\": \"course\", \"value\": \"course_cf_khong_co\"}') WHERE id = :c", c=cid)
    page = client.get(f"/campaigns/{cid}").text
    assert "“Tên khoá học” chưa chọn lấy từ đâu" in page
    assert "Bước 5: kiểm tra dữ liệu" not in page


@pytest.mark.parametrize("email", ["a..b@ptit.edu.vn", ".a@ptit.edu.vn", "a@-ptit.edu.vn", "a@ptit.edu.vn.", "a@ptit"])
def test_malformed_emails_are_rejected(client, email):
    cid = mapped_draft(client, f"{email},A\n")
    assert "Sẽ gửi 0 người · Đã loại 1: 1 sai định dạng" in client.get(f"/campaigns/{cid}").text


def test_html_in_cells_is_escaped_on_step5(client):
    cid = mapped_draft(client, "<script>x</script>@ptit.edu.vn,A\n")
    page = client.get(f"/campaigns/{cid}?step=5").text
    assert "<script>x</script>" not in page and "&lt;script&gt;x&lt;/script&gt;" in page


def test_ten_thousand_rows_check_and_page_stay_fast(client):
    lines = "".join(f"sv{i}@stu.ptit.edu.vn,Sinh viên {i}\n" for i in range(10_000))
    start = time.monotonic()
    cid = mapped_draft(client, lines)
    page = client.get(f"/campaigns/{cid}").text
    assert "Sẽ gửi 10000 người" in page
    assert time.monotonic() - start < 20


def test_variable_removed_from_template_no_longer_blocks_on_its_blank_cells(client):
    tid = new_template(client)
    cid = mapped_draft(client, "a@stu.ptit.edu.vn,\n", tid)
    assert "1 dòng thiếu dữ liệu" in client.get(f"/campaigns/{cid}").text
    client.post(f"/templates/{tid}", data={"name": "Khai giảng", "subject": "Khoá {{ten_khoa}}",
                                           "html": '<a href="{{unsubscribe_url}}">Huỷ</a>'})
    page = client.get(f"/campaigns/{cid}").text
    assert "Sẽ gửi 1 người" in page and "thiếu dữ liệu" not in page
