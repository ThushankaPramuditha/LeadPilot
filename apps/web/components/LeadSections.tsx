import type { ReactNode } from "react";

import type { LeadDetail } from "@/lib/api/client";
import { formatDate, STATUS_LABELS } from "@/lib/format";

/** The lead's fields as a two-column list; empty fields are left out. */
export function LeadFields({ lead }: { lead: LeadDetail }) {
  const fields: [string, ReactNode][] = [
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
    ["Spent on this lead", Number(lead.cost_usd) > 0 ? `$${Number(lead.cost_usd).toFixed(2)}` : null],
  ];
  return (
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
  );
}

/** Status changes, oldest first. */
export function LeadTimeline({ lead }: { lead: LeadDetail }) {
  return (
    <ol className="timeline">
      {lead.history.map((h, i) => (
        <li key={i}>
          <div className="text-rocket-ink">
            {h.from_status ? `${STATUS_LABELS[h.from_status]} → ` : ""}
            <b>{STATUS_LABELS[h.to_status]}</b>
          </div>
          {h.reason && <div>{h.reason}</div>}
          <div className="small muted">
            {formatDate(h.created_at)} · {h.actor}
          </div>
        </li>
      ))}
    </ol>
  );
}
