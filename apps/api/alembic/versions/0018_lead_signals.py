"""lead signals

leads.signals: why a lead was picked now (e.g. its company is hiring for a role), as a
list of {kind, text, date, url}. Shown to the client and given to the writer.

Revision ID: 0018
Revises: 0017
Create Date: 2026-12-21 12:00:00.000000
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0018"
down_revision = "0017"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("leads", sa.Column("signals", postgresql.JSONB(), nullable=True))


def downgrade() -> None:
    op.drop_column("leads", "signals")
