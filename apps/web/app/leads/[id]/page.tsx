"use client";

import Link from "next/link";
import { use, useEffect, useState } from "react";

import { ArrowLeft } from "lucide-react";

import { LeadFields, LeadTimeline } from "@/components/LeadSections";
import { MessageSetView } from "@/components/MessageSetView";
import { Page, PageHeader } from "@/components/PageHeader";
import { ResearchBrief } from "@/components/ResearchBrief";
import { StatusBadge } from "@/components/StatusBadge";
import { api, ApiError, type LeadDetail } from "@/lib/api/client";
import { fullName } from "@/lib/format";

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
      <Page>
        <BackLink />
        <p className="error">{error}</p>
      </Page>
    );
  if (!lead)
    return (
      <Page>
        <p className="muted">Loading…</p>
      </Page>
    );

  return (
    <Page>
      <BackLink />
      <PageHeader
        section="Lead"
        title={fullName(lead)}
        description={[lead.title, lead.company_name].filter(Boolean).join(" · ") || undefined}
      >
        <StatusBadge status={lead.status} />
      </PageHeader>

      <div className="grid grid-cols-1 items-start gap-6 lg:grid-cols-3">
        <section className="card section lg:col-span-2">
          <h2>Details</h2>
          <LeadFields lead={lead} />
        </section>

        <section className="card section">
          <h2>History</h2>
          <LeadTimeline lead={lead} />
        </section>
      </div>

      {lead.messages[0] && <MessageSetView set={lead.messages[0]} />}
      {lead.messages.length > 1 && (
        <p className="muted">{lead.messages.length - 1} earlier version(s) kept for the record.</p>
      )}
      {lead.research && <ResearchBrief research={lead.research} />}
    </Page>
  );
}

function BackLink() {
  return (
    <Link href="/leads" className="flex w-fit items-center gap-1.5 text-sm font-medium">
      <ArrowLeft className="size-4 stroke-[1.5]" aria-hidden /> Leads
    </Link>
  );
}
