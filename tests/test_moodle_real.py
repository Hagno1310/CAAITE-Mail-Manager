"""Đối chiếu với response THẬT của courses.ptitai.org (fixture moodle_real_*.json)."""

from markupsafe import Markup

from tests.moodle_fakes import REAL_CATEGORIES, REAL_COURSES, FakeMoodle, make_client

TODAY_NOON_VN = 1796878800  # 10/12/2026 12:00 giờ VN


def client():
    return make_client(FakeMoodle(courses=REAL_COURSES, categories=REAL_CATEGORIES), clock=lambda: TODAY_NOON_VN)


def by_id(course_id):
    return next(c for c in client().courses() if c.id == course_id).fields


def test_real_courses_sorted_upcoming_then_started():
    # 01/01/2027 (12), 15/02/2027 (3) | đã khai giảng: 07/11/2026 (11), 02/10/2026 (9); bỏ khoá site 1
    assert [c.id for c in client().courses()] == [12, 3, 11, 9]


def test_real_course_fields():
    c = by_id(3)
    assert c["course_fullname"] == "Ứng dụng GenAI trong Marketing số"
    assert c["course_category"] == "Marketing & AI · Thiết kế AI"
    assert c["course_startdate"] == "15/02/2027"
    assert c["course_enddate"] == ""
    assert c["course_url"] == "https://lms.ptitai.org/course/view.php?id=3"
    assert c["course_cf_show_on_landing"] == "Có"
    assert c["course_cf_registration_form_url"].startswith("https://docs.google.com/forms/")


def test_real_textarea_fields_are_clean_html():
    c = by_id(3)
    assert isinstance(c["course_cf_hero_tags"], Markup)
    assert "Sinh ảnh &amp; video AI" in c["course_cf_hero_tags"]  # escape đúng một lần
    assert "<img" not in c["course_cf_cover_image"]


def test_real_empty_custom_fields_are_empty_strings():
    assert by_id(9)["course_cf_landing_slug"] == ""


def test_real_categories_unescaped():
    names = {c["name"] for c in client().categories()}
    assert "Marketing & AI · Thiết kế AI" in names
