# SPDX-License-Identifier: AGPL-3.0-or-later
"""Request dependencies: settings, authenticated principal, tenant-scoped DB session."""

from __future__ import annotations

from collections.abc import Iterator
from functools import lru_cache
from typing import Annotated

from fastapi import Depends, Request
from sqlalchemy.orm import Session

from opencredential.api.errors import ApiError
from opencredential.authz import policy, sessions
from opencredential.db.models import User
from opencredential.db.session import tenant_session
from opencredential.settings import Settings, get_settings
from opencredential.signer_client import SignerClient

SettingsDep = Annotated[Settings, Depends(get_settings)]


#: What a session signed in with a personal email may do (product review recommendation 15):
#: see and manage the person's own badges and email choices, nothing else. Everything not
#: listed is refused, so a route added later is closed to these sessions until it is added.
EMAIL_SESSION_ROUTES: frozenset[tuple[str, str]] = frozenset(
    {
        ("GET", "/api/v1/learners/me"),
        ("GET", "/api/v1/learners/me/todo"),
        ("GET", "/api/v1/learners/me/email"),
        ("PUT", "/api/v1/learners/me/email"),
        ("GET", "/api/v1/learners/me/personal-email"),
        ("PUT", "/api/v1/learners/me/personal-email"),
        ("DELETE", "/api/v1/learners/me/personal-email"),
        ("GET", "/api/v1/learners/me/credentials"),
        ("GET", "/api/v1/credentials/{credential_id}"),
        ("GET", "/api/v1/credentials/{credential_id}/image"),
        ("GET", "/api/v1/credentials/{credential_id}/certificate"),
        ("GET", "/api/v1/credentials/{credential_id}/export"),
        ("POST", "/api/v1/credentials/{credential_id}/share/preview"),
        ("GET", "/api/v1/credentials/{credential_id}/share"),
        ("PUT", "/api/v1/credentials/{credential_id}/share"),
        ("DELETE", "/api/v1/credentials/{credential_id}/share"),
        ("POST", "/api/v1/session/renew"),
    }
)


def current_claims(request: Request, settings: SettingsDep) -> sessions.SessionClaims:
    header = request.headers.get("authorization", "")
    scheme, _, token = header.partition(" ")
    if scheme.lower() != "bearer" or not token:
        raise ApiError(401, "UNAUTHENTICATED", "Sign in through Canvas to continue")
    try:
        claims = sessions.verify(settings, token)
    except sessions.InvalidSession as exc:
        raise ApiError(401, "SESSION_INVALID", "Your session has expired or is invalid") from exc
    if claims.method == "email":
        route = getattr(request.scope.get("route"), "path", None)
        if (request.method, route) not in EMAIL_SESSION_ROUTES:
            raise ApiError(
                403,
                "EMAIL_SESSION_LIMITED",
                "Signed in with your personal email, you can see and share your own badges. "
                "For anything else, open Badges from Canvas.",
            )
    return claims


ClaimsDep = Annotated[sessions.SessionClaims, Depends(current_claims)]


def tenant_db(claims: ClaimsDep) -> Iterator[Session]:
    """One transaction per request, scoped to the caller's institution (never the body's).

    Every authenticated route goes through here, so this is also where a session stops working
    once its account is no longer active. After an erasure (``status == "deleted"``) nothing at
    all is allowed with an earlier session: not the collection, not sharing, not data export.
    Public share links and the verifier are unauthenticated and are unaffected; an administrator
    withdraws those separately.
    """
    with tenant_session(claims.institution_id) as session:
        user = session.get(User, claims.user_id)
        if user is None or user.status != "active":
            raise ApiError(
                401, "ACCOUNT_INACTIVE", "This account is no longer active. Sign in through Canvas."
            )
        yield session


#: ``scope="function"`` commits *before* the response is sent. With the default (request scope)
#: the commit ran after the client already had its 200, so an immediate follow-up request (for
#: example opening a share link just created) could miss the write.
TenantDb = Annotated[Session, Depends(tenant_db, scope="function")]


def current_actor(claims: ClaimsDep, db: TenantDb) -> policy.Actor:
    """The caller with roles freshly read from ``memberships`` (ADR-0013).

    A session signed in with a personal email holds no role at all: whatever the person may do
    as staff, they do from Canvas.
    """
    if claims.method == "email":
        return policy.Actor(claims.user_id, claims.institution_id)
    return policy.load_actor(db, claims.user_id, claims.institution_id)


ActorDep = Annotated[policy.Actor, Depends(current_actor)]


def request_id(request: Request) -> str | None:
    return getattr(request.state, "request_id", None)


RequestIdDep = Annotated[str | None, Depends(request_id)]


@lru_cache
def _signer(url: str, secret: str) -> SignerClient:
    return SignerClient(get_settings())


def get_signer(settings: SettingsDep) -> SignerClient:
    """One pooled signer client per configuration (overridable in tests)."""
    return _signer(settings.signer_url, settings.signer_shared_secret.get_secret_value())


SignerDep = Annotated[SignerClient, Depends(get_signer)]
