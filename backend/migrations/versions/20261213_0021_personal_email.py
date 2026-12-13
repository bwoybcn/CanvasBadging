# SPDX-License-Identifier: AGPL-3.0-or-later
"""Access after leaving (product review recommendation 15, whole-product finding 12).

* ``users.personal_email`` / ``personal_email_verified_at``: an address of the student's own,
  confirmed by a link sent to it, so they can sign in to their badges after their Canvas
  account closes.
* ``email_codes``: one-time links (confirm an address, sign in), stored as digests only.

Revision ID: 0021
Revises: 0020
Create Date: 2026-12-13
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0021"
down_revision: str | None = "0020"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "email_codes",
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column(
            "purpose",
            sa.Enum(
                "confirm",
                "sign_in",
                name="purpose",
                native_enum=False,
                create_constraint=True,
                length=15,
                schema="app",
            ),
            nullable=False,
        ),
        sa.Column("email", sa.Text(), nullable=False),
        sa.Column("code_digest", sa.Text(), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("used_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("institution_id", sa.Uuid(), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["institution_id", "user_id"],
            ["app.users.institution_id", "app.users.id"],
            name="fk_user_id_users",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["institution_id"],
            ["app.institutions.id"],
            name=op.f("fk_email_codes_institution_id_institutions"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_email_codes")),
        sa.UniqueConstraint("code_digest", name=op.f("uq_email_codes_code_digest")),
        sa.UniqueConstraint("institution_id", "id", name="uq_email_codes_tenant_id"),
        schema="app",
    )
    op.create_index(
        op.f("ix_app_email_codes_institution_id"),
        "email_codes",
        ["institution_id"],
        unique=False,
        schema="app",
    )
    op.add_column("users", sa.Column("personal_email", sa.Text(), nullable=True), schema="app")
    op.add_column(
        "users",
        sa.Column("personal_email_verified_at", sa.DateTime(timezone=True), nullable=True),
        schema="app",
    )
    op.execute("ALTER TABLE app.email_codes ENABLE ROW LEVEL SECURITY")
    op.execute(
        """
        CREATE POLICY tenant_isolation ON app.email_codes
          USING (institution_id = app.current_institution_id())
          WITH CHECK (institution_id = app.current_institution_id())
        """
    )


def downgrade() -> None:
    op.execute("DROP POLICY IF EXISTS tenant_isolation ON app.email_codes")
    op.drop_column("users", "personal_email_verified_at", schema="app")
    op.drop_column("users", "personal_email", schema="app")
    op.drop_index(op.f("ix_app_email_codes_institution_id"), table_name="email_codes", schema="app")
    op.drop_table("email_codes", schema="app")
