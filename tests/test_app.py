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
