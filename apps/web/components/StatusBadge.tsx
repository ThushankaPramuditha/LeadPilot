import { Mail, UserRound } from "lucide-react";

import type { Channel, LeadStatus } from "@/lib/api/client";
import { STATUS_LABELS } from "@/lib/format";
import { cn } from "@/lib/utils";

// DESIGN.md §6.3: soft background, dark text of the same family; colours live in globals.css.
const STYLES: Record<LeadStatus, string> = {
  new: "bg-[var(--status-new-bg)] text-[var(--status-new-fg)]",
  verified: "bg-[var(--status-verified-bg)] text-[var(--status-verified-fg)]",
  qualified: "bg-[var(--status-verified-bg)] text-[var(--status-verified-fg)]",
  researched: "bg-[var(--status-researched-bg)] text-[var(--status-researched-fg)]",
  approved: "bg-[var(--status-researched-bg)] text-[var(--status-researched-fg)]",
  in_sequence: "bg-[var(--status-sequence-bg)] text-[var(--status-sequence-fg)]",
  replied: "bg-[var(--status-replied-bg)] text-[var(--status-replied-fg)]",
  interested: "bg-[var(--status-interested-bg)] text-[var(--status-interested-fg)]",
  not_now: "bg-[var(--status-notnow-bg)] text-[var(--status-notnow-fg)]",
  closed: "bg-[var(--status-closed-bg)] text-[var(--status-closed-fg)]",
  rejected: "bg-[var(--status-rejected-bg)] text-[var(--status-rejected-fg)]",
};

const PILL =
  "inline-flex w-fit items-center gap-1 rounded-full px-2.5 py-0.5 text-xs leading-[18px] font-medium whitespace-nowrap";

export function StatusBadge({ status, className }: { status: LeadStatus; className?: string }) {
  return <span className={cn(PILL, STYLES[status], className)}>{STATUS_LABELS[status]}</span>;
}

/** LinkedIn / Email outline pill (DESIGN.md §6.3). */
export function ChannelBadge({ channel, title }: { channel: Channel; title?: string }) {
  const Icon = channel === "email" ? Mail : UserRound;
  return (
    <span title={title} className={cn(PILL, "border border-border bg-white text-body")}>
      <Icon className="size-3 stroke-[1.5]" aria-hidden />
      {channel === "email" ? "Email" : "LinkedIn"}
    </span>
  );
}
