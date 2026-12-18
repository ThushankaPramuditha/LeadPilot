"use client";

import { useState } from "react";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  api,
  ApiError,
  type IntegrationOut,
  type IntegrationProvider,
  type IntegrationSaved,
} from "@/lib/api/client";

// Run on LeadPilot's own accounts: the client sees their state, never a key.
const MANAGED: { id: IntegrationProvider; label: string; help: string }[] = [
  { id: "apollo", label: "Lead search (Apollo)", help: "Finds people who match your ideal customer." },
  { id: "verifier", label: "Email checks (MillionVerifier)", help: "Checks every email before it is used." },
  { id: "heyreach", label: "LinkedIn sending (HeyReach)", help: "Sends your LinkedIn invites and messages." },
  { id: "instantly", label: "Email sending (Instantly)", help: "Sends your emails from your inboxes." },
];

// Connected by the client with their own key or URL.
const PROVIDERS: { id: IntegrationProvider; label: string; help: string; keyName?: string }[] = [
  {
    id: "slack",
    label: "Slack (optional)",
    help:
      "Interested-lead alerts. Create an incoming webhook for a channel in Slack and paste its " +
      "URL (https://hooks.slack.com/...). A test message is posted when you connect.",
    keyName: "webhook URL",
  },
];

// Which provider events LeadPilot uses (§10.5); others are stored and ignored.
const WEBHOOK_EVENTS: Partial<Record<IntegrationProvider, string>> = {
  heyreach: "MESSAGE_REPLY_RECEIVED (or EVERY_MESSAGE_REPLY_RECEIVED), CONNECTION_REQUEST_ACCEPTED",
  instantly: "reply_received, email_bounced, lead_unsubscribed (or all_events)",
};

function ProviderRow({
  provider,
  label,
  help,
  keyName = "API key",
  current,
  onSaved,
}: {
  provider: IntegrationProvider;
  label: string;
  help: string;
  keyName?: string;
  current?: IntegrationOut;
  onSaved: () => void;
}) {
  const [key, setKey] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [saved, setSaved] = useState<IntegrationSaved | null>(null);

  async function save() {
    setBusy(true);
    setError(null);
    try {
      setSaved(await api.saveIntegration(provider, key.trim()));
      setKey("");
      onSaved();
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "Saving failed");
    } finally {
      setBusy(false);
    }
  }

  const webhookUrl = saved?.webhook_url ?? current?.webhook_url;
  return (
    <div className="integration">
      <div className="integration-head">
        <strong>{label}</strong>
        <Badge
          variant={
            current?.status === "active"
              ? "success"
              : current?.status === "invalid"
                ? "destructive"
                : "secondary"
          }
        >
          {current?.status === "active"
            ? "Connected"
            : current?.status === "invalid"
              ? "Key rejected"
              : (current?.status ?? "Not connected")}
        </Badge>
        <span className="muted small basis-full">{help}</span>
      </div>
      <div className="draft-row">
        <input
          type="password"
          autoComplete="off"
          placeholder={current ? `Paste a new ${keyName} to replace the saved one` : `Paste ${keyName}`}
          value={key}
          onChange={(e) => setKey(e.target.value)}
          disabled={busy}
        />
        <Button onClick={save} disabled={busy || key.trim().length < 8}>
          {busy ? "Checking…" : current ? `Replace ${keyName}` : "Connect"}
        </Button>
      </div>
      {error && <p className="error">{error}</p>}
      {webhookUrl && (
        <p className="small">
          Webhook URL: <code>{webhookUrl}</code>
        </p>
      )}
      {webhookUrl && WEBHOOK_EVENTS[provider] && (
        <p className="small muted">Send these events: {WEBHOOK_EVENTS[provider]}.</p>
      )}
      {saved?.webhook_secret && webhookUrl && (
        <div className="secret">
          <strong>Webhook secret: copy it now, it is shown only once.</strong>
          {provider === "heyreach" ? (
            <>
              <span className="small muted">
                HeyReach cannot send a secret header, so use this full URL as the webhook URL:
              </span>
              <code>{`${webhookUrl}?token=${saved.webhook_secret}`}</code>
            </>
          ) : (
            <>
              <code>{saved.webhook_secret}</code>
              <span className="small muted">
                In {label}, add a custom header <code>X-Webhook-Secret</code> with this value to
                the webhook.
              </span>
            </>
          )}
        </div>
      )}
    </div>
  );
}

function ManagedRow({ label, help, current }: { label: string; help: string; current?: IntegrationOut }) {
  const [variant, text] =
    current?.status === "active"
      ? (["success", "Ready"] as const)
      : current?.status === "invalid"
        ? (["destructive", "Paused: LeadPilot is fixing it"] as const)
        : (["secondary", "Being set up by LeadPilot"] as const);
  return (
    <div className="integration">
      <div className="integration-head">
        <strong>{label}</strong>
        <Badge variant={variant}>{text}</Badge>
        <span className="muted small basis-full">{help}</span>
      </div>
    </div>
  );
}

export function IntegrationsSection({
  integrations,
  onChanged,
}: {
  integrations: IntegrationOut[];
  onChanged: () => void;
}) {
  const byProvider = new Map(integrations.map((i) => [i.provider, i]));
  return (
    <section className="card section">
      <h2>Sending tools</h2>
      <p className="muted small">
        Lead search, email checks and sending run on LeadPilot&apos;s accounts: there are no
        keys to enter.
      </p>
      {MANAGED.map((p) => (
        <ManagedRow key={p.id} label={p.label} help={p.help} current={byProvider.get(p.id)} />
      ))}
      <p className="muted small">
        Optional: connect Slack to hear about interested replies. The URL is checked, then
        stored encrypted, and never shown again.
      </p>
      {PROVIDERS.map((p) => (
        <ProviderRow
          key={p.id}
          provider={p.id}
          label={p.label}
          help={p.help}
          keyName={p.keyName}
          current={byProvider.get(p.id)}
          onSaved={onChanged}
        />
      ))}
    </section>
  );
}
