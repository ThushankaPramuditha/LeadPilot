"use client";

import {
  ClipboardCheck,
  LayoutDashboard,
  LogOut,
  Mail,
  Menu,
  MessageSquareReply,
  Rocket,
  Send,
  Settings,
  ShieldCheck,
  Users,
  X,
  type LucideIcon,
} from "lucide-react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useState } from "react";

import { api } from "@/lib/api/client";
import { cn } from "@/lib/utils";

const LINKS: { href: string; label: string; icon: LucideIcon }[] = [
  { href: "/dashboard", label: "Dashboard", icon: LayoutDashboard },
  { href: "/leads", label: "Leads", icon: Users },
  { href: "/review", label: "Review", icon: ClipboardCheck },
  { href: "/sent", label: "Sent messages", icon: Mail },
  { href: "/sending", label: "Sending", icon: Send },
  { href: "/replies", label: "Replies", icon: MessageSquareReply },
  { href: "/onboarding", label: "Onboarding", icon: Rocket },
];

function Wordmark() {
  // A text wordmark: the logo files come from the company (DESIGN.md §11.1).
  return (
    <Link
      href="/dashboard"
      className="font-heading text-xl font-semibold tracking-tight text-white hover:no-underline"
    >
      Lead<span className="text-rocket-sky">Pilot</span>
    </Link>
  );
}

function NavItem({
  href,
  label,
  icon: Icon,
  active,
  count,
}: {
  href: string;
  label: string;
  icon: LucideIcon;
  active: boolean;
  count?: number;
}) {
  return (
    <Link
      href={href}
      aria-current={active ? "page" : undefined}
      className={cn(
        "relative flex h-10 items-center gap-3 rounded-md px-3 font-heading text-sm font-medium transition-colors hover:no-underline",
        active
          ? "bg-white/[0.08] text-white before:absolute before:inset-y-2 before:left-0 before:w-[3px] before:rounded-full before:bg-rocket-sky"
          : "text-white/70 hover:bg-white/[0.04] hover:text-white",
      )}
    >
      <Icon className="size-5 stroke-[1.5]" aria-hidden />
      {label}
      {count ? (
        <span
          className="ml-auto rounded-full bg-rocket-yellow px-2 text-xs leading-5 font-semibold text-rocket-ink tabular-nums"
          aria-label={`${count} waiting`}
        >
          {count}
        </span>
      ) : null}
    </Link>
  );
}

export function Nav({ email, logout }: { email: string; logout: () => Promise<void> }) {
  const pathname = usePathname();
  const [open, setOpen] = useState(false);
  const [waiting, setWaiting] = useState(0);
  const [superadmin, setSuperadmin] = useState(false);
  const [autopilot, setAutopilot] = useState(false);

  // The Admin page is for platform admins only (the API enforces it too). The mode is
  // read on every navigation, so switching it in Onboarding updates the menu.
  useEffect(() => {
    api
      .me()
      .then((me) => {
        setSuperadmin(me.role === "platform_admin");
        setAutopilot(me.mode === "autopilot");
      })
      .catch(() => setSuperadmin(false));
  }, [pathname]);

  // Close the drawer and refresh the Review count on every navigation.
  useEffect(() => {
    setOpen(false);
    api
      .listReview(0, 1)
      .then((page) => setWaiting(page.total))
      .catch(() => setWaiting(0));
  }, [pathname]);

  const isActive = (href: string) => pathname.startsWith(href);

  return (
    <>
      {/* Below 1024px the sidebar becomes a drawer opened from this bar (DESIGN.md §7.1). */}
      <div className="sticky top-0 z-30 flex h-14 items-center justify-between bg-rocket-navy px-4 lg:hidden">
        <Wordmark />
        <button
          type="button"
          data-slot="button"
          onClick={() => setOpen(true)}
          className="flex size-10 items-center justify-center rounded-md text-white hover:bg-white/10"
          aria-label="Open menu"
        >
          <Menu className="size-5 stroke-[1.5]" />
        </button>
      </div>
      {open && (
        <div
          className="fixed inset-0 z-40 bg-rocket-ink/50 lg:hidden"
          onClick={() => setOpen(false)}
          aria-hidden
        />
      )}

      <nav
        className={cn(
          "fixed inset-y-0 left-0 z-50 flex w-60 shrink-0 flex-col gap-1 overflow-y-auto bg-rocket-navy px-3 py-6 transition-transform duration-200",
          "lg:sticky lg:top-0 lg:h-screen lg:translate-x-0",
          open ? "translate-x-0" : "-translate-x-full",
        )}
        aria-label="Main"
      >
        <div className="flex items-center justify-between px-3 pb-6">
          <Wordmark />
          <button
            type="button"
            data-slot="button"
            onClick={() => setOpen(false)}
            className="flex size-8 items-center justify-center rounded-md text-white/70 hover:bg-white/10 lg:hidden"
            aria-label="Close menu"
          >
            <X className="size-5 stroke-[1.5]" />
          </button>
        </div>

        {/* Autopilot approves on its own: Review shows only when a lead needs a person
            (messages QA could not fix). */}
        {LINKS.filter((l) => l.href !== "/review" || !autopilot || waiting > 0).map((link) => (
          <NavItem
            key={link.href}
            {...link}
            active={isActive(link.href)}
            count={link.href === "/review" ? waiting : undefined}
          />
        ))}

        <div className="my-3 border-t border-white/10" />
        <NavItem href="/settings" label="Settings" icon={Settings} active={isActive("/settings")} />
        {superadmin && (
          <NavItem href="/admin" label="Admin" icon={ShieldCheck} active={isActive("/admin")} />
        )}

        <div className="mt-auto flex flex-col gap-2 border-t border-white/10 px-3 pt-4">
          <span className="truncate text-xs text-on-dark-muted" title={email}>
            {email}
          </span>
          <form action={logout}>
            <button
              type="submit"
              data-slot="button"
              className="flex h-10 w-full items-center gap-3 rounded-md px-3 font-heading text-sm font-medium text-white/70 transition-colors hover:bg-white/[0.08] hover:text-white"
            >
              <LogOut className="size-5 stroke-[1.5]" aria-hidden />
              Sign out
            </button>
          </form>
        </div>
      </nav>
    </>
  );
}
