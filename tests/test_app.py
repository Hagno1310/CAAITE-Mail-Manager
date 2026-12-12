import logging

from fastapi.testclient import TestClient

from app.config import load_settings
from app.main import create_app
from tests.support import BASE_ENV as BASE

BANNER = "DEV MODE — mail không tới người nhận thật"



def test_healthz_ok_when_db_reachable(settings_for):
    with TestClient(create_app(settings_for("dev"))) as c:
        r = c.get("/healthz")
    assert r.status_code == 200
    assert r.json() == {"status": "ok", "db": "ok"}


def test_healthz_503_when_db_unreachable():
    s = load_settings({**BASE, "DATABASE_URL": "postgresql+psycopg://u:p@127.0.0.1:1/none"})
    with TestClient(create_app(s)) as c:
        r = c.get("/healthz")
    assert r.status_code == 503


def test_dev_banner_shown_in_dev(settings_for):
    with TestClient(create_app(settings_for("dev"))) as c:
        assert BANNER in c.get("/login").text


def test_no_dev_banner_in_prod(settings_for):
    with TestClient(create_app(settings_for("prod"))) as c:
        r = c.get("/login")
    assert r.status_code == 200
    assert BANNER not in r.text


def test_prod_startup_logs_warning(settings_for, caplog):
    with caplog.at_level(logging.WARNING, logger="mailtools"):
        with TestClient(create_app(settings_for("prod"))):
            pass
    assert any("PROD" in r.message for r in caplog.records)


def test_dev_startup_logs_no_prod_warning(settings_for, caplog):
    with caplog.at_level(logging.WARNING, logger="mailtools"):
        with TestClient(create_app(settings_for("dev"))):
            pass
    assert not any("PROD" in r.message for r in caplog.records)


def test_browser_gets_friendly_404_page_but_api_keeps_json(signed_in_client):
    c = signed_in_client
    r = c.get("/campaigns/999999", headers={"accept": "text/html"})
    assert r.status_code == 404 and "Không tìm thấy trang" in r.text and "error.svg" in r.text
    r = c.get("/campaigns/999999", headers={"accept": "application/json"})
    assert r.status_code == 404 and r.headers["content-type"].startswith("application/json")


def test_form_validation_error_is_a_friendly_page_for_browsers(signed_in_client):
    from tests.moodle_fakes import FakeMoodle, make_client
    from tests.test_campaigns import new_draft, new_template
    signed_in_client.app.state.moodle = make_client(FakeMoodle())
    cid = new_draft(signed_in_client, new_template(signed_in_client))
    r = signed_in_client.post(f"/campaigns/{cid}/course", data={}, headers={"accept": "text/html"})
    assert r.status_code == 400 and "Chưa chọn khoá học nào" in r.text  # bước 2 bấm Chọn khi chưa chọn
    r = signed_in_client.post(f"/campaigns/{cid}/course", data={"course_id": "abc"}, headers={"accept": "text/html"})
    assert r.status_code == 422 and "Thiếu thông tin" in r.text and "detail" not in r.text[:20]
    assert signed_in_client.post(f"/campaigns/{cid}/course", data={"course_id": "abc"}).headers["content-type"].startswith("application/json")
