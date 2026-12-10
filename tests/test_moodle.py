"""Kết nối Moodle (SPEC mục 5). Fixture tạm trong tests/fixtures/ — thay bằng response thật khi có token."""

import httpx
import pytest

from app import moodle
from tests.moodle_fakes import COURSES, MOODLE_URL, NOW, FakeMoodle, make_client


def raw(course_id):
    return next(c for c in COURSES["courses"] if c["id"] == course_id)


# --- Chuẩn hoá trường khoá học ---

def test_basic_fields():
    course = moodle.normalize_course(raw(7), MOODLE_URL)
    assert course.id == 7
    c = course.fields
    assert c["course_fullname"] == "Khoá học máy cơ bản"
    assert c["course_shortname"] == "ML101"
    assert c["course_category"] == "Học máy"
    assert c["course_url"] == "https://lms.ptitai.org/course/view.php?id=7"
    assert c["course_startdate"] == "02/03/2026"
    assert c["course_enddate"] == "24/04/2026"


def test_unset_enddate_is_empty():
    assert moodle.normalize_course(raw(8), MOODLE_URL).fields["course_enddate"] == ""


def test_summary_is_sanitized_html_without_scripts_handlers_or_images():
    summary = moodle.normalize_course(raw(7), MOODLE_URL).fields["course_summary"]
    assert "<b>học máy</b>" in summary
    assert "<script" not in summary and "alert" not in summary
    assert "onclick" not in summary
    assert "<img" not in summary


def test_summary_is_marked_safe_for_rendering():
    from markupsafe import Markup

    assert isinstance(moodle.normalize_course(raw(7), MOODLE_URL).fields["course_summary"], Markup)


def test_custom_fields_money_date_and_text():
    c = moodle.normalize_course(raw(7), MOODLE_URL).fields
    assert c["course_cf_hoc_phi"] == "3.500.000đ"
    assert c["course_cf_han_dang_ky"] == "13/02/2026"
    assert c["course_cf_hinh_thuc"] == "Online"
    assert c["course_cf_link_dang_ky"] == "https://forms.gle/abc"


def test_empty_money_field_stays_empty():
    assert moodle.normalize_course(raw(8), MOODLE_URL).fields["course_cf_hoc_phi"] == ""


def test_custom_field_names_are_valid_variable_names():
    c = moodle.normalize_course({**raw(8), "customfields": [{"shortname": "HinhThuc-2", "type": "text", "value": "Offline"}]}, MOODLE_URL)
    assert c.fields["course_cf_hinhthuc_2"] == "Offline"


def test_custom_field_name_collision_keeps_first():
    fields = [{"shortname": "HocPhi", "type": "text", "value": "1"}, {"shortname": "hocphi", "type": "text", "value": "2"}]
    c = moodle.normalize_course({**raw(8), "customfields": fields}, MOODLE_URL)
    assert c.fields["course_cf_hocphi"] == "1"


def test_text_from_moodle_is_unescaped_so_it_is_not_escaped_twice():
    c = moodle.normalize_course(raw(10), MOODLE_URL).fields
    assert c["course_fullname"] == "Thị giác máy tính & R&D"
    assert c["course_cf_trang"] == "https://x.vn/a?b=1&c=2"


def test_checkbox_is_not_money_even_with_fee_in_name():
    assert moodle.normalize_course(raw(10), MOODLE_URL).fields["course_cf_fee_waived"] == "Yes"


def test_textarea_field_is_sanitized_html():
    from markupsafe import Markup

    note = moodle.normalize_course(raw(10), MOODLE_URL).fields["course_cf_ghi_chu"]
    assert isinstance(note, Markup)
    assert "<b>laptop</b>" in note and "script" not in note


def test_summary_drops_links_that_need_a_moodle_token():
    summary = moodle.normalize_course(raw(7), MOODLE_URL).fields["course_summary"]
    assert "pluginfile.php" not in summary
    assert "Đề cương" in summary
    assert 'href="https://ptitai.org/ai"' in summary


# --- Client: lọc, sắp xếp, cache, lỗi ---

def test_request_uses_rest_endpoint_function_and_token():
    fake = FakeMoodle()
    make_client(fake).courses()
    req = fake.calls[0]
    assert str(req.url).startswith("https://lms.ptitai.org/webservice/rest/server.php")
    assert req.url.params["wsfunction"] == "core_course_get_courses_by_field"
    assert req.url.params["wstoken"] == "secret-token"
    assert req.url.params["moodlewsrestformat"] == "json"


def test_keeps_only_visible_real_courses_upcoming_first():
    ids = [c.id for c in make_client(FakeMoodle()).courses()]
    assert ids == [7, 10, 8]  # sắp khai giảng (tăng dần) rồi đã khai giảng; bỏ id=1 và khoá ẩn 9


def test_course_starting_earlier_today_still_counts_as_upcoming():
    # khoá 7 bắt đầu 00:30 ngày 02/03/2026 (giờ VN); lúc 15:00 cùng ngày vẫn tính là "sắp khai giảng"
    ids = [c.id for c in make_client(FakeMoodle(), clock=lambda: 1772438400).courses()]
    assert ids[0] == 7


def test_categories_with_parent():
    cats = make_client(FakeMoodle()).categories()
    assert {"id": 5, "name": "Thị giác", "parent": 3} in cats


def test_results_cached_for_5_minutes():
    fake, now = FakeMoodle(), [NOW]
    client = make_client(fake, clock=lambda: now[0])
    client.courses()
    now[0] += 299
    client.courses()
    assert len(fake.calls) == 1
    now[0] += 2
    client.courses()
    assert len(fake.calls) == 2


@pytest.mark.parametrize("handler, message", [
    (lambda r: httpx.Response(200, json={"exception": "moodle_exception", "errorcode": "invalidtoken", "message": "Invalid token"}),
     "Token Moodle không hợp lệ"),
    (lambda r: httpx.Response(200, json={"exception": "webservice_access_exception", "errorcode": "accessexception", "message": "Access control exception"}),
     "không có quyền"),
    (lambda r: (_ for _ in ()).throw(httpx.ConnectTimeout("timeout")), "Không kết nối được Moodle"),
    (lambda r: httpx.Response(500, text="Internal error"), "Moodle trả lỗi HTTP 500"),
    (lambda r: httpx.Response(200, text="<html>login</html>"), "không phải JSON"),
])
def test_moodle_failures_become_friendly_errors(handler, message):
    with pytest.raises(moodle.MoodleError, match=message):
        make_client(FakeMoodle(handler)).courses()


def test_failures_are_not_cached():
    responses = [httpx.Response(500), httpx.Response(200, json=COURSES)]
    fake = FakeMoodle(lambda r: responses.pop(0))
    client = make_client(fake)
    with pytest.raises(moodle.MoodleError):
        client.courses()
    assert [c.id for c in client.courses()] == [7, 10, 8]


# --- Bản chụp khoá học (lưu JSON vào DB rồi đọc lại để render) ---

def test_snapshot_round_trip_keeps_html_fields_safe_and_text_escaped():
    import json

    from app import render

    course = moodle.normalize_course({**raw(7), "fullname": "AI &lt;cơ bản&gt;"}, MOODLE_URL)  # Moodle escape sẵn
    stored = json.loads(json.dumps(moodle.course_snapshot(course)))  # như lưu jsonb rồi đọc lại
    values = moodle.snapshot_values(stored)
    mail = render.render_mail("x", "<h1>{{course_fullname}}</h1>{{course_summary}}{{unsubscribe_url}}", values, "#")
    assert "<h1>AI &lt;cơ bản&gt;</h1>" in mail.html
    assert "<b>học máy</b>" in mail.html


def test_snapshot_keeps_course_id_and_fields():
    course = moodle.normalize_course(raw(7), MOODLE_URL)
    snap = moodle.course_snapshot(course)
    assert snap["id"] == 7
    assert moodle.snapshot_values(snap)["course_startdate"] == "02/03/2026"


def test_refresh_drops_cache():
    fake = FakeMoodle()
    client = make_client(fake)
    client.courses()
    client.refresh()
    client.courses()
    assert len(fake.calls) == 2
