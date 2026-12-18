"use client";

import { Package } from "lucide-react";
import { useCallback, useEffect, useState } from "react";

import { IconTile } from "@/components/IconTile";
import { PlanChooser } from "@/components/PlanChooser";
import { Button } from "@/components/ui/button";
import { api, ApiError, type ClientPlan } from "@/lib/api/client";

const money = (v: string | number, digits = 0) =>
  `$${Number(v).toLocaleString(undefined, {
    minimumFractionDigits: digits,
    maximumFractionDigits: digits,
  })}`;

/** One line of usage against a limit, with a thin meter. */
function Meter({ label, used, limit, text }: { label: string; used: number; limit: number; text: string }) {
  const pct = limit > 0 ? Math.min(100, (used / limit) * 100) : 0;
  return (
    <div className="flex flex-col gap-1">
      <div className="flex items-baseline justify-between gap-3">
        <span className="small">{label}</span>
        <span className="small tabular-nums">{text}</span>
      </div>
      <div
        className="h-2 w-full overflow-hidden rounded-full bg-muted"
        role="meter"
        aria-label={label}
        aria-valuemin={0}
        aria-valuemax={limit}
        aria-valuenow={used}
      >
        <div
          className={pct >= 100 ? "h-full rounded-full bg-destructive" : "h-full rounded-full bg-primary"}
          style={{ width: `${pct}%` }}
        />
      </div>
    </div>
  );
}

const CHANNEL_LABEL: Record<string, string> = { linkedin: "LinkedIn", email: "Email" };

/** Settings → Your plan: what the client's package includes and this month's usage. */
export function PlanCard() {
  const [data, setData] = useState<ClientPlan | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [changing, setChanging] = useState(false);

  const load = useCallback(() => {
    api
      .myPlan()
      .then(setData)
      .catch((e) => setError(e instanceof ApiError ? e.message : "Could not load your plan"));
  }, []);

  useEffect(() => load(), [load]);

  const chosen = () => {
    setChanging(false);
    load();
  };

  const plan = data?.plan;
  return (
    <section className="card section flex flex-col gap-4" aria-labelledby="plan-title">
      <header className="flex items-start gap-4">
        <IconTile icon={Package} />
        <div className="flex flex-col gap-1">
          <h2 id="plan-title">Your plan</h2>
          <p className="small muted m-0">
            {plan
              ? `${plan.name} · ${money(plan.price_usd_month)} a month${plan.description ? ` · ${plan.description}` : ""}`
              : "What your package includes and how much of it is used this month."}
          </p>
        </div>
      </header>
      {error && <p className="error">{error}</p>}
      {data && !plan && (
        <>
          <p className="small muted m-0">Your workspace is not on a plan yet. Choose one:</p>
          <PlanChooser currentPlanId={null} onChosen={chosen} />
        </>
      )}
      {data && plan && (
        <>
          <div className="flex flex-col gap-3">
            <Meter
              label="New leads this month"
              used={data.leads_this_month}
              limit={plan.leads_per_month}
              text={`${data.leads_this_month.toLocaleString()} of ${plan.leads_per_month.toLocaleString()}`}
            />
            <Meter
              label="AI and data spend this month"
              used={Number(data.spend_this_month)}
              limit={Number(plan.monthly_budget_usd)}
              text={`${money(data.spend_this_month, 2)} of ${money(plan.monthly_budget_usd)}`}
            />
            <Meter
              label="Users"
              used={data.users}
              limit={plan.seats}
              text={`${data.users} of ${plan.seats}`}
            />
          </div>
          <ul className="small m-0 grid list-none grid-cols-1 gap-1 p-0 sm:grid-cols-2">
            <li>Up to {plan.daily_lead_quota} new leads a day</li>
            <li>Channels: {plan.channels.map((c) => CHANNEL_LABEL[c] ?? c).join(" and ")}</li>
            <li>
              {plan.linkedin_accounts} LinkedIn account{plan.linkedin_accounts === 1 ? "" : "s"}
            </li>
            <li>
              {plan.inboxes} email inbox{plan.inboxes === 1 ? "" : "es"}
            </li>
          </ul>
          {changing ? (
            <>
              <PlanChooser currentPlanId={plan.id} onChosen={chosen} />
              <Button variant="outline" className="self-start" onClick={() => setChanging(false)}>
                Keep my plan
              </Button>
            </>
          ) : (
            <Button variant="outline" className="self-start" onClick={() => setChanging(true)}>
              Change plan
            </Button>
          )}
        </>
      )}
    </section>
  );
}
