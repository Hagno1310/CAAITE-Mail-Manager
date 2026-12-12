"""#25: trang Hướng dẫn có ảnh minh hoạ thật; trang chủ là bảng điều khiển (redesign 12/2026)."""

from pathlib import Path

STATIC = Path(__file__).parent.parent / "app" / "static" / "guide"


def test_guide_has_seven_illustrated_steps(signed_in_client):
    page = signed_in_client.get("/guide").text
    assert "Chuẩn bị trước khi gửi" in page and 'href="/campaigns/new"' in page
    for n in range(1, 8):
        assert f'id="buoc-{n}"' in page
        assert f'src="/static/guide/step-{n}.webp?v=' in page and f'alt="Màn hình bước {n}:' in page
        assert (STATIC / f"step-{n}.webp").stat().st_size > 1000
    assert signed_in_client.get("/static/guide/step-1.webp").status_code == 200


def test_menu_and_each_step_link_to_the_guide(signed_in_client):
    assert '<a href="/guide" aria-current="page">' in signed_in_client.get("/guide").text
    assert 'href="/guide#buoc-1"' in signed_in_client.get("/campaigns/new").text


def test_home_dashboard_first_run_then_shows_work_in_progress(signed_in_client):
    from tests.test_campaigns import new_draft, new_template

    c = signed_in_client
    page = c.get("/").text
    assert "Bắt đầu trong 3 bước" in page and 'href="/templates/new"' in page
    new_draft(c, new_template(c), name="Đợt soạn dở")
    page = c.get("/").text
    assert "Bắt đầu trong 3 bước" not in page
    assert "Đang soạn dở" in page and "Đợt soạn dở" in page and "Bước 2: Khoá học" in page
