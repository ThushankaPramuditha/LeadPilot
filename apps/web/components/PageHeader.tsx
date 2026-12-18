import type { ReactNode } from "react";

import { SectionLabel } from "@/components/SectionLabel";

/** Section label, then title + one-line description, with the main action on the right (§7.2). */
export function PageHeader({
  section,
  title,
  description,
  actions,
  children,
}: {
  section: string;
  title: ReactNode;
  description?: ReactNode;
  actions?: ReactNode;
  children?: ReactNode;
}) {
  return (
    <header className="flex flex-col gap-3">
      <SectionLabel>{section}</SectionLabel>
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div className="flex min-w-0 flex-col gap-1">
          <div className="flex flex-wrap items-center gap-3">
            <h1>{title}</h1>
            {children}
          </div>
          {description && <p className="m-0 max-w-3xl text-subtle">{description}</p>}
        </div>
        {actions && <div className="flex flex-wrap items-center gap-2">{actions}</div>}
      </div>
    </header>
  );
}

/** The page body: canvas padding and max width (DESIGN.md §7.1). */
export function Page({ children, narrow = false }: { children: ReactNode; narrow?: boolean }) {
  return (
    <main
      className={`mx-auto flex w-full flex-col gap-6 px-4 py-6 md:px-8 md:py-8 ${narrow ? "max-w-[960px]" : "max-w-[1280px]"}`}
    >
      {children}
    </main>
  );
}
