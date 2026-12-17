"use client";

import { useCallback, useEffect, useState } from "react";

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
    <main className="page">
      <header className="page-header">
        <h1>Review queue</h1>
        <span className="muted">{items ? `${total} waiting` : ""}</span>
      </header>
      <p className="muted">
        Messages written for researched leads. Edit and re-check, then approve to queue them
        for sending, or reject the lead. Sets that failed QA are listed first.
      </p>
      {error && <p className="error">{error}</p>}
      {items === null && !error && <p className="muted">Loading…</p>}
      {items?.length === 0 && <p className="muted">Nothing to review.</p>}
      <div className="review-list">
        {items?.map((item) => (
          <ReviewCard key={item.message_set.id} item={item} onDone={load} />
        ))}
      </div>
      {items && total > items.length && (
        <p className="muted">Showing {items.length} of {total}; approve or reject to see more.</p>
      )}
    </main>
  );
}
