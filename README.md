# MailTools

Công cụ gửi mail giới thiệu khoá học của Trung tâm Đào tạo chuyên sâu AI. Tài liệu: [SPEC.md](SPEC.md), [GLOSSARY.md](GLOSSARY.md), [docs/SETUP.md](docs/SETUP.md) (cách lấy thông tin cấu hình), [docs/adr/](docs/adr/).

## Chạy ở máy dev

```bash
cp .env.example .env      # rồi điền theo docs/SETUP.md
docker compose up --build # migration tự chạy, app ở http://localhost:8000
```

## Chạy ở server (prod)

```bash
./deploy.sh          # lần đầu hỏi thông tin + tạo .env; sau đó: git pull && ./deploy.sh
./deploy.sh --prod   # khi checklist SPEC mục 10 đã đạt: bật gửi thật
```

Cụm prod: app + Postgres + Caddy HTTPS + backup hằng ngày. Kiểm tra checklist: `docker compose -f docker-compose.prod.yml exec app python -m app.preflight`.

Cấu hình, chuyển dev → prod, sao lưu/khôi phục, cập nhật: [docs/DEPLOY.md](docs/DEPLOY.md).

## Bounce / báo spam tự vào danh sách chặn

Cần SES Configuration set `mailtools` gửi sự kiện Bounce, Complaint tới một SNS topic, và subscription HTTPS trỏ về `{APP_BASE_URL}/webhooks/ses` (app tự xác nhận). Các bước: [docs/SETUP.md](docs/SETUP.md) mục 4.

## Test

```bash
docker compose run --rm app pytest
```

Test chạy trên database riêng `mailtools_test` (tạo tự động lần đầu Postgres khởi động), không đụng dữ liệu dev.
Nếu volume `pgdata` đã có từ trước khi thêm `docker/initdb.sql`, chạy `docker compose down -v` một lần để tạo lại.

## Thiết lập phía Moodle (admin Moodle làm một lần)

Tool đọc khoá học qua REST web service có sẵn của Moodle, bằng một token **chỉ đọc** (xem [ADR 0001](docs/adr/0001-moodle-web-service.md)).

1. *Site administration → General → Advanced features*: bật **Enable web services**.
2. *Server → Web services → Manage protocols*: bật **REST protocol**.
3. Tạo user `mailtools-bot` và role hệ thống chỉ có `webservice/rest:use`, `moodle/course:view`, `moodle/category:viewcourselist`; gán role cho user.
4. *Server → Web services → External services*: tạo service `mailtools` (Enabled, Authorised users only, **Can download files**), thêm đúng 2 hàm `core_course_get_courses_by_field`, `core_course_get_categories`; thêm `mailtools-bot` vào Authorised users.
5. *Server → Web services → Manage tokens*: tạo token cho `mailtools-bot` + service `mailtools` (nên giới hạn IP server chạy tool).
6. Mỗi custom field của khoá học muốn dùng trong mail (học phí, hạn đăng ký...): đặt *Visible to* = **Everyone**. Field chỉ cho giáo viên xem sẽ không có trong dữ liệu tool nhận được.
7. Điền `MOODLE_URL` (không có `/` cuối) và `MOODLE_TOKEN` vào `.env`, khởi động lại app.

Chi tiết và cách thử token bằng `curl`: [docs/SETUP.md](docs/SETUP.md) mục 2. Chưa điền thì app vẫn chạy, riêng chức năng chọn khoá học báo "Chưa cấu hình Moodle".
