import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from app import unsubscribe
from tests.support import BASE_ENV

SECRET = "s" * 48


def test_token_round_trips_to_lowercase_email():
    token = unsubscribe.make_token("SV.Nguyen@Stu.PTIT.edu.vn", SECRET)
    assert unsubscribe.verify_token(token, SECRET) == "sv.nguyen@stu.ptit.edu.vn"


def test_token_is_case_insensitive_on_email():
    assert unsubscribe.make_token("A@X.com", SECRET) == unsubscribe.make_token("a@x.com", SECRET)


def test_token_is_url_safe():
    token = unsubscribe.make_token("a+b@x.com", SECRET)
    assert all(c.isalnum() or c in "-_." for c in token)


def test_token_for_other_email_is_rejected():
    good = unsubscribe.make_token("a@x.com", SECRET)
    other = unsubscribe.make_token("b@x.com", SECRET)
    forged = other.split(".")[0] + "." + good.split(".")[1]
    assert unsubscribe.verify_token(forged, SECRET) is None


def test_token_with_one_signature_byte_changed_is_rejected():
    token = unsubscribe.make_token("a@x.com", SECRET)
    flipped = token[:-1] + ("A" if token[-1] != "A" else "B")
    assert unsubscribe.verify_token(flipped, SECRET) is None


@pytest.mark.parametrize("token", ["", "abc", "a.b.c", "!!!.???", "YUB4LmNvbQ.", ".", None, 123])
def test_garbage_tokens_are_rejected_without_error(token):
    assert unsubscribe.verify_token(token, SECRET) is None


def test_token_from_other_secret_is_rejected():
    token = unsubscribe.make_token("a@x.com", "other" * 10)
    assert unsubscribe.verify_token(token, SECRET) is None


def test_unsubscribe_url_points_to_public_route():
    url = unsubscribe.url_for("https://mail.ptitai.org", "a@x.com", SECRET)
    token = url.removeprefix("https://mail.ptitai.org/unsubscribe/")
    assert unsubscribe.verify_token(token, SECRET) == "a@x.com"


# --- #17: trang huỷ nhận mail (public) ---




@pytest.fixture
def anon(settings_for, clean_db):
    from app.main import create_app

    with TestClient(create_app(settings_for("dev"), start_worker=False), follow_redirects=False) as c:
        yield c


def reasons(client):
    with client.app.state.engine.connect() as c:
        return dict(c.execute(text("SELECT email, reason FROM suppressions")).all())


def token_for(email):
    return unsubscribe.make_token(email, BASE_ENV["SECRET_KEY"])


def test_get_only_asks_for_confirmation(anon):
    r = anon.get(f"/unsubscribe/{token_for('An@stu.ptit.edu.vn')}")
    assert r.status_code == 200
    assert "an@stu.ptit.edu.vn" in r.text and "Huỷ nhận mail" in r.text and 'method="post"' in r.text
    assert reasons(anon) == {}  # mở link (kể cả máy quét link, trang xem trước) không huỷ


def test_post_unsubscribes_and_confirms(anon):
    r = anon.post(f"/unsubscribe/{token_for('an@stu.ptit.edu.vn')}")
    assert r.status_code == 200 and "Đã huỷ" in r.text
    assert reasons(anon) == {"an@stu.ptit.edu.vn": "unsubscribe"}
    assert anon.post(f"/unsubscribe/{token_for('an@stu.ptit.edu.vn')}").status_code == 200  # bấm lại không lỗi


def test_gmail_one_click_post(anon):
    r = anon.post(f"/unsubscribe/{token_for('b@ptit.edu.vn')}", data={"List-Unsubscribe": "One-Click"})
    assert r.status_code == 200 and reasons(anon) == {"b@ptit.edu.vn": "unsubscribe"}


def test_existing_bounce_reason_is_kept(anon):
    with anon.app.state.engine.begin() as c:
        c.execute(text("INSERT INTO suppressions (email, reason) VALUES ('c@ptit.edu.vn', 'bounce')"))
    anon.post(f"/unsubscribe/{token_for('c@ptit.edu.vn')}")
    assert reasons(anon) == {"c@ptit.edu.vn": "bounce"}


@pytest.mark.parametrize("method", ["get", "post"])
def test_tampered_token_is_400(anon, method):
    good = token_for("an@stu.ptit.edu.vn")
    bad = unsubscribe.make_token("x@ptit.edu.vn", "khac").split(".")[1]
    r = getattr(anon, method)(f"/unsubscribe/{good.split('.')[0]}.{bad}")
    assert r.status_code == 400 and "không hợp lệ" in r.text
    assert reasons(anon) == {}
