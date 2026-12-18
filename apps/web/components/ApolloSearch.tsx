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
  if (reason === "Apollo not connected")
    return {
      text: "Apollo isn't connected, or its key was rejected.",
      fix: { href: "/onboarding#tools", label: "Connect Apollo" },
    };
  if (reason === "monthly budget reached")
    return {
      text: "This month's budget is used up, so paid searches are paused.",
      fix: { href: "/onboarding#profile", label: "Change the budget" },
    };
  if (reason.startsWith("no more search results"))
    return {
      text: "Apollo has no more people matching your ideal customer. Widen the titles, industries, locations or company size.",
      fix: { href: "/onboarding#profile", label: "Edit the profile" },
    };
  if (reason.startsWith("another Apollo search"))
    return { text: "A search is already running for your company. Try again in a minute." };
  return { text: reason };
}

/** Find leads from Apollo now, instead of waiting for the daily run. */
export function ApolloSearch({ onFound }: { onFound: (run: SourcingRun) => void }) {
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
          <h3>Find leads from Apollo</h3>
          <p className="small muted">
            Searches Apollo now for people matching your ideal customer, instead of waiting
            for the daily run. Costs about one Apollo credit per new person, and counts toward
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
            aria-describedby="apollo-limit-hint"
          />
        </label>
        <Button onClick={find} disabled={busy || !valid}>
          <Search aria-hidden />
          {busy ? "Searching… (up to a minute)" : "Find leads now"}
        </Button>
      </div>
      <p id="apollo-limit-hint" className="small muted">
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
            {` · ${result.credits_used} Apollo credit(s) used`}.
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
              Apollo returned no one new this time. Try again later or widen your ideal customer.
            </span>
          )}
          {result.error && (
            <span className="text-xs text-danger">
              Apollo stopped part-way: {result.error}. Leads found before that were kept.
            </span>
          )}
        </div>
      )}
    </div>
  );
}
