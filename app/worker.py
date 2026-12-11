"""Worker gửi mail (SPEC mục 6 — Worker, ADR 0002): vòng lặp asyncio trong lifespan, hàng đợi là campaign_recipients.

Mỗi `tick` chạy đồng bộ trong thread: đưa đợt gửi `scheduled` đến giờ lên `sending` (mỗi lúc một đợt),
lấy một lô người nhận `pending`, gửi qua một kết nối SMTP, rồi chốt `done` khi hết người.
Tự gửi lại lỗi tạm thời, tạm dừng/huỷ: #14. Hẹn giờ: #15.
"""

import asyncio
import logging
import threading
import time

from sqlalchemy import Engine, func, select, text, update

from app import mailer, unsubscribe
from app.campaigns import render_recipient
from app.db import campaign_recipients as recipients
from app.db import campaigns, suppressions
from app.render import MissingValues, TemplateError

log = logging.getLogger("mailtools.worker")
BATCH = 50
POLL_SECONDS = 2


def recover(engine: Engine) -> None:
    """App khởi động lại: người nhận đang `sending` (app chết giữa chừng) về `pending`. Chấp nhận rủi ro nhận 2 mail.

    ponytail: giả định chỉ một process (ADR 0002); deploy chồng hai process sẽ gửi trùng — khi đó giữ pg_advisory_lock.
    """
    with engine.begin() as c:
        c.execute(update(recipients).where(recipients.c.status == "sending").values(status="pending"))


def _start_next(c, env: str) -> None:
    """Chưa có đợt nào `sending` thì đưa đợt `scheduled` sớm nhất (đã đến giờ) lên. Unique index chặn hai đợt cùng lúc.

    Chỉ đợt gửi tạo ở cùng môi trường: đợt tạo ở dev không bao giờ được worker prod gửi đi (và ngược lại).
    """
    if c.execute(select(campaigns.c.id).where(campaigns.c.status == "sending")).first():
        return
    c.execute(text("""
        UPDATE campaigns SET status = 'sending', started_at = coalesce(started_at, now())
        WHERE id = (SELECT id FROM campaigns WHERE status = 'scheduled' AND scheduled_at <= now() AND env = :env
                    ORDER BY scheduled_at, id LIMIT 1 FOR UPDATE SKIP LOCKED)
    """), {"env": env})


def _claim(c, campaign_id: int, limit: int) -> list:
    return c.execute(text("""
        UPDATE campaign_recipients SET status = 'sending'
        WHERE id IN (SELECT id FROM campaign_recipients WHERE campaign_id = :c AND status = 'pending'
                     ORDER BY row_number LIMIT :n FOR UPDATE SKIP LOCKED)
        RETURNING id, email, data, row_number
    """), {"c": campaign_id, "n": limit}).all()  # RETURNING không giữ thứ tự → sắp lại bên dưới


def _finish_if_empty(c, campaign_id: int) -> None:
    left = c.execute(select(func.count()).where(recipients.c.campaign_id == campaign_id,
                                                 recipients.c.status.in_(("pending", "sending")))).scalar_one()
    if not left:
        c.execute(update(campaigns).where(campaigns.c.id == campaign_id, campaigns.c.status == "sending")
                  .values(status="done", finished_at=func.now()))


def _record(engine: Engine, campaign_id: int, recipient_id: int, error: str | None) -> None:
    with engine.begin() as c:
        if error is None:
            c.execute(update(recipients).where(recipients.c.id == recipient_id)
                      .values(status="sent", sent_at=func.now(), attempts=recipients.c.attempts + 1, last_error=None))
            c.execute(update(campaigns).where(campaigns.c.id == campaign_id).values(sent=campaigns.c.sent + 1))
        else:
            c.execute(update(recipients).where(recipients.c.id == recipient_id)
                      .values(status="failed", attempts=recipients.c.attempts + 1, last_error=error))
            c.execute(update(campaigns).where(campaigns.c.id == campaign_id).values(failed=campaigns.c.failed + 1))


def tick(app, sleep=time.sleep, limit: int = BATCH, stop: threading.Event | None = None) -> None:
    engine, settings = app.state.engine, app.state.settings
    with engine.begin() as c:
        _start_next(c, settings.app_env)
        campaign = c.execute(select(campaigns).where(campaigns.c.status == "sending",
                                                     campaigns.c.env == settings.app_env)).mappings().first()
        if campaign is None:
            return
        batch = _claim(c, campaign["id"], limit) if limit else []
        if not batch:
            _finish_if_empty(c, campaign["id"])
            return
    snapshot = {"subject": campaign["subject_snapshot"], "html": campaign["html_snapshot"]}
    content = {"mapping": campaign["mapping_snapshot"], "course_snapshot": campaign["course_snapshot"]}
    todo = sorted(batch, key=lambda r: r.row_number)
    with engine.begin() as c:  # huỷ đăng ký / bounce trong lúc đợt gửi đang chạy: không gửi nữa
        blocked = set(c.execute(select(suppressions.c.email).where(suppressions.c.email.in_([r.email for r in todo]))).scalars())
        if blocked:
            c.execute(update(recipients).where(recipients.c.id.in_([r.id for r in todo if r.email in blocked]))
                      .values(status="skipped", last_error="Trong danh sách chặn"))
            c.execute(update(campaigns).where(campaigns.c.id == campaign["id"])  # bỏ qua thì không tính vào tổng
                      .values(total=campaigns.c.total - sum(r.email in blocked for r in todo)))
            todo = [r for r in todo if r.email not in blocked]
    try:
        with mailer.connect(settings, app.state.smtp_factory) as conn:
            while todo and not (stop and stop.is_set()):
                rec = todo[0]
                url = unsubscribe.url_for(settings.app_base_url, rec.email, settings.secret_key)
                try:
                    msg = mailer.build_message(render_recipient(snapshot, content, rec.data, url), to=rec.email,
                                               campaign_id=campaign["id"], reply_to=campaign["reply_to"] or "",
                                               unsubscribe_url=url, settings=settings)
                    conn.send(msg)
                    error = None
                except mailer.Disconnected:
                    log.warning("Đợt gửi #%s: mất kết nối SMTP, kết nối lại ở tick sau", campaign["id"])
                    break  # người này và phần còn lại về pending ở finally; tick sau kết nối lại
                except (mailer.MailError, MissingValues, TemplateError) as e:
                    error = str(e)
                _record(engine, campaign["id"], rec.id, error)
                todo.pop(0)
                sleep(1 / max(settings.send_rate_per_sec, 1))
        with engine.begin() as c:
            _finish_if_empty(c, campaign["id"])
    except mailer.ConnectError as e:
        # Không kết nối được SMTP: tạm dừng cả đợt, người nhận giữ `pending` để gửi tiếp khi người dùng cho chạy lại.
        with engine.begin() as c:
            c.execute(update(campaigns).where(campaigns.c.id == campaign["id"])
                      .values(status="paused", status_note=f"Lỗi kết nối SMTP: {e}"))
        log.error("Đợt gửi #%s tạm dừng: %s", campaign["id"], e)
    finally:
        if todo:  # dừng giữa lô (lỗi kết nối, tắt app): trả người chưa gửi về hàng đợi
            with engine.begin() as c:
                c.execute(update(recipients).where(recipients.c.id.in_([r.id for r in todo]),
                                                   recipients.c.status == "sending").values(status="pending"))


async def run(app, stop: threading.Event) -> None:
    """Vòng lặp trong lifespan: mỗi POLL_SECONDS chạy một tick trong thread (SQLAlchemy/smtplib là đồng bộ)."""
    recovered = False
    while not stop.is_set():
        try:
            if not recovered:  # DB chưa sẵn sàng lúc khởi động: thử lại tới khi được, rồi mới gửi
                await asyncio.to_thread(recover, app.state.engine)
                recovered = True
            await asyncio.to_thread(tick, app, stop=stop)
        except Exception:
            log.exception("Worker lỗi, thử lại sau %s giây", POLL_SECONDS)
        await asyncio.to_thread(stop.wait, POLL_SECONDS)  # tắt app thì thoát ngay, không chờ hết POLL_SECONDS
