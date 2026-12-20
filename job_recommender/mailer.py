"""Tiny outgoing-mail helper used for password-reset links.

* TESTING          -> message is appended to app.config["OUTBOX"] (used by the test-suite)
* MAIL_SERVER set  -> sent through SMTP (STARTTLS)
* otherwise        -> printed to the console and appended to instance/outbox.log (demo mode)

The reset link is never shown on a web page, so the site cannot be used to discover which
e-mail addresses have accounts.
"""
import smtplib
from datetime import datetime
from email.message import EmailMessage
from pathlib import Path

from flask import current_app

import config


def send_mail(to, subject, body):
    app = current_app
    try:
        import settings_service as ss
        from db import get_db
        if not ss.get(get_db(), "email_enabled"):
            return False              # the admin switched e-mail off; notifications stay in the app
    except Exception:
        pass
    if app.config.get("TESTING"):
        app.config.setdefault("OUTBOX", []).append({"to": to, "subject": subject, "body": body})
        return True
    try:
        if config.MAIL_SERVER:
            msg = EmailMessage()
            msg["From"], msg["To"], msg["Subject"] = config.MAIL_SENDER, to, subject
            msg.set_content(body)
            with smtplib.SMTP(config.MAIL_SERVER, config.MAIL_PORT, timeout=10) as smtp:
                smtp.starttls()
                if config.MAIL_USERNAME:
                    smtp.login(config.MAIL_USERNAME, config.MAIL_PASSWORD)
                smtp.send_message(msg)
        else:
            text = f"\n=== {datetime.now():%Y-%m-%d %H:%M:%S} | To: {to} | {subject}\n{body}\n"
            print(text)
            log = Path(app.config["DATABASE"]).parent / "outbox.log"
            log.parent.mkdir(parents=True, exist_ok=True)
            with open(log, "a", encoding="utf-8") as fh:
                fh.write(text)
        return True
    except Exception as exc:          # never leak mail errors to the visitor
        app.logger.error("Could not send e-mail to %s: %s", to, exc)
        return False
