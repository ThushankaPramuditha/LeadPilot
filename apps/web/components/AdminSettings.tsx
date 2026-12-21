"use client";

import { useEffect, useState } from "react";

import { AIModelsCard } from "@/components/AIModelsCard";
import { PlatformKeysCard } from "@/components/admin/PlatformKeysCard";
import { api } from "@/lib/api/client";

/** Settings for admins: the AI models (client admins and platform admins) and the
 * provider keys LeadPilot runs on (platform admins only; the API enforces both). */
export function AdminSettings() {
  const [role, setRole] = useState<string | null>(null);

  useEffect(() => {
    api
      .me()
      .then((me) => setRole(me.role))
      .catch(() => setRole(null));
  }, []);

  if (role !== "client_admin" && role !== "platform_admin") return null;
  return (
    <>
      <AIModelsCard />
      {role === "platform_admin" && <PlatformKeysCard />}
    </>
  );
}
