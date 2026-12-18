import type { ReactNode } from "react";

import { Table } from "@/components/ui/table";
import { cn } from "@/lib/utils";

/** A table that fills a card (DESIGN.md §6.4): optional toolbar above, paging footer below. */
export function DataTable({
  children,
  toolbar,
  footer,
  className,
}: {
  children: ReactNode;
  toolbar?: ReactNode;
  footer?: ReactNode;
  className?: string;
}) {
  return (
    <div className={cn("overflow-hidden rounded-lg border border-border bg-white", className)}>
      {toolbar && (
        <div className="flex flex-wrap items-center gap-2 border-b border-border p-4">{toolbar}</div>
      )}
      <Table>{children}</Table>
      {footer && (
        <div className="flex flex-wrap items-center justify-between gap-3 border-t border-border px-4 py-3">
          {footer}
        </div>
      )}
    </div>
  );
}

/** First column: name in ink, title and company below in small muted text. */
export function NameCell({ name, sub }: { name: ReactNode; sub?: ReactNode }) {
  return (
    <div className="flex flex-col">
      <span className="font-medium text-rocket-ink">{name}</span>
      {sub && <span className="text-xs leading-[18px] text-subtle">{sub}</span>}
    </div>
  );
}
