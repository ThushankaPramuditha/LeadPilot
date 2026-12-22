"""client start

clients.started_at: sourcing runs only for started clients. Clients that exist now
were already sourcing whenever they had a quota, so they count as started.

Revision ID: 0017
Revises: 0016
Create Date: 2026-12-18 16:58:12.806184
"""

import sqlalchemy as sa
from alembic import op

revision = "0017"
down_revision = "0016"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("clients", sa.Column("started_at", sa.DateTime(timezone=True), nullable=True))
    # clients has FORCE ROW LEVEL SECURITY: without the bypass this matches no row.
    op.execute("SET LOCAL app.rls_bypass = 'on'")
    op.execute("UPDATE clients SET started_at = now() WHERE daily_lead_quota > 0")
    op.execute("SET LOCAL app.rls_bypass = 'off'")


def downgrade() -> None:
    op.drop_column("clients", "started_at")
