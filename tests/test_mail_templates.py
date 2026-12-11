"""Mẫu mail qua HTTP: tạo, sửa, lưu trữ, khôi phục (SPEC mục 4.1)."""

import re

import pytest

GOOD = '<h1>Chào {{ho_ten}}</h1><a href="{{unsubscribe_url}}">Huỷ nhận mail</a>'


def create(client, name="Khai giảng", subject="Khoá {{ten_khoa}}", html=GOOD, **kw):
    return client.post("/templates", data={"name": name, "subject": subject, "html": html}, **kw)


def template_id(response) -> int:
    return int(re.fullmatch(r"/templates/(\d+)", response.headers["location"])[1])


def test_create_by_pasting_html_then_edit_page_shows_it(signed_in_client):
    r = create(signed_in_client)
    assert r.status_code == 303
    page = signed_in_client.get(r.headers["location"]).text
    assert "Khai giảng" in page
    assert "ten_khoa" in page and "ho_ten" in page  # biến phát hiện được


def test_create_by_uploading_html_file(signed_in_client):
    r = signed_in_client.post(
        "/templates",
        data={"name": "Từ file", "subject": "Tiêu đề", "html": ""},
        files={"file": ("mau.html", GOOD.replace("Chào", "Xin chào").encode("utf-8"), "text/html")},
    )
    assert r.status_code == 303
    assert "Xin chào" in signed_in_client.get(r.headers["location"]).text


def test_non_utf8_upload_shows_form_error_and_keeps_input(signed_in_client):
    r = signed_in_client.post(
        "/templates",
        data={"name": "Tên đã gõ", "subject": "Tiêu đề", "html": ""},
        files={"file": ("mau.html", "<p>Chào</p>".encode("cp1258"), "text/html")},
    )
    assert r.status_code == 400
    assert "UTF-8" in r.text
    assert "Tên đã gõ" in r.text


def test_invalid_template_is_not_saved_and_errors_are_shown(signed_in_client):
    r = create(signed_in_client, name="Thiếu link huỷ", html="<p>{{ho_ten}}</p>")
    assert r.status_code == 400
    assert "unsubscribe_url" in r.text
    assert "Thiếu link huỷ" not in signed_in_client.get("/templates").text


def test_template_with_warnings_is_saved_and_warnings_shown(signed_in_client):
    r = create(signed_in_client, html='<img src="logo.png">' + GOOD)
    assert r.status_code == 303
    assert "đường dẫn tương đối" in signed_in_client.get(r.headers["location"]).text


def test_list_shows_creator(signed_in_client):
    create(signed_in_client)
    assert "staff@ptitai.org" in signed_in_client.get("/templates").text


def test_last_save_wins(signed_in_client):
    tid = template_id(create(signed_in_client))
    for subject in ["Bản của A", "Bản của B"]:
        r = signed_in_client.post(f"/templates/{tid}", data={"name": "Khai giảng", "subject": subject, "html": GOOD})
        assert r.status_code == 303
    page = signed_in_client.get(f"/templates/{tid}").text
    assert "Bản của B" in page and "Bản của A" not in page


def test_invalid_edit_keeps_previous_version(signed_in_client):
    tid = template_id(create(signed_in_client, subject="Bản tốt"))
    r = signed_in_client.post(f"/templates/{tid}", data={"name": "x", "subject": "{{Sai}}", "html": GOOD})
    assert r.status_code == 400
    assert "Bản tốt" in signed_in_client.get(f"/templates/{tid}").text


def test_archive_hides_from_list_and_restore_brings_back(signed_in_client):
    tid = template_id(create(signed_in_client, name="Mẫu cũ"))
    assert signed_in_client.post(f"/templates/{tid}/archive").status_code == 303
    assert "Mẫu cũ" not in signed_in_client.get("/templates").text
    assert "Mẫu cũ" in signed_in_client.get("/templates?archived=1").text
    assert signed_in_client.post(f"/templates/{tid}/restore").status_code == 303
    assert "Mẫu cũ" in signed_in_client.get("/templates").text


@pytest.mark.parametrize("path", ["/templates/999", "/templates/abc"])
def test_unknown_template_is_404(signed_in_client, path):
    assert signed_in_client.get(path).status_code == 404


def test_edit_page_says_when_template_is_archived(signed_in_client):
    tid = template_id(create(signed_in_client))
    signed_in_client.post(f"/templates/{tid}/archive")
    assert "đã lưu trữ" in signed_in_client.get(f"/templates/{tid}").text


# --- Xem trước ---

def preview(client, subject, html):
    return client.post("/templates/preview", json={"subject": subject, "html": html})


def test_preview_renders_sample_values_for_each_variable(signed_in_client):
    r = preview(signed_in_client, "Khoá {{ten_khoa}}", GOOD)
    assert r.status_code == 200
    data = r.json()
    assert "Chào Nguyễn Văn An" in data["html"]
    assert data["subject"] == "Khoá Học máy cơ bản"
    assert data["variables"] == ["ho_ten", "ten_khoa", "unsubscribe_url"]
    assert data["errors"] == []


def test_preview_of_invalid_template_returns_errors_and_raw_html(signed_in_client):
    data = preview(signed_in_client, "x", "<p>{{ ho_ten </p>").json()
    assert data["errors"]
    assert "<p>{{ ho_ten </p>" in data["html"]


def test_preview_reports_warnings(signed_in_client):
    data = preview(signed_in_client, "x", '<img src="logo.png">' + GOOD).json()
    assert any("đường dẫn tương đối" in w for w in data["warnings"])


def test_preview_requires_sign_in(settings_for):
    from fastapi.testclient import TestClient

    from app.main import create_app

    with TestClient(create_app(settings_for("dev")), follow_redirects=False) as c:
        assert preview(c, "x", GOOD).status_code == 303
