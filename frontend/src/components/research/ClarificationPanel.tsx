import { useEffect, useState, type FormEvent } from "react";
import { AlertCircle, HelpCircle } from "lucide-react";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import type { PendingInterruptPayload } from "@/types/scout";

interface ClarificationPanelProps {
  threadId: string;
  interrupt: PendingInterruptPayload;
  validationIssues: string[];
  submitting: boolean;
  serverError: string | null;
  onSubmitAnswers: (answers: Record<string, string>) => Promise<void>;
  onCancel: () => Promise<void>;
}

export function ClarificationPanel({
  threadId,
  interrupt,
  validationIssues,
  submitting,
  serverError,
  onSubmitAnswers,
  onCancel,
}: ClarificationPanelProps) {
  const [answers, setAnswers] = useState<Record<string, string>>({});
  const [customInputOpen, setCustomInputOpen] = useState<Record<string, boolean>>({});
  const [validationError, setValidationError] = useState<string | null>(null);

  useEffect(() => {
    setAnswers({});
    setCustomInputOpen({});
    setValidationError(null);
  }, [threadId, interrupt.attempt]);

  const handleFieldChange = (questionId: string, value: string) => {
    if (value.toLowerCase().startsWith("specify another")) {
      setCustomInputOpen((prev) => ({ ...prev, [questionId]: true }));
      setAnswers((prev) => ({ ...prev, [questionId]: "" }));
      setValidationError(null);
      return;
    }
    setAnswers((prev) => ({ ...prev, [questionId]: value }));
    if (validationError) setValidationError(null);
  };

  const handleSubmit = async (event: FormEvent) => {
    event.preventDefault();
    const cleaned: Record<string, string> = {};
    for (const q of interrupt.questions) {
      const val = (answers[q.id] ?? "").trim();
      if (val.toLowerCase().startsWith("specify another")) {
        setValidationError("Please type the corrected value in the text field below.");
        return;
      }
      if (val) {
        cleaned[q.id] = val;
      }
    }

    const unansweredConflict = interrupt.questions.find(
      (q) => q.conflict_field && !cleaned[q.id]
    );
    if (unansweredConflict) {
      setValidationError(
        `Please resolve the '${unansweredConflict.conflict_field}' conflict before continuing.`
      );
      return;
    }

    if (Object.keys(cleaned).length === 0) {
      setValidationError(
        "Provide at least one answer before continuing, or cancel the run."
      );
      return;
    }

    setValidationError(null);
    await onSubmitAnswers(cleaned);
  };

  return (
    <section
      aria-label="Clarification required"
      className="rounded-lg border border-[#FDE68A] bg-white"
    >
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[#FDE68A] bg-[#FFFBEB] px-5 py-3.5 rounded-t-lg">
        <div className="flex items-center gap-2">
          <HelpCircle className="h-4 w-4 text-[#B45309]" />
          <h2 className="text-sm font-semibold text-[#172033]">
            Clarification Required
          </h2>
        </div>
        <div className="flex items-center gap-2 text-xs text-[#64748B]">
          <span className="font-mono">{threadId.slice(0, 14)}</span>
          {interrupt.attempt !== null && interrupt.max_attempts !== null ? (
            <Badge variant="warning">
              Round {interrupt.attempt} of {interrupt.max_attempts}
            </Badge>
          ) : null}
        </div>
      </div>

      <form onSubmit={(e) => void handleSubmit(e)} className="space-y-5 p-5">
        <div className="space-y-1.5">
          <p className="text-sm text-[#172033]">{interrupt.message}</p>
          {validationIssues.length > 0 ? (
            <ul className="list-disc space-y-0.5 pl-5 text-xs text-[#64748B]">
              {validationIssues.map((issue) => (
                <li key={issue}>{issue}</li>
              ))}
            </ul>
          ) : null}
        </div>

        <div className="space-y-4">
          {interrupt.questions.map((question, idx) => (
            <div
              key={question.id}
              className="space-y-2 rounded-md border border-[#E2E8F0] bg-[#F7F8FA]/60 p-4"
            >
              <label
                htmlFor={`clarify-${question.id}`}
                className="block text-sm font-medium text-[#172033]"
              >
                {idx + 1}. {question.question}
              </label>
              <p className="text-xs text-[#64748B]">{question.reason}</p>

              {question.conflict_field &&
              question.request_value &&
              question.filter_value ? (
                <div className="grid gap-2 rounded-md border border-[#E2E8F0] bg-white p-3 text-xs sm:grid-cols-2">
                  <div>
                    <span className="font-medium text-[#64748B]">
                      From hiring request:
                    </span>
                    <p className="mt-0.5 font-semibold text-[#172033]">
                      {question.request_value}
                    </p>
                  </div>
                  <div>
                    <span className="font-medium text-[#64748B]">
                      From selected filter:
                    </span>
                    <p className="mt-0.5 font-semibold text-[#172033]">
                      {question.filter_value}
                    </p>
                  </div>
                </div>
              ) : null}

              {question.suggested_options.length > 0 ? (
                <div className="flex flex-wrap gap-1.5 pt-0.5">
                  {question.suggested_options.map((option) => {
                    const isCustomTrigger = option
                      .toLowerCase()
                      .startsWith("specify another");
                    const selected = isCustomTrigger
                      ? Boolean(customInputOpen[question.id]) &&
                        !(answers[question.id] ?? "")
                      : (answers[question.id] ?? "").trim().toLowerCase() ===
                        option.toLowerCase();
                    return (
                      <button
                        key={option}
                        type="button"
                        onClick={() => handleFieldChange(question.id, option)}
                        className={`rounded-md border px-2.5 py-1 text-xs font-medium transition-colors cursor-pointer ${
                          selected
                            ? "border-[#3157A4] bg-[#EFF4FF] text-[#3157A4]"
                            : "border-[#E2E8F0] bg-white text-[#475569] hover:border-[#CBD5E1] hover:text-[#172033]"
                        }`}
                      >
                        {option}
                      </button>
                    );
                  })}
                </div>
              ) : null}

              <Input
                id={`clarify-${question.id}`}
                value={answers[question.id] ?? ""}
                onChange={(e) => handleFieldChange(question.id, e.target.value)}
                placeholder={
                  customInputOpen[question.id]
                    ? `Enter your custom ${question.conflict_field ?? "value"}...`
                    : "Type your answer or choose an option above..."
                }
                disabled={submitting}
              />
            </div>
          ))}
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
            {submitting ? "Resuming research..." : "Continue research"}
          </Button>
        </div>
      </form>
    </section>
  );
}
