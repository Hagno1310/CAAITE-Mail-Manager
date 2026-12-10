# Lấy dữ liệu khoá học qua REST web service của Moodle, không đọc thẳng DB

Ban đầu dự định đọc thẳng DB Moodle vì "không có API". Thực ra Moodle core có sẵn REST web service, bật được mà không cần viết plugin. Chọn web service (token chỉ gọi được `core_course_get_courses_by_field` và `core_course_get_categories`) vì không phải mở cổng DB cho server của tool, schema DB Moodle có thể đổi khi nâng cấp, còn API thì ổn định. Đổi lại, ảnh khoá học trả về qua URL cần token, nên tool phải tự tải về và tự host ảnh để token không lộ trong mail.
