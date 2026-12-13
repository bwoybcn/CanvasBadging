# SPDX-License-Identifier: AGPL-3.0-or-later
"""What is waiting for one person (product review recommendation 6, whole-product finding 11).

The home page used to show a person's roles. Staff had to know to open the awards page or the
review queue to find out whether anything needed them. This module answers "what is waiting
for me?" in one place, from the same permission rules the pages themselves use, so a count on
the home page always matches what the linked page shows. The email digest for staff reads the
same list, so the email and the home page never disagree.

Each item names a page to go to (``to``, a path inside the app) and how long the oldest thing
has waited. Nothing here changes data.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from opencredential.authoring import service as authoring
from opencredential.authz import policy as authz
from opencredential.credentials.state import state_sql
from opencredential.db.models import (
    AchievementDefinition,
    AchievementVersion,
    AwardDecision,
    AwardRule,
    AwardRuleSet,
    Credential,
    CredentialStatus,
    DefinitionReview,
)

#: A badge counts as new on a student's home page for this long after it is issued.
NEW_BADGE_DAYS = 30
#: Most rows read for one item. The count says "50 or more" past this, and the page linked
#: shows the rest; the home page never loads a whole institution's backlog.
CAP = 50


@dataclass
class Task:
    #: Stable name of the kind of task: the screens and the email choose wording by it.
    key: str
    #: One line saying what is waiting, already counted ("3 awards to confirm").
    title: str
    #: What to do about it, in a sentence.
    detail: str
    count: int
    #: Page in the app where it is done.
    to: str
    #: When the oldest thing in this item started waiting, and the newest.
    oldest_at: datetime | None = None
    newest_at: datetime | None = None
    #: Names of what is waiting (badge titles), at most a few, to make the line concrete.
    examples: list[str] = field(default_factory=list)


def _plural(n: int, one: str, many: str) -> str:
    shown = f"{CAP} or more" if n >= CAP else str(n)
    return f"{shown} {one if n == 1 else many}"


def _title_of(db: Session, definition: AchievementDefinition) -> str:
    return authoring.working_version(db, definition).title


def awards_to_confirm(db: Session, actor: authz.Actor) -> Task | None:
    """Awards waiting for a member of staff to confirm, on badges this person may award."""
    q = (
        select(
            AchievementDefinition,
            func.count(AwardDecision.id),
            func.min(AwardDecision.decided_at),
            func.max(AwardDecision.decided_at),
        )
        .join(AchievementVersion, AchievementVersion.definition_id == AchievementDefinition.id)
        .join(AwardDecision, AwardDecision.version_id == AchievementVersion.id)
        .where(AwardDecision.status == "awaiting_confirmation")
        .group_by(AchievementDefinition.id)
        .order_by(func.min(AwardDecision.decided_at))
        .limit(CAP)
    )
    scope = authz.award_list_scope(db, actor)
    if scope is not None:
        q = q.where(scope)
    count, oldest, newest, names = 0, None, None, []
    for definition, n, first, last in db.execute(q):
        # The same safety net as the awards list itself.
        if not authz.can_award_definition(db, actor, definition):
            continue
        count += n
        oldest = first if oldest is None else min(oldest, first)
        newest = last if newest is None else max(newest, last)
        names.append(_title_of(db, definition))
    if not count:
        return None
    return Task(
        key="awards_to_confirm",
        title=_plural(count, "award to confirm", "awards to confirm"),
        detail="Students have met a badge's requirements. Check and confirm the awards so "
        "the badges are issued.",
        count=count,
        to="/awards",
        oldest_at=oldest,
        newest_at=newest,
        examples=names[:3],
    )


def badges_to_review(db: Session, actor: authz.Actor) -> Task | None:
    """Badges in review that this person may approve (the Review queue's own rule)."""
    policy = authz.institution_policy(db, actor.institution_id)
    if not authz.may_review_some(actor, policy) and not actor.is_inst_admin:
        return None
    found: list[tuple[AchievementDefinition, datetime]] = []
    for d in db.scalars(
        select(AchievementDefinition)
        .where(AchievementDefinition.state == "in_review")
        .order_by(AchievementDefinition.updated_at)
        .limit(CAP * 3)
    ):
        if not authz.can_review(db, actor, d, policy):
            continue
        if d.owner_user_id == actor.user_id and not authz.may_approve_own(db, d):
            continue
        found.append((d, d.updated_at))
        if len(found) >= CAP:
            break
    if not found:
        return None
    return Task(
        key="badges_to_review",
        title=_plural(len(found), "badge to review", "badges to review"),
        detail="A colleague has sent a badge for review. Approve it or say what needs to change.",
        count=len(found),
        to="/reviews",
        oldest_at=min(t for _, t in found),
        newest_at=max(t for _, t in found),
        examples=[_title_of(db, d) for d, _ in found[:3]],
    )


def badges_sent_back(db: Session, actor: authz.Actor) -> Task | None:
    """This person's own drafts that a reviewer sent back with changes to make."""
    found: list[tuple[AchievementDefinition, datetime]] = []
    for d in db.scalars(
        select(AchievementDefinition)
        .where(
            AchievementDefinition.owner_user_id == actor.user_id,
            AchievementDefinition.state == "draft",
        )
        .order_by(AchievementDefinition.updated_at)
        .limit(CAP * 3)
    ):
        v = authoring.working_version(db, d)
        last = db.execute(
            select(DefinitionReview.decision, DefinitionReview.created_at)
            .where(DefinitionReview.version_id == v.id)
            .order_by(DefinitionReview.created_at.desc())
            .limit(1)
        ).first()
        if last is not None and last[0] == "reject":
            found.append((d, last[1]))
        if len(found) >= CAP:
            break
    if not found:
        return None
    first = found[0][0]
    return Task(
        key="badges_sent_back",
        title=_plural(len(found), "badge sent back to you", "badges sent back to you"),
        detail="A reviewer asked for changes. Open the badge to read what they said, change it "
        "and send it for review again.",
        count=len(found),
        to=f"/badges/{first.id}" if len(found) == 1 else "/badges",
        oldest_at=min(t for _, t in found),
        newest_at=max(t for _, t in found),
        examples=[_title_of(db, d) for d, _ in found[:3]],
    )


def requirements_to_fix(db: Session, actor: authz.Actor) -> Task | None:
    """Live badges whose Canvas module or assignment has gone or changed, so nobody can earn
    them until the requirement is chosen again."""
    rows = db.execute(
        select(AchievementDefinition, func.max(AchievementDefinition.updated_at))
        .join(AwardRuleSet, AwardRuleSet.version_id == AchievementDefinition.current_version_id)
        .join(AwardRule, AwardRule.rule_set_id == AwardRuleSet.id)
        .where(
            AwardRule.source_status != "ok",
            AchievementDefinition.state.in_(("published", "approved")),
        )
        .group_by(AchievementDefinition.id)
        .limit(CAP * 3)
    ).all()
    found = [d for d, _ in rows if authz.can_edit_definition(db, actor, d)][:CAP]
    if not found:
        return None
    return Task(
        key="requirements_to_fix",
        title=_plural(
            len(found),
            "badge needs its requirements checked",
            "badges need their requirements checked",
        ),
        detail="A Canvas module or assignment that a badge depends on was deleted or changed, so "
        "students cannot earn it. Open the badge and choose the requirement again.",
        count=len(found),
        to=f"/badges/{found[0].id}" if len(found) == 1 else "/badges",
        examples=[_title_of(db, d) for d in found[:3]],
    )


def new_badges(db: Session, actor: authz.Actor, now: datetime | None = None) -> Task | None:
    """Badges this person received in the last ``NEW_BADGE_DAYS`` days that are still valid."""
    now = now or datetime.now(UTC)
    since = now - timedelta(days=NEW_BADGE_DAYS)
    rows = db.execute(
        select(Credential.id, Credential.issued_at, AchievementVersion.title)
        .join(AchievementVersion, AchievementVersion.id == Credential.version_id)
        .outerjoin(CredentialStatus, CredentialStatus.credential_id == Credential.id)
        .where(
            Credential.user_id == actor.user_id,
            Credential.status == "issued",
            Credential.issued_at >= since,
            Credential.superseded_by_id.is_(None),
            state_sql(now) == "active",
        )
        .order_by(Credential.issued_at.desc())
        .limit(CAP)
    ).all()
    if not rows:
        return None
    return Task(
        key="new_badges",
        title=_plural(len(rows), "new badge", "new badges"),
        detail="Download the certificate, share the badge or add it to LinkedIn from My badges.",
        count=len(rows),
        to=f"/me/credentials/{rows[0][0]}" if len(rows) == 1 else "/me/credentials",
        oldest_at=rows[-1][1],
        newest_at=rows[0][1],
        examples=[r[2] for r in rows[:3]],
    )


def setup_unfinished(db: Session, actor: authz.Actor, *, production: bool) -> Task | None:
    """Steps of the administrator's setup checklist that are not done yet."""
    if not actor.is_inst_admin:
        return None
    from opencredential.governance import setup

    left = [s for s in setup.checklist(db, actor, production=production)["steps"] if not s["done"]]
    if not left:
        return None
    return Task(
        key="setup_unfinished",
        title=_plural(len(left), "setup step left", "setup steps left"),
        detail="Lecturers cannot award badges the public can check until setup is finished.",
        count=len(left),
        to="/admin",
        examples=[s["title"] for s in left[:3]],
    )


def staff_tasks(db: Session, actor: authz.Actor, *, production: bool) -> list[Task]:
    """What is waiting for this person as a member of staff, most urgent first."""
    found = [
        awards_to_confirm(db, actor),
        badges_to_review(db, actor),
        badges_sent_back(db, actor),
        requirements_to_fix(db, actor),
        setup_unfinished(db, actor, production=production),
    ]
    return [t for t in found if t is not None]


def for_actor(
    db: Session, actor: authz.Actor, *, production: bool, now: datetime | None = None
) -> list[Task]:
    """Everything on this person's to-do list: staff work first, then their own new badges."""
    tasks = staff_tasks(db, actor, production=production)
    mine = new_badges(db, actor, now)
    if mine is not None:
        tasks.append(mine)
    return tasks


def user_ids_with_staff_roles(db: Session) -> list[uuid.UUID]:
    """Everyone who could have staff work waiting (for the email digest)."""
    from opencredential.authz.roles import STAFF_ROLES
    from opencredential.db.models import Membership

    return list(
        db.scalars(
            select(Membership.user_id)
            .where(Membership.revoked_at.is_(None), Membership.role.in_(STAFF_ROLES))
            .distinct()
        )
    )
