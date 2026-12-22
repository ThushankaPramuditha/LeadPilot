"use client";

import { Swords } from "lucide-react";
import { useCallback, useEffect, useState } from "react";

import { IconTile } from "@/components/IconTile";
import { Button } from "@/components/ui/button";
import { api, ApiError, type Competitors } from "@/lib/api/client";

const ADMIN_ROLES = new Set(["client_admin", "platform_admin"]);

/**
 * Competitors found automatically from the profile. Every week, people who react to or
 * comment on their LinkedIn posts become leads (when they fit the profile). Nothing to
 * set up: Remove is only for a wrong one, and it never comes back.
 */
export function CompetitorsCard() {
  const [data, setData] = useState<Competitors | null>(null);
  const [admin, setAdmin] = useState(false);
  const [busy, setBusy] = useState<string | null>(null);
  const [message, setMessage] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      setData(await api.competitors());
    } catch {
      setData((prev) => prev ?? { competitors: [], found_at: null, engagers_checked_at: null, refresh_queued: false });
    }
  }, []);

  useEffect(() => {
    void load();
    api
      .me()
      .then((me) => setAdmin(ADMIN_ROLES.has(me.role)))
      .catch(() => setAdmin(false));
  }, [load]);

  async function remove(id: string, name: string) {
    if (!window.confirm(`Remove ${name}? It won't be used or suggested again.`)) return;
    setBusy(id);
    setError(null);
    try {
      await api.removeCompetitor(id);
      await load();
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "Could not remove it. Try again.");
    } finally {
      setBusy(null);
    }
  }

  async function refresh() {
    setBusy("refresh");
    setError(null);
    setMessage(null);
    try {
      const next = await api.refreshCompetitors();
      setData(next);
      setMessage(
        next.refresh_queued
          ? "Looking for competitors again. This takes a few minutes; reload the page later."
          : "Couldn't start it right now. It runs automatically within a day.",
      );
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "Could not start it. Try again.");
    } finally {
      setBusy(null);
    }
  }

  const list = data?.competitors ?? [];
  return (
    <div className="card flex flex-col gap-4">
      <div className="flex items-start gap-4">
        <IconTile icon={Swords} />
        <div className="min-w-0 flex-1">
          <h3>Competitors</h3>
          <p className="small muted">
            Found automatically from your profile and refreshed every month. Each week, people
            who react to or comment on their LinkedIn posts become leads when they fit your
            ideal customer. A competitor whose audience rarely fits is paused automatically.
            Messages never mention the competitor or the post.
          </p>
        </div>
      </div>

      {data === null ? (
        <p className="small muted">Loading…</p>
      ) : list.length === 0 ? (
        <p className="small muted">
          {data.found_at
            ? "No competitors with a LinkedIn page were found. Adding your website and a clear offer to the profile helps."
            : "Not looked for yet. This starts automatically once the profile is saved and lead finding is on."}
        </p>
      ) : (
        <ul className="m-0 flex list-none flex-col gap-2 p-0">
          {list.map((c) => (
            <li key={c.id} className="flex items-start justify-between gap-3 text-sm">
              <div className="min-w-0">
                <a href={c.linkedin_url} target="_blank" rel="noopener noreferrer" className="font-medium">
                  {c.name}
                </a>
                {c.domain && <span className="text-subtle"> · {c.domain}</span>}
                {c.reason && <p className="small muted m-0">{c.reason}</p>}
                {(c.leads_found ?? 0) > 0 && (
                  <p className="small m-0 text-subtle">
                    {c.leads_qualified} of {c.leads_found} of its engagers fit
                  </p>
                )}
                {c.paused_reason && <p className="small m-0 issue-suggestion">{c.paused_reason}</p>}
              </div>
              {admin && (
                <Button
                  variant="ghost"
                  size="sm"
                  onClick={() => remove(c.id, c.name)}
                  disabled={busy !== null}
                >
                  {busy === c.id ? "Removing…" : "Remove"}
                </Button>
              )}
            </li>
          ))}
        </ul>
      )}

      <div className="flex flex-wrap items-center justify-between gap-2">
        <p className="small muted m-0">
          {data?.found_at ? `Found ${new Date(data.found_at).toLocaleDateString()}` : ""}
          {data?.engagers_checked_at
            ? ` · posts checked ${new Date(data.engagers_checked_at).toLocaleDateString()}`
            : ""}
        </p>
        {admin && (
          <Button variant="outline" size="sm" onClick={refresh} disabled={busy !== null}>
            {busy === "refresh" ? "Starting…" : "Find again"}
          </Button>
        )}
      </div>
      {message && <p className="small muted">{message}</p>}
      {error && <p className="issue-blocker">{error}</p>}
    </div>
  );
}
