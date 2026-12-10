# MailTools

Công cụ gửi mail giới thiệu khoá học của Trung tâm Đào tạo chuyên sâu AI. Tài liệu: [SPEC.md](SPEC.md), [GLOSSARY.md](GLOSSARY.md), [docs/SETUP.md](docs/SETUP.md) (cách lấy thông tin cấu hình), [docs/adr/](docs/adr/).

## Chạy ở máy dev

```bash
cp .env.example .env      # rồi điền theo docs/SETUP.md
docker compose up --build # migration tự chạy, app ở http://localhost:8000
```

## Test

```bash
docker compose run --rm app pytest
```

Test chạy trên database riêng `mailtools_test` (tạo tự động lần đầu Postgres khởi động), không đụng dữ liệu dev.
Nếu volume `pgdata` đã có từ trước khi thêm `docker/initdb.sql`, chạy `docker compose down -v` một lần để tạo lại.
