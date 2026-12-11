"""#25: trang chủ là hướng dẫn sử dụng có ảnh minh hoạ thật."""

from pathlib import Path

STATIC = Path(__file__).parent.parent / "app" / "static" / "guide"


def test_home_is_a_guide_with_seven_illustrated_steps(signed_in_client):
    page = signed_in_client.get("/").text
    assert "Chuẩn bị trước khi gửi" in page and 'href="/campaigns/new"' in page
    for n in range(1, 8):
        assert f'id="buoc-{n}"' in page
        assert f'src="/static/guide/step-{n}.webp" alt="Màn hình bước {n}:' in page
        assert (STATIC / f"step-{n}.webp").stat().st_size > 1000
    assert signed_in_client.get("/static/guide/step-1.webp").status_code == 200


def test_menu_and_each_step_link_to_the_guide(signed_in_client):
    assert '<a href="/" aria-current="page">Hướng dẫn</a>' in signed_in_client.get("/").text
    assert 'href="/#buoc-1"' in signed_in_client.get("/campaigns/new").text
