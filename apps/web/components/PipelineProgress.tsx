"use client";

import {
  Check,
  FileSearch,
  Inbox,
  Loader2,
  PenLine,
  ShieldCheck,
  X,
  type LucideIcon,
} from "lucide-react";
import Link from "next/link";
import { useEffect, useRef, useState } from "react";

import { Button } from "@/components/ui/button";
import { api, type Progress, type Stage } from "@/lib/api/client";
import { fullName } from "@/lib/format";
import { cn } from "@/lib/utils";

/** A batch of new leads to follow: from an Apollo search or a CSV upload. */
export interface Batch {
  label: string; // "10 leads from Apollo", "leads.csv"
  ids: string[];
  startedAt: number;
}

const STORAGE_KEY = "leadpilot.batch";
const POLL_MS = 3000;
const STALL_MS = 90_000; // nothing moved for this long: say why it may be waiting

export function loadBatch(): Batch | null {
  try {
    const raw = window.localStorage.getItem(STORAGE_KEY);
    return raw ? (JSON.parse(raw) as Batch) : null;
  } catch {
    return null;
  }
}

export function saveBatch(batch: Batch | null) {
  try {
    if (batch) window.localStorage.setItem(STORAGE_KEY, JSON.stringify(batch));
    else window.localStorage.removeItem(STORAGE_KEY);
  } catch {
    // private mode or full storage: the card still works for this visit
  }
}

// The steps a lead moves through. `rank` orders stages; rejected leads leave the track.
const STEPS: { label: string; hint: string; icon: LucideIcon }[] = [
  { label: "Checking", hint: "Verifying the email and scoring the fit", icon: ShieldCheck },
  { label: "Researching", hint: "Reading about the company and the person", icon: FileSearch },
  { label: "Writing & QA", hint: "Writing the messages and checking them", icon: PenLine },
  { label: "Ready", hint: "Waiting for your review, or approved", icon: Inbox },
];
const RANK: Record<Stage, number> = {
  checking: 0,
  researching: 1,
  writing: 2,
  review: 3,
  approved: 3,
  sent: 3,
  rejected: -1,
};
const STAGE_LABEL: Record<Stage, string> = {
  checking: "Checking",
  researching: "Researching",
  writing: "Writing & QA",
  review: "Ready for review",
  approved: "Approved",
  sent: "Sent",
  rejected: "Didn't qualify",
};

function StepIcon({ state, icon: Icon }: { state: "done" | "active" | "pending"; icon: LucideIcon }) {
  return (
    <span
      className={cn(
        "relative flex size-10 shrink-0 items-center justify-center rounded-md transition-colors duration-500",
        state === "done" && "bg-rocket-blue text-white",
        state === "active" && "bg-rocket-sky text-white",
        state === "pending" && "bg-surface-muted text-subtle",
      )}
      aria-hidden
    >
      {state === "active" && (
        <span className="absolute inset-0 animate-ping rounded-md bg-rocket-sky/40" />
      )}
      {state === "done" ? (
        <Check className="size-5 stroke-[1.5]" />
      ) : state === "active" ? (
        <Loader2 className="relative size-5 animate-spin stroke-[1.5]" />
      ) : (
        <Icon className="size-5 stroke-[1.5]" />
      )}
    </span>
  );
}

/** One lead's position on the four steps. */
function LeadTrack({ stage }: { stage: Stage }) {
  const rank = RANK[stage];
  return (
    <span className="flex items-center gap-1" aria-hidden>
      {STEPS.map((_, i) => (
        <span
          key={i}
          className={cn(
            "h-1.5 w-6 rounded-full transition-colors duration-500",
            rank < 0
              ? "bg-[var(--status-rejected-bg)]"
              : i < rank || (i === rank && rank === 3)
                ? "bg-rocket-blue"
                : i === rank
                  ? "animate-pulse bg-rocket-sky"
                  : "bg-surface-muted",
          )}
        />
      ))}
    </span>
  );
}

/**
 * Live view of a batch moving through the pipeline: polls POST /leads/progress until
 * every lead is ready, approved, sent or rejected.
 */
export function PipelineProgress({
  batch,
  onDismiss,
  onChange,
  onOpenLead,
}: {
  batch: Batch;
  onDismiss: () => void;
  onChange: () => void; // the counts moved: refresh the table
  onOpenLead: (id: string) => void;
}) {
  const [data, setData] = useState<Progress | null>(null);
  const [error, setError] = useState(false);
  const [showAll, setShowAll] = useState(false);
  const [stalled, setStalled] = useState(false);
  const lastKey = useRef("");
  const lastMove = useRef(Date.now());
  const onChangeRef = useRef(onChange);
  useEffect(() => {
    onChangeRef.current = onChange;
  }, [onChange]);

  const total = data?.total ?? batch.ids.length;
  const s = data?.stages;
  const rejected = s?.rejected ?? 0;
  const live = total - rejected;
  const ready = s ? s.review + s.approved + s.sent : 0;
  const finished = data !== null && ready + rejected >= total;

  useEffect(() => {
    let stop = false;
    let timer: ReturnType<typeof setTimeout>;
    async function tick() {
      try {
        const next = await api.leadProgress(batch.ids);
        if (stop) return;
        setData(next);
        setError(false);
        const key = JSON.stringify(next.stages);
        if (key !== lastKey.current) {
          if (lastKey.current) onChangeRef.current();
          lastKey.current = key;
          lastMove.current = Date.now();
          setStalled(false);
        } else if (Date.now() - lastMove.current > STALL_MS) {
          setStalled(true);
        }
        const done = next.stages.review + next.stages.approved + next.stages.sent + next.stages.rejected;
        if (done >= next.total) return; // all settled: stop polling
      } catch {
        if (!stop) setError(true);
      }
      if (!stop) timer = setTimeout(tick, POLL_MS);
    }
    void tick();
    return () => {
      stop = true;
      clearTimeout(timer);
    };
  }, [batch.ids]);

  // How many are on each step now, and how many have passed it.
  function countAt(i: number): number {
    if (!s) return 0;
    return [s.checking, s.researching, s.writing, ready][i];
  }
  function passed(i: number): number {
    if (!s) return 0;
    return [s.researching + s.writing + ready, s.writing + ready, ready, ready][i];
  }
  function stepState(i: number): "done" | "active" | "pending" {
    if (!data || live === 0) return "pending";
    if (i === 3) return ready === live ? "done" : ready > 0 ? "active" : "pending";
    if (countAt(i) > 0) return "active";
    return passed(i) === live ? "done" : "pending";
  }

  const rows = data?.leads ?? [];
  const visible = showAll ? rows : rows.slice(0, 6);
  const summary = !data
    ? "Starting…"
    : finished
      ? live === 0
        ? "Done: none of these leads qualified."
        : `Done: ${ready} lead(s) ready${s && s.review ? " for your review" : ""}${rejected ? `, ${rejected} didn't qualify` : ""}.`
      : `${ready + rejected} of ${total} lead(s) finished.`;

  return (
    <section className="card flex flex-col gap-6" aria-labelledby="pipeline-progress-title">
      <header className="flex flex-wrap items-start justify-between gap-3">
        <div className="flex flex-col gap-1">
          <span className="label">Pipeline progress</span>
          <h2 id="pipeline-progress-title">{batch.label}</h2>
          <p className="m-0 text-subtle" aria-live="polite">
            {summary}
          </p>
        </div>
        <div className="flex items-center gap-2">
          {finished && s && s.review > 0 && (
            <Button asChild>
              <Link href="/review">Review {s.review} lead(s)</Link>
            </Button>
          )}
          <Button variant="ghost" size="icon-sm" onClick={onDismiss} aria-label="Hide progress">
            <X className="size-4" />
          </Button>
        </div>
      </header>

      {/* Overall bar */}
      <div className="h-2 overflow-hidden rounded-full bg-surface-muted" aria-hidden>
        <div
          className="h-full rounded-full bg-rocket-blue transition-[width] duration-700 ease-out"
          style={{ width: `${total ? ((ready + rejected) / total) * 100 : 0}%` }}
        />
      </div>

      {/* Steps */}
      <ol className="m-0 grid list-none grid-cols-2 gap-4 p-0 md:grid-cols-4 md:gap-0">
        {STEPS.map((step, i) => {
          const state = stepState(i);
          const n = countAt(i);
          return (
            <li key={step.label} className="relative flex flex-col gap-3 md:pr-6">
              {i < STEPS.length - 1 && (
                <span
                  className="absolute top-5 right-0 left-12 hidden h-0.5 bg-surface-muted md:block"
                  aria-hidden
                >
                  <span
                    className="block h-full bg-rocket-blue transition-[width] duration-700 ease-out"
                    style={{ width: `${live ? (passed(i) / live) * 100 : 0}%` }}
                  />
                </span>
              )}
              <StepIcon state={state} icon={step.icon} />
              <div className="flex flex-col">
                <span className="flex items-baseline gap-2">
                  <span className="font-heading font-medium text-rocket-ink">{step.label}</span>
                  <span className="font-heading text-sm text-subtle tabular-nums">
                    {data ? n : "–"}
                  </span>
                </span>
                <span className="text-xs leading-[18px] text-subtle">{step.hint}</span>
              </div>
            </li>
          );
        })}
      </ol>

      {stalled && !finished && (
        <p className="issue-suggestion">
          Nothing has moved for a while. Leads move only while the background worker is
          running; leads whose email can&apos;t be checked yet wait in Checking until it can.
        </p>
      )}
      {error && <p className="small error">Couldn&apos;t refresh the progress. Retrying…</p>}

      {rows.length > 0 && (
        <ul className="m-0 flex list-none flex-col divide-y divide-border border-t border-border p-0">
          {visible.map((lead) => (
            <li key={lead.id} className="flex flex-wrap items-center justify-between gap-3 py-3">
              <button
                type="button"
                data-slot="button"
                onClick={() => onOpenLead(lead.id)}
                className="flex min-w-0 flex-col text-left"
              >
                <span className="truncate font-medium text-rocket-blue hover:underline">
                  {fullName(lead)}
                </span>
                <span className="truncate text-xs text-subtle">
                  {[lead.title, lead.company_name].filter(Boolean).join(" · ") || "—"}
                </span>
              </button>
              <span className="flex flex-col items-end gap-1">
                <span className="flex items-center gap-3">
                  <LeadTrack stage={lead.stage} />
                  <span
                    className={cn(
                      "w-28 text-right text-xs font-medium",
                      lead.stage === "rejected" ? "text-[var(--status-rejected-fg)]" : "text-rocket-ink",
                    )}
                  >
                    {STAGE_LABEL[lead.stage]}
                  </span>
                </span>
                {lead.reason && <span className="max-w-80 text-right text-xs text-subtle">{lead.reason}</span>}
              </span>
            </li>
          ))}
        </ul>
      )}
      {rows.length > 6 && (
        <Button variant="ghost" size="sm" className="self-start" onClick={() => setShowAll(!showAll)}>
          {showAll ? "Show fewer" : `Show all ${rows.length}`}
        </Button>
      )}
      {total > rows.length && (
        <p className="small muted">Showing the first {rows.length} of {total}; the counts include them all.</p>
      )}
    </section>
  );
}
