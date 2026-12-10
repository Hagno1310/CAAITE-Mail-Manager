import dataclasses

import pytest
from fastapi.testclient import TestClient

from app import auth
from app.main import create_app


STAFF = {"email": "staff@ptitai.org", "email_verified": True}


@pytest.fixture
def client(settings_for):
    with TestClient(create_app(settings_for("dev")), follow_redirects=False) as c:
        yield c


@pytest.mark.parametrize("path", ["/", "/templates", "/campaigns/1"])
def test_protected_pages_redirect_to_login_when_signed_out(client, path):
    r = client.get(path)
    assert r.status_code == 303
    assert r.headers["location"] == "/login"


@pytest.mark.parametrize("path", ["/unsubscribe/abc", "/webhooks/ses", "/public/course-images/1.png"])
def test_public_paths_are_not_redirected(client, path):
    r = client.get(path)
    assert r.status_code != 303


def test_healthz_is_public(client):
    assert client.get("/healthz").status_code == 200


def sign_in_as(client, identity):
    """Giả lập Google trả về `identity` ở bước callback."""
    client.app.dependency_overrides[auth.google_identity] = lambda: identity
    return client.get("/auth/callback")


def test_allowed_email_signs_in_and_sees_home(client):
    r = sign_in_as(client, STAFF)
    assert (r.status_code, r.headers["location"]) == (303, "/")
    home = client.get("/")
    assert home.status_code == 200
    assert "staff@ptitai.org" in home.text


def test_allowed_email_match_ignores_case(client):
    sign_in_as(client, {"email": "Staff@PTITAI.org", "email_verified": True})
    assert client.get("/").status_code == 200


@pytest.mark.parametrize("identity", [
    {"email": "outsider@gmail.com", "email_verified": True},
    {"email": "staff@ptitai.org", "email_verified": False},
    {},
])
def test_not_allowed_identity_is_refused_and_not_signed_in(client, identity):
    r = sign_in_as(client, identity)
    assert r.status_code == 403
    assert "không có quyền dùng MailTools" in r.text
    assert client.get("/").status_code == 303


def test_tampered_session_cookie_is_treated_as_signed_out(client):
    sign_in_as(client, STAFF)
    cookie = client.cookies["session"]
    client.cookies.set("session", cookie[:-4] + "AAAA")
    assert client.get("/").status_code == 303


def test_logout_clears_session(client):
    sign_in_as(client, STAFF)
    r = client.post("/logout")
    assert (r.status_code, r.headers["location"]) == (303, "/login")
    assert client.get("/").status_code == 303


def test_logout_via_get_does_not_sign_out(client):
    sign_in_as(client, STAFF)
    client.get("/logout")
    assert client.get("/").status_code == 200


def test_session_revoked_when_email_removed_from_allowlist(client, settings_for):
    sign_in_as(client, STAFF)
    cookie = client.cookies["session"]
    revoked = dataclasses.replace(settings_for("dev"), allowed_emails=frozenset({"other@ptitai.org"}))
    with TestClient(create_app(revoked), follow_redirects=False) as c2:
        c2.cookies.set("session", cookie)
        assert c2.get("/").status_code == 303


def test_session_expires_12_hours_after_sign_in_even_if_used(client, monkeypatch):
    t0 = 1_800_000_000
    monkeypatch.setattr(auth, "now", lambda: t0)
    sign_in_as(client, STAFF)
    monkeypatch.setattr(auth, "now", lambda: t0 + 11 * 3600)
    assert client.get("/").status_code == 200
    monkeypatch.setattr(auth, "now", lambda: t0 + 12 * 3600 + 1)
    assert client.get("/").status_code == 303


def test_google_error_shows_login_page_with_message(client):
    def fail():
        raise auth.LoginFailed("access_denied")

    client.app.dependency_overrides[auth.google_identity] = fail
    r = client.get("/auth/callback")
    assert r.status_code == 400
    assert "Đăng nhập Google thất bại" in r.text
    assert "Đăng nhập bằng Google" in r.text


@pytest.mark.parametrize("origin, allowed", [
    (None, True),
    ("http://localhost:8000", True),
    ("https://evil.ptitai.org", False),
    ("null", False),
])
def test_cross_origin_posts_are_refused(client, origin, allowed):
    sign_in_as(client, STAFF)
    headers = {"Origin": origin} if origin else {}
    r = client.post("/logout", headers=headers)
    assert (r.status_code != 403) == allowed
