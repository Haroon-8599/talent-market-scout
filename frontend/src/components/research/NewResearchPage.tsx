import { useEffect, useRef, useState, type FormEvent } from "react";
import {
  AlertCircle,
  ArrowRight,
  CheckCircle2,
  ChevronDown,
  ChevronUp,
  Play,
  RotateCcw,
} from "lucide-react";

import { ClarificationPanel } from "@/components/research/ClarificationPanel";
import { ExecutionTracker } from "@/components/research/ExecutionTracker";
import { PlanApprovalPanel } from "@/components/research/PlanApprovalPanel";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Select } from "@/components/ui/select";
import { Textarea } from "@/components/ui/textarea";
import type { NavSection } from "@/components/layout/AppShell";
import type {
  CurrencyCode,
  ResearchSettings,
  RunStatusResponse,
  SanitizedRunStateResponse,
  SearchPlan,
  StartRunRequest,
  WorkMode,
} from "@/types/scout";

const EXAMPLE_REQUESTS = [
  "Data Analyst, Bangalore.",
  "Engineer, Texas.",
  "Python Developer, Mumbai.",
];

interface NewResearchPageProps {
  settings: ResearchSettings;
  resetVersion: number;
  backendOffline: boolean;
  healthError: string | null;
  activeRun: RunStatusResponse | null;
  runState: SanitizedRunStateResponse | null;
  submitting: boolean;
  errorMessage: string | null;
  onStartRun: (payload: StartRunRequest) => Promise<void>;
  onResumeClarification: (answers: Record<string, string>) => Promise<void>;
  onApprovePlan: (edits: Partial<SearchPlan>) => Promise<void>;
  onCancelRun: () => Promise<void>;
  onResetWorkspace: () => void;
  onNavigate: (section: NavSection) => void;
}

export function NewResearchPage({
  settings,
  resetVersion,
  backendOffline,
  healthError,
  activeRun,
  runState,
  submitting,
  errorMessage,
  onStartRun,
  onResumeClarification,
  onApprovePlan,
  onCancelRun,
  onResetWorkspace,
  onNavigate,
}: NewResearchPageProps) {
  const [requestText, setRequestText] = useState("");
  const [roleOverride, setRoleOverride] = useState("");
  const [locationOverride, setLocationOverride] = useState("");
  const [seniorityOverride, setSeniorityOverride] = useState("");
  const [workModeOverride, setWorkModeOverride] = useState<"" | WorkMode>("");
  const [currencyOverride, setCurrencyOverride] = useState<"" | CurrencyCode>(
    settings.preferredCurrency
  );
  const [showAdvanced, setShowAdvanced] = useState(false);
  const [planApproval, setPlanApproval] = useState(settings.planApprovalDefault);
  const [targetPostings, setTargetPostings] = useState(
    String(settings.targetPostings)
  );
  const [minimumPostings, setMinimumPostings] = useState(
    String(settings.minimumPostings)
  );
  const [dateRangeDays, setDateRangeDays] = useState(
    String(settings.searchDateRangeDays)
  );
  const [formError, setFormError] = useState<string | null>(null);
  const localSubmitRef = useRef(false);

  const isRunInFlight = activeRun?.execution_status === "running";

  const clearRunSpecificFilters = () => {
    setRoleOverride("");
    setLocationOverride("");
    setSeniorityOverride("");
    setWorkModeOverride("");
    setCurrencyOverride(settings.preferredCurrency);
    setTargetPostings(String(settings.targetPostings));
    setMinimumPostings(String(settings.minimumPostings));
    setDateRangeDays(String(settings.searchDateRangeDays));
    setPlanApproval(settings.planApprovalDefault);
    setFormError(null);
  };

  useEffect(() => {
    if (resetVersion === 0) return;
    setRequestText("");
    clearRunSpecificFilters();
  }, [resetVersion, settings]);

  useEffect(() => {
    if (activeRun) return;
    setCurrencyOverride(settings.preferredCurrency);
    setTargetPostings(String(settings.targetPostings));
    setMinimumPostings(String(settings.minimumPostings));
    setDateRangeDays(String(settings.searchDateRangeDays));
    setPlanApproval(settings.planApprovalDefault);
  }, [settings, activeRun]);

  const handleSubmit = async (event: FormEvent) => {
    event.preventDefault();
    if (submitting || isRunInFlight || backendOffline || localSubmitRef.current) return;

    const trimmed = requestText.trim();
    if (trimmed.length < 3) {
      setFormError(
        "Enter a hiring request (at least 3 characters), or pick an example below."
      );
      return;
    }

    const parsedTarget = Number(targetPostings);
    const parsedMin = Number(minimumPostings);
    const parsedDays = Number(dateRangeDays);

    if (
      !Number.isFinite(parsedTarget) ||
      parsedTarget < 10 ||
      parsedTarget > 300
    ) {
      setFormError("Target postings must be between 10 and 300.");
      return;
    }
    if (
      !Number.isFinite(parsedMin) ||
      parsedMin < 5 ||
      parsedMin > parsedTarget
    ) {
      setFormError(
        "Minimum relevant postings must be at least 5 and not exceed target postings."
      );
      return;
    }
    if (!Number.isFinite(parsedDays) || parsedDays < 1 || parsedDays > 90) {
      setFormError("Search date range must be between 1 and 90 days.");
      return;
    }

    setFormError(null);
    localSubmitRef.current = true;
    try {
      await onStartRun({
        request: trimmed,
        plan_approval_enabled: planApproval,
        role_override: roleOverride.trim() || null,
        location_override: locationOverride.trim() || null,
        seniority_override: seniorityOverride || null,
        work_mode_override: workModeOverride || null,
        currency_override: currencyOverride || null,
        target_postings: parsedTarget,
        minimum_postings: parsedMin,
        search_date_range_days: parsedDays,
        background: true,
      });
    } finally {
      localSubmitRef.current = false;
    }
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div>
          <h1 className="text-[24px] font-semibold tracking-tight text-[#172033]">
            New market research
          </h1>
          <p className="mt-1 text-sm text-[#64748B]">
            Convert a natural-language hiring request into an evidence-backed
            talent market report sourced from live job postings.
          </p>
        </div>

        {activeRun ? (
          <Button
            type="button"
            variant="outline"
            size="sm"
            onClick={onResetWorkspace}
            disabled={isRunInFlight}
          >
            <RotateCcw className="h-3.5 w-3.5" />
            New search
          </Button>
        ) : null}
      </div>

      {/* Request form */}
      {backendOffline && !activeRun ? (
        <div
          role="alert"
          className="flex items-start gap-2 rounded-md border border-[#FECACA] bg-[#FEF2F2] px-4 py-3 text-xs text-[#B91C1C]"
        >
          <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" />
          <span>
            Backend API is currently unavailable ({healthError ?? "connection failed"}). Start the FastAPI server; this workspace will reconnect automatically.
          </span>
        </div>
      ) : null}

      {!activeRun ? (
        <form
          onSubmit={(e) => void handleSubmit(e)}
          className="rounded-lg border border-[#E2E8F0] bg-white p-6 space-y-5"
        >
          <div className="space-y-2">
            <label
              htmlFor="hiring-request-input"
              className="block text-sm font-medium text-[#172033]"
            >
              Hiring request
            </label>
            <Textarea
              id="hiring-request-input"
              rows={3}
              value={requestText}
              onChange={(e) => {
                setRequestText(e.target.value);
                if (formError) setFormError(null);
              }}
              placeholder="e.g., Senior Backend Developer in Mumbai or Data Analyst, Bangalore"
              disabled={submitting}
            />
            <div className="flex flex-wrap items-center gap-2 pt-1">
              <span className="text-xs text-[#64748B]">Examples:</span>
              {EXAMPLE_REQUESTS.map((example) => (
                <button
                  key={example}
                  type="button"
                  onClick={() => {
                    clearRunSpecificFilters();
                    setRequestText(example);
                  }}
                  className="rounded-md border border-[#E2E8F0] bg-[#F7F8FA] px-2.5 py-1 text-xs text-[#475569] transition-colors hover:border-[#CBD5E1] hover:text-[#172033] cursor-pointer"
                >
                  {example}
                </button>
              ))}
            </div>
          </div>

          {/* Optional structured filters */}
          <div className="border-t border-[#E2E8F0] pt-4">
            <p className="mb-3 text-xs font-medium uppercase tracking-wider text-[#64748B]">
              Optional Filters
            </p>
            <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-5">
              <div className="space-y-1">
                <label
                  htmlFor="filter-role"
                  className="text-xs font-medium text-[#475569]"
                >
                  Role
                </label>
                <Input
                  id="filter-role"
                  value={roleOverride}
                  onChange={(e) => setRoleOverride(e.target.value)}
                  placeholder="Any (from prompt)"
                  disabled={submitting}
                />
              </div>

              <div className="space-y-1">
                <label
                  htmlFor="filter-location"
                  className="text-xs font-medium text-[#475569]"
                >
                  Location
                </label>
                <Input
                  id="filter-location"
                  value={locationOverride}
                  onChange={(e) => setLocationOverride(e.target.value)}
                  placeholder="Any (US / India)"
                  disabled={submitting}
                />
              </div>

              <div className="space-y-1">
                <label
                  htmlFor="filter-seniority"
                  className="text-xs font-medium text-[#475569]"
                >
                  Seniority
                </label>
                <Select
                  id="filter-seniority"
                  value={seniorityOverride}
                  onChange={(e) => setSeniorityOverride(e.target.value)}
                  disabled={submitting}
                >
                  <option value="">Not specified</option>
                  <option value="Junior">Junior</option>
                  <option value="Mid-level">Mid-level</option>
                  <option value="Senior">Senior</option>
                  <option value="Staff">Staff</option>
                  <option value="Lead">Lead</option>
                </Select>
              </div>

              <div className="space-y-1">
                <label
                  htmlFor="filter-workmode"
                  className="text-xs font-medium text-[#475569]"
                >
                  Work mode
                </label>
                <Select
                  id="filter-workmode"
                  value={workModeOverride}
                  onChange={(e) =>
                    setWorkModeOverride(e.target.value as "" | WorkMode)
                  }
                  disabled={submitting}
                >
                  <option value="">Not specified</option>
                  <option value="onsite">Onsite</option>
                  <option value="hybrid">Hybrid</option>
                  <option value="remote">Remote</option>
                </Select>
              </div>

              <div className="space-y-1">
                <label
                  htmlFor="filter-currency"
                  className="text-xs font-medium text-[#475569]"
                >
                  Currency
                </label>
                <Select
                  id="filter-currency"
                  value={currencyOverride}
                  onChange={(e) =>
                    setCurrencyOverride(e.target.value as "" | CurrencyCode)
                  }
                  disabled={submitting}
                >
                  <option value="">Auto (INR for India, USD for US)</option>
                  <option value="USD">USD</option>
                  <option value="INR">INR</option>
                </Select>
              </div>
            </div>
          </div>

          {/* Advanced options */}
          <div className="border-t border-[#E2E8F0] pt-3">
            <button
              type="button"
              onClick={() => setShowAdvanced((v) => !v)}
              className="inline-flex items-center gap-1.5 text-xs font-medium text-[#64748B] hover:text-[#172033] cursor-pointer"
            >
              {showAdvanced ? (
                <ChevronUp className="h-3.5 w-3.5" />
              ) : (
                <ChevronDown className="h-3.5 w-3.5" />
              )}
              Advanced search options
            </button>

            {showAdvanced ? (
              <div className="mt-3 grid gap-4 rounded-md border border-[#E2E8F0] bg-[#F7F8FA]/70 p-4 sm:grid-cols-3">
                <div className="space-y-1">
                  <label
                    htmlFor="adv-target"
                    className="text-xs font-medium text-[#475569]"
                  >
                    Target postings
                  </label>
                  <Input
                    id="adv-target"
                    type="number"
                    min={10}
                    max={300}
                    value={targetPostings}
                    onChange={(e) => setTargetPostings(e.target.value)}
                    disabled={submitting}
                  />
                </div>
                <div className="space-y-1">
                  <label
                    htmlFor="adv-min"
                    className="text-xs font-medium text-[#475569]"
                  >
                    Minimum relevant threshold
                  </label>
                  <Input
                    id="adv-min"
                    type="number"
                    min={5}
                    max={200}
                    value={minimumPostings}
                    onChange={(e) => setMinimumPostings(e.target.value)}
                    disabled={submitting}
                  />
                </div>
                <div className="space-y-1">
                  <label
                    htmlFor="adv-days"
                    className="text-xs font-medium text-[#475569]"
                  >
                    Date range (days)
                  </label>
                  <Input
                    id="adv-days"
                    type="number"
                    min={1}
                    max={90}
                    value={dateRangeDays}
                    onChange={(e) => setDateRangeDays(e.target.value)}
                    disabled={submitting}
                  />
                </div>
              </div>
            ) : null}
          </div>

          {formError || errorMessage ? (
            <div
              role="alert"
              className="flex items-start gap-2 rounded-md border border-[#FECACA] bg-[#FEF2F2] px-3 py-2.5 text-xs text-[#B91C1C]"
            >
              <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" />
              <span>{formError ?? errorMessage}</span>
            </div>
          ) : null}

          <div className="flex flex-wrap items-center justify-between gap-4 border-t border-[#E2E8F0] pt-4">
            <label className="inline-flex items-center gap-2 text-xs text-[#475569] cursor-pointer">
              <input
                type="checkbox"
                checked={planApproval}
                onChange={(e) => setPlanApproval(e.target.checked)}
                disabled={submitting}
                className="h-4 w-4 rounded border-[#CBD5E1] accent-[#3157A4]"
              />
              Pause for Search Plan approval before retrieving postings
            </label>

            <Button type="submit" disabled={submitting || backendOffline}>
              <Play className="h-3.5 w-3.5" />
              {submitting ? "Starting research..." : "Run research"}
            </Button>
          </div>
        </form>
      ) : null}

      {/* Inline Human-in-the-Loop Clarification */}
      {activeRun?.execution_status === "awaiting_clarification" &&
      activeRun.pending_interrupt ? (
        <ClarificationPanel
          threadId={activeRun.thread_id}
          interrupt={activeRun.pending_interrupt}
          validationIssues={runState?.validation_issues ?? []}
          submitting={submitting}
          serverError={errorMessage}
          onSubmitAnswers={onResumeClarification}
          onCancel={onCancelRun}
        />
      ) : null}

      {/* Optional Second Interrupt: Plan Approval */}
      {activeRun?.execution_status === "awaiting_plan_approval" &&
      activeRun.pending_interrupt?.search_plan ? (
        <PlanApprovalPanel
          threadId={activeRun.thread_id}
          plan={activeRun.pending_interrupt.search_plan}
          submitting={submitting}
          serverError={errorMessage}
          onApprove={onApprovePlan}
          onCancel={onCancelRun}
        />
      ) : null}

      {/* Completion Callout */}
      {activeRun?.execution_status === "completed" ? (
        <div className="flex flex-wrap items-center justify-between gap-4 rounded-lg border border-[#BBF7D0] bg-[#ECFDF5] px-5 py-4">
          <div className="flex items-start gap-2.5">
            <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0 text-[#15803D]" />
            <div>
              <p className="text-sm font-medium text-[#172033]">
                Market brief ready for{" "}
                {runState?.search_plan?.canonical_role ??
                  activeRun.parsed_role ??
                  "target role"}
                {runState?.search_plan?.location
                  ? ` · ${runState.search_plan.location} (${runState.search_plan.country.toUpperCase()})`
                  : ""}
              </p>
              <p className="text-xs text-[#475569]">
                {runState?.relevant_posting_count ?? 0} relevance-filtered postings
                analysed across {runState?.tool_calls_used ?? 0} provider
                search(es).
              </p>
            </div>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            {activeRun.has_market_brief ? (
              <Button size="sm" onClick={() => onNavigate("market-brief")}>
                View Market Brief
                <ArrowRight className="h-3.5 w-3.5" />
              </Button>
            ) : null}
            <Button
              size="sm"
              variant="outline"
              onClick={() => onNavigate("job-evidence")}
            >
              Inspect Evidence
            </Button>
          </div>
        </div>
      ) : null}

      {/* Real-time Execution Tracker */}
      {activeRun ? (
        <ExecutionTracker runStatus={activeRun} runState={runState} />
      ) : null}
    </div>
  );
}
