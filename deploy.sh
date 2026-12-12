#!/usr/bin/env sh
# Triển khai / cập nhật MailTools trên server (issue #21). Cần: Docker + Docker Compose plugin, git.
#
#   ./deploy.sh          lần đầu: hỏi thông tin, tạo .env (khoá bí mật tự sinh), chạy cụm prod ở chế độ dev, kiểm tra checklist
#                        các lần sau (sau git pull): build lại, chạy lại, kiểm tra checklist
#   ./deploy.sh --prod   chuyển sang gửi thật (APP_ENV=prod) — chỉ khi checklist không còn mục ✗
#
# .env chứa mật khẩu/token: không bao giờ commit (repo public).
set -eu
cd "$(dirname "$0")"
COMPOSE="docker compose -f docker-compose.prod.yml"
NEW=.env.new

ask() {  # ask BIẾN "Câu hỏi" [mặc định] [secret] — bắt buộc có giá trị, không chứa dấu '
  while :; do
    printf '%s%s: ' "$2" "${3:+ [$3]}" >&2
    if [ "${4:-}" = secret ]; then stty -echo 2>/dev/null || true; fi
    IFS= read -r value || { echo; echo "Dừng giữa chừng — .env chưa được tạo." >&2; rm -f "$NEW"; exit 1; }
    if [ "${4:-}" = secret ]; then stty echo 2>/dev/null || true; echo >&2; fi
    value="${value:-${3:-}}"
    case "$value" in
      "") echo "  → Không được để trống." >&2 ;;
      *"'"*) echo "  → Không dùng dấu nháy đơn (')." >&2 ;;
      *) printf "%s='%s'\n" "$1" "$value" >> "$NEW"; return ;;  # nháy đơn: giữ nguyên dấu cách, < >
    esac
  done
}
secret() { head -c 48 /dev/urandom | base64 | tr -d '/+=\n' | head -c 48; }

wait_healthy() {
  printf 'Chờ app khởi động'
  i=0
  until $COMPOSE exec -T app python -c "import urllib.request; urllib.request.urlopen('http://localhost:8000/healthz')" 2>/dev/null; do
    i=$((i + 1)); [ $i -gt 60 ] && { echo; echo "App chưa lên — xem lỗi: $COMPOSE logs app"; exit 1; }
    printf '.'; sleep 2
  done
  echo " xong."
}

if [ ! -f .env ]; then
  echo "== Chưa có .env — tạo mới (nhập một lần; Enter để dùng giá trị trong [ ]) =="
  : > "$NEW"; chmod 600 "$NEW"
  while :; do
    printf 'Tên miền của tool (vd. mail.ptitai.org): ' >&2; IFS= read -r domain || exit 1
    domain=$(printf '%s' "$domain" | sed -e 's#^https\{0,1\}://##' -e 's#/.*$##')
    case "$domain" in *.*) break ;; *) echo "  → Nhập tên miền dạng mail.ptitai.org" >&2 ;; esac
  done
  {
    echo "APP_ENV=dev"
    echo "APP_DOMAIN=$domain"
    echo "APP_BASE_URL=https://$domain"
    echo "SECRET_KEY=$(secret)"
    echo "POSTGRES_PASSWORD=$(secret)"
    echo "DATABASE_URL=postgresql+psycopg://mailtools@db/mailtools"
  } >> "$NEW"
  ask ALLOWED_EMAILS "Email Google của quản trị viên (cách nhau bởi dấu phẩy)"
  ask GOOGLE_CLIENT_ID "Google OAuth Client ID"
  ask GOOGLE_CLIENT_SECRET "Google OAuth Client secret" "" secret
  ask SMTP_HOST "SMTP host của SES"
  ask SMTP_PORT "SMTP port" 587
  ask SMTP_USER "SMTP username"
  ask SMTP_PASS "SMTP password" "" secret
  ask MAIL_FROM "Địa chỉ gửi (vd. Trung tâm Đào tạo chuyên sâu AI <no-reply@ptitai.org>)"
  ask MAIL_REPLY_TO "Địa chỉ nhận phản hồi (vd. tuyensinh@ptitai.org)"
  ask SES_CONFIGURATION_SET "SES configuration set" mailtools
  ask SEND_RATE_PER_SEC "Số mail/giây (≤ Maximum send rate của SES)" 10
  ask MOODLE_URL "Địa chỉ Moodle (vd. https://courses.ptitai.org)"
  ask MOODLE_TOKEN "Moodle web service token" "" secret
  ask DEV_MAIL_REDIRECT "Email nhận mọi mail trong lúc chạy thử (chế độ dev)"
  mv "$NEW" .env
  echo "== Đã tạo .env (chế độ dev: mail chỉ về địa chỉ chạy thử). Sửa sau bằng: nano .env =="
fi

if [ "${1:-}" = "--prod" ]; then
  $COMPOSE up -d
  wait_healthy
  $COMPOSE exec -T app python -m app.preflight || { echo "Còn mục ✗ — sửa xong rồi chạy lại ./deploy.sh --prod"; exit 1; }
  echo
  echo "Các mục • ở trên phải tự kiểm tra (SES console, hộp thư @stu.ptit.edu.vn) — SPEC.md mục 10."
  printf 'Đã kiểm tra hết và muốn gửi THẬT tới sinh viên? Gõ "prod" để xác nhận: ' >&2; read -r ok || ok=""
  [ "$ok" = "prod" ] || { echo "Đã huỷ, vẫn ở dev."; exit 1; }
  sed -i 's/^APP_ENV=.*/APP_ENV=prod/' .env
  $COMPOSE up -d
  wait_healthy
  echo "== Đã chuyển sang prod. Banner đỏ DEV MODE biến mất là đúng. =="
  exit 0
fi

echo "== Build và chạy cụm prod =="
$COMPOSE up -d --build
wait_healthy

echo "== Kiểm tra checklist (SPEC.md mục 10) =="
$COMPOSE exec -T app python -m app.preflight || true
echo
echo "Mở https://$(grep '^APP_DOMAIN=' .env | cut -d= -f2) để dùng. Khi checklist ổn và đã gửi thử: ./deploy.sh --prod"
