import Link from "next/link";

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
        description="Your plan, your password and Slack alerts."
      />
      <PlanCard />
      <PasswordForm />
      <SlackCard />
      <p className="muted">
        Your company profile, approval mode and Start / Pause are on the{" "}
        <Link href="/onboarding">Onboarding</Link> page.
      </p>
    </Page>
  );
}
