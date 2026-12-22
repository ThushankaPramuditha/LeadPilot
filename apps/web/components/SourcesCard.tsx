"use client";

import { useEffect, useState } from "react";

import { DataTable, NameCell } from "@/components/DataTable";
import { Badge } from "@/components/ui/badge";
import { Card, CardHeader, CardTitle } from "@/components/ui/card";
import { TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { api, type SourcesReport } from "@/lib/api/client";

const USD = new Intl.NumberFormat(undefined, { style: "currency", currency: "USD" });
const SOURCE_LABELS: Record<string, string> = {
  apollo: "Lead search",
  loopster: "Lead search (free data)",
  hiring: "Companies hiring",
  website_visitors: "Website visitors",
  competitor_engagement: "Competitor post engagers",
  sales_nav: "Sales Navigator lists",
  csv: "Uploaded lists",
};

const money = (v: string | null | undefined) => (v == null ? "—" : USD.format(Number(v)));
const pct = (n: number, of: number) => (of ? ` (${Math.round((n / of) * 100)}%)` : "");

/**
 * What each lead source brought in over the last 30 days and what it cost: finding the
 * leads plus all the work on them. A source that costs far more per qualified lead than
 * the best one gets a small share of the monthly budget, so money goes where it works.
 */
export function SourcesCard() {
  const [data, setData] = useState<SourcesReport | null>(null);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    api
      .sources()
      .then(setData)
      .catch(() => setFailed(true));
  }, []);

  if (failed) return null;
  const unpriced = data?.sources.some((s) => s.unpriced_credits > 0);

  return (
    <Card className="gap-0 p-0">
      <CardHeader className="p-6">
        <CardTitle>Lead sources</CardTitle>
        <span className="text-xs text-subtle">
          last {data?.window_days ?? 30} days · cost includes the AI work on each source&apos;s leads
        </span>
      </CardHeader>
      {!data && <p className="muted px-6 pb-6">Loading…</p>}
      {data && data.sources.length === 0 && <p className="muted px-6 pb-6">No leads found in the last 30 days.</p>}
      {data && data.sources.length > 0 && (
        <>
          <DataTable className="rounded-none border-x-0 border-b-0">
            <TableHeader>
              <TableRow>
                <TableHead scope="col">Source</TableHead>
                <TableHead scope="col" className="text-right">Leads</TableHead>
                <TableHead scope="col" className="text-right">Qualified</TableHead>
                <TableHead scope="col" className="text-right">Contacted</TableHead>
                <TableHead scope="col" className="text-right">Replies</TableHead>
                <TableHead scope="col" className="text-right">Spent</TableHead>
                <TableHead scope="col" className="text-right">Per qualified lead</TableHead>
                <TableHead scope="col" className="text-right">Per reply</TableHead>
                <TableHead scope="col">Budget</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {data.sources.map((s) => (
                <TableRow key={s.source}>
                  <TableCell>
                    <NameCell
                      name={SOURCE_LABELS[s.source] ?? s.source}
                      sub={
                        s.cut_reason
                          ? `Gets less: ${s.cut_reason}`
                          : !s.judged && s.source !== "csv" && s.source !== "sales_nav"
                            ? `On trial until ${data.min_leads} leads`
                            : undefined
                      }
                    />
                  </TableCell>
                  <TableCell className="text-right tabular-nums">{s.leads}</TableCell>
                  <TableCell className="text-right tabular-nums">
                    {s.qualified}
                    <span className="text-subtle">{pct(s.qualified, s.leads)}</span>
                  </TableCell>
                  <TableCell className="text-right tabular-nums">{s.contacted}</TableCell>
                  <TableCell className="text-right tabular-nums">{s.replied}</TableCell>
                  <TableCell className="text-right tabular-nums">
                    {money(s.spend)}
                    {s.unpriced_credits > 0 && <span title="Some data credits have no price set">*</span>}
                  </TableCell>
                  <TableCell className="text-right tabular-nums">{money(s.cost_per_qualified)}</TableCell>
                  <TableCell className="text-right tabular-nums">{money(s.cost_per_reply)}</TableCell>
                  <TableCell>
                    {s.source === data.best ? (
                      <Badge variant="success">Best value</Badge>
                    ) : s.cap_usd != null ? (
                      <Badge variant="warning" title={`${money(s.spend_month)} of ${money(s.cap_usd)} used this month`}>
                        Up to {money(s.cap_usd)}/mo
                      </Badge>
                    ) : s.cut_reason ? (
                      <Badge variant="warning">Set a budget to limit it</Badge>
                    ) : (
                      <Badge variant="secondary">Full budget</Badge>
                    )}
                  </TableCell>
                </TableRow>
              ))}
            </TableBody>
          </DataTable>
          <div className="flex flex-col gap-1 px-6 py-4 text-xs text-subtle">
            {Number(data.other_spend) > 0 && <p className="m-0">Setup work that serves no single source: {money(data.other_spend)}.</p>}
            {unpriced && <p className="m-0">* Some lead-data credits have no price set yet, so those costs show lower than they are.</p>}
            <p className="m-0">
              A source is compared after {data.min_leads} leads. One that costs over 3× the best source per qualified lead gets
              10% of the monthly budget. Uploads and Sales Navigator lists are never limited.
            </p>
          </div>
        </>
      )}
    </Card>
  );
}
