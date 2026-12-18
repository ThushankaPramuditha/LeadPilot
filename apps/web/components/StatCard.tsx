import type { ReactNode } from "react";

import { cn } from "@/lib/utils";

/**
 * Label on top, big value below (DESIGN.md §6.2). `highlight` is the navy card with a
 * yellow value: one per dashboard.
 */
export function StatCard({
  label,
  value,
  note,
  highlight = false,
}: {
  label: string;
  value: ReactNode;
  note?: ReactNode;
  highlight?: boolean;
}) {
  return (
    <div
      className={cn(
        "flex flex-col gap-1 rounded-lg border p-6",
        highlight ? "border-rocket-navy bg-rocket-navy" : "border-border bg-white",
      )}
    >
      <span className={cn("text-xs leading-[18px]", highlight ? "text-white" : "text-subtle")}>
        {label}
      </span>
      <span
        className={cn(
          "font-heading text-display font-semibold tabular-nums",
          highlight ? "text-rocket-yellow" : "text-rocket-ink",
        )}
      >
        {value}
      </span>
      {note && (
        <span className={cn("text-xs leading-[18px]", highlight ? "text-on-dark-muted" : "text-subtle")}>
          {note}
        </span>
      )}
    </div>
  );
}
