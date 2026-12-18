"use client";

import { useEffect, useState } from "react";

import { Button } from "@/components/ui/button";
import {
  api,
  ApiError,
  type Campaign,
  type CampaignMappingIn,
  type CampaignMappings,
  type Channel,
  type IntegrationOut,
  type IntegrationProvider,
} from "@/lib/api/client";

const CHANNELS: { channel: Channel; provider: IntegrationProvider; label: string }[] = [
  { channel: "linkedin", provider: "heyreach", label: "LinkedIn (HeyReach)" },
  { channel: "email", provider: "instantly", label: "Email (Instantly)" },
];

interface Choice {
  campaignId: string;
  accountId: string;
}

export function MappingSection({
  integrations,
  onChanged,
}: {
  integrations: IntegrationOut[];
  onChanged: () => void;
}) {
  const [data, setData] = useState<CampaignMappings | null>(null);
  const [campaigns, setCampaigns] = useState<Partial<Record<Channel, Campaign[]>>>({});
  const [choices, setChoices] = useState<Partial<Record<Channel, Choice>>>({});
  const [loading, setLoading] = useState<Channel | null>(null);
  const [saving, setSaving] = useState(false);
  const [message, setMessage] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    api
      .getMappings()
      .then((d) => {
        setData(d);
        setChoices(
          Object.fromEntries(
            d.mappings.map((m) => [
              m.channel,
              { campaignId: m.external_campaign_id, accountId: m.linkedin_account_id ?? "" },
            ]),
          ),
        );
      })
      .catch((e) => setError(e instanceof ApiError ? e.message : "Could not load mappings"));
  }, []);

  const status = (p: IntegrationProvider) => integrations.find((i) => i.provider === p)?.status;

  async function load(channel: Channel, provider: IntegrationProvider) {
    setLoading(channel);
    setError(null);
    try {
      const list = await api.listCampaigns(provider);
      setCampaigns((c) => ({ ...c, [channel]: list }));
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "Could not load campaigns");
      onChanged(); // a rejected key changes the integration status
    } finally {
      setLoading(null);
    }
  }

  async function save() {
    setSaving(true);
    setError(null);
    setMessage(null);
    const mappings: CampaignMappingIn[] = CHANNELS.flatMap(({ channel }) => {
      const choice = choices[channel];
      if (!choice?.campaignId) return [];
      return [
        {
          channel,
          external_campaign_id: choice.campaignId,
          linkedin_account_id: channel === "linkedin" ? choice.accountId || null : null,
        },
      ];
    });
    try {
      setData(await api.saveMappings(mappings));
      setMessage("Campaigns saved.");
      onChanged();
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "Saving failed");
    } finally {
      setSaving(false);
    }
  }

  return (
    <section className="card section">
      <h2>3. Choose campaigns</h2>
      <p className="muted small">
        Each campaign&apos;s steps must use these variables exactly as written, e.g.{" "}
        <code>{"{{li_invite}}"}</code>. The platform fills them per lead.
      </p>
      <div className="mapping-grid">
        {CHANNELS.map(({ channel, provider, label }) => {
          const mapped = data?.mappings.find((m) => m.channel === channel);
          const list = campaigns[channel];
          const choice = choices[channel] ?? { campaignId: "", accountId: "" };
          const selected = list?.find((c) => c.id === choice.campaignId);
          const connected = status(provider) === "active";
          const setChoice = (patch: Partial<Choice>) =>
            setChoices((c) => ({ ...c, [channel]: { ...choice, ...patch } }));
          return (
            <div key={channel} className="mapping">
              <strong>{label}</strong>
              <p className="small">
                Variables:{" "}
                {(data?.variables[channel] ?? []).map((v) => (
                  <code key={v} className="var">{`{{${v}}}`}</code>
                ))}
              </p>
              {mapped && !list && (
                <p className="small">
                  Current: <b>{mapped.external_campaign_name ?? mapped.external_campaign_id}</b>
                  {mapped.linkedin_account_id && ` (sender ${mapped.linkedin_account_id})`}
                </p>
              )}
              {!connected ? (
                <p className="muted small">Connect {provider} above first.</p>
              ) : !list ? (
                <Button variant="secondary" className="self-start" onClick={() => load(channel, provider)} disabled={loading === channel}>
                  {loading === channel ? "Loading…" : mapped ? "Change campaign" : "Load campaigns"}
                </Button>
              ) : (
                <>
                  <select
                    value={choice.campaignId}
                    onChange={(e) => setChoice({ campaignId: e.target.value, accountId: "" })}
                  >
                    <option value="">Not mapped</option>
                    {list.map((c) => (
                      <option key={c.id} value={c.id}>
                        {c.name}
                        {c.status ? ` (${c.status})` : ""}
                      </option>
                    ))}
                  </select>
                  {channel === "linkedin" && selected && selected.account_ids.length > 1 && (
                    <select
                      value={choice.accountId}
                      onChange={(e) => setChoice({ accountId: e.target.value })}
                    >
                      <option value="">Choose sender account</option>
                      {selected.account_ids.map((a) => (
                        <option key={a} value={a}>
                          Account {a}
                        </option>
                      ))}
                    </select>
                  )}
                </>
              )}
            </div>
          );
        })}
      </div>
      <div className="actions">
        <Button onClick={save} disabled={saving || !data}>
          {saving ? "Checking campaigns…" : "Save campaigns"}
        </Button>
        {message && <span className="ok">{message}</span>}
        {error && <span className="error">{error}</span>}
      </div>
    </section>
  );
}
