"use client";

import { Search } from "lucide-react";
import Link from "next/link";
import { useState } from "react";

import { IconTile } from "@/components/IconTile";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { api, ApiError, type SourcingRun } from "@/lib/api/client";

const MAX = 100;

/** Why the API searched nothing, in plain words, with where to fix it. */
function skippedText(reason: string): { text: string; fix?: { href: string; label: string } } {
  if (reason === "profile incomplete")
    return {
      text: "Your profile needs an offer and an ideal customer first.",
      fix: { href: "/onboarding#profile", label: "Complete the profile" },
    };
  if (reason === "lead search is not set up")
    return { text: "Lead search isn't available yet. LeadPilot is setting it up; try again later." };
  if (reason === "monthly budget reached")
    return {
      text: "This month's budget is used up, so paid searches are paused.",
      fix: { href: "/onboarding#profile", label: "Change the budget" },
    };
  if (reason.startsWith("no more search results"))
    return {
      text: "No more people match your ideal customer right now. Widen the titles, industries, locations or company size.",
      fix: { href: "/onboarding#profile", label: "Edit the profile" },
    };
  if (reason.startsWith("another lead search"))
    return { text: "A search is already running for your company. Try again in a minute." };
  return { text: reason };
}

/** Find more leads now, on top of the daily run. Never names the data source. */
export function LeadSearch({ onFound }: { onFound: (run: SourcingRun) => void }) {
  const [count, setCount] = useState("10");
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<SourcingRun | null>(null);
  const [error, setError] = useState<string | null>(null);

  const n = Number(count);
  const valid = Number.isInteger(n) && n >= 1 && n <= MAX;

  async function find() {
    setBusy(true);
    setError(null);
    setResult(null);
    try {
      const run = await api.findLeads(n);
      setResult(run);
      if (run.created > 0) onFound(run);
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "The search failed. Try again.");
    } finally {
      setBusy(false);
    }
  }

  const skipped = result?.skipped ? skippedText(result.skipped) : null;

  return (
    <div className="card flex flex-col gap-4">
      <div className="flex items-start gap-4">
        <IconTile icon={Search} />
        <div className="min-w-0 flex-1">
          <h3>Find more leads now</h3>
          <p className="small muted">
            LeadPilot already finds new leads for you every day. Use this to get more right
            away: it looks for people matching your ideal customer and counts toward
            today&apos;s quota.
          </p>
        </div>
      </div>
      <div className="flex flex-wrap items-end gap-2">
        <label className="flex flex-col gap-1.5 text-sm font-medium text-rocket-ink">
          How many
          <Input
            type="number"
            min={1}
            max={MAX}
            className="w-28"
            value={count}
            onChange={(e) => setCount(e.target.value)}
            disabled={busy}
            aria-describedby="lead-search-limit-hint"
          />
        </label>
        <Button onClick={find} disabled={busy || !valid}>
          <Search aria-hidden />
          {busy ? "Searching… (up to a minute)" : "Find leads now"}
        </Button>
      </div>
      <p id="lead-search-limit-hint" className="small muted">
        1 to {MAX} at a time.
      </p>

      {error && <p className="issue-blocker">{error}</p>}
      {skipped && (
        <p className="issue-suggestion">
          {skipped.text}{" "}
          {skipped.fix && <Link href={skipped.fix.href}>{skipped.fix.label}</Link>}
        </p>
      )}
      {result && !result.skipped && (
        <div role="status" className="flex flex-col gap-1 rounded-md bg-surface-ice px-3 py-2 text-sm text-rocket-ink">
          <span>
            <strong>{result.created}</strong> new lead(s) added
            {result.duplicates > 0 && `, ${result.duplicates} already in your list skipped`}
            .
          </span>
          {result.created > 0 && (
            <span className="text-xs text-subtle">
              {result.checks_queued
                ? "They're being checked now; qualified leads are researched and written next."
                : "They'll be checked within 10 minutes; qualified leads are then researched and written."}
            </span>
          )}
          {result.created === 0 && result.requested > 0 && !result.error && (
            <span className="text-xs text-subtle">
              No one new was found this time. Try again later or widen your ideal customer.
            </span>
          )}
          {result.error && (
            <span className="text-xs text-danger">
              The search stopped part-way. Leads found before that were kept; try again later.
            </span>
          )}
        </div>
      )}
    </div>
  );
}
