# SPDX-License-Identifier: AGPL-3.0-or-later
"""Keeping access to badges after leaving (product review recommendation 15, finding 12).

A student adds an address of their own, confirms it from the link sent there, and after their
Canvas account closes signs in with a link sent to it. Such a session sees only their own
badges, and erasure closes the way in.
"""

from __future__ import annotations

import email
import re
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import update

from opencredential import leavers
from opencredential.api.app import create_app
from opencredential.db import models as m
from opencredential.integrations import registry
from opencredential.settings import get_settings
from tests.integration.world import World, build_world

pytestmark = pytest.mark.db

PERSONAL = "sam.student@personal.example"
MINE = "/api/v1/learners/me/personal-email"


@pytest.fixture
def client(database: None, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    settings = get_settings()
    settings.storage_dir = str(tmp_path / "assets")
    monkeypatch.setattr(settings, "mail_backend", "file")
    monkeypatch.setattr(settings, "mail_dir", str(tmp_path / "mail"))
    monkeypatch.setattr(settings, "rate_limit_email_per_minute", 0)
    with TestClient(create_app(settings)) as c:
        yield c


@pytest.fixture
def world(client: TestClient) -> Iterator[World]:
    w = build_world(client)
    with registry.override(w.lms):
        yield w


def _mails() -> list[email.message.Message]:
    folder = Path(get_settings().mail_dir)
    return [email.message_from_bytes(p.read_bytes()) for p in sorted(folder.glob("*.eml"))]


def _code(msg: email.message.Message) -> str:
    payload = msg.get_payload(decode=True)
    assert isinstance(payload, bytes)
    found = re.search(r"#code=(\S+)", payload.decode())
    assert found
    return found.group(1)


def _add_and_confirm(world: World, who: str = "s1", address: str = PERSONAL) -> None:
    with world.db() as db:
        user = db.get(m.User, world.users[who])
        assert user is not None
        user.email = f"{who}@student.example.ac.uk"
    r = world.put(who, MINE, {"address": address})
    assert r.status_code == 202, r.text
    msg = _mails()[-1]
    assert msg["To"] == address
    assert "/app/confirm-email#code=" in msg.get_payload()  # type: ignore[operator]
    r = world.client.post("/api/v1/personal-email/confirm", json={"code": _code(msg)})
    assert r.status_code == 200 and r.json()["institution_name"] == "W5 Test University"


def _sign_in(world: World, address: str = PERSONAL) -> dict[str, Any]:
    with world.db() as db:
        slug = db.get(m.Institution, world.iid).slug  # type: ignore[union-attr]
    before = len(_mails())
    r = world.client.post("/api/v1/email-sign-in", json={"institution": slug, "address": address})
    assert r.status_code == 202, r.text
    mails = _mails()
    if len(mails) == before:
        return {"sent": False, "message": r.json()["message"]}
    r = world.client.post("/api/v1/email-sign-in/finish", json={"code": _code(mails[-1])})
    return {"sent": True, "message": None, "finish": r, "code": _code(mails[-1])}


def test_a_student_adds_an_address_of_their_own(world: World) -> None:
    assert world.get("s1", MINE).json()["confirmed"] is False
    _add_and_confirm(world)
    mine = world.get("s1", MINE).json()
    assert mine["confirmed"] is True and mine["address"] == PERSONAL
    assert mine["sign_in_page"].endswith(
        "/app/sign-in?institution=" + mine["sign_in_page"].split("=")[-1]
    )
    # Badge emails now go there, since the university address may close.
    assert world.get("s1", "/api/v1/learners/me/email").json()["address"] == PERSONAL

    # The university address is refused (it closes on leaving), and so is nonsense.
    assert world.put("s1", MINE, {"address": "s1@student.example.ac.uk"}).status_code == 422
    assert world.put("s1", MINE, {"address": "not an address"}).status_code == 422
    # A link works once.
    code = _code(_mails()[0])
    assert (
        world.client.post("/api/v1/personal-email/confirm", json={"code": code}).status_code == 404
    )


def test_after_leaving_a_student_signs_in_and_sees_only_their_badges(world: World) -> None:
    _add_and_confirm(world)
    out = _sign_in(world)
    assert out["sent"]
    r = out["finish"]
    assert r.status_code == 200, r.text
    h = {"authorization": f"Bearer {r.json()['token']}"}

    me = world.client.get("/api/v1/learners/me", headers=h).json()
    assert me["session_method"] == "email" and me["memberships"] == []
    assert me["is_student"] is True and me["is_staff"] is False
    assert world.client.get("/api/v1/learners/me/credentials", headers=h).status_code == 200
    # Nothing else: not course progress, not other people, not staff pages.
    for path in ("/api/v1/learners/me/achievements", "/api/v1/awards", "/api/v1/courses"):
        r = world.client.get(path, headers=h)
        assert r.status_code == 403 and r.json()["code"] == "EMAIL_SESSION_LIMITED", path
    # The link was used up.
    again = world.client.post("/api/v1/email-sign-in/finish", json={"code": out["code"]})
    assert again.status_code == 404


def test_unknown_addresses_get_the_same_answer_and_no_email(world: World) -> None:
    _add_and_confirm(world)
    known = _sign_in(world)
    unknown = _sign_in(world, "someone.else@personal.example")
    assert unknown["sent"] is False
    r = world.client.post(
        "/api/v1/email-sign-in", json={"institution": "no-such-place", "address": PERSONAL}
    )
    assert r.status_code == 202
    assert known["finish"].status_code == 200
    assert unknown["message"] == r.json()["message"]


def test_staff_signed_in_by_email_can_do_no_staff_work(world: World) -> None:
    _add_and_confirm(world, "lecturer", "lee@personal.example")
    r = _sign_in(world, "lee@personal.example")["finish"]
    h = {"authorization": f"Bearer {r.json()['token']}"}
    assert world.client.get("/api/v1/learners/me/todo", headers=h).json() == {"tasks": []}
    assert world.client.get("/api/v1/achievements", headers=h).status_code == 403
    assert world.client.post("/api/v1/awards/manual", headers=h, json={}).status_code == 403


def test_removing_the_address_or_erasure_closes_the_way_in(world: World) -> None:
    _add_and_confirm(world)
    with world.db() as db:
        slug = db.get(m.Institution, world.iid).slug  # type: ignore[union-attr]
    world.client.post("/api/v1/email-sign-in", json={"institution": slug, "address": PERSONAL})
    pending = _code(_mails()[-1])
    assert world.delete("s1", MINE).status_code == 200
    r = world.client.post("/api/v1/email-sign-in/finish", json={"code": pending})
    assert r.status_code == 404
    assert _sign_in(world)["sent"] is False

    _add_and_confirm(world)
    session = _sign_in(world)["finish"].json()["token"]
    r = world.post("admin", f"/api/v1/admin/people/{world.users['s1']}/erase", {"confirm": "ERASE"})
    assert r.status_code == 200, r.text
    assert r.json()["email_links_deleted"] >= 1
    h = {"authorization": f"Bearer {session}"}
    assert world.client.get("/api/v1/learners/me", headers=h).status_code == 401
    assert _sign_in(world)["sent"] is False


def test_links_expire(world: World) -> None:
    _add_and_confirm(world)
    with world.db() as db:
        slug = db.get(m.Institution, world.iid).slug  # type: ignore[union-attr]
    world.client.post("/api/v1/email-sign-in", json={"institution": slug, "address": PERSONAL})
    code = _code(_mails()[-1])
    with world.db() as db:
        db.execute(
            update(m.EmailCode)
            .where(m.EmailCode.user_id == world.users["s1"])
            .values(expires_at=datetime.now(UTC) - timedelta(minutes=1))
        )
    r = world.client.post("/api/v1/email-sign-in/finish", json={"code": code})
    assert r.status_code == 404


def test_only_a_few_links_an_hour(world: World) -> None:
    _add_and_confirm(world)
    sent = sum(1 for _ in range(leavers.PER_HOUR + 2) if _sign_in(world)["sent"])
    assert sent == leavers.PER_HOUR


def test_nothing_is_offered_while_email_is_off(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(get_settings(), "mail_backend", "off")
    assert world.get("s1", MINE).json()["available"] is False
    assert world.put("s1", MINE, {"address": PERSONAL}).status_code == 503
    assert world.client.get("/api/v1/email-sign-in/institutions").json() == []
