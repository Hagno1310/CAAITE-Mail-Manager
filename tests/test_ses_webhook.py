"""#19: webhook SES qua SNS — bounce/complaint vào danh sách chặn (SPEC mục 7)."""

import base64
import datetime
import json

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from cryptography.x509.oid import NameOID
from fastapi.testclient import TestClient
from sqlalchemy import text

from app import ses_webhook

CERT_URL = "https://sns.ap-southeast-1.amazonaws.com/SimpleNotificationService-test.pem"
KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
_name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "sns.amazonaws.com")])
CERT_PEM = (x509.CertificateBuilder().subject_name(_name).issuer_name(_name).public_key(KEY.public_key())
            .serial_number(1).not_valid_before(datetime.datetime(2020, 1, 1))
            .not_valid_after(datetime.datetime(2040, 1, 1)).sign(KEY, hashes.SHA256())
            .public_bytes(serialization.Encoding.PEM))


def signed(msg: dict, version="2") -> dict:
    msg = {"SignatureVersion": version, "SigningCertURL": CERT_URL, "MessageId": "m-1",
           "TopicArn": "arn:aws:sns:ap-southeast-1:1:mailtools", "Timestamp": "2026-12-12T00:00:00.000Z", **msg}
    digest = hashes.SHA256() if version == "2" else hashes.SHA1()
    canonical = ses_webhook.canonical(msg).encode()
    msg["Signature"] = base64.b64encode(KEY.sign(canonical, padding.PKCS1v15(), digest)).decode()
    return msg


def notification(ses_message: dict) -> dict:
    return signed({"Type": "Notification", "Message": json.dumps(ses_message)})


def bounce(kind="Permanent", campaign_id=None, email="sv.a@stu.ptit.edu.vn", key="notificationType"):
    headers = [{"name": "X-MailTools-Campaign", "value": str(campaign_id)}] if campaign_id else []
    return {key: "Bounce", "bounce": {"bounceType": kind, "bouncedRecipients": [
        {"emailAddress": email.upper(), "diagnosticCode": "smtp; 550 5.1.1 user unknown"}]},
        "mail": {"headers": headers}}


@pytest.fixture
def anon(settings_for, clean_db):
    from app.main import create_app

    fetched = []

    def fake_get(url):
        fetched.append(url)
        return CERT_PEM if url == CERT_URL else b"ok"

    with TestClient(create_app(settings_for("dev"), start_worker=False)) as c:
        c.app.state.http_get = fake_get
        c.fetched = fetched
        yield c


def post(client, body):
    return client.post("/webhooks/ses", content=json.dumps(body), headers={"Content-Type": "text/plain"})


def suppressed(client):
    with client.app.state.engine.connect() as c:
        return dict(c.execute(text("SELECT email, reason FROM suppressions")).all())


def test_permanent_bounce_is_suppressed(anon):
    assert post(anon, notification(bounce())).status_code == 200
    assert suppressed(anon) == {"sv.a@stu.ptit.edu.vn": "bounce"}


def test_configuration_set_event_format_and_sha1_signatures_work(anon):
    body = signed({"Type": "Notification", "Message": json.dumps(bounce(key="eventType"))}, version="1")
    assert post(anon, body).status_code == 200 and suppressed(anon) == {"sv.a@stu.ptit.edu.vn": "bounce"}


def test_transient_bounce_is_ignored(anon):
    assert post(anon, notification(bounce("Transient"))).status_code == 200 and suppressed(anon) == {}


def test_complaint_is_suppressed(anon):
    msg = {"notificationType": "Complaint", "complaint": {"complainedRecipients": [{"emailAddress": "b@ptit.edu.vn"}]},
           "mail": {"headers": []}}
    post(anon, notification(msg))
    assert suppressed(anon) == {"b@ptit.edu.vn": "complaint"}


def test_bad_signature_is_rejected(anon):
    body = notification(bounce())
    body["Message"] = body["Message"].replace("SV.A", "SV.X")  # sửa nội dung sau khi ký
    assert post(anon, body).status_code == 403 and suppressed(anon) == {}


def test_certificate_must_come_from_amazon_sns(anon):
    body = notification(bounce())
    body["SigningCertURL"] = "https://evil.example.com/cert.pem"
    assert post(anon, body).status_code == 403 and CERT_URL not in anon.fetched


def test_subscription_is_confirmed_automatically(anon):
    url = "https://sns.ap-southeast-1.amazonaws.com/?Action=ConfirmSubscription&Token=t"
    body = signed({"Type": "SubscriptionConfirmation", "Message": "confirm", "Token": "t", "SubscribeURL": url})
    assert post(anon, body).status_code == 200 and url in anon.fetched


def test_bounce_marks_the_campaign_recipient(anon):
    with anon.app.state.engine.begin() as c:
        cid = c.execute(text("INSERT INTO campaigns (name, status, env) VALUES ('x', 'done', 'dev') RETURNING id")).scalar()
        c.execute(text("INSERT INTO campaign_recipients (campaign_id, email, data, status) "
                       "VALUES (:c, 'sv.a@stu.ptit.edu.vn', '{}', 'sent')"), {"c": cid})
    post(anon, notification(bounce(campaign_id=cid)))
    with anon.app.state.engine.connect() as c:
        assert c.execute(text("SELECT status FROM campaign_recipients")).scalar() == "bounced"
