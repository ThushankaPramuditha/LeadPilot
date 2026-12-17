"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";

import { LeadUpload } from "@/components/LeadUpload";
import { StatusBadge } from "@/components/StatusBadge";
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
    <main className="page">
      <header className="page-header">
        <h1>Leads</h1>
        <span className="muted">{total} total</span>
      </header>

      <LeadUpload onUploaded={() => (offset === 0 ? void load() : setOffset(0))} />

      <div className="filters">
        <select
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
          value={channel}
          onChange={(e) => filterChanged(setChannel)(e.target.value as Channel | "")}
        >
          <option value="">Any channel</option>
          <option value="email">Has email</option>
          <option value="linkedin">Has LinkedIn</option>
        </select>
        <select
          value={source}
          onChange={(e) => filterChanged(setSource)(e.target.value as LeadSource | "")}
        >
          <option value="">All sources</option>
          <option value="csv">CSV upload</option>
          <option value="apollo">Apollo</option>
        </select>
        <input
          type="number"
          min={0}
          max={100}
          placeholder="Min score"
          value={minScore}
          onChange={(e) => filterChanged(setMinScore)(e.target.value)}
        />
      </div>

      {error && <p className="error">{error}</p>}

      <div className="card table-wrap">
        <table>
          <thead>
            <tr>
              <th>Name</th>
              <th>Title</th>
              <th>Company</th>
              <th>Channels</th>
              <th className="num">Score</th>
              <th>Status</th>
              <th>Added</th>
            </tr>
          </thead>
          <tbody>
            {page?.items.map((lead) => (
              <tr key={lead.id}>
                <td>
                  <Link href={`/leads/${lead.id}`}>{fullName(lead)}</Link>
                </td>
                <td>{lead.title ?? "—"}</td>
                <td>{lead.company_name ?? lead.company_domain ?? "—"}</td>
                <td className="channels">
                  {lead.email && <span title={lead.email}>Email</span>}
                  {lead.linkedin_url && <span title={lead.linkedin_url}>LinkedIn</span>}
                </td>
                <td className="num">{lead.icp_score ?? "—"}</td>
                <td>
                  <StatusBadge status={lead.status} />
                </td>
                <td className="muted">{formatDate(lead.created_at)}</td>
              </tr>
            ))}
            {!loading && page?.items.length === 0 && (
              <tr>
                <td colSpan={7} className="empty">
                  No leads match. Import a CSV to get started.
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </div>

      <div className="pager">
        <span className="muted">
          {loading ? "Loading…" : `${from}–${to} of ${total}`}
        </span>
        <button disabled={offset === 0 || loading} onClick={() => setOffset(offset - PAGE_SIZE)}>
          Previous
        </button>
        <button
          disabled={offset + PAGE_SIZE >= total || loading}
          onClick={() => setOffset(offset + PAGE_SIZE)}
        >
          Next
        </button>
      </div>
    </main>
  );
}
