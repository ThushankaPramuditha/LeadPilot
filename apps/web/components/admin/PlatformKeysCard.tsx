"use client";

import { KeyRound } from "lucide-react";
import { useEffect, useState } from "react";

import { IconTile } from "@/components/IconTile";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  api,
  ApiError,
  type IntegrationProvider,
  type PlatformKey,
} from "@/lib/api/client";

const LABELS: Record<string, { label: string; help: string }> = {
  apollo: { label: "Apollo", help: "Lead search for every client." },
  loopster: {
    label: "Loopster",
    help: "Free lead search and free work emails, alongside Apollo. Use an editor key; it can stay \"can't start paid work\".",
  },
  verifier: { label: "MillionVerifier", help: "Email checks for every client." },
  vayne: {
    label: "Vayne",
    help: "Sales Navigator lists, run on Vayne's LinkedIn accounts. Needs cookieless access from Vayne.",
  },
  monid: {
    label: "Monid",
    help: "Company news for messages: funding rounds and LinkedIn posts. Optional.",
  },
  heyreach: {
    label: "HeyReach",
    help: "LinkedIn sending. Clients' LinkedIn accounts are connected in this workspace.",
  },
  instantly: {
    label: "Instantly",
    help: "Email sending. Clients' inboxes are connected in this workspace.",
  },
};

function statusBadge(status: PlatformKey["status"]) {
  if (status === "active") return <Badge variant="success">Active</Badge>;
  if (status === "invalid") return <Badge variant="destructive">Key rejected</Badge>;
  return <Badge variant="secondary">Not set</Badge>;
}

function SecretNotice({ provider, secret }: { provider: string; secret: string }) {
  return (
    <div className="secret">
      <strong>Webhook secret: copy it now, it is shown only once.</strong>
      <code>{secret}</code>
      {provider === "heyreach" ? (
        <span className="small muted">
          For each client, use that client&apos;s webhook URL (see Client sending below) with{" "}
          <code>?token=</code> and this secret appended.
        </span>
      ) : (
        <span className="small muted">
          In Instantly, add a custom header <code>X-Webhook-Secret</code> with this value to each
          client&apos;s webhook.
        </span>
      )}
    </div>
  );
}

function KeyRow({ item, onSaved }: { item: PlatformKey; onSaved: (k: PlatformKey) => void }) {
  const [key, setKey] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [secret, setSecret] = useState<string | null>(null);
  const info = LABELS[item.provider] ?? { label: item.provider, help: "" };

  async function save() {
    setBusy(true);
    setError(null);
    try {
      const saved = await api.admin.savePlatformKey(item.provider as IntegrationProvider, key.trim());
      setSecret(saved.webhook_secret ?? null);
      setKey("");
      onSaved(saved);
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "Saving failed");
    } finally {
      setBusy(false);
    }
  }

  async function rotate() {
    if (!window.confirm("Issue a new webhook secret? The current one stops working at once.")) return;
    setBusy(true);
    setError(null);
    try {
      const out = await api.admin.rotateWebhookSecret(item.provider as IntegrationProvider);
      setSecret(out.webhook_secret);
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "Could not issue a new secret");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="integration">
      <div className="integration-head">
        <strong>{info.label}</strong>
        {statusBadge(item.status)}
        <span className="muted small basis-full">{info.help}</span>
      </div>
      <div className="draft-row">
        <input
          type="password"
          autoComplete="off"
          placeholder={item.status ? "Paste a new API key to replace the saved one" : "Paste API key"}
          value={key}
          onChange={(e) => setKey(e.target.value)}
          disabled={busy}
          aria-label={`${info.label} API key`}
        />
        <Button onClick={save} disabled={busy || key.trim().length < 8}>
          {busy ? "Checking…" : item.status ? "Replace key" : "Save key"}
        </Button>
      </div>
      {item.sends_webhooks && item.has_webhook_secret && !secret && (
        <Button variant="outline" className="self-start" onClick={rotate} disabled={busy}>
          New webhook secret
        </Button>
      )}
      {secret && <SecretNotice provider={item.provider} secret={secret} />}
      {error && <p className="error">{error}</p>}
    </div>
  );
}

/** Admin → Platform keys: the provider accounts every client runs on. */
export function PlatformKeysCard() {
  const [keys, setKeys] = useState<PlatformKey[] | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    api.admin
      .platformKeys()
      .then(setKeys)
      .catch((e) => setError(e instanceof ApiError ? e.message : "Could not load the keys"));
  }, []);

  return (
    <section className="card section flex flex-col gap-4" aria-labelledby="platform-keys-title">
      <header className="flex items-start gap-4">
        <IconTile icon={KeyRound} />
        <div className="flex flex-col gap-1">
          <h2 id="platform-keys-title">Platform keys</h2>
          <p className="small muted m-0">
            LeadPilot&apos;s own accounts. Every client runs on these unless a client has its own
            key. Keys are checked with the provider, stored encrypted and never shown again.
          </p>
        </div>
      </header>
      {error && <p className="error">{error}</p>}
      {keys?.map((item) => (
        <KeyRow
          key={item.provider}
          item={item}
          onSaved={(saved) =>
            setKeys((all) => all?.map((k) => (k.provider === saved.provider ? saved : k)) ?? null)
          }
        />
      ))}
    </section>
  );
}
