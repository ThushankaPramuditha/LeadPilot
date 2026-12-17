import Link from "next/link";

export default function Page() {
  return (
    <main className="page">
      <h1>Settings</h1>
      <p className="muted">
        Profile, integrations, campaigns and approval mode are managed on the{" "}
        <Link href="/onboarding">Onboarding</Link> page. Users and billing come later.
      </p>
    </main>
  );
}
