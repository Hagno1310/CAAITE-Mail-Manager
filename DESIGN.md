# DESIGN.md — MailTools

Công cụ nội bộ, nhiều form và bảng: giao diện **yên tĩnh, gọn, nhìn là biết làm gì**. Thương hiệu lấy từ trang khoá học của Trung tâm (courses.ptitai.org). Khung lấy theo **IBM Carbon** (awesome-design-md: form, bảng, màu trạng thái, lưới 4px, viền mảnh), nhưng giữ xanh PTIT và bo góc mềm kiểu Loom; thêm icon, hình minh hoạ và chuyển động (chốt với chủ dự án 12/12/2026).

Ít chữ: mỗi màn một câu giải thích ngắn là đủ; ý phụ đưa vào icon, nhãn, tooltip (`title`), hoặc trang Hướng dẫn.

Mọi giá trị dưới đây là token trong `app/static/site.css` (`:root`). Component là macro Jinja trong `app/templates/components.html` (`{% import "components.html" as ui %}`): `ui.alert`, `ui.action`, `ui.badge`, `ui.field`, `ui.back`, `ui.icon`, `ui.empty`, `ui.kpi`, `ui.progress`, `ui.step_segments`, `ui.STEPS`. Trang mới **chỉ dùng macro, token và class có sẵn** — không viết `style=""` hay màu riêng; cần cái mới thì thêm vào `site.css` / `components.html` và ghi vào đây.

## 1. Nguyên tắc

1. **Một màu nhấn**: xanh PTIT `--primary`. Gradient tím–ngọc chỉ có trong logo.
2. **Viền mảnh, không đổ bóng**: phân lớp bằng nền (`--canvas` / `--surface`) và viền 1px `--line`. Bóng chỉ cho thứ nổi (thông báo nổi `--shadow-pop`) và thẻ bấm được khi hover.
3. **Bo góc mềm, hai cỡ**: nút, ô nhập `--radius` (10px); thẻ, bảng, ô số liệu `--radius-lg` (14px); nhãn trạng thái, thẻ nhỏ tròn hẳn.
4. **Lưới 4px**: mọi khoảng cách lấy từ thang ở mục 4.
5. **Căn trái**: không căn giữa đoạn văn, tiêu đề, bảng.
6. **Màu có nghĩa**: đỏ = lỗi/chặn, vàng = cảnh báo, xanh lá = thành công. Không dùng màu để trang trí.

## 2. Màu

| Token | Hex | Dùng cho |
|---|---|---|
| `--primary` | `#0f47ad` | Nút chính, link, bước đang làm, focus |
| `--primary-hover` | `#0d3c93` | Hover nút chính |
| `--primary-soft` | `#e8eefa` | Nền nhãn/ô được chọn |
| `--ink` | `#1d2125` | Chữ chính, tiêu đề |
| `--ink-2` | `#495057` | Chữ phụ |
| `--muted` | `#6a737b` | Ghi chú, metadata |
| `--line` | `#dee2e6` | Viền 1px, kẻ bảng |
| `--canvas` | `#f8f9fa` | Nền trang |
| `--surface` | `#ffffff` | Thẻ, ô nhập, bảng |
| `--danger` | `#ca3120` | Lỗi, chặn gửi, nút huỷ |
| `--danger-soft` | `#fbeceb` | Nền thông báo lỗi |
| `--warning` | `#8a5a00` | Chữ cảnh báo (trên nền vàng nhạt) |
| `--warning-soft` | `#fdf3dc` | Nền cảnh báo |
| `--success` | `#2e7d32` | Chữ thành công |
| `--success-soft` | `#eaf4ea` | Nền thành công |

Nguồn: `--primary`, `--ink`, `--muted`, `--line`, `--canvas`, `--danger` là màu của theme Moove trên courses.ptitai.org. Tương phản chữ `--primary` / `--ink` trên `--surface` đều trên 7:1.

Banner DEV giữ nền `--danger`, chữ trắng, luôn ở trên cùng.

## 3. Chữ

- **Be Vietnam Pro** (400, 500, 600, 700): một họ font cho toàn bộ giao diện, kể cả tiêu đề. Font thiết kế cho tiếng Việt, dấu (ử, ớ, ị…) cùng nét với chữ. Không dùng font không có subset `vietnamese`: dấu sẽ lấy từ font khác và trông lệch (lý do bỏ Urbanist, 2026-12-12).
- `ui-monospace` cho biến `{{ten_bien}}`, mã, email trong bảng dài.

| Vai trò | Cỡ / dòng | Đậm |
|---|---|---|
| `h1` | 26px / 1.3, letter-spacing −0.02em | 700 |
| `h2` (tên bước) | 19px / 1.4, letter-spacing −0.01em | 600 |
| `h3` | 15px / 1.5 | 600 |
| Nội dung | 15px / 1.6 | 400 |
| Bảng, nhãn, nút, thanh bước | 14px / 1.45 | 400 / 500 |
| Đoạn giải thích (`p.muted`) | 14px / 1.6, rộng tối đa 72ch, màu `--muted` | 400 |
| Ghi chú ngắn (`span.muted`) | 13px | 400, màu `--muted` |

Nút và nhãn trạng thái không xuống dòng. `site.css` được gắn `?v=` theo thời điểm sửa file, nên trình duyệt tải lại CSS sau khi cập nhật.

Không đậm quá 700. Không viết hoa toàn bộ, trừ nhãn trạng thái 12px.

## 4. Khoảng cách, bố cục

Thang (`--s-*`): 4 · 8 · 12 · 16 · 24 · 32 · 48.

- Nội dung rộng tối đa 72rem, lề trang 24px (16px khi < 640px).
- Giữa các bước wizard: 32px. Trong thẻ: padding 16px (20px trên màn rộng). Giữa ô trong form: 12px.
- Header cao 60px như courses.ptitai.org: logo 32px + "MailTools", menu bên phải. Dưới 640px: hàng 1 logo + Đăng xuất, hàng 2 menu cuộn ngang; email người dùng ẩn.
- Bảng dưới 640px giữ độ rộng tự nhiên (ô tối đa 20rem) và cuộn ngang trong khung, không bóp chữ.

## 5. Thành phần

**Nút** — cao 36px, padding 0 14px, bo `--radius`, chữ 14px/500.
- Chính (`button`, `.btn-primary`): nền `--primary`, chữ trắng; hover `--primary-hover`.
- Phụ (`.btn`): nền `--surface`, viền 1px `--line`, chữ `--ink`.
- Nguy hiểm (`.btn-danger`): chữ `--danger`, viền `--line`; dùng cho Huỷ / Xoá.
- Mỗi khu vực chỉ **một** nút chính.

**Ô nhập / select / textarea** — cao 36px, nền `--surface`, viền 1px `--line`, bo `--radius`, padding 0 10px. Focus: viền `--primary` + vòng `0 0 0 3px --primary-soft`. Nhãn đặt **trên** ô, 14px/500.

**Thẻ** (`.card`) — nền `--surface`, viền 1px `--line`, bo `--radius`, padding 16px, không bóng.

**Bảng** (`table.list`) — nền `--surface`, đầu bảng 13px/600 màu `--ink-2` nền `--canvas`, kẻ ngang 1px `--line`, ô padding 8px 12px, số căn phải.

**Thông báo** — `.error` (lỗi, `role="alert"`): nền `--danger-soft`, viền trái 3px `--danger`. `.warning`: nền `--warning-soft`, viền trái `--warning`. `.notice` (thành công, `role="status"`): nền `--success-soft`, viền trái `--success`. Đều padding 10px 12px, bo `--radius`.

**Nhãn trạng thái** (`.badge`) — 12px/600, padding 2px 8px, bo tròn hẳn. Nháp: `--canvas`/`--ink-2`; Đang chờ/Đang gửi: `--primary-soft`/`--primary`; Xong: `--success-soft`/`--success`; Tạm dừng: `--warning-soft`/`--warning`; Huỷ/Lỗi: `--danger-soft`/`--danger`.

**Bước wizard** — tiêu đề `h2` kèm số bước; bước đã xong có viền trái 3px `--line`, bước đang làm viền trái 3px `--primary`.

**Xem trước mail** — iframe nền trắng, viền 1px `--line`, bo `--radius`, cao 70vh.

## 6. Truy cập

- Mọi ô nhập có `label` (hoặc `aria-label`); lỗi `role="alert"`, thông báo `role="status"`.
- Focus luôn thấy được (vòng `--primary-soft`), không tắt outline mà không thay thế.
- Kiểm tra ở 375px và 1280px; bảng rộng cuộn ngang trong khung, không vỡ trang.
- Mục tiêu bấm tối thiểu 36px.

## 7. Logo

`app/static/logo.png` — logo rút gọn của Trung tâm (từ courses.ptitai.org). Header: cao 32px, `alt="CAAITE"`. Không đổi màu, không kéo giãn, không đặt trên nền màu.

## 8. Icon

`app/static/icons.svg`: bộ icon tự vẽ trên lưới 24px theo phong cách Lucide, nét 1.75 `currentColor`. Dùng `{{ ui.icon("send") }}` (thêm `"icon-lg"` cho 22px). Icon luôn đi kèm chữ, hoặc nút chỉ có icon thì phải có `aria-label`/`title`. Icon của 7 bước nằm trong `ui.STEPS`: Mẫu mail `template`, Khoá học `course`, Người nhận `sheet`, Ghép thông tin `braces`, Kiểm tra `list-check`, Xem trước `eye`, Xác nhận `send`. Thiếu icon thì vẽ thêm vào sprite, không lấy từ CDN.

## 9. Hình minh hoạ

`app/static/illustrations/*.svg`, triết lý "Nét lặng" ở `PHILOSOPHY.md` cùng thư mục: vệt nền `--primary-soft`, một nét 1.75px `#0b2f73`, một điểm nhấn xanh PTIT, tối đa một màu nghĩa. Dùng cho trạng thái trống (`ui.empty`), đăng nhập, trang lỗi, ô kéo-thả file. Không đặt chữ trong hình.

## 10. Thành phần mới

- **Trạng thái trống** `ui.empty(hình, tiêu đề, câu)` + nút qua `{% call %}`: không bao giờ để một dòng chữ trơ.
- **Ô số liệu** `ui.kpi(số, nhãn, icon, tone)`: tone `ok` / `warn` / `bad` / `muted` / `zero`. Dùng ở bước 5 và trang theo dõi.
- **Thông báo nổi**: `ui.alert(..., "notice", flash=True)` hiện ở góc dưới, tự ẩn sau 5 giây. Lỗi và cảnh báo vẫn nằm ngay trong trang, cạnh chỗ cần sửa.
- **Thanh 7 bước**: vòng icon, đường nối tô xanh lá theo tiến độ; dưới 760px đổi thành "Bước n/7 · tên" + thanh đoạn. Các lựa chọn đã xong hiện thành hàng thẻ nhỏ có link Sửa.
- **Quay lại / Tiếp tục** dính đáy màn hình (`.wizard-nav`); nút Tiếp tục là nút chính khi bước đã đủ.
- **Chọn bằng thẻ** (`.pick-card`): radio dạng thẻ có icon và dấu ✓.
- **Ô kéo-thả file** (`.dropzone`): chọn hoặc thả là tải lên luôn; kèm "Tải file mẫu".
- **Trang chủ** là bảng điều khiển: Đang gửi, Đang soạn dở, Gửi gần đây, Lối tắt; lần đầu dùng hiện "Bắt đầu trong 3 bước".

## 11. Chuyển động

Token `--t-fast` 150ms (hover, bấm), `--t-med` 240ms (xuất hiện), easing `--ease`. Nội dung trang hiện ra nhẹ (mờ → rõ, trượt 6px, so le 30ms); nút nhún 1px khi bấm; thẻ bấm được nổi 1px khi hover; thanh tiến độ và vòng tiến độ chạy mượt. Chỉ animate `opacity`/`transform`/màu; ngoại lệ duy nhất là độ dài thanh và vòng tiến độ. `prefers-reduced-motion: reduce` tắt hết.
