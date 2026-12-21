"use client";

import { useEffect, useState } from "react";

import { AIModelsCard } from "@/components/AIModelsCard";
import { PlatformKeysCard } from "@/components/admin/PlatformKeysCard";
import { api } from "@/lib/api/client";

/** Settings for the superadmin (platform admin) only: the AI models and the provider
 * keys LeadPilot runs on. */
export function AdminSettings() {
  const [role, setRole] = useState<string | null>(null);

  useEffect(() => {
    api
      .me()
      .then((me) => setRole(me.role))
      .catch(() => setRole(null));
  }, []);

  if (role !== "platform_admin") return null;
  return (
    <>
      <AIModelsCard />
      <PlatformKeysCard />
    </>
  );
}
