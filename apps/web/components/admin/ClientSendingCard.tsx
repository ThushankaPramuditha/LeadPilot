"use client";

import { Building2 } from "lucide-react";
import { useCallback, useEffect, useMemo, useState } from "react";

import { IconTile } from "@/components/IconTile";
import { MappingSection, type MappingSource } from "@/components/onboarding/MappingSection";
import { Badge } from "@/components/ui/badge";
import {
  api,
  ApiError,
  type ClientHealth,
  type ClientSending,
  type IntegrationProvider,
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

function Sending({ clientId }: { clientId: string }) {
  const [data, setData] = useState<ClientSending | null>(null);
  const [error, setError] = useState<string | null>(null);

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
        {data.keys.map((k) => (
          <li key={k.provider} className="flex items-center justify-between gap-3 rounded-md border border-border px-3 py-2">
            <span className="font-heading text-sm font-medium text-rocket-ink">
              {PROVIDER_LABEL[k.provider] ?? k.provider}
            </span>
            <KeyState k={k} />
          </li>
        ))}
      </ul>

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
        key={clientId}
        title="Campaigns"
        keyStatus={keyStatus}
        source={source}
        onChanged={reload}
      />
    </div>
  );
}

/** Admin → Client sending: per client, which keys it runs on, its webhook URLs and the
 * campaigns in the shared workspace that send its messages. */
export function ClientSendingCard() {
  const [clients, setClients] = useState<ClientHealth[] | null>(null);
  const [selected, setSelected] = useState("");
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    api.admin
      .clients()
      .then((list) => {
        setClients(list);
        setSelected((s) => s || list[0]?.id || "");
      })
      .catch((e) => setError(e instanceof ApiError ? e.message : "Could not load clients"));
  }, []);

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
                {c.problems.length ? ` (${c.problems.length} problem${c.problems.length > 1 ? "s" : ""})` : ""}
              </option>
            ))}
          </select>
        </label>
      )}
      {selected && <Sending clientId={selected} />}
    </section>
  );
}
