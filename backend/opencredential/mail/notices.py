# SPDX-License-Identifier: AGPL-3.0-or-later
"""Which emails go to whom, and what they say (product review recommendation 5).

Two kinds of email, each of which a person can switch off for themselves:

* **About your badges** (students): a badge was issued to you, or withdrawn. Queued in the
  outbox in the same transaction as the event (:func:`queue_badge`), then sent in batches by
  :func:`send_badge_emails`, one email per person for everything waiting.
* **Waiting for you** (staff): on weekday mornings, one email listing what the home page lists
  (:mod:`opencredential.worklist`), sent only when something arrived since the last one
  (:func:`send_staff_digests`).

What an email holds is kept to what the person needs to act: badge titles, the issuer's name
and the counts. Never a mark, a grade, another student's name, or a Canvas identifier. The
address is read from the user's record at the moment of sending, so an erased person (whose
address is cleared) is never emailed, even about something queued before the erasure.

An institution administrator can switch all email off (``email_notifications`` in the policy).
Demonstration institutions are never sent real email: only the ``file`` backend writes theirs.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import uuid
from datetime import UTC, datetime, timedelta
from typing import Literal
from urllib.parse import urlencode

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from opencredential import mail, worklist
from opencredential.authz import policy as authz
from opencredential.brand import PRODUCT_NAME
from opencredential.db.models import (
    AchievementVersion,
    Credential,
    CredentialStatus,
    EmailOutbox,
    Institution,
    Issuer,
    User,
)
from opencredential.logging import get_logger
from opencredential.settings import Settings

log = get_logger("mail.notices")

Topic = Literal["badges", "tasks"]
#: Most emails one run of a job sends for one institution; the next run sends the rest.
BATCH = 200
MENU_LABEL = "Badges"  # lti.config.DEFAULT_LABEL; quoted in the emails' directions
#: The column on ``users`` that holds each topic's choice.
TOPIC_COLUMN: dict[str, str] = {"badges": "email_badges", "tasks": "email_tasks"}


# ---- choices ------------------------------------------------------------------------------


def institution_allows(db: Session, institution_id: uuid.UUID) -> bool:
    return bool(authz.institution_policy(db, institution_id).get("email_notifications", True))


def _token(settings: Settings, institution_id: uuid.UUID, user_id: uuid.UUID, topic: str) -> str:
    key = settings.secret_key.get_secret_value().encode()
    msg = f"unsubscribe|{institution_id}|{user_id}|{topic}".encode()
    digest = hmac.new(key, msg, hashlib.sha256).digest()
    return base64.urlsafe_b64encode(digest).decode().rstrip("=")


def unsubscribe_url(settings: Settings, user: User, topic: Topic) -> str:
    query = urlencode(
        {
            "i": str(user.institution_id),
            "u": str(user.id),
            "topic": topic,
            "t": _token(settings, user.institution_id, user.id, topic),
        }
    )
    return f"{settings.public_base_url.rstrip('/')}/email/unsubscribe?{query}"


def check_unsubscribe(
    settings: Settings, institution_id: uuid.UUID, user_id: uuid.UUID, topic: str, token: str
) -> bool:
    if topic not in TOPIC_COLUMN:
        return False
    return hmac.compare_digest(_token(settings, institution_id, user_id, topic), token)


def set_choice(db: Session, user: User, topic: str, on: bool) -> None:
    setattr(user, TOPIC_COLUMN[topic], on)


# ---- queueing -----------------------------------------------------------------------------


def queue_badge(
    db: Session,
    cred: Credential,
    kind: Literal["badge_awarded", "badge_revoked"],
    settings: Settings,
    now: datetime | None = None,
) -> None:
    """Note that ``cred``'s holder is owed an email. Idempotent; never sends anything itself."""
    now = now or datetime.now(UTC)
    user = db.get(User, cred.user_id)
    if user is None or user.is_test_user or user.status != "active":
        return
    if kind == "badge_revoked":
        # Withdrawn before the "new badge" email went: send neither "you have it" nor, then,
        # a confusing "it was withdrawn" about a badge they never heard of.
        waiting = db.scalar(
            select(EmailOutbox).where(
                EmailOutbox.credential_id == cred.id,
                EmailOutbox.kind == "badge_awarded",
                EmailOutbox.status == "pending",
            )
        )
        if waiting is not None:
            waiting.status = "skipped"
            waiting.note = "withdrawn before the email was sent"
            return
    db.execute(
        insert(EmailOutbox)
        .values(
            id=uuid.uuid4(),
            institution_id=cred.institution_id,
            user_id=cred.user_id,
            kind=kind,
            credential_id=cred.id,
            status="pending",
            send_after=now + timedelta(minutes=settings.mail_batch_minutes),
            attempts=0,
        )
        .on_conflict_do_nothing(index_elements=["kind", "credential_id"])
    )


# ---- composing ----------------------------------------------------------------------------


def _footer(inst: Institution, unsubscribe: str, what: str) -> str:
    lines = ["", "--", f"{PRODUCT_NAME}, {inst.name}"]
    if inst.help_email or inst.help_url:
        lines.append(f"Questions about badges: {inst.help_email or inst.help_url}")
    lines.append(f"You get this email because {what}. To stop these emails: {unsubscribe}")
    return "\n".join(lines)


def _open_badges() -> str:
    return (
        f"Open any of your Canvas courses and choose {MENU_LABEL} in the course menu, then "
        "My badges."
    )


def badge_email(
    settings: Settings,
    inst: Institution,
    user: User,
    awarded: list[tuple[str, str]],
    revoked: list[tuple[str, str, str | None]],
) -> mail.Email:
    """``awarded``: (badge title, issuer name); ``revoked``: (title, issuer, reason)."""
    parts: list[str] = []
    if awarded:
        if len(awarded) == 1:
            title, issuer = awarded[0]
            subject = f"You have a new badge: {title}"
            parts.append(f"{issuer} has awarded you a badge:\n\n  {title}")
        else:
            subject = f"You have {len(awarded)} new badges"
            listed = "\n".join(f"  {t} ({i})" for t, i in awarded)
            parts.append(f"You have been awarded {len(awarded)} badges:\n\n{listed}")
        parts.append(
            "The badge is yours to keep. You can download its certificate and credential file, "
            "share it, or add it to LinkedIn. " + _open_badges()
        )
        if not (user.personal_email and user.personal_email_verified_at):
            parts.append(
                "Your badges stay yours after you leave. To keep signing in to them once your "
                "Canvas account closes, add an email address of your own under Keeping your "
                "badges."
            )
    if revoked:
        if not awarded:
            subject = (
                f"A badge has been withdrawn: {revoked[0][0]}"
                if len(revoked) == 1
                else f"{len(revoked)} of your badges have been withdrawn"
            )
        listed = "\n".join(
            f"  {t} ({i})" + (f"\n  Reason given: {r}" if r else "") for t, i, r in revoked
        )
        parts.append(
            "The university has withdrawn "
            + ("this badge" if len(revoked) == 1 else "these badges")
            + f":\n\n{listed}\n\nAnyone who checks "
            + ("it" if len(revoked) == 1 else "them")
            + " will now be told "
            + ("it is" if len(revoked) == 1 else "they are")
            + " no longer valid. If you think this is a mistake, ask the person who runs the "
            "badge, or the contact below."
        )
    text = (
        "Hello,\n\n"
        + "\n\n".join(parts)
        + "\n"
        + _footer(
            inst, unsubscribe_url(settings, user, "badges"), "you hold badges from the university"
        )
    )
    return mail.Email(
        to=address_of(user) or "",
        subject=subject,
        text=text,
        unsubscribe_url=unsubscribe_url(settings, user, "badges"),
    )


def tasks_email(
    settings: Settings, inst: Institution, user: User, tasks: list[worklist.Task]
) -> mail.Email:
    titles = [t.title for t in tasks]
    subject = "Badges: " + (
        titles[0] if len(titles) == 1 else ", ".join(titles[:-1]) + " and " + titles[-1]
    )
    lines = []
    for t in tasks:
        line = f"* {t.title}"
        if t.examples:
            line += f": {', '.join(t.examples)}" + (
                " and more" if t.count > len(t.examples) else ""
            )
        lines.append(line + f"\n  {t.detail}")
    text = (
        "Hello,\n\nThis is waiting for you in badges:\n\n"
        + "\n\n".join(lines)
        + f"\n\nOpen {MENU_LABEL} in the course menu of one of your Canvas courses. The home page "
        "lists the same things, each with a link to where it is done.\n"
        + _footer(inst, unsubscribe_url(settings, user, "tasks"), "you work on badges")
    )
    return mail.Email(
        to=address_of(user) or "",
        subject=subject,
        text=text,
        unsubscribe_url=unsubscribe_url(settings, user, "tasks"),
    )


def address_of(user: User) -> str | None:
    """Where this person's emails go: the address of their own they confirmed (recommendation
    15), which outlives their university account, or else the one Canvas gave."""
    if user.personal_email and user.personal_email_verified_at is not None:
        return user.personal_email
    return user.email


def _can_email(settings: Settings, inst: Institution, user: User | None) -> str | None:
    """Why this person cannot be emailed now, or ``None`` if they can."""
    if user is None or user.status != "active":
        return "the person's account is closed or erased"
    if not address_of(user):
        return "Canvas gave no email address for this person"
    if user.is_test_user:
        return "Canvas Test Student"
    if inst.is_demo and settings.mail_backend != "file":
        return "demonstration data is never emailed"
    return None


# ---- the jobs -----------------------------------------------------------------------------


def send_badge_emails(
    db: Session, settings: Settings, institution_id: uuid.UUID, now: datetime | None = None
) -> dict[str, int]:
    """Send what is due in one institution's outbox: one email per person."""
    now = now or datetime.now(UTC)
    counts = {"sent": 0, "skipped": 0, "failed": 0}
    if not mail.enabled(settings):
        return counts  # left pending: nothing is lost while email is off
    inst = db.get(Institution, institution_id)
    assert inst is not None
    due = list(
        db.scalars(
            select(EmailOutbox)
            .where(EmailOutbox.status == "pending", EmailOutbox.send_after <= now)
            .order_by(EmailOutbox.created_at)
            .limit(BATCH)
            .with_for_update(skip_locked=True)
        )
    )
    by_user: dict[uuid.UUID, list[EmailOutbox]] = {}
    for row in due:
        by_user.setdefault(row.user_id, []).append(row)
    allowed = institution_allows(db, institution_id)
    for user_id, rows in by_user.items():
        user = db.get(User, user_id)
        reason = _can_email(settings, inst, user)
        if reason is None and not allowed:
            reason = "the institution has switched email off"
        if reason is None and user is not None and not user.email_badges:
            reason = "the person switched these emails off"
        if reason is not None:
            for row in rows:
                row.status, row.note = "skipped", reason
            counts["skipped"] += len(rows)
            continue
        assert user is not None
        awarded: list[tuple[str, str]] = []
        revoked: list[tuple[str, str, str | None]] = []
        for row in rows:
            cred = db.get(Credential, row.credential_id)
            assert cred is not None
            version = db.get(AchievementVersion, cred.version_id)
            issuer = db.get(Issuer, cred.issuer_id)
            title = version.title if version else "Badge"
            issuer_name = issuer.name if issuer else inst.name
            if row.kind == "badge_awarded":
                awarded.append((title, issuer_name))
            else:
                status = db.scalar(
                    select(CredentialStatus).where(CredentialStatus.credential_id == cred.id)
                )
                revoked.append((title, issuer_name, status.reason_text if status else None))
        try:
            mail.send(settings, badge_email(settings, inst, user, awarded, revoked))
        except mail.MailError as exc:
            for row in rows:
                row.attempts += 1
                row.note = f"could not hand the email over ({exc})"
                # Try again on later runs; after five attempts an administrator has to look.
                row.status = "failed" if row.attempts >= 5 else "pending"
                row.send_after = now + timedelta(minutes=15 * row.attempts)
            counts["failed"] += len(rows)
            continue
        for row in rows:
            row.status, row.sent_at, row.note = "sent", now, None
        counts["sent"] += len(rows)
    if any(counts.values()):
        log.info("mail.badge_emails", institution_id=str(institution_id), **counts)
    return counts


def send_staff_digests(
    db: Session,
    settings: Settings,
    institution_id: uuid.UUID,
    now: datetime | None = None,
) -> dict[str, int]:
    """Email each member of staff the list of what is waiting for them, if something new arrived
    since the last such email."""
    now = now or datetime.now(UTC)
    counts = {"sent": 0, "nothing_new": 0, "skipped": 0, "failed": 0}
    if not mail.enabled(settings) or not institution_allows(db, institution_id):
        return counts
    inst = db.get(Institution, institution_id)
    assert inst is not None
    for user_id in worklist.user_ids_with_staff_roles(db):
        user = db.get(User, user_id)
        if _can_email(settings, inst, user) is not None or user is None or not user.email_tasks:
            counts["skipped"] += 1
            continue
        actor = authz.load_actor(db, user.id, institution_id)
        tasks = worklist.staff_tasks(db, actor, production=settings.is_production)
        since = user.tasks_emailed_at
        new = [
            t for t in tasks if t.newest_at is not None and (since is None or t.newest_at > since)
        ]
        if not new:
            counts["nothing_new"] += 1
            continue
        try:
            mail.send(settings, tasks_email(settings, inst, user, tasks))
        except mail.MailError:
            counts["failed"] += 1
            continue
        user.tasks_emailed_at = now
        counts["sent"] += 1
    log.info("mail.staff_digests", institution_id=str(institution_id), **counts)
    return counts
