# SPEC — MailTools: Công cụ gửi mail hàng loạt về khoá học

> Trung tâm Đào tạo chuyên sâu AI → sinh viên/giảng viên Học viện Công nghệ Bưu chính Viễn thông (PTIT).
> Phiên bản spec: 1.1 — 2026-12-10 · Thuật ngữ: xem `GLOSSARY.md`

## 1. Mục tiêu & phạm vi

Giúp nhân viên Trung tâm gửi mail giới thiệu khoá học tới ~2000 người nhận trong một đợt, thay vì gửi thủ công:

1. Import template HTML của Trung tâm, các vị trí cần thay bằng biến `{{ten_bien}}`.
2. Chọn 1 khoá học từ Moodle (LMS của Trung tâm), dữ liệu khoá học đổ vào biến.
3. Upload danh sách người nhận (Excel/CSV), map cột vào biến.
4. Xem trước, gửi thử, xác nhận, rồi gửi qua Amazon SES (gửi ngay hoặc hẹn giờ), theo dõi kết quả.

### Ngoài phạm vi v1 (làm sau khi có nhu cầu thật)

| Tính năng | Khi nào thêm |
|---|---|
| Đọc trực tiếp Google Sheets | Khi việc upload Excel trở nên phiền |
| Nhiều khoá học trong 1 mail (`{% for %}`) | Khi cần gửi bản tin tổng hợp |
| Thống kê mở mail/click | Khi cần đo hiệu quả (số mở mail không chính xác vì Gmail chặn pixel) |
| Trình soạn kéo-thả | Khi người không biết HTML phải tự tạo template |
| Phân quyền nhiều vai trò, người thứ hai duyệt | Khi có nhiều người dùng |
| File đính kèm | Không dự kiến; dùng link thay thế |
| Thông tin giảng viên từ Moodle | Khi template cần đến |
| Cú pháp định dạng tuỳ chỉnh (`|date:"..."`) | Khi định dạng mặc định không đủ |

## 2. Stack & triển khai

- **Backend/UI**: FastAPI + Jinja2 (render cả trang quản trị và mail). Trang quản trị là HTML render phía server, thêm JS tối thiểu cho preview/editor (ví dụ CodeMirror qua CDN).
- **DB**: PostgreSQL, truy cập bằng SQLAlchemy 2 Core (không dùng ORM), migration bằng Alembic.
- **Test**: pytest, chạy trên Postgres trong Docker. Test Moodle dùng fixture JSON lưu từ response thật, không gọi Moodle (`moodle_real_*.json` lưu từ courses.ptitai.org, đã bỏ `contacts`; `moodle_courses.json` là các trường hợp biên dựng tay).
- **Gửi mail**: SMTP của Amazon SES (thư viện `smtplib`/`aiosmtplib`).
- **Worker gửi**: background task chạy trong cùng process FastAPI (khởi động ở `lifespan`), hàng đợi lưu ngay trong DB. Không dùng Redis/Celery. Chạy **1 process uvicorn** để chỉ có một worker.
- **Thư viện phụ**: `openpyxl` (Excel), `httpx` (Moodle, tải ảnh), `authlib` + `itsdangerous` (Google OAuth, session cookie), `python-multipart` (form, upload file), `nh3` (làm sạch HTML), `email-validator`.
- **Triển khai**: Docker Compose (`app` + `postgres` + `caddy`), chạy trên server của Trung tâm, subdomain có HTTPS (ví dụ `mail.<domain-trung-tâm>`), Caddy tự lấy chứng chỉ Let's Encrypt.

### Truy cập

| Đường dẫn | Ai truy cập |
|---|---|
| `/unsubscribe/*` | Public (người nhận mail) |
| `/webhooks/ses` | Public (AWS SNS), có xác thực chữ ký SNS |
| `/public/course-images/*` | Public (ảnh khoá học hiển thị trong mail) |
| `/healthz`, `/login`, `/login/google`, `/auth/callback` | Public (healthcheck Docker, luồng đăng nhập) |
| `/accounts` | Chỉ quản trị viên (email trong `ALLOWED_EMAILS`) |
| Mọi đường dẫn khác | Phải đăng nhập Google bằng email của quản trị viên hoặc người được cấp quyền ở trang Tài khoản |

Phiên đăng nhập hết hạn cứng sau 12 giờ kể từ lúc đăng nhập (không gia hạn khi dùng), và mất hiệu lực ngay khi quản trị viên thu hồi quyền ở trang Tài khoản (kiểm tra ở mọi request), hoặc khi email bị bỏ khỏi `ALLOWED_EMAILS` (sau khi khởi động lại app). Mọi request POST từ trình duyệt phải có `Origin` trùng `APP_BASE_URL` (chống CSRF từ subdomain khác); vì vậy dev phải mở đúng `http://localhost:8000`. Hai vai trò: **quản trị viên** (`ALLOWED_EMAILS` trong `.env`; không thêm/bớt được qua giao diện, nên không tự khoá mình ra ngoài) cấp và thu hồi quyền cho **người dùng** (bảng `users`); người dùng làm được mọi việc trừ trang Tài khoản. Mọi hành động ghi lại `created_by`/`sent_by` (email người đăng nhập).

## 3. Cấu hình (biến môi trường)

```env
APP_ENV=dev                         # dev | prod
APP_BASE_URL=https://mail.<domain>  # dùng để sinh link unsubscribe, ảnh
SECRET_KEY=...                      # session + ký token unsubscribe (HMAC)

DATABASE_URL=postgresql+psycopg://...   # driver psycopg 3

# Google OAuth
GOOGLE_CLIENT_ID=...
GOOGLE_CLIENT_SECRET=...
ALLOWED_EMAILS=a@gmail.com,b@ptitai.org   # quản trị viên; người dùng khác cấp ở trang Tài khoản

# SES SMTP (đã có sẵn)
SMTP_HOST=email-smtp.<region>.amazonaws.com
SMTP_PORT=587
SMTP_USER=...
SMTP_PASS=...
MAIL_FROM="Trung tâm Đào tạo chuyên sâu AI <noreply@<domain>>"
MAIL_REPLY_TO=tuvan@<domain>        # mặc định, ghi đè được theo từng đợt
SES_CONFIGURATION_SET=mailtools     # để SES đẩy sự kiện bounce/complaint
SEND_RATE_PER_SEC=10

# Moodle (không bắt buộc: thiếu thì chức năng chọn khoá học báo 503, app vẫn chạy)
MOODLE_URL=https://lms.<domain>
MOODLE_TOKEN=...

# Chế độ dev
DEV_MAIL_REDIRECT=<mail-test-của-người-phát-triển>
DEV_MAX_PER_CAMPAIGN=5

# Lưu trữ
RECIPIENT_RETENTION_DAYS=180
DATA_DIR=data                       # ảnh khoá học (volume Docker appdata)
```

## 4. Luồng người dùng

### 4.1 Quản lý template

1. **Tạo template**: nhập tên, tiêu đề mail, upload file `.html` hoặc dán HTML.
2. Màn hình sửa có 2 cột: bên trái là khung sửa code HTML, bên phải là preview (iframe `srcdoc`, render với dữ liệu mẫu).
3. Tool tự phát hiện mọi biến `{{ten_bien}}` trong **tiêu đề và HTML** (duyệt cây cú pháp Jinja; từ chối dấu chấm, filter, `{% %}`, `{# #}`) và liệt kê ra.
4. **Kiểm tra khi lưu**:
   - Template không có `{{unsubscribe_url}}` → **không cho lưu**.
   - Có `<img src>` hoặc `url()` dùng đường dẫn tương đối/`file://`/`data:` lớn → cảnh báo (vẫn cho lưu).
   - Có lỗi cú pháp Jinja → không cho lưu, chỉ rõ dòng lỗi.
5. Biến chỉ được đặt tên phẳng (`[a-z0-9_]+`), không dùng `{{course.name}}`. Nguồn dữ liệu của biến quyết định ở bước map.
6. **Sửa mẫu mail đang được dùng**: được phép. Đợt gửi nháp nhận nội dung mới, và lần gửi thử của nó hết hiệu lực. Đợt gửi đã bấm gửi dùng bản chụp nên không bị ảnh hưởng. Hai người cùng sửa thì bản lưu sau ghi đè bản trước (chưa khoá).
7. **Không xoá thật, chỉ lưu trữ** (`archived_at`): mẫu đã lưu trữ bị ẩn khỏi danh sách chọn ở bước 1. Đợt gửi nháp đang dùng nó vẫn chạy tiếp được. Khôi phục được.

### 4.2 Tạo đợt gửi (campaign) — wizard 7 bước

Nguyên tắc: **mail gửi đi phải giống hệt mail đã xem trước.**

Đợt gửi được tạo ở trạng thái `draft` ngay từ bước 1 và **lưu lại ở mọi bước**. Đóng tab rồi quay lại thì tiếp tục từ bước đang dở. Trang danh sách đợt gửi có tab "Nháp", xoá được đợt gửi nháp (xoá thật).

**Bước 1 — Chọn template.**

**Bước 2 — Chọn khoá học** (mục 5): dropdown có ô tìm kiếm, lọc theo danh mục. Dữ liệu khoá học được **chốt lúc chọn** (lưu vào `course_snapshot`), không tự cập nhật theo Moodle. Có nút "Lấy lại dữ liệu từ Moodle" để chủ động cập nhật.

**Bước 3 — Upload người nhận**
- Nhận `.xlsx` hoặc `.csv` (UTF-8), tối đa 10.000 dòng.
- Upload lại thì **thay toàn bộ** danh sách người nhận cũ của đợt gửi nháp.
- File `.xlsx` có nhiều sheet thì cho chọn sheet. Dòng 1 là tên cột.
- File chỉ được xử lý trong bộ nhớ, **không lưu file gốc**.

**Bước 4 — Map biến**

Mỗi biến hiện trên một dòng, có dropdown chọn nguồn:

| Nguồn | Ví dụ |
|---|---|
| Cột Excel | `ho_ten` ← cột "Họ và tên" |
| Trường khoá học | `ngay_khai_giang` ← `course_startdate` |
| Giá trị cố định | `hotline` ← "0912 xxx xxx" |
| Hệ thống (tự động, không chọn được) | `unsubscribe_url` |

- **Bắt buộc chọn cột email** người nhận (tách riêng khỏi danh sách biến).
- **Tự map sẵn** khi tên biến trùng (sau khi chuẩn hoá: bỏ dấu, chữ thường, khoảng trắng → `_`) với tên cột Excel hoặc tên trường khoá học.
- Cấu hình map được **lưu theo template** (`templates.last_mapping`) để lần sau dùng lại. Cột Excel được nhớ theo tên cột.

**Bước 5 — Kiểm tra dữ liệu**, hiện tóm tắt kiểu: `1987 hợp lệ · 8 trùng · 3 sai định dạng · 2 trong danh sách chặn · 5 ngoài domain PTIT · 4 thiếu dữ liệu`.

| Kiểm tra | Xử lý |
|---|---|
| Email sai định dạng | Loại, liệt kê dòng |
| Email trùng (không phân biệt hoa/thường) | Giữ dòng đầu, loại các dòng sau |
| Email có trong `suppressions` | Loại, liệt kê |
| Domain khác `@stu.ptit.edu.vn` / `@ptit.edu.vn` | **Chỉ cảnh báo**, vẫn gửi |
| Ô trống ở cột đã map vào biến | **Chặn gửi.** Liệt kê `dòng Excel số X — thiếu cột "Y"` để người dùng bổ sung trong Excel rồi upload lại. Tải được file CSV danh sách lỗi |

| Email đã nhận mail về **cùng khoá học** trong đợt gửi trước (đã ở trạng thái `sent`) | **Chỉ cảnh báo**, ví dụ "1500 người đã nhận mail về khoá này trong đợt #12". Có checkbox "Bỏ qua những người này", mặc định không tick |

Còn dòng thiếu dữ liệu thì không qua được bước 6 — trừ khi người dùng chủ động bấm "Bỏ qua N dòng thiếu dữ liệu và gửi cho M người còn lại" (có hộp xác nhận; lưu ở `campaigns.skip_missing`, bấm "Hoàn tác" để chặn lại). Các dòng bị bỏ qua không vào người nhận, không có trong gửi thử/gửi thật; vẫn có trong CSV lỗi để gửi bù. Tải file mới hoặc lưu lại bảng map thì lựa chọn này trở về mặc định (chặn). (#27, chốt 12/12/2026.)

Mỗi màn chỉ hiện một bước (`/campaigns/{id}?step=N`), có thanh bước, tóm tắt các bước đã xong kèm link sửa, nút "Quay lại" / "Tiếp tục". Không nhảy quá bước xa nhất đã tới. (Chốt 12/12/2026, #23.)

**Bước 6 — Xem trước & gửi thử; Bước 7 — Xác nhận gửi** (bước 7 chỉ mở khi đã gửi thử và nội dung chưa đổi)
1. **Preview**: bấm ‹ › để duyệt mail đã thay dữ liệu thật của từng người nhận (render y hệt lúc gửi).
2. **Gửi thử**: nhập 1–3 email (mặc định là email người đang đăng nhập). Tiêu đề thêm tiền tố `[TEST]`. Phải gửi thử ít nhất 1 lần mới mở được nút gửi thật.
   - Lúc gửi thử, lưu `test_hash` = hash của (tiêu đề, HTML, bảng map, `course_snapshot`, danh sách người nhận). Khi bấm gửi thật, tính lại hash; không khớp thì báo "Nội dung đã thay đổi kể từ lần gửi thử", bắt gửi thử lại.
   - Lần gửi thử không tạo người nhận, không tính vào thống kê. Chỉ lưu `tested_at`, `tested_by`, `test_hash` trên đợt gửi.
3. Chọn **Reply-To** (mặc định `MAIL_REPLY_TO`) và **thời điểm gửi**: gửi ngay hoặc hẹn giờ (giờ Việt Nam, `Asia/Ho_Chi_Minh`).
4. **Xác nhận**: gõ lại đúng số người nhận (ví dụ `1987`) để kích hoạt nút gửi.

### 4.3 Theo dõi đợt gửi

- Danh sách đợt gửi: tên, khoá học, người gửi, thời điểm, trạng thái, tiến độ `đã gửi/tổng`, số bounce, số lỗi.
- **"Đã gửi" = SES đã nhận mail**, không có nghĩa là mail đã vào hộp thư. Mail bị bounce sau đó chuyển từ `sent` sang `bounced`, nên các số "Đã gửi", "Bounce", "Lỗi" không đếm trùng.
- Muốn sửa một đợt đã hẹn giờ thì bấm **Huỷ hẹn**: đợt gửi quay về `draft`, bản chụp bị bỏ, lần gửi thử vẫn còn hiệu lực nếu hash khớp.
- Chi tiết đợt: bảng người nhận với trạng thái và **nguyên văn lỗi SMTP**, lọc theo trạng thái.
- Các nút: **Tạm dừng / Tiếp tục**, **Huỷ** (các mail chưa gửi chuyển sang `cancelled`), **Gửi lại mail lỗi** (chuyển `failed` về `pending`, bỏ qua email đã bị đưa vào suppression).
- Xem lại mail đã gửi trông thế nào (render từ snapshot).

### 4.4 Danh sách chặn (suppression)

Trang xem, tìm kiếm, thêm tay và gỡ email. Mỗi email ghi rõ lý do: `unsubscribe` / `bounce` / `complaint` / `manual`.

## 5. Tích hợp Moodle

Dùng **REST web service có sẵn trong Moodle core**, không cần viết plugin.

### Thiết lập phía Moodle (admin làm một lần)

1. *Site administration → Advanced features*: bật **Enable web services**.
2. *Server → Web services → Manage protocols*: bật **REST**.
3. Tạo **external service** tên `mailtools`, chỉ thêm 2 hàm:
   - `core_course_get_courses_by_field`
   - `core_course_get_categories`
4. Tạo user riêng `mailtools-bot` (auth *Web services authentication*), gán ở cấp **System** role `mailtools_reader` chỉ có `webservice/rest:use`, `moodle/course:view`, `moodle/category:viewcourselist`, rồi tạo token cho service `mailtools`. Thiếu `moodle/course:view` thì Moodle chỉ trả dữ liệu công khai (không có `startdate`/`enddate`/`visible`).

### Gọi API

```
GET {MOODLE_URL}/webservice/rest/server.php
    ?wstoken={MOODLE_TOKEN}
    &wsfunction=core_course_get_courses_by_field
    &moodlewsrestformat=json
```

- Gọi mỗi khi mở bước chọn khoá học, cache 5 phút trong bộ nhớ. Không đồng bộ định kỳ.
- Chỉ hiện các khoá có `visible = 1` và bỏ khoá site (`id = 1`). Sắp xếp: khoá sắp khai giảng (`startdate >= hôm nay`) lên đầu, tăng dần theo ngày; sau đó đến các khoá đã khai giảng.
- Lọc theo danh mục (`core_course_get_categories`), gồm cả danh mục con. Tìm theo tên/shortname không phân biệt dấu, hoa thường.
- Chuỗi Moodle trả về đã qua `format_string` (`&` → `&amp;`): tool đổi về chữ thuần trước khi render để không bị escape hai lần. Custom field `textarea` và `summary` giữ HTML đã làm sạch; link/ảnh trỏ tới `pluginfile.php` (cần token) bị bỏ.

### Trường khoá học dùng được khi map

| Tên trường | Nguồn | Định dạng khi đổ vào mail |
|---|---|---|
| `course_fullname` | `fullname` | text |
| `course_shortname` | `shortname` | text |
| `course_summary` | `summary` | **HTML**, làm sạch bằng `nh3`, đánh dấu safe |
| `course_startdate` | `startdate` (unix) | `dd/mm/yyyy`, giờ VN |
| `course_enddate` | `enddate` (unix) | `dd/mm/yyyy`, giờ VN (rỗng nếu = 0) |
| `course_category` | `categoryname` | text |
| `course_url` | `{MOODLE_URL}/course/view.php?id={id}` | URL |
| `course_image_url` | ảnh bitmap đầu tiên trong `overviewfiles` | URL public do tool tự host (xem dưới) |
| `course_cf_<shortname>` | `customfields[]` (mọi custom field) | text. Field kiểu text có shortname chứa `fee`/`hoc_phi`/`price` và là số → `3.500.000đ`. Tên biến = shortname viết thường, ký tự khác `[a-z0-9_]` thành `_`; trùng tên thì giữ field đầu. Field kiểu date → `dd/mm/yyyy` |

**Ảnh khoá học**: URL ảnh trong `overviewfiles` của Moodle cần token, không được để token lộ trong mail. Khi chọn/làm mới khoá học, tool tải ảnh bitmap đầu tiên (bỏ SVG; chỉ tải từ đúng host `MOODLE_URL`, kèm `?token=`), kiểm tra là PNG/JPEG/GIF/WebP ≤ 5 MB, lưu vào `{DATA_DIR}/course-images/{course_id}-{hash}.{ext}` rồi phục vụ public qua `{APP_BASE_URL}/public/course-images/{course_id}-{hash}.{ext}`. Tên file theo nội dung: ảnh đổi thì file mới, file cũ giữ lại để mail đã gửi không bị đổi ảnh hay 404. Tải ảnh lỗi không chặn việc chọn khoá (`course_image_url` rỗng). Service `mailtools` phải bật **Can download files**.

### Escape dữ liệu

Jinja2 bật `autoescape`: mọi giá trị text (từ Excel, giá trị cố định, trường text của khoá học) đều được escape HTML. Chỉ `course_summary` được đánh dấu safe, sau khi đã làm sạch. Tiêu đề mail render bằng một environment riêng, không escape, và bỏ mọi loại ký tự xuống dòng. Giá trị rỗng/None coi như thiếu. Escape không chặn được URL `javascript:` trong `href="{{...}}"`; chấp nhận vì dữ liệu do nhân viên cung cấp.

## 6. Gửi mail

### Worker

- Vòng lặp `asyncio` chạy trong app, mỗi 2 giây kiểm tra một lần:
  1. Lấy campaign `scheduled` có `scheduled_at <= now()`:
     - Trễ so với giờ hẹn **dưới 2 giờ** (ví dụ app tắt lúc đến giờ hẹn) → chuyển `sending`.
     - Trễ **từ 2 giờ trở lên** → chuyển `paused`, ghi chú "Quá giờ hẹn", để người dùng tự quyết.
     - "Trễ" tính từ mốc muộn nhất trong: giờ hẹn, lúc đợt gửi trước xong, lúc worker còn thấy một đợt đang gửi. Xếp hàng sau đợt khác không tính là trễ. Chỉ áp cho đợt chưa bắt đầu gửi.
  2. **Mỗi lúc chỉ một campaign ở trạng thái `sending`**. Các campaign khác chờ theo thứ tự `scheduled_at`.
  3. Lấy từng lô 50 recipient `pending` của campaign đó (`FOR UPDATE SKIP LOCKED`), render, gửi, cập nhật trạng thái.
  4. Giới hạn tốc độ: tối đa `SEND_RATE_PER_SEC` mail/giây (ngủ giữa các lần gửi).
  5. Trước **mỗi mail**, kiểm tra lại trạng thái campaign (đọc một cột, rẻ). Tạm dừng/huỷ có hiệu lực trong vài giây: mail đang gửi dở thì gửi nốt, mail tiếp theo dừng. Recipient đã khoá trong lô nhưng chưa gửi được trả về `pending` (hoặc `cancelled` nếu huỷ).
- Mở 1 kết nối SMTP dùng lại cho cả lô. Mất kết nối thì kết nối lại.
- App khởi động lại thì campaign đang `sending` tự chạy tiếp từ các recipient còn `pending`. Recipient đang ở trạng thái `sending` lúc app chết được đặt lại thành `pending`. Chấp nhận rủi ro một người nhận 2 mail.

### Gửi lại & phân loại lỗi

| Lỗi | Xử lý |
|---|---|
| SMTP 4xx, timeout, mất kết nối | Tự gửi lại tối đa **3 lần**, chờ 30 giây → 2 phút → 10 phút (`next_attempt_at`). Hết lượt thì `failed` |
| SMTP 5xx | `failed` ngay, lưu nguyên văn lỗi |
| SES throttling (`454 Throttling` / `Maximum sending rate exceeded`) | Tạm dừng worker 60 giây rồi chạy tiếp, không tính là một lần thử |

### Cấu trúc mỗi mail

- `From`: `MAIL_FROM`. `Reply-To`: lấy từ campaign. `To`: email người nhận (1 người/mail, không dùng BCC).
- `Subject`: tiêu đề đã render.
- Body: `multipart/alternative` gồm HTML và bản text tự sinh từ HTML.
- Header:
  - `List-Unsubscribe: <{APP_BASE_URL}/unsubscribe/{token}>, <mailto:{reply_to}?subject=unsubscribe>`
  - `List-Unsubscribe-Post: List-Unsubscribe=One-Click`
  - `X-SES-CONFIGURATION-SET: {SES_CONFIGURATION_SET}`
  - `X-MailTools-Campaign: {campaign_id}` (để đối chiếu khi nhận bounce)

### Chế độ dev (`APP_ENV=dev`)

- **Mọi mail** đều gửi tới `DEV_MAIL_REDIRECT`, kể cả mail gửi thử.
- Tiêu đề thêm tiền tố `[DEV → email-gốc]`.
- Mỗi campaign chỉ gửi `DEV_MAX_PER_CAMPAIGN` mail đầu (mặc định 5). Phần còn lại đánh dấu `skipped` với lý do `dev mode`.
- Giao diện hiện banner đỏ "DEV MODE — mail không tới người nhận thật".
- Chỉ khi `APP_ENV=prod` mới gửi tới người nhận thật. Khi khởi động ở `prod`, log ghi rõ cảnh báo.

## 7. Huỷ đăng ký & bounce

### Huỷ đăng ký (toàn cục)

- `unsubscribe_url = {APP_BASE_URL}/unsubscribe/{token}`. Token là HMAC-SHA256(`SECRET_KEY`, email_lowercase) kèm email ở dạng base64url, không hết hạn.
- `GET /unsubscribe/{token}`: hiện trang xác nhận "Bạn muốn ngừng nhận mail?" + nút xác nhận (mở link không tự huỷ).
- `POST /unsubscribe/{token}`: thêm email vào `suppressions` (reason=`unsubscribe`), hiện trang "Đã huỷ". Endpoint này cũng phục vụ one-click của Gmail (body `List-Unsubscribe=One-Click`).
- Trang huỷ là trang public riêng (không header app, link về https://courses.ptitai.org), 3 bước: Xác nhận → Góp ý → Hoàn tất. Có nút "Tôi vẫn muốn nhận" (`?keep=1`, không đổi gì).
- `POST /unsubscribe/{token}/feedback`: lý do huỷ (không bắt buộc, chọn nhiều + ghi chú ≤500 ký tự) lưu vào `suppressions.detail`, chỉ ghi vào dòng `reason=unsubscribe`.
- `POST /unsubscribe/{token}/resubscribe` ("Bấm nhầm? Nhận lại mail"): chỉ gỡ dòng `reason=unsubscribe` của chính email trong token; bounce/complaint/admin chặn thì giữ nguyên và báo liên hệ Trung tâm.
- Ngoài cách trên, email trong suppressions không bao giờ được gửi lại, trừ khi admin gỡ tay.

### Bounce/complaint qua SES → SNS

- `POST /webhooks/ses`:
  - Xác thực chữ ký SNS (`SigningCertURL` phải thuộc `*.amazonaws.com`).
  - Tự xác nhận `SubscriptionConfirmation` (GET `SubscribeURL`).
  - Với `Notification`:
    - `Bounce` loại `Permanent` → thêm vào suppression (reason=`bounce`).
    - `Complaint` → thêm vào suppression (reason=`complaint`).
    - Bounce loại `Transient` thì bỏ qua.
  - Nếu mail có header `X-MailTools-Campaign`, cập nhật recipient tương ứng thành `bounced`/`complained`.

## 8. Mô hình dữ liệu

```sql
templates (
  id            serial pk,
  name          text not null,
  subject       text not null,          -- có thể chứa {{biến}}
  html          text not null,
  last_mapping  jsonb,                  -- {"email_column":"Email", "variables":{"ho_ten":{"source":"column","value":"Họ và tên"}, ...}}; source: column | course | fixed
  archived_at   timestamptz,            -- lưu trữ thay vì xoá
  created_by    text, created_at timestamptz, updated_at timestamptz
)

campaigns (
  id               serial pk,
  name             text not null,
  template_id      int references templates,
  course_id        int,                 -- id khoá học trên Moodle (dùng cho cảnh báo gửi trùng khoá)
  course_snapshot  jsonb,               -- chốt lúc chọn khoá (bước 2), làm mới bằng tay
  mapping          jsonb,               -- bảng map của nháp
  wizard_step      int default 1,
  -- bản chụp lúc bấm gửi (null khi còn draft): sửa template sau đó không ảnh hưởng
  subject_snapshot text,
  html_snapshot    text,
  mapping_snapshot jsonb,
  tested_at timestamptz, tested_by text, test_hash text,
  reply_to         text,
  status           text not null,       -- draft|scheduled|sending|paused|done|cancelled
  status_note      text,                -- ví dụ "Quá giờ hẹn"
  scheduled_at     timestamptz,
  started_at       timestamptz, finished_at timestamptz,
  total int, sent int, failed int,      -- số liệu tổng, giữ vĩnh viễn
  env              text not null,       -- dev|prod lúc tạo
  created_by       text, created_at timestamptz
)

campaign_recipients (
  id              bigserial pk,
  campaign_id     int references campaigns on delete cascade,
  email           text not null,
  row_number      int,                  -- dòng trong file Excel gốc
  data            jsonb not null,       -- giá trị các biến lấy từ Excel
  status          text not null,        -- pending|sending|sent|failed|skipped|cancelled|bounced|complained
                                        -- sent → bounced/complained khi SES báo về sau
  attempts        int default 0,
  next_attempt_at timestamptz,
  last_error      text,
  sent_at         timestamptz,
  smtp_message_id text,
  unique (campaign_id, email)
)

-- Bước 3: dòng đọc từ file (đã bỏ dòng trống), trước khi biết cột email (bước 4).
-- campaign_recipients chỉ được tạo ở bước 5 sau khi kiểm tra.
-- campaigns thêm: upload_name text, upload_sheet text, upload_columns jsonb
campaign_rows (
  campaign_id int references campaigns on delete cascade,
  row_number  int,                      -- dòng trong file gốc
  data        jsonb not null,           -- {cột: giá trị dạng chữ}
  primary key (campaign_id, row_number)
)

suppressions (
  email      text pk,                   -- lowercase
  reason     text not null,             -- unsubscribe|bounce|complaint|manual
  detail     text,
  created_at timestamptz
)
```

Không cần bảng `users`: thông tin đăng nhập nằm trong session cookie (ký bằng `SECRET_KEY`).

### Lưu trữ

Job hằng ngày (chạy trong worker): xoá `campaign_recipients` **và `campaign_rows`** của các campaign có `finished_at` cũ hơn `RECIPIENT_RETENTION_DAYS`; nháp bỏ dở quá hạn cũng xoá `campaign_rows` (mặc định 180 ngày). Campaign và số liệu tổng giữ lại. `suppressions` giữ vĩnh viễn. File Excel gốc không bao giờ được lưu (tuân thủ Nghị định 13/2023/NĐ-CP).

## 9. Routes chính

| Method & path | Mô tả |
|---|---|
| `GET /login`, `GET /login/google`, `/auth/callback`, `POST /logout` | Google OAuth |
| `GET/POST /templates`, `/templates/{id}` | CRUD template |
| `POST /templates/preview` | Render với dữ liệu mẫu (JSON; dùng được cả khi mẫu chưa lưu) |
| `POST /templates/{id}/archive` · `/restore` | Lưu trữ / khôi phục |
| `GET /moodle/courses?q=&category=` | Danh sách khoá học (JSON) |
| `GET /campaigns/new` · `POST /campaigns` | Bước 1: chọn mẫu mail → tạo nháp |
| `GET /campaigns/{id}` | Mở nháp ở đúng bước đang làm |
| `POST /campaigns/{id}/course` · `/course/refresh` | Bước 2: chốt khoá học / lấy lại dữ liệu từ Moodle |
| `POST /campaigns/{id}/delete` | Xoá nháp (chỉ nháp) |
| `POST /campaigns/{id}/upload` | Bước 3: upload .xlsx/.csv (≤ 10 MB, chặn trước khi đọc form); file nhiều sheet → trang chọn sheet |
| `POST /campaigns/{id}/upload/sheet` | Chọn sheet (file giữ trong RAM tối đa 10 phút) |
| `POST /campaigns/{id}/mapping` | Lưu map + chạy kiểm tra (mục 4.2 bước 5) |
| `GET /campaigns/{id}?i=` | Trang nháp; bước 6 hiện mail của người nhận thứ i (trong iframe sandbox) |
| `POST /campaigns/{id}/test` | Gửi thử |
| `POST /campaigns/{id}/launch` | Xác nhận (body có `confirm_count`) + gửi ngay hoặc hẹn giờ |
| `POST /campaigns/{id}/pause` · `/resume` · `/cancel` · `/retry-failed` | Điều khiển đợt gửi |
| `GET /campaigns`, `/campaigns/{id}` | Theo dõi |
| `GET/POST/DELETE /suppressions` | Quản lý danh sách chặn |
| `GET/POST /unsubscribe/{token}` | Public |
| `POST /webhooks/ses` | Public, SNS |
| `GET /public/course-images/{file}` | Public |

## 10. Checklist trước khi chạy prod

### SES

- [ ] SMTP host, thông tin SMTP và domain đã xác minh nằm **cùng một region**, và region đó đã có **Production access** (thoát sandbox tính riêng cho từng region).
- [ ] Domain gửi đã xác minh, **Easy DKIM** ở trạng thái *Successful*.
- [ ] **Custom MAIL FROM** domain (ví dụ `bounce.<domain>`) để SPF khớp domain gửi.
- [ ] Bản ghi DNS **SPF** có `include:amazonses.com`.
- [ ] Có bản ghi **DMARC** (`_dmarc.<domain>`), tối thiểu `p=none; rua=mailto:...`.
- [ ] Đặt `SEND_RATE_PER_SEC` ≤ *Maximum send rate* của tài khoản. *Sending quota 24h* ≥ số mail mỗi đợt.
- [ ] Tạo Configuration set `mailtools`, event destination SNS gồm `Bounce`, `Complaint`. Subscribe topic HTTPS vào `{APP_BASE_URL}/webhooks/ses`.
- [ ] Gửi thử tới 1 email `@stu.ptit.edu.vn`, kiểm tra không vào Spam và header `Authentication-Results` có `spf=pass dkim=pass dmarc=pass`.

### Hạ tầng

- [ ] Subdomain trỏ về server, HTTPS chạy được.
- [ ] Google OAuth client đã cấu hình redirect URI `{APP_BASE_URL}/auth/callback`.
- [ ] Đã bật web service Moodle, token chỉ có 2 hàm (mục 5), gọi thử được.
- [ ] Backup Postgres hằng ngày (tối thiểu cho bảng `suppressions`).
- [ ] `APP_ENV=prod` chỉ đặt khi tất cả mục trên đã xong.

## 11. Thứ tự làm (milestones)

1. **Khung**: Docker Compose, FastAPI, Postgres, Google login, cấu hình, banner DEV.
2. **Template**: CRUD, phát hiện biến, preview, các kiểm tra khi lưu.
3. **Moodle**: gọi web service, chuẩn hoá trường, chọn khoá học, tự host ảnh.
4. **Người nhận & map**: đọc Excel/CSV, map biến, tự map, kiểm tra dữ liệu.
5. **Gửi**: worker, giới hạn tốc độ, gửi lại, gửi thử, chuyển hướng ở chế độ dev, xác nhận, hẹn giờ, tạm dừng/tiếp tục/huỷ.
6. **Huỷ đăng ký & SES webhook**, trang suppression.
7. **Theo dõi & lưu trữ**: dashboard đợt gửi, gửi lại mail lỗi, job xoá dữ liệu cũ.
8. Chạy hết checklist mục 10 → bật prod.

Mỗi milestone kết thúc bằng một lần chạy thật ở chế độ dev, mail về `DEV_MAIL_REDIRECT`.

### Kiểm thử tối thiểu

- Render: biến thiếu, escape HTML, `course_summary` được làm sạch, định dạng ngày/tiền.
- Kiểm tra người nhận: trùng, sai định dạng, thiếu dữ liệu, suppression, ngoài domain.
- Token unsubscribe: đúng → huỷ đăng ký thành công; bị sửa → trả về 400.
- Chế độ dev: không có mail nào đi tới địa chỉ khác `DEV_MAIL_REDIRECT`.
- Webhook SNS: chữ ký sai bị từ chối; bounce `Permanent` được thêm vào suppression.
