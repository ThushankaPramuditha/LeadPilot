import Link from "next/link";

import { Page, PageHeader } from "@/components/PageHeader";
import { PasswordForm } from "@/components/PasswordForm";

export default function SettingsPage() {
  return (
    <Page narrow>
      <PageHeader section="Settings" title="Settings" description="Your account and password." />
      <PasswordForm />
      <p className="muted">
        Profile, integrations, campaigns and approval mode are managed on the{" "}
        <Link href="/onboarding">Onboarding</Link> page.
      </p>
    </Page>
  );
}
