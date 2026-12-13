import { useMemo, useState } from "react";
import {
  Background,
  Controls,
  MarkerType,
  MiniMap,
  ReactFlow,
  type Edge,
  type Node,
} from "@xyflow/react";
import { ChevronDown, ChevronRight, Code2, Info, Layers } from "lucide-react";

import { Badge } from "@/components/ui/badge";
import { statusBadgeVariant, statusLabel } from "@/lib/format";
import type {
  GraphTopologyResponse,
  RunStatusResponse,
  SanitizedRunStateResponse,
} from "@/types/scout";

interface AgentWorkflowPageProps {
  topology: GraphTopologyResponse | null;
  topologyError: string | null;
  runStatus: RunStatusResponse | null;
  runState: SanitizedRunStateResponse | null;
}

interface GroupBox {
  id: string;
  label: string;
  x: number;
  y: number;
  width: number;
  height: number;
}

// Five logical groups organized in a compact two-row hierarchical layout (~1100 x 620).
const GROUP_BOXES: GroupBox[] = [
  {
    id: "group_understanding",
    label: "1. Request Understanding",
    x: 20,
    y: 20,
    width: 390,
    height: 270,
  },
  {
    id: "group_planning_retrieval",
    label: "2. Search Planning & Retrieval",
    x: 440,
    y: 20,
    width: 450,
    height: 270,
  },
  {
    id: "group_filtering_retry",
    label: "3. Filtering & Retry Logic",
    x: 920,
    y: 20,
    width: 240,
    height: 270,
  },
  {
    id: "group_analysis",
    label: "4. Market Analysis",
    x: 20,
    y: 330,
    width: 470,
    height: 165,
  },
  {
    id: "group_report",
    label: "5. Report Generation",
    x: 515,
    y: 330,
    width: 455,
    height: 165,
  },
];

// Compact hierarchical coordinates relative to the 5 logical groups.
// Bottom-right (x > 980, y > 320) stays open so MiniMap never overlaps __end__.
const COMPACT_NODE_POSITIONS: Record<string, { x: number; y: number; width?: number }> = {
  // Group 1: Request Understanding
  __start__: { x: 40, y: 65, width: 110 },
  intake_hiring_request: { x: 40, y: 135, width: 165 },
  validate_request: { x: 230, y: 135, width: 160 },
  human_clarification: { x: 230, y: 220, width: 160 },
  merge_user_answers: { x: 40, y: 220, width: 165 },

  // Group 2: Search Planning & Retrieval
  generate_search_plan: { x: 460, y: 65, width: 185 },
  review_search_plan: { x: 460, y: 145, width: 185 },
  validate_search_plan: { x: 680, y: 65, width: 185 },
  search_agent: { x: 680, y: 145, width: 185 },
  execute_jobs_api_tool: { x: 680, y: 225, width: 185 },

  // Group 3: Filtering & Retry Logic
  normalize_and_deduplicate: { x: 945, y: 65, width: 190 },
  filter_relevant_postings: { x: 945, y: 145, width: 190 },
  broaden_search: { x: 945, y: 225, width: 190 },

  // Group 4: Market Analysis
  prepare_analysis_batches: { x: 35, y: 390, width: 145 },
  analyze_postings: { x: 195, y: 390, width: 140 },
  merge_and_calculate_metrics: { x: 350, y: 390, width: 130 },

  // Group 5: Report Generation
  generate_structured_market_brief: { x: 530, y: 390, width: 155 },
  validate_and_export: { x: 700, y: 390, width: 145 },
  __end__: { x: 860, y: 390, width: 95 },
};

const OPTIONAL_BRANCH_NODES = new Set([
  "human_clarification",
  "merge_user_answers",
  "review_search_plan",
  "broaden_search",
]);

function formatDurationMs(ms: number | undefined): string | null {
  if (ms === undefined || Number.isNaN(ms)) return null;
  if (ms < 1000) return `${Math.round(ms)}ms`;
  return `${(ms / 1000).toFixed(2)}s`;
}

export function AgentWorkflowPage({
  topology,
  topologyError,
  runStatus,
  runState,
}: AgentWorkflowPageProps) {
  const [selectedNodeId, setSelectedNodeId] = useState<string | null>(null);
  const [showRawJson, setShowRawJson] = useState(false);

  const executedSet = useMemo(
    () => new Set(runStatus?.executed_nodes ?? []),
    [runStatus?.executed_nodes]
  );

  const timingByNode = useMemo(() => {
    const map = new Map<string, number>();
    for (const item of runStatus?.node_timings ?? []) {
      map.set(item.node, (map.get(item.node) ?? 0) + item.duration_ms);
    }
    return map;
  }, [runStatus?.node_timings]);

  const { flowNodes, flowEdges } = useMemo(() => {
    if (!topology) {
      return { flowNodes: [] as Node[], flowEdges: [] as Edge[] };
    }

    const currentStage = runStatus?.pipeline_stage ?? "";
    const isCompleted = runStatus?.execution_status === "completed";
    const isFailed = runStatus?.execution_status === "failed";
    const pausedNode =
      runStatus?.execution_status === "awaiting_clarification"
        ? "human_clarification"
        : runStatus?.execution_status === "awaiting_plan_approval"
          ? "review_search_plan"
          : null;

    const groupNodes: Node[] = GROUP_BOXES.map((box) => ({
      id: box.id,
      type: "default",
      position: { x: box.x, y: box.y },
      data: { label: box.label },
      selectable: false,
      draggable: false,
      style: {
        width: box.width,
        height: box.height,
        backgroundColor: "rgba(247, 248, 250, 0.75)",
        border: "1px dashed #CBD5E1",
        borderRadius: "8px",
        fontSize: "11px",
        fontWeight: 600,
        color: "#475569",
        textAlign: "left" as const,
        padding: "8px 12px",
        pointerEvents: "none" as const,
        zIndex: 0,
      },
    }));

    const graphNodes: Node[] = topology.nodes.map((n, index) => {
      const layout = COMPACT_NODE_POSITIONS[n.id] ?? {
        x: 40 + (index % 5) * 200,
        y: 540,
        width: 170,
      };
      const isPaused = pausedNode === n.id;
      const isFailedNode = isFailed && currentStage === n.id;
      const isActive =
        !isPaused &&
        !isFailedNode &&
        runStatus?.execution_status === "running" &&
        currentStage === n.id;
      const isExecuted =
        !isFailedNode &&
        (executedSet.has(n.id) ||
          (n.id === "__start__" && Boolean(runStatus)) ||
          (n.id === "__end__" && isCompleted));
      const isSkipped =
        Boolean(runStatus) &&
        !isExecuted &&
        !isActive &&
        !isPaused &&
        !isFailedNode &&
        (isCompleted || (OPTIONAL_BRANCH_NODES.has(n.id) && executedSet.has("generate_search_plan")));

      const durText = formatDurationMs(timingByNode.get(n.id));
      const isSelected = selectedNodeId === n.id;

      let borderColor = "#CBD5E1";
      let borderStyle = "solid";
      let backgroundColor = "#FFFFFF";
      let textColor = "#172033";

      if (isFailedNode) {
        borderColor = "#B91C1C";
        backgroundColor = "#FEF2F2";
        textColor = "#991B1B";
      } else if (isPaused) {
        borderColor = "#D97706";
        backgroundColor = "#FFFBEB";
        textColor = "#92400E";
      } else if (isActive) {
        borderColor = "#3157A4";
        backgroundColor = "#EFF4FF";
        textColor = "#1E3A8A";
      } else if (isExecuted) {
        borderColor = "#15803D";
        backgroundColor = "#ECFDF5";
        textColor = "#14532D";
      } else if (isSkipped) {
        borderColor = "#E2E8F0";
        borderStyle = "dashed";
        backgroundColor = "#F8FAFC";
        textColor = "#94A3B8";
      }

      const displayLabel = durText ? `${n.label} (${durText})` : n.label;

      return {
        id: n.id,
        position: { x: layout.x, y: layout.y },
        data: { label: displayLabel },
        draggable: false,
        style: {
          border: `${isSelected ? 2.5 : 1.5}px ${borderStyle} ${
            isSelected ? "#3157A4" : borderColor
          }`,
          backgroundColor,
          color: textColor,
          borderRadius: "6px",
          fontSize: "12px",
          fontWeight: isActive || isPaused || isSelected ? 600 : 500,
          padding: "7px 10px",
          width: layout.width ?? 170,
          textAlign: "center" as const,
          cursor: "pointer",
          zIndex: 2,
          boxShadow: isSelected ? "0 0 0 2px rgba(49,87,164,0.18)" : undefined,
        },
      };
    });

    const edges: Edge[] = topology.edges.map((e, idx) => {
      const bothExecuted =
        (executedSet.has(e.source) || e.source === "__start__") &&
        (executedSet.has(e.target) || (e.target === "__end__" && isCompleted));

      return {
        id: `e-${idx}-${e.source}-${e.target}`,
        source: e.source,
        target: e.target,
        label: e.label ?? undefined,
        type: "smoothstep",
        animated: false,
        markerEnd: {
          type: MarkerType.ArrowClosed,
          color: bothExecuted ? "#3157A4" : "#94A3B8",
        },
        style: {
          stroke: bothExecuted ? "#3157A4" : "#CBD5E1",
          strokeWidth: bothExecuted ? 2.4 : 1.2,
          strokeDasharray: e.conditional ? "4 3" : undefined,
        },
        labelStyle: {
          fontSize: 10,
          fill: bothExecuted ? "#1E3A8A" : "#475569",
          fontWeight: bothExecuted ? 600 : 500,
        },
        labelBgStyle: {
          fill: "#FFFFFF",
          fillOpacity: 0.96,
        },
      };
    });

    return { flowNodes: [...groupNodes, ...graphNodes], flowEdges: edges };
  }, [topology, executedSet, runStatus, timingByNode, selectedNodeId]);

  const selectedNodeMeta = useMemo(
    () => topology?.nodes.find((n) => n.id === selectedNodeId) ?? null,
    [topology, selectedNodeId]
  );

  const selectedNodeEvents = useMemo(() => {
    if (!selectedNodeId || !runState) return [];
    return runState.tool_execution_metadata.filter(
      (entry) => String(entry.node ?? "") === selectedNodeId
    );
  }, [selectedNodeId, runState]);

  const selectedNodeStatus = useMemo(() => {
    if (!selectedNodeId || !runStatus) return "Not executed";
    if (runStatus.execution_status === "failed" && runStatus.pipeline_stage === selectedNodeId) {
      return "Failed";
    }
    if (
      (runStatus.execution_status === "awaiting_clarification" &&
        selectedNodeId === "human_clarification") ||
      (runStatus.execution_status === "awaiting_plan_approval" &&
        selectedNodeId === "review_search_plan")
    ) {
      return "Interrupted (awaiting user input)";
    }
    if (runStatus.execution_status === "running" && runStatus.pipeline_stage === selectedNodeId) {
      return "Active";
    }
    if (
      executedSet.has(selectedNodeId) ||
      selectedNodeId === "__start__" ||
      (selectedNodeId === "__end__" && runStatus.execution_status === "completed")
    ) {
      return "Executed";
    }
    if (runStatus.execution_status === "completed") {
      return "Skipped";
    }
    return "Pending";
  }, [selectedNodeId, runStatus, executedSet]);

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-[24px] font-semibold tracking-tight text-[#172033]">
            Agent Workflow
          </h1>
          <p className="mt-1 text-sm text-[#64748B]">
            Compiled LangGraph StateGraph grouped by pipeline stage. Click any node to inspect sanitized execution details.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-3 text-xs">
          <span className="inline-flex items-center gap-1.5 text-[#475569]">
            <span className="h-2.5 w-2.5 rounded-sm border border-[#15803D] bg-[#ECFDF5]" />
            Executed
          </span>
          <span className="inline-flex items-center gap-1.5 text-[#475569]">
            <span className="h-2.5 w-2.5 rounded-sm border border-[#3157A4] bg-[#EFF4FF]" />
            Active
          </span>
          <span className="inline-flex items-center gap-1.5 text-[#475569]">
            <span className="h-2.5 w-2.5 rounded-sm border border-[#D97706] bg-[#FFFBEB]" />
            Interrupted
          </span>
          <span className="inline-flex items-center gap-1.5 text-[#475569]">
            <span className="h-2.5 w-2.5 rounded-sm border border-[#B91C1C] bg-[#FEF2F2]" />
            Failed
          </span>
          <span className="inline-flex items-center gap-1.5 text-[#475569]">
            <span className="h-2.5 w-2.5 rounded-sm border border-dashed border-[#CBD5E1] bg-[#F8FAFC]" />
            Skipped
          </span>
          <span className="inline-flex items-center gap-1.5 text-[#475569]">
            <span className="h-2.5 w-2.5 rounded-sm border border-[#CBD5E1] bg-white" />
            Pending
          </span>
          {runStatus ? (
            <Badge variant={statusBadgeVariant(runStatus.execution_status)}>
              {statusLabel(runStatus.execution_status)}
            </Badge>
          ) : null}
        </div>
      </div>

      {topologyError ? (
        <div className="rounded-md border border-[#FECACA] bg-[#FEF2F2] px-4 py-3 text-sm text-[#B91C1C]">
          Failed to load compiled graph topology: {topologyError}
        </div>
      ) : (
        <div className="h-[520px] w-full overflow-hidden rounded-lg border border-[#E2E8F0] bg-white">
          <ReactFlow
            nodes={flowNodes}
            edges={flowEdges}
            fitView
            fitViewOptions={{ padding: 0.12 }}
            minZoom={0.45}
            maxZoom={1.6}
            nodesConnectable={false}
            onNodeClick={(_evt, node) => {
              if (!node.id.startsWith("group_")) {
                setSelectedNodeId(node.id);
              }
            }}
            proOptions={{ hideAttribution: true }}
          >
            <Background color="#E2E8F0" gap={20} size={1} />
            <Controls showInteractive={false} />
            <MiniMap
              pannable
              zoomable
              position="bottom-right"
              style={{ width: 155, height: 96 }}
              nodeColor={(node) => {
                if (node.id.startsWith("group_")) return "transparent";
                const bg = node.style?.backgroundColor;
                return typeof bg === "string" ? bg : "#F8FAFC";
              }}
            />
          </ReactFlow>
        </div>
      )}

      {/* Selected Node Inspector (Structured Key-Value) */}
      {selectedNodeMeta ? (
        <section className="rounded-lg border border-[#CBD5E1] bg-white p-5 space-y-3">
          <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[#E2E8F0] pb-3">
            <div className="flex items-center gap-2">
              <Info className="h-4 w-4 text-[#3157A4]" />
              <h2 className="text-sm font-semibold text-[#172033]">
                Node Inspector: {selectedNodeMeta.label}
              </h2>
              <code className="rounded bg-[#F7F8FA] px-1.5 py-0.5 font-mono text-[11px] text-[#64748B]">
                {selectedNodeMeta.id}
              </code>
            </div>
            <div className="flex items-center gap-2 text-xs">
              <Badge variant="neutral">{selectedNodeStatus}</Badge>
              {timingByNode.has(selectedNodeMeta.id) ? (
                <span className="font-mono text-[#64748B] tabular-nums">
                  Duration: {formatDurationMs(timingByNode.get(selectedNodeMeta.id))}
                </span>
              ) : null}
            </div>
          </div>

          {selectedNodeEvents.length > 0 ? (
            <div className="space-y-2">
              {selectedNodeEvents.map((ev, i) => (
                <dl
                  key={i}
                  className="grid gap-2 rounded-md border border-[#E2E8F0] bg-[#F7F8FA] p-3 text-xs sm:grid-cols-3"
                >
                  {Object.entries(ev)
                    .filter(([k]) => k !== "node")
                    .map(([k, v]) => (
                      <div key={k} className="min-w-0">
                        <dt className="text-[#64748B]">{k.replace(/_/g, " ")}</dt>
                        <dd className="mt-0.5 truncate font-medium text-[#172033]">
                          {typeof v === "object" ? JSON.stringify(v) : String(v)}
                        </dd>
                      </div>
                    ))}
                </dl>
              ))}
            </div>
          ) : (
            <p className="text-xs text-[#64748B]">
              {runState
                ? "No additional node-level audit metadata emitted for this node in the selected run."
                : "Start or open a research run to inspect node-level execution details."}
            </p>
          )}
        </section>
      ) : null}

      {/* Structured Execution Inspector */}
      <section className="rounded-lg border border-[#E2E8F0] bg-white">
        <div className="flex items-center justify-between border-b border-[#E2E8F0] px-5 py-3.5">
          <span className="flex items-center gap-2 text-sm font-semibold text-[#172033]">
            <Layers className="h-4 w-4 text-[#64748B]" />
            Sanitized Execution Summary
          </span>
          {runState ? (
            <button
              type="button"
              onClick={() => setShowRawJson((v) => !v)}
              className="inline-flex items-center gap-1.5 text-xs font-medium text-[#3157A4] hover:underline cursor-pointer"
            >
              <Code2 className="h-3.5 w-3.5" />
              {showRawJson ? "Hide raw JSON" : "Show raw JSON"}
              {showRawJson ? (
                <ChevronDown className="h-3.5 w-3.5" />
              ) : (
                <ChevronRight className="h-3.5 w-3.5" />
              )}
            </button>
          ) : null}
        </div>

        {!runState ? (
          <div className="px-5 py-4 text-sm text-[#64748B]">
            No run selected yet. Start a research run to inspect state transitions, search plan, tool calls, and retry history.
          </div>
        ) : (
          <div className="space-y-5 p-5 text-xs">
            <div className="grid gap-4 md:grid-cols-3">
              {/* Parsed Request */}
              <dl className="space-y-2 rounded-md border border-[#E2E8F0] bg-[#F7F8FA] p-3.5">
                <h3 className="font-semibold text-[#172033]">Hiring Request</h3>
                <div>
                  <dt className="text-[#64748B]">Original prompt</dt>
                  <dd className="font-medium text-[#172033]">
                    {runState.original_request}
                  </dd>
                </div>
                <div className="grid grid-cols-2 gap-2 pt-1">
                  <div>
                    <dt className="text-[#64748B]">Role</dt>
                    <dd className="font-medium text-[#172033]">
                      {runState.parsed_role ?? "—"}
                    </dd>
                  </div>
                  <div>
                    <dt className="text-[#64748B]">Location</dt>
                    <dd className="font-medium text-[#172033]">
                      {runState.parsed_location ?? "—"}
                      {runState.country ? ` (${runState.country.toUpperCase()})` : ""}
                    </dd>
                  </div>
                  <div>
                    <dt className="text-[#64748B]">Seniority</dt>
                    <dd className="font-medium text-[#172033]">
                      {runState.seniority ?? "Open"}
                    </dd>
                  </div>
                  <div>
                    <dt className="text-[#64748B]">Currency</dt>
                    <dd className="font-medium text-[#172033]">
                      {runState.currency ?? "—"}
                    </dd>
                  </div>
                </div>
              </dl>

              {/* Search Plan Summary */}
              <dl className="space-y-2 rounded-md border border-[#E2E8F0] bg-[#F7F8FA] p-3.5">
                <h3 className="font-semibold text-[#172033]">Search Plan</h3>
                {runState.search_plan ? (
                  <>
                    <div>
                      <dt className="text-[#64748B]">Canonical role</dt>
                      <dd className="font-medium text-[#172033]">
                        {runState.search_plan.canonical_role}
                      </dd>
                    </div>
                    <div>
                      <dt className="text-[#64748B]">Title variants</dt>
                      <dd className="text-[#172033]">
                        {runState.search_plan.relevant_title_variants.join(", ")}
                      </dd>
                    </div>
                    <div className="grid grid-cols-2 gap-2 pt-1 tabular-nums">
                      <div>
                        <dt className="text-[#64748B]">Target / Min</dt>
                        <dd className="font-medium text-[#172033]">
                          {runState.search_plan.target_posting_count} /{" "}
                          {runState.search_plan.minimum_relevant_posting_threshold}
                        </dd>
                      </div>
                      <div>
                        <dt className="text-[#64748B]">Date window</dt>
                        <dd className="font-medium text-[#172033]">
                          {runState.search_plan.date_range_days} days
                        </dd>
                      </div>
                    </div>
                  </>
                ) : (
                  <p className="text-[#64748B]">Search plan pending.</p>
                )}
              </dl>

              {/* Retrieval & Retry Counters */}
              <dl className="space-y-2 rounded-md border border-[#E2E8F0] bg-[#F7F8FA] p-3.5 tabular-nums">
                <h3 className="font-semibold text-[#172033]">
                  Retrieval &amp; Retries
                </h3>
                <div className="grid grid-cols-2 gap-2">
                  <div>
                    <dt className="text-[#64748B]">Fetched / Unique</dt>
                    <dd className="font-medium text-[#172033]">
                      {runState.raw_posting_count} / {runState.unique_posting_count}
                    </dd>
                  </div>
                  <div>
                    <dt className="text-[#64748B]">Relevant / Rejected</dt>
                    <dd className="font-medium text-[#172033]">
                      {runState.relevant_posting_count} / {runState.rejected_posting_count}
                    </dd>
                  </div>
                  <div>
                    <dt className="text-[#64748B]">Duplicates removed</dt>
                    <dd className="font-medium text-[#172033]">
                      {runState.duplicate_count}
                    </dd>
                  </div>
                  <div>
                    <dt className="text-[#64748B]">Clarification / Search retries</dt>
                    <dd className="font-medium text-[#172033]">
                      {runState.clarification_attempts} / {runState.search_retry_count}
                    </dd>
                  </div>
                </div>
                <div>
                  <dt className="text-[#64748B]">Termination reason</dt>
                  <dd className="font-medium text-[#172033]">
                    {runState.search_termination_reason ?? "—"}
                  </dd>
                </div>
              </dl>
            </div>

            {showRawJson ? (
              <div className="space-y-3 border-t border-[#E2E8F0] pt-4">
                {runState.search_plan ? (
                  <div className="rounded-md border border-[#E2E8F0] p-3.5">
                    <h3 className="mb-1.5 font-semibold text-[#172033]">
                      Raw Search Plan JSON
                    </h3>
                    <pre className="overflow-x-auto font-mono text-[11px] text-[#475569]">
                      {JSON.stringify(runState.search_plan, null, 2)}
                    </pre>
                  </div>
                ) : null}
                {runState.tool_execution_metadata.length > 0 ? (
                  <div className="rounded-md border border-[#E2E8F0] p-3.5">
                    <h3 className="mb-1.5 font-semibold text-[#172033]">
                      Raw Tool &amp; Pipeline Metadata JSON
                    </h3>
                    <pre className="max-h-60 overflow-auto font-mono text-[11px] text-[#475569]">
                      {JSON.stringify(runState.tool_execution_metadata, null, 2)}
                    </pre>
                  </div>
                ) : null}
              </div>
            ) : null}
          </div>
        )}
      </section>
    </div>
  );
}
