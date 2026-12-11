"""#24: mẫu mail bố cục chuẩn — nhân viên điền ô, hệ thống dựng HTML an toàn cho email."""

from app import email_layout, render

BASE = "https://mail.ptitai.org"


def build(**changes):
    return email_layout.build_html({**email_layout.DEFAULTS, "heading": "Khai giảng {{course_fullname}}", **changes}, BASE)


def test_layout_has_logo_course_card_button_and_unsubscribe():
    html = build()
    assert f'src="{BASE}/static/logo.png"' in html
    assert "{{course_fullname}}" in html and "{{course_startdate}}" in html and "{{course_url}}" in html
    assert 'href="{{unsubscribe_url}}"' in html
    assert render.find_variables("", html) >= {"ho_ten", "course_fullname", "unsubscribe_url"}


def test_typed_text_is_escaped_but_codes_are_kept():
    html = build(intro="Giảm <b>50%</b> cho {{ho_ten}}\ndòng 2\n\nĐoạn 2")
    assert "&lt;b&gt;50%&lt;/b&gt;" in html and "{{ho_ten}}" in html
    assert "dòng 2" in html and html.count("<p ") >= 2  # đoạn trống = đoạn mới, xuống dòng = <br>
    assert "<br>" in html


def test_parts_can_be_switched_off():
    html = build(greeting_on=False, show_image=False, show_summary=False)
    assert "{{ho_ten}}" not in html
    assert "{{course_image_url}}" not in html and "{{course_summary}}" not in html


def test_renders_for_a_recipient():
    mail = render.render_mail("Khoá {{course_fullname}}", build(), {
        "ho_ten": "An", "course_fullname": "Học máy", "course_startdate": "02/03/2027", "course_url": "https://x",
        "course_image_url": "https://x/a.png", "course_summary": "Mô tả", "course_enddate": "24/04/2027",
    }, unsubscribe_url="https://u")
    assert "Chào An," in mail.html and "Học máy" in mail.html


LAYOUT_FORM = {
    "kind": "layout", "name": "Khai giảng chuẩn", "subject": "Khai giảng {{course_fullname}}",
    "layout_heading": "Khai giảng {{course_fullname}}", "layout_greeting_on": "1", "layout_greeting": "Chào {{ho_ten}},",
    "layout_intro": "Ưu đãi <b>20%</b>", "layout_show_image": "1", "layout_button_text": "Đăng ký",
    "layout_button_url": "{{course_url}}", "layout_closing": "Hẹn gặp!", "layout_signature": "CAAITE",
}


def test_new_template_defaults_to_layout_and_saves_built_html(signed_in_client):
    client = signed_in_client
    page = client.get("/templates/new").text
    assert "Bố cục chuẩn (khuyên dùng)" in page and "Chèn thông tin<" in page and 'name="layout_heading"' in page
    r = client.post("/templates", data=LAYOUT_FORM)
    assert r.status_code == 303
    edit = client.get(r.headers["location"]).text
    assert 'value="Khai giảng {{course_fullname}}"' in edit  # các ô giữ nguyên để sửa tiếp
    from sqlalchemy import text
    with client.app.state.engine.connect() as c:
        html, layout = c.execute(text("SELECT html, layout FROM templates")).one()
    assert "&lt;b&gt;20%&lt;/b&gt;" in html and "{{unsubscribe_url}}" in html and "{{course_summary}}" not in html
    assert layout["show_summary"] is False and layout["greeting_on"] is True
    assert "Bố cục chuẩn" in client.get("/templates").text


def test_layout_preview_uses_realistic_sample_data(signed_in_client):
    r = signed_in_client.post("/templates/preview", json={"subject": "Khai giảng {{course_fullname}}",
                                                         "layout": {"heading": "Xin chào {{ho_ten}}"}})
    data = r.json()
    assert data["errors"] == [] and data["subject"] == "Khai giảng Học máy cơ bản"
    assert "Xin chào Nguyễn Văn An" in data["html"]


def test_html_mode_still_available(signed_in_client):
    page = signed_in_client.get("/templates/new?kind=html").text
    assert 'name="html"' in page and 'name="kind" value="html"' in page
