"use client";

import { Package } from "lucide-react";
import { useCallback, useEffect, useState } from "react";

import { IconTile } from "@/components/IconTile";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { api, ApiError, type AIModels, type Plan, type PlanIn } from "@/lib/api/client";

const STEPS = ["research", "structure", "writing", "qa"] as const;
const CHANNELS = [
  { value: "linkedin", label: "LinkedIn" },
  { value: "email", label: "Email" },
] as const;

interface Form {
  key: string;
  name: string;
  description: string;
  price: string;
  leadsPerMonth: string;
  dailyQuota: string;
  budget: string;
  channels: string[];
  linkedinAccounts: string;
  inboxes: string;
  seats: string;
  models: Record<string, string>;
  active: boolean;
  sortOrder: string;
}

const EMPTY: Form = {
  key: "",
  name: "",
  description: "",
  price: "0",
  leadsPerMonth: "300",
  dailyQuota: "15",
  budget: "50",
  channels: ["linkedin", "email"],
  linkedinAccounts: "1",
  inboxes: "2",
  seats: "2",
  models: {},
  active: true,
  sortOrder: "0",
};

function fromPlan(p: Plan): Form {
  return {
    key: p.key,
    name: p.name,
    description: p.description ?? "",
    price: String(p.price_usd_month),
    leadsPerMonth: String(p.leads_per_month),
    dailyQuota: String(p.daily_lead_quota),
    budget: String(p.monthly_budget_usd),
    channels: [...p.channels],
    linkedinAccounts: String(p.linkedin_accounts),
    inboxes: String(p.inboxes),
    seats: String(p.seats),
    models: { ...(p.ai_models ?? {}) },
    active: p.active ?? true,
    sortOrder: String(p.sort_order ?? 0),
  };
}

const int = (s: string) => Number.parseInt(s, 10) || 0;

function toBody(f: Form): PlanIn {
  return {
    key: f.key.trim(),
    name: f.name.trim(),
    description: f.description.trim(),
    price_usd_month: f.price.trim() || "0",
    leads_per_month: int(f.leadsPerMonth),
    daily_lead_quota: int(f.dailyQuota),
    monthly_budget_usd: f.budget.trim() || "0",
    channels: f.channels,
    linkedin_accounts: int(f.linkedinAccounts),
    inboxes: int(f.inboxes),
    seats: int(f.seats),
    ai_models: Object.fromEntries(Object.entries(f.models).filter(([, m]) => m)),
    active: f.active,
    sort_order: int(f.sortOrder),
  };
}

const money = (v: string | number) =>
  `$${Number(v).toLocaleString(undefined, { maximumFractionDigits: 2 })}`;

function PlanForm({
  plan,
  models,
  onDone,
  onCancel,
}: {
  plan: Plan | null;
  models: AIModels["models"];
  onDone: () => void;
  onCancel: () => void;
}) {
  const [form, setForm] = useState<Form>(() => (plan ? fromPlan(plan) : EMPTY));
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const set = (key: keyof Form) => (e: { target: { value: string } }) =>
    setForm((f) => ({ ...f, [key]: e.target.value }));
  const toggleChannel = (c: string) =>
    setForm((f) => ({
      ...f,
      channels: f.channels.includes(c) ? f.channels.filter((x) => x !== c) : [...f.channels, c],
    }));

  async function save() {
    setBusy(true);
    setError(null);
    try {
      if (plan) await api.admin.updatePlan(plan.id, toBody(form));
      else await api.admin.createPlan(toBody(form));
      onDone();
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "Could not save the plan");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="flex flex-col gap-3 rounded-md border border-border p-4">
      <div className="pair">
        <label>
          Name
          <input value={form.name} onChange={set("name")} placeholder="Growth" />
        </label>
        <label>
          Key <span className="hint">lowercase, dashes</span>
          <input value={form.key} onChange={set("key")} placeholder="growth" />
        </label>
      </div>
      <label>
        Description <span className="hint">shown to the client</span>
        <input value={form.description} onChange={set("description")} />
      </label>
      <div className="pair">
        <label>
          Price (USD / month)
          <input type="number" min={0} step="0.01" value={form.price} onChange={set("price")} />
        </label>
        <label>
          AI and data budget (USD / month)
          <input type="number" min={0} step="0.01" value={form.budget} onChange={set("budget")} />
        </label>
      </div>
      <div className="pair">
        <label>
          New leads per month
          <input type="number" min={0} value={form.leadsPerMonth} onChange={set("leadsPerMonth")} />
        </label>
        <label>
          New leads per day
          <input type="number" min={0} value={form.dailyQuota} onChange={set("dailyQuota")} />
        </label>
      </div>
      <div className="pair">
        <label>
          LinkedIn accounts
          <input
            type="number"
            min={0}
            value={form.linkedinAccounts}
            onChange={set("linkedinAccounts")}
          />
        </label>
        <label>
          Inboxes
          <input type="number" min={0} value={form.inboxes} onChange={set("inboxes")} />
        </label>
      </div>
      <div className="pair">
        <label>
          Users (seats)
          <input type="number" min={1} value={form.seats} onChange={set("seats")} />
        </label>
        <label>
          Order on the list
          <input type="number" min={0} value={form.sortOrder} onChange={set("sortOrder")} />
        </label>
      </div>
      <fieldset className="flex flex-wrap items-center gap-4 border-0 p-0">
        <legend className="label mb-1">Channels</legend>
        {CHANNELS.map((c) => (
          <label key={c.value} className="flex flex-row items-center gap-2">
            <input
              type="checkbox"
              checked={form.channels.includes(c.value)}
              onChange={() => toggleChannel(c.value)}
            />
            {c.label}
          </label>
        ))}
      </fieldset>
      <fieldset className="grid grid-cols-1 gap-3 border-0 p-0 sm:grid-cols-2">
        <legend className="label mb-1">AI model per step</legend>
        {STEPS.map((step) => (
          <label key={step}>
            {step === "qa" ? "QA" : step[0].toUpperCase() + step.slice(1)}
            <select
              value={form.models[step] ?? ""}
              onChange={(e) =>
                setForm((f) => ({ ...f, models: { ...f.models, [step]: e.target.value } }))
              }
            >
              <option value="">Default</option>
              {models
                .filter((m) => m.selectable)
                .map((m) => (
                  <option key={m.id} value={m.id}>
                    {m.id}
                  </option>
                ))}
            </select>
          </label>
        ))}
      </fieldset>
      <label className="flex flex-row items-center gap-2">
        <input
          type="checkbox"
          checked={form.active}
          onChange={(e) => setForm((f) => ({ ...f, active: e.target.checked }))}
        />
        Offered to new clients
      </label>
      {plan && plan.clients > 0 && (
        <p className="small muted m-0">
          Saving updates the {plan.clients} client{plan.clients > 1 ? "s" : ""} on this plan.
        </p>
      )}
      <div className="actions">
        <Button
          onClick={save}
          disabled={busy || !form.name.trim() || !form.key.trim() || !form.channels.length}
        >
          {busy ? "Saving…" : plan ? "Save plan" : "Create plan"}
        </Button>
        <Button variant="outline" onClick={onCancel} disabled={busy}>
          Cancel
        </Button>
        {error && <span className="error">{error}</span>}
      </div>
    </div>
  );
}

/** Admin → Plans: the packages clients buy (placeholders until pricing is final). */
export function PlansCard({ onChanged }: { onChanged?: () => void }) {
  const [plans, setPlans] = useState<Plan[] | null>(null);
  const [models, setModels] = useState<AIModels["models"]>([]);
  const [editing, setEditing] = useState<Plan | "new" | null>(null);
  const [error, setError] = useState<string | null>(null);

  const reload = useCallback(() => {
    api.admin
      .plans()
      .then(setPlans)
      .catch((e) => setError(e instanceof ApiError ? e.message : "Could not load plans"));
  }, []);

  useEffect(() => {
    reload();
    api
      .aiModels()
      .then((m) => setModels(m.models))
      .catch(() => setModels([]));
  }, [reload]);

  const done = () => {
    setEditing(null);
    reload();
    onChanged?.();
  };

  return (
    <section className="card section flex flex-col gap-4" aria-labelledby="plans-title">
      <header className="flex items-start gap-4">
        <IconTile icon={Package} />
        <div className="flex flex-col gap-1">
          <h2 id="plans-title">Plans</h2>
          <p className="small muted m-0">
            The packages clients choose from on their onboarding page. A client on a plan gets
            its daily quota, budget and AI models, and cannot change them.
          </p>
        </div>
      </header>
      {error && <p className="error">{error}</p>}
      {plans && (
        <ul className="m-0 flex list-none flex-col gap-2 p-0">
          {plans.map((p) => (
            <li
              key={p.id}
              className="flex flex-wrap items-center justify-between gap-3 rounded-md border border-border px-3 py-2"
            >
              <div className="flex flex-col">
                <span className="font-heading text-sm font-medium text-rocket-ink">
                  {p.name} · {money(p.price_usd_month)}/mo
                </span>
                <span className="small muted">
                  {p.leads_per_month.toLocaleString()} leads/mo · {p.daily_lead_quota}/day ·{" "}
                  {p.channels.join(" + ")} · {p.seats} seats · {p.clients} client
                  {p.clients === 1 ? "" : "s"}
                </span>
              </div>
              <div className="flex items-center gap-2">
                {!p.active && <Badge variant="secondary">Not offered</Badge>}
                <Button variant="outline" size="sm" onClick={() => setEditing(p)}>
                  Edit
                </Button>
              </div>
            </li>
          ))}
          {plans.length === 0 && <li className="muted small">No plans yet.</li>}
        </ul>
      )}
      {editing ? (
        <PlanForm
          key={editing === "new" ? "new" : editing.id}
          plan={editing === "new" ? null : editing}
          models={models}
          onDone={done}
          onCancel={() => setEditing(null)}
        />
      ) : (
        <Button variant="outline" className="self-start" onClick={() => setEditing("new")}>
          New plan
        </Button>
      )}
    </section>
  );
}
