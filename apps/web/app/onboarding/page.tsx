"use client";

import { useCallback, useEffect, useState } from "react";

import { IntegrationsSection } from "@/components/onboarding/IntegrationsSection";
import { MappingSection } from "@/components/onboarding/MappingSection";
import { ModeSection } from "@/components/onboarding/ModeSection";
import { ProfileSection } from "@/components/onboarding/ProfileSection";
import { api, ApiError, type ClientOverview, type IntegrationOut } from "@/lib/api/client";

function Checklist({ setup }: { setup: ClientOverview["setup"] }) {
  const items = [
    { done: setup.profile_complete, label: "Profile with offer and ideal customer" },
    { done: setup.integrations.heyreach === "active", label: "HeyReach connected" },
    { done: setup.integrations.instantly === "active", label: "Instantly connected" },
    { done: setup.linkedin_mapped, label: "LinkedIn campaign chosen" },
    { done: setup.email_mapped, label: "Email campaign chosen" },
  ];
  return (
    <ul className="checklist">
      {items.map((i) => (
        <li key={i.label} className={i.done ? "done" : ""}>
          {i.done ? "✓" : "○"} {i.label}
        </li>
      ))}
    </ul>
  );
}

export default function OnboardingPage() {
  const [overview, setOverview] = useState<ClientOverview | null>(null);
  const [integrations, setIntegrations] = useState<IntegrationOut[]>([]);
  const [error, setError] = useState<string | null>(null);

  const refresh = useCallback(async () => {
    try {
      const [o, i] = await Promise.all([api.getClient(), api.listIntegrations()]);
      setOverview(o);
      setIntegrations(i);
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "Could not load your account");
    }
  }, []);

  useEffect(() => {
    void refresh();
  }, [refresh]);

  if (error) return <main className="page"><p className="error">{error}</p></main>;
  if (!overview) return <main className="page"><p className="muted">Loading…</p></main>;

  return (
    <main className="page narrow">
      <div className="page-header">
        <h1>Onboarding</h1>
      </div>
      <Checklist setup={overview.setup} />
      <ProfileSection profile={overview.profile} onSaved={setOverview} />
      <IntegrationsSection integrations={integrations} onChanged={refresh} />
      <MappingSection integrations={integrations} onChanged={refresh} />
      <ModeSection mode={overview.profile.mode} onSaved={setOverview} />
    </main>
  );
}
