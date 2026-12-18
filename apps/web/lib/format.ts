import type { LeadStatus } from "./api/client";

export const STATUS_LABELS: Record<LeadStatus, string> = {
  new: "New",
  verified: "Verified",
  qualified: "Qualified",
  researched: "Researched",
  approved: "Approved",
  in_sequence: "In sequence",
  replied: "Replied",
  interested: "Interested",
  not_now: "Not now",
  closed: "Closed",
  rejected: "Rejected",
};

export const ALL_STATUSES = Object.keys(STATUS_LABELS) as LeadStatus[];

export function fullName(lead: { first_name: string | null; last_name: string | null }): string {
  return [lead.first_name, lead.last_name].filter(Boolean).join(" ") || "—";
}

export function formatDate(iso: string | null | undefined): string {
  if (!iso) return "—";
  return new Date(iso).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });
}
