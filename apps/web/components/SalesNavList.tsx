"use client";

import { ListPlus } from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";

import { IconTile } from "@/components/IconTile";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { api, ApiError, type SalesNavOrder } from "@/lib/api/client";

const MIN = 25;
const MAX = 2500;
const OPEN = new Set(["pending", "queued", "allocating", "scraping", "exporting", "mirroring", "completed"]);

function statusText(o: SalesNavOrder): { text: string; tone: "muted" | "ok" | "bad" } {
  if (o.status === "imported")
    return {
      text: `Done: ${o.leads_created} new lead(s)${o.duplicates ? `, ${o.duplicates} already in your list` : ""}`,
      tone: "ok",
    };
  if (["failed", "cancelled", "invalid_cookie"].includes(o.status))
    return { text: `Stopped${o.error ? `: ${o.error}` : ""}`, tone: "bad" };
  if (o.status === "completed") return { text: "Adding the people as leads…", tone: "muted" };
  if (["scraping", "exporting", "mirroring"].includes(o.status))
    return { text: `Collecting people (${o.scraped} so far)…`, tone: "muted" };
  return { text: "Waiting to start…", tone: "muted" };
}

/** Turn a Sales Navigator people search into leads (Copilot). Runs on the provider's
 * LinkedIn accounts, never the team's. Never names the data provider. */
export function SalesNavList({ onImported }: { onImported: () => void }) {
  const [url, setUrl] = useState("");
  const [count, setCount] = useState("100");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [orders, setOrders] = useState<SalesNavOrder[] | null>(null);
  // The parent's callback changes every render: keep the latest without reloading.
  const onImportedRef = useRef(onImported);
  useEffect(() => {
    onImportedRef.current = onImported;
  }, [onImported]);

  const load = useCallback(async () => {
    try {
      const next = await api.salesNavLists();
      setOrders((prev) => {
        const wasOpen = new Set((prev ?? []).filter((o) => OPEN.has(o.status)).map((o) => o.id));
        if (next.some((o) => o.status === "imported" && wasOpen.has(o.id))) onImportedRef.current();
        return next;
      });
    } catch {
      setOrders((prev) => prev ?? []);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  const anyOpen = (orders ?? []).some((o) => OPEN.has(o.status));
  useEffect(() => {
    if (!anyOpen) return;
    const timer = window.setInterval(() => void load(), 30_000);
    return () => window.clearInterval(timer);
  }, [anyOpen, load]);

  const n = Number(count);
  const valid =
    Number.isInteger(n) && n >= MIN && n <= MAX && url.includes("linkedin.com/sales/search/people");

  async function start() {
    setBusy(true);
    setError(null);
    try {
      await api.startSalesNavList(url.trim(), n);
      setUrl("");
      await load();
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "The list could not be started. Try again.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="card flex flex-col gap-4">
      <div className="flex items-start gap-4">
        <IconTile icon={ListPlus} />
        <div className="min-w-0 flex-1">
          <h3>Leads from a Sales Navigator search</h3>
          <p className="small muted">
            Build a people search in Sales Navigator, copy the URL of its results and paste it
            here. The people arrive as new leads when the list is ready (minutes to a few
            hours), then go through the usual checks. Your LinkedIn account is never used.
          </p>
        </div>
      </div>
      <label className="flex flex-col gap-1.5 text-sm font-medium text-rocket-ink">
        Search URL
        <Input
          type="url"
          placeholder="https://www.linkedin.com/sales/search/people?query=…"
          value={url}
          onChange={(e) => setUrl(e.target.value)}
          disabled={busy}
        />
      </label>
      <div className="flex flex-wrap items-end gap-2">
        <label className="flex flex-col gap-1.5 text-sm font-medium text-rocket-ink">
          How many people at most
          <Input
            type="number"
            min={MIN}
            max={MAX}
            className="w-28"
            value={count}
            onChange={(e) => setCount(e.target.value)}
            disabled={busy}
          />
        </label>
        <Button onClick={start} disabled={busy || !valid}>
          <ListPlus aria-hidden />
          {busy ? "Starting…" : "Get these leads"}
        </Button>
      </div>
      <p className="small muted">
        {MIN} to {MAX} people. Use a results URL, not a saved search.
      </p>
      {error && <p className="issue-blocker">{error}</p>}

      {orders && orders.length > 0 && (
        <ul className="m-0 flex list-none flex-col gap-1 p-0">
          {orders.slice(0, 5).map((o) => {
            const s = statusText(o);
            return (
              <li key={o.id} className="flex items-center justify-between gap-3 text-sm">
                <span className="min-w-0 truncate text-subtle" title={o.search_url}>
                  {new Date(o.created_at).toLocaleString()} · up to {o.limit}
                </span>
                <span
                  className={`shrink-0 ${s.tone === "ok" ? "text-rocket-ink" : s.tone === "bad" ? "text-danger" : "text-subtle"}`}
                >
                  {s.text}
                </span>
              </li>
            );
          })}
        </ul>
      )}
    </div>
  );
}
