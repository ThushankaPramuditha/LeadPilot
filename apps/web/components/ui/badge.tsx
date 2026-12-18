import * as React from "react"
import { cva, type VariantProps } from "class-variance-authority"
import { Slot } from "radix-ui"

import { cn } from "@/lib/utils"

// Pills, 12px text, 4×10 padding (DESIGN.md §6.3). Lead statuses use StatusBadge.
const badgeVariants = cva(
  "inline-flex w-fit shrink-0 items-center justify-center gap-1 rounded-full border border-transparent px-2.5 py-0.5 text-xs leading-[18px] font-medium whitespace-nowrap [&>svg]:pointer-events-none [&>svg]:size-3 [&>svg]:stroke-[1.5]",
  {
    variants: {
      variant: {
        default: "bg-rocket-blue text-white",
        secondary: "bg-surface-muted text-body",
        success: "bg-success/10 text-success",
        warning: "bg-[var(--status-notnow-bg)] text-[var(--status-notnow-fg)]",
        destructive: "bg-[var(--status-rejected-bg)] text-[var(--status-rejected-fg)]",
        outline: "border-border bg-white text-body",
      },
    },
    defaultVariants: {
      variant: "default",
    },
  }
)

function Badge({
  className,
  variant = "default",
  asChild = false,
  ...props
}: React.ComponentProps<"span"> &
  VariantProps<typeof badgeVariants> & { asChild?: boolean }) {
  const Comp = asChild ? Slot.Root : "span"

  return (
    <Comp
      data-slot="badge"
      data-variant={variant}
      className={cn(badgeVariants({ variant }), className)}
      {...props}
    />
  )
}

export { Badge, badgeVariants }
