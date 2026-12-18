"use client";

import { Check } from "lucide-react";
import { useEffect, useState } from "react";

import { Button } from "@/components/ui/button";
import { api, ApiError, type Plan } from "@/lib/api/client";
import { cn } from "@/lib/utils";

const ADMIN_ROLES = new Set(["client_admin", "platform_admin"]);
const CHANNEL_LABEL: Record<string, string> = { linkedin: "LinkedIn", email: "Email" };

const money = (v: string | number) =>
  `$${Number(v).toLocaleString(undefined, { maximumFractionDigits: 2 })}`;

function features(p: Plan): string[] {
  return [
    `${p.leads_per_month.toLocaleString()} new leads a month (up to ${p.daily_lead_quota} a day)`,
    `${p.channels.map((c) => CHANNEL_LABEL[c] ?? c).join(" and ")} outreach`,
    `${p.linkedin_accounts} LinkedIn account${p.linkedin_accounts === 1 ? "" : "s"}`,
    `${p.inboxes} email inbox${p.inboxes === 1 ? "" : "es"}`,
    `${p.seats} user${p.seats === 1 ? "" : "s"}`,
  ];
}

/** The plans a client can choose, side by side. Choosing applies at once (no payment
 * step yet); only admins of the workspace can choose. */
export function PlanChooser({
  currentPlanId,
  onChosen,
}: {
  currentPlanId: string | null | undefined;
  onChosen: () => void;
}) {
  const [plans, setPlans] = useState<Plan[] | null>(null);
  const [admin, setAdmin] = useState(false);
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    api
      .offeredPlans()
      .then(setPlans)
      .catch((e) => setError(e instanceof ApiError ? e.message : "Could not load the plans"));
    api
      .me()
      .then((me) => setAdmin(ADMIN_ROLES.has(me.role)))
      .catch(() => setAdmin(false));
  }, []);

  async function choose(p: Plan) {
    if (currentPlanId && !window.confirm(`Switch to ${p.name}? Its limits apply at once.`)) return;
    setBusy(p.id);
    setError(null);
    try {
      await api.choosePlan(p.id);
      onChosen();
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "Could not choose this plan");
    } finally {
      setBusy(null);
    }
  }

  if (error && !plans) return <p className="error">{error}</p>;
  if (!plans) return <p className="muted">Loading…</p>;
  if (!plans.length) return <p className="small muted m-0">No plans are offered yet.</p>;

  return (
    <div className="flex flex-col gap-3">
      <ul className="m-0 grid list-none grid-cols-1 gap-3 p-0 md:grid-cols-3">
        {plans.map((p) => {
          const current = p.id === currentPlanId;
          return (
            <li
              key={p.id}
              className={cn(
                "flex flex-col gap-3 rounded-lg border bg-white p-4",
                current ? "border-rocket-blue" : "border-border",
              )}
            >
              <div className="flex flex-col gap-1">
                <span className="font-heading font-medium text-rocket-ink">{p.name}</span>
                <span className="font-heading text-h2 font-medium text-rocket-ink tabular-nums">
                  {money(p.price_usd_month)}
                  <span className="text-sm font-normal text-subtle"> / month</span>
                </span>
                {p.description && <span className="small muted">{p.description}</span>}
              </div>
              <ul className="small m-0 flex flex-1 list-none flex-col gap-1 p-0">
                {features(p).map((f) => (
                  <li key={f} className="flex items-start gap-2">
                    <Check className="mt-0.5 size-4 shrink-0 stroke-[1.5] text-rocket-blue" aria-hidden />
                    {f}
                  </li>
                ))}
              </ul>
              {current ? (
                <Button variant="outline" disabled>
                  Current plan
                </Button>
              ) : (
                admin && (
                  <Button onClick={() => choose(p)} disabled={busy !== null}>
                    {busy === p.id ? "Choosing…" : currentPlanId ? `Switch to ${p.name}` : `Choose ${p.name}`}
                  </Button>
                )
              )}
            </li>
          );
        })}
      </ul>
      {!admin && <p className="small muted m-0">Only admins of your workspace can choose the plan.</p>}
      {error && <p className="error">{error}</p>}
    </div>
  );
}
