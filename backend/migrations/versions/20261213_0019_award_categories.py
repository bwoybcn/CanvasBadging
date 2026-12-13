# SPDX-License-Identifier: AGPL-3.0-or-later
"""Liverpool Advantage Award categories: a third institution-managed list for grouping badges.

The same shape and rules as graduate attributes (0017) and hallmarks (0018): the institution
keeps the list in ``institutions.award_categories``; a badge version keeps its own copy of the
categories its author chose in ``achievement_versions.award_categories``, and issued badges
carry them as Open Badges alignments with ``targetType`` ``ext:AwardCategory``.

Revision ID: 0019
Revises: 0018
Create Date: 2026-12-13
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0019"
down_revision: str | None = "0018"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    for table in ("institutions", "achievement_versions"):
        op.add_column(
            table,
            sa.Column(
                "award_categories",
                postgresql.JSONB(astext_type=sa.Text()),
                nullable=False,
                server_default=sa.text("'[]'::jsonb"),
            ),
            schema="app",
        )


def downgrade() -> None:
    for table in ("achievement_versions", "institutions"):
        op.drop_column(table, "award_categories", schema="app")
