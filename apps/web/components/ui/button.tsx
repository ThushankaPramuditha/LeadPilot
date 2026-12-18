import * as React from "react"
import { cva, type VariantProps } from "class-variance-authority"
import { ArrowUpRight } from "lucide-react"
import { Slot } from "radix-ui"

import { cn } from "@/lib/utils"

// DESIGN.md §6.1. "highlight" is the yellow pill with an arrow circle: one per page at most.
const buttonVariants = cva(
  "inline-flex shrink-0 items-center justify-center gap-2 rounded-md font-heading text-sm font-medium whitespace-nowrap transition-colors outline-none focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-rocket-blue disabled:pointer-events-none disabled:opacity-50 [&_svg]:pointer-events-none [&_svg]:shrink-0 [&_svg]:stroke-[1.5] [&_svg:not([class*='size-'])]:size-4 hover:no-underline",
  {
    variants: {
      variant: {
        default: "bg-rocket-blue text-white hover:bg-rocket-blue-hover",
        secondary:
          "border border-border bg-white text-rocket-ink hover:bg-surface-muted",
        outline:
          "border border-border bg-white text-rocket-ink hover:bg-surface-muted",
        ghost: "text-body hover:bg-surface-muted hover:text-rocket-ink",
        destructive: "bg-danger text-white hover:bg-danger/90",
        highlight:
          "rounded-full bg-rocket-yellow pr-1.5 pl-5 text-rocket-ink hover:bg-rocket-yellow/90",
        link: "h-auto px-0 text-rocket-blue underline-offset-4 hover:underline",
      },
      size: {
        default: "h-10 px-4",
        sm: "h-8 gap-1.5 px-3 text-[13px]",
        lg: "h-12 px-6 text-base",
        icon: "size-10",
        "icon-sm": "size-8",
      },
    },
    defaultVariants: {
      variant: "default",
      size: "default",
    },
  }
)

function Button({
  className,
  variant = "default",
  size = "default",
  asChild = false,
  children,
  ...props
}: React.ComponentProps<"button"> &
  VariantProps<typeof buttonVariants> & {
    asChild?: boolean
  }) {
  const Comp = asChild ? Slot.Root : "button"
  const content =
    variant === "highlight" && !asChild ? (
      <>
        {children}
        <span className="flex size-7 items-center justify-center rounded-full bg-white">
          <ArrowUpRight className="size-4" aria-hidden />
        </span>
      </>
    ) : (
      children
    )

  return (
    <Comp
      data-slot="button"
      data-variant={variant}
      data-size={size}
      className={cn(buttonVariants({ variant, size, className }))}
      {...props}
    >
      {content}
    </Comp>
  )
}

export { Button, buttonVariants }
