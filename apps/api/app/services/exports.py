"""CSV hand-off of approved leads, one channel per file (§10.3, SEC-05).

Until HeyReach / Instantly are connected, approved leads can be downloaded and
imported into the sending tool by hand. The columns are the lead's identity plus the
§10.1 variables, named exactly as the campaigns must use them.

``mark_sent=False`` is a read-only download. ``mark_sent=True`` hands the leads off:
each is recorded as sent on that channel (``via = csv``) and moves to `in_sequence`,
so the push job never sends them a second time once the tool is connected. Both are
audited. Suppression is re-checked first (CMP-04); suppressed leads are left out.
"""

import csv
import io
from datetime import UTC, datetime

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.writing.schemas import CHANNEL_VARIABLES
from app.core import audit
from app.core.tenancy import TenantContext
from app.models.enums import Channel
from app.models.lead import Lead
from app.models.message_set import MessageSet
from app.services.sending import mark_sent, pending, suppression_for

IDENTITY: dict[Channel, tuple[str, ...]] = {
    Channel.LINKEDIN: (
        "linkedin_url",
        "first_name",
        "last_name",
        "company_name",
        "title",
        "email",
        "location",
    ),
    Channel.EMAIL: ("email", "first_name", "last_name", "company_name", "title", "location"),
}
MAX_ROWS = 5000


def columns(channel: Channel) -> tuple[str, ...]:
    return IDENTITY[channel] + CHANNEL_VARIABLES[channel]


def _cell(value: str | None) -> str:
    """Spreadsheet formula guard: a cell starting with = + - @ is read as a formula."""
    text = value or ""
    return "'" + text if text[:1] in ("=", "+", "-", "@", "\t", "\r") else text


async def export_approved(
    db: AsyncSession,
    ctx: TenantContext,
    channel: Channel,
    *,
    mark_as_sent: bool,
    now: datetime | None = None,
) -> tuple[str, int]:
    """CSV text and the number of leads in it."""
    now = now or datetime.now(UTC)
    query = (
        select(MessageSet, Lead)
        .join(Lead, Lead.id == MessageSet.lead_id)
        .where(*pending(ctx.client_id, channel))
        .order_by(MessageSet.approved_at, MessageSet.id)
        .limit(MAX_ROWS)
    )
    if mark_as_sent:
        # Leave out sets the push job is sending right now; lock the rest.
        query = query.where(
            or_(MessageSet.push_claimed_until.is_(None), MessageSet.push_claimed_until < now)
        ).with_for_update(of=MessageSet)

    out = io.StringIO()
    writer = csv.writer(out)
    header = columns(channel)
    writer.writerow(header)
    count = 0
    for message_set, lead in (await db.execute(query)).all():
        if await suppression_for(db, ctx, lead) is not None:
            continue
        values = {
            **{name: getattr(lead, name) for name in IDENTITY[channel]},
            **message_set.variables,
        }
        writer.writerow([_cell(values.get(name)) for name in header])
        count += 1
        if mark_as_sent:
            await mark_sent(db, message_set, lead, channel, "csv", now, ctx.actor)

    audit.record(
        db,
        ctx,
        "leads.exported",
        target_type="client",
        target_id=ctx.client_id,
        details={"channel": channel.value, "leads": count, "marked_sent": mark_as_sent},
    )
    await db.commit()
    return out.getvalue(), count
