"use client";

import { Search } from "lucide-react";
import { useRouter } from "next/navigation";
import { useState } from "react";

import { Input } from "@/components/ui/input";

/** White top bar (DESIGN.md §7.1): lead search on the left, the signed-in user on the right. */
export function TopBar({ email }: { email: string }) {
  const router = useRouter();
  const [q, setQ] = useState("");

  function submit(e: React.FormEvent) {
    e.preventDefault();
    const text = q.trim();
    router.push(text ? `/leads?q=${encodeURIComponent(text)}` : "/leads");
  }

  return (
    <header className="flex h-16 items-center gap-4 border-b border-border bg-white px-4 md:px-8 lg:sticky lg:top-0 lg:z-20">
      <form role="search" onSubmit={submit} className="relative w-full max-w-md">
        <Search
          className="pointer-events-none absolute top-1/2 left-3 size-4 -translate-y-1/2 stroke-[1.5] text-subtle"
          aria-hidden
        />
        <Input
          type="search"
          aria-label="Search leads"
          placeholder="Search leads by name, company or email"
          className="bg-surface-muted pl-9"
          value={q}
          onChange={(e) => setQ(e.target.value)}
        />
      </form>
      <div className="ml-auto hidden items-center gap-3 sm:flex" title={email}>
        <span className="max-w-56 truncate text-sm text-body">{email}</span>
        <span
          className="flex size-9 items-center justify-center rounded-full bg-rocket-navy font-heading text-sm font-semibold text-white uppercase"
          aria-hidden
        >
          {email.slice(0, 1) || "?"}
        </span>
      </div>
    </header>
  );
}
