"""Đợt gửi nháp — bước 1 (mẫu mail) và bước 2 (khoá học) (SPEC mục 4.2)."""

import copy
import re

import httpx
import pytest

from tests.moodle_fakes import COURSES, FakeMoodle, make_client
from tests.test_mail_templates import create as create_template
from tests.test_mail_templates import template_id


@pytest.fixture
def client(signed_in_client):
    signed_in_client.app.state.moodle = make_client(FakeMoodle())
    return signed_in_client


def new_template(client, name="Khai giảng"):
    return template_id(create_template(client, name=name))


def new_draft(client, tid, name=""):
    r = client.post("/campaigns", data={"template_id": tid, "name": name})
    assert r.status_code == 303
    return int(re.fullmatch(r"/campaigns/(\d+)", r.headers["location"])[1])


def test_step1_offers_only_active_templates(client):
    new_template(client, "Mẫu đang dùng")
    old = new_template(client, "Mẫu cũ")
    client.post(f"/templates/{old}/archive")
    page = client.get("/campaigns/new").text
    assert "Mẫu đang dùng" in page and "Mẫu cũ" not in page


def test_creating_draft_goes_to_step2_with_default_name(client):
    cid = new_draft(client, new_template(client, "Khai giảng"))
    page = client.get(f"/campaigns/{cid}").text
    assert "Bước 2" in page
    assert re.search(r"Khai giảng – \d\d/\d\d/\d{4}", page)


def test_cannot_create_draft_from_archived_or_missing_template(client):
    tid = new_template(client)
    client.post(f"/templates/{tid}/archive")
    assert client.post("/campaigns", data={"template_id": tid, "name": ""}).status_code == 400
    assert client.post("/campaigns", data={"template_id": 999, "name": ""}).status_code == 400


def test_choosing_course_snapshots_it_and_draft_resumes_there(client):
    cid = new_draft(client, new_template(client))
    r = client.post(f"/campaigns/{cid}/course", data={"course_id": 7})
    assert r.status_code == 303
    page = client.get(f"/campaigns/{cid}").text  # như đóng tab rồi mở lại
    assert "Bước 3" in page  # chọn khoá xong → sang bước upload người nhận
    assert "Khoá học máy cơ bản" in page and "02/03/2026" in page


@pytest.mark.parametrize("course_id", [9, 999])  # 9 là khoá ẩn
def test_hidden_or_unknown_course_is_refused(client, course_id):
    cid = new_draft(client, new_template(client))
    r = client.post(f"/campaigns/{cid}/course", data={"course_id": course_id})
    assert r.status_code == 400
    assert "không tìm thấy khoá học" in r.text.lower()


def test_snapshot_is_frozen_until_refresh(client):
    renamed = copy.deepcopy(COURSES)
    next(c for c in renamed["courses"] if c["id"] == 7)["fullname"] = "Khoá học máy (đổi tên)"
    responses = iter([COURSES, renamed])
    client.app.state.moodle = make_client(FakeMoodle(
        lambda r: httpx.Response(404) if "pluginfile.php" in r.url.path
        else httpx.Response(200, json=next(responses) if r.url.params["wsfunction"] == "core_course_get_courses_by_field" else [])
    ))
    cid = new_draft(client, new_template(client))
    client.post(f"/campaigns/{cid}/course", data={"course_id": 7})
    assert "Khoá học máy cơ bản" in client.get(f"/campaigns/{cid}").text

    assert client.post(f"/campaigns/{cid}/course/refresh").status_code == 303
    page = client.get(f"/campaigns/{cid}").text
    assert "Khoá học máy (đổi tên)" in page


def test_step2_explains_when_moodle_not_configured(client):
    client.app.state.moodle = None
    cid = new_draft(client, new_template(client))
    assert "Chưa cấu hình Moodle" in client.get(f"/campaigns/{cid}").text


def test_draft_using_archived_template_still_opens(client):
    tid = new_template(client, "Mẫu sẽ lưu trữ")
    cid = new_draft(client, tid)
    client.post(f"/templates/{tid}/archive")
    r = client.get(f"/campaigns/{cid}")
    assert r.status_code == 200 and "Mẫu sẽ lưu trữ" in r.text


def test_drafts_tab_lists_template_course_and_creator(client):
    cid = new_draft(client, new_template(client, "Mẫu A"), name="Đợt tháng 3")
    client.post(f"/campaigns/{cid}/course", data={"course_id": 7})
    page = client.get("/campaigns?tab=drafts").text
    for text in ["Nháp", "Đợt tháng 3", "Mẫu A", "Khoá học máy cơ bản", "staff@ptitai.org"]:
        assert text in page


def test_delete_draft_removes_it(client):
    cid = new_draft(client, new_template(client), name="Đợt bỏ")
    r = client.post(f"/campaigns/{cid}/delete")
    assert (r.status_code, r.headers["location"]) == (303, "/campaigns")
    assert "Đợt bỏ" not in client.get("/campaigns?tab=drafts").text
    assert client.get(f"/campaigns/{cid}").status_code == 404


def mark_scheduled(client, cid):
    """Giả lập đợt gửi đã bấm gửi (luồng gửi làm ở #13/#15)."""
    from sqlalchemy import text

    with client.app.state.engine.begin() as c:
        c.execute(text("UPDATE campaigns SET status = 'scheduled' WHERE id = :id"), {"id": cid})


@pytest.mark.parametrize("action, data", [
    ("delete", {}),
    ("course", {"course_id": 7}),
    ("course/refresh", {}),
])
def test_non_draft_campaign_cannot_be_changed_or_deleted(client, action, data):
    cid = new_draft(client, new_template(client), name="Đã lên lịch")
    client.post(f"/campaigns/{cid}/course", data={"course_id": 8})
    mark_scheduled(client, cid)
    assert client.post(f"/campaigns/{cid}/{action}", data=data).status_code == 409
    page = client.get(f"/campaigns/{cid}").text
    assert "Đã lên lịch" in page and "Xử lý ngôn ngữ tự nhiên" in page


def test_create_with_stale_template_shows_step1_with_message(client):
    tid = new_template(client, "Mẫu vừa bị lưu trữ")
    client.post(f"/templates/{tid}/archive")
    r = client.post("/campaigns", data={"template_id": tid, "name": ""})
    assert r.status_code == 400
    assert r.headers["content-type"].startswith("text/html")
    assert "đã lưu trữ" in r.text and "Bước 1" in r.text


def test_first_course_goes_on_but_changing_course_stays_on_step_2(client):
    cid = new_draft(client, new_template(client))
    assert client.post(f"/campaigns/{cid}/course", data={"course_id": 7}).headers["location"] == f"/campaigns/{cid}"
    r = client.post(f"/campaigns/{cid}/course", data={"course_id": 8})
    assert r.headers["location"] == f"/campaigns/{cid}?step=2"
    assert "Đã cập nhật khoá học" in client.get(r.headers["location"]).text
    assert client.post(f"/campaigns/{cid}/course/refresh").headers["location"] == f"/campaigns/{cid}?step=2"
