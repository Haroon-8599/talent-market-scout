import * as React from "react";

import { cn } from "@/lib/utils";

const Textarea = React.forwardRef<
  HTMLTextAreaElement,
  React.TextareaHTMLAttributes<HTMLTextAreaElement>
>(({ className, ...props }, ref) => (
  <textarea
    ref={ref}
    className={cn(
      "w-full rounded-md border border-[#E2E8F0] bg-white px-3 py-2 text-sm text-[#172033] placeholder:text-[#94A3B8] focus:border-[#3157A4] focus:outline-none focus:ring-2 focus:ring-[#3157A4]/15 disabled:cursor-not-allowed disabled:bg-[#F7F8FA] disabled:text-[#64748B]",
      className
    )}
    {...props}
  />
));
Textarea.displayName = "Textarea";

export { Textarea };
