"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";

const LINKS = [
  { href: "/dashboard", label: "Dashboard" },
  { href: "/leads", label: "Leads" },
  { href: "/review", label: "Review" },
  { href: "/sending", label: "Sending" },
  { href: "/replies", label: "Replies" },
  { href: "/onboarding", label: "Onboarding" },
  { href: "/settings", label: "Settings" },
];

export function Nav({ email, logout }: { email: string; logout: () => Promise<void> }) {
  const pathname = usePathname();
  return (
    <nav className="nav">
      <div className="brand">LeadPilot</div>
      {LINKS.map((link) => (
        <Link
          key={link.href}
          href={link.href}
          className={pathname.startsWith(link.href) ? "nav-link active" : "nav-link"}
        >
          {link.label}
        </Link>
      ))}
      <div className="nav-user">
        <span className="small muted" title={email}>
          {email}
        </span>
        <form action={logout}>
          <button type="submit" className="button secondary sign-out">
            Sign out
          </button>
        </form>
      </div>
    </nav>
  );
}
