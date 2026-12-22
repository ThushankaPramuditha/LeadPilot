"use client";

import { useState } from "react";

import { api, ApiError, type ClientMode, type ClientOverview } from "@/lib/api/client";

const MODES: { mode: ClientMode; title: string; text: string }[] = [
  {
    mode: "copilot",
    title: "Copilot",
    text: "You approve every message set before anything is sent.",
  },
  {
    mode: "autopilot",
    title: "Autopilot",
    text: "Messages that pass QA are sent without waiting for approval.",
  },
];

export function ModeSection({
  mode,
  onSaved,
}: {
  mode: ClientMode;
  onSaved: (o: ClientOverview) => void;
}) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function choose(next: ClientMode) {
    if (next === mode) return;
    setBusy(true);
    setError(null);
    try {
      onSaved(await api.setMode(next));
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "Could not change mode");
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="card section">
      <h2>2. Approval mode</h2>
      <div className="mode-grid">
        {MODES.map((m) => (
          <button
            key={m.mode}
            className={m.mode === mode ? "mode selected" : "mode"}
            onClick={() => choose(m.mode)}
            disabled={busy}
          >
            <strong>{m.title}</strong>
            <span>{m.text}</span>
          </button>
        ))}
      </div>
      {error && <p className="error">{error}</p>}
    </section>
  );
}
