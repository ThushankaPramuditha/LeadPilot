"use client";

import { useCallback, useEffect, useState } from "react";

import { ClipboardCheck } from "lucide-react";

import { EmptyState } from "@/components/EmptyState";
import { Page, PageHeader } from "@/components/PageHeader";
import { ReviewCard } from "@/components/ReviewCard";
import { api, ApiError, type ReviewItem } from "@/lib/api/client";

const PAGE = 20;

export default function ReviewPage() {
  const [items, setItems] = useState<ReviewItem[] | null>(null);
  const [total, setTotal] = useState(0);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(() => {
    api
      .listReview(0, PAGE)
      .then((page) => {
        setItems(page.items);
        setTotal(page.total);
      })
      .catch((e) => setError(e instanceof ApiError ? e.message : String(e)));
  }, []);

  useEffect(load, [load]);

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
      <div className="review-list">
        {items?.map((item) => (
          <ReviewCard key={item.message_set.id} item={item} onDone={load} />
        ))}
      </div>
      {items && total > items.length && (
        <p className="muted">Showing {items.length} of {total}; approve or reject to see more.</p>
      )}
    </Page>
  );
}
