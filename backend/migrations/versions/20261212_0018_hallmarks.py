# SPDX-License-Identifier: AGPL-3.0-or-later
"""Hallmarks: a second institution-managed list that badges are grouped by.

The same shape and rules as graduate attributes (0017): the institution keeps the list in
``institutions.hallmarks``; a badge version keeps its own copy of the hallmarks its author chose
in ``achievement_versions.hallmarks``, and issued badges carry them as Open Badges alignments
with ``targetType`` ``ext:Hallmark``.

Revision ID: 0018
Revises: 0017
Create Date: 2026-12-12
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0018"
down_revision: str | None = "0017"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    for table in ("institutions", "achievement_versions"):
        op.add_column(
            table,
            sa.Column(
                "hallmarks",
                postgresql.JSONB(astext_type=sa.Text()),
                nullable=False,
                server_default=sa.text("'[]'::jsonb"),
            ),
            schema="app",
        )


def downgrade() -> None:
    for table in ("achievement_versions", "institutions"):
        op.drop_column(table, "hallmarks", schema="app")
