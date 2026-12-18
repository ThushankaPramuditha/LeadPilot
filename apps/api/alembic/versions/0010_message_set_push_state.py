"""message set push state

Revision ID: 0010
Revises: 0009
Create Date: 2026-12-17 18:00:00
"""

import sqlalchemy as sa
from alembic import op

revision = "0010"
down_revision = "0009"
branch_labels = None
depends_on = None

TZ = sa.DateTime(timezone=True)


def upgrade() -> None:
    op.add_column("message_sets", sa.Column("pushed_linkedin_via", sa.String(20), nullable=True))
    op.add_column("message_sets", sa.Column("pushed_email_via", sa.String(20), nullable=True))
    op.add_column(
        "message_sets",
        sa.Column("push_attempts", sa.Integer(), server_default=sa.text("0"), nullable=False),
    )
    op.add_column("message_sets", sa.Column("push_error", sa.String(500), nullable=True))
    op.add_column("message_sets", sa.Column("next_push_at", TZ, nullable=True))
    op.add_column("message_sets", sa.Column("push_claimed_until", TZ, nullable=True))
    # The push job looks for approved sets not yet pushed on a channel.
    op.create_index(
        "ix_message_sets_unpushed",
        "message_sets",
        ["client_id"],
        postgresql_where=sa.text(
            "approved_at IS NOT NULL AND (pushed_linkedin_at IS NULL OR pushed_email_at IS NULL)"
        ),
    )


def downgrade() -> None:
    op.drop_index("ix_message_sets_unpushed", table_name="message_sets")
    for column in (
        "push_claimed_until",
        "next_push_at",
        "push_error",
        "push_attempts",
        "pushed_email_via",
        "pushed_linkedin_via",
    ):
        op.drop_column("message_sets", column)
