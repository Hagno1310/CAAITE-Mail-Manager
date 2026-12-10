"""Tự host ảnh khoá học (SPEC mục 5 — Ảnh khoá học)."""

import httpx
import pytest

from app import course_images, moodle
from tests.moodle_fakes import COURSES, MOODLE_URL, FakeMoodle, make_client

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 100
JPEG = b"\xff\xd8\xff\xe0" + b"\x00" * 100
BASE = "https://mail.ptitai.org"


def course(course_id=7, **overrides):
    raw = next(c for c in COURSES["courses"] if c["id"] == course_id)
    return moodle.normalize_course({**raw, **overrides}, MOODLE_URL)


def serve_image(body=PNG, content_type="image/png", status=200):
    def handler(request):
        if "pluginfile.php" in request.url.path:
            return httpx.Response(status, content=body, headers={"content-type": content_type})
        return httpx.Response(200, json=COURSES)
    return FakeMoodle(handler)


def test_downloads_with_token_and_returns_public_versioned_url(tmp_path):
    fake = serve_image()
    url, error = course_images.store_course_image(make_client(fake), course(), tmp_path, BASE)
    assert error is None
    assert url.startswith(f"{BASE}/public/course-images/7-") and url.endswith(".png")
    assert (tmp_path / url.rsplit("/", 1)[1]).read_bytes() == PNG
    assert fake.calls[-1].url.params["token"] == "secret-token"


def test_new_image_gets_new_file_and_old_one_stays_for_sent_mail(tmp_path):
    url1, _ = course_images.store_course_image(make_client(serve_image(PNG)), course(), tmp_path, BASE)
    url2, _ = course_images.store_course_image(make_client(serve_image(PNG + b"x")), course(), tmp_path, BASE)
    assert url1 != url2
    assert (tmp_path / url1.rsplit("/", 1)[1]).read_bytes() == PNG  # mail cũ vẫn thấy ảnh cũ


def test_course_without_image_gives_empty_url_without_error(tmp_path):
    url, error = course_images.store_course_image(make_client(serve_image()), course(8), tmp_path, BASE)
    assert (url, error) == ("", None)
    assert list(tmp_path.iterdir()) == []


def test_svg_overview_file_is_ignored(tmp_path):
    svg = [{"filename": "a.svg", "mimetype": "image/svg+xml", "fileurl": f"{MOODLE_URL}/webservice/pluginfile.php/1/a.svg"}]
    url, error = course_images.store_course_image(make_client(serve_image()), course(overviewfiles=svg), tmp_path, BASE)
    assert (url, error) == ("", None)


@pytest.mark.parametrize("fake", [
    serve_image(status=404),
    serve_image(body=b"<html>login</html>", content_type="text/html"),
    serve_image(body=b"<svg onload=alert(1)>", content_type="image/png"),  # khai là png nhưng không phải
    serve_image(body=PNG + b"\x00" * (5 * 1024 * 1024)),
])
def test_bad_downloads_give_empty_url_with_error_and_no_file(tmp_path, fake):
    url, error = course_images.store_course_image(make_client(fake), course(), tmp_path, BASE)
    assert url == "" and error
    assert list(tmp_path.iterdir()) == []


def test_same_image_twice_reuses_one_file(tmp_path):
    for _ in range(2):
        course_images.store_course_image(make_client(serve_image(JPEG, "image/jpeg")), course(), tmp_path, BASE)
    assert len([p for p in tmp_path.iterdir() if p.name.endswith(".jpg")]) == 1


def test_token_is_never_sent_to_another_host(tmp_path):
    fake = serve_image()
    other = [{"filename": "x.png", "mimetype": "image/png", "fileurl": "https://evil.example/webservice/pluginfile.php/1/x.png"}]
    url, error = course_images.store_course_image(make_client(fake), course(overviewfiles=other), tmp_path, BASE)
    assert url == "" and error
    assert not any(r.url.host == "evil.example" for r in fake.calls)


@pytest.mark.parametrize("body", [b"not json", b"[1, 2]"])
def test_malformed_moodle_error_body_is_a_friendly_error(tmp_path, body):
    url, error = course_images.store_course_image(make_client(serve_image(body=body, content_type="application/json")), course(), tmp_path, BASE)
    assert url == "" and error


def test_disk_error_is_a_friendly_error(tmp_path):
    blocker = tmp_path / "file-not-dir"
    blocker.write_text("x")
    url, error = course_images.store_course_image(make_client(serve_image()), course(), blocker, BASE)
    assert url == "" and "lưu" in error.lower()


def test_moodle_json_error_explains_how_to_fix(tmp_path):
    fake = serve_image(body=b'{"error":"Access control exception","errorcode":"accessexception"}', content_type="application/json; charset=utf-8")
    url, error = course_images.store_course_image(make_client(fake), course(), tmp_path, BASE)
    assert url == ""
    assert "Can download files" in error
