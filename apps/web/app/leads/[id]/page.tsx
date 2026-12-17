"use client";

import Link from "next/link";
import { use, useEffect, useState } from "react";

import { MessageSetView } from "@/components/MessageSetView";
import { ResearchBrief } from "@/components/ResearchBrief";
import { StatusBadge } from "@/components/StatusBadge";
import { api, ApiError, type LeadDetail } from "@/lib/api/client";
import { formatDate, fullName, STATUS_LABELS } from "@/lib/format";

export default function LeadDetailPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params);
  const [lead, setLead] = useState<LeadDetail | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    api
      .getLead(id)
      .then(setLead)
      .catch((e) =>
        setError(e instanceof ApiError && e.status === 404 ? "Lead not found" : String(e)),
      );
  }, [id]);

  if (error)
    return (
      <main className="page">
        <Link href="/leads">← Leads</Link>
        <p className="error">{error}</p>
      </main>
    );
  if (!lead) return <main className="page muted">Loading…</main>;

  const fields: [string, React.ReactNode][] = [
    ["Title", lead.title],
    ["Seniority", lead.seniority],
    ["Company", lead.company_name],
    ["Domain", lead.company_domain],
    ["Industry", lead.industry],
    ["Company size", lead.company_size],
    ["Location", lead.location],
    ["Email", lead.email && `${lead.email} (${lead.email_status})`],
    [
      "LinkedIn",
      lead.linkedin_url && (
        <a href={lead.linkedin_url} target="_blank" rel="noreferrer">
          {lead.linkedin_url}
        </a>
      ),
    ],
    ["ICP score", lead.icp_score],
    ["Source", `${lead.source}${lead.source_ref ? ` · ${lead.source_ref}` : ""}`],
    ["Rejected because", lead.rejected_reason],
    ["Last contacted", lead.last_contacted_at && formatDate(lead.last_contacted_at)],
  ];

  return (
    <main className="page">
      <Link href="/leads">← Leads</Link>
      <header className="page-header">
        <h1>{fullName(lead)}</h1>
        <StatusBadge status={lead.status} />
      </header>

      <div className="detail-grid">
        <section className="card">
          <h2>Details</h2>
          <dl className="fields">
            {fields
              .filter(([, v]) => v !== null && v !== undefined && v !== "")
              .map(([label, value]) => (
                <div key={label}>
                  <dt>{label}</dt>
                  <dd>{value}</dd>
                </div>
              ))}
          </dl>
        </section>

        <section className="card">
          <h2>History</h2>
          <ol className="timeline">
            {lead.history.map((h, i) => (
              <li key={i}>
                <div>
                  {h.from_status ? `${STATUS_LABELS[h.from_status]} → ` : ""}
                  <b>{STATUS_LABELS[h.to_status]}</b>
                </div>
                {h.reason && <div>{h.reason}</div>}
                <div className="muted">
                  {formatDate(h.created_at)} · {h.actor}
                </div>
              </li>
            ))}
          </ol>
        </section>
      </div>

      {lead.messages[0] && <MessageSetView set={lead.messages[0]} />}
      {lead.messages.length > 1 && (
        <p className="muted">{lead.messages.length - 1} earlier version(s) kept for the record.</p>
      )}
      {lead.research && <ResearchBrief research={lead.research} />}
    </main>
  );
}
