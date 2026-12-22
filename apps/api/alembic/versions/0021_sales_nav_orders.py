"""sales navigator orders (vayne)

Vayne (Sales Navigator searches, cookieless) as a provider key; `sales_nav_orders`;
`sales_nav` as a lead source.

Revision ID: 0021
Revises: 0020
Create Date: 2026-12-21 20:00:00.000000
"""

import sqlalchemy as sa
from alembic import op

from app.core.rls import disable_tenant_rls_sql, enable_tenant_rls_sql

revision = "0021"
down_revision = "0020"
branch_labels = None
depends_on = None

OLD_PROVIDERS = ("heyreach", "instantly", "apollo", "verifier", "slack", "monid", "snitcher")
NEW_PROVIDERS = (*OLD_PROVIDERS, "vayne")
PROVIDER_CHECKS = (
    ("integrations", "ck_integrations_integration_provider"),
    ("webhook_events", "ck_webhook_events_webhook_provider"),
    ("platform_credentials", "ck_platform_credentials_platform_provider"),
)
OLD_SOURCES = ("apollo", "csv")
NEW_SOURCES = (*OLD_SOURCES, "sales_nav")
SOURCE_CHECKS = (
    ("leads", "ck_leads_lead_source", "source"),
    ("source_cursors", "ck_source_cursors_cursor_source", "source"),
)


def _checks(checks: tuple[tuple[str, str, str], ...], values: tuple[str, ...]) -> None:
    allowed = ", ".join(f"'{v}'" for v in values)
    for table, name, column in checks:
        op.execute(f"ALTER TABLE {table} DROP CONSTRAINT {name}")
        op.execute(f"ALTER TABLE {table} ADD CONSTRAINT {name} CHECK ({column} IN ({allowed}))")


def upgrade() -> None:
    op.create_table(
        "sales_nav_orders",
        sa.Column("search_url", sa.Text(), nullable=False),
        sa.Column("limit", sa.Integer(), nullable=False),
        sa.Column("created_by", sa.Uuid(), nullable=True),
        sa.Column("provider_order_id", sa.String(length=100), nullable=True),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("scraped", sa.Integer(), nullable=False),
        sa.Column("leads_created", sa.Integer(), nullable=False),
        sa.Column("duplicates", sa.Integer(), nullable=False),
        sa.Column("credits_charged", sa.Integer(), nullable=True),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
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
            name=op.f("fk_sales_nav_orders_client_id_clients"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_sales_nav_orders")),
    )
    op.create_index(
        op.f("ix_sales_nav_orders_client_id"), "sales_nav_orders", ["client_id"], unique=False
    )
    for stmt in enable_tenant_rls_sql("sales_nav_orders"):
        op.execute(stmt)
    _checks(tuple((t, n, "provider") for t, n in PROVIDER_CHECKS), NEW_PROVIDERS)
    _checks(SOURCE_CHECKS, NEW_SOURCES)


def downgrade() -> None:
    # The tables force row-level security: without the bypass these deletes see no rows.
    op.execute("SELECT set_config('app.rls_bypass', 'on', true)")
    op.execute("DELETE FROM leads WHERE source = 'sales_nav'")
    op.execute("DELETE FROM source_cursors WHERE source = 'sales_nav'")
    _checks(SOURCE_CHECKS, OLD_SOURCES)
    for table, _ in PROVIDER_CHECKS:
        op.execute(f"DELETE FROM {table} WHERE provider = 'vayne'")
    _checks(tuple((t, n, "provider") for t, n in PROVIDER_CHECKS), OLD_PROVIDERS)
    for stmt in disable_tenant_rls_sql("sales_nav_orders"):
        op.execute(stmt)
    op.drop_index(op.f("ix_sales_nav_orders_client_id"), table_name="sales_nav_orders")
    op.drop_table("sales_nav_orders")
