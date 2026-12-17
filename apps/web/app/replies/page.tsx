"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";

import {
  api,
  ApiError,
  type InterestedPage,
  type ReplyItem,
  type ReplyLabel,
} from "@/lib/api/client";
import { formatDate, fullName } from "@/lib/format";

const PAGE = 20;

const LABELS: Record<ReplyLabel, string> = {
  interested: "Interested",
  not_now: "Not now",
  out_of_office: "Out of office",
  referral: "Referral",
  not_interested: "Not interested",
  unsubscribe: "Unsubscribe",
};

// What choosing a label does to the lead (§10.6), shown before saving.
const EFFECT: Record<ReplyLabel, string> = {
  interested: "The lead becomes Interested and your admins are alerted.",
  not_now: "The lead becomes Not now; set a date to follow up.",
  out_of_office: "The lead stays Replied.",
  referral: "The lead stays Replied; note who they pointed you to.",
  not_interested: "The lead is closed.",
  unsubscribe: "The lead is closed and never contacted again on any channel.",
};

type Tab = "review" | "all" | "interested";

function save(blob: Blob, filename: string) {
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  a.click();
  URL.revokeObjectURL(url);
}

function ClassifyForm({ item, onDone }: { item: ReplyItem; onDone: () => void }) {
  const current = (item.reply.classification ?? "") as ReplyLabel | "";
  const [label, setLabel] = useState<ReplyLabel | "">(current);
  const [followUp, setFollowUp] = useState(item.reply.follow_up_date ?? "");
  const [refName, setRefName] = useState(String(item.reply.referral?.name ?? ""));
  const [refEmail, setRefEmail] = useState(String(item.reply.referral?.email ?? ""));
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function submit() {
    if (!label) return;
    if (label === "unsubscribe" && !window.confirm(EFFECT.unsubscribe + " Continue?")) return;
    setBusy(true);
    setError(null);
    try {
      await api.classifyReply(item.reply.id, {
        label,
        follow_up_date: label === "not_now" && followUp ? followUp : null,
        referral:
          label === "referral" && (refName || refEmail)
            ? { name: refName || null, email: refEmail || null, title: null }
            : null,
        summary: "",
      });
      onDone();
    } catch (e) {
      setError(e instanceof ApiError ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  }

  const confirming = item.reply.needs_review && label === current && label !== "";
  return (
    <div>
      <div className="classify-form">
        <select
          value={label}
          onChange={(e) => setLabel(e.target.value as ReplyLabel)}
          disabled={busy}
          aria-label="Classification"
        >
          <option value="" disabled>
            Choose a label…
          </option>
          {(Object.keys(LABELS) as ReplyLabel[]).map((l) => (
            <option key={l} value={l}>
              {LABELS[l]}
            </option>
          ))}
        </select>
        {label === "not_now" && (
          <input
            type="date"
            value={followUp}
            onChange={(e) => setFollowUp(e.target.value)}
            aria-label="Follow up on"
          />
        )}
        {label === "referral" && (
          <>
            <input placeholder="Name" value={refName} onChange={(e) => setRefName(e.target.value)} />
            <input
              placeholder="Email"
              value={refEmail}
              onChange={(e) => setRefEmail(e.target.value)}
            />
          </>
        )}
        <button
          className="button"
          onClick={submit}
          disabled={busy || !label || (label === current && !item.reply.needs_review)}
        >
          {confirming ? "Confirm" : "Save"}
        </button>
      </div>
      {label && <p className="small muted">{EFFECT[label]}</p>}
      {error && <p className="error">{error}</p>}
    </div>
  );
}

function ReplyCard({ item, onDone }: { item: ReplyItem; onDone: () => void }) {
  const { reply, lead } = item;
  const label = reply.classification as ReplyLabel | null;
  const referral = reply.referral as { name?: string; email?: string; title?: string } | null;
  return (
    <article className="card reply-card">
      <header>
        <Link href={`/leads/${lead.id}`}>
          <strong>{fullName(lead)}</strong>
        </Link>
        <span className="muted">
          {[lead.title, lead.company_name].filter(Boolean).join(" at ")}
        </span>
        <span className="small muted">
          {reply.channel === "email" ? "Email" : "LinkedIn"} · {formatDate(reply.received_at)}
        </span>
      </header>
      <div className="classify-form">
        {label ? (
          <span className={`label-pill badge-${label === "interested" ? "interested" : "replied"}`}>
            {LABELS[label]}
          </span>
        ) : (
          <span className="label-pill">Not classified</span>
        )}
        {reply.confidence !== null && reply.classified_by === "system:classifier" && (
          <span className="small muted">{Math.round(reply.confidence * 100)}% sure</span>
        )}
        {reply.classified_by?.startsWith("user:") && (
          <span className="small muted">set by a person</span>
        )}
        {reply.needs_review && <span className="qa qa-fail">Needs a look</span>}
      </div>
      {reply.summary && <p className="small">{reply.summary}</p>}
      {reply.follow_up_date && (
        <p className="small">Follow up on {new Date(reply.follow_up_date).toLocaleDateString()}</p>
      )}
      {referral && (referral.name || referral.email) && (
        <p className="small">
          Referred to {[referral.name, referral.title, referral.email].filter(Boolean).join(", ")}
        </p>
      )}
      {reply.subject && <p className="small muted">Subject: {reply.subject}</p>}
      <p className="reply-text">{reply.text}</p>
      <ClassifyForm key={`${reply.id}-${reply.classified_at}`} item={item} onDone={onDone} />
    </article>
  );
}

function InterestedTab() {
  const [page, setPage] = useState<InterestedPage | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    api
      .interested(0, 100)
      .then(setPage)
      .catch((e) => setError(e instanceof ApiError ? e.message : String(e)));
  }, []);

  async function download() {
    setBusy(true);
    setError(null);
    try {
      const file = await api.exportInterested();
      save(file.blob, file.filename);
    } catch (e) {
      setError(e instanceof ApiError ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  }

  return (
    <>
      <div className="page-header">
        <span className="muted">{page ? `${page.total} interested lead(s)` : ""}</span>
        <button className="button" onClick={download} disabled={busy || !page?.total}>
          Download CSV
        </button>
      </div>
      {error && <p className="error">{error}</p>}
      {page === null && !error && <p className="muted">Loading…</p>}
      {page?.items.length === 0 && <p className="muted">No interested leads yet.</p>}
      {page && page.items.length > 0 && (
        <div className="card table-wrap">
          <table>
            <thead>
              <tr>
                <th>Lead</th>
                <th>Company</th>
                <th>Contact</th>
                <th>Replied</th>
                <th>Summary</th>
              </tr>
            </thead>
            <tbody>
              {page.items.map(({ lead, reply }) => (
                <tr key={lead.id}>
                  <td>
                    <Link href={`/leads/${lead.id}`}>{fullName(lead)}</Link>
                    <div className="small muted">{lead.title}</div>
                  </td>
                  <td>{lead.company_name ?? "—"}</td>
                  <td className="small">
                    {lead.email && <div>{lead.email}</div>}
                    {lead.linkedin_url && (
                      <a href={lead.linkedin_url} target="_blank" rel="noreferrer">
                        LinkedIn
                      </a>
                    )}
                  </td>
                  <td className="small">
                    {reply ? `${reply.channel}, ${formatDate(reply.received_at)}` : "—"}
                  </td>
                  <td className="small wrap">{reply?.summary ?? "—"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {page && page.total > page.items.length && (
        <p className="muted">
          Showing {page.items.length} of {page.total}; the CSV has them all.
        </p>
      )}
    </>
  );
}

export default function RepliesPage() {
  const [tab, setTab] = useState<Tab>("review");
  const [items, setItems] = useState<ReplyItem[] | null>(null);
  const [total, setTotal] = useState(0);
  const [offset, setOffset] = useState(0);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(() => {
    if (tab === "interested") return;
    setError(null);
    api
      .listReplies({ needs_review: tab === "review" ? true : undefined, offset, limit: PAGE })
      .then((page) => {
        setItems(page.items);
        setTotal(page.total);
      })
      .catch((e) => setError(e instanceof ApiError ? e.message : String(e)));
  }, [tab, offset]);

  useEffect(load, [load]);

  function choose(next: Tab) {
    setTab(next);
    setOffset(0);
    setItems(null);
  }

  return (
    <main className="page">
      <header className="page-header">
        <h1>Replies</h1>
      </header>
      <p className="muted">
        Replies are classified automatically and the lead moves on. Replies the classifier was
        unsure about, out-of-office notes and referrals wait here for you to check.
      </p>
      <nav className="tabs">
        {(
          [
            ["review", "To check"],
            ["all", "All replies"],
            ["interested", "Interested"],
          ] as [Tab, string][]
        ).map(([id, name]) => (
          <button
            key={id}
            className={tab === id ? "tab active" : "tab"}
            onClick={() => choose(id)}
          >
            {name}
          </button>
        ))}
      </nav>

      {tab === "interested" ? (
        <InterestedTab />
      ) : (
        <>
          {error && <p className="error">{error}</p>}
          {items === null && !error && <p className="muted">Loading…</p>}
          {items?.length === 0 && (
            <p className="muted">{tab === "review" ? "Nothing to check." : "No replies yet."}</p>
          )}
          <div className="review-list">
            {items?.map((item) => <ReplyCard key={item.reply.id} item={item} onDone={load} />)}
          </div>
          {items && total > PAGE && (
            <div className="actions">
              <button
                className="button secondary"
                disabled={offset === 0}
                onClick={() => setOffset(Math.max(0, offset - PAGE))}
              >
                Previous
              </button>
              <span className="muted">
                {offset + 1}–{Math.min(offset + PAGE, total)} of {total}
              </span>
              <button
                className="button secondary"
                disabled={offset + PAGE >= total}
                onClick={() => setOffset(offset + PAGE)}
              >
                Next
              </button>
            </div>
          )}
        </>
      )}
    </main>
  );
}
