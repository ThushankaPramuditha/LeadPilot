"""cost sources

`website_visitors` as a lead source (it was saved as `apollo`), and `cost_records.source`:
the lead source each cost was spent for, so spend can be compared source by source.

Revision ID: 0024
Revises: 0023
Create Date: 2026-12-22 18:00:00.000000
"""

import sqlalchemy as sa
from alembic import op

revision = "0024"
down_revision = "0023"
branch_labels = None
depends_on = None

OLD_SOURCES = ("apollo", "csv", "sales_nav", "competitor_engagement")
NEW_SOURCES = (*OLD_SOURCES, "website_visitors")
SOURCE_CHECKS = (
    ("leads", "ck_leads_lead_source", "source"),
    ("source_cursors", "ck_source_cursors_cursor_source", "source"),
)
VISITOR_REASON = "visited your website"


def _checks(values: tuple[str, ...]) -> None:
    allowed = ", ".join(f"'{v}'" for v in values)
    for table, name, column in SOURCE_CHECKS:
        op.execute(f"ALTER TABLE {table} DROP CONSTRAINT {name}")
        op.execute(f"ALTER TABLE {table} ADD CONSTRAINT {name} CHECK ({column} IN ({allowed}))")


def upgrade() -> None:
    _checks(NEW_SOURCES)
    allowed = ", ".join(f"'{v}'" for v in NEW_SOURCES)
    op.add_column(
        "cost_records",
        sa.Column(
            "source",
            sa.String(length=32),
            sa.CheckConstraint(f"source IN ({allowed})", name="ck_cost_records_cost_source"),
            nullable=True,
        ),
    )
    # The tables force row-level security: without the bypass these updates see no rows.
    op.execute("SELECT set_config('app.rls_bypass', 'on', true)")
    op.execute(
        f"""UPDATE leads SET source = 'website_visitors'
        WHERE source = 'apollo' AND id IN (
            SELECT lead_id FROM lead_status_history WHERE reason = '{VISITOR_REASON}')"""
    )
    op.execute(
        """UPDATE cost_records c SET source = l.source
        FROM leads l WHERE c.lead_id = l.id"""
    )
    op.execute(
        """UPDATE cost_records SET source = CASE
            WHEN call = 'website_visitors' THEN 'website_visitors'
            WHEN model = 'vayne' THEN 'sales_nav'
            WHEN call IN ('competitor_research', 'competitor_list', 'competitor_page',
                'competitor_posts', 'post_reactions', 'post_comments', 'match_engagers')
                THEN 'competitor_engagement'
            WHEN model = 'apollo' AND call IS NULL THEN 'apollo'
        END
        WHERE source IS NULL AND lead_id IS NULL"""
    )


def downgrade() -> None:
    op.drop_column("cost_records", "source")
    op.execute("SELECT set_config('app.rls_bypass', 'on', true)")
    op.execute("UPDATE leads SET source = 'apollo' WHERE source = 'website_visitors'")
    op.execute("DELETE FROM source_cursors WHERE source = 'website_visitors'")
    _checks(OLD_SOURCES)
