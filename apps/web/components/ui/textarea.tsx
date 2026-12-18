import * as React from "react"
import { cn } from "@/lib/utils"

function Textarea({ className, ...props }: React.ComponentProps<"textarea">) {
  return (
    <textarea
      data-slot="textarea"
      className={cn(
        "flex min-h-16 w-full rounded-sm border border-input bg-white px-3 py-2 text-sm text-rocket-ink transition-[border-color,box-shadow] outline-none placeholder:text-subtle focus-visible:border-rocket-blue focus-visible:ring-2 focus-visible:ring-rocket-blue/30 disabled:cursor-not-allowed disabled:opacity-50 aria-invalid:border-danger",
        className
      )}
      {...props}
    />
  )
}

export { Textarea }
