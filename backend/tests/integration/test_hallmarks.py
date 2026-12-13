# SPDX-License-Identifier: AGPL-3.0-or-later
"""Liverpool Hallmarks (migration 0018) and Liverpool Advantage Award categories (0019): lists
beside graduate attributes.

It follows the same rules as graduate attributes (``test_graduate_attributes``): an institution
administrator keeps the list, the Liverpool pack installs it, authors tag badges from it, a
draft keeps its own copy, and issued badges carry hallmarks as Open Badges alignments with
their own target type. Badge lists and "My badges" carry the names so screens can group by them.
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from urllib.parse import urlsplit

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from opencredential.api.app import create_app
from opencredential.db import models as m
from opencredential.integrations import registry
from opencredential.issuance.schema import validate_achievement_credential
from opencredential.issuance.service import issue
from opencredential.settings import get_settings
from opencredential.signer_client import SignerClient
from opencredential.status import service as status_service
from tests.independent import verifier as independent
from tests.integration.test_sharing_and_export import (
    MODULE_RULES,
    _give_world_a_real_key,
    _share_id,
)
from tests.integration.world import COURSE_REF, build_world

LIST = "/api/v1/admin/hallmarks"
INSTALL = "/api/v1/admin/template-packs/liverpool/install"


@pytest.fixture(scope="module")
def signer(database: None, signer_available: bool) -> Iterator[SignerClient]:
    client = SignerClient(get_settings())
    yield client
    client.close()


@pytest.fixture
def client(database: None, tmp_path: Path) -> Iterator[TestClient]:
    settings = get_settings()
    settings.storage_dir = str(tmp_path / "assets")
    with TestClient(create_app(settings)) as c:
        yield c


def test_admins_keep_the_hallmark_list_apart_from_graduate_attributes(
    client: TestClient,
) -> None:
    w = build_world(client)
    assert w.get("admin", LIST).json() == []
    assert w.put("lecturer", LIST, {"hallmarks": [{"name": "Active learning"}]}).status_code == 403
    r = w.put("admin", LIST, {"hallmarks": [{"name": "Active learning"}]})
    assert r.status_code == 200, r.text
    assert r.json() == [{"key": "active-learning", "name": "Active learning"}]
    # The graduate attribute list is a different list.
    assert w.get("admin", "/api/v1/admin/graduate-attributes").json() == []
    r = w.put("admin", LIST, {"hallmarks": [{"name": "Active"}, {"name": "active"}]})
    assert r.status_code == 422
    assert r.json()["code"] == "HALLMARK_DUPLICATE"


def test_the_liverpool_pack_installs_the_hallmarks_and_templates_carry_them(
    client: TestClient,
) -> None:
    w = build_world(client)
    listed = w.get("admin", "/api/v1/admin/template-packs").json()
    assert listed[0]["hallmarks"] == [
        "Research-connected teaching",
        "Active learning",
        "Authentic assessment",
    ]
    added = w.post("admin", INSTALL, {}).json()
    assert [h["key"] for h in added["hallmarks"]] == [
        "research-connected",
        "active-learning",
        "authentic-assessment",
    ]
    catalogue = w.get("lecturer", "/api/v1/categories").json()
    assert [h["key"] for h in catalogue["hallmarks"]] == [
        "research-connected",
        "active-learning",
        "authentic-assessment",
    ]
    offered = w.get("lecturer", "/api/v1/templates", params={"course_id": w.course_id}).json()
    yii = next(t for t in offered if t["name"] == "Year in Industry")
    r = w.post(
        "lecturer",
        "/api/v1/achievements",
        {"issuer_id": str(w.issuer_id), "course_id": str(w.course_id), "template_id": yii["id"]},
    )
    assert r.status_code == 201, r.text
    assert [h["key"] for h in r.json()["working_version"]["hallmarks"]] == ["authentic-assessment"]

    # The badge list carries the names, for grouping.
    items = w.get("lecturer", "/api/v1/achievements").json()["items"]
    mine = next(i for i in items if i["id"] == r.json()["id"])
    assert mine["hallmark_names"] == ["Authentic assessment"]
    assert mine["attribute_names"] == ["Confidence", "Global Citizenship"]


def test_a_draft_refuses_an_unknown_hallmark_and_keeps_its_copy(client: TestClient) -> None:
    w = build_world(client)
    w.put("admin", LIST, {"hallmarks": [{"name": "Active learning"}]})
    r = w.post(
        "lecturer",
        "/api/v1/achievements",
        {
            "issuer_id": str(w.issuer_id),
            "course_id": str(w.course_id),
            "fields": {"hallmarks": ["not-on-the-list"]},
        },
    )
    assert r.status_code == 422
    assert r.json()["code"] == "HALLMARK_UNKNOWN"

    d = w.draft(MODULE_RULES, hallmarks=["active-learning"])
    w.put("admin", LIST, {"hallmarks": []})
    detail = w.get("lecturer", f"/api/v1/achievements/{d['id']}").json()
    assert [h["name"] for h in detail["working_version"]["hallmarks"]] == ["Active learning"]
    r = w.client.patch(
        f"/api/v1/achievements/{d['id']}",
        headers={**w.h("lecturer"), "if-match": detail["revision"]},
        json={"hallmarks": ["active-learning"], "graduate_attributes": []},
    )
    assert r.status_code == 200, r.text


def test_issued_badges_carry_hallmarks_and_my_badges_can_group_by_them(
    client: TestClient, signer: SignerClient
) -> None:
    w = build_world(client)
    _give_world_a_real_key(w, signer)
    assert w.post("admin", INSTALL, {}).status_code == 201
    with registry.override(w.lms):
        w.publish(
            MODULE_RULES,
            graduate_attributes=["confidence"],
            hallmarks=["active-learning"],
        )
        w.lms.complete_module(COURSE_REF, "lms-s1", "m1")
        assert w.sync_and_evaluate()["decisions"] == 1
    (decision,) = w.decisions()
    assert issue(w.iid, decision.id, signer=signer, settings=get_settings()).outcome == "issued"
    with w.db() as db:
        cred = db.scalar(select(m.Credential).where(m.Credential.user_id == w.users["s1"]))
        assert cred is not None and cred.status_list_id is not None
        status_service.publish(db, cred.status_list_id, signer, get_settings())
        cred_id = cred.id

    downloaded = w.get("s1", f"/api/v1/credentials/{cred_id}/export").json()
    assert validate_achievement_credential(downloaded) == []
    independent.verify(downloaded)
    alignment = downloaded["credentialSubject"]["achievement"]["alignment"]
    assert [(a["targetName"], a["targetType"]) for a in alignment] == [
        ("Confidence", "ext:GraduateAttribute"),
        ("Active learning", "ext:Hallmark"),
    ]

    mine = w.get("s1", "/api/v1/learners/me/credentials").json()
    assert mine[0]["attribute_names"] == ["Confidence"]
    assert mine[0]["hallmark_names"] == ["Active learning"]
    detail = w.get("s1", f"/api/v1/credentials/{cred_id}").json()
    assert [h["name"] for h in detail["hallmarks"]] == ["Active learning"]
    assert detail["skills"] == []

    url = w.put("s1", f"/api/v1/credentials/{cred_id}/share", {}).json()["share"]["url"]
    page = TestClient(client.app).get(f"/verify/{_share_id(url)}").text
    assert "<h2>Liverpool Hallmarks it reflects</h2>" in page
    assert "<li><strong>Active learning</strong>: Students learn by doing" in page
    assert urlsplit(url).path


CATEGORIES = "/api/v1/admin/award-categories"


def test_award_categories_are_a_third_list_and_templates_carry_them(client: TestClient) -> None:
    w = build_world(client)
    assert w.get("admin", CATEGORIES).json() == []
    r = w.put("admin", CATEGORIES, {"award_categories": [{"name": "Community"}]})
    assert r.status_code == 200, r.text
    assert r.json() == [{"key": "community", "name": "Community"}]
    assert w.get("admin", LIST).json() == []
    assert w.put("lecturer", CATEGORIES, {"award_categories": []}).status_code == 403

    added = w.post("admin", INSTALL, {}).json()
    # "Community" was already there, so the pack adds the other 13.
    assert len(added["award_categories"]) == 13
    offered = w.get("lecturer", "/api/v1/templates", params={"course_id": w.course_id}).json()
    yii = next(t for t in offered if t["name"] == "Year in Industry")
    r = w.post(
        "lecturer",
        "/api/v1/achievements",
        {"issuer_id": str(w.issuer_id), "course_id": str(w.course_id), "template_id": yii["id"]},
    )
    assert r.status_code == 201, r.text
    assert [c["name"] for c in r.json()["working_version"]["award_categories"]] == [
        "Industry Connected"
    ]
    items = w.get("lecturer", "/api/v1/achievements").json()["items"]
    assert next(i for i in items if i["id"] == r.json()["id"])["award_category_names"] == [
        "Industry Connected"
    ]
    r = w.post(
        "lecturer",
        "/api/v1/achievements",
        {
            "issuer_id": str(w.issuer_id),
            "course_id": str(w.course_id),
            "fields": {"award_categories": ["not-on-the-list"]},
        },
    )
    assert r.status_code == 422
    assert r.json()["code"] == "AWARD_CATEGORY_UNKNOWN"


def test_issued_badges_carry_award_categories(client: TestClient, signer: SignerClient) -> None:
    w = build_world(client)
    _give_world_a_real_key(w, signer)
    assert w.post("admin", INSTALL, {}).status_code == 201
    with registry.override(w.lms):
        w.publish(MODULE_RULES, award_categories=["community"])
        w.lms.complete_module(COURSE_REF, "lms-s1", "m1")
        assert w.sync_and_evaluate()["decisions"] == 1
    (decision,) = w.decisions()
    assert issue(w.iid, decision.id, signer=signer, settings=get_settings()).outcome == "issued"
    with w.db() as db:
        cred = db.scalar(select(m.Credential).where(m.Credential.user_id == w.users["s1"]))
        assert cred is not None and cred.status_list_id is not None
        status_service.publish(db, cred.status_list_id, signer, get_settings())
        cred_id = cred.id
    downloaded = w.get("s1", f"/api/v1/credentials/{cred_id}/export").json()
    assert validate_achievement_credential(downloaded) == []
    independent.verify(downloaded)
    alignment = downloaded["credentialSubject"]["achievement"]["alignment"]
    assert [(a["targetName"], a["targetType"]) for a in alignment] == [
        ("Community", "ext:AwardCategory")
    ]
    mine = w.get("s1", "/api/v1/learners/me/credentials").json()
    assert mine[0]["award_category_names"] == ["Community"]
    detail = w.get("s1", f"/api/v1/credentials/{cred_id}").json()
    assert [c["name"] for c in detail["award_categories"]] == ["Community"]
    assert detail["skills"] == [] and detail["hallmarks"] == []
    url = w.put("s1", f"/api/v1/credentials/{cred_id}/share", {}).json()["share"]["url"]
    page = TestClient(client.app).get(f"/verify/{_share_id(url)}").text
    assert "<h2>Liverpool Advantage Award categories</h2>" in page
