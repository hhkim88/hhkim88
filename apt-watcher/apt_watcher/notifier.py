"""알림 채널: 콘솔(항상) + 텔레그램 + 이메일(설정 시)."""
from __future__ import annotations

import logging
import os
import smtplib
from email.mime.text import MIMEText

import requests

log = logging.getLogger(__name__)


def send_telegram(text: str) -> bool:
    token, chat_id = os.getenv("TELEGRAM_BOT_TOKEN"), os.getenv("TELEGRAM_CHAT_ID")
    if not (token and chat_id):
        return False
    ok = True
    for i in range(0, len(text), 3800):  # 텔레그램 메시지 길이 제한(4096) 대응
        r = requests.post(
            f"https://api.telegram.org/bot{token}/sendMessage",
            data={"chat_id": chat_id, "text": text[i:i + 3800], "disable_web_page_preview": "true"},
            timeout=15,
        )
        if r.status_code != 200:
            log.error("텔레그램 발송 실패: %s %s", r.status_code, r.text[:200])
            ok = False
    return ok


def send_email(subject: str, text: str) -> bool:
    host, user, pw, to = (os.getenv(k) for k in ("SMTP_HOST", "SMTP_USER", "SMTP_PASSWORD", "EMAIL_TO"))
    if not (host and user and pw and to):
        return False
    msg = MIMEText(text, _charset="utf-8")
    msg["Subject"], msg["From"], msg["To"] = subject, user, to
    try:
        with smtplib.SMTP(host, int(os.getenv("SMTP_PORT", "587")), timeout=20) as s:
            s.starttls()
            s.login(user, pw)
            s.sendmail(user, [t.strip() for t in to.split(",")], msg.as_string())
        return True
    except Exception as e:  # noqa: BLE001
        log.error("이메일 발송 실패: %s", e)
        return False


def notify(subject: str, text: str) -> None:
    print(f"\n===== {subject} =====\n{text}\n")
    sent = [name for name, ok in (("텔레그램", send_telegram(f"[{subject}]\n{text}")),
                                  ("이메일", send_email(subject, text))) if ok]
    if sent:
        log.info("알림 발송: %s", ", ".join(sent))
