# SPDX-License-Identifier: AGPL-3.0-or-later
"""Sending email: the SMTP hand-over, the headers every email carries, and the settings that
production refuses (product review recommendation 5)."""

from __future__ import annotations

import smtplib
from typing import Any

import pytest
from pydantic import ValidationError

from opencredential import mail
from opencredential.settings import Settings

STRONG = "s" * 48
PROD = {
    "env": "production",
    "secret_key": STRONG,
    "signer_shared_secret": STRONG,
    "token_encryption_key": STRONG,
}
EMAIL = mail.Email(
    to="student@example.ac.uk",
    subject="You have a new badge: Volunteering",
    text="Hello",
    unsubscribe_url="https://badges.example.ac.uk/email/unsubscribe?t=x",
)


class FakeSMTP:
    sent: list[Any] = []
    calls: list[str] = []

    def __init__(self, host: str, port: int, timeout: float, **kw: Any) -> None:
        FakeSMTP.calls.append(f"connect {host}:{port}")

    def __enter__(self) -> FakeSMTP:
        return self

    def __exit__(self, *exc: Any) -> None:
        FakeSMTP.calls.append("quit")

    def starttls(self, context: Any) -> None:
        FakeSMTP.calls.append("starttls")

    def login(self, user: str, password: str) -> None:
        FakeSMTP.calls.append(f"login {user}")

    def send_message(self, msg: Any) -> None:
        FakeSMTP.sent.append(msg)


@pytest.fixture(autouse=True)
def _fake(monkeypatch: pytest.MonkeyPatch) -> None:
    FakeSMTP.sent, FakeSMTP.calls = [], []
    monkeypatch.setattr(smtplib, "SMTP", FakeSMTP)
    monkeypatch.setattr(smtplib, "SMTP_SSL", FakeSMTP)


def test_off_sends_nothing() -> None:
    assert mail.send(Settings(env="test"), EMAIL) is False
    assert FakeSMTP.calls == []


def test_smtp_uses_starttls_and_signs_in() -> None:
    s = Settings(
        env="test",
        mail_backend="smtp",
        smtp_host="smtp.example.ac.uk",
        smtp_username="badges",
        smtp_password="pw",
        mail_from="Badges <badges@liverpool.example>",
        mail_reply_to="badges-help@liverpool.example",
    )
    assert mail.send(s, EMAIL) is True
    assert FakeSMTP.calls == ["connect smtp.example.ac.uk:587", "starttls", "login badges", "quit"]
    [msg] = FakeSMTP.sent
    assert msg["To"] == "student@example.ac.uk"
    assert msg["Reply-To"] == "badges-help@liverpool.example"
    assert msg["Auto-Submitted"] == "auto-generated"
    assert msg["List-Unsubscribe"] == f"<{EMAIL.unsubscribe_url}>"
    assert msg["Message-ID"].endswith("@liverpool.example>")


def test_a_failed_hand_over_is_reported_without_the_address(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def refuse(self: FakeSMTP, msg: Any) -> None:
        raise smtplib.SMTPRecipientsRefused({})

    monkeypatch.setattr(FakeSMTP, "send_message", refuse)
    s = Settings(env="test", mail_backend="smtp", smtp_host="smtp.example.ac.uk")
    with pytest.raises(mail.MailError) as exc:
        mail.send(s, EMAIL)
    assert "student@" not in str(exc.value)


@pytest.mark.parametrize(
    ("extra", "message"),
    [
        ({"mail_backend": "file"}, "OC_MAIL_BACKEND=file"),
        ({"mail_backend": "smtp", "mail_from": "x@uni.example"}, "needs OC_SMTP_HOST"),
        ({"mail_backend": "smtp", "smtp_host": "smtp.uni.example"}, "placeholder address"),
        (
            {
                "mail_backend": "smtp",
                "smtp_host": "smtp.uni.example",
                "mail_from": "x@uni.example",
                "smtp_security": "none",
            },
            "OC_SMTP_SECURITY=none",
        ),
    ],
)
def test_production_refuses_unsafe_mail_settings(extra: dict[str, str], message: str) -> None:
    with pytest.raises(ValidationError, match=message):
        Settings(**PROD, **extra)  # type: ignore[arg-type]


def test_production_accepts_a_real_relay() -> None:
    s = Settings(
        **PROD,  # type: ignore[arg-type]
        mail_backend="smtp",
        smtp_host="smtp.uni.example",
        mail_from="Badges <badges@uni.example>",
    )
    assert mail.enabled(s)
