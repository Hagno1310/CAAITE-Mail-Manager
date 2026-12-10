# MailTools

Công cụ để nhân viên Trung tâm Đào tạo chuyên sâu AI gửi mail giới thiệu khoá học hàng loạt tới sinh viên/giảng viên PTIT.

Tên tiếng Việt dùng khi trao đổi và trên UI; tên trong ngoặc là tên cố định trong code.

## Soạn mail

**Mẫu mail** (`template`):
Nội dung HTML và tiêu đề có chứa biến, dùng lại được cho nhiều đợt gửi.
_Avoid_: mẫu, form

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
