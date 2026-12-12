# MailTools

Công cụ để nhân viên Trung tâm Đào tạo chuyên sâu AI gửi mail giới thiệu khoá học hàng loạt tới sinh viên/giảng viên PTIT.

Tên tiếng Việt dùng khi trao đổi; tên trong ngoặc là tên cố định trong code. Người dùng là nhân viên không rành kỹ thuật, nên **chữ trên giao diện** dùng cột "Trên màn hình" bên dưới (chốt 12/12/2026); tên trong code không đổi.

| Thuật ngữ | Trên màn hình | Code |
|---|---|---|
| Biến | Chỗ trống trong mail, hiện bằng tên dễ hiểu (`{{ho_ten}}` → "Họ tên"; mã hiện mờ bên cạnh) | `variable` |
| Trường khoá học | Thông tin khoá học: Tên khoá học, Ngày khai giảng, Ngày kết thúc, Link khoá học, Ảnh khoá học, Mô tả khoá học, Danh mục khoá học | `course_*` |
| Cột Excel | Cột trong file Excel | — |
| Giá trị cố định | Nhập tay (giống nhau cho mọi người) | `source: fixed` |
| Bảng map | Cách ghép thông tin (bước 4 "Ghép thông tin vào mail") | `mapping` |
| Reply-To | Email nhận phản hồi | `reply_to` |
| Danh sách chặn | Không nhận mail nữa (đã huỷ nhận mail, địa chỉ hỏng hoặc báo spam) | `suppression` |
| Upload / CSV UTF-8 / sheet | Tải lên file Excel / file CSV / trang tính (sheet) | — |
| Kiểm tra lại | Kiểm tra lại danh sách | — |
| Quản trị viên | Quản trị viên — email trong `ALLOWED_EMAILS`, cấp quyền cho người khác | `admin` |
| Người dùng | Người dùng — được quản trị viên cấp quyền ở trang Tài khoản | `users` |

Tên dễ hiểu sinh ở một chỗ: `app/mapping.py` → `label()` (filter Jinja `label`).

## Soạn mail

**Mẫu mail** (`template`):
Nội dung HTML và tiêu đề có chứa biến, dùng lại được cho nhiều đợt gửi.
_Avoid_: mẫu, form

**Mẫu bố cục chuẩn** (`template.layout`):
Mẫu mail nhân viên tạo bằng cách điền ô (tiêu đề lớn, lời chào, đoạn giới thiệu, nút, đoạn kết, chữ ký); hệ thống dựng HTML email đúng thương hiệu, thẻ khoá học tự lấy từ Moodle. Mẫu không có `layout` là **HTML tự viết**.
_Avoid_: template builder, mẫu kéo thả

**Biến** (`variable`):
Một chỗ trống `{{ten_bien}}` trong mẫu mail, được thay bằng giá trị riêng cho từng người nhận.
_Avoid_: trường, placeholder, field

**Trường** (`field`):
Một đơn vị dữ liệu nguồn: một cột Excel hoặc một thuộc tính của khoá học. Chỉ dùng cho dữ liệu nguồn, không dùng cho chỗ trống trong mẫu mail.
_Avoid_: biến, cột (khi nói chung)

**Bảng map** (`mapping`):
Quy định mỗi biến lấy giá trị từ đâu: trường Excel, trường khoá học, giá trị cố định, hoặc do hệ thống sinh.
_Avoid_: cấu hình trường

**Khoá học** (`course`):
Một khoá học trên Moodle của Trung tâm. Mỗi đợt gửi giới thiệu đúng một khoá học.
_Avoid_: lớp, chương trình

## Gửi mail

**Đợt gửi** (`campaign`):
Một lần gửi một mẫu mail về một khoá học tới một danh sách người nhận.
_Avoid_: chiến dịch, batch, lượt gửi

**Nháp** (`draft`):
Đợt gửi chưa bấm gửi. Nội dung vẫn còn thay đổi theo mẫu mail và dữ liệu đã chọn.

**Khoá học đã chốt** (`course_snapshot`):
Dữ liệu khoá học lưu lại lúc chọn khoá ở bước 2 của đợt gửi; không tự đổi theo Moodle, chỉ đổi khi người dùng bấm lấy lại.
_Avoid_: bản chụp khoá học

**Bản chụp** (`snapshot`):
Nội dung của đợt gửi (tiêu đề, HTML, bảng map, dữ liệu khoá học), được cố định lúc bấm gửi. Mail gửi đi phải giống hệt bản đã xem trước.

**Người nhận** (`recipient`):
Một địa chỉ email trong một đợt gửi, kèm các giá trị của riêng người đó.
_Avoid_: học viên, contact

**Gửi thử** (`test send`):
Gửi mail của một đợt gửi tới vài địa chỉ nội bộ để kiểm tra. Lần gửi thử hết hiệu lực khi nội dung hoặc danh sách người nhận thay đổi.
_Avoid_: gửi test, preview send

**Đã gửi** (`sent`):
SES đã nhận mail. Không có nghĩa là mail đã vào hộp thư người nhận.
_Avoid_: đã nhận, delivered

**Danh sách chặn** (`suppression`):
Các địa chỉ email không bao giờ được gửi tới nữa, vì đã huỷ đăng ký, bị bounce vĩnh viễn, khiếu nại spam, hoặc admin thêm tay.
_Avoid_: blacklist, danh sách loại trừ

**Chế độ dev** (`dev mode`):
Chế độ chạy trong đó mọi mail được chuyển về hộp thư của người phát triển, không tới người nhận thật.
