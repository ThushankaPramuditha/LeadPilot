"use client";

import { useEffect, useState } from "react";

import { ClientSendingCard } from "@/components/admin/ClientSendingCard";
import { PlansCard } from "@/components/admin/PlansCard";
import { PlatformKeysCard } from "@/components/admin/PlatformKeysCard";
import { Page, PageHeader } from "@/components/PageHeader";
import { api } from "@/lib/api/client";

export default function AdminPage() {
  const [allowed, setAllowed] = useState<boolean | null>(null);
  const [plansVersion, setPlansVersion] = useState(0);

  useEffect(() => {
    api
      .me()
      .then((me) => setAllowed(me.role === "platform_admin"))
      .catch(() => setAllowed(false));
  }, []);

  const header = (
    <PageHeader
      section="Admin"
      title="Platform admin"
      description="LeadPilot's provider keys, the plans clients buy, and each client's setup."
    />
  );
  if (allowed === null)
    return (
      <Page narrow>
        {header}
        <p className="muted">Loading…</p>
      </Page>
    );
  if (!allowed)
    return (
      <Page narrow>
        {header}
        <p className="error">This page is for LeadPilot platform admins.</p>
      </Page>
    );
  return (
    <Page narrow>
      {header}
      <PlatformKeysCard />
      <PlansCard onChanged={() => setPlansVersion((v) => v + 1)} />
      <ClientSendingCard plansVersion={plansVersion} />
    </Page>
  );
}
