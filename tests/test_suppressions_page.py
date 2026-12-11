"""#18: trang "Không nhận mail nữa" (danh sách chặn, SPEC mục 4.4)."""

from sqlalchemy import text


def rows(client):
    with client.app.state.engine.connect() as c:
        return dict(c.execute(text("SELECT email, reason FROM suppressions ORDER BY email")).all())


def add(client, emails, detail=""):
    return client.post("/suppressions", data={"emails": emails, "detail": detail})


def test_add_by_hand_lowercases_and_skips_bad_lines(signed_in_client):
    c = signed_in_client
    r = add(c, "A@PTIT.edu.vn\nb@stu.ptit.edu.vn, khong-phai-email\n\n", "SV xin không nhận")
    assert r.status_code == 303
    assert rows(c) == {"a@ptit.edu.vn": "manual", "b@stu.ptit.edu.vn": "manual"}
    page = c.get(r.headers["location"]).text
    assert "Đã thêm 2 email" in page and "khong-phai-email" in page
    assert "SV xin không nhận" in c.get("/suppressions").text


def test_search_and_filter_by_reason(signed_in_client):
    c = signed_in_client
    with c.app.state.engine.begin() as conn:
        conn.execute(text("INSERT INTO suppressions (email, reason) VALUES ('an@ptit.edu.vn', 'unsubscribe'), "
                          "('binh@ptit.edu.vn', 'bounce')"))
    assert "binh@ptit.edu.vn" not in c.get("/suppressions?q=an@").text
    page = c.get("/suppressions?reason=bounce").text
    assert "binh@ptit.edu.vn" in page and "an@ptit.edu.vn" not in page
    assert "Địa chỉ hỏng" in page


def test_remove_lets_the_address_receive_mail_again(signed_in_client):
    c = signed_in_client
    add(c, "a@ptit.edu.vn")
    assert c.post("/suppressions/delete", data={"email": "A@ptit.edu.vn"}).status_code == 303
    assert rows(c) == {}


def test_menu_has_the_page(signed_in_client):
    assert 'href="/suppressions"' in signed_in_client.get("/").text
