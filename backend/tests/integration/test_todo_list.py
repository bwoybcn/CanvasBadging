# SPDX-License-Identifier: AGPL-3.0-or-later
"""The home page's to-do list (product review recommendation 6, whole-product finding 11).

``GET /api/v1/learners/me/todo`` tells each person what is waiting for them. Every count must
match the page it links to, so these tests check the count against that page's own list.
"""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from opencredential.api.app import create_app
from opencredential.integrations import registry
from opencredential.settings import get_settings
from tests.integration.world import COURSE_REF, World, build_world

pytestmark = pytest.mark.db

TODO = "/api/v1/learners/me/todo"
SCORE_RULES = {
    "mode": "ALL",
    "rules": [{"type": "assignment_score", "assignment_id": "a1", "threshold_percent": 70}],
}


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


def _tasks(world: World, who: str) -> dict[str, dict[str, Any]]:
    r = world.get(who, TODO)
    assert r.status_code == 200, r.text
    return {t["key"]: t for t in r.json()["tasks"]}


def _pass(world: World, *students: str) -> None:
    for s in students:
        world.lms.set_submission(
            COURSE_REF,
            f"lms-{s}",
            "a1",
            workflow_state="graded",
            score=18.0,
            posted_at=datetime.now(UTC),
        )
    world.sync_and_evaluate()


def test_awards_waiting_match_the_awards_page(world: World) -> None:
    world.sync()
    world.publish(SCORE_RULES, title="Essay Writing")
    _pass(world, "s1", "s2")

    task = _tasks(world, "lecturer")["awards_to_confirm"]
    waiting = world.get("lecturer", "/api/v1/awards").json()
    assert task["count"] == len(waiting) == 2
    assert task["title"] == "2 awards to confirm"
    assert task["to"] == "/awards"
    assert task["examples"] == ["Essay Writing"]
    assert task["oldest_at"] and task["newest_at"]

    # Someone with no role in the course sees nothing about it.
    assert _tasks(world, "outsider") == {}
    # Confirming the awards empties the line.
    ids = [w["id"] for w in waiting]
    world.post("lecturer", "/api/v1/awards/confirm-all", {"decision_ids": ids})
    assert "awards_to_confirm" not in _tasks(world, "lecturer")


def test_badges_waiting_for_review_and_sent_back(world: World) -> None:
    d = world.draft({"mode": "ALL", "rules": [{"type": "module_completed", "module_id": "m1"}]})
    assert world.post("lecturer", f"/api/v1/achievements/{d['id']}/submit").status_code == 200

    review = _tasks(world, "reviewer")["badges_to_review"]
    queue = world.get("reviewer", "/api/v1/achievements?review_queue=true").json()["items"]
    assert review["count"] == len(queue) == 1
    assert review["to"] == "/reviews"
    # The author cannot approve their own badge here, so it is not on their list.
    assert "badges_to_review" not in _tasks(world, "lecturer")

    r = world.post(
        "reviewer",
        f"/api/v1/achievements/{d['id']}/reject",
        {"comment": "Please name the module students complete."},
    )
    assert r.status_code == 200, r.text
    assert "badges_to_review" not in _tasks(world, "reviewer")
    back = _tasks(world, "lecturer")["badges_sent_back"]
    assert back["count"] == 1 and back["to"] == f"/badges/{d['id']}"


def test_a_student_sees_new_badges_and_nothing_for_staff(world: World) -> None:
    world.sync()
    world.publish(SCORE_RULES)
    _pass(world, "s1")
    assert _tasks(world, "s1") == {}  # waiting for a lecturer, not yet a badge

    with world.db() as db:
        from opencredential.db import models as m

        decision = db.query(m.AwardDecision).filter_by(user_id=world.users["s1"]).one()
        db.add(
            m.Credential(
                institution_id=world.iid,
                award_decision_id=decision.id,
                issuer_id=decision.issuer_id,
                version_id=decision.version_id,
                user_id=decision.user_id,
                credential_uri=f"urn:uuid:{decision.id}",
                status="issued",
                valid_from=datetime.now(UTC),
                issued_at=datetime.now(UTC),
                recipient_salt="salt",
                recipient_hash="hash",
            )
        )
    tasks = _tasks(world, "s1")
    assert list(tasks) == ["new_badges"]
    assert tasks["new_badges"]["count"] == 1
    assert tasks["new_badges"]["to"].startswith("/me/credentials/")


def test_an_institution_admin_is_told_setup_is_unfinished(world: World) -> None:
    task = _tasks(world, "admin")["setup_unfinished"]
    assert task["to"] == "/admin" and task["count"] >= 1
