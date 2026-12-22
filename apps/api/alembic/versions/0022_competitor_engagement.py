"""competitor engagement

`competitors` (found by AI from the client's profile), `competitor_posts` (posts already
checked for engagers), the client's website and competitor timestamps, and
`competitor_engagement` as a lead source.

Revision ID: 0022
Revises: 0021
Create Date: 2026-12-22 12:00:00.000000
"""

import sqlalchemy as sa
from alembic import op

from app.core.rls import disable_tenant_rls_sql, enable_tenant_rls_sql

revision = "0022"
down_revision = "0021"
branch_labels = None
depends_on = None

OLD_SOURCES = ("apollo", "csv", "sales_nav")
NEW_SOURCES = (*OLD_SOURCES, "competitor_engagement")
SOURCE_CHECKS = (
    ("leads", "ck_leads_lead_source", "source"),
    ("source_cursors", "ck_source_cursors_cursor_source", "source"),
)
def _client_columns() -> list[sa.Column]:
    return [
        sa.Column("website", sa.String(length=255), nullable=True),
        sa.Column("competitors_found_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("competitors_profile_hash", sa.String(length=64), nullable=True),
        sa.Column("engagers_checked_at", sa.DateTime(timezone=True), nullable=True),
    ]


def _checks(values: tuple[str, ...]) -> None:
    allowed = ", ".join(f"'{v}'" for v in values)
    for table, name, column in SOURCE_CHECKS:
        op.execute(f"ALTER TABLE {table} DROP CONSTRAINT {name}")
        op.execute(f"ALTER TABLE {table} ADD CONSTRAINT {name} CHECK ({column} IN ({allowed}))")


def _base_columns(table: str) -> list[sa.Column | sa.Constraint]:
    return [
        sa.Column("client_id", sa.Uuid(), nullable=False),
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
            ["client_id"],
            ["clients.id"],
            name=op.f(f"fk_{table}_client_id_clients"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f(f"pk_{table}")),
    ]


def upgrade() -> None:
    for column in _client_columns():
        op.add_column("clients", column)
    op.create_table(
        "competitors",
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("domain", sa.String(length=255), nullable=True),
        sa.Column("linkedin_url", sa.Text(), nullable=False),
        sa.Column("slug", sa.String(length=100), nullable=False),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column("confidence", sa.String(length=16), nullable=False),
        sa.Column("followers", sa.Integer(), nullable=True),
        sa.Column("removed", sa.Boolean(), nullable=False),
        sa.Column("found_at", sa.DateTime(timezone=True), nullable=False),
        *_base_columns("competitors"),
        sa.UniqueConstraint("client_id", "slug", name="uq_competitors_client_slug"),
    )
    op.create_index(op.f("ix_competitors_client_id"), "competitors", ["client_id"], unique=False)
    op.create_table(
        "competitor_posts",
        sa.Column("competitor_id", sa.Uuid(), nullable=False),
        sa.Column("post_url", sa.Text(), nullable=False),
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("engagers", sa.Integer(), nullable=False),
        *_base_columns("competitor_posts"),
        sa.ForeignKeyConstraint(
            ["competitor_id"],
            ["competitors.id"],
            name=op.f("fk_competitor_posts_competitor_id_competitors"),
            ondelete="CASCADE",
        ),
        sa.UniqueConstraint("client_id", "post_url", name="uq_competitor_posts_client_url"),
    )
    op.create_index(
        op.f("ix_competitor_posts_client_id"), "competitor_posts", ["client_id"], unique=False
    )
    op.create_index(
        op.f("ix_competitor_posts_competitor_id"),
        "competitor_posts",
        ["competitor_id"],
        unique=False,
    )
    for table in ("competitors", "competitor_posts"):
        for stmt in enable_tenant_rls_sql(table):
            op.execute(stmt)
    _checks(NEW_SOURCES)


def downgrade() -> None:
    # The tables force row-level security: without the bypass these deletes see no rows.
    op.execute("SELECT set_config('app.rls_bypass', 'on', true)")
    op.execute("DELETE FROM leads WHERE source = 'competitor_engagement'")
    op.execute("DELETE FROM source_cursors WHERE source = 'competitor_engagement'")
    _checks(OLD_SOURCES)
    for table in ("competitor_posts", "competitors"):
        for stmt in disable_tenant_rls_sql(table):
            op.execute(stmt)
    op.drop_index(op.f("ix_competitor_posts_competitor_id"), table_name="competitor_posts")
    op.drop_index(op.f("ix_competitor_posts_client_id"), table_name="competitor_posts")
    op.drop_table("competitor_posts")
    op.drop_index(op.f("ix_competitors_client_id"), table_name="competitors")
    op.drop_table("competitors")
    for column in reversed(_client_columns()):
        op.drop_column("clients", column.name)
