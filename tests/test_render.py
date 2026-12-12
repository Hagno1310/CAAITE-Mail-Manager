import pytest
from markupsafe import Markup

from app import render


# --- Phát hiện biến ---

def test_finds_variables_in_subject_and_html():
    found = render.find_variables("Chào {{ho_ten}}", "<p>{{ ten_khoa }} — {{unsubscribe_url}}</p>")
    assert found == {"ho_ten", "ten_khoa", "unsubscribe_url"}


@pytest.mark.parametrize("html", [
    "{{Ho_Ten}}",
    "{{course.name}}",
    "{{ten|upper}}",
    "{% if x %}a{% endif %}",
    "{{ a + b }}",
    "{% raw %}{{c}}{% endraw %}",
    "{# ghi chú #}",
])
def test_rejects_anything_but_plain_lowercase_variables(html):
    with pytest.raises(render.TemplateError):
        render.find_variables("Tiêu đề", html)


def test_syntax_error_reports_line_number():
    with pytest.raises(render.TemplateError, match="dòng 3"):
        render.find_variables("x", "<p>\n<b>\n{{ ten </b>")


# --- Render mail ---

UNSUB = "https://mail.example/unsubscribe/tok"


def test_text_values_are_html_escaped():
    m = render.render_mail("x", "<p>{{ho_ten}}</p>", {"ho_ten": "<script>alert(1)</script>"}, UNSUB)
    assert "<script>" not in m.html
    assert "&lt;script&gt;" in m.html


def test_markup_values_keep_their_html():
    m = render.render_mail("x", "<div>{{mo_ta}}</div>", {"mo_ta": Markup("<b>AI</b> cơ bản")}, UNSUB)
    assert "<div><b>AI</b> cơ bản</div>" in m.html


def test_subject_is_not_escaped_and_has_no_newlines():
    m = render.render_mail("Khoá {{ten_khoa}}\r\n", "<p></p>", {"ten_khoa": "AI & Data\nBcc: x@y.z"}, UNSUB)
    assert m.subject == "Khoá AI & Data Bcc: x@y.z"


@pytest.mark.parametrize("sep", [" ", " ", "", "", ""])
def test_subject_drops_every_kind_of_line_break(sep):
    m = render.render_mail("{{t}}", "<p></p>", {"t": f"A{sep}B"}, UNSUB)
    assert m.subject == "A B"


@pytest.mark.parametrize("empty", [None, "", "   "])
def test_empty_values_count_as_missing(empty):
    with pytest.raises(render.MissingValues) as e:
        render.render_mail("x", "{{ho_ten}}", {"ho_ten": empty}, UNSUB)
    assert e.value.names == {"ho_ten"}


def test_missing_values_are_all_named():
    with pytest.raises(render.MissingValues) as e:
        render.render_mail("{{a}}", "{{b}} {{c}}", {"b": "1"}, UNSUB)
    assert e.value.names == {"a", "c"}


def test_unsubscribe_url_is_always_the_system_value():
    m = render.render_mail("x", '<a href="{{unsubscribe_url}}">Huỷ</a>', {"unsubscribe_url": "https://evil"}, UNSUB)
    assert UNSUB in m.html
    assert "evil" not in m.html


def test_text_version_keeps_words_and_link_urls():
    html = "<html><head><style>p{color:red}</style></head><body><h1>Khoá AI</h1><p>Đăng ký <a href=\"https://lms.x/c/1\">tại đây</a></p></body></html>"
    m = render.render_mail("x", html, {}, UNSUB)
    assert "Khoá AI" in m.text
    assert "tại đây (https://lms.x/c/1)" in m.text
    assert "color:red" not in m.text


def test_text_version_cleans_spacing_and_links():
    html = ('<table><tr><td>Học phí</td><td>3.500.000đ</td></tr></table>'
            '<p>Xem&nbsp;&nbsp;ngay <a href="https://x.vn">https://x.vn</a> <a href="javascript:alert(1)">bấm</a></p>')
    text = render.render_mail("x", html, {}, UNSUB).text
    assert "Học phí 3.500.000đ" in text
    assert "Xem ngay https://x.vn bấm" in text


# --- Định dạng ---

def test_date_is_vietnam_local_day():
    # 2026-03-01 17:30 UTC = 2026-03-02 00:30 giờ VN
    assert render.format_date(1772386200) == "02/03/2026"


@pytest.mark.parametrize("zero", [0, "0", None, ""])
def test_unset_date_is_empty(zero):
    assert render.format_date(zero) == ""


@pytest.mark.parametrize("bad", ["abc", "1,2", float("nan")])
def test_non_numeric_money_raises_value_error(bad):
    with pytest.raises(ValueError):
        render.format_money(bad)


@pytest.mark.parametrize("amount, text", [
    (3500000, "3.500.000đ"),
    (0, "0đ"),
    (999, "999đ"),
    ("1200000", "1.200.000đ"),
    (1500000.0, "1.500.000đ"),
    ("3.500.000", "3.500.000đ"),
    ("1,200,000 VND", "1.200.000đ"),
    (2.5, "3đ"),
])
def test_money_uses_dot_thousands_and_dong_sign(amount, text):
    assert render.format_money(amount) == text


def test_render_highlighted_marks_text_values_and_missing_but_not_attributes():
    subject, html = render.render_highlighted(
        "Chào {{ho_ten}} — {{lop}}", '<p>Chào {{ho_ten}}</p><a href="{{course_url}}">{{course_url}}</a> {{lop}} <a href="{{unsubscribe_url}}">x</a>',
        {"ho_ten": "<An>", "course_url": "https://m/1"}, lambda n: {"lop": "Lớp"}.get(n, n))
    assert subject == "Chào <An> — «Lớp»"
    assert '<mark class="mt-val" title="ho_ten">&lt;An&gt;</mark>' in html  # escape, tô vàng
    assert 'href="https://m/1"' in html and '<mark class="mt-miss">«Lớp»</mark>' in html
    assert 'href="#"' in html and "@@MT" not in html and "<style>" in html
