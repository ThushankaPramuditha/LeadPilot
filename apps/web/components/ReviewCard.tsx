"use client";

import Link from "next/link";
import { useState } from "react";

import { QAStatus } from "@/components/MessageSetView";
import { Button } from "@/components/ui/button";
import { api, ApiError, type ReviewItem } from "@/lib/api/client";
import { fullName } from "@/lib/format";
import { issueStyle, MAX_CHARS, orderedVariables, VARIABLE_LABELS } from "@/lib/messages";

type Props = { item: ReviewItem; onDone: () => void };

/** One lead's latest messages: edit, re-check, approve or reject. */
export function ReviewCard({ item, onDone }: Props) {
  const [set, setSet] = useState(item.message_set);
  const [draft, setDraft] = useState<Record<string, string>>(item.message_set.variables);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [rejecting, setRejecting] = useState(false);
  const [reason, setReason] = useState("");

  const lead = item.lead;
  const edited = orderedVariables(draft).some((k) => draft[k] !== set.variables[k]);
  const issues = set.qa_result?.issues ?? [];

  async function run(action: () => Promise<unknown>, done: boolean) {
    setBusy(true);
    setError(null);
    try {
      await action();
      if (done) onDone();
    } catch (e) {
      setError(e instanceof ApiError ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  }

  const save = () =>
    run(async () => {
      const next = await api.editMessages(set.id, draft);
      setSet(next);
      setDraft(next.variables);
    }, false);

  return (
    <article className="card review-card">
      <header className="research-header">
        <div>
          <h2>
            <Link href={`/leads/${lead.id}`}>{fullName(lead)}</Link>
          </h2>
          <div className="muted">
            {[lead.title, lead.company_name].filter(Boolean).join(" · ")}
            {lead.icp_score !== null ? ` · ICP ${lead.icp_score}` : ""}
          </div>
        </div>
        <span className="small muted flex items-center gap-2">
          v{set.version} <QAStatus set={set} />
        </span>
      </header>

      {issues
        .filter((i) => !i.variable)
        .map((i, n) => (
          <p key={n} className={issueStyle(i).className}>
            {issueStyle(i).label}: {i.detail}
          </p>
        ))}

      {orderedVariables(draft).map((name) => {
        const limit = MAX_CHARS[name];
        const length = draft[name].length;
        return (
          <label key={name} className="message">
            <span className="message-label">
              {VARIABLE_LABELS[name]}
              <span className={length > limit ? "text-danger" : "text-subtle"}>
                {" "}
                {length}/{limit}
              </span>
            </span>
            {name === "email_1_subject" ? (
              <input
                value={draft[name]}
                onChange={(e) => setDraft({ ...draft, [name]: e.target.value })}
              />
            ) : (
              <textarea
                rows={name === "li_invite" ? 3 : 5}
                value={draft[name]}
                onChange={(e) => setDraft({ ...draft, [name]: e.target.value })}
              />
            )}
            {issues
              .filter((i) => i.variable === name)
              .map((i, n) => (
                <span key={n} className={issueStyle(i).className}>
                  {issueStyle(i).label}: {i.detail}
                </span>
              ))}
          </label>
        );
      })}

      <div className="actions">
        {edited ? (
          <Button onClick={save} disabled={busy}>
            {busy ? "Checking…" : "Save & re-check"}
          </Button>
        ) : (
          <Button
            onClick={() => run(() => api.approveMessages(set.id), true)}
            disabled={busy}
          >
            {set.qa_passed ? "Approve" : "Approve anyway"}
          </Button>
        )}
        {edited && (
          <Button variant="secondary" onClick={() => setDraft(set.variables)} disabled={busy}>
            Discard edits
          </Button>
        )}
        {!rejecting ? (
          <Button variant="secondary" onClick={() => setRejecting(true)} disabled={busy}>
            Reject lead
          </Button>
        ) : (
          <span className="reject">
            <input
              placeholder="Reason (optional)"
              value={reason}
              maxLength={500}
              onChange={(e) => setReason(e.target.value)}
            />
            <Button
              variant="destructive"
              onClick={() => run(() => api.rejectMessages(set.id, reason), true)}
              disabled={busy}
            >
              Reject
            </Button>
            <Button variant="secondary" onClick={() => setRejecting(false)}>
              Cancel
            </Button>
          </span>
        )}
        {error && <span className="error">{error}</span>}
      </div>
    </article>
  );
}
