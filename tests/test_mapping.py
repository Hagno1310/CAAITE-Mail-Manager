"""Bước 4: chuẩn hoá tên và tự map biến (SPEC mục 4.2)."""

from app import mapping


def test_key_drops_accents_lowercases_and_joins_with_underscore():
    assert mapping.key("Ngày  Khai Giảng") == "ngay_khai_giang"
    assert mapping.key("Đơn vị") == "don_vi"
    assert mapping.key("course_startdate") == "course_startdate"


def test_key_ignores_the_word_va_so_ho_va_ten_matches_ho_ten():
    assert mapping.key("Họ và tên") == mapping.key("ho_ten") == mapping.key("ho_va_ten")


COLUMNS = ["Email", "Họ và tên", "Ngày khai giảng"]
COURSE_FIELDS = ["course_fullname", "course_startdate"]


def test_suggest_maps_variables_whose_name_matches_a_column_or_course_field():
    result = mapping.suggest(["ho_ten", "course_fullname", "hotline"], COLUMNS, COURSE_FIELDS)
    assert result == {
        "email_column": "Email",
        "variables": {
            "ho_ten": {"source": "column", "value": "Họ và tên"},
            "course_fullname": {"source": "course", "value": "course_fullname"},
        },
    }


def test_suggest_matches_a_column_named_like_the_variable_label():
    result = mapping.suggest(["ma_sv"], ["Email", "Mã sinh viên"], COURSE_FIELDS)
    assert result["variables"]["ma_sv"] == {"source": "column", "value": "Mã sinh viên"}


def test_suggest_prefers_column_over_course_field_with_same_name():
    result = mapping.suggest(["ngay_khai_giang"], COLUMNS, ["ngay_khai_giang"])
    assert result["variables"]["ngay_khai_giang"] == {"source": "column", "value": "Ngày khai giảng"}


def test_suggest_reuses_saved_mapping_when_its_column_or_field_still_exists():
    saved = {
        "email_column": "Ngày khai giảng",
        "variables": {
            "ho_ten": {"source": "column", "value": "Ngày khai giảng"},
            "hotline": {"source": "fixed", "value": "0912 345 678"},
            "khai_giang": {"source": "course", "value": "course_startdate"},
            "lop": {"source": "column", "value": "Lớp"},  # file mới không còn cột này
            "cu": {"source": "fixed", "value": "x"},  # mẫu mail không còn biến này
        },
    }
    result = mapping.suggest(["ho_ten", "hotline", "khai_giang", "lop"], COLUMNS, COURSE_FIELDS, saved)
    assert result == {
        "email_column": "Ngày khai giảng",
        "variables": {
            "ho_ten": {"source": "column", "value": "Ngày khai giảng"},
            "hotline": {"source": "fixed", "value": "0912 345 678"},
            "khai_giang": {"source": "course", "value": "course_startdate"},
        },
    }


def test_suggest_ignores_saved_email_column_missing_from_file():
    saved = {"email_column": "Mail SV", "variables": {}}
    assert mapping.suggest([], COLUMNS, COURSE_FIELDS, saved)["email_column"] == "Email"


def test_from_form_builds_mapping_from_dropdown_choices():
    form = {
        "email_column": "Email",
        "var:ho_ten": "column:Họ và tên",
        "var:khai_giang": "course:course_startdate",
        "var:hotline": "fixed", "fixed:hotline": " 0912 345 678 ",
    }
    result, errors = mapping.from_form(form, ["ho_ten", "khai_giang", "hotline"], COLUMNS, COURSE_FIELDS)
    assert errors == []
    assert result == {
        "email_column": "Email",
        "variables": {
            "ho_ten": {"source": "column", "value": "Họ và tên"},
            "khai_giang": {"source": "course", "value": "course_startdate"},
            "hotline": {"source": "fixed", "value": "0912 345 678"},
        },
    }


def test_from_form_requires_email_column_and_a_source_for_every_variable():
    form = {"email_column": "", "var:ho_ten": "", "var:hotline": "fixed", "fixed:hotline": " ",
            "var:lop": "column:Lớp"}
    _, errors = mapping.from_form(form, ["ho_ten", "hotline", "lop"], COLUMNS, COURSE_FIELDS)
    assert errors == [
        "Chưa chọn cột email người nhận",
        "“Họ tên” chưa chọn lấy từ đâu",
        "“Hotline” chưa nhập nội dung",
        "“Lớp” chưa chọn lấy từ đâu",
    ]


def test_saved_column_is_remembered_by_name_even_if_spelled_differently():
    saved = {"email_column": "EMAIL", "variables": {"ten": {"source": "column", "value": "ho va ten"}}}
    result = mapping.suggest(["ten"], COLUMNS, COURSE_FIELDS, saved)
    assert result["email_column"] == "Email"
    assert result["variables"]["ten"] == {"source": "column", "value": "Họ và tên"}


def test_gaps_lists_what_a_saved_mapping_no_longer_covers():
    saved = {"email_column": "Email", "variables": {
        "ho_ten": {"source": "column", "value": "Họ và tên"},
        "ten_khoa": {"source": "course", "value": "course_cf_cu"},
    }}
    assert mapping.gaps(saved, ["ho_ten"], COLUMNS, COURSE_FIELDS) == []
    assert mapping.gaps(saved, ["ho_ten", "ten_khoa", "lop"], ["Họ và tên"], COURSE_FIELDS) == [
        "Chưa chọn cột email người nhận", "“Tên khoá học” chưa chọn lấy từ đâu", "“Lớp” chưa chọn lấy từ đâu",
    ]


def test_values_for_takes_each_variable_from_its_source():
    saved = {"email_column": "Email", "variables": {
        "ho_ten": {"source": "column", "value": "Họ và tên"},
        "ten_khoa": {"source": "course", "value": "course_fullname"},
        "hotline": {"source": "fixed", "value": "0912 345 678"},
    }}
    course = {"course_fullname": "AI cơ bản", "course_startdate": "01/02/2027"}
    assert mapping.values_for(saved, course, {"ho_ten": "An"}) == {
        "ho_ten": "An", "ten_khoa": "AI cơ bản", "hotline": "0912 345 678",
    }


def test_label_gives_plain_names_for_variables_and_course_fields():
    assert mapping.label("ho_ten") == "Họ tên"
    assert mapping.label("course_startdate") == "Ngày khai giảng"
    assert mapping.label("course_cf_hoc_phi") == "Trường riêng trên Moodle: hoc phi"
    assert mapping.label("ma_lop_hoc") == "Ma lop hoc"  # tên lạ: vẫn đọc được
