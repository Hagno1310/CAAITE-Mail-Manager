#!/bin/sh
# Sao lưu Postgres mỗi ngày một lần vào /backups (thư mục ./backups trên server), giữ BACKUP_KEEP_DAYS ngày.
# Khôi phục: docs/DEPLOY.md mục "Khôi phục".
set -u
while true; do
  f="/backups/mailtools-$(date +%F).dump"
  # Ghi file tạm rồi đổi tên: lỗi giữa chừng không để lại bản sao lưu hỏng trông như bản tốt.
  if pg_dump -Fc -h db -U mailtools mailtools > "$f.tmp"; then
    mv "$f.tmp" "$f"
    echo "$(date -Is) backup ok: $f ($(wc -c < "$f") bytes)"
    find /backups -name 'mailtools-*.dump' -mtime +"$BACKUP_KEEP_DAYS" -delete
  else
    rm -f "$f.tmp"
    echo "$(date -Is) BACKUP FAILED" >&2
  fi
  sleep 86400
done
