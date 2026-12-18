"use client";

import { Pause, Rocket } from "lucide-react";
import { useState } from "react";

import { Button } from "@/components/ui/button";
import { api, ApiError, type ClientOverview } from "@/lib/api/client";

/** Onboarding step 5: start LeadPilot (find leads now, then every day), or pause it. */
export function StartSection({
  overview,
  onSaved,
}: {
  overview: ClientOverview;
  onSaved: (o: ClientOverview) => void;
}) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const { setup, profile } = overview;
  const started = Boolean(profile.started_at);
  const blockers = setup.start_blockers ?? [];
  const senders = (setup.connected_linkedin ?? 0) + (setup.connected_inboxes ?? 0);

  async function act(go: () => Promise<ClientOverview>, fallback: string) {
    setBusy(true);
    setError(null);
    try {
      onSaved(await go());
    } catch (e) {
      setError(e instanceof ApiError ? e.message : fallback);
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="card section flex flex-col gap-4" aria-labelledby="start-title">
      <div className="flex flex-col gap-1">
        <h2 id="start-title">5. Start</h2>
        <p className="small muted m-0">
          {started
            ? `LeadPilot is running: it finds up to ${profile.daily_lead_quota} new leads a day, researches them and writes their messages.`
            : "LeadPilot finds your first leads right away, then new ones every day, and writes their messages."}
        </p>
      </div>

      {!started && blockers.length > 0 && (
        <div className="flex flex-col gap-1">
          <span className="label">Before you start</span>
          <ul className="small m-0 flex list-disc flex-col gap-1 pl-5">
            {blockers.map((b) => (
              <li key={b}>{b[0].toUpperCase() + b.slice(1)}</li>
            ))}
          </ul>
        </div>
      )}
      {senders === 0 && (
        <p className="small muted m-0">
          No LinkedIn account or inbox is connected yet (step 3): messages are written but wait
          until one is.
        </p>
      )}
      {profile.mode === "copilot" && (
        <p className="small muted m-0">
          Copilot: you approve each message set on the Review page before it is sent.
        </p>
      )}

      <div className="actions">
        {started ? (
          <Button
            variant="outline"
            onClick={() => act(api.pauseClient, "Could not pause")}
            disabled={busy}
          >
            <Pause className="size-4 stroke-[1.5]" aria-hidden />
            {busy ? "Pausing…" : "Pause finding leads"}
          </Button>
        ) : (
          <Button
            onClick={() => act(api.startClient, "Could not start")}
            disabled={busy || blockers.length > 0}
          >
            <Rocket className="size-4 stroke-[1.5]" aria-hidden />
            {busy ? "Starting…" : "Start LeadPilot"}
          </Button>
        )}
        {started && profile.started_at && (
          <span className="small muted">
            Running since {new Date(profile.started_at).toLocaleDateString()}
          </span>
        )}
        {error && <span className="error">{error}</span>}
      </div>
    </section>
  );
}
