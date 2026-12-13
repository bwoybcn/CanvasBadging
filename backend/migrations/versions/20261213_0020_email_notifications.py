# SPDX-License-Identifier: AGPL-3.0-or-later
"""Email notifications (product review recommendation 5, whole-product finding 11).

* ``email_outbox``: an email a student is owed about one of their badges (issued or withdrawn),
  written in the same transaction as the event and sent in batches by the worker. Identifiers
  only: the address is read from the user when the email goes, so erasure stops it.
* ``users.email_badges`` / ``users.email_tasks``: each person's own choice to stop either kind
  of email; ``users.tasks_emailed_at``: when the last "waiting for you" email went to them.

Revision ID: 0020
Revises: 0019
Create Date: 2026-12-13
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0020"
down_revision: str | None = "0019"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "email_outbox",
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column(
            "kind",
            sa.Enum(
                "badge_awarded",
                "badge_revoked",
                name="kind",
                native_enum=False,
                create_constraint=True,
                length=21,
                schema="app",
            ),
            nullable=False,
        ),
        sa.Column("credential_id", sa.Uuid(), nullable=False),
        sa.Column(
            "status",
            sa.Enum(
                "pending",
                "sent",
                "skipped",
                "failed",
                name="status",
                native_enum=False,
                create_constraint=True,
                length=15,
                schema="app",
            ),
            nullable=False,
        ),
        sa.Column("send_after", sa.DateTime(timezone=True), nullable=False),
        sa.Column("sent_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("attempts", sa.Integer(), nullable=False),
        sa.Column("note", sa.Text(), nullable=True),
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
            ["institution_id", "credential_id"],
            ["app.credentials.institution_id", "app.credentials.id"],
            name="fk_credential_id_credentials",
            ondelete="CASCADE",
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
            name=op.f("fk_email_outbox_institution_id_institutions"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_email_outbox")),
        sa.UniqueConstraint("institution_id", "id", name="uq_email_outbox_tenant_id"),
        sa.UniqueConstraint(
            "kind", "credential_id", name=op.f("uq_email_outbox_kind_credential_id")
        ),
        schema="app",
    )
    op.create_index(
        op.f("ix_app_email_outbox_institution_id"),
        "email_outbox",
        ["institution_id"],
        unique=False,
        schema="app",
    )
    op.add_column(
        "users",
        sa.Column("email_badges", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        schema="app",
    )
    op.add_column(
        "users",
        sa.Column("email_tasks", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        schema="app",
    )
    op.add_column(
        "users",
        sa.Column("tasks_emailed_at", sa.DateTime(timezone=True), nullable=True),
        schema="app",
    )
    op.execute("ALTER TABLE app.email_outbox ENABLE ROW LEVEL SECURITY")
    op.execute(
        """
        CREATE POLICY tenant_isolation ON app.email_outbox
          USING (institution_id = app.current_institution_id())
          WITH CHECK (institution_id = app.current_institution_id())
        """
    )


def downgrade() -> None:
    op.execute("DROP POLICY IF EXISTS tenant_isolation ON app.email_outbox")
    op.drop_column("users", "tasks_emailed_at", schema="app")
    op.drop_column("users", "email_tasks", schema="app")
    op.drop_column("users", "email_badges", schema="app")
    op.drop_index(
        op.f("ix_app_email_outbox_institution_id"), table_name="email_outbox", schema="app"
    )
    op.drop_table("email_outbox", schema="app")
