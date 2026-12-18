"use client";

import { useCallback, useEffect, useState } from "react";

import { Check } from "lucide-react";

import { AccountsSection } from "@/components/onboarding/AccountsSection";
import { IntegrationsSection } from "@/components/onboarding/IntegrationsSection";
import { MappingSection } from "@/components/onboarding/MappingSection";
import { ModeSection } from "@/components/onboarding/ModeSection";
import { ProfileSection } from "@/components/onboarding/ProfileSection";
import { StartSection } from "@/components/onboarding/StartSection";
import { Page, PageHeader } from "@/components/PageHeader";
import { PlanChooser } from "@/components/PlanChooser";
import { api, ApiError, type ClientOverview, type IntegrationOut } from "@/lib/api/client";
import { cn } from "@/lib/utils";

/** Numbered step tiles (DESIGN.md §6.6): black while open, blue with a check when done. */
function Steps({ overview }: { overview: ClientOverview }) {
  const { setup, profile } = overview;
  const onPlan = Boolean(profile.plan_id);
  const accounts = (setup.connected_linkedin ?? 0) + (setup.connected_inboxes ?? 0);
  const started = Boolean(profile.started_at);
  const steps = [
    { id: "plan", title: "Choose your plan", note: onPlan ? "Chosen" : "What LeadPilot does for you", done: onPlan },
    { id: "profile", title: "Company profile", note: setup.profile_complete ? "Complete" : "Offer and ideal customer", done: setup.profile_complete },
    { id: "accounts", title: "Connect accounts", note: accounts ? `${accounts} connected` : "LinkedIn and inboxes", done: accounts > 0 },
    { id: "mode", title: "Approval mode", note: profile.mode === "autopilot" ? "Autopilot" : "Copilot", done: true },
    { id: "start", title: "Start", note: started ? "Running" : "Find your first leads", done: started },
  ];
  return (
    <ol className="m-0 grid list-none grid-cols-2 gap-3 p-0 md:grid-cols-5">
      {steps.map((step, i) => (
        <li key={step.id}>
          <a
            href={`#${step.id}`}
            className="flex h-full flex-col gap-3 rounded-lg border border-border bg-white p-4 text-body hover:bg-surface-muted hover:no-underline"
          >
            <span
              className={cn(
                "flex size-10 items-center justify-center rounded-md font-heading text-base font-semibold text-white",
                step.done ? "bg-rocket-blue" : "bg-rocket-black",
              )}
            >
              {step.done ? (
                <Check className="size-5 stroke-[1.5]" aria-label="Done" />
              ) : (
                String(i + 1).padStart(2, "0")
              )}
            </span>
            <span className="flex flex-col">
              <span className="font-heading font-medium text-rocket-ink">{step.title}</span>
              <span className="text-xs leading-[18px] text-subtle">{step.note}</span>
            </span>
          </a>
        </li>
      ))}
    </ol>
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

  const header = (
    <PageHeader
      section="Onboarding"
      title="Set up your workspace"
      description="Choose a plan, tell LeadPilot what you sell, connect the accounts it sends from, then press Start. LeadPilot runs lead search, email checks and sending for you."
    />
  );
  if (error)
    return (
      <Page narrow>
        {header}
        <p className="error">{error}</p>
      </Page>
    );
  if (!overview)
    return (
      <Page narrow>
        {header}
        <p className="muted">Loading…</p>
      </Page>
    );

  return (
    <Page narrow>
      {header}
      <Steps overview={overview} />
      <section id="plan" className="card section flex scroll-mt-20 flex-col gap-4" aria-labelledby="plan-title">
        <div className="flex flex-col gap-1">
          <h2 id="plan-title">1. Choose your plan</h2>
          <p className="small muted m-0">
            Your plan sets how many new leads LeadPilot finds for you, the channels it uses and
            your AI and data budget. You can change it later in Settings.
          </p>
        </div>
        <PlanChooser currentPlanId={overview.profile.plan_id} onChosen={refresh} />
      </section>
      <div id="profile" className="scroll-mt-20">
        {/* Remounts when the plan changes, to show the plan's budget and daily leads. */}
        <ProfileSection
          key={overview.profile.plan_id ?? "no-plan"}
          profile={overview.profile}
          onSaved={setOverview}
        />
      </div>
      <div id="accounts" className="scroll-mt-20">
        <AccountsSection onChanged={refresh} />
      </div>
      <div id="mode" className="scroll-mt-20">
        <ModeSection mode={overview.profile.mode} onSaved={setOverview} />
      </div>
      <div id="start" className="scroll-mt-20">
        <StartSection overview={overview} onSaved={setOverview} />
      </div>
      {/* Set up by LeadPilot; shown so the client sees where things stand. */}
      <div id="tools" className="scroll-mt-20">
        <IntegrationsSection integrations={integrations} onChanged={refresh} />
      </div>
      <div id="campaigns" className="scroll-mt-20">
        <MappingSection
          keyStatus={Object.fromEntries(integrations.map((i) => [i.provider, i.status]))}
          readOnly={
            !integrations.some(
              (i) => (i.provider === "heyreach" || i.provider === "instantly") && i.owner === "client",
            )
          }
          onChanged={refresh}
        />
      </div>
    </Page>
  );
}
