"""competitor quality

How many of a competitor's engagers became leads and how many fit, and why it was
paused automatically (too few fit).

Revision ID: 0023
Revises: 0022
Create Date: 2026-12-22 15:00:00.000000
"""

import sqlalchemy as sa
from alembic import op

revision = "0023"
down_revision = "0022"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "competitors",
        sa.Column("leads_found", sa.Integer(), server_default="0", nullable=False),
    )
    op.add_column(
        "competitors",
        sa.Column("leads_qualified", sa.Integer(), server_default="0", nullable=False),
    )
    op.add_column("competitors", sa.Column("paused_reason", sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column("competitors", "paused_reason")
    op.drop_column("competitors", "leads_qualified")
    op.drop_column("competitors", "leads_found")
