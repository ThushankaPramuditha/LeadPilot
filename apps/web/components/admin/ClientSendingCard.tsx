"use client";

import { Building2 } from "lucide-react";
import { useCallback, useEffect, useMemo, useState } from "react";

import { IconTile } from "@/components/IconTile";
import { MappingSection, type MappingSource } from "@/components/onboarding/MappingSection";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  api,
  ApiError,
  type ClientHealth,
  type ClientSending,
  type IntegrationProvider,
  type Plan,
} from "@/lib/api/client";

const PROVIDER_LABEL: Record<string, string> = {
  apollo: "Apollo",
  verifier: "MillionVerifier",
  heyreach: "HeyReach",
  instantly: "Instantly",
  slack: "Slack",
};

function KeyState({ k }: { k: ClientSending["keys"][number] }) {
  if (!k.status) return <Badge variant="secondary">None</Badge>;
  const who = k.owner === "client" ? "own key" : "platform";
  if (k.status === "active") return <Badge variant="success">Active · {who}</Badge>;
  if (k.status === "invalid") return <Badge variant="destructive">Rejected · {who}</Badge>;
  return <Badge variant="secondary">{k.status} · {who}</Badge>;
}

const OWN_KEY_PROVIDERS = new Set(["apollo", "verifier", "heyreach", "instantly"]);
const SENDING_CHANNEL: Record<string, string> = { heyreach: "LinkedIn", instantly: "email" };

/** One client's own key for a provider: replaces the platform key for this client only. */
function OwnKey({
  clientId,
  k,
  onChanged,
}: {
  clientId: string;
  k: ClientSending["keys"][number];
  onChanged: () => void;
}) {
  const [open, setOpen] = useState(false);
  const [value, setValue] = useState("");
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<string | null>(null);
  const [secret, setSecret] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const label = PROVIDER_LABEL[k.provider] ?? k.provider;
  const channel = SENDING_CHANNEL[k.provider];
  const own = k.owner === "client";

  async function save() {
    setBusy(true);
    setMessage(null);
    setError(null);
    try {
      const saved = await api.admin.saveClientKey(clientId, k.provider, value.trim());
      setValue("");
      setOpen(false);
      setSecret(saved.webhook_secret ?? null);
      setMessage(
        saved.campaign_cleared
          ? `Saved. The ${channel} campaign was in the other workspace and was removed: choose one below.`
          : "Saved: this client now uses its own key.",
      );
      onChanged();
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "Could not save the key");
    } finally {
      setBusy(false);
    }
  }

  async function remove() {
    const note = channel ? ` Its ${channel} campaign will be removed and must be chosen again.` : "";
    if (!window.confirm(`Switch this client back to the platform ${label} key?${note}`)) return;
    setBusy(true);
    setMessage(null);
    setError(null);
    setSecret(null);
    try {
      const r = await api.admin.removeClientKey(clientId, k.provider);
      setMessage(
        r.campaign_cleared
          ? `Back on the platform key. Choose the ${channel} campaign again below.`
          : "Back on the platform key.",
      );
      onChanged();
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "Could not remove the key");
    } finally {
      setBusy(false);
    }
  }

  return (
    <li className="flex flex-col gap-2 rounded-md border border-border px-3 py-2">
      <div className="flex items-center justify-between gap-3">
        <span className="font-heading text-sm font-medium text-rocket-ink">{label}</span>
        <KeyState k={k} />
      </div>
      {open ? (
        <div className="flex flex-wrap items-center gap-2">
          <input
            type="password"
            autoComplete="off"
            className="min-w-0 flex-1"
            placeholder={`Client's own ${label} API key`}
            aria-label={`Client's own ${label} API key`}
            value={value}
            onChange={(e) => setValue(e.target.value)}
          />
          <Button size="sm" onClick={save} disabled={busy || !value.trim()}>
            {busy ? "Checking…" : "Save"}
          </Button>
          <Button size="sm" variant="ghost" onClick={() => setOpen(false)} disabled={busy}>
            Cancel
          </Button>
        </div>
      ) : (
        <div className="flex flex-wrap gap-2">
          <Button size="sm" variant="outline" onClick={() => setOpen(true)} disabled={busy}>
            {own ? "Replace own key" : "Use own key"}
          </Button>
          {own && (
            <Button size="sm" variant="ghost" onClick={remove} disabled={busy}>
              Use platform key
            </Button>
          )}
        </div>
      )}
      {secret && (
        <p className="small m-0">
          Webhook secret for this client&apos;s {label} workspace (shown once, copy it now):{" "}
          <code className="break-all">{secret}</code>
        </p>
      )}
      {message && <p className="ok small m-0">{message}</p>}
      {error && <p className="error small m-0">{error}</p>}
    </li>
  );
}

function Sending({ clientId }: { clientId: string }) {
  const [data, setData] = useState<ClientSending | null>(null);
  const [error, setError] = useState<string | null>(null);

  // Bumped after a key change, so the campaigns section loads again.
  const [mappingsVersion, setMappingsVersion] = useState(0);

  const reload = useCallback(() => {
    api.admin
      .clientSending(clientId)
      .then(setData)
      .catch((e) => setError(e instanceof ApiError ? e.message : "Could not load this client"));
  }, [clientId]);

  useEffect(() => {
    setData(null);
    setError(null);
    reload();
  }, [reload]);

  // Stable per client, so the mapping section loads once.
  const source = useMemo<MappingSource>(
    () => ({
      load: () => api.admin.clientSending(clientId).then((d) => d.mappings),
      campaigns: (provider: IntegrationProvider) => api.admin.clientCampaigns(clientId, provider),
      save: (mappings) => api.admin.saveClientMappings(clientId, mappings),
    }),
    [clientId],
  );

  if (error) return <p className="error">{error}</p>;
  if (!data) return <p className="muted">Loading…</p>;

  const keyStatus = Object.fromEntries(data.keys.map((k) => [k.provider, k.status]));
  return (
    <div className="flex flex-col gap-4">
      <ul className="m-0 grid list-none grid-cols-1 gap-2 p-0 sm:grid-cols-2">
        {data.keys.map((k) =>
          OWN_KEY_PROVIDERS.has(k.provider) ? (
            <OwnKey
              key={k.provider}
              clientId={clientId}
              k={k}
              onChanged={() => {
                reload();
                setMappingsVersion((v) => v + 1);
              }}
            />
          ) : (
            <li
              key={k.provider}
              className="flex items-center justify-between gap-3 rounded-md border border-border px-3 py-2"
            >
              <span className="font-heading text-sm font-medium text-rocket-ink">
                {PROVIDER_LABEL[k.provider] ?? k.provider}
              </span>
              <KeyState k={k} />
            </li>
          ),
        )}
      </ul>
      <p className="small muted m-0">
        Each client runs on the platform keys unless it has its own (e.g. its own HeyReach or
        Instantly workspace). An own key is used for this client only.
      </p>

      <div className="flex flex-col gap-1">
        <span className="label">Webhooks for this client</span>
        {Object.entries(data.webhook_urls).map(([provider, url]) => (
          <p key={provider} className="small m-0">
            {PROVIDER_LABEL[provider] ?? provider}: <code>{url}</code>
            {provider === "heyreach" ? (
              <span className="muted"> with <code>?token=</code> and the HeyReach webhook secret</span>
            ) : (
              <span className="muted"> with the <code>X-Webhook-Secret</code> header</span>
            )}
          </p>
        ))}
        <p className="small muted m-0">
          In the provider, add one webhook per client, limited to that client&apos;s campaigns.
        </p>
      </div>

      <MappingSection
        key={`${clientId}-${mappingsVersion}`}
        title="Campaigns"
        keyStatus={keyStatus}
        source={source}
        onChanged={reload}
      />
    </div>
  );
}

function PlanPicker({
  client,
  plans,
  onSaved,
}: {
  client: ClientHealth;
  plans: Plan[];
  onSaved: () => void;
}) {
  const current = client.plan_id ?? "";
  const [value, setValue] = useState(current);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => setValue(current), [current]);

  async function save() {
    setBusy(true);
    setMessage(null);
    setError(null);
    try {
      await api.admin.assignPlan(client.id, value || null);
      setMessage(value ? "Plan set; its limits apply now" : "Plan removed; limits are set by hand");
      onSaved();
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "Could not change the plan");
    } finally {
      setBusy(false);
    }
  }

  // Plans no longer offered stay listed only for the clients already on them.
  const choices = plans.filter((p) => p.active || p.id === current);
  return (
    <div className="flex flex-wrap items-end gap-3">
      <label className="flex min-w-60 flex-1 flex-col gap-1">
        <span className="label">
          Plan <span className="hint">clients choose their own; change it here only to override</span>
        </span>
        <select value={value} onChange={(e) => setValue(e.target.value)}>
          <option value="">No plan (limits set by hand)</option>
          {choices.map((p) => (
            <option key={p.id} value={p.id}>
              {p.name} · ${Number(p.price_usd_month)}/mo
            </option>
          ))}
        </select>
      </label>
      <Button onClick={save} disabled={busy || value === current}>
        {busy ? "Saving…" : "Set plan"}
      </Button>
      {message && <span className="ok">{message}</span>}
      {error && <span className="error">{error}</span>}
    </div>
  );
}

/** Admin → Client sending: per client, which keys it runs on, its webhook URLs and the
 * campaigns in the shared workspace that send its messages. */
export function ClientSendingCard({ plansVersion = 0 }: { plansVersion?: number }) {
  const [clients, setClients] = useState<ClientHealth[] | null>(null);
  const [plans, setPlans] = useState<Plan[]>([]);
  const [selected, setSelected] = useState("");
  const [error, setError] = useState<string | null>(null);

  const loadClients = useCallback(() => {
    api.admin
      .clients()
      .then((list) => {
        setClients(list);
        setSelected((s) => s || list[0]?.id || "");
      })
      .catch((e) => setError(e instanceof ApiError ? e.message : "Could not load clients"));
  }, []);

  useEffect(() => loadClients(), [loadClients, plansVersion]);
  useEffect(() => {
    api.admin
      .plans()
      .then(setPlans)
      .catch(() => setPlans([]));
  }, [plansVersion]);

  const client = clients?.find((c) => c.id === selected);

  return (
    <section className="card section flex flex-col gap-4" aria-labelledby="client-sending-title">
      <header className="flex items-start gap-4">
        <IconTile icon={Building2} />
        <div className="flex flex-col gap-1">
          <h2 id="client-sending-title">Client sending</h2>
          <p className="small muted m-0">
            Connect each client&apos;s LinkedIn account and inboxes in the HeyReach and Instantly
            workspaces, create their campaigns there, then pick those campaigns here.
          </p>
        </div>
      </header>
      {error && <p className="error">{error}</p>}
      {clients && (
        <label className="flex flex-col gap-1">
          <span className="label">Client</span>
          <select value={selected} onChange={(e) => setSelected(e.target.value)}>
            {clients.map((c) => (
              <option key={c.id} value={c.id}>
                {c.name}
                {c.plan ? ` · ${c.plan}` : ""}
                {c.problems.length ? ` (${c.problems.length} problem${c.problems.length > 1 ? "s" : ""})` : ""}
              </option>
            ))}
          </select>
        </label>
      )}
      {client && <PlanPicker client={client} plans={plans} onSaved={loadClients} />}
      {selected && <Sending clientId={selected} />}
    </section>
  );
}
