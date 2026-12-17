"""Monthly budget alerts (NFR-07, §12).

Spend is checked before every paid step (``sourcing.budget_exhausted``), so at the cap
new work stops by itself. This tells the client's admins, by email and Slack, at most
once per level per calendar month (UTC):

- ``warning``: spend reached ``BUDGET_WARNING_SHARE`` (80%) of the budget;
- ``reached``: spend reached the budget; paid steps are paused until the 1st.

The audit row ``client.budget_alert`` (details: month, level) is the record that a
level was sent. If every channel failed, no row is written and the hourly
``check_budgets`` job tries again; with no channel configured the row is written, so
nobody is alerted twice.
"""

import logging
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from uuid import UUID

from sqlalchemy import select

from app.config import get_settings
from app.core import audit
from app.core.db import client_session, system_session
from app.core.tenancy import TenantContext
from app.models.audit_log import AuditLog
from app.models.client import Client
from app.providers.notify import SmtpMailer
from app.services import alerts
from app.services.costs import _month_start, month_to_date_spend

log = logging.getLogger(__name__)

ACTION = "client.budget_alert"
LEVELS = ("warning", "reached")  # in order: a later level implies the earlier one


@dataclass
class BudgetRun:
    client_id: UUID
    outcome: str  # ok | no_budget | already_sent | sent | failed | no_channel
    level: str | None = None
    spend: Decimal = Decimal(0)


def level_for(spend: Decimal, budget: Decimal) -> str | None:
    if spend >= budget:
        return "reached"
    if budget > 0 and spend >= budget * Decimal(str(get_settings().budget_warning_share)):
        return "warning"
    return None


def message(client: Client, level: str, spend: Decimal, budget: Decimal) -> alerts.AlertContent:
    link = f"{get_settings().web_app_url.rstrip('/')}/dashboard"
    share = round(spend / budget * 100) if budget else 100
    if level == "reached":
        head = f"{client.name} has reached its monthly budget"
        tail = (
            "Sourcing, research, writing and reply classification are paused until the 1st "
            "of next month, or until the budget is raised in Settings."
        )
    else:
        head = f"{client.name} has used {share}% of its monthly budget"
        tail = "Paid steps stop automatically when the budget is reached."
    body = f"{head}: ${spend:.2f} of ${budget:.2f}.\n\n{tail}\n\nDashboard: {link}\n"
    slack = (
        f":warning: *{alerts.slack_escape(head)}*: ${spend:.2f} of ${budget:.2f}.\n"
        f"{tail}\n<{link}|Open the dashboard>"
    )
    return alerts.AlertContent(f"LeadPilot budget: {head}", body, slack)


async def check_budget(
    client_id: UUID, *, mailer: SmtpMailer | None = None, now: datetime | None = None
) -> BudgetRun:
    now = now or datetime.now(UTC)
    month = now.astimezone(UTC).strftime("%Y-%m")
    ctx = TenantContext.system(client_id)

    # 1. read
    async with client_session(client_id) as db:
        client = await db.get(Client, client_id)
        if client is None or client.monthly_budget_usd is None:
            return BudgetRun(client_id, "no_budget")
        budget = client.monthly_budget_usd
        spend = sum((await month_to_date_spend(db, ctx, now)).values(), Decimal(0))
        level = level_for(spend, budget)
        if level is None:
            return BudgetRun(client_id, "ok", None, spend)
        sent_levels = {
            (row or {}).get("level")
            for row in await db.scalars(
                select(AuditLog.details).where(
                    AuditLog.client_id == client_id,
                    AuditLog.action == ACTION,
                    AuditLog.created_at >= _month_start(now),
                )
            )
        }
        if any(LEVELS.index(lv) >= LEVELS.index(level) for lv in sent_levels if lv in LEVELS):
            return BudgetRun(client_id, "already_sent", level, spend)
        to = await alerts.recipients(db, client_id)
        content = message(client, level, spend, budget)

    log.warning("ALERT budget %s client=%s spend=%.2f budget=%.2f", level, client_id, spend, budget)

    # 2. send, outside any transaction
    sent, failed = await alerts.send(client_id, to, content, mailer or SmtpMailer())
    outcome = "sent" if sent else "failed" if failed else "no_channel"
    if outcome == "failed":
        return BudgetRun(client_id, outcome, level, spend)

    # 3. record
    async with client_session(client_id) as db:
        audit.record(
            db,
            ctx,
            ACTION,
            target_type="client",
            target_id=client_id,
            details={
                "month": month,
                "level": level,
                "spend_usd": str(spend),
                "budget_usd": str(budget),
                "sent": sent,
                "failed": failed,
            },
        )
        await db.commit()
    return BudgetRun(client_id, outcome, level, spend)


async def clients_with_budgets() -> list[UUID]:
    async with system_session() as db:
        return list(
            await db.scalars(select(Client.id).where(Client.monthly_budget_usd.is_not(None)))
        )
