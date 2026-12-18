import type { LucideIcon } from "lucide-react";
import type { ReactNode } from "react";

import { IconTile } from "@/components/IconTile";

/** Icon tile, one-line title, one-line hint, one action (DESIGN.md §6.4). */
export function EmptyState({
  icon,
  title,
  hint,
  action,
}: {
  icon: LucideIcon;
  title: string;
  hint?: ReactNode;
  action?: ReactNode;
}) {
  return (
    <div className="flex flex-col items-center gap-3 px-6 py-12 text-center">
      <IconTile icon={icon} />
      <div className="flex flex-col gap-1">
        <h3>{title}</h3>
        {hint && <p className="m-0 text-subtle">{hint}</p>}
      </div>
      {action}
    </div>
  );
}
