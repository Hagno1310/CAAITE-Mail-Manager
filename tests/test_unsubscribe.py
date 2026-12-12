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


def details(client):
    with client.app.state.engine.connect() as c:
        return dict(c.execute(text("SELECT email, detail FROM suppressions")).all())


def test_keep_link_changes_nothing_and_points_to_the_centre_site(anon):
    r = anon.get(f"/unsubscribe/{token_for('an@stu.ptit.edu.vn')}?keep=1")
    assert r.status_code == 200 and "Cảm ơn bạn đã ở lại" in r.text and "https://courses.ptitai.org" in r.text
    assert reasons(anon) == {}


def test_page_has_no_app_header(anon):
    r = anon.get(f"/unsubscribe/{token_for('an@stu.ptit.edu.vn')}")
    assert "site-header" not in r.text and "Huỷ đăng ký nhận mail" in r.text


def test_feedback_is_saved_on_the_unsubscribe_row(anon):
    t = token_for("an@stu.ptit.edu.vn")
    anon.post(f"/unsubscribe/{t}")
    r = anon.post(f"/unsubscribe/{t}/feedback", data={"reason": ["too_many", "bogus"], "note": "  <b>ít thôi</b> "})
    assert r.status_code == 200 and "Cảm ơn bạn!" in r.text and "&lt;b&gt;" not in r.text
    assert details(anon) == {"an@stu.ptit.edu.vn": "Nhận quá nhiều mail; <b>ít thôi</b>"}


def test_skip_feedback_saves_nothing(anon):
    t = token_for("an@stu.ptit.edu.vn")
    anon.post(f"/unsubscribe/{t}")
    anon.post(f"/unsubscribe/{t}/feedback", data={"reason": "too_many", "skip": "1"})
    assert details(anon) == {"an@stu.ptit.edu.vn": None}


def test_feedback_never_overwrites_a_bounce_note(anon):
    with anon.app.state.engine.begin() as c:
        c.execute(text("INSERT INTO suppressions (email, reason, detail) VALUES ('c@ptit.edu.vn', 'bounce', 'hard')"))
    anon.post(f"/unsubscribe/{token_for('c@ptit.edu.vn')}/feedback", data={"reason": "other"})
    assert details(anon) == {"c@ptit.edu.vn": "hard"}


def test_resubscribe_undoes_own_unsubscribe(anon):
    t = token_for("an@stu.ptit.edu.vn")
    anon.post(f"/unsubscribe/{t}")
    r = anon.post(f"/unsubscribe/{t}/resubscribe")
    assert "Chào mừng bạn quay lại" in r.text and reasons(anon) == {}


def test_resubscribe_cannot_lift_a_bounce_or_admin_block(anon):
    with anon.app.state.engine.begin() as c:
        c.execute(text("INSERT INTO suppressions (email, reason) VALUES ('c@ptit.edu.vn', 'manual')"))
    r = anon.post(f"/unsubscribe/{token_for('c@ptit.edu.vn')}/resubscribe")
    assert "Chưa nhận lại được" in r.text and reasons(anon) == {"c@ptit.edu.vn": "manual"}


@pytest.mark.parametrize("path", ["feedback", "resubscribe"])
def test_tampered_token_on_followups_is_400(anon, path):
    good = token_for("an@stu.ptit.edu.vn")
    bad = unsubscribe.make_token("x@ptit.edu.vn", "khac").split(".")[1]
    r = anon.post(f"/unsubscribe/{good.split('.')[0]}.{bad}/{path}", data={"reason": "other"})
    assert r.status_code == 400 and reasons(anon) == {}
