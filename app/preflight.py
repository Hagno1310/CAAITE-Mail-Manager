"""Đối chiếu checklist SPEC mục 10 trên server: `python -m app.preflight` (issue #21).

Mỗi mục ra ✓ (đạt), ✗ (chưa đạt, kèm cách sửa) hoặc • (phải xem tay trên AWS / hộp thư).
"""

from collections.abc import Callable
from dataclasses import dataclass
from email.utils import parseaddr

Lookup = Callable[[str], list[str] | None]  # tên miền → các bản ghi TXT (None/[] = không có)


@dataclass(frozen=True)
class Check:
    name: str
    ok: bool | None  # None = cần kiểm tra tay
    detail: str


def spf_check(domain: str, txt: Lookup) -> Check:
    """SPF có include:amazonses.com — ở domain gửi hoặc ở Custom MAIL FROM (bounce.<domain>)."""
    for name in (domain, f"bounce.{domain}"):
        if any(r.startswith("v=spf1") and "include:amazonses.com" in r for r in txt(name) or []):
            return Check("SPF", True, f"{name} có include:amazonses.com")
    return Check("SPF", False, f"Thêm bản ghi TXT “v=spf1 include:amazonses.com ~all” cho {domain} (hoặc domain Custom MAIL FROM)")


def dmarc_check(domain: str, txt: Lookup) -> Check:
    records = txt(f"_dmarc.{domain}") or []
    if good := next((r for r in records if r.startswith("v=DMARC1")), None):
        if "rua=" not in good:
            return Check("DMARC", False, f"_dmarc.{domain} thiếu rua=mailto:<email nhận báo cáo> (SPEC mục 10)")
        return Check("DMARC", True, f"_dmarc.{domain} có bản ghi DMARC")
    if typo := next((r for r in records if "v=DMARC1" in r), None):  # vd. gõ cả dấu ngoặc / &quot; vào giá trị
        fixed = typo[typo.index("v=DMARC1"):].replace("&quot;", "").strip('"')
        fixed += "" if "rua=" in fixed else " rua=mailto:<email nhận báo cáo>"
        return Check("DMARC", False, f"Bản ghi _dmarc.{domain} nhập sai: “{typo}” — bên nhận sẽ bỏ qua. "
                                     f"Sửa giá trị thành: {fixed}")
    return Check("DMARC", False, f"Thêm TXT cho _dmarc.{domain}: “v=DMARC1; p=none; rua=mailto:<email nhận báo cáo>”")


def smtp_region_check(host: str) -> Check:
    """SMTP phải là endpoint SES; region của nó phải trùng region đã xác minh domain + có Production access."""
    parts = host.split(".")
    if host.endswith(".mail-manager-smtp.amazonaws.com"):  # SES Mail Manager ingress: tên host không có region
        return Check("SES region", None, "SMTP là endpoint SES Mail Manager: kiểm tra trong SES console (region của Mail "
                                         "Manager) domain đã xác minh, Easy DKIM “Successful”, đã có Production access")
    if len(parts) == 4 and parts[0] == "email-smtp" and parts[2:] == ["amazonaws", "com"]:
        return Check("SES region", None, f"SMTP dùng region {parts[1]}: mở SES console đúng region này, kiểm tra domain đã "
                                         "xác minh, Easy DKIM “Successful”, đã có Production access")
    return Check("SES region", False, f"SMTP_HOST “{host}” không phải SES (dạng email-smtp.<region>.amazonaws.com)")


def _attempt(name: str, action, ok_detail) -> Check:
    try:
        result = action()
    except Exception as e:  # noqa: BLE001 — preflight báo mọi lỗi thành một dòng ✗, không dừng giữa chừng
        return Check(name, False, f"{type(e).__name__}: {e}")
    return Check(name, True, ok_detail(result))


def run(settings, *, txt: Lookup, smtp_login, moodle_ping, db_ping, prod_config, https_ping) -> list[Check]:
    domain = parseaddr(settings.mail_from)[1].rpartition("@")[2].lower()
    mode = "prod — mail tới người nhận thật" if not settings.is_dev else f"dev — mọi mail về {settings.dev_mail_redirect}"
    return [
        Check("Cấu hình", True, f"APP_ENV={settings.app_env} ({mode}), APP_BASE_URL={settings.app_base_url}"),
        _attempt("Cấu hình prod", prod_config, lambda _: "đủ và hợp lệ để chạy APP_ENV=prod"),
        _attempt("HTTPS", lambda: https_ping(settings), lambda _: f"{settings.app_base_url}/healthz trả lời"),
        _attempt("Database", lambda: db_ping(settings), lambda _: "kết nối được"),
        _attempt("SMTP", lambda: smtp_login(settings), lambda _: f"đăng nhập được {settings.smtp_host}:{settings.smtp_port}"),
        smtp_region_check(settings.smtp_host),
        spf_check(domain, txt),
        dmarc_check(domain, txt),
        Check("DKIM / MAIL FROM", None, f"SES console → Identities → {domain}: DKIM “Successful”, Custom MAIL FROM đã bật"),
        Check("Tốc độ gửi", None, f"SEND_RATE_PER_SEC={settings.send_rate_per_sec} phải ≤ “Maximum send rate”; "
                                   "“Sending quota 24h” ≥ số mail mỗi đợt (SES console → Account dashboard)"),
        Check("Bounce/Complaint", None, f"Configuration set “{settings.ses_configuration_set}” có event destination SNS gồm "
                                         f"Bounce, Complaint; subscription tới {settings.app_base_url}/webhooks/ses “Confirmed”"),
        _attempt("Moodle", lambda: moodle_ping(settings), lambda n: f"gọi được web service, thấy {n} khoá học "
                                                                      "(token chỉ nên có 2 hàm — SPEC mục 5)"),
        Check("Google đăng nhập", None, f"Redirect URI trong Google Console: {settings.app_base_url}/auth/callback"),
        Check("Sao lưu", None, "docker compose -f docker-compose.prod.yml logs backup có dòng “backup ok” trong 24 giờ qua"),
        Check("Gửi thử", None, "Gửi thử tới một email @stu.ptit.edu.vn: không vào Spam, header Authentication-Results có "
                               "spf=pass dkim=pass dmarc=pass"),
    ]


# --- Chạy thật trên server -------------------------------------------------------------

def _doh_txt(name: str) -> list[str]:
    """Bản ghi TXT qua DNS-over-HTTPS (không cần cài thêm gói DNS)."""
    import httpx
    r = httpx.get("https://cloudflare-dns.com/dns-query", params={"name": name, "type": "TXT"},
                  headers={"accept": "application/dns-json"}, timeout=10)
    r.raise_for_status()
    return ["".join(part.strip('"') for part in a["data"].split('" "')) for a in r.json().get("Answer", []) if a.get("type") == 16]


def _smtp_login(settings) -> None:
    from app import mailer
    with mailer.connect(settings):
        pass


def _moodle_ping(settings) -> int:
    from app.moodle import MoodleClient
    if not settings.moodle_url or not settings.moodle_token:
        raise RuntimeError("chưa đặt MOODLE_URL / MOODLE_TOKEN")
    return len(MoodleClient(settings.moodle_url, settings.moodle_token).courses())


def _https_ping(settings) -> None:
    import httpx
    httpx.get(f"{settings.app_base_url}/healthz", timeout=10).raise_for_status()


def _prod_config() -> None:
    import os

    from app.config import load_settings
    load_settings({**os.environ, "APP_ENV": "prod"})  # ConfigError nêu đúng biến thiếu/sai


def _db_ping(settings) -> None:
    from sqlalchemy import create_engine, text
    engine = create_engine(settings.database_url)
    try:
        with engine.connect() as c:
            c.execute(text("SELECT 1 FROM campaigns LIMIT 1"))  # bảng có thật = migration đã chạy
    finally:
        engine.dispose()


def _safe(lookup, name):
    try:
        return lookup(name)
    except Exception:  # noqa: BLE001 — không tra được DNS thì coi như chưa có bản ghi
        return None


def main() -> int:
    from app.config import load_settings
    settings = load_settings()
    checks = run(settings, txt=lambda n: _safe(_doh_txt, n), smtp_login=_smtp_login, moodle_ping=_moodle_ping,
                 db_ping=_db_ping, prod_config=_prod_config, https_ping=_https_ping)
    marks = {True: "✓", False: "✗", None: "•"}
    for c in checks:
        print(f"{marks[c.ok]} {c.name}: {c.detail}")
    failed = sum(c.ok is False for c in checks)
    print(f"\n{failed} mục chưa đạt (✗) · mục • kiểm tra tay theo SPEC.md mục 10" if failed else
          "\nCác mục tự kiểm tra đều đạt. Mục • kiểm tra tay theo SPEC.md mục 10 trước khi đặt APP_ENV=prod.")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
