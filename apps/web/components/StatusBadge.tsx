import type { LeadStatus } from "@/lib/api/client";
import { STATUS_LABELS } from "@/lib/format";

export function StatusBadge({ status }: { status: LeadStatus }) {
  return <span className={`badge badge-${status}`}>{STATUS_LABELS[status]}</span>;
}
