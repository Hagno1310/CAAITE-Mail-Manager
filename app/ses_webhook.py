"""Webhook SES qua SNS (SPEC mục 7, #19): bounce vĩnh viễn / báo spam → danh sách chặn.

Mọi request phải có chữ ký SNS hợp lệ, chứng chỉ tải từ https://sns.<region>.amazonaws.com.
Nhận cả 2 dạng thông báo: SES notification (`notificationType`) và configuration-set event (`eventType`).
"""

import base64
import json
import logging
import re
from urllib.parse import urlsplit

import httpx
from cryptography import x509
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import padding
from fastapi import APIRouter, Request
from fastapi.responses import PlainTextResponse
from sqlalchemy import update
from sqlalchemy.dialects.postgresql import insert

from app.db import campaign_recipients, suppressions

log = logging.getLogger("mailtools.ses")
SNS_HOST = re.compile(r"sns\.[a-z0-9-]+\.amazonaws\.com(\.cn)?")
NOTIFICATION_FIELDS = ("Message", "MessageId", "Subject", "Timestamp", "TopicArn", "Type")
SUBSCRIPTION_FIELDS = ("Message", "MessageId", "SubscribeURL", "Timestamp", "Token", "TopicArn", "Type")
_certs: dict[str, x509.Certificate] = {}  # ponytail: cache theo URL trong RAM, không hết hạn (AWS xoay vòng chứng chỉ hiếm)


class InvalidMessage(Exception):
    pass


def canonical(msg: dict) -> str:
    """Chuỗi được ký theo đặc tả SNS: "Khoá\\nGiá trị\\n" theo thứ tự cố định, bỏ trường không có."""
    fields = NOTIFICATION_FIELDS if msg.get("Type") == "Notification" else SUBSCRIPTION_FIELDS
    return "".join(f"{k}\n{msg[k]}\n" for k in fields if k in msg)


def _amazon_url(url: str) -> bool:
    parts = urlsplit(url or "")
    return parts.scheme == "https" and bool(SNS_HOST.fullmatch(parts.hostname or ""))


def default_http_get(url: str) -> bytes:
    response = httpx.get(url, timeout=10)
    response.raise_for_status()
    return response.content


def verify(msg: dict, http_get) -> None:
    cert_url = msg.get("SigningCertURL", "")
    if not _amazon_url(cert_url):
        raise InvalidMessage(f"SigningCertURL không thuộc SNS: {cert_url!r}")
    digest = {"1": hashes.SHA1(), "2": hashes.SHA256()}.get(msg.get("SignatureVersion"))
    if digest is None:
        raise InvalidMessage("SignatureVersion không hỗ trợ")
    if cert_url not in _certs:
        _certs[cert_url] = x509.load_pem_x509_certificate(http_get(cert_url))
    try:
        _certs[cert_url].public_key().verify(base64.b64decode(msg.get("Signature", "")), canonical(msg).encode(),
                                             padding.PKCS1v15(), digest)
    except (InvalidSignature, ValueError) as e:
        raise InvalidMessage("Chữ ký SNS sai") from e


def _campaign_id(ses: dict) -> int | None:
    for header in (ses.get("mail") or {}).get("headers") or []:
        if header.get("name", "").lower() == "x-mailtools-campaign":
            try:
                return int(header.get("value"))
            except (TypeError, ValueError):
                return None
    return None


def handle_ses(engine, ses: dict) -> None:
    kind = ses.get("notificationType") or ses.get("eventType")
    if kind == "Bounce":
        bounce = ses.get("bounce") or {}
        if bounce.get("bounceType") != "Permanent":  # Transient: thử lại sau được, không chặn
            return
        reason, status = "bounce", "bounced"
        people = [(r.get("emailAddress", ""), r.get("diagnosticCode")) for r in bounce.get("bouncedRecipients") or []]
    elif kind == "Complaint":
        reason, status = "complaint", "complained"
        people = [(r.get("emailAddress", ""), None) for r in (ses.get("complaint") or {}).get("complainedRecipients") or []]
    else:
        return
    campaign_id = _campaign_id(ses)
    with engine.begin() as c:
        for address, detail in people:
            email = address.strip().lower()
            if not email:
                continue
            c.execute(insert(suppressions).values(email=email, reason=reason, detail=detail).on_conflict_do_nothing())
            if campaign_id is not None:
                r = campaign_recipients
                c.execute(update(r).where(r.c.campaign_id == campaign_id, r.c.email == email, r.c.status == "sent")
                          .values(status=status, last_error=detail))
    log.info("SES %s: %s", kind, ", ".join(e for e, _ in people))


def build_router() -> APIRouter:
    router = APIRouter()

    @router.post("/webhooks/ses")
    async def webhook(request: Request):
        try:
            msg = json.loads(await request.body())
        except ValueError:
            return PlainTextResponse("JSON không hợp lệ", status_code=400)
        http_get = getattr(request.app.state, "http_get", default_http_get)
        try:
            verify(msg, http_get)
        except InvalidMessage as e:
            log.warning("Từ chối webhook SES: %s", e)
            return PlainTextResponse(str(e), status_code=403)
        if msg.get("Type") == "SubscriptionConfirmation":
            if not _amazon_url(msg.get("SubscribeURL", "")):
                return PlainTextResponse("SubscribeURL không thuộc SNS", status_code=403)
            http_get(msg["SubscribeURL"])
            log.info("Đã xác nhận đăng ký SNS: %s", msg.get("TopicArn"))
        elif msg.get("Type") == "Notification":
            try:
                ses = json.loads(msg.get("Message", ""))
            except ValueError:
                return PlainTextResponse("Message không phải JSON", status_code=400)
            handle_ses(request.app.state.engine, ses)
        return PlainTextResponse("ok")

    return router
