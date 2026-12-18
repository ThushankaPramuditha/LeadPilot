"""SMTP email for alerts (stdlib ``smtplib`` in a thread; no extra dependency).

Configured by SMTP_HOST, SMTP_PORT, SMTP_USERNAME, SMTP_PASSWORD, SMTP_FROM and
SMTP_STARTTLS. With no SMTP_HOST, email alerts are skipped (and logged).
"""

import asyncio
import smtplib
import ssl
from email.message import EmailMessage

from app.config import get_settings
from app.providers.http import ProviderUnavailable

TIMEOUT = 20


class SmtpMailer:
    name = "smtp"

    @staticmethod
    def configured() -> bool:
        s = get_settings()
        return bool(s.smtp_host and s.smtp_from)

    async def send(self, to: list[str], subject: str, body: str) -> None:
        if not to:
            return
        message = EmailMessage()
        message["From"] = get_settings().smtp_from
        message["To"] = ", ".join(to)
        message["Subject"] = subject
        message.set_content(body)
        try:
            await asyncio.to_thread(self._send, message)
        except (OSError, smtplib.SMTPException) as exc:
            raise ProviderUnavailable(self.name, type(exc).__name__) from exc

    @staticmethod
    def _send(message: EmailMessage) -> None:
        s = get_settings()
        with smtplib.SMTP(s.smtp_host, s.smtp_port, timeout=TIMEOUT) as smtp:
            if s.smtp_starttls:
                smtp.starttls(context=ssl.create_default_context())
            if s.smtp_username:
                smtp.login(s.smtp_username, s.smtp_password)
            smtp.send_message(message)
