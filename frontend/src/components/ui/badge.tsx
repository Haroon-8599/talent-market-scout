import * as React from "react";
import { cva, type VariantProps } from "class-variance-authority";

import { cn } from "@/lib/utils";

const badgeVariants = cva(
  "inline-flex items-center gap-1 rounded-md border px-2 py-0.5 text-xs font-medium leading-tight",
  {
    variants: {
      variant: {
        default: "border-[#CBD5E1] bg-[#F8FAFC] text-[#3157A4]",
        success: "border-[#BBF7D0] bg-[#ECFDF5] text-[#15803D]",
        warning: "border-[#FDE68A] bg-[#FFFBEB] text-[#B45309]",
        destructive: "border-[#FECACA] bg-[#FEF2F2] text-[#B91C1C]",
        neutral: "border-[#E2E8F0] bg-[#F8FAFC] text-[#475569]",
      },
    },
    defaultVariants: {
      variant: "neutral",
    },
  }
);

export interface BadgeProps
  extends React.HTMLAttributes<HTMLDivElement>,
    VariantProps<typeof badgeVariants> {}

function Badge({ className, variant, ...props }: BadgeProps) {
  return (
    <div className={cn(badgeVariants({ variant }), className)} {...props} />
  );
}

export { Badge, badgeVariants };
