import Link from "next/link";

import { PasswordForm } from "@/components/PasswordForm";

export default function Page() {
  return (
    <main className="page narrow">
      <h1>Settings</h1>
      <PasswordForm />
      <p className="muted">
        Profile, integrations, campaigns and approval mode are managed on the{" "}
        <Link href="/onboarding">Onboarding</Link> page.
      </p>
    </main>
  );
}
