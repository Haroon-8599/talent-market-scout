import * as React from "react";

import { cn } from "@/lib/utils";

const Select = React.forwardRef<
  HTMLSelectElement,
  React.SelectHTMLAttributes<HTMLSelectElement>
>(({ className, children, ...props }, ref) => (
  <select
    ref={ref}
    className={cn(
      "h-9 w-full rounded-md border border-[#E2E8F0] bg-white px-2.5 py-1.5 text-sm text-[#172033] focus:border-[#3157A4] focus:outline-none focus:ring-2 focus:ring-[#3157A4]/15 disabled:cursor-not-allowed disabled:bg-[#F7F8FA] disabled:text-[#64748B]",
      className
    )}
    {...props}
  >
    {children}
  </select>
));
Select.displayName = "Select";

export { Select };
