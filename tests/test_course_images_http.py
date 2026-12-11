"""Ảnh khoá học qua HTTP: chọn khoá → tải ảnh; ảnh public không cần đăng nhập."""

import httpx
import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from tests.moodle_fakes import COURSES, make_client, FakeMoodle
from tests.test_campaigns import new_draft, new_template
from tests.test_course_images import PNG


def moodle_with_image(status=200):
    def handler(request):
        if "pluginfile.php" in request.url.path:
            return httpx.Response(status, content=PNG, headers={"content-type": "image/png"})
        return httpx.Response(200, json=COURSES if request.url.params["wsfunction"] == "core_course_get_courses_by_field" else [])
    return make_client(FakeMoodle(handler))


@pytest.fixture
def client(signed_in_client, tmp_path):
    signed_in_client.app.state.moodle = moodle_with_image()
    signed_in_client.app.state.images_dir = tmp_path
    return signed_in_client


def choose_course_7(client):
    cid = new_draft(client, new_template(client))
    client.post(f"/campaigns/{cid}/course", data={"course_id": 7})
    return cid


def image_path(page: str) -> str:
    start = page.index("/public/course-images/")
    return page[start:page.index('"', start)].replace("&amp;", "&")


def test_choosing_course_shows_self_hosted_image(client):
    page = client.get(f"/campaigns/{choose_course_7(client)}?step=2").text
    assert "http://localhost:8000/public/course-images/7-" in page


def test_image_is_public_without_sign_in(client, settings_for, tmp_path):
    path = image_path(client.get(f"/campaigns/{choose_course_7(client)}?step=2").text)
    app = create_app(settings_for("dev"))
    with TestClient(app, follow_redirects=False) as anonymous:
        anonymous.app.state.images_dir = tmp_path
        r = anonymous.get(path)
    assert r.status_code == 200
    assert r.headers["content-type"] == "image/png"
    assert r.headers["x-content-type-options"] == "nosniff"
    assert r.content == PNG


@pytest.mark.parametrize("name", ["..%2F..%2Fetc%2Fpasswd", "7.svg", "abc.png", "7.png", "7-abc.png.tmp", ".7-0123456789.png"])
def test_only_course_image_files_are_served(client, name):
    choose_course_7(client)
    assert client.get(f"/public/course-images/{name}").status_code == 404


def test_image_download_failure_does_not_block_choosing_course(client):
    client.app.state.moodle = moodle_with_image(status=403)
    page = client.get(f"/campaigns/{choose_course_7(client)}?step=2").text
    assert "Khoá học máy cơ bản" in page
    assert "Không tải được ảnh khoá học" in page


def test_image_error_is_shown_once_and_not_locked_into_course_data(client):
    client.app.state.moodle = moodle_with_image(status=403)
    cid = choose_course_7(client)
    assert "Không tải được ảnh khoá học" in client.get(f"/campaigns/{cid}").text  # ngay sau khi chọn
    assert "Không tải được ảnh khoá học" not in client.get(f"/campaigns/{cid}").text  # mở lại: không còn

    from sqlalchemy import text
    with client.app.state.engine.connect() as c:
        snapshot = c.execute(text("SELECT course_snapshot FROM campaigns WHERE id = :id"), {"id": cid}).scalar_one()
    assert "image_error" not in snapshot
