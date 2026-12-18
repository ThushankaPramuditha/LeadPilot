"use client";

import { ClipboardCheck } from "lucide-react";
import { useCallback, useEffect, useState } from "react";

import { EmptyState } from "@/components/EmptyState";
import { Page, PageHeader } from "@/components/PageHeader";
import { ReviewCard } from "@/components/ReviewCard";
import { api, ApiError, type ReviewItem } from "@/lib/api/client";
import { fullName } from "@/lib/format";
import { cn } from "@/lib/utils";

const PAGE = 50;

export default function ReviewPage() {
  const [items, setItems] = useState<ReviewItem[] | null>(null);
  const [total, setTotal] = useState(0);
  const [selected, setSelected] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(() => {
    api
      .listReview(0, PAGE)
      .then((page) => {
        setItems(page.items);
        setTotal(page.total);
        // Keep the open set if it is still waiting, else open the first one.
        setSelected((current) =>
          page.items.some((i) => i.message_set.id === current)
            ? current
            : (page.items[0]?.message_set.id ?? null),
        );
      })
      .catch((e) => setError(e instanceof ApiError ? e.message : String(e)));
  }, []);

  useEffect(load, [load]);

  const open = items?.find((i) => i.message_set.id === selected) ?? null;

  return (
    <Page>
      <PageHeader
        section="Review queue"
        title={items ? `${total} lead(s) need review` : "Review queue"}
        description="Edit and re-check the messages, then approve to queue them for sending, or reject the lead. Sets that failed QA come first."
      />
      {error && <p className="error">{error}</p>}
      {items === null && !error && <p className="muted">Loading…</p>}
      {items?.length === 0 && (
        <div className="card">
          <EmptyState
            icon={ClipboardCheck}
            title="Nothing to review"
            hint="New message sets appear here once leads are researched and written to."
          />
        </div>
      )}

      {items && items.length > 0 && (
        <div className="grid grid-cols-1 items-start gap-6 lg:grid-cols-[320px_1fr]">
          <nav
            aria-label="Leads waiting for review"
            className="overflow-hidden rounded-lg border border-border bg-white lg:sticky lg:top-24 lg:max-h-[calc(100vh-8rem)] lg:overflow-y-auto"
          >
            <ul className="m-0 list-none p-0">
              {items.map(({ lead, message_set: set }) => {
                const blockers = (set.qa_result?.issues ?? []).filter(
                  (i) => i.severity !== "suggestion",
                ).length;
                const active = set.id === selected;
                return (
                  <li key={set.id} className="border-b border-border last:border-b-0">
                    <button
                      type="button"
                      data-slot="button"
                      onClick={() => setSelected(set.id)}
                      aria-current={active ? "true" : undefined}
                      className={cn(
                        "flex w-full flex-col gap-1 border-l-[3px] px-4 py-3 text-left transition-colors",
                        active
                          ? "border-l-rocket-blue bg-surface-ice"
                          : "border-l-transparent hover:bg-surface-muted",
                      )}
                    >
                      <span className="flex items-center justify-between gap-2">
                        <span className="truncate font-medium text-rocket-ink">{fullName(lead)}</span>
                        {set.qa_passed ? (
                          <span className="qa qa-pass shrink-0">QA passed</span>
                        ) : (
                          <span className="qa qa-fail shrink-0">{blockers} blocker(s)</span>
                        )}
                      </span>
                      <span className="truncate text-xs text-subtle">
                        {[lead.title, lead.company_name].filter(Boolean).join(" · ") || "—"}
                      </span>
                    </button>
                  </li>
                );
              })}
            </ul>
            {total > items.length && (
              <p className="small muted border-t border-border px-4 py-3">
                Showing {items.length} of {total}; approve or reject to see more.
              </p>
            )}
          </nav>

          {open && <ReviewCard key={open.message_set.id} item={open} onDone={load} />}
        </div>
      )}
    </Page>
  );
}
