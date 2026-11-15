"""메일 보내기.

.env에 SMTP_HOST가 있으면 실제로 보내고(smtp 모드),
없으면 보내지 않고 outputs/mail_outbox/에 .eml 파일로 저장한다(file 모드).
.eml 파일은 Outlook이나 메일 프로그램으로 열어 볼 수 있다.

보안: 받는 사람은 MAIL_ALLOWED_TO 목록에 있어야 한다 (시험 중 실수로 외부 발송 방지).
"""
import os
import smtplib
from datetime import datetime
from email.message import EmailMessage
from email.utils import formatdate, make_msgid

from backend.config import settings

XLSX = ("application", "vnd.openxmlformats-officedocument.spreadsheetml.sheet")


class MailError(Exception):
    pass


def config():
    allowed = [a.strip().lower() for a in os.getenv("MAIL_ALLOWED_TO", "").split(",") if a.strip()]
    host = os.getenv("SMTP_HOST", "").strip()
    return dict(
        mode="smtp" if host else "file",
        host=host,
        port=int(os.getenv("SMTP_PORT", "587")),
        # Gmail 등은 STARTTLS 필요(기본). Mailpit 같은 내 PC 가짜 메일 서버는 false
        starttls=os.getenv("SMTP_STARTTLS", "true").lower() != "false",
        user=os.getenv("SMTP_USER", "").strip(),
        password=os.getenv("SMTP_PASSWORD", ""),
        sender=os.getenv("MAIL_FROM", "").strip() or os.getenv("SMTP_USER", "").strip() or "voc-test@localhost",
        allowed=allowed,
        outbox=settings.output / "mail_outbox",
    )


def check_recipient(to, cfg=None):
    cfg = cfg or config()
    to = to.strip().lower()
    if "@" not in to or len(to) > 254:
        raise MailError("받는 사람 메일 주소 형식이 올바르지 않습니다")
    if cfg["mode"] == "smtp" and not cfg["allowed"]:
        raise MailError("실제 발송 모드에서는 .env의 MAIL_ALLOWED_TO에 시험 수신 주소를 적어야 합니다")
    if cfg["allowed"] and to not in cfg["allowed"]:
        raise MailError(f"허용되지 않은 받는 사람입니다: {to} (MAIL_ALLOWED_TO 확인)")


def build(to, subject, body, attachment, file_name, cfg):
    msg = EmailMessage()
    msg["From"] = cfg["sender"]
    msg["To"] = to
    msg["Subject"] = subject
    msg["Date"] = formatdate(localtime=True)
    msg["Message-ID"] = make_msgid(domain="localhost")
    msg.set_content(body)
    if attachment:
        msg.add_attachment(attachment, maintype=XLSX[0], subtype=XLSX[1], filename=file_name)
    return msg


def send(to, subject, body, attachment=None, file_name="voc.xlsx"):
    """보내기. 성공하면 모드('smtp' 또는 'file')를 돌려주고, 실패하면 MailError."""
    cfg = config()
    check_recipient(to, cfg)
    msg = build(to, subject, body, attachment, file_name, cfg)
    if cfg["mode"] == "file":
        cfg["outbox"].mkdir(parents=True, exist_ok=True)
        path = cfg["outbox"] / f"{datetime.now():%Y%m%d_%H%M%S_%f}.eml"
        path.write_bytes(bytes(msg))
        return "file"
    try:
        with smtplib.SMTP(cfg["host"], cfg["port"], timeout=20) as smtp:
            if cfg["starttls"]:
                smtp.starttls()
            if cfg["user"]:
                smtp.login(cfg["user"], cfg["password"])
            smtp.send_message(msg)
    except (smtplib.SMTPException, OSError) as e:
        raise MailError(f"메일 서버 오류: {type(e).__name__}: {e}") from e
    return "smtp"
