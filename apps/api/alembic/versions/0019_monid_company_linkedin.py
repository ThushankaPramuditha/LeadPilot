"""monid provider and company linkedin url

Monid (company data: funding rounds, LinkedIn company posts) as a provider key, and
leads.company_linkedin_url (the company's LinkedIn page, from the lead search) so its
posts can be read.

Revision ID: 0019
Revises: 0018
Create Date: 2026-12-21 15:00:00.000000
"""

import sqlalchemy as sa
from alembic import op

revision = "0019"
down_revision = "0018"
branch_labels = None
depends_on = None

OLD_PROVIDERS = ("heyreach", "instantly", "apollo", "verifier", "slack")
NEW_PROVIDERS = (*OLD_PROVIDERS, "monid")
# str_enum columns are VARCHAR + CHECK; autogenerate does not see new enum values.
PROVIDER_CHECKS = (
    ("integrations", "ck_integrations_integration_provider"),
    ("webhook_events", "ck_webhook_events_webhook_provider"),
    ("platform_credentials", "ck_platform_credentials_platform_provider"),
)


def _provider_checks(values: tuple[str, ...]) -> None:
    allowed = ", ".join(f"'{v}'" for v in values)
    for table, name in PROVIDER_CHECKS:
        op.execute(f"ALTER TABLE {table} DROP CONSTRAINT {name}")
        op.execute(f"ALTER TABLE {table} ADD CONSTRAINT {name} CHECK (provider IN ({allowed}))")


def upgrade() -> None:
    op.add_column("leads", sa.Column("company_linkedin_url", sa.String(length=500), nullable=True))
    _provider_checks(NEW_PROVIDERS)


def downgrade() -> None:
    for table, _ in PROVIDER_CHECKS:
        op.execute(f"DELETE FROM {table} WHERE provider = 'monid'")
    _provider_checks(OLD_PROVIDERS)
    op.drop_column("leads", "company_linkedin_url")
