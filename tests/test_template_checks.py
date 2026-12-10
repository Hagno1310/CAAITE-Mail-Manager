import pytest

from app.mail_templates import check_template

OK_HTML = '<p>Chào {{ho_ten}}</p><a href="{{unsubscribe_url}}">Huỷ</a>'


def test_valid_template_has_no_errors_and_lists_variables():
    c = check_template("Khoá {{ten_khoa}}", OK_HTML)
    assert c.errors == []
    assert c.variables == ["ho_ten", "ten_khoa", "unsubscribe_url"]


def test_missing_unsubscribe_url_is_an_error():
    c = check_template("x", "<p>{{ho_ten}}</p>")
    assert any("unsubscribe_url" in e for e in c.errors)


def test_syntax_error_is_an_error_with_line():
    c = check_template("x", "<p>\n{{ ho_ten </p>\n" + OK_HTML)
    assert any("dòng 2" in e for e in c.errors)


def test_bad_variable_name_is_an_error():
    c = check_template("{{Ten}}", OK_HTML)
    assert any("Ten" in e for e in c.errors)


@pytest.mark.parametrize("snippet", [
    '<img src="images/logo.png">',
    '<img src="/static/logo.png">',
    "<img src='file:///C:/logo.png'>",
    '<div style="background:url(bg.jpg)"></div>',
    "<style>.h{background-image:url('../bg.jpg')}</style>",
    '<img src="data:image/png;base64,' + "A" * 11000 + '">',
    '<img src="data:image/png;base64,' + "A" * 6000 + "\n" + "A" * 6000 + '">',
    '<img srcset="logo@2x.png 2x, https://x.vn/a.png 1x">',
    '<td background="bg.jpg"></td>',
    '<img alt="a>b" src="logo.png">',
    '<img src="cid:logo">',
])
def test_risky_image_paths_are_warnings_not_errors(snippet):
    c = check_template("x", snippet + OK_HTML)
    assert c.errors == []
    assert len(c.warnings) == 1


@pytest.mark.parametrize("snippet", [
    '<img src="https://ptitai.org/logo.png">',
    '<img src="{{course_image_url}}">',
    '<img src="data:image/png;base64,AAAA">',
    '<div style="background:url(https://x.vn/bg.jpg)"></div>',
])
def test_absolute_or_variable_or_small_inline_images_are_fine(snippet):
    assert check_template("x", snippet + OK_HTML).warnings == []


def test_url_text_outside_css_is_not_an_image():
    assert check_template("x", "<p>Gõ url(foo) để thử</p>" + OK_HTML).warnings == []


def test_same_image_warned_once():
    html = '<img src="logo.png"><img src="logo.png">' + OK_HTML
    assert len(check_template("x", html).warnings) == 1
