import Link from "next/link";

import { AIModelsCard } from "@/components/AIModelsCard";
import { Page, PageHeader } from "@/components/PageHeader";
import { PasswordForm } from "@/components/PasswordForm";
import { PlanCard } from "@/components/PlanCard";
import { SlackCard } from "@/components/SlackCard";

export default function SettingsPage() {
  return (
    <Page narrow>
      <PageHeader
        section="Settings"
        title="Settings"
        description="Your plan, your password, Slack alerts and the AI models your pipeline uses."
      />
      <PlanCard />
      <PasswordForm />
      <SlackCard />
      <AIModelsCard />
      <p className="muted">
        Your company profile, approval mode and Start / Pause are on the{" "}
        <Link href="/onboarding">Onboarding</Link> page.
      </p>
    </Page>
  );
}
