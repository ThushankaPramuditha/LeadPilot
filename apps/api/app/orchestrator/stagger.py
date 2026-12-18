"""Email stagger (ORC-03, §10.3): email starts EMAIL_STAGGER_DAYS after LinkedIn.

The delay applies only when the lead will get LinkedIn too: the set has LinkedIn
messages, the lead has a LinkedIn URL and the client's LinkedIn sending is ready.
Otherwise (one channel only, or LinkedIn not connected) email goes without delay.
LinkedIn sent by hand (CSV hand-off) also starts the clock.
"""

from datetime import datetime, timedelta

from sqlalchemy import ColumnElement, or_

from app.models.lead import Lead
from app.models.message_set import MessageSet


def email_due(now: datetime, stagger: timedelta, linkedin_ready: bool) -> ColumnElement[bool]:
    sent_long_enough = MessageSet.pushed_linkedin_at <= now - stagger
    if not linkedin_ready:  # LinkedIn may still have been sent by hand
        return or_(MessageSet.pushed_linkedin_at.is_(None), sent_long_enough)
    return or_(
        ~MessageSet.variables.has_key("li_invite"),
        Lead.linkedin_url.is_(None),
        sent_long_enough,
    )
