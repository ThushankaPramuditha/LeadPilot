import * as React from "react"

import { cn } from "@/lib/utils"

// DESIGN.md §6.5: height 40, radius 6, blue border and 30% blue ring on focus.
function Input({ className, type, ...props }: React.ComponentProps<"input">) {
  return (
    <input
      type={type}
      data-slot="input"
      className={cn(
        "h-10 w-full min-w-0 rounded-sm border border-input bg-white px-3 text-sm text-rocket-ink transition-[border-color,box-shadow] outline-none placeholder:text-subtle disabled:cursor-not-allowed disabled:opacity-50",
        "focus-visible:border-rocket-blue focus-visible:ring-2 focus-visible:ring-rocket-blue/30",
        "aria-invalid:border-danger",
        className
      )}
      {...props}
    />
  )
}

export { Input }
