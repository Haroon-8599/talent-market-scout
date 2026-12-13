import { ArrowRight, Info, RefreshCw } from "lucide-react";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  formatShortDate,
  statusBadgeVariant,
  statusLabel,
} from "@/lib/format";
import type { RunStatusResponse } from "@/types/scout";

interface HistoryPageProps {
  runs: RunStatusResponse[];
  activeThreadId: string | null;
  loading: boolean;
  error: string | null;
  onRefresh: () => Promise<void>;
  onSelectRun: (run: RunStatusResponse) => Promise<void>;
}

export function HistoryPage({
  runs,
  activeThreadId,
  loading,
  error,
  onRefresh,
  onSelectRun,
}: HistoryPageProps) {
  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-[24px] font-semibold tracking-tight text-[#172033]">
            Research History
          </h1>
          <p className="mt-1 text-sm text-[#64748B]">
            Switch between completed or paused runs from the active server session.
          </p>
        </div>
        <Button
          size="sm"
          variant="outline"
          onClick={() => void onRefresh()}
          disabled={loading}
        >
          <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} />
          Refresh
        </Button>
      </div>

      <div className="flex items-start gap-2.5 rounded-md border border-[#E2E8F0] bg-white px-4 py-3 text-xs text-[#64748B]">
        <Info className="mt-0.5 h-4 w-4 shrink-0 text-[#3157A4]" />
        <span>
          Session persistence notice: Run checkpoints are stored in-memory on the
          backend (<code className="font-mono">InMemorySaver</code>). History clears
          when the backend server restarts.
        </span>
      </div>

      {error ? (
        <div className="rounded-md border border-[#FECACA] bg-[#FEF2F2] px-4 py-3 text-sm text-[#B91C1C]">
          {error}
        </div>
      ) : null}

      <div className="overflow-hidden rounded-lg border border-[#E2E8F0] bg-white">
        {runs.length === 0 ? (
          <div className="p-8 text-center text-sm text-[#64748B]">
            No runs recorded in this server session yet.
          </div>
        ) : (
          <div className="divide-y divide-[#E2E8F0]">
            {runs.map((run) => {
              const isSelected = run.thread_id === activeThreadId;
              return (
                <div
                  key={run.thread_id}
                  className={`flex flex-wrap items-center justify-between gap-4 px-5 py-4 ${
                    isSelected ? "bg-[#EFF4FF]/60" : ""
                  }`}
                >
                  <div className="min-w-0 flex-1 space-y-1">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="truncate text-sm font-medium text-[#172033]">
                        {run.resolved_role && run.resolved_location
                          ? `${run.resolved_role} — ${run.resolved_location}${run.country ? `, ${run.country.toUpperCase()}` : ""}`
                          : run.parsed_role ?? run.original_request ?? run.thread_id}
                      </span>
                      <Badge
                        variant={
                          run.completed_with_limitations
                            ? "warning"
                            : statusBadgeVariant(run.execution_status)
                        }
                      >
                        {run.completed_with_limitations
                          ? "Completed with limitations"
                          : statusLabel(run.execution_status)}
                      </Badge>
                    </div>
                    {run.original_request ? (
                      <p className="text-xs text-[#475569]">
                        Original request: {run.original_request}
                      </p>
                    ) : null}
                    <div className="flex flex-wrap items-center gap-3 text-xs text-[#64748B] tabular-nums">
                      <span className="font-mono">{run.thread_id.slice(0, 14)}</span>
                      {run.resolved_role || run.parsed_role ? (
                        <span>Resolved role: {run.resolved_role ?? run.parsed_role}</span>
                      ) : null}
                      {run.resolved_location || run.parsed_location ? (
                        <span>
                          Resolved location: {run.resolved_location ?? run.parsed_location}
                          {run.country ? ` (${run.country.toUpperCase()})` : ""}
                        </span>
                      ) : null}
                      {run.currency ? <span>Currency: {run.currency}</span> : null}
                      <span>Updated: {formatShortDate(run.updated_at)}</span>
                    </div>
                  </div>

                  <Button
                    size="sm"
                    variant={isSelected ? "default" : "outline"}
                    onClick={() => void onSelectRun(run)}
                  >
                    {isSelected ? "Active" : "Open run"}
                    <ArrowRight className="h-3.5 w-3.5" />
                  </Button>
                </div>
              );
            })}
          </div>
        )}
      </div>
    </div>
  );
}
