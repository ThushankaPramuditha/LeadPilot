import Link from "next/link";

import { AIModelsCard } from "@/components/AIModelsCard";
import { Page, PageHeader } from "@/components/PageHeader";
import { PasswordForm } from "@/components/PasswordForm";

export default function SettingsPage() {
  return (
    <Page narrow>
      <PageHeader
        section="Settings"
        title="Settings"
        description="Your account, password and the AI models your pipeline uses."
      />
      <PasswordForm />
      <AIModelsCard />
      <p className="muted">
        Profile, integrations, campaigns and approval mode are managed on the{" "}
        <Link href="/onboarding">Onboarding</Link> page.
      </p>
    </Page>
  );
}
