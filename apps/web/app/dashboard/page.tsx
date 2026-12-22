"use client";

import { ChevronRight, OctagonX, Star, TriangleAlert } from "lucide-react";
import Link from "next/link";
import { useEffect, useState } from "react";

import { DataTable, NameCell } from "@/components/DataTable";
import { EmptyState } from "@/components/EmptyState";
import { Page, PageHeader } from "@/components/PageHeader";
import { RepliesChart } from "@/components/RepliesChart";
import { SourcesCard } from "@/components/SourcesCard";
import { StatCard } from "@/components/StatCard";
import { Button } from "@/components/ui/button";
import { Card, CardAction, CardHeader, CardTitle } from "@/components/ui/card";
import { TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import {
  api,
  ApiError,
  type DashboardSummary,
  type InterestedPage,
  type LeadStatus,
  type RepliesByWeek,
} from "@/lib/api/client";
import { ALL_STATUSES, formatDate, fullName, STATUS_LABELS } from "@/lib/format";
import { cn } from "@/lib/utils";

const COUNT = new Intl.NumberFormat(undefined, { notation: "compact", maximumFractionDigits: 1 });
const USD = new Intl.NumberFormat(undefined, { style: "currency", currency: "USD" });
const SPEND_LABELS: Record<string, string> = {
  llm_tokens: "AI models",
  web_search: "Web search",
  data_credit: "Lead data",
  verification: "Email verification",
};

function BudgetMeter({ spent, budget }: { spent: number; budget: number | null }) {
  if (budget === null) {
    return (
      <p className="m-0">
        <strong>{USD.format(spent)}</strong> spent this month. No monthly budget is set.
      </p>
    );
  }
  const share = budget > 0 ? spent / budget : 1;
  const state = share >= 1 ? "critical" : share >= 0.8 ? "warning" : "ok";
  return (
    <div className="flex flex-col gap-2">
      <p className="m-0">
        <strong className="font-heading tabular-nums">{USD.format(spent)}</strong> of{" "}
        {USD.format(budget)} ({Math.round(share * 100)}%)
      </p>
      <div
        className="h-2 overflow-hidden rounded-full bg-surface-muted"
        role="meter"
        aria-label="Spend against the monthly budget"
        aria-valuemin={0}
        aria-valuemax={budget}
        aria-valuenow={spent}
      >
        <div
          className={cn(
            "h-full rounded-full",
            state === "ok" ? "bg-rocket-blue" : state === "warning" ? "bg-warning" : "bg-danger",
          )}
          style={{ width: `${Math.min(share, 1) * 100}%` }}
        />
      </div>
      {state === "warning" && (
        <p className="m-0 flex items-center gap-1.5 text-xs text-warning">
          <TriangleAlert className="size-4 stroke-[1.5]" aria-hidden /> Close to the budget
        </p>
      )}
      {state === "critical" && (
        <p className="m-0 flex items-center gap-1.5 text-xs text-danger">
          <OctagonX className="size-4 stroke-[1.5]" aria-hidden /> Budget reached: paid steps are
          paused until next month
        </p>
      )}
    </div>
  );
}

/** Leads by status: one hue, sorted in lifecycle order, values at the end of each bar. */
function Pipeline({ funnel }: { funnel: Record<string, number> }) {
  const max = Math.max(1, ...ALL_STATUSES.map((s) => funnel[s] ?? 0));
  return (
    <ul className="m-0 flex list-none flex-col gap-2 p-0">
      {ALL_STATUSES.map((status: LeadStatus) => {
        const n = funnel[status] ?? 0;
        return (
          <li
            key={status}
            className="grid grid-cols-[7rem_1fr_3rem] items-center gap-3"
            title={`${STATUS_LABELS[status]}: ${n} lead(s)`}
          >
            <span className="truncate text-xs text-body">{STATUS_LABELS[status]}</span>
            <span className="h-3 rounded-r bg-surface-muted">
              {n > 0 && (
                <span
                  className="block h-full min-w-[2px] rounded-r bg-rocket-blue"
                  style={{ width: `${(n / max) * 100}%` }}
                />
              )}
            </span>
            <span className="text-right font-heading text-sm text-rocket-ink tabular-nums">
              {n.toLocaleString()}
            </span>
          </li>
        );
      })}
    </ul>
  );
}

function WaitingRow({ href, label, count, title }: { href: string; label: string; count: number; title?: string }) {
  return (
    <li>
      <Link
        href={href}
        className="flex h-12 items-center justify-between gap-3 rounded-md px-3 text-rocket-ink hover:bg-surface-muted hover:no-underline"
      >
        <span>{label}</span>
        <span className="flex items-center gap-2">
          <strong className="font-heading tabular-nums" title={title}>
            {count}
          </strong>
          <ChevronRight className="size-4 stroke-[1.5] text-subtle" aria-hidden />
        </span>
      </Link>
    </li>
  );
}

export default function DashboardPage() {
  const [data, setData] = useState<DashboardSummary | null>(null);
  const [latest, setLatest] = useState<InterestedPage | null>(null);
  const [weekly, setWeekly] = useState<RepliesByWeek | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    const fail = (e: unknown) => setError(e instanceof ApiError ? e.message : String(e));
    api.dashboard().then(setData).catch(fail);
    api.interested(0, 5).then(setLatest).catch(fail);
    api.repliesByWeek(12).then(setWeekly).catch(fail);
  }, []);

  const month = data
    ? new Date(data.month_start).toLocaleDateString(undefined, { month: "long", timeZone: "UTC" })
    : "";
  const spent = data ? Number(data.spend_total) : 0;
  const budget = data?.budget != null ? Number(data.budget) : null;
  const unsent = data ? Object.values(data.unsent).reduce((a, b) => a + b, 0) : 0;

  return (
    <Page>
      <PageHeader
        section="Dashboard"
        title="Dashboard"
        description={data ? `${month} so far` : undefined}
        actions={
          <Button asChild>
            <Link href="/review">Review messages</Link>
          </Button>
        }
      />
      {error && <p className="error">{error}</p>}
      {!data && !error && <p className="muted">Loading…</p>}
      {data && (
        <>
          <div className="grid grid-cols-1 gap-6 sm:grid-cols-2 xl:grid-cols-4">
            <StatCard highlight label="Interested leads" value={COUNT.format(data.interested)} note={`${data.replies} replies in all`} />
            <StatCard label="Leads sourced" value={COUNT.format(data.sourced)} />
            <StatCard label="Leads contacted" value={COUNT.format(data.contacted)} />
            <StatCard
              label="Reply rate"
              value={data.reply_rate === null ? "—" : `${(data.reply_rate * 100).toFixed(1)}%`}
              note="all time: leads that replied / leads contacted"
            />
          </div>

          <div className="grid grid-cols-1 gap-6 lg:grid-cols-3">
            <Card className="lg:col-span-2">
              <CardHeader>
                <CardTitle>Replies over time</CardTitle>
                <span className="text-xs text-subtle">per week, last 12 weeks</span>
              </CardHeader>
              {weekly ? <RepliesChart weeks={weekly.weeks} /> : <p className="muted">Loading…</p>}
            </Card>
            <Card>
              <CardHeader>
                <CardTitle>Leads by status</CardTitle>
              </CardHeader>
              <Pipeline funnel={data.funnel} />
            </Card>

          </div>

          <SourcesCard />

          <div className="grid grid-cols-1 items-start gap-6 lg:grid-cols-3">
            <Card className="gap-0 p-0 lg:col-span-2">
              <CardHeader className="p-6">
                <CardTitle>Latest interested leads</CardTitle>
                <CardAction>
                  <Button asChild variant="secondary" size="sm">
                    <Link href="/replies?tab=interested">View all</Link>
                  </Button>
                </CardAction>
              </CardHeader>
              {latest && latest.items.length === 0 ? (
                <EmptyState icon={Star} title="No interested leads yet" hint="They appear here as soon as a reply is classified as interested." />
              ) : (
                <DataTable className="rounded-t-none border-x-0 border-b-0">
                  <TableHeader>
                    <TableRow>
                      <TableHead scope="col">Lead</TableHead>
                      <TableHead scope="col">Contact</TableHead>
                      <TableHead scope="col">Replied</TableHead>
                    </TableRow>
                  </TableHeader>
                  <TableBody>
                    {latest?.items.map(({ lead, reply }) => (
                      <TableRow key={lead.id}>
                        <TableCell>
                          <NameCell
                            name={<Link href={`/leads/${lead.id}`}>{fullName(lead)}</Link>}
                            sub={[lead.title, lead.company_name].filter(Boolean).join(" · ")}
                          />
                        </TableCell>
                        <TableCell>{lead.email ?? (lead.linkedin_url ? "LinkedIn" : "—")}</TableCell>
                        <TableCell className="text-subtle">
                          {reply ? `${reply.channel === "email" ? "Email" : "LinkedIn"}, ${formatDate(reply.received_at)}` : "—"}
                        </TableCell>
                      </TableRow>
                    ))}
                  </TableBody>
                </DataTable>
              )}
            </Card>
            <div className="flex flex-col gap-6">
              <Card>
                <CardHeader>
                  <CardTitle>Waiting for you</CardTitle>
                </CardHeader>
                <ul className="-mx-3 my-0 flex list-none flex-col p-0">
                  <WaitingRow href="/review" label="Messages to review" count={data.review_queue} />
                  <WaitingRow href="/replies" label="Replies to check" count={data.replies_to_review} />
                  <WaitingRow
                    href="/sending"
                    label="Approved, not sent yet"
                    count={unsent}
                    title={`LinkedIn ${data.unsent.linkedin ?? 0}, email ${data.unsent.email ?? 0}`}
                  />
                </ul>
              </Card>

              <Card>
                <CardHeader>
                  <CardTitle>Spend this month</CardTitle>
                </CardHeader>
                <BudgetMeter spent={spent} budget={budget} />
                <dl className="m-0 flex flex-col">
                  {Object.entries(data.spend).map(([kind, usd]) => (
                    <div key={kind} className="flex justify-between border-t border-border py-2">
                      <dt>{SPEND_LABELS[kind] ?? kind}</dt>
                      <dd className="m-0 tabular-nums">{USD.format(Number(usd))}</dd>
                    </div>
                  ))}
                  {Object.keys(data.spend).length === 0 && <p className="small muted">Nothing spent yet.</p>}
                </dl>
              </Card>
            </div>
          </div>
        </>
      )}
    </Page>
  );
}
