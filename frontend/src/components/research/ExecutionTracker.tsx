import { Check, Circle, Loader2, PauseCircle, XCircle } from "lucide-react";

import { Badge } from "@/components/ui/badge";
import { statusBadgeVariant, statusLabel } from "@/lib/format";
import { cn } from "@/lib/utils";
import type { RunStatusResponse, SanitizedRunStateResponse } from "@/types/scout";

interface StageDefinition {
  id: string;
  label: string;
  nodes: string[];
}

const EXECUTION_STAGES: StageDefinition[] = [
  {
    id: "understanding",
    label: "Understanding request",
    nodes: ["intake_hiring_request"],
  },
  {
    id: "validating",
    label: "Validating requirements",
    nodes: ["validate_request"],
  },
  {
    id: "clarification",
    label: "Waiting for clarification",
    nodes: ["human_clarification", "merge_user_answers"],
  },
  {
    id: "planning",
    label: "Planning search",
    nodes: ["generate_search_plan", "review_search_plan", "validate_search_plan"],
  },
  {
    id: "retrieving",
    label: "Retrieving job postings",
    nodes: ["search_agent", "execute_jobs_api_tool"],
  },
  {
    id: "filtering",
    label: "Filtering results",
    nodes: ["normalize_and_deduplicate", "filter_relevant_postings"],
  },
  {
    id: "broadening",
    label: "Broadening search",
    nodes: ["broaden_search"],
  },
  {
    id: "analysing",
    label: "Analysing batches",
    nodes: ["prepare_analysis_batches", "analyze_postings"],
  },
  {
    id: "generating",
    label: "Generating report",
    nodes: [
      "merge_and_calculate_metrics",
      "generate_structured_market_brief",
      "validate_and_export",
    ],
  },
];

interface ExecutionTrackerProps {
  runStatus: RunStatusResponse;
  runState: SanitizedRunStateResponse | null;
}

export function ExecutionTracker({ runStatus, runState }: ExecutionTrackerProps) {
  const executedSet = new Set(runStatus.executed_nodes);
  const currentStageNode = runStatus.pipeline_stage;
  const isTerminal =
    runStatus.execution_status === "completed" ||
    runStatus.execution_status === "failed" ||
    runStatus.execution_status === "cancelled";

  const metadata = runState?.tool_execution_metadata ?? [];
  const searchQueries = metadata.filter(
    (m) => m.node === "execute_jobs_api_tool"
  );
  const analyzeMeta = [...metadata]
    .reverse()
    .find((m) => m.node === "analyze_postings");
  const prepareMeta = [...metadata]
    .reverse()
    .find((m) => m.node === "prepare_analysis_batches");

  const totalBatches =
    (analyzeMeta?.total_batches as number | undefined) ??
    (prepareMeta?.batch_count as number | undefined) ??
    0;
  const succeededBatches =
    (analyzeMeta?.succeeded_batches as number | undefined) ?? 0;

  return (
    <section
      aria-label="Research execution progress"
      className="rounded-lg border border-[#E2E8F0] bg-white"
    >
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-[#E2E8F0] px-5 py-3.5">
        <div className="flex items-center gap-2.5">
          {runStatus.execution_status === "running" ? (
            <Loader2 className="h-4 w-4 animate-spin text-[#3157A4]" />
          ) : null}
          <h2 className="text-sm font-semibold text-[#172033]">
            Execution Progress
          </h2>
          <Badge variant={statusBadgeVariant(runStatus.execution_status)}>
            {runStatus.completed_with_limitations
              ? "Completed with limitations"
              : statusLabel(runStatus.execution_status)}
          </Badge>
        </div>
        <div className="flex items-center gap-4 text-xs text-[#64748B] tabular-nums">
          <span>
            Thread:{" "}
            <code className="font-mono text-[#172033]">
              {runStatus.thread_id.slice(0, 14)}
            </code>
          </span>
          {runStatus.elapsed_seconds !== null ? (
            <span>Elapsed: {runStatus.elapsed_seconds.toFixed(1)}s</span>
          ) : null}
        </div>
      </div>

      <div className="grid gap-6 p-5 lg:grid-cols-12">
        {/* Stage checklist */}
        <div className="lg:col-span-5">
          <p className="mb-3 text-xs font-medium uppercase tracking-wider text-[#64748B]">
            Pipeline Stages
          </p>
          <ol className="space-y-2">
            {EXECUTION_STAGES.map((stage) => {
              const wasExecuted = stage.nodes.some((n) => executedSet.has(n));
              const isPausedHere =
                (stage.id === "clarification" &&
                  runStatus.execution_status === "awaiting_clarification") ||
                (stage.id === "planning" &&
                  runStatus.execution_status === "awaiting_plan_approval");
              const isCurrent =
                !isTerminal &&
                (isPausedHere || stage.nodes.includes(currentStageNode));
              const skippedOptional =
                (stage.id === "clarification" || stage.id === "broadening") &&
                !wasExecuted &&
                isTerminal;

              return (
                <li
                  key={stage.id}
                  className={cn(
                    "flex items-center justify-between rounded-md px-2.5 py-1.5 text-sm",
                    isCurrent && !isPausedHere && "bg-[#EFF4FF] font-medium text-[#3157A4]",
                    isPausedHere && "bg-[#FFFBEB] font-medium text-[#B45309]",
                    !isCurrent && wasExecuted && "text-[#172033]",
                    !isCurrent && !wasExecuted && "text-[#94A3B8]"
                  )}
                >
                  <span className="flex items-center gap-2.5">
                    {isPausedHere ? (
                      <PauseCircle className="h-4 w-4 shrink-0 text-[#B45309]" />
                    ) : isCurrent && runStatus.execution_status === "running" ? (
                      <Loader2 className="h-3.5 w-3.5 shrink-0 animate-spin text-[#3157A4]" />
                    ) : wasExecuted ? (
                      <Check className="h-4 w-4 shrink-0 text-[#15803D]" />
                    ) : runStatus.execution_status === "failed" &&
                      stage.nodes.includes(currentStageNode) ? (
                      <XCircle className="h-4 w-4 shrink-0 text-[#B91C1C]" />
                    ) : (
                      <Circle className="h-3.5 w-3.5 shrink-0 text-[#CBD5E1]" />
                    )}
                    <span>{stage.label}</span>
                  </span>
                  {skippedOptional ? (
                    <span className="text-[11px] text-[#94A3B8]">Not needed</span>
                  ) : null}
                </li>
              );
            })}
          </ol>
        </div>

        {/* Live counts and query log */}
        <div className="space-y-5 lg:col-span-7">
          <div>
            <p className="mb-2.5 text-xs font-medium uppercase tracking-wider text-[#64748B]">
              Live Retrieval &amp; Analysis Counters
            </p>
            <div className="grid grid-cols-2 gap-2.5 sm:grid-cols-3">
              <div className="rounded-md border border-[#E2E8F0] bg-[#F7F8FA]/60 px-3 py-2.5">
                <div className="text-[11px] font-medium text-[#64748B]">Raw fetched</div>
                <div className="mt-0.5 text-lg font-semibold text-[#172033] tabular-nums">
                  {runState?.raw_posting_count ?? 0}
                </div>
              </div>
              <div className="rounded-md border border-[#E2E8F0] bg-[#F7F8FA]/60 px-3 py-2.5">
                <div className="text-[11px] font-medium text-[#64748B]">Duplicates removed</div>
                <div className="mt-0.5 text-lg font-semibold text-[#172033] tabular-nums">
                  {runState?.duplicate_count ?? 0}
                </div>
              </div>
              <div className="rounded-md border border-[#E2E8F0] bg-[#F7F8FA]/60 px-3 py-2.5">
                <div className="text-[11px] font-medium text-[#64748B]">Unique postings</div>
                <div className="mt-0.5 text-lg font-semibold text-[#172033] tabular-nums">
                  {runState?.unique_posting_count ?? 0}
                </div>
              </div>
              <div className="rounded-md border border-[#E2E8F0] bg-[#F7F8FA]/60 px-3 py-2.5">
                <div className="text-[11px] font-medium text-[#64748B]">Irrelevant removed</div>
                <div className="mt-0.5 text-lg font-semibold text-[#172033] tabular-nums">
                  {runState?.rejected_posting_count ?? 0}
                </div>
              </div>
              <div className="rounded-md border border-[#E2E8F0] bg-[#F7F8FA]/60 px-3 py-2.5">
                <div className="text-[11px] font-medium text-[#64748B]">Relevant</div>
                <div className="mt-0.5 text-lg font-semibold text-[#172033] tabular-nums">
                  {runState?.relevant_posting_count ?? 0}
                </div>
              </div>
              <div className="rounded-md border border-[#E2E8F0] bg-[#F7F8FA]/60 px-3 py-2.5">
                <div className="text-[11px] font-medium text-[#64748B]">Analysed</div>
                <div className="mt-0.5 text-lg font-semibold text-[#172033] tabular-nums">
                  {Math.max(
                    0,
                    (runState?.relevant_posting_count ?? 0) -
                      (runState?.unanalyzed_posting_count ?? 0)
                  )}
                </div>
              </div>
            </div>
            <div className="mt-2.5 flex flex-wrap items-center gap-x-4 gap-y-1 text-xs text-[#64748B] tabular-nums">
              <span>Search broadening retries: {runState?.search_retry_count ?? 0} / 2</span>
              <span>Tool calls used: {runState?.tool_calls_used ?? 0}</span>
              {totalBatches > 0 ? (
                <span>
                  Batches: {succeededBatches} of {totalBatches} succeeded
                </span>
              ) : null}
              {runStatus.search_termination_reason ? (
                <span>
                  Status: {runStatus.search_termination_reason.replaceAll("_", " ")}
                </span>
              ) : null}
            </div>
            {runState?.broadening_history && runState.broadening_history.length > 0 ? (
              <div className="mt-3 space-y-1 rounded-md border border-[#E2E8F0] bg-[#F7F8FA]/60 px-3 py-2 text-xs text-[#475569]">
                <p className="font-medium text-[#172033]">Search Broadening Log</p>
                {runState.broadening_history.map((bh, idx) => (
                  <p key={idx} className="tabular-nums">
                    Retry {String(bh.retry_number ?? idx + 1)}: {String(bh.reason ?? "")}{" "}
                    (+{String(bh.additional_retrieved ?? 0)} fetched, +{String(bh.additional_relevant ?? 0)} relevant)
                  </p>
                ))}
              </div>
            ) : null}
          </div>

          <div>
            <p className="mb-2 text-xs font-medium uppercase tracking-wider text-[#64748B]">
              Actual Search Queries
            </p>
            {searchQueries.length === 0 ? (
              <p className="rounded-md border border-dashed border-[#E2E8F0] px-3 py-3 text-xs text-[#64748B]">
                {runStatus.execution_status === "running"
                  ? "Awaiting search agent tool execution..."
                  : "No live job queries executed yet."}
              </p>
            ) : (
              <div className="divide-y divide-[#E2E8F0] rounded-md border border-[#E2E8F0]">
                {searchQueries.map((entry, idx) => {
                  const args = (entry.arguments ?? {}) as Record<string, unknown>;
                  const status = String(entry.status ?? "unknown");
                  return (
                    <div
                      key={`${idx}-${status}`}
                      className="flex flex-wrap items-center justify-between gap-2 px-3 py-2 text-xs"
                    >
                      <div className="min-w-0">
                        <span className="font-medium text-[#172033]">
                          {String(args.job_title ?? "Query")}
                        </span>
                        <span className="text-[#64748B]">
                          {" "}
                          · {String(args.location ?? args.country ?? "")} · p
                          {String(args.page ?? 1)} · {String(args.max_days_old ?? 30)}d
                        </span>
                      </div>
                      <div className="flex items-center gap-2 tabular-nums">
                        {entry.fetched_count !== undefined ? (
                          <span className="text-[#64748B]">
                            {String(entry.fetched_count)} fetched
                          </span>
                        ) : null}
                        <Badge
                          variant={
                            status === "success"
                              ? "success"
                              : status === "duplicate_query_blocked"
                                ? "warning"
                                : "destructive"
                          }
                        >
                          {status}
                        </Badge>
                      </div>
                    </div>
                  );
                })}
              </div>
            )}
          </div>
        </div>
      </div>

      {runStatus.error_message ? (
        <div className="border-t border-[#FECACA] bg-[#FEF2F2] px-5 py-3 text-xs text-[#B91C1C]">
          Run failed: {runStatus.error_message}
        </div>
      ) : null}
    </section>
  );
}
