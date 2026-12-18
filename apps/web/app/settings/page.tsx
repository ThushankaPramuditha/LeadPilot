import Link from "next/link";

import { AIModelsCard } from "@/components/AIModelsCard";
import { Page, PageHeader } from "@/components/PageHeader";
import { PasswordForm } from "@/components/PasswordForm";
import { PlanCard } from "@/components/PlanCard";

export default function SettingsPage() {
  return (
    <Page narrow>
      <PageHeader
        section="Settings"
        title="Settings"
        description="Your plan, your password and the AI models your pipeline uses."
      />
      <PlanCard />
      <PasswordForm />
      <AIModelsCard />
      <p className="muted">
        Profile, integrations, campaigns and approval mode are managed on the{" "}
        <Link href="/onboarding">Onboarding</Link> page.
      </p>
    </Page>
  );
}
