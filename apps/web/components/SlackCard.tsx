"use client";

import { BellRing } from "lucide-react";
import { useCallback, useEffect, useState } from "react";

import { IconTile } from "@/components/IconTile";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { api, ApiError, type IntegrationOut } from "@/lib/api/client";

/** Settings → Slack alerts: the client's own channel for interested-lead alerts. The URL
 * is checked (a test message is posted), stored encrypted and never shown again. */
export function SlackCard() {
  const [current, setCurrent] = useState<IntegrationOut | undefined>();
  const [url, setUrl] = useState("");
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(() => {
    api
      .listIntegrations()
      .then((list) => setCurrent(list.find((i) => i.provider === "slack")))
      .catch(() => setCurrent(undefined));
  }, []);

  useEffect(() => load(), [load]);

  async function save() {
    setBusy(true);
    setMessage(null);
    setError(null);
    try {
      await api.saveIntegration("slack", url.trim());
      setUrl("");
      setMessage("Connected: a test message was posted to the channel");
      load();
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "Could not connect Slack");
    } finally {
      setBusy(false);
    }
  }

  const [variant, text] =
    current?.status === "active"
      ? (["success", "Connected"] as const)
      : current?.status === "invalid"
        ? (["destructive", "Not working: paste a new URL"] as const)
        : (["secondary", "Not connected"] as const);

  return (
    <section className="card section flex flex-col gap-4" aria-labelledby="slack-title">
      <header className="flex items-start gap-4">
        <IconTile icon={BellRing} />
        <div className="flex flex-col gap-1">
          <h2 id="slack-title" className="flex items-center gap-2">
            Slack alerts <Badge variant={variant}>{text}</Badge>
          </h2>
          <p className="small muted m-0">
            Optional: hear about interested replies in a Slack channel. In Slack, create an
            incoming webhook for the channel and paste its URL (https://hooks.slack.com/…).
          </p>
        </div>
      </header>
      <div className="draft-row">
        <input
          type="password"
          autoComplete="off"
          placeholder={current ? "Paste a new webhook URL to replace the saved one" : "Paste webhook URL"}
          value={url}
          onChange={(e) => setUrl(e.target.value)}
          disabled={busy}
        />
        <Button onClick={save} disabled={busy || url.trim().length < 8}>
          {busy ? "Checking…" : current ? "Replace" : "Connect"}
        </Button>
      </div>
      {message && <p className="ok m-0">{message}</p>}
      {error && <p className="error m-0">{error}</p>}
    </section>
  );
}
