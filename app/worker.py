"""Worker gửi mail (SPEC mục 6 — Worker, ADR 0002): vòng lặp asyncio trong lifespan, hàng đợi là campaign_recipients.

Mỗi `tick` chạy đồng bộ trong thread: đưa đợt gửi `scheduled` đến giờ lên `sending` (mỗi lúc một đợt),
lấy một lô người nhận `pending`, gửi qua một kết nối SMTP, rồi chốt `done` khi hết người.
Lỗi tạm thời tự gửi lại (30s → 2 phút → 10 phút); tạm dừng/huỷ có hiệu lực trước mail kế tiếp. Hẹn giờ: #15.
"""

import asyncio
import logging
import threading
import time
from datetime import UTC, datetime, timedelta

from sqlalchemy import Engine, case, func, select, text, update

from app import mailer, unsubscribe
from app.campaigns import render_recipient
from app.db import campaign_recipients as recipients
from app.db import campaign_rows, campaigns, suppressions
from app.render import MissingValues, TemplateError

log = logging.getLogger("mailtools.worker")
BATCH = 50
POLL_SECONDS = 2
THROTTLE_SECONDS = 60


def recover(engine: Engine) -> None:
    """App khởi động lại: người nhận đang `sending` (app chết giữa chừng) về `pending`. Chấp nhận rủi ro nhận 2 mail.

    ponytail: giả định chỉ một process (ADR 0002); deploy chồng hai process sẽ gửi trùng — khi đó giữ pg_advisory_lock.
    """
    with engine.begin() as c:
        c.execute(update(recipients).where(recipients.c.status == "sending").values(status="pending"))


LATE = "2 hours"  # SPEC mục 6: trễ so với giờ hẹn từ 2 giờ trở lên → paused, người dùng tự quyết


def _start_next(c, env: str, busy_at) -> None:
    """Chưa có đợt nào `sending` thì đưa đợt `scheduled` sớm nhất (đã đến giờ) lên. Unique index chặn hai đợt cùng lúc.

    Chỉ đợt gửi tạo ở cùng môi trường: đợt tạo ở dev không bao giờ được worker prod gửi đi (và ngược lại).
    Trễ tính từ mốc muộn nhất trong: giờ hẹn, lúc một đợt gửi xong, lúc worker này còn thấy một đợt đang gửi
    (`busy_at`, chỉ trong bộ nhớ — khởi động lại thì mất, đúng ý: app tắt lúc tới giờ hẹn mới là trễ).
    Xếp hàng sau một đợt dài hoặc vừa tạm dừng không phải là trễ. Chỉ áp cho đợt chưa bắt đầu.
    """
    if c.execute(select(campaigns.c.id).where(campaigns.c.status == "sending")).first():
        return
    c.execute(text(f"""
        WITH next AS (
          SELECT id, started_at IS NULL AND now() - greatest(
                   scheduled_at, (SELECT max(finished_at) FROM campaigns), CAST(:busy AS timestamptz)
                 ) >= interval '{LATE}' AS late
          FROM campaigns WHERE status = 'scheduled' AND scheduled_at <= now() AND env = :env
          ORDER BY scheduled_at, id LIMIT 1 FOR UPDATE SKIP LOCKED
        )
        UPDATE campaigns SET
          status = CASE WHEN next.late THEN 'paused' ELSE 'sending' END,
          status_note = CASE WHEN next.late THEN 'Quá giờ hẹn' ELSE status_note END,
          started_at = CASE WHEN next.late THEN started_at ELSE coalesce(started_at, now()) END
        FROM next WHERE campaigns.id = next.id
    """), {"env": env, "busy": busy_at})


def _claim(c, campaign_id: int, limit: int) -> list:
    return c.execute(text("""
        UPDATE campaign_recipients SET status = 'sending'
        WHERE id IN (SELECT id FROM campaign_recipients WHERE campaign_id = :c AND status = 'pending'
                       AND (next_attempt_at IS NULL OR next_attempt_at <= now())
                     ORDER BY row_number LIMIT :n FOR UPDATE SKIP LOCKED)
        RETURNING id, email, data, row_number, attempts
    """), {"c": campaign_id, "n": limit}).all()  # RETURNING không giữ thứ tự → sắp lại bên dưới


def _finish_if_empty(c, campaign_id: int) -> None:
    left = c.execute(select(func.count()).where(recipients.c.campaign_id == campaign_id,
                                                 recipients.c.status.in_(("pending", "sending")))).scalar_one()
    if not left:
        c.execute(update(campaigns).where(campaigns.c.id == campaign_id, campaigns.c.status == "sending")
                  .values(status="done", finished_at=func.now()))


def _back_to_queue(campaign_id: int):
    """Trạng thái cho người nhận chưa gửi xong: `cancelled` nếu đợt gửi đã bị huỷ (đọc trong cùng câu lệnh), không thì `pending`."""
    cancelled = select(campaigns.c.status).where(campaigns.c.id == campaign_id).scalar_subquery() == "cancelled"
    return case((cancelled, "cancelled"), else_="pending")


def _pause(engine: Engine, campaign_id: int, note: str) -> None:
    """Chỉ tạm dừng đợt đang gửi — không ghi đè lệnh huỷ người dùng vừa bấm."""
    with engine.begin() as c:
        c.execute(update(campaigns).where(campaigns.c.id == campaign_id, campaigns.c.status == "sending")
                  .values(status="paused", status_note=note))
    log.error("Đợt gửi #%s tạm dừng: %s", campaign_id, note)


def _record(engine: Engine, campaign_id: int, rec, error: mailer.MailError | Exception | None) -> None:
    """Ghi kết quả một mail. Lỗi tạm thời còn lượt → `pending` kèm `next_attempt_at`; hết lượt / lỗi 5xx → `failed`."""
    r, camp = recipients, campaigns
    mine = (r.c.id == rec.id, r.c.status == "sending")
    with engine.begin() as c:
        if error is None:
            if c.execute(update(r).where(*mine).values(status="sent", sent_at=func.now(), attempts=rec.attempts + 1,
                                                       last_error=None, next_attempt_at=None)).rowcount:
                c.execute(update(camp).where(camp.c.id == campaign_id).values(sent=camp.c.sent + 1))
            return
        delay = mailer.retry_delay(rec.attempts + 1) if getattr(error, "kind", "fail") == "retry" else None
        if delay is not None:
            c.execute(update(r).where(*mine).values(
                status=_back_to_queue(campaign_id), attempts=rec.attempts + 1, last_error=str(error),
                next_attempt_at=func.now() + timedelta(seconds=delay)))
            return
        if c.execute(update(r).where(*mine).values(status="failed", attempts=rec.attempts + 1,
                                                   last_error=str(error))).rowcount:
            c.execute(update(camp).where(camp.c.id == campaign_id).values(failed=camp.c.failed + 1))


def _campaign_status(engine: Engine, campaign_id: int) -> str:
    with engine.connect() as c:
        return c.execute(select(campaigns.c.status).where(campaigns.c.id == campaign_id)).scalar_one()


def tick(app, sleep=time.sleep, limit: int = BATCH, stop: threading.Event | None = None) -> None:
    engine, settings = app.state.engine, app.state.settings
    if getattr(app.state, "throttled_until", 0) > time.time():  # SES báo vượt tốc độ: nghỉ
        return
    with engine.begin() as c:
        if c.execute(select(campaigns.c.id).where(campaigns.c.status == "sending")).first():
            app.state.busy_at = datetime.now(UTC)
        _start_next(c, settings.app_env, getattr(app.state, "busy_at", None))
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
                      .values(status="skipped", last_error="Không nhận mail nữa"))
            c.execute(update(campaigns).where(campaigns.c.id == campaign["id"])  # bỏ qua thì không tính vào tổng
                      .values(total=campaigns.c.total - sum(r.email in blocked for r in todo)))
            todo = [r for r in todo if r.email not in blocked]
    try:
        with mailer.connect(settings, app.state.smtp_factory) as conn:
            while todo and not (stop and stop.is_set()):
                if _campaign_status(engine, campaign["id"]) != "sending":  # tạm dừng / huỷ: dừng trước mail kế tiếp
                    break
                rec = todo[0]
                started = time.monotonic()
                url = unsubscribe.url_for(settings.app_base_url, rec.email, settings.secret_key)
                try:
                    msg = mailer.build_message(render_recipient(snapshot, content, rec.data, url), to=rec.email,
                                               campaign_id=campaign["id"], reply_to=campaign["reply_to"] or "",
                                               unsubscribe_url=url, settings=settings)
                    conn.send(msg)
                    error = None
                except mailer.MailError as e:
                    if e.kind == "throttle":  # không tính là một lần thử: người này về hàng đợi, worker nghỉ
                        _throttle(app, e)
                        break
                    if e.kind == "quota":
                        _pause(engine, campaign["id"], f"SES hết hạn mức gửi trong 24 giờ: {e}")
                        break
                    error = e
                except (MissingValues, TemplateError) as e:
                    error = e
                _record(engine, campaign["id"], rec, error)
                todo.pop(0)
                spent = time.monotonic() - started
                if isinstance(error, mailer.Disconnected):
                    log.warning("Đợt gửi #%s: mất kết nối SMTP, kết nối lại ở tick sau", campaign["id"])
                    break  # phần còn lại về pending ở finally; tick sau kết nối lại
                sleep(max(0, 1 / max(settings.send_rate_per_sec, 1) - spent))  # đủ SEND_RATE_PER_SEC, không chậm hơn
        with engine.begin() as c:
            _finish_if_empty(c, campaign["id"])
    except mailer.ConnectError as e:
        if e.kind == "throttle":
            _throttle(app, e)
        else:  # không kết nối được SMTP: tạm dừng cả đợt, người nhận giữ `pending` tới khi người dùng cho chạy lại
            _pause(engine, campaign["id"], f"Lỗi kết nối SMTP: {e}")
    finally:
        if todo:  # dừng giữa lô (tạm dừng, huỷ, lỗi kết nối, tắt app): trả người chưa gửi về hàng đợi
            with engine.begin() as c:
                c.execute(update(recipients).where(recipients.c.id.in_([r.id for r in todo]),
                                                   recipients.c.status == "sending")
                          .values(status=_back_to_queue(campaign["id"])))


def _throttle(app, e: Exception) -> None:
    app.state.throttled_until = time.time() + THROTTLE_SECONDS
    log.warning("SES throttling, nghỉ %s giây: %s", THROTTLE_SECONDS, e)


async def run(app, stop: threading.Event) -> None:
    """Vòng lặp trong lifespan: mỗi POLL_SECONDS chạy một tick trong thread (SQLAlchemy/smtplib là đồng bộ)."""
    lock_conn = None
    while lock_conn is None:  # DB chưa lên, hoặc process khác đang giữ khoá: thử lại, không bỏ cuộc
        lock_conn = await asyncio.to_thread(_single_worker_lock, app.state.engine)
        if lock_conn is None and await asyncio.to_thread(stop.wait, LOCK_RETRY_SECONDS):
            return
    try:
        await _loop(app, stop)
    finally:
        await asyncio.to_thread(release_worker_lock, lock_conn)


LOCK_RETRY_SECONDS = 30
WORKER_LOCK_KEY = 4_190_313  # khoá advisory Postgres: chỉ một worker gửi mail trên cả database


def _single_worker_lock(engine: Engine):
    """Giữ một kết nối có pg_advisory_lock suốt đời worker; process thứ hai không lấy được thì không gửi."""
    try:
        conn = engine.connect()
    except Exception:
        log.exception("Worker: chưa kết nối được DB để lấy khoá gửi mail")
        return None
    if conn.execute(select(func.pg_try_advisory_lock(WORKER_LOCK_KEY))).scalar():
        conn.commit()
        return conn
    conn.close()
    log.warning("Worker: process khác đang giữ khoá gửi mail — process này chờ (ADR 0002: chỉ chạy 1 process)")
    return None


PURGE_EVERY_SECONDS = 24 * 3600


def purge_old_data(engine: Engine, days: int) -> None:
    """SPEC mục 8 (Nghị định 13/2023): xoá dữ liệu người nhận của đợt gửi xong/huỷ quá `days` ngày,
    và các dòng file của nháp bỏ dở quá hạn. Đợt gửi, số liệu tổng và danh sách chặn giữ nguyên."""
    with engine.begin() as c:
        old = select(campaigns.c.id).where(
            ((campaigns.c.status.in_(("done", "cancelled"))) & (campaigns.c.finished_at < func.now() - timedelta(days=days)))
            | ((campaigns.c.status == "draft") & (campaigns.c.created_at < func.now() - timedelta(days=days))))
        gone = c.execute(recipients.delete().where(recipients.c.campaign_id.in_(old))).rowcount
        rows = c.execute(campaign_rows.delete().where(campaign_rows.c.campaign_id.in_(old))).rowcount
    if gone or rows:
        log.info("Xoá dữ liệu quá %s ngày: %s người nhận, %s dòng file", days, gone, rows)


def maybe_purge(app, now: float | None = None) -> None:
    """Chạy purge_old_data tối đa mỗi ngày một lần (lần đầu ngay khi worker chạy)."""
    now = time.time() if now is None else now
    if now - getattr(app.state, "last_purge", 0) >= PURGE_EVERY_SECONDS:
        purge_old_data(app.state.engine, app.state.settings.recipient_retention_days)
        app.state.last_purge = now


def release_worker_lock(conn) -> None:
    """Nhả khoá rồi trả kết nối: close() chỉ trả về pool, phiên Postgres (và khoá) vẫn còn."""
    try:
        conn.execute(select(func.pg_advisory_unlock(WORKER_LOCK_KEY)))
        conn.commit()
    finally:
        conn.close()


async def _loop(app, stop: threading.Event) -> None:
    recovered = False
    while not stop.is_set():
        try:
            if not recovered:  # DB chưa sẵn sàng lúc khởi động: thử lại tới khi được, rồi mới gửi
                await asyncio.to_thread(recover, app.state.engine)
                recovered = True
            await asyncio.to_thread(maybe_purge, app)
            await asyncio.to_thread(tick, app, stop=stop)
        except Exception:
            log.exception("Worker lỗi, thử lại sau %s giây", POLL_SECONDS)
        await asyncio.to_thread(stop.wait, POLL_SECONDS)  # tắt app thì thoát ngay, không chờ hết POLL_SECONDS
