"""Lead deduplication within a client: by normalised email and by normalised LinkedIn URL."""

from collections.abc import Collection

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.tenancy import TenantContext
from app.models.lead import Lead


async def existing_identities(
    db: AsyncSession,
    ctx: TenantContext,
    emails: Collection[str],
    linkedin_urls: Collection[str],
) -> tuple[set[str], set[str]]:
    """Which of these (normalised) emails / LinkedIn URLs already belong to a lead."""
    if not emails and not linkedin_urls:
        return set(), set()
    found_emails: set[str] = set()
    found_urls: set[str] = set()
    email_list, url_list = list(emails), list(linkedin_urls)
    # Chunk to keep the IN lists reasonable.
    for start in range(0, max(len(email_list), len(url_list)), 1000):
        e_chunk = email_list[start : start + 1000]
        u_chunk = url_list[start : start + 1000]
        rows = await db.execute(
            select(Lead.email, Lead.linkedin_url)
            .where(Lead.client_id == ctx.client_id)
            .where(or_(Lead.email.in_(e_chunk), Lead.linkedin_url.in_(u_chunk)))
        )
        for email, url in rows:
            if email is not None and email in emails:
                found_emails.add(email)
            if url is not None and url in linkedin_urls:
                found_urls.add(url)
    return found_emails, found_urls
