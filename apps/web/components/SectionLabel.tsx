import type { ReactNode } from "react";

import { cn } from "@/lib/utils";

/** "■ LEADS": a sky square and a mono uppercase label (DESIGN.md §5.1). */
export function SectionLabel({ children, className }: { children: ReactNode; className?: string }) {
  return (
    <div className={cn("label flex items-center gap-2", className)}>
      <span className="size-2.5 shrink-0 rounded-[2px] bg-rocket-sky" aria-hidden />
      {children}
    </div>
  );
}
