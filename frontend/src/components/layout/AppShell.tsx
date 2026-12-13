import { useState, type ReactNode } from "react";
import {
  BarChart3,
  BriefcaseBusiness,
  ChevronRight,
  GitBranch,
  History,
  Menu,
  PlusCircle,
  Settings,
  X,
} from "lucide-react";

import { Badge } from "@/components/ui/badge";
import { statusBadgeVariant, statusLabel } from "@/lib/format";
import { cn } from "@/lib/utils";
import type { HealthResponse, RunStatusResponse } from "@/types/scout";

export type NavSection =
  | "new-research"
  | "market-brief"
  | "job-evidence"
  | "agent-workflow"
  | "history"
  | "settings";

interface NavItem {
  id: NavSection;
  label: string;
  icon: typeof PlusCircle;
}

const NAV_ITEMS: NavItem[] = [
  { id: "new-research", label: "New Research", icon: PlusCircle },
  { id: "market-brief", label: "Market Brief", icon: BarChart3 },
  { id: "job-evidence", label: "Job Evidence", icon: BriefcaseBusiness },
  { id: "agent-workflow", label: "Agent Workflow", icon: GitBranch },
  { id: "history", label: "Research History", icon: History },
  { id: "settings", label: "Settings", icon: Settings },
];

const SECTION_TITLES: Record<NavSection, string> = {
  "new-research": "New Market Research",
  "market-brief": "Market Brief",
  "job-evidence": "Job Evidence",
  "agent-workflow": "Agent Workflow",
  history: "Research History",
  settings: "Settings",
};

interface AppShellProps {
  activeSection: NavSection;
  onNavigate: (section: NavSection) => void;
  activeRun: RunStatusResponse | null;
  health: HealthResponse | null;
  healthError: string | null;
  children: ReactNode;
}

function GeometricWordmark() {
  return (
    <div className="flex items-center gap-2.5">
      <svg
        width="22"
        height="22"
        viewBox="0 0 24 24"
        fill="none"
        aria-hidden="true"
        className="shrink-0"
      >
        <rect x="2" y="2" width="9" height="9" rx="2" fill="#3157A4" />
        <rect x="13" y="2" width="9" height="9" rx="2" fill="#CBD5E1" />
        <rect x="2" y="13" width="9" height="9" rx="2" fill="#CBD5E1" />
        <rect x="13" y="13" width="9" height="9" rx="2" fill="#3157A4" fillOpacity="0.65" />
      </svg>
      <span className="text-[15px] font-semibold tracking-tight text-[#172033]">
        Talent Scout
      </span>
    </div>
  );
}

export function AppShell({
  activeSection,
  onNavigate,
  activeRun,
  health,
  healthError,
  children,
}: AppShellProps) {
  const [mobileNavOpen, setMobileNavOpen] = useState(false);

  const handleSelect = (section: NavSection) => {
    onNavigate(section);
    setMobileNavOpen(false);
  };

  const sidebarContent = (
    <div className="flex h-full flex-col justify-between bg-white">
      <div>
        <div className="flex h-14 items-center justify-between border-b border-[#E2E8F0] px-4">
          <GeometricWordmark />
          <button
            type="button"
            onClick={() => setMobileNavOpen(false)}
            aria-label="Close navigation"
            className="rounded-md p-1 text-[#64748B] hover:bg-[#F7F8FA] lg:hidden cursor-pointer"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <nav className="space-y-0.5 p-3" aria-label="Primary navigation">
          {NAV_ITEMS.map((item) => {
            const Icon = item.icon;
            const isActive = activeSection === item.id;
            const isDisabledHint =
              (item.id === "market-brief" && !activeRun?.has_market_brief) ||
              (item.id === "job-evidence" && !activeRun);

            return (
              <button
                key={item.id}
                type="button"
                onClick={() => handleSelect(item.id)}
                className={cn(
                  "flex w-full items-center justify-between rounded-md px-3 py-2 text-left text-sm font-medium transition-colors cursor-pointer",
                  isActive
                    ? "bg-[#EFF4FF] text-[#3157A4]"
                    : "text-[#475569] hover:bg-[#F7F8FA] hover:text-[#172033]"
                )}
              >
                <span className="flex items-center gap-2.5">
                  <Icon
                    className={cn(
                      "h-4 w-4 shrink-0",
                      isActive ? "text-[#3157A4]" : "text-[#64748B]"
                    )}
                  />
                  <span>{item.label}</span>
                </span>
                {isDisabledHint ? (
                  <span className="text-[11px] font-normal text-[#94A3B8]">
                    —
                  </span>
                ) : null}
              </button>
            );
          })}
        </nav>
      </div>

      <div className="border-t border-[#E2E8F0] p-4 text-xs">
        <div className="flex items-center justify-between">
          <span className="font-medium text-[#64748B]">API Service</span>
          {health ? (
            <span
              className="inline-flex items-center gap-1.5 text-[#15803D] font-medium"
              title={`Keys configured: Gemini=${health.llm_configured}, Adzuna=${health.adzuna_configured}. Observed connectivity: LLM=${health.llm_connectivity ?? "unknown"}, Adzuna=${health.adzuna_connectivity ?? "unknown"}.`}
            >
              <span className="h-1.5 w-1.5 rounded-full bg-[#15803D]" />
              {health.llm_configured && health.adzuna_configured
                ? "Connected"
                : "Missing keys"}
            </span>
          ) : (
            <span
              className="inline-flex items-center gap-1.5 text-[#B91C1C] font-medium"
              title={healthError ?? "Backend unreachable"}
            >
              <span className="h-1.5 w-1.5 rounded-full bg-[#B91C1C]" />
              Offline
            </span>
          )}
        </div>
        {health ? (
          <div className="mt-1.5 space-y-0.5 text-[11px] text-[#64748B]">
            <p className="truncate font-mono">{health.llm_model}</p>
            <p>
              Providers: LLM {health.llm_connectivity ?? "unknown"} · Adzuna{" "}
              {health.adzuna_connectivity ?? "unknown"}
            </p>
          </div>
        ) : null}
      </div>
    </div>
  );

  return (
    <div className="flex min-h-screen bg-[#F7F8FA] text-[#172033]">
      {/* Desktop sidebar */}
      <aside className="hidden w-[232px] shrink-0 border-r border-[#E2E8F0] bg-white lg:block">
        <div className="sticky top-0 h-screen">{sidebarContent}</div>
      </aside>

      {/* Mobile sidebar overlay */}
      {mobileNavOpen ? (
        <div
          className="fixed inset-0 z-40 flex bg-[#172033]/30 lg:hidden"
          onClick={() => setMobileNavOpen(false)}
        >
          <aside
            className="h-full w-64 border-r border-[#E2E8F0] bg-white"
            onClick={(e) => e.stopPropagation()}
          >
            {sidebarContent}
          </aside>
        </div>
      ) : null}

      {/* Main workspace column */}
      <div className="flex min-w-0 flex-1 flex-col">
        <header className="sticky top-0 z-20 flex h-14 items-center justify-between gap-4 border-b border-[#E2E8F0] bg-white px-4 sm:px-6">
          <div className="flex min-w-0 items-center gap-2 text-sm">
            <button
              type="button"
              onClick={() => setMobileNavOpen(true)}
              aria-label="Open navigation menu"
              className="rounded-md p-1.5 text-[#64748B] hover:bg-[#F7F8FA] hover:text-[#172033] lg:hidden cursor-pointer"
            >
              <Menu className="h-4 w-4" />
            </button>
            <span className="hidden text-[#64748B] sm:inline">Talent Scout</span>
            <ChevronRight className="hidden h-3.5 w-3.5 text-[#94A3B8] sm:inline" />
            <span className="truncate font-medium text-[#172033]">
              {SECTION_TITLES[activeSection]}
            </span>
          </div>

          {activeRun ? (
            <button
              type="button"
              onClick={() =>
                onNavigate(
                  activeRun.has_market_brief && activeRun.execution_status === "completed"
                    ? "market-brief"
                    : "new-research"
                )
              }
              className="flex items-center gap-2 rounded-md border border-[#E2E8F0] bg-[#F7F8FA] px-2.5 py-1 text-xs hover:bg-[#F1F5F9] cursor-pointer"
            >
              <span className="hidden font-mono text-[#64748B] sm:inline">
                {activeRun.thread_id.slice(0, 14)}
              </span>
              <Badge variant={statusBadgeVariant(activeRun.execution_status)}>
                {statusLabel(activeRun.execution_status)}
              </Badge>
            </button>
          ) : null}
        </header>

        <main className="mx-auto w-full max-w-[1280px] flex-1 px-4 py-6 sm:px-8 sm:py-8">
          {children}
        </main>
      </div>
    </div>
  );
}
