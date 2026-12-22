"use client";

import { Mail } from "lucide-react";
import { useEffect, useState } from "react";

import { EmptyState } from "@/components/EmptyState";
import { MessageSetView } from "@/components/MessageSetView";
import { Page, PageHeader } from "@/components/PageHeader";
import { api, ApiError, type ReviewItem } from "@/lib/api/client";
import { fullName } from "@/lib/format";
import { cn } from "@/lib/utils";

const PAGE = 50;

/** What went out under the company's name: read-only, newest first. */
export default function SentPage() {
  const [items, setItems] = useState<ReviewItem[] | null>(null);
  const [total, setTotal] = useState(0);
  const [selected, setSelected] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    api
      .listSent(0, PAGE)
      .then((page) => {
        setItems(page.items);
        setTotal(page.total);
        setSelected(page.items[0]?.message_set.id ?? null);
      })
      .catch((e) => setError(e instanceof ApiError ? e.message : String(e)));
  }, []);

  const open = items?.find((i) => i.message_set.id === selected) ?? null;

  return (
    <Page>
      <PageHeader
        section="Sent messages"
        title={items ? `${total} lead(s) contacted` : "Sent messages"}
        description="The messages LeadPilot sent for you, newest first. Read-only: they are already out."
      />
      {error && <p className="error">{error}</p>}
      {items === null && !error && <p className="muted">Loading…</p>}
      {items?.length === 0 && (
        <div className="card">
          <EmptyState
            icon={Mail}
            title="Nothing sent yet"
            hint="Messages appear here once they are sent on LinkedIn or by email."
          />
        </div>
      )}

      {items && items.length > 0 && (
        <div className="grid grid-cols-1 items-start gap-6 lg:grid-cols-[320px_1fr]">
          <nav
            aria-label="Contacted leads"
            className="overflow-hidden rounded-lg border border-border bg-white lg:sticky lg:top-8 lg:max-h-[calc(100vh-4rem)] lg:overflow-y-auto"
          >
            <ul className="m-0 list-none p-0">
              {items.map(({ lead, message_set: set }) => {
                const active = set.id === selected;
                const sentOn = [
                  set.pushed_linkedin_at && "LinkedIn",
                  set.pushed_email_at && "email",
                ]
                  .filter(Boolean)
                  .join(" + ");
                return (
                  <li
                    key={set.id}
                    className="border-b border-border last:border-b-0"
                  >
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
                      <span className="truncate font-medium text-rocket-ink">
                        {fullName(lead)}
                      </span>
                      <span className="truncate text-xs text-subtle">
                        {[lead.title, lead.company_name]
                          .filter(Boolean)
                          .join(" · ") || "—"}
                      </span>
                      <span className="text-xs text-subtle">
                        Sent on {sentOn}
                      </span>
                    </button>
                  </li>
                );
              })}
            </ul>
            {total > items.length && (
              <p className="small muted border-t border-border px-4 py-3">
                Showing the latest {items.length} of {total}.
              </p>
            )}
          </nav>

          {open && (
            <div className="card">
              <MessageSetView set={open.message_set} />
            </div>
          )}
        </div>
      )}
    </Page>
  );
}
