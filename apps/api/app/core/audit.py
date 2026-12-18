"""Audit log rows for settings changes, imports, approvals, exports, deletions (SEC-05).

Call ``audit.record`` inside the service that makes the change, before its commit,
so the change and its audit row commit together.

Sign-ins are recorded by ``services/auth.py``, which makes the sign-in decision
for Auth.js (ARCHITECTURE.md §11.1).

Actions in use (keep names stable; reports filter on them):
    client.profile_updated, client.mode_changed, integration.saved,
    campaign_mappings.updated, user.role_changed, leads.imported,
    suppressions.imported, sourcing.run, auth.login, auth.login_failed,
    auth.password_changed, user.email_changed, message_set.approved, message_set.rejected,
    message_set.edited, leads.pushed, leads.push_failed, leads.exported,
    lead.stopped, lead.stop_by_hand, reply.classified, reply.alerted,
    client.budget_alert
"""

from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.tenancy import TenantContext
from app.models.audit_log import AuditLog

FORBIDDEN_KEYS = {"api_key", "key", "secret", "webhook_secret", "password", "token", "text", "body"}


def record(
    db: AsyncSession,
    ctx: TenantContext,
    action: str,
    *,
    target_type: str | None = None,
    target_id: object | None = None,
    details: dict[str, Any] | None = None,
) -> None:
    """Add an audit row to the session. The caller's commit writes it."""
    details = details or {}
    leaked = FORBIDDEN_KEYS & set(details)
    if leaked:
        raise ValueError(f"audit details must not contain {sorted(leaked)}")
    db.add(
        AuditLog(
            client_id=ctx.client_id,
            user_id=ctx.user_id,
            actor=ctx.actor,
            action=action,
            target_type=target_type,
            target_id=str(target_id) if target_id is not None else None,
            details=details,
        )
    )
