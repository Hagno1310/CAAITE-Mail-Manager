"""Bước 5: kiểm tra danh sách người nhận (SPEC mục 4.2)."""

from app import checks

MAPPING = {
    "email_column": "Email",
    "variables": {
        "ho_ten": {"source": "column", "value": "Họ và tên"},
        "hotline": {"source": "fixed", "value": "0912"},
        "ten_khoa": {"source": "course", "value": "course_fullname"},
    },
}


def rows(*pairs):
    """(email, họ tên) → dòng như campaign_rows, đánh số từ dòng 2."""
    return [(n, {"Email": e, "Họ và tên": name}) for n, (e, name) in enumerate(pairs, 2)]


def test_valid_row_becomes_recipient_with_values_of_excel_columns():
    report = checks.check_rows(rows((" An@Stu.PTIT.edu.vn ", "An")), MAPPING)
    assert report.valid == [checks.Recipient(2, "an@stu.ptit.edu.vn", {"ho_ten": "An"})]


def test_badly_formatted_email_is_excluded_and_listed():
    report = checks.check_rows(rows(("an@stu.ptit.edu.vn", "An"), ("bình@", "Bình"), ("c d@ptit.edu.vn", "C")), MAPPING)
    assert [r.row_number for r in report.valid] == [2]
    assert report.invalid == [(3, "bình@"), (4, "c d@ptit.edu.vn")]


def test_duplicate_email_ignoring_case_keeps_first_row():
    report = checks.check_rows(rows(("an@ptit.edu.vn", "An"), ("b@ptit.edu.vn", "B"), ("AN@ptit.edu.vn", "An 2")), MAPPING)
    assert [r.row_number for r in report.valid] == [2, 3]
    assert report.duplicates == [(4, "AN@ptit.edu.vn", 2)]


def test_email_in_suppression_list_is_excluded():
    report = checks.check_rows(rows(("an@ptit.edu.vn", "An"), ("B@ptit.edu.vn", "B")), MAPPING, suppressed={"b@ptit.edu.vn"})
    assert [r.row_number for r in report.valid] == [2]
    assert report.suppressed == [(3, "B@ptit.edu.vn")]


def test_blank_cell_in_mapped_column_blocks_sending_and_names_the_column():
    report = checks.check_rows(rows(("an@ptit.edu.vn", ""), ("", "Bình"), ("c@ptit.edu.vn", "C")), MAPPING)
    assert report.missing == [(2, "Họ và tên", "an@ptit.edu.vn"), (3, "Email", "")]
    assert [r.row_number for r in report.valid] == [4]
    assert report.blocked
    assert not checks.check_rows(rows(("c@ptit.edu.vn", "C")), MAPPING).blocked


def test_email_outside_ptit_domains_is_only_a_warning():
    report = checks.check_rows(rows(("a@stu.ptit.edu.vn", "A"), ("b@ptit.edu.vn", "B"), ("c@gmail.com", "C")), MAPPING)
    assert [r.row_number for r in report.valid] == [2, 3, 4]
    assert report.outside_domain == [(4, "c@gmail.com")]


def test_summary_counts_each_kind_and_rows_with_missing_data_once():
    report = checks.check_rows(rows(
        ("a@ptit.edu.vn", "A"), ("A@ptit.edu.vn", "A"), ("x", "X"), ("s@ptit.edu.vn", "S"),
        ("g@gmail.com", "G"), ("", ""), ("m@ptit.edu.vn", ""),
    ), {**MAPPING, "variables": {**MAPPING["variables"], "ten": {"source": "column", "value": "Email"}}},
        suppressed={"s@ptit.edu.vn"})
    assert report.summary == ("Sẽ gửi 2 người (1 người ngoài PTIT — vẫn gửi) · "
                              "Đã loại 3: 1 trùng, 1 sai định dạng, 1 không nhận mail nữa · 2 dòng thiếu dữ liệu")
    assert checks.check_rows(rows(("a@ptit.edu.vn", "A")), MAPPING).summary == "Sẽ gửi 1 người"


def test_errors_csv_lists_problem_rows_in_order_and_defuses_formulas():
    report = checks.check_rows(rows(
        ("a@ptit.edu.vn", ""), ("=HYPERLINK(1)", "X"), ("a@ptit.edu.vn", "A"), ("g@gmail.com", "G"),
    ), MAPPING, suppressed=set())
    text = checks.errors_csv(report).decode("utf-8-sig")
    assert text.splitlines() == [
        "Dòng Excel,Email,Lỗi",
        '2,a@ptit.edu.vn,"Thiếu cột ""Họ và tên"""',
        "3,'=HYPERLINK(1),Email sai định dạng",
        "4,a@ptit.edu.vn,Trùng email với dòng 2",
    ]


def test_problem_lists_for_display_skip_empty_kinds():
    report = checks.check_rows(rows(("x", "X"), ("g@gmail.com", "G")), MAPPING)
    assert report.problem_lists() == [
        ("Đã loại — email sai định dạng", ["dòng Excel số 2: x"], ""),
        ("Lưu ý — ngoài PTIT (vẫn gửi)", ["dòng Excel số 3: g@gmail.com"], "warning"),
    ]
