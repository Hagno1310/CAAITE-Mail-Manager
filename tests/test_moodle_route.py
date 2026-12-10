"""GET /moodle/courses — danh sách khoá học cho bước chọn khoá (SPEC mục 5)."""

import httpx
import pytest

from tests.moodle_fakes import FakeMoodle, make_client


@pytest.fixture
def client(signed_in_client):
    signed_in_client.app.state.moodle = make_client(FakeMoodle())
    return signed_in_client


def names(response):
    return [c["course_fullname"] for c in response.json()["courses"]]


def test_lists_normalized_courses_and_categories(client):
    r = client.get("/moodle/courses")
    assert r.status_code == 200
    assert names(r) == ["Khoá học máy cơ bản", "Thị giác máy tính & R&D", "Xử lý ngôn ngữ tự nhiên"]
    assert r.json()["courses"][0]["course_cf_hoc_phi"] == "3.500.000đ"
    assert {"id": 3, "name": "Học máy", "parent": 0} in r.json()["categories"]


@pytest.mark.parametrize("q", ["khoa hoc may", "KHOÁ HỌC", "ML101", "hoc  may"])
def test_search_ignores_accents_case_and_matches_shortname(client, q):
    assert names(client.get("/moodle/courses", params={"q": q})) == ["Khoá học máy cơ bản"]


def test_search_with_d_stroke(client):
    assert names(client.get("/moodle/courses", params={"q": "xu ly ngon ngu"})) == ["Xử lý ngôn ngữ tự nhiên"]


def test_filter_by_parent_category_includes_subcategories(client):
    assert names(client.get("/moodle/courses", params={"category": 3})) == ["Khoá học máy cơ bản", "Thị giác máy tính & R&D"]


def test_filter_by_category(client):
    assert names(client.get("/moodle/courses", params={"category": 4})) == ["Xử lý ngôn ngữ tự nhiên"]


def test_moodle_error_is_502_with_message(signed_in_client):
    signed_in_client.app.state.moodle = make_client(FakeMoodle(lambda r: httpx.Response(500)))
    r = signed_in_client.get("/moodle/courses")
    assert r.status_code == 502
    assert "HTTP 500" in r.json()["detail"]


def test_not_configured_is_503_with_setup_hint(signed_in_client):
    signed_in_client.app.state.moodle = None
    r = signed_in_client.get("/moodle/courses")
    assert r.status_code == 503
    assert "SETUP.md" in r.json()["detail"]


def test_requires_sign_in(settings_for):
    from fastapi.testclient import TestClient

    from app.main import create_app

    with TestClient(create_app(settings_for("dev")), follow_redirects=False) as c:
        assert c.get("/moodle/courses").status_code == 303


def test_search_matches_all_words_in_any_position(client):
    assert names(client.get("/moodle/courses", params={"q": "ngon ngu xu ly"})) == ["Xử lý ngôn ngữ tự nhiên"]
    assert names(client.get("/moodle/courses", params={"q": "ngon ngu hinh anh"})) == []
