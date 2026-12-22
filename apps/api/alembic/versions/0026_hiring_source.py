"""hiring source

`hiring` as a lead source (people at companies hiring for the profile's roles, found
on Loopster), and `source_cursors.next_token` as text: Loopster's search now keeps one
cursor per market there.

Revision ID: 0026
Revises: 0025
Create Date: 2026-12-22 22:00:00.000000
"""

import sqlalchemy as sa
from alembic import op

revision = "0026"
down_revision = "0025"
branch_labels = None
depends_on = None

OLD_SOURCES = (
    "apollo",
    "csv",
    "sales_nav",
    "competitor_engagement",
    "website_visitors",
    "loopster",
)
NEW_SOURCES = (*OLD_SOURCES, "hiring")
SOURCE_CHECKS = (
    ("leads", "ck_leads_lead_source", "source"),
    ("source_cursors", "ck_source_cursors_cursor_source", "source"),
    ("cost_records", "ck_cost_records_cost_source", "source"),
)


def _checks(values: tuple[str, ...]) -> None:
    allowed = ", ".join(f"'{v}'" for v in values)
    for table, name, column in SOURCE_CHECKS:
        op.execute(f"ALTER TABLE {table} DROP CONSTRAINT {name}")
        op.execute(f"ALTER TABLE {table} ADD CONSTRAINT {name} CHECK ({column} IN ({allowed}))")


def upgrade() -> None:
    _checks(NEW_SOURCES)
    op.alter_column("source_cursors", "next_token", type_=sa.Text(), existing_nullable=True)


def downgrade() -> None:
    # The tables force row-level security: without the bypass these changes see no rows.
    op.execute("SELECT set_config('app.rls_bypass', 'on', true)")
    op.execute("UPDATE source_cursors SET next_token = NULL WHERE length(next_token) > 500")
    op.alter_column(
        "source_cursors", "next_token", type_=sa.String(length=500), existing_nullable=True
    )
    op.execute("DELETE FROM leads WHERE source = 'hiring'")
    op.execute("DELETE FROM source_cursors WHERE source = 'hiring'")
    op.execute("UPDATE cost_records SET source = NULL WHERE source = 'hiring'")
    _checks(OLD_SOURCES)
