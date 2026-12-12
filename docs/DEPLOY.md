# Triển khai prod và vận hành

## Cách nhanh (khuyên dùng)

Trên server có Docker + git, tên miền đã trỏ về IP server, mở cổng 80/443:

```bash
git clone https://github.com/Hagno1310/CAAITE-Mail-Manager.git mailtools && cd mailtools
./deploy.sh            # lần đầu: hỏi thông tin, tự sinh khoá bí mật, chạy cụm prod ở chế độ dev, kiểm tra checklist
```

Cập nhật bản mới: `git pull && ./deploy.sh`. Khi checklist không còn mục ✗ và đã gửi thử OK: `./deploy.sh --prod` (gõ `prod` để xác nhận) — từ đây mail tới người nhận thật.

Kiểm tra checklist SPEC mục 10 bất cứ lúc nào: `docker compose -f docker-compose.prod.yml exec app python -m app.preflight` — in ✓ đạt / ✗ chưa đạt (kèm cách sửa) / • cần xem tay trên AWS hoặc hộp thư.

Phần dưới đây là các bước chi tiết mà `deploy.sh` làm thay, để tra cứu khi cần làm tay.

Một server Linux có Docker, một subdomain (ví dụ `mail.ptitai.org`). Compose prod gồm 4 container: `app`, `db` (Postgres), `caddy` (HTTPS tự động), `backup` (sao lưu hằng ngày).

## 1. Chuẩn bị (làm một lần)

1. DNS: bản ghi `A` của subdomain trỏ về IP server. Mở cổng **80** và **443** (Caddy cần cổng 80 để Let's Encrypt xác minh).
2. Cài Docker + Docker Compose plugin trên server, `git clone` repo.
3. Tạo `.env` từ `.env.example` và điền theo [SETUP.md](SETUP.md). Những biến khác dev:

| Biến | Giá trị prod |
|---|---|
| `APP_ENV` | `dev` trong lần chạy đầu (mục 3), chỉ đổi `prod` ở mục 4 |
| `APP_BASE_URL` | `https://<APP_DOMAIN>` — app từ chối chạy prod nếu không phải `https://` |
| `APP_DOMAIN` | `mail.ptitai.org` (không có `https://`) |
| `SECRET_KEY` | `python -c "import secrets;print(secrets.token_urlsafe(48))"` — app từ chối giá trị mẫu |
| `POSTGRES_PASSWORD` | `python -c "import secrets;print(secrets.token_urlsafe(32))"` |
| `DATABASE_URL` | bỏ qua — compose prod tự ghép từ `POSTGRES_PASSWORD` |
| `MAIL_REPLY_TO` | địa chỉ thật người nhận trả lời được (bắt buộc ở prod) |

4. Google OAuth client: thêm redirect URI `https://<APP_DOMAIN>/auth/callback` ([SETUP.md mục 1](SETUP.md)).
5. SES Configuration set + SNS trỏ về `https://<APP_DOMAIN>/webhooks/ses` ([SETUP.md mục 4](SETUP.md)).

## 2. Chạy

```bash
docker compose -f docker-compose.prod.yml up -d --build
docker compose -f docker-compose.prod.yml ps        # 4 container "Up"
curl https://<APP_DOMAIN>/healthz                   # {"status":"ok","db":"ok"}
```

Migration tự chạy mỗi lần app khởi động. Lần đầu Caddy mất vài chục giây để lấy chứng chỉ; xem `docker compose -f docker-compose.prod.yml logs caddy` nếu HTTPS chưa lên.

## 3. Chạy thử ở chế độ dev trên server

Giữ `APP_ENV=dev`, `DEV_MAIL_REDIRECT=<email nội bộ>`: mọi mail về địa chỉ đó, tối đa `DEV_MAX_PER_CAMPAIGN` mail mỗi đợt. Làm một đợt gửi nhỏ từ đầu đến cuối, rồi đối chiếu **toàn bộ checklist [SPEC.md mục 10](../SPEC.md)**, nhất là:

- SMTP host, domain đã xác minh và Production access **cùng một region**.
- DKIM *Successful*, SPF có `include:amazonses.com`, có DMARC, có Custom MAIL FROM.
- `SEND_RATE_PER_SEC` ≤ *Maximum send rate* của tài khoản SES.
- Gửi thử tới một email `@stu.ptit.edu.vn`: không vào Spam, header `Authentication-Results` có `spf=pass dkim=pass dmarc=pass`.

## 4. Chuyển dev → prod

Chỉ khi mọi mục ở trên đã đạt:

```bash
# sửa .env: APP_ENV=prod
docker compose -f docker-compose.prod.yml up -d    # app khởi động lại với cấu hình mới
```

Từ đây mail tới người nhận thật. Đợt gửi tạo lúc còn dev vẫn là đợt dev: worker prod không bao giờ gửi chúng. Banner đỏ DEV MODE biến mất là dấu hiệu đã ở prod.

## 5. Cập nhật phiên bản mới

```bash
git pull
docker compose -f docker-compose.prod.yml up -d --build
```

Đợt đang gửi tạm ngắt khi app khởi động lại rồi tự gửi tiếp (hàng đợi nằm trong DB, ADR 0002). Vài người đang được gửi đúng lúc app tắt có thể nhận 2 mail, nên cập nhật lúc không có đợt nào đang gửi. Chỉ chạy **một** container `app` (không `--scale`): hai process sẽ gửi trùng.

## 6. Sao lưu và khôi phục

Container `backup` chạy `pg_dump` ngay khi khởi động và sau đó mỗi 24 giờ, ghi vào `./backups/mailtools-YYYY-MM-DD.dump`, giữ `BACKUP_KEEP_DAYS` ngày (mặc định 14). Xem kết quả: `docker compose -f docker-compose.prod.yml logs backup` (dòng `backup ok` hoặc `BACKUP FAILED`).

Thư mục `./backups` nằm trên cùng server: hãy chép định kỳ ra nơi khác (ổ khác, cloud của Trung tâm). Bản sao lưu chứa email người nhận — giữ không quá thời hạn lưu trữ (Nghị định 13/2023, `RECIPIENT_RETENTION_DAYS`).

Khôi phục vào DB trống (ví dụ server mới, sau khi `up -d` lần đầu):

```bash
docker compose -f docker-compose.prod.yml stop app
docker compose -f docker-compose.prod.yml exec -T db dropdb -U mailtools mailtools
docker compose -f docker-compose.prod.yml exec -T db createdb -U mailtools mailtools
docker compose -f docker-compose.prod.yml exec -T db pg_restore -U mailtools -d mailtools --no-owner < backups/mailtools-YYYY-MM-DD.dump
docker compose -f docker-compose.prod.yml start app
```

Ảnh khoá học (volume `appdata`) không nằm trong bản sao lưu: chúng được tải lại từ Moodle khi cần.

## 7. Sự cố thường gặp

| Triệu chứng | Nguyên nhân hay gặp |
|---|---|
| App không lên, log `ConfigError` | Thiếu/sai biến trong `.env`; thông báo nêu đúng biến |
| Đăng nhập Google báo `redirect_uri_mismatch` | Redirect URI trong Google Console khác `APP_BASE_URL/auth/callback` |
| Bấm nút báo lỗi 403 | Mở app bằng địa chỉ khác `APP_BASE_URL` (chống CSRF) |
| HTTPS không lên | DNS chưa trỏ đúng, hoặc cổng 80/443 bị chặn |
| Bounce không vào danh sách chặn | SNS subscription chưa *Confirmed* ([SETUP.md mục 4](SETUP.md)) |
