"""snitcher provider

Snitcher (companies that visit the client's website) as a client key: the client's
Snitcher webhook secret.

Revision ID: 0020
Revises: 0019
Create Date: 2026-12-21 18:00:00.000000
"""

from alembic import op

revision = "0020"
down_revision = "0019"
branch_labels = None
depends_on = None

OLD_PROVIDERS = ("heyreach", "instantly", "apollo", "verifier", "slack", "monid")
NEW_PROVIDERS = (*OLD_PROVIDERS, "snitcher")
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
    _provider_checks(NEW_PROVIDERS)


def downgrade() -> None:
    for table, _ in PROVIDER_CHECKS:
        op.execute(f"DELETE FROM {table} WHERE provider = 'snitcher'")
    _provider_checks(OLD_PROVIDERS)
