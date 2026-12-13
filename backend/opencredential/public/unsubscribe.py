# SPDX-License-Identifier: AGPL-3.0-or-later
"""``/email/unsubscribe``: stop one kind of email from the link at the foot of every email.

The link carries a keyed signature (``mail.notices.unsubscribe_url``), so it works without
signing in and cannot be made for someone else. Opening the link only shows a button: mail
programs and virus scanners open links in emails by themselves, and must not switch anyone's
email off. Pressing the button, or a mail program's own one-click unsubscribe (RFC 8058, a
``POST`` to the same address), does it.
"""

from __future__ import annotations

import uuid
from html import escape
from typing import Annotated

from fastapi import APIRouter, Query
from fastapi.responses import HTMLResponse

from opencredential.api.deps import SettingsDep
from opencredential.brand import PRODUCT_NAME
from opencredential.db.models import User
from opencredential.db.session import tenant_session
from opencredential.mail import notices
from opencredential.public.share import STYLE

router = APIRouter(tags=["email"])

HEADERS = {
    "Content-Security-Policy": (
        "default-src 'none'; style-src 'unsafe-inline'; form-action 'self'; base-uri 'none'; "
        "frame-ancestors 'none'"
    ),
    "Referrer-Policy": "no-referrer",
    "X-Content-Type-Options": "nosniff",
    "Cache-Control": "no-store",
}
WHAT = {
    "badges": "emails about your badges",
    "tasks": 'the "waiting for you" emails about badges',
}


def _page(title: str, body: str, status: int = 200) -> HTMLResponse:
    html = (
        '<!doctype html><html lang="en-GB"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        '<meta name="robots" content="noindex, nofollow">'
        f"<title>{escape(title)}</title><style>{STYLE}</style></head>"
        f'<body><main><div class="card">{body}</div></main>'
        f"<footer><p>{escape(PRODUCT_NAME)}</p></footer></body></html>"
    )
    return HTMLResponse(html, status_code=status, headers=HEADERS)


def _bad_link() -> HTMLResponse:
    return _page(
        "Link not recognised",
        "<h1>This link is not recognised</h1><p>Copy the whole link from the email, or change "
        "your email choices on the Badges home page in Canvas.</p>",
        status=404,
    )


Iid = Annotated[uuid.UUID, Query(alias="i")]
Uid = Annotated[uuid.UUID, Query(alias="u")]
TopicQ = Annotated[str, Query(alias="topic")]
TokenQ = Annotated[str, Query(alias="t", max_length=100)]


@router.get("/email/unsubscribe", response_class=HTMLResponse, include_in_schema=False)
def unsubscribe_page(
    i: Iid, u: Uid, topic: TopicQ, t: TokenQ, settings: SettingsDep
) -> HTMLResponse:
    if not notices.check_unsubscribe(settings, i, u, topic, t):
        return _bad_link()
    what = escape(WHAT[topic])
    return _page(
        "Stop these emails",
        f"<h1>Stop {what}?</h1>"
        '<form method="post"><button type="submit">Stop these emails</button></form>'
        '<p class="muted">You can switch them on again on the Badges home page in Canvas.</p>',
    )


@router.post("/email/unsubscribe", response_class=HTMLResponse, include_in_schema=False)
def unsubscribe(i: Iid, u: Uid, topic: TopicQ, t: TokenQ, settings: SettingsDep) -> HTMLResponse:
    if not notices.check_unsubscribe(settings, i, u, topic, t):
        return _bad_link()
    with tenant_session(i) as db:
        user = db.get(User, u)
        if user is not None:
            notices.set_choice(db, user, topic, False)
    return _page(
        "Emails stopped",
        f"<h1>Done</h1><p>You will not get {escape(WHAT[topic])} any more. You can switch them "
        "on again on the Badges home page in Canvas.</p>",
    )
