# Hướng dẫn lấy thông tin cấu hình (`.env`)

Copy `.env.example` thành `.env` rồi điền theo từng mục dưới đây. **Không bao giờ commit `.env`** (repo public).

| Nhóm biến | Cần từ ticket | Ai làm |
|---|---|---|
| `APP_*`, `SECRET_KEY`, `DATABASE_URL`, `DEV_*` | #1 | Đã điền sẵn cho môi trường dev |
| Google OAuth | #2 | Chủ project Google Cloud `caaite-mailtools` |
| Moodle | #5 | Admin Moodle |
| SES SMTP, Reply-To | #12 | Người quản lý tài khoản AWS |
| SES Configuration set + SNS | #19 | Người quản lý tài khoản AWS |

---

## 1. Google OAuth — `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET`, `ALLOWED_EMAILS`

1. Vào <https://console.cloud.google.com/>, tạo project mới, ví dụ `caaite-mailtools`.
2. *APIs & Services → OAuth consent screen*:
   - User type: **Internal** nếu nhân viên dùng Google Workspace của Trung tâm. Khi đó chỉ tài khoản trong tổ chức đăng nhập được.
   - Nếu Trung tâm không có Workspace thì chọn **External**, rồi thêm email từng nhân viên vào *Test users*.
   - Scopes: `openid`, `email`, `profile`.
3. *APIs & Services → Credentials → Create credentials → OAuth client ID*:
   - Application type: **Web application**.
   - Authorized redirect URIs:
     - `http://localhost:8000/auth/callback` (dev)
     - `https://<subdomain-prod>/auth/callback` (prod, thêm sau)
4. Copy **Client ID** và **Client secret** vào `.env`.
5. `ALLOWED_EMAILS` = email các nhân viên được dùng tool, cách nhau bằng dấu phẩy. **Mỗi email cũng phải nằm trong *Audience → Test users*** khi app ở chế độ Testing.

> Đã chốt (2026-12-10): project `caaite-mailtools` thuộc Gmail cá nhân, nên dùng **External + Test users** và kiểm tra quyền bằng `ALLOWED_EMAILS`, không theo domain.

## 2. Moodle — `MOODLE_URL`, `MOODLE_TOKEN`

Admin Moodle thực hiện (chi tiết trong SPEC mục 5):

1. *Site administration → General → Advanced features*: bật **Enable web services**.
2. *Site administration → Server → Web services → Manage protocols*: bật **REST protocol**.
3. *Site administration → Users → Add a new user*: tạo user `mailtools-bot`.
4. *Site administration → Users → Permissions → Define roles*: tạo role **MailTools reader** (context: System), cho phép:
   - `webservice/rest:use`
   - `moodle/course:view`
   - `moodle/course:viewhiddencourses` (không bắt buộc; tool chỉ dùng khoá visible)
   - `moodle/category:viewcourselist`

   Rồi *Assign system roles* cho `mailtools-bot`.
5. *Server → Web services → External services → Add*:
   - Tên `mailtools`, tick **Enabled**, **Authorised users only** và **Can download files** (để tool tải ảnh khoá học; thiếu thì báo `accessexception` khi tải ảnh).
   - *Functions → Add functions*: thêm đúng **2 hàm** `core_course_get_courses_by_field` và `core_course_get_categories`.
   - *Authorised users*: thêm `mailtools-bot` (thiếu bước này Moodle báo "The user is not allowed for this service" khi tạo token).
6. *Server → Web services → Manage tokens → Create token*: user `mailtools-bot`, service `mailtools`. Có thể giới hạn IP về IP server chạy tool.
7. `MOODLE_URL` = địa chỉ gốc Moodle, không có `/` ở cuối, ví dụ `https://lms.ptitai.org`.

Kiểm tra token (thay giá trị thật vào):

```bash
curl "$MOODLE_URL/webservice/rest/server.php?wstoken=$MOODLE_TOKEN&wsfunction=core_course_get_courses_by_field&moodlewsrestformat=json"
```

Kết quả đúng là JSON có `"courses": [...]`. Nếu ra `invalidtoken` hoặc `accessexception` thì xem lại bước 4–6.

## 3. Amazon SES SMTP — `SMTP_HOST`, `SMTP_USER`, `SMTP_PASS`, `MAIL_FROM`, `MAIL_REPLY_TO`

> ⚠️ **Cần kiểm tra lại:** `SMTP_HOST` hiện tại có dạng `*.mail-manager-smtp.amazonaws.com`. Đây là **ingress endpoint của SES Mail Manager**, không phải endpoint gửi mail thông thường của SES (`email-smtp.<region>.amazonaws.com`). Gửi qua Mail Manager chỉ chạy được khi rule set có action *Send to internet*. Ngoài ra, header `X-SES-CONFIGURATION-SET` và các sự kiện bounce/complaint (ticket #19) hoạt động theo cách khác. SPEC đang thiết kế theo **endpoint gửi thông thường**.

Lấy thông tin cho endpoint gửi thông thường:

1. AWS Console → **Amazon SES**, chọn đúng **region** đã có *Production access* (*Account dashboard* hiện "Production").
2. *Identities*: domain `ptitai.org` phải ở trạng thái **Verified**, DKIM **Successful**.
3. *SMTP settings*:
   - Ghi lại **SMTP endpoint** (`email-smtp.<region>.amazonaws.com`) → `SMTP_HOST`. Port `587`.
   - Bấm **Create SMTP credentials**, tạo IAM user `ses-smtp-mailtools`.
   - Copy **SMTP user name** (khoảng 20 ký tự, bắt đầu `AKIA`) → `SMTP_USER`.
   - Copy **SMTP password** (khoảng 44 ký tự) → `SMTP_PASS`.
   - Thông tin SMTP chỉ dùng được ở region đã tạo nó.
4. `MAIL_FROM`: địa chỉ thuộc domain đã xác minh, ví dụ `Trung tâm Đào tạo chuyên sâu AI <noreply@ptitai.org>`.
5. `MAIL_REPLY_TO`: hộp thư tư vấn **có người đọc**, ví dụ `tuvan@ptitai.org`.

## 4. SES Configuration set + SNS (ticket #19, cần URL public)

1. SES → *Configuration sets → Create*: tên `mailtools` (trùng `SES_CONFIGURATION_SET`).
2. Trong configuration set → *Event destinations → Add*: chọn sự kiện **Bounce**, **Complaint**; destination **Amazon SNS**, tạo topic `mailtools-ses-events`.
3. SNS → topic `mailtools-ses-events` → *Create subscription*: protocol **HTTPS**, endpoint `https://<subdomain-prod>/webhooks/ses`. Tool tự xác nhận subscription.
4. Kiểm tra: log app có dòng `Đã xác nhận đăng ký SNS`, và trên SNS subscription chuyển sang *Confirmed*.
5. Thử bounce: gửi thử tới `bounce@simulator.amazonses.com` (chỉ ở prod, vì dev chuyển hết mail về `DEV_MAIL_REDIRECT`) → địa chỉ này xuất hiện ở trang **Không nhận mail** với lý do "Địa chỉ hỏng". Thử báo spam: `complaint@simulator.amazonses.com`.

Cách app xử lý (`app/ses_webhook.py`): mọi request phải có chữ ký SNS hợp lệ, chứng chỉ tải từ `https://sns.<region>.amazonaws.com/…`, sai thì trả 403. Bounce **Permanent** → lý do `bounce`; **Complaint** → `complaint`; bounce **Transient** (hộp thư đầy, lỗi tạm) bỏ qua. Mail có header `X-MailTools-Campaign` thì người nhận tương ứng chuyển `sent` → `bounced` / `complained` trên trang theo dõi đợt gửi.

## 5. DNS cho `ptitai.org` (trước khi bật prod)

| Bản ghi | Giá trị |
|---|---|
| DKIM | 3 bản ghi CNAME do SES cung cấp (*Identities → ptitai.org → DKIM*) |
| SPF | TXT `v=spf1 include:amazonses.com ~all` (gộp với SPF đang có nếu có, mỗi domain chỉ được 1 SPF) |
| Custom MAIL FROM (khuyến nghị) | Subdomain `bounce.ptitai.org`: MX + TXT theo hướng dẫn của SES |
| DMARC | TXT `_dmarc.ptitai.org` = `v=DMARC1; p=none; rua=mailto:<hộp-thư-báo-cáo>` |
| Subdomain tool | A record `mail.ptitai.org` (hoặc tên khác) → IP server |
