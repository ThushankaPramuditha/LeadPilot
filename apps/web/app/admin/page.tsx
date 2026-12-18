"use client";

import { useEffect, useState } from "react";

import { ClientSendingCard } from "@/components/admin/ClientSendingCard";
import { PlatformKeysCard } from "@/components/admin/PlatformKeysCard";
import { Page, PageHeader } from "@/components/PageHeader";
import { api } from "@/lib/api/client";

export default function AdminPage() {
  const [allowed, setAllowed] = useState<boolean | null>(null);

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
      description="LeadPilot's own provider keys, and each client's sending setup."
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
      <ClientSendingCard />
    </Page>
  );
}
