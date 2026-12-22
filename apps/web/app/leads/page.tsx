"use client";

import { useSearchParams } from "next/navigation";
import { Suspense, useCallback, useEffect, useState } from "react";

import { Search, Users } from "lucide-react";

import { LeadSearch } from "@/components/LeadSearch";
import { SalesNavList } from "@/components/SalesNavList";
import { DataTable, NameCell } from "@/components/DataTable";
import { EmptyState } from "@/components/EmptyState";
import { LeadSheet } from "@/components/LeadSheet";
import { LeadUpload } from "@/components/LeadUpload";
import {
  loadBatch,
  PipelineProgress,
  saveBatch,
  type Batch,
} from "@/components/PipelineProgress";
import { Page, PageHeader } from "@/components/PageHeader";
import { ChannelBadge, StatusBadge } from "@/components/StatusBadge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import {
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import {
  api,
  ApiError,
  type Channel,
  type LeadPage,
  type LeadQuery,
  type LeadSource,
  type LeadStatus,
} from "@/lib/api/client";
import {
  ALL_STATUSES,
  formatDate,
  fullName,
  STATUS_LABELS,
} from "@/lib/format";

const PAGE_SIZE = 50;

const SOURCE_NAMES: Record<string, string> = {
  apollo: "LeadPilot",
  csv: "CSV",
  sales_nav: "Sales Navigator",
  competitor_engagement: "Competitor post",
  website_visitors: "Website visit",
  loopster: "LeadPilot",
  hiring: "Company hiring",
};

export default function LeadsPage() {
  // useSearchParams needs a Suspense boundary for the static build.
  return (
    <Suspense>
      <LeadsView />
    </Suspense>
  );
}

function LeadsView() {
  // ?q= comes from the top bar search; the toolbar box edits it in place.
  const urlQ = useSearchParams().get("q") ?? "";
  const [search, setSearch] = useState(urlQ);
  const [q, setQ] = useState(urlQ);
  const [status, setStatus] = useState<LeadStatus | "">("");
  const [minScore, setMinScore] = useState("");
  const [source, setSource] = useState<LeadSource | "">("");
  const [channel, setChannel] = useState<Channel | "">("");
  const [offset, setOffset] = useState(0);
  const [page, setPage] = useState<LeadPage | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [openId, setOpenId] = useState<string | null>(null);
  // Finding leads by hand is a Copilot control; Autopilot finds them every day.
  const [copilot, setCopilot] = useState(false);

  useEffect(() => {
    api
      .me()
      .then((me) => setCopilot(me.mode === "copilot"))
      .catch(() => setCopilot(false));
  }, []);
  const [batch, setBatch] = useState<Batch | null>(null);

  // The last batch survives leaving the page, until it is dismissed.
  useEffect(() => setBatch(loadBatch()), []);

  function follow(next: Batch | null) {
    saveBatch(next);
    setBatch(next);
  }

  useEffect(() => {
    setSearch(urlQ);
    setQ(urlQ);
  }, [urlQ]);

  useEffect(() => {
    const timer = setTimeout(() => setQ(search.trim()), 300);
    return () => clearTimeout(timer);
  }, [search]);

  useEffect(() => setOffset(0), [q]);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    const query: LeadQuery = { limit: PAGE_SIZE, offset };
    if (status) query.status = [status];
    if (minScore) query.min_score = Number(minScore);
    if (source) query.source = source;
    if (channel) query.channel = channel;
    if (q) query.q = q;
    try {
      setPage(await api.listLeads(query));
    } catch (e) {
      setError(
        e instanceof ApiError
          ? `${e.status}: ${e.message}`
          : "Could not reach the API",
      );
    } finally {
      setLoading(false);
    }
  }, [status, minScore, source, channel, q, offset]);

  useEffect(() => {
    void load();
  }, [load]);

  const refresh = () => (offset === 0 ? void load() : setOffset(0));

  function filterChanged<T>(set: (v: T) => void) {
    return (value: T) => {
      set(value);
      setOffset(0);
    };
  }

  const total = page?.total ?? 0;
  const from = total === 0 ? 0 : offset + 1;
  const to = Math.min(offset + PAGE_SIZE, total);

  return (
    <Page>
      <PageHeader
        section="Leads"
        title="Leads"
        description={`${total.toLocaleString()} lead(s). LeadPilot finds new ones every day; you can also import your own list as a CSV.`}
      />

      <div
        className={`grid grid-cols-1 items-start gap-6 ${copilot ? "xl:grid-cols-2" : ""}`}
      >
        {copilot && (
          <LeadSearch
            onFound={(run) => {
              refresh();
              follow({
                label: `${run.created} new lead(s) found`,
                ids: run.lead_ids,
                startedAt: Date.now(),
              });
            }}
          />
        )}
        {copilot && <SalesNavList onImported={refresh} />}
        <LeadUpload
          onUploaded={(result) => {
            refresh();
            if (result.lead_ids.length)
              follow({
                label: `${result.created} new lead(s) from your CSV`,
                ids: result.lead_ids,
                startedAt: Date.now(),
              });
          }}
        />
      </div>

      {batch && (
        <PipelineProgress
          key={batch.startedAt}
          batch={batch}
          onDismiss={() => follow(null)}
          onChange={() => void load()}
          onOpenLead={setOpenId}
        />
      )}

      {error && <p className="error">{error}</p>}

      <DataTable
        toolbar={
          <>
            <div className="relative w-full sm:w-64">
              <Search
                className="pointer-events-none absolute top-1/2 left-3 size-4 -translate-y-1/2 stroke-[1.5] text-subtle"
                aria-hidden
              />
              <Input
                type="search"
                aria-label="Search leads"
                placeholder="Search name, company, email"
                className="pl-9"
                value={search}
                onChange={(e) => setSearch(e.target.value)}
              />
            </div>
            <select
              aria-label="Status"
              value={status}
              onChange={(e) =>
                filterChanged(setStatus)(e.target.value as LeadStatus | "")
              }
            >
              <option value="">All statuses</option>
              {ALL_STATUSES.map((s) => (
                <option key={s} value={s}>
                  {STATUS_LABELS[s]}
                </option>
              ))}
            </select>
            <select
              aria-label="Channel"
              value={channel}
              onChange={(e) =>
                filterChanged(setChannel)(e.target.value as Channel | "")
              }
            >
              <option value="">Any channel</option>
              <option value="email">Has email</option>
              <option value="linkedin">Has LinkedIn</option>
            </select>
            <select
              aria-label="Source"
              value={source}
              onChange={(e) =>
                filterChanged(setSource)(e.target.value as LeadSource | "")
              }
            >
              <option value="">All sources</option>
              <option value="csv">CSV upload</option>
              <option value="apollo">Found by LeadPilot</option>
              <option value="sales_nav">Sales Navigator list</option>
              <option value="competitor_engagement">Competitor engagement</option>
              <option value="website_visitors">Website visitors</option>
              <option value="loopster">Found by LeadPilot (free data)</option>
              <option value="hiring">Company hiring</option>
            </select>
            <input
              aria-label="Minimum ICP score"
              className="w-32"
              type="number"
              min={0}
              max={100}
              placeholder="Min score"
              value={minScore}
              onChange={(e) => filterChanged(setMinScore)(e.target.value)}
            />
          </>
        }
        footer={
          <>
            <span className="text-xs text-subtle">
              {loading
                ? "Loading…"
                : `Showing ${from}–${to} of ${total.toLocaleString()}`}
            </span>
            <div className="flex gap-2">
              <Button
                variant="secondary"
                size="sm"
                disabled={offset === 0 || loading}
                onClick={() => setOffset(offset - PAGE_SIZE)}
              >
                Previous
              </Button>
              <Button
                variant="secondary"
                size="sm"
                disabled={offset + PAGE_SIZE >= total || loading}
                onClick={() => setOffset(offset + PAGE_SIZE)}
              >
                Next
              </Button>
            </div>
          </>
        }
      >
        <TableHeader>
          <TableRow>
            <TableHead scope="col">Name</TableHead>
            <TableHead scope="col">Status</TableHead>
            <TableHead scope="col" className="text-right">
              ICP score
            </TableHead>
            <TableHead scope="col">Source</TableHead>
            <TableHead scope="col">Channels</TableHead>
            <TableHead scope="col">Added</TableHead>
          </TableRow>
        </TableHeader>
        <TableBody>
          {page?.items.map((lead) => (
            <TableRow
              key={lead.id}
              className="cursor-pointer"
              data-state={openId === lead.id ? "selected" : undefined}
              onClick={() => setOpenId(lead.id)}
            >
              <TableCell>
                <NameCell
                  name={
                    <button
                      type="button"
                      data-slot="button"
                      className="text-left font-medium text-rocket-blue hover:underline"
                      onClick={(e) => {
                        e.stopPropagation();
                        setOpenId(lead.id);
                      }}
                    >
                      {fullName(lead)}
                    </button>
                  }
                  sub={[lead.title, lead.company_name ?? lead.company_domain]
                    .filter(Boolean)
                    .join(" · ")}
                />
                {lead.signals?.map((s) => {
                  // One line per chip: long text (a LinkedIn post) is cut, shown whole on hover.
                  const chip =
                    "mt-1 flex w-fit max-w-md items-center gap-1 rounded-full bg-surface-ice px-2 py-0.5 text-xs text-rocket-ink";
                  const body = (
                    <>
                      <span className="min-w-0 truncate">{s.text}</span>
                      {s.date && (
                        <span className="shrink-0 whitespace-nowrap text-subtle">
                        ·{" "}
                        {s.kind === "hiring" || s.kind === "post"
                          ? "posted "
                          : s.kind === "new_role"
                            ? "since "
                            : s.kind === "visit"
                              ? "last "
                              : ""}
                        {s.date}
                      </span>
                      )}
                    </>
                  );
                  return s.url ? (
                    <a
                      key={s.text}
                      href={s.url}
                      target="_blank"
                      rel="noopener noreferrer"
                      onClick={(e) => e.stopPropagation()}
                      className={`${chip} hover:underline`}
                      title={`${s.text} (opens the source)`}
                    >
                      {body}
                    </a>
                  ) : (
                    <span key={s.text} className={chip} title={s.text}>
                      {body}
                    </span>
                  );
                })}
              </TableCell>
              <TableCell>
                <StatusBadge status={lead.status} />
              </TableCell>
              <TableCell className="text-right font-heading tabular-nums">
                {lead.icp_score ?? "—"}
              </TableCell>
              <TableCell>
                {SOURCE_NAMES[lead.source] ?? lead.source}
              </TableCell>
              <TableCell>
                <div className="flex gap-1">
                  {lead.email && (
                    <ChannelBadge channel="email" title={lead.email} />
                  )}
                  {lead.linkedin_url && (
                    <ChannelBadge
                      channel="linkedin"
                      title={lead.linkedin_url}
                    />
                  )}
                </div>
              </TableCell>
              <TableCell className="text-subtle">
                {formatDate(lead.created_at)}
              </TableCell>
            </TableRow>
          ))}
          {!loading && page?.items.length === 0 && (
            <TableRow className="hover:bg-transparent">
              <TableCell colSpan={6}>
                <EmptyState
                  icon={Users}
                  title="No leads match"
                  hint="Change the filters, or import a CSV to get started."
                />
              </TableCell>
            </TableRow>
          )}
        </TableBody>
      </DataTable>

      <LeadSheet leadId={openId} onClose={() => setOpenId(null)} />
    </Page>
  );
}
