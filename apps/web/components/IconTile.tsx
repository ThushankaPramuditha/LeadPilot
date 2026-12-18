import type { LucideIcon } from "lucide-react";

import { cn } from "@/lib/utils";

/** 40×40 sky tile with a white outline icon; yellow with an ink icon on navy (DESIGN.md §5.2). */
export function IconTile({
  icon: Icon,
  tone = "sky",
  className,
}: {
  icon: LucideIcon;
  tone?: "sky" | "yellow";
  className?: string;
}) {
  return (
    <span
      className={cn(
        "flex size-10 shrink-0 items-center justify-center rounded-md",
        tone === "sky" ? "bg-rocket-sky text-white" : "bg-rocket-yellow text-rocket-ink",
        className,
      )}
      aria-hidden
    >
      <Icon className="size-5 stroke-[1.5]" />
    </span>
  );
}
