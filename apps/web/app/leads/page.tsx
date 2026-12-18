"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";

import { Users } from "lucide-react";

import { DataTable, NameCell } from "@/components/DataTable";
import { EmptyState } from "@/components/EmptyState";
import { LeadUpload } from "@/components/LeadUpload";
import { Page, PageHeader } from "@/components/PageHeader";
import { ChannelBadge, StatusBadge } from "@/components/StatusBadge";
import { Button } from "@/components/ui/button";
import { TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import {
  api,
  ApiError,
  type Channel,
  type LeadPage,
  type LeadQuery,
  type LeadSource,
  type LeadStatus,
} from "@/lib/api/client";
import { ALL_STATUSES, formatDate, fullName, STATUS_LABELS } from "@/lib/format";

const PAGE_SIZE = 50;

export default function LeadsPage() {
  const [status, setStatus] = useState<LeadStatus | "">("");
  const [minScore, setMinScore] = useState("");
  const [source, setSource] = useState<LeadSource | "">("");
  const [channel, setChannel] = useState<Channel | "">("");
  const [offset, setOffset] = useState(0);
  const [page, setPage] = useState<LeadPage | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    const query: LeadQuery = { limit: PAGE_SIZE, offset };
    if (status) query.status = [status];
    if (minScore) query.min_score = Number(minScore);
    if (source) query.source = source;
    if (channel) query.channel = channel;
    try {
      setPage(await api.listLeads(query));
    } catch (e) {
      setError(e instanceof ApiError ? `${e.status}: ${e.message}` : "Could not reach the API");
    } finally {
      setLoading(false);
    }
  }, [status, minScore, source, channel, offset]);

  useEffect(() => {
    void load();
  }, [load]);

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
        description={`${total.toLocaleString()} lead(s). Import a CSV, or let Apollo source new ones each day.`}
      />

      <LeadUpload onUploaded={() => (offset === 0 ? void load() : setOffset(0))} />

      {error && <p className="error">{error}</p>}

      <DataTable
        toolbar={
          <>
            <select
              aria-label="Status"
              value={status}
              onChange={(e) => filterChanged(setStatus)(e.target.value as LeadStatus | "")}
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
              onChange={(e) => filterChanged(setChannel)(e.target.value as Channel | "")}
            >
              <option value="">Any channel</option>
              <option value="email">Has email</option>
              <option value="linkedin">Has LinkedIn</option>
            </select>
            <select
              aria-label="Source"
              value={source}
              onChange={(e) => filterChanged(setSource)(e.target.value as LeadSource | "")}
            >
              <option value="">All sources</option>
              <option value="csv">CSV upload</option>
              <option value="apollo">Apollo</option>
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
              {loading ? "Loading…" : `Showing ${from}–${to} of ${total.toLocaleString()}`}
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
            <TableRow key={lead.id}>
              <TableCell>
                <NameCell
                  name={<Link href={`/leads/${lead.id}`}>{fullName(lead)}</Link>}
                  sub={[lead.title, lead.company_name ?? lead.company_domain].filter(Boolean).join(" · ")}
                />
              </TableCell>
              <TableCell>
                <StatusBadge status={lead.status} />
              </TableCell>
              <TableCell className="text-right font-heading tabular-nums">
                {lead.icp_score ?? "—"}
              </TableCell>
              <TableCell>{lead.source === "apollo" ? "Apollo" : "CSV"}</TableCell>
              <TableCell>
                <div className="flex gap-1">
                  {lead.email && <ChannelBadge channel="email" title={lead.email} />}
                  {lead.linkedin_url && <ChannelBadge channel="linkedin" title={lead.linkedin_url} />}
                </div>
              </TableCell>
              <TableCell className="text-subtle">{formatDate(lead.created_at)}</TableCell>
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
    </Page>
  );
}
