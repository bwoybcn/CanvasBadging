# SPDX-License-Identifier: AGPL-3.0-or-later
"""Email to students about their badges and to staff about work waiting (product review
recommendation 5, whole-product finding 11).

Emails are written to a folder (``OC_MAIL_BACKEND=file``) and read back, so each test checks
the email a person would receive: who it goes to, what it says, and that it goes once.
"""

from __future__ import annotations

import email
import uuid
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from email.message import Message
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from opencredential.api.app import create_app
from opencredential.db import models as m
from opencredential.integrations import registry
from opencredential.mail import notices
from opencredential.settings import Settings, get_settings
from tests.integration.test_governance import _authorised_issuer, _issue_to, _manual_badge
from tests.integration.world import COURSE_REF, World, build_world

pytestmark = pytest.mark.db

LATER = timedelta(minutes=30)


@pytest.fixture
def client(database: None, tmp_path: Path) -> Iterator[TestClient]:
    settings = get_settings()
    settings.storage_dir = str(tmp_path / "assets")
    with TestClient(create_app(settings)) as c:
        yield c


@pytest.fixture
def world(client: TestClient) -> Iterator[World]:
    w = build_world(client)
    with registry.override(w.lms):
        yield w


@pytest.fixture
def mailer(tmp_path: Path) -> Settings:
    return get_settings().model_copy(
        update={"mail_backend": "file", "mail_dir": str(tmp_path / "mail")}
    )


def _sent(settings: Settings) -> list[Message]:
    folder = Path(settings.mail_dir)
    if not folder.exists():
        return []
    return [email.message_from_bytes(p.read_bytes()) for p in sorted(folder.glob("*.eml"))]


def _body(msg: Message) -> str:
    payload = msg.get_payload(decode=True)
    assert isinstance(payload, bytes)
    return payload.decode()


def _send_badges(world: World, settings: Settings) -> dict[str, int]:
    with world.db() as db:
        return notices.send_badge_emails(db, settings, world.iid, now=datetime.now(UTC) + LATER)


def _digest(world: World, settings: Settings, now: datetime | None = None) -> dict[str, int]:
    with world.db() as db:
        return notices.send_staff_digests(db, settings, world.iid, now=now)


def _outbox(world: World, user: str) -> list[m.EmailOutbox]:
    with world.db() as db:
        rows = db.scalars(
            select(m.EmailOutbox).where(m.EmailOutbox.user_id == world.users[user])
        ).all()
        db.expunge_all()
        return list(rows)


def _badge(world: World) -> tuple[str, str]:
    issuer_id = _authorised_issuer(world)
    definition_id = _manual_badge(world, issuer_id)
    return definition_id, _issue_to(world, definition_id, "s1")


def test_a_new_badge_is_emailed_once_after_a_short_wait(
    world: World, mailer: Settings, signer_available: bool
) -> None:
    _, cred_id = _badge(world)
    [row] = _outbox(world, "s1")
    assert (row.kind, row.status, str(row.credential_id)) == ("badge_awarded", "pending", cred_id)

    # Not yet: emails wait so that awards made together arrive as one email.
    with world.db() as db:
        assert notices.send_badge_emails(db, mailer, world.iid)["sent"] == 0
    assert _send_badges(world, mailer)["sent"] == 1
    [msg] = _sent(mailer)
    assert msg["To"] == "s1@student.example.ac.uk"
    assert msg["Subject"] == "You have a new badge: Seminar Participation"
    assert msg["Auto-Submitted"] == "auto-generated"
    assert msg["List-Unsubscribe-Post"] == "List-Unsubscribe=One-Click"
    body = _body(msg)
    assert "Library Skills Centre has awarded you a badge" in body
    assert "choose Badges in the course menu" in body
    # Nothing beyond what the student needs: no marks, no other students.
    for other in ("S2", "S3", "Lecturer"):
        assert other not in body

    # Running again sends nothing more.
    assert _send_badges(world, mailer) == {"sent": 0, "skipped": 0, "failed": 0}
    assert len(_sent(mailer)) == 1


def test_a_withdrawn_badge_is_emailed_with_its_reason(
    world: World, mailer: Settings, signer_available: bool
) -> None:
    _, cred_id = _badge(world)
    _send_badges(world, mailer)
    r = world.post(
        "admin",
        f"/api/v1/credentials/{cred_id}/revoke",
        {"reason_code": "issued_in_error", "reason_text": "Awarded for the wrong seminar series"},
    )
    assert r.status_code == 200, r.text
    assert _send_badges(world, mailer)["sent"] == 1
    msg = _sent(mailer)[-1]
    assert msg["Subject"] == "A badge has been withdrawn: Seminar Participation"
    assert "Reason given: Awarded for the wrong seminar series" in _body(msg)


def test_withdrawn_before_the_email_went_sends_nothing(
    world: World, mailer: Settings, signer_available: bool
) -> None:
    _, cred_id = _badge(world)
    world.post(
        "admin",
        f"/api/v1/credentials/{cred_id}/revoke",
        {"reason_code": "issued_in_error", "reason_text": "Wrong student"},
    )
    assert _send_badges(world, mailer)["sent"] == 0
    assert _sent(mailer) == []
    assert [r.status for r in _outbox(world, "s1")] == ["skipped"]


def test_a_student_can_switch_badge_emails_off_in_the_app_or_from_the_email(
    world: World, mailer: Settings, signer_available: bool
) -> None:
    choices = world.get("s1", "/api/v1/learners/me/email").json()
    assert choices["badges"] is True and choices["offer_tasks"] is False

    r = world.put("s1", "/api/v1/learners/me/email", {"badges": False})
    assert r.status_code == 200 and r.json()["badges"] is False
    _badge(world)
    assert _send_badges(world, mailer) == {"sent": 0, "skipped": 1, "failed": 0}
    assert _outbox(world, "s1")[0].note == "the person switched these emails off"

    # On again, then off with the link at the foot of an email.
    world.put("s1", "/api/v1/learners/me/email", {"badges": True})
    with world.db() as db:
        user = db.get(m.User, world.users["s1"])
        assert user is not None
        link = urlparse(notices.unsubscribe_url(mailer, user, "badges"))
    q = {k: v[0] for k, v in parse_qs(link.query).items()}
    page = world.client.get(link.path, params=q)
    assert page.status_code == 200 and "<form" in page.text
    # Opening the link changes nothing; a scanner following links must not unsubscribe anyone.
    assert world.get("s1", "/api/v1/learners/me/email").json()["badges"] is True
    forged = world.client.post(link.path, params={**q, "u": str(world.users["s2"])})
    assert forged.status_code == 404
    assert world.client.post(link.path, params=q).status_code == 200
    assert world.get("s1", "/api/v1/learners/me/email").json()["badges"] is False


def _awaiting(world: World, student: str) -> None:
    world.lms.set_submission(
        COURSE_REF,
        f"lms-{student}",
        "a1",
        workflow_state="graded",
        score=18.0,
        posted_at=datetime.now(UTC),
    )
    world.sync_and_evaluate()


def test_staff_get_one_email_when_new_work_is_waiting(world: World, mailer: Settings) -> None:
    with world.db() as db:
        lecturer = db.get(m.User, world.users["lecturer"])
        assert lecturer is not None
        lecturer.email = "lecturer@example.ac.uk"
    world.sync()
    world.publish(
        {
            "mode": "ALL",
            "rules": [{"type": "assignment_score", "assignment_id": "a1", "threshold_percent": 70}],
        },
        title="Essay Writing",
    )
    _awaiting(world, "s1")

    assert _digest(world, mailer)["sent"] == 1
    [msg] = _sent(mailer)
    assert msg["To"] == "lecturer@example.ac.uk"
    assert msg["Subject"] == "Badges: 1 award to confirm"
    assert "Essay Writing" in _body(msg)

    # The same list the next morning is not sent again.
    assert _digest(world, mailer)["sent"] == 0
    # New work is.
    _awaiting(world, "s2")
    assert _digest(world, mailer, now=datetime.now(UTC) + LATER)["sent"] == 1
    assert _sent(mailer)[-1]["Subject"] == "Badges: 2 awards to confirm"

    # Switched off by the person, or by the institution: nothing.
    _awaiting(world, "s3")
    world.put("lecturer", "/api/v1/learners/me/email", {"tasks": False})
    assert _digest(world, mailer)["sent"] == 0
    world.put("lecturer", "/api/v1/learners/me/email", {"tasks": True})
    r = world.patch("admin", "/api/v1/institutions/current/policy", {"email_notifications": False})
    assert r.status_code == 200 and r.json()["email_notifications"] is False
    assert _digest(world, mailer)["sent"] == 0
    assert world.get("lecturer", "/api/v1/learners/me/email").json()["service_on"] is False


def test_erasure_stops_emails_already_waiting(
    world: World, mailer: Settings, signer_available: bool
) -> None:
    _badge(world)
    r = world.post("admin", f"/api/v1/admin/people/{world.users['s1']}/erase", {"confirm": "ERASE"})
    assert r.status_code == 200, r.text
    assert r.json()["emails_cancelled"] == 1
    assert _send_badges(world, mailer)["sent"] == 0
    assert _sent(mailer) == []


def test_nothing_is_sent_while_email_is_off(world: World, signer_available: bool) -> None:
    _badge(world)
    off = get_settings().model_copy(update={"mail_backend": "off"})
    assert _send_badges(world, off) == {"sent": 0, "skipped": 0, "failed": 0}
    # Kept, not lost: it goes once email is switched on.
    assert [r.status for r in _outbox(world, "s1")] == ["pending"]


def test_unknown_unsubscribe_links_are_refused(client: TestClient) -> None:
    q = {"i": str(uuid.uuid4()), "u": str(uuid.uuid4()), "topic": "badges", "t": "nope"}
    assert client.get("/email/unsubscribe", params=q).status_code == 404
    assert client.post("/email/unsubscribe", params={**q, "topic": "other"}).status_code == 404
