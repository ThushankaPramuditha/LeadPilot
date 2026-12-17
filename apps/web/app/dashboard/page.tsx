"use client";

import Link from "next/link";
import { useEffect, useState } from "react";

import { api, ApiError, type DashboardSummary, type LeadStatus } from "@/lib/api/client";
import { ALL_STATUSES, STATUS_LABELS } from "@/lib/format";

const COUNT = new Intl.NumberFormat(undefined, { notation: "compact", maximumFractionDigits: 1 });
const USD = new Intl.NumberFormat(undefined, { style: "currency", currency: "USD" });
const SPEND_LABELS: Record<string, string> = {
  llm_tokens: "AI models",
  web_search: "Web search",
  data_credit: "Lead data",
  verification: "Email verification",
};

function Tile({ label, value, note }: { label: string; value: string; note?: string }) {
  return (
    <div className="card stat-tile">
      <span className="stat-label">{label}</span>
      <span className="stat-value">{value}</span>
      {note && <span className="small muted">{note}</span>}
    </div>
  );
}

function BudgetMeter({ spent, budget }: { spent: number; budget: number | null }) {
  if (budget === null) {
    return (
      <p>
        <strong>{USD.format(spent)}</strong> spent this month. No monthly budget is set.
      </p>
    );
  }
  const share = budget > 0 ? spent / budget : 1;
  const state = share >= 1 ? "critical" : share >= 0.8 ? "warning" : "ok";
  const status = {
    ok: null,
    warning: "⚠ Close to the budget",
    critical: "⛔ Budget reached: paid steps are paused until next month",
  }[state];
  return (
    <div className="meter-block">
      <p>
        <strong>{USD.format(spent)}</strong> of {USD.format(budget)} ({Math.round(share * 100)}%)
      </p>
      <div
        className="meter"
        role="meter"
        aria-label="Spend against the monthly budget"
        aria-valuemin={0}
        aria-valuemax={budget}
        aria-valuenow={spent}
      >
        <div className={`meter-fill meter-${state}`} style={{ width: `${Math.min(share, 1) * 100}%` }} />
      </div>
      {status && <p className={state === "critical" ? "error" : "small"}>{status}</p>}
    </div>
  );
}

function Funnel({ funnel }: { funnel: Record<string, number> }) {
  const max = Math.max(1, ...ALL_STATUSES.map((s) => funnel[s] ?? 0));
  return (
    <ul className="bar-list">
      {ALL_STATUSES.map((status: LeadStatus) => {
        const n = funnel[status] ?? 0;
        return (
          <li key={status} title={`${STATUS_LABELS[status]}: ${n} lead(s)`}>
            <span className="bar-name">{STATUS_LABELS[status]}</span>
            <span className="bar-track">
              {n > 0 && <span className="bar-fill" style={{ width: `${(n / max) * 100}%` }} />}
            </span>
            <span className="bar-value">{n.toLocaleString()}</span>
          </li>
        );
      })}
    </ul>
  );
}

export default function DashboardPage() {
  const [data, setData] = useState<DashboardSummary | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    api
      .dashboard()
      .then(setData)
      .catch((e) => setError(e instanceof ApiError ? e.message : String(e)));
  }, []);

  const month = data
    ? new Date(data.month_start).toLocaleDateString(undefined, { month: "long", timeZone: "UTC" })
    : "";
  const spent = data ? Number(data.spend_total) : 0;
  const budget = data?.budget != null ? Number(data.budget) : null;
  const unsent = data ? Object.values(data.unsent).reduce((a, b) => a + b, 0) : 0;

  return (
    <main className="page">
      <header className="page-header">
        <h1>Dashboard</h1>
        {data && <span className="muted">{month} so far</span>}
      </header>
      {error && <p className="error">{error}</p>}
      {!data && !error && <p className="muted">Loading…</p>}
      {data && (
        <>
          <div className="kpi-row">
            <Tile label="Leads added" value={COUNT.format(data.sourced)} />
            <Tile label="Leads contacted" value={COUNT.format(data.contacted)} />
            <Tile label="Replies" value={COUNT.format(data.replies)} />
            <Tile label="Interested" value={COUNT.format(data.interested)} />
            <Tile
              label="Reply rate"
              value={data.reply_rate === null ? "—" : `${(data.reply_rate * 100).toFixed(1)}%`}
              note="all time: leads that replied / leads contacted"
            />
          </div>

          <div className="dashboard-grid">
            <section className="card">
              <h2>Waiting for you</h2>
              <ul className="waiting-list">
                <li>
                  <Link href="/review">Messages to review</Link>
                  <strong>{data.review_queue}</strong>
                </li>
                <li>
                  <Link href="/replies">Replies to check</Link>
                  <strong>{data.replies_to_review}</strong>
                </li>
                <li>
                  <Link href="/sending">Approved, not sent yet</Link>
                  <strong title={`LinkedIn ${data.unsent.linkedin ?? 0}, email ${data.unsent.email ?? 0}`}>
                    {unsent}
                  </strong>
                </li>
              </ul>
            </section>

            <section className="card">
              <h2>Spend this month</h2>
              <BudgetMeter spent={spent} budget={budget} />
              <table className="mini-table">
                <tbody>
                  {Object.entries(data.spend).map(([kind, usd]) => (
                    <tr key={kind}>
                      <td>{SPEND_LABELS[kind] ?? kind}</td>
                      <td className="num">{USD.format(Number(usd))}</td>
                    </tr>
                  ))}
                  {Object.keys(data.spend).length === 0 && (
                    <tr>
                      <td className="muted">Nothing spent yet.</td>
                    </tr>
                  )}
                </tbody>
              </table>
            </section>

            <section className="card">
              <h2>Leads by status</h2>
              <Funnel funnel={data.funnel} />
            </section>
          </div>
        </>
      )}
    </main>
  );
}
