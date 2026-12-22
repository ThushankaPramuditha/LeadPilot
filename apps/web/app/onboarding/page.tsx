"use client";

import { useCallback, useEffect, useState } from "react";

import { Check } from "lucide-react";

import { ModeSection } from "@/components/onboarding/ModeSection";
import { CompetitorsCard } from "@/components/CompetitorsCard";
import { ProfileSection } from "@/components/onboarding/ProfileSection";
import { StartSection } from "@/components/onboarding/StartSection";
import { Page, PageHeader } from "@/components/PageHeader";
import { api, ApiError, type ClientOverview } from "@/lib/api/client";
import { cn } from "@/lib/utils";

/** Numbered step tiles (DESIGN.md §6.6): black while open, blue with a check when done. */
function Steps({ overview }: { overview: ClientOverview }) {
  const { setup, profile } = overview;
  const started = Boolean(profile.started_at);
  const steps = [
    { id: "profile", title: "Company profile", note: setup.profile_complete ? "Complete" : "Offer and ideal customer", done: setup.profile_complete },
    { id: "mode", title: "Approval mode", note: profile.mode === "autopilot" ? "Autopilot" : "Copilot", done: true },
    { id: "start", title: "Start", note: started ? "Running" : "Find your first leads", done: started },
  ];
  return (
    <ol className="m-0 grid list-none grid-cols-2 gap-3 p-0 md:grid-cols-3">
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
  const [error, setError] = useState<string | null>(null);

  const refresh = useCallback(async () => {
    try {
      setOverview(await api.getClient());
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
      description="Tell LeadPilot what you sell, choose the approval mode, then press Start. LeadPilot then finds leads, checks their emails, writes the messages and sends them for you."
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
      <div id="profile" className="scroll-mt-20">
        <ProfileSection
          profile={overview.profile}
          onSaved={setOverview}
        />
      </div>
      <div id="competitors" className="scroll-mt-20">
        <CompetitorsCard />
      </div>
      <div id="mode" className="scroll-mt-20">
        <ModeSection mode={overview.profile.mode} onSaved={setOverview} />
      </div>
      <div id="start" className="scroll-mt-20">
        <StartSection overview={overview} onSaved={setOverview} />
      </div>
    </Page>
  );
}
