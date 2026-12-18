"""Alert channels: Slack incoming webhooks and SMTP email (CLS-03)."""

from app.providers.notify.email import SmtpMailer
from app.providers.notify.slack import SlackWebhook

__all__ = ["SlackWebhook", "SmtpMailer"]
