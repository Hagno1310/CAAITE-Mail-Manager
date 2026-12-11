"""Mẫu mail bố cục chuẩn (#24): nhân viên điền ô, hệ thống dựng HTML email an toàn, đúng thương hiệu.

Kết quả là HTML có biến `{{...}}` như mẫu tự viết, nên phần còn lại (ghép thông tin, render, gửi) không đổi.
Chữ người dùng gõ được escape HTML; mã `{{ten_bien}}` không bị escape nên vẫn là biến.
HTML dùng bảng + style inline (Gmail/Outlook bỏ <style> và flexbox). Màu, chữ theo DESIGN.md.
"""

from markupsafe import Markup, escape

DEFAULTS = {
    "heading": "",
    "greeting_on": True,
    "greeting": "Chào {{ho_ten}},",
    "intro": "",
    "show_image": True,
    "show_summary": True,
    "button_text": "Xem chi tiết & đăng ký",
    "button_url": "{{course_url}}",
    "closing": "Hẹn gặp bạn trong khoá học!",
    "signature": "Trung tâm Đào tạo chuyên sâu AI – PTIT",
}
TEXT_FIELDS = ("heading", "greeting", "intro", "button_text", "button_url", "closing", "signature")
SWITCHES = ("greeting_on", "show_image", "show_summary")

PRIMARY, INK, MUTED, LINE, CANVAS = "#0f47ad", "#1d2125", "#5f676f", "#dee2e6", "#f8f9fa"
FONT = "'Work Sans', Arial, Helvetica, sans-serif"
P = f"margin:0 0 16px;font:400 16px/1.6 {FONT};color:{INK};"


def paragraphs(text: str) -> Markup:
    """Đoạn trống ngăn cách đoạn văn; xuống dòng trong đoạn → <br>."""
    blocks = [b.strip() for b in text.replace("\r\n", "\n").split("\n\n") if b.strip()]
    return Markup("").join(
        Markup(f'<p style="{P}">') + Markup("<br>").join(escape(line) for line in block.split("\n")) + Markup("</p>")
        for block in blocks
    )


def build_html(layout: dict, base_url: str) -> str:
    v = {**DEFAULTS, **layout}
    greeting = Markup(f'<p style="{P}">') + escape(v["greeting"]) + Markup("</p>") if v["greeting_on"] else ""
    image = (Markup('<img src="{{course_image_url}}" alt="{{course_fullname}}" width="536" '
                    'style="display:block;width:100%;max-width:536px;height:auto;border-radius:8px 8px 0 0;border:0;">')
             if v["show_image"] else "")
    summary = (Markup(f'<div style="margin-top:8px;font:400 14px/1.55 {FONT};color:{MUTED};">{{{{course_summary}}}}</div>')
               if v["show_summary"] else "")
    heading, button_url, button_text, signature = (escape(v[k]) for k in ("heading", "button_url", "button_text", "signature"))
    intro, closing = paragraphs(v["intro"]), paragraphs(v["closing"])
    return f"""<!DOCTYPE html>
<html lang="vi"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"></head>
<body style="margin:0;padding:0;background:{CANVAS};">
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="background:{CANVAS};">
<tr><td align="center" style="padding:24px 12px;">
<table role="presentation" width="600" cellpadding="0" cellspacing="0" style="width:100%;max-width:600px;background:#ffffff;border:1px solid {LINE};border-radius:8px;">
<tr><td style="padding:20px 32px;border-bottom:1px solid {LINE};">
  <img src="{escape(base_url.rstrip('/'))}/static/logo.png" alt="CAAITE" height="36" style="height:36px;width:auto;vertical-align:middle;border:0;">
  <span style="font:700 15px {FONT};color:{INK};vertical-align:middle;margin-left:8px;">Trung tâm Đào tạo chuyên sâu AI</span>
</td></tr>
<tr><td style="padding:32px 32px 8px;">
  <h1 style="margin:0 0 20px;font:700 26px/1.25 {FONT};color:{INK};">{heading}</h1>
  {greeting}{intro}
</td></tr>
<tr><td style="padding:8px 32px 8px;">
  <table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="border:1px solid {LINE};border-radius:8px;">
  <tr><td>{image}</td></tr>
  <tr><td style="padding:16px 20px;">
    <div style="font:700 18px/1.35 {FONT};color:{INK};">{{{{course_fullname}}}}</div>
    <div style="margin-top:4px;font:400 14px/1.5 {FONT};color:{INK};">Khai giảng: <strong>{{{{course_startdate}}}}</strong></div>
    {summary}
  </td></tr>
  </table>
</td></tr>
<tr><td align="left" style="padding:16px 32px 24px;">
  <a href="{button_url}" style="display:inline-block;background:{PRIMARY};color:#ffffff;text-decoration:none;font:600 16px {FONT};padding:12px 22px;border-radius:8px;">{button_text}</a>
</td></tr>
<tr><td style="padding:0 32px 28px;">
  {closing}
  <p style="margin:0;font:600 15px/1.5 {FONT};color:{INK};">{signature}</p>
</td></tr>
<tr><td style="padding:16px 32px;border-top:1px solid {LINE};background:{CANVAS};border-radius:0 0 8px 8px;">
  <p style="margin:0;font:400 12px/1.5 {FONT};color:{MUTED};">Bạn nhận được mail này vì có trong danh sách học viên/giảng viên PTIT.
  Không muốn nhận nữa? <a href="{{{{unsubscribe_url}}}}" style="color:{MUTED};">Huỷ nhận mail</a></p>
</td></tr>
</table>
</td></tr>
</table>
</body></html>"""
