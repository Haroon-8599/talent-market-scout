import { useState, type FormEvent } from "react";
import { AlertCircle, ClipboardCheck } from "lucide-react";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import type { SearchPlan } from "@/types/scout";

interface PlanApprovalPanelProps {
  threadId: string;
  plan: SearchPlan;
  submitting: boolean;
  serverError: string | null;
  onApprove: (edits: Partial<SearchPlan>) => Promise<void>;
  onCancel: () => Promise<void>;
}

export function PlanApprovalPanel({
  threadId,
  plan,
  submitting,
  serverError,
  onApprove,
  onCancel,
}: PlanApprovalPanelProps) {
  const [canonicalRole, setCanonicalRole] = useState(plan.canonical_role);
  const [variantsText, setVariantsText] = useState(
    plan.relevant_title_variants.join(", ")
  );
  const [targetCount, setTargetCount] = useState(
    String(plan.target_posting_count)
  );
  const [minThreshold, setMinThreshold] = useState(
    String(plan.minimum_relevant_posting_threshold)
  );
  const [dateRangeDays, setDateRangeDays] = useState(
    String(plan.date_range_days)
  );
  const [validationError, setValidationError] = useState<string | null>(null);

  const handleSubmit = async (event: FormEvent) => {
    event.preventDefault();
    const variants = variantsText
      .split(",")
      .map((s) => s.trim())
      .filter(Boolean);
    const targetNum = Number(targetCount);
    const minNum = Number(minThreshold);
    const daysNum = Number(dateRangeDays);

    if (!canonicalRole.trim()) {
      setValidationError("Canonical role cannot be empty.");
      return;
    }
    if (variants.length === 0) {
      setValidationError("Provide at least one relevant title variant.");
      return;
    }
    if (
      !Number.isFinite(targetNum) ||
      !Number.isFinite(minNum) ||
      minNum > targetNum ||
      minNum < 1
    ) {
      setValidationError(
        "Minimum threshold must be at least 1 and cannot exceed target postings."
      );
      return;
    }
    if (!Number.isFinite(daysNum) || daysNum < 1 || daysNum > 365) {
      setValidationError("Date range must be between 1 and 365 days.");
      return;
    }

    setValidationError(null);
    await onApprove({
      canonical_role: canonicalRole.trim(),
      relevant_title_variants: variants,
      target_posting_count: targetNum,
      minimum_relevant_posting_threshold: minNum,
      date_range_days: daysNum,
    });
  };

  return (
    <section
      aria-label="Search plan approval"
      className="rounded-lg border border-[#CBD5E1] bg-white"
    >
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[#E2E8F0] bg-[#F7F8FA] px-5 py-3.5 rounded-t-lg">
        <div className="flex items-center gap-2">
          <ClipboardCheck className="h-4 w-4 text-[#3157A4]" />
          <h2 className="text-sm font-semibold text-[#172033]">
            Review &amp; Approve Search Plan
          </h2>
        </div>
        <div className="flex items-center gap-2 text-xs">
          <span className="font-mono text-[#64748B]">{threadId.slice(0, 14)}</span>
          <Badge variant="default">
            {plan.country.toUpperCase()} · {plan.currency}
          </Badge>
        </div>
      </div>

      <form onSubmit={(e) => void handleSubmit(e)} className="space-y-4 p-5">
        <p className="text-sm text-[#64748B]">
          Confirm or adjust the generated search parameters before retrieving live job postings.
        </p>

        <div className="grid gap-4 sm:grid-cols-2">
          <div className="space-y-1.5">
            <label htmlFor="plan-role" className="text-xs font-medium text-[#172033]">
              Canonical role
            </label>
            <Input
              id="plan-role"
              value={canonicalRole}
              onChange={(e) => setCanonicalRole(e.target.value)}
              disabled={submitting}
            />
          </div>

          <div className="space-y-1.5">
            <label htmlFor="plan-location" className="text-xs font-medium text-[#172033]">
              Location &amp; market
            </label>
            <Input
              id="plan-location"
              value={`${plan.location} (${plan.country.toUpperCase()})`}
              disabled
            />
          </div>

          <div className="sm:col-span-2 space-y-1.5">
            <label htmlFor="plan-variants" className="text-xs font-medium text-[#172033]">
              Relevant title variants (comma-separated)
            </label>
            <Input
              id="plan-variants"
              value={variantsText}
              onChange={(e) => setVariantsText(e.target.value)}
              disabled={submitting}
            />
          </div>

          <div className="space-y-1.5">
            <label htmlFor="plan-target" className="text-xs font-medium text-[#172033]">
              Target postings
            </label>
            <Input
              id="plan-target"
              type="number"
              min={1}
              max={1000}
              value={targetCount}
              onChange={(e) => setTargetCount(e.target.value)}
              disabled={submitting}
            />
          </div>

          <div className="space-y-1.5">
            <label htmlFor="plan-min" className="text-xs font-medium text-[#172033]">
              Minimum relevant threshold
            </label>
            <Input
              id="plan-min"
              type="number"
              min={1}
              max={1000}
              value={minThreshold}
              onChange={(e) => setMinThreshold(e.target.value)}
              disabled={submitting}
            />
          </div>

          <div className="space-y-1.5">
            <label htmlFor="plan-days" className="text-xs font-medium text-[#172033]">
              Date range (days)
            </label>
            <Input
              id="plan-days"
              type="number"
              min={1}
              max={365}
              value={dateRangeDays}
              onChange={(e) => setDateRangeDays(e.target.value)}
              disabled={submitting}
            />
          </div>
        </div>

        {validationError || serverError ? (
          <div
            role="alert"
            className="flex items-start gap-2 rounded-md border border-[#FECACA] bg-[#FEF2F2] px-3 py-2.5 text-xs text-[#B91C1C]"
          >
            <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" />
            <span>{validationError ?? serverError}</span>
          </div>
        ) : null}

        <div className="flex flex-wrap items-center justify-between gap-3 border-t border-[#E2E8F0] pt-4">
          <Button
            type="button"
            variant="outline"
            onClick={() => void onCancel()}
            disabled={submitting}
          >
            Cancel run
          </Button>
          <Button type="submit" disabled={submitting}>
            {submitting ? "Approving..." : "Approve & continue"}
          </Button>
        </div>
      </form>
    </section>
  );
}
