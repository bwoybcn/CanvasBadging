# SPDX-License-Identifier: AGPL-3.0-or-later
"""Keeping access to badges after leaving (product review recommendation 15).

A student adds an address of their own (``/learners/me/personal-email``), confirms it from the
link sent to it, and after leaving signs in with a link sent there (``/email-sign-in``). See
:mod:`opencredential.leavers`.
"""

from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter
from pydantic import BaseModel, Field
from sqlalchemy import select

from opencredential import leavers, mail
from opencredential.api.deps import ClaimsDep, SettingsDep, TenantDb
from opencredential.api.errors import ApiError
from opencredential.authz import sessions
from opencredential.db.models import Institution, User
from opencredential.db.session import tenant_session

router = APIRouter(prefix="/api/v1", tags=["access after leaving"])

UNAVAILABLE = (503, "EMAIL_UNAVAILABLE", "Badges cannot send email at the moment.")


class PersonalEmailOut(BaseModel):
    #: The confirmed address of the student's own, if any.
    address: str | None
    confirmed: bool
    #: Whether links can be sent here at all (email is switched on for this service).
    available: bool
    #: The page to sign in from after leaving, to bookmark.
    sign_in_page: str


class PersonalEmailIn(BaseModel):
    address: str = Field(max_length=254)


class SentOut(BaseModel):
    sent_to: str


class CodeIn(BaseModel):
    code: str = Field(min_length=20, max_length=200)


class ConfirmedOut(BaseModel):
    institution_name: str


class SignInIn(BaseModel):
    institution: str = Field(max_length=100)
    address: str = Field(max_length=254)


class SignInStartedOut(BaseModel):
    #: Always the same, whether or not the address is known.
    message: str


class EmailSessionOut(BaseModel):
    token: str
    expires_at: datetime


class SignInInstitutionOut(BaseModel):
    slug: str
    name: str


def _personal(db: TenantDb, settings: SettingsDep, user: User) -> PersonalEmailOut:
    inst = db.get(Institution, user.institution_id)
    assert inst is not None
    confirmed = user.personal_email_verified_at is not None
    return PersonalEmailOut(
        address=user.personal_email if confirmed else None,
        confirmed=confirmed,
        available=leavers.available(settings, inst),
        sign_in_page=leavers.sign_in_page(settings, inst),
    )


@router.get("/learners/me/personal-email", response_model=PersonalEmailOut)
def my_personal_email(claims: ClaimsDep, db: TenantDb, settings: SettingsDep) -> PersonalEmailOut:
    user = db.get(User, claims.user_id)
    assert user is not None
    return _personal(db, settings, user)


@router.put("/learners/me/personal-email", response_model=SentOut, status_code=202)
def add_personal_email(
    body: PersonalEmailIn, claims: ClaimsDep, db: TenantDb, settings: SettingsDep
) -> SentOut:
    """Send a confirmation link to ``address``. The address is added when the link is opened."""
    user = db.get(User, claims.user_id)
    assert user is not None
    try:
        leavers.request_confirmation(db, settings, user, body.address)
    except (leavers.Unavailable, mail.MailError) as exc:
        raise ApiError(*UNAVAILABLE) from exc
    return SentOut(sent_to=body.address.strip())


@router.delete("/learners/me/personal-email", response_model=PersonalEmailOut)
def remove_personal_email(
    claims: ClaimsDep, db: TenantDb, settings: SettingsDep
) -> PersonalEmailOut:
    user = db.get(User, claims.user_id)
    assert user is not None
    leavers.remove(db, user)
    return _personal(db, settings, user)


@router.post("/personal-email/confirm", response_model=ConfirmedOut)
def confirm_personal_email(body: CodeIn, settings: SettingsDep) -> ConfirmedOut:
    """Open the link sent to a new address. Needs no session: it may be opened on a phone."""
    try:
        return ConfirmedOut(institution_name=leavers.confirm(settings, body.code))
    except leavers.BadCode as exc:
        raise ApiError(404, "LINK_NOT_VALID", "This link has expired or was already used.") from exc


@router.get("/email-sign-in/institutions", response_model=list[SignInInstitutionOut])
def sign_in_institutions(settings: SettingsDep) -> list[SignInInstitutionOut]:
    """Where someone can sign in with a personal email: institutions that can send email."""
    with tenant_session(None) as db:
        rows = db.scalars(
            select(Institution).where(Institution.status == "active").order_by(Institution.name)
        ).all()
        return [
            SignInInstitutionOut(slug=i.slug, name=i.name)
            for i in rows
            if leavers.available(settings, i)
        ]


@router.post("/email-sign-in", response_model=SignInStartedOut, status_code=202)
def start_email_sign_in(body: SignInIn, settings: SettingsDep) -> SignInStartedOut:
    try:
        leavers.start_sign_in(settings, body.institution, body.address)
    except leavers.Unavailable as exc:
        raise ApiError(*UNAVAILABLE) from exc
    return SignInStartedOut(
        message="If that address belongs to a Badges account here, a sign-in link is on its "
        "way to it. The link works once, for 15 minutes."
    )


@router.post("/email-sign-in/finish", response_model=EmailSessionOut)
def finish_email_sign_in(body: CodeIn, settings: SettingsDep) -> EmailSessionOut:
    try:
        user_id, iid = leavers.finish_sign_in(settings, body.code)
    except leavers.BadCode as exc:
        raise ApiError(
            404, "LINK_NOT_VALID", "This sign-in link has expired or was already used."
        ) from exc
    token, expires = sessions.issue(settings, user_id=user_id, institution_id=iid, method="email")
    return EmailSessionOut(token=token, expires_at=expires)
