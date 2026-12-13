# SPDX-License-Identifier: AGPL-3.0-or-later
"""Keeping access to badges after leaving (product review recommendation 15, finding 12).

Students reach Badges through Canvas, so the day their Canvas account closes they lose the way
in, although their badges stay valid. This lets a student add an address of their own while
they are still here, confirmed by a link sent to it. After they leave, they ask for a sign-in
link at that address and open their badges with it.

A session made this way is an **email session** (``method = "email"``). It reaches only the
student's own badges (see ``EMAIL_SESSION_ROUTES`` in ``api.deps``) and holds no role, so a
member of staff who signs in this way can do no staff work.

Links are single use, short-lived (15 minutes to sign in, a day to confirm an address) and
stored only as digests. Asking for a sign-in link always gets the same answer, whether or not
the address is known, so nobody can find out who has an account. At most a few links go to one
person an hour. Erasure clears the address and every link, so an erased person cannot come back
this way.
"""

from __future__ import annotations

import hashlib
import re
import secrets
import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from opencredential import mail
from opencredential.brand import PRODUCT_NAME
from opencredential.db.models import EmailCode, Institution, User
from opencredential.db.session import tenant_session
from opencredential.errors import Conflict, Invalid
from opencredential.logging import get_logger
from opencredential.settings import Settings

log = get_logger("leavers")

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
CONFIRM_FOR = timedelta(hours=24)
SIGN_IN_FOR = timedelta(minutes=15)
#: Links one person may be sent in an hour, of each kind.
PER_HOUR = 5


class Unavailable(Exception):
    """Email is not switched on here, so no link can be sent."""


class BadCode(Exception):
    """The link is unknown, used, expired or no longer matches the account."""


def _digest(code: str) -> str:
    return hashlib.sha256(code.encode()).hexdigest()


def _new_code(institution_id: uuid.UUID) -> str:
    # The institution comes first so the link can be checked inside its tenant.
    return f"{institution_id.hex}.{secrets.token_urlsafe(32)}"


def _institution_of(code: str) -> uuid.UUID:
    try:
        return uuid.UUID(hex=code.split(".", 1)[0])
    except ValueError as exc:
        raise BadCode from exc


def _can_send(settings: Settings, inst: Institution) -> bool:
    if not mail.enabled(settings):
        return False
    # Demonstration data never reaches a real mailbox.
    return not inst.is_demo or settings.mail_backend == "file"


def available(settings: Settings, inst: Institution) -> bool:
    return _can_send(settings, inst)


def _throttled(db: Session, user_id: uuid.UUID, purpose: str, now: datetime) -> bool:
    recent = db.scalar(
        select(func.count())
        .select_from(EmailCode)
        .where(
            EmailCode.user_id == user_id,
            EmailCode.purpose == purpose,
            EmailCode.created_at > now - timedelta(hours=1),
        )
    )
    return int(recent or 0) >= PER_HOUR


def _issue(
    db: Session, user: User, purpose: str, address: str, lifetime: timedelta, now: datetime
) -> str:
    code = _new_code(user.institution_id)
    db.add(
        EmailCode(
            institution_id=user.institution_id,
            user_id=user.id,
            purpose=purpose,
            email=address,
            code_digest=_digest(code),
            expires_at=now + lifetime,
        )
    )
    db.flush()
    return code


def _app_link(settings: Settings, page: str, code: str) -> str:
    # The code travels in the fragment, which browsers never send to a server or a log.
    return f"{settings.public_base_url.rstrip('/')}/app/{page}#code={code}"


def sign_in_page(settings: Settings, inst: Institution) -> str:
    return f"{settings.public_base_url.rstrip('/')}/app/sign-in?institution={inst.slug}"


def normalise(address: str) -> str:
    address = (address or "").strip()
    if len(address) > 254 or not EMAIL_RE.match(address):
        raise Invalid("EMAIL_INVALID", "Enter an email address such as name@example.com.")
    return address


# ---- adding an address of your own ---------------------------------------------------------


def request_confirmation(
    db: Session, settings: Settings, user: User, address: str, now: datetime | None = None
) -> None:
    """Send a link to ``address`` that adds it to ``user`` once opened."""
    now = now or datetime.now(UTC)
    address = normalise(address)
    inst = db.get(Institution, user.institution_id)
    assert inst is not None
    if not _can_send(settings, inst):
        raise Unavailable
    if user.email and user.email.casefold() == address.casefold():
        raise Invalid(
            "EMAIL_IS_UNIVERSITY",
            "That is the address Canvas has for you, which may close when you leave. Use an "
            "address of your own.",
        )
    if _throttled(db, user.id, "confirm", now):
        raise Conflict("TOO_MANY_LINKS", "Several links were sent in the last hour. Try later.")
    code = _issue(db, user, "confirm", address, CONFIRM_FOR, now)
    mail.send(
        settings,
        mail.Email(
            to=address,
            subject=f"Confirm your email address for {PRODUCT_NAME}",
            text=(
                "Hello,\n\n"
                f"You asked to keep access to your badges from {inst.name} after you leave. "
                "Open this link to confirm that this address is yours. It works once, for 24 "
                f"hours:\n\n{_app_link(settings, 'confirm-email', code)}\n\n"
                "If you did not ask for this, ignore this email and nothing changes.\n\n--\n"
                f"{PRODUCT_NAME}, {inst.name}"
            ),
        ),
    )


def confirm(settings: Settings, code: str, now: datetime | None = None) -> str:
    """Open a confirmation link. Returns the institution's name. Raises :class:`BadCode`."""
    now = now or datetime.now(UTC)
    iid = _institution_of(code)
    with tenant_session(iid) as db:
        row = _usable(db, code, "confirm", now)
        user = db.get(User, row.user_id)
        if user is None or user.status != "active":
            raise BadCode
        taken = db.scalar(
            select(User.id).where(
                User.id != user.id,
                User.status == "active",
                User.personal_email_verified_at.is_not(None),
                func.lower(User.personal_email) == row.email.casefold(),
            )
        )
        if taken is not None:
            # Another account here already uses it. Say nothing about whose.
            raise BadCode
        user.personal_email = row.email
        user.personal_email_verified_at = now
        row.used_at = now
        inst = db.get(Institution, iid)
        assert inst is not None
        return inst.name


def remove(db: Session, user: User) -> None:
    user.personal_email = None
    user.personal_email_verified_at = None
    db.execute(delete(EmailCode).where(EmailCode.user_id == user.id))


# ---- signing in with it -------------------------------------------------------------------


def start_sign_in(
    settings: Settings, institution_slug: str, address: str, now: datetime | None = None
) -> None:
    """Send a sign-in link if ``address`` is someone's confirmed address here. Says nothing
    either way, and never raises for an unknown address."""
    now = now or datetime.now(UTC)
    address = normalise(address)
    with tenant_session(None) as db:
        iid = db.scalar(
            select(Institution.id).where(
                Institution.slug == institution_slug, Institution.status == "active"
            )
        )
    if iid is None:
        return
    with tenant_session(iid) as db:
        inst = db.get(Institution, iid)
        assert inst is not None
        if not _can_send(settings, inst):
            raise Unavailable
        user = db.scalar(
            select(User).where(
                User.status == "active",
                User.personal_email_verified_at.is_not(None),
                func.lower(User.personal_email) == address.casefold(),
            )
        )
        if user is None or user.personal_email is None or _throttled(db, user.id, "sign_in", now):
            return
        code = _issue(db, user, "sign_in", user.personal_email, SIGN_IN_FOR, now)
        try:
            mail.send(
                settings,
                mail.Email(
                    to=user.personal_email,
                    subject=f"Your link to sign in to {PRODUCT_NAME}",
                    text=(
                        "Hello,\n\n"
                        f"Open this link to see your badges from {inst.name}. It works once, "
                        f"for 15 minutes:\n\n{_app_link(settings, 'email-sign-in', code)}\n\n"
                        "If you did not ask for it, ignore this email: nobody can use the link "
                        "without reading it here.\n\n--\n"
                        f"{PRODUCT_NAME}, {inst.name}"
                    ),
                ),
            )
        except mail.MailError:
            # Same answer as for an unknown address; the log has the failure.
            log.warning("leavers.sign_in_mail_failed")


def finish_sign_in(
    settings: Settings, code: str, now: datetime | None = None
) -> tuple[uuid.UUID, uuid.UUID]:
    """Use a sign-in link. Returns ``(user_id, institution_id)``. Raises :class:`BadCode`."""
    now = now or datetime.now(UTC)
    iid = _institution_of(code)
    with tenant_session(iid) as db:
        row = _usable(db, code, "sign_in", now)
        user = db.get(User, row.user_id)
        # The address must still be theirs: removing it, or erasure, ends the way in.
        if (
            user is None
            or user.status != "active"
            or user.personal_email_verified_at is None
            or (user.personal_email or "").casefold() != row.email.casefold()
        ):
            raise BadCode
        row.used_at = now
        return user.id, iid


def _usable(db: Session, code: str, purpose: str, now: datetime) -> EmailCode:
    row = db.scalar(
        select(EmailCode).where(EmailCode.code_digest == _digest(code)).with_for_update()
    )
    if row is None or row.purpose != purpose or row.used_at is not None or row.expires_at < now:
        raise BadCode
    return row
