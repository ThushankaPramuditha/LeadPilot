import Link from "next/link";

import { Page, PageHeader } from "@/components/PageHeader";
import { PasswordForm } from "@/components/PasswordForm";
import { AdminSettings } from "@/components/AdminSettings";
import { SlackCard } from "@/components/SlackCard";

export default function SettingsPage() {
  return (
    <Page narrow>
      <PageHeader
        section="Settings"
        title="Settings"
        description="Your password, Slack alerts, and for admins the AI models and the provider keys."
      />
      <PasswordForm />
      <SlackCard />
      <AdminSettings />
      <p className="muted">
        Your company profile, approval mode and Start / Pause are on the{" "}
        <Link href="/onboarding">Onboarding</Link> page.
      </p>
    </Page>
  );
}
