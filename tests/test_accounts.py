"""Trang "Tài khoản": quản trị viên (ALLOWED_EMAILS) cấp / thu hồi quyền dùng MailTools cho người khác."""

from sqlalchemy import text

from app import auth
from tests.conftest import STAFF_EMAIL

USER = "gv.an@ptit.edu.vn"


def sign_in_as(client, email):
    client.app.dependency_overrides[auth.google_identity] = lambda: {"email": email, "email_verified": True}
    return client.get("/auth/callback")


def add(client, email, note=""):
    return client.post("/accounts", data={"email": email, "note": note})


def stored(client):
    with client.app.state.engine.connect() as c:
        return dict(c.execute(text("SELECT email, note FROM users ORDER BY email")).all())


def test_admin_grants_access_and_new_user_can_sign_in(signed_in_client):
    c = signed_in_client
    assert sign_in_as(c, USER).status_code == 403  # chưa được cấp
    sign_in_as(c, STAFF_EMAIL)
    r = add(c, "  GV.An@PTIT.edu.vn ", "Phòng Đào tạo")
    assert r.status_code == 303
    assert stored(c) == {USER: "Phòng Đào tạo"}
    page = c.get("/accounts").text
    assert USER in page and "Phòng Đào tạo" in page and STAFF_EMAIL in page
    assert sign_in_as(c, USER).status_code == 303
    assert c.get("/campaigns").status_code == 200


def test_non_admin_cannot_manage_accounts(signed_in_client):
    c = signed_in_client
    add(c, USER)
    sign_in_as(c, USER)
    assert 'href="/accounts"' not in c.get("/").text
    assert c.get("/accounts").status_code == 403
    assert add(c, "ke.la@gmail.com").status_code == 403
    assert c.post("/accounts/delete", data={"email": USER}).status_code == 403
    assert stored(c) == {USER: None}


def test_removing_a_user_revokes_their_open_session_immediately(signed_in_client):
    c = signed_in_client
    add(c, USER)
    admin_cookie = c.cookies.get("session")
    sign_in_as(c, USER)
    user_cookie = c.cookies.get("session")
    c.cookies.set("session", admin_cookie)
    assert c.post("/accounts/delete", data={"email": USER.upper()}).status_code == 303
    assert stored(c) == {}
    c.cookies.set("session", user_cookie)
    r = c.get("/campaigns")
    assert r.status_code == 303 and r.headers["location"] == "/login"


def test_admin_from_env_cannot_be_removed_or_duplicated(signed_in_client):
    c = signed_in_client
    page = c.get("/accounts").text
    assert "Quản trị viên" in page
    c.post("/accounts/delete", data={"email": STAFF_EMAIL})
    add(c, STAFF_EMAIL)
    assert stored(c) == {}
    assert c.get("/campaigns").status_code == 200


def test_bad_or_duplicate_email_is_reported(signed_in_client):
    c = signed_in_client
    add(c, "khong-phai-email")
    assert stored(c) == {}
    assert "không phải email" in c.get("/accounts").text
    add(c, USER, "lần 1")
    add(c, USER, "lần 2")
    assert stored(c) == {USER: "lần 1"}
    assert "đã có quyền" in c.get("/accounts").text


def test_created_by_is_recorded(signed_in_client):
    c = signed_in_client
    add(c, USER)
    with c.app.state.engine.connect() as conn:
        assert conn.execute(text("SELECT added_by FROM users")).scalar() == STAFF_EMAIL
