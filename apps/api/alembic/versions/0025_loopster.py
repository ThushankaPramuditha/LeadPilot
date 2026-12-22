"""loopster

The `loopster` provider (free people search and work emails), `loopster` as a lead
source, and `source_cursors.next_token` for sources that page by an opaque cursor.

Revision ID: 0025
Revises: 0024
Create Date: 2026-12-22 20:00:00.000000
"""

import sqlalchemy as sa
from alembic import op

revision = "0025"
down_revision = "0024"
branch_labels = None
depends_on = None

OLD_PROVIDERS = (
    "heyreach",
    "instantly",
    "apollo",
    "verifier",
    "slack",
    "monid",
    "snitcher",
    "vayne",
)
NEW_PROVIDERS = (*OLD_PROVIDERS, "loopster")
PROVIDER_CHECKS = (
    ("integrations", "ck_integrations_integration_provider", "provider"),
    ("webhook_events", "ck_webhook_events_webhook_provider", "provider"),
    ("platform_credentials", "ck_platform_credentials_platform_provider", "provider"),
)
OLD_SOURCES = ("apollo", "csv", "sales_nav", "competitor_engagement", "website_visitors")
NEW_SOURCES = (*OLD_SOURCES, "loopster")
SOURCE_CHECKS = (
    ("leads", "ck_leads_lead_source", "source"),
    ("source_cursors", "ck_source_cursors_cursor_source", "source"),
    ("cost_records", "ck_cost_records_cost_source", "source"),
)


def _checks(checks: tuple[tuple[str, str, str], ...], values: tuple[str, ...]) -> None:
    allowed = ", ".join(f"'{v}'" for v in values)
    for table, name, column in checks:
        op.execute(f"ALTER TABLE {table} DROP CONSTRAINT {name}")
        op.execute(f"ALTER TABLE {table} ADD CONSTRAINT {name} CHECK ({column} IN ({allowed}))")


def upgrade() -> None:
    # 0024 first named this check with the table prefix twice; give it its proper name.
    op.execute(
        """DO $$ BEGIN
        IF EXISTS (SELECT 1 FROM pg_constraint
                   WHERE conname = 'ck_cost_records_ck_cost_records_cost_source') THEN
            ALTER TABLE cost_records RENAME CONSTRAINT
                ck_cost_records_ck_cost_records_cost_source TO ck_cost_records_cost_source;
        END IF;
        END $$"""
    )
    _checks(PROVIDER_CHECKS, NEW_PROVIDERS)
    _checks(SOURCE_CHECKS, NEW_SOURCES)
    op.add_column("source_cursors", sa.Column("next_token", sa.String(length=500), nullable=True))


def downgrade() -> None:
    op.drop_column("source_cursors", "next_token")
    # The tables force row-level security: without the bypass these deletes see no rows.
    op.execute("SELECT set_config('app.rls_bypass', 'on', true)")
    op.execute("DELETE FROM leads WHERE source = 'loopster'")
    op.execute("DELETE FROM source_cursors WHERE source = 'loopster'")
    op.execute("UPDATE cost_records SET source = NULL WHERE source = 'loopster'")
    _checks(SOURCE_CHECKS, OLD_SOURCES)
    for table, _, _ in PROVIDER_CHECKS:
        op.execute(f"DELETE FROM {table} WHERE provider = 'loopster'")
    _checks(PROVIDER_CHECKS, OLD_PROVIDERS)
