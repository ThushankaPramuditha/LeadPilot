"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";

import { Button } from "@/components/ui/button";
import { Download, Inbox, Star } from "lucide-react";

import { DataTable, NameCell } from "@/components/DataTable";
import { EmptyState } from "@/components/EmptyState";
import { Page, PageHeader } from "@/components/PageHeader";
import { ChannelBadge } from "@/components/StatusBadge";
import { Badge } from "@/components/ui/badge";
import { TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { Tabs, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { cn } from "@/lib/utils";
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

// Reply labels reuse the lead status colours of the state each label leads to.
const LABEL_STYLES: Record<ReplyLabel, string> = {
  interested: "bg-[var(--status-interested-bg)] text-[var(--status-interested-fg)]",
  not_now: "bg-[var(--status-notnow-bg)] text-[var(--status-notnow-fg)]",
  out_of_office: "bg-[var(--status-replied-bg)] text-[var(--status-replied-fg)]",
  referral: "bg-[var(--status-researched-bg)] text-[var(--status-researched-fg)]",
  not_interested: "bg-[var(--status-closed-bg)] text-[var(--status-closed-fg)]",
  unsubscribe: "bg-[var(--status-rejected-bg)] text-[var(--status-rejected-fg)]",
};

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
        <Button
          onClick={submit}
          disabled={busy || !label || (label === current && !item.reply.needs_review)}
        >
          {confirming ? "Confirm" : "Save"}
        </Button>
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
    <article className="card section">
      <header className="flex flex-wrap items-start justify-between gap-3">
        <NameCell
          name={<Link href={`/leads/${lead.id}`}>{fullName(lead)}</Link>}
          sub={[lead.title, lead.company_name].filter(Boolean).join(" at ")}
        />
        <span className="flex items-center gap-2 text-xs text-subtle">
          <ChannelBadge channel={reply.channel} />
          {formatDate(reply.received_at)}
        </span>
      </header>
      <div className="classify-form">
        {label ? (
          <span
            className={cn(
              "inline-flex rounded-full px-2.5 py-0.5 text-xs leading-[18px] font-medium",
              LABEL_STYLES[label],
            )}
          >
            {LABELS[label]}
          </span>
        ) : (
          <Badge variant="secondary">Not classified</Badge>
        )}
        {reply.confidence !== null && reply.classified_by === "system:classifier" && (
          <span className="small muted">{Math.round(reply.confidence * 100)}% sure</span>
        )}
        {reply.classified_by?.startsWith("user:") && (
          <span className="small muted">set by a person</span>
        )}
        {reply.needs_review && <Badge variant="warning">Needs a look</Badge>}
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
      <div className="flex flex-wrap items-center justify-between gap-3">
        <span className="muted">{page ? `${page.total} interested lead(s)` : ""}</span>
        <Button variant="secondary" onClick={download} disabled={busy || !page?.total}>
          <Download aria-hidden />
          Download CSV
        </Button>
      </div>
      {error && <p className="error">{error}</p>}
      {page === null && !error && <p className="muted">Loading…</p>}
      {page?.items.length === 0 && (
        <div className="card">
          <EmptyState
            icon={Star}
            title="No interested leads yet"
            hint="Leads show up here when a reply is classified as interested."
          />
        </div>
      )}
      {page && page.items.length > 0 && (
        <DataTable>
          <TableHeader>
            <TableRow>
              <TableHead scope="col">Lead</TableHead>
              <TableHead scope="col">Contact</TableHead>
              <TableHead scope="col">Replied</TableHead>
              <TableHead scope="col">Summary</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
              {page.items.map(({ lead, reply }) => (
                <TableRow key={lead.id}>
                  <TableCell>
                    <NameCell
                      name={<Link href={`/leads/${lead.id}`}>{fullName(lead)}</Link>}
                      sub={[lead.title, lead.company_name].filter(Boolean).join(" · ")}
                    />
                  </TableCell>
                  <TableCell className="text-xs">
                    {lead.email && <div>{lead.email}</div>}
                    {lead.linkedin_url && (
                      <a href={lead.linkedin_url} target="_blank" rel="noreferrer">
                        LinkedIn
                      </a>
                    )}
                  </TableCell>
                  <TableCell className="text-xs text-subtle">
                    {reply
                      ? `${reply.channel === "email" ? "Email" : "LinkedIn"}, ${formatDate(reply.received_at)}`
                      : "—"}
                  </TableCell>
                  <TableCell className="min-w-64 text-xs whitespace-normal">
                    {reply?.summary ?? "—"}
                  </TableCell>
                </TableRow>
              ))}
          </TableBody>
        </DataTable>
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

  // The dashboard links here with ?tab=interested.
  useEffect(() => {
    const wanted = new URLSearchParams(window.location.search).get("tab");
    if (wanted === "interested" || wanted === "all") choose(wanted);
  }, []);

  function choose(next: Tab) {
    setTab(next);
    setOffset(0);
    setItems(null);
  }

  return (
    <Page>
      <PageHeader
        section="Replies"
        title="Replies"
        description="Replies are classified automatically and the lead moves on. Replies the classifier was unsure about, out-of-office notes and referrals wait here for you to check."
      />
      <Tabs value={tab} onValueChange={(v) => choose(v as Tab)}>
        <TabsList>
          <TabsTrigger value="review">To check</TabsTrigger>
          <TabsTrigger value="all">All replies</TabsTrigger>
          <TabsTrigger value="interested">Interested</TabsTrigger>
        </TabsList>
      </Tabs>

      {tab === "interested" ? (
        <InterestedTab />
      ) : (
        <>
          {error && <p className="error">{error}</p>}
          {items === null && !error && <p className="muted">Loading…</p>}
          {items?.length === 0 && (
            <div className="card">
              <EmptyState
                icon={Inbox}
                title={tab === "review" ? "Nothing to check" : "No replies yet"}
                hint={
                  tab === "review"
                    ? "Replies the classifier is unsure about land here."
                    : "Replies from LinkedIn and email show up here."
                }
              />
            </div>
          )}
          <div className="review-list">
            {items?.map((item) => <ReplyCard key={item.reply.id} item={item} onDone={load} />)}
          </div>
          {items && total > PAGE && (
            <div className="actions">
              <Button
                variant="secondary"
                disabled={offset === 0}
                onClick={() => setOffset(Math.max(0, offset - PAGE))}
              >
                Previous
              </Button>
              <span className="muted">
                {offset + 1}–{Math.min(offset + PAGE, total)} of {total}
              </span>
              <Button
                variant="secondary"
                disabled={offset + PAGE >= total}
                onClick={() => setOffset(offset + PAGE)}
              >
                Next
              </Button>
            </div>
          )}
        </>
      )}
    </Page>
  );
}
