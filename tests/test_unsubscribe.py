import pytest

from app import unsubscribe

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
