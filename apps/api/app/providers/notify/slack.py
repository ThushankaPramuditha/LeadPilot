"""Slack incoming webhook. Docs: https://api.slack.com/messaging/webhooks.

The client's webhook URL is its "API key" (stored encrypted in ``integrations``,
provider ``slack``). Only ``https://hooks.slack.com/`` URLs are accepted, so a saved
value can never make the server call an arbitrary address. The URL is itself the
secret: never log it (httpx logging stays at WARNING).

``POST <url>`` with ``{"text": ...}`` answers 200 ``ok``; a revoked or wrong URL
answers 403/404/410 with ``invalid_token``, ``no_service`` or ``channel_not_found``.
"""

from app.providers.http import ProviderAuthError, ProviderError, ProviderHTTP

ALLOWED_PREFIX = "https://hooks.slack.com/"


class SlackWebhook:
    name = "slack"

    def __init__(self, url: str, http: ProviderHTTP | None = None) -> None:
        if not url.startswith(ALLOWED_PREFIX):
            raise ProviderError(
                self.name, "use a Slack incoming-webhook URL (https://hooks.slack.com/...)"
            )
        self._http = http or ProviderHTTP(self.name, url, {})

    async def send(self, text: str) -> None:
        await self._http.request("POST", "", json={"text": text})

    async def check_credentials(self) -> bool:
        """Posts a one-line test message: Slack has no read-only check for webhooks."""
        try:
            await self.send("LeadPilot is connected: interested-lead alerts will be posted here.")
        except ProviderAuthError:
            return False
        except ProviderError as exc:
            if exc.status_code in (404, 410):
                return False
            raise
        return True
