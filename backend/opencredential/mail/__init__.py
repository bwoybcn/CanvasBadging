# SPDX-License-Identifier: AGPL-3.0-or-later
"""Sending email (product review recommendation 5).

Three ways to send, chosen by ``OC_MAIL_BACKEND``: ``off`` (nothing leaves; the default),
``file`` (each email is written to ``OC_MAIL_DIR`` as an .eml file, for development and tests)
and ``smtp`` (the university's mail relay). Only the standard library is used.

Every email is plain text, so it reads the same in any mail program and with a screen reader,
and carries ``Auto-Submitted`` (so auto-replies are not sent back) and a one-click
``List-Unsubscribe`` link (RFC 8058) for the kind of email it is.
"""

from __future__ import annotations

import smtplib
import ssl
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from email.message import EmailMessage
from email.utils import format_datetime, make_msgid
from pathlib import Path

from opencredential.logging import get_logger
from opencredential.settings import Settings

log = get_logger("mail")


class MailError(Exception):
    """The email could not be handed over. The caller keeps it to try again."""


@dataclass(frozen=True)
class Email:
    to: str
    subject: str
    text: str
    #: One-click unsubscribe address for this kind of email, if it has one.
    unsubscribe_url: str | None = None


def enabled(settings: Settings) -> bool:
    return settings.mail_backend != "off"


def build(settings: Settings, email: Email) -> EmailMessage:
    msg = EmailMessage()
    msg["From"] = settings.mail_from
    msg["To"] = email.to
    msg["Subject"] = email.subject
    msg["Date"] = format_datetime(datetime.now(UTC))
    domain = settings.mail_from.rsplit("@", 1)[-1].strip(" >") or "localhost"
    msg["Message-ID"] = make_msgid(domain=domain)
    msg["Auto-Submitted"] = "auto-generated"
    if settings.mail_reply_to:
        msg["Reply-To"] = settings.mail_reply_to
    if email.unsubscribe_url:
        msg["List-Unsubscribe"] = f"<{email.unsubscribe_url}>"
        msg["List-Unsubscribe-Post"] = "List-Unsubscribe=One-Click"
    msg.set_content(email.text)
    return msg


def send(settings: Settings, email: Email) -> bool:
    """Hand ``email`` over. ``False`` when email is switched off; :class:`MailError` on failure."""
    if settings.mail_backend == "off":
        return False
    msg = build(settings, email)
    if settings.mail_backend == "file":
        folder = Path(settings.mail_dir)
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / f"{datetime.now(UTC):%Y%m%dT%H%M%S%f}-{uuid.uuid4().hex[:8]}.eml"
        path.write_bytes(msg.as_bytes())
        return True
    try:
        _smtp(settings, msg)
    except (OSError, smtplib.SMTPException) as exc:
        # The reason goes to the log, never the address.
        log.warning("mail.send_failed", error=type(exc).__name__)
        raise MailError(type(exc).__name__) from exc
    return True


def _smtp(settings: Settings, msg: EmailMessage) -> None:
    assert settings.smtp_host
    timeout = settings.smtp_timeout_seconds
    context = ssl.create_default_context()
    client: smtplib.SMTP
    if settings.smtp_security == "tls":
        client = smtplib.SMTP_SSL(
            settings.smtp_host, settings.smtp_port, timeout=timeout, context=context
        )
    else:
        client = smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=timeout)
    with client:
        if settings.smtp_security == "starttls":
            client.starttls(context=context)
        if settings.smtp_username:
            password = settings.smtp_password.get_secret_value() if settings.smtp_password else ""
            client.login(settings.smtp_username, password)
        client.send_message(msg)
