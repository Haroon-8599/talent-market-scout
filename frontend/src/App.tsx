import { useCallback, useEffect, useRef, useState } from "react";

import { MarketBriefPage } from "@/components/brief/MarketBriefPage";
import { JobEvidencePage } from "@/components/evidence/JobEvidencePage";
import { HistoryPage } from "@/components/history/HistoryPage";
import { AppShell, type NavSection } from "@/components/layout/AppShell";
import { NewResearchPage } from "@/components/research/NewResearchPage";
import {
  DEFAULT_RESEARCH_SETTINGS,
  SettingsPage,
} from "@/components/settings/SettingsPage";
import { AgentWorkflowPage } from "@/components/workflow/AgentWorkflowPage";
import {
  cancelRun,
  fetchGraphTopology,
  fetchHealth,
  fetchRunBrief,
  fetchRunEvidence,
  fetchRunMetrics,
  fetchRunState,
  fetchRunStatus,
  listRuns,
  resumeRun,
  startRun,
} from "@/services/api";
import type {
  ComputedMarketMetrics,
  EvidenceRecord,
  GraphTopologyResponse,
  HealthResponse,
  MarketBrief,
  ResearchSettings,
  RunStatusResponse,
  SanitizedRunStateResponse,
  SearchPlan,
  StartRunRequest,
} from "@/types/scout";

const SETTINGS_STORAGE_KEY = "talent-scout-settings-v1";
const ACTIVE_THREAD_STORAGE_KEY = "talent-scout-active-thread-v1";

function saveActiveThreadId(threadId: string | null): void {
  try {
    if (threadId) {
      sessionStorage.setItem(ACTIVE_THREAD_STORAGE_KEY, threadId);
    } else {
      sessionStorage.removeItem(ACTIVE_THREAD_STORAGE_KEY);
    }
  } catch {
    // ignore sessionStorage restrictions
  }
}

function loadActiveThreadId(): string | null {
  try {
    return sessionStorage.getItem(ACTIVE_THREAD_STORAGE_KEY);
  } catch {
    return null;
  }
}

function loadStoredSettings(): ResearchSettings {
  try {
    const raw = localStorage.getItem(SETTINGS_STORAGE_KEY);
    if (!raw) return DEFAULT_RESEARCH_SETTINGS;
    return { ...DEFAULT_RESEARCH_SETTINGS, ...(JSON.parse(raw) as Partial<ResearchSettings>) };
  } catch {
    return DEFAULT_RESEARCH_SETTINGS;
  }
}

export function App() {
  const [activeSection, setActiveSection] = useState<NavSection>("new-research");
  const [settings, setSettings] = useState<ResearchSettings>(loadStoredSettings);

  // Backend health & compiled LangGraph topology
  const [health, setHealth] = useState<HealthResponse | null>(null);
  const [healthError, setHealthError] = useState<string | null>(null);
  const [topology, setTopology] = useState<GraphTopologyResponse | null>(null);
  const [topologyError, setTopologyError] = useState<string | null>(null);

  // Active research run state (cached per thread_id to avoid duplicate fetches across tab switches)
  const [activeRun, setActiveRun] = useState<RunStatusResponse | null>(null);
  const [runState, setRunState] = useState<SanitizedRunStateResponse | null>(null);
  const [metrics, setMetrics] = useState<ComputedMarketMetrics | null>(null);
  const [brief, setBrief] = useState<MarketBrief | null>(null);
  const [evidenceRecords, setEvidenceRecords] = useState<EvidenceRecord[]>([]);

  const [submitting, setSubmitting] = useState(false);
  const [runError, setRunError] = useState<string | null>(null);
  const [resultsLoading, setResultsLoading] = useState(false);
  const [resultsError, setResultsError] = useState<string | null>(null);
  const [selectedPostingId, setSelectedPostingId] = useState<string | null>(null);

  // Session history
  const [historyRuns, setHistoryRuns] = useState<RunStatusResponse[]>([]);
  const [historyLoading, setHistoryLoading] = useState(false);
  const [historyError, setHistoryError] = useState<string | null>(null);
  const [resetVersion, setResetVersion] = useState(0);

  const loadedArtifactsThreadRef = useRef<string | null>(null);
  const selectedThreadRef = useRef<string | null>(null);
  const submitLockRef = useRef(false);
  const restoredSessionRef = useRef(false);

  // Initial + periodic backend health monitoring with automatic recovery
  useEffect(() => {
    let mounted = true;
    const checkHealthAndTopology = async () => {
      try {
        const res = await fetchHealth();
        if (!mounted) return;
        setHealth(res);
        setHealthError(null);
      } catch (err) {
        if (!mounted) return;
        setHealth(null);
        setHealthError(err instanceof Error ? err.message : "Backend offline");
      }
    };

    void checkHealthAndTopology();
    const interval = window.setInterval(() => {
      void checkHealthAndTopology();
    }, 15000);

    return () => {
      mounted = false;
      window.clearInterval(interval);
    };
  }, []);

  useEffect(() => {
    if (topology || !health) return;
    const controller = new AbortController();
    fetchGraphTopology(controller.signal)
      .then((res) => {
        setTopology(res);
        setTopologyError(null);
      })
      .catch((err) => {
        if (err instanceof DOMException && err.name === "AbortError") return;
        setTopologyError(err instanceof Error ? err.message : "Failed to load graph");
      });
    return () => controller.abort();
  }, [health, topology]);

  const refreshHistory = useCallback(async () => {
    setHistoryLoading(true);
    setHistoryError(null);
    try {
      const items = await listRuns();
      setHistoryRuns(items);
    } catch (err) {
      setHistoryError(err instanceof Error ? err.message : "Failed to load runs");
    } finally {
      setHistoryLoading(false);
    }
  }, []);

  useEffect(() => {
    if (activeSection === "history") {
      void refreshHistory();
    }
  }, [activeSection, refreshHistory]);

  const loadCompletedArtifacts = useCallback(async (threadId: string) => {
    if (loadedArtifactsThreadRef.current === threadId) return;
    setResultsLoading(true);
    setResultsError(null);
    try {
      const [metricsRes, briefRes, evidenceRes] = await Promise.all([
        fetchRunMetrics(threadId),
        fetchRunBrief(threadId),
        fetchRunEvidence(threadId),
      ]);
      // Drop stale responses if user switched runs or reset workspace while awaiting.
      if (selectedThreadRef.current !== threadId) return;
      setMetrics(metricsRes.computed_market_metrics);
      setBrief(briefRes.market_brief);
      setEvidenceRecords(evidenceRes.records);
      loadedArtifactsThreadRef.current = threadId;
    } catch (err) {
      if (selectedThreadRef.current !== threadId) return;
      setResultsError(
        err instanceof Error ? err.message : "Failed to load brief and metrics."
      );
    } finally {
      if (selectedThreadRef.current === threadId) {
        setResultsLoading(false);
      }
    }
  }, []);

  // Restore paused or active session thread on browser refresh when backend is online
  useEffect(() => {
    if (!health || restoredSessionRef.current) return;
    restoredSessionRef.current = true;
    const savedThread = loadActiveThreadId();
    if (!savedThread) return;

    selectedThreadRef.current = savedThread;
    Promise.all([fetchRunStatus(savedThread), fetchRunState(savedThread)])
      .then(([statusRes, stateRes]) => {
        if (selectedThreadRef.current !== savedThread) return;
        setActiveRun(statusRes);
        setRunState(stateRes);
        if (statusRes.execution_status === "completed" && statusRes.has_market_brief) {
          void loadCompletedArtifacts(savedThread);
        }
      })
      .catch(() => {
        if (selectedThreadRef.current === savedThread) {
          selectedThreadRef.current = null;
          saveActiveThreadId(null);
        }
      });
  }, [health, loadCompletedArtifacts]);

  // Poll backend while active run is in flight (zero fake timers)
  useEffect(() => {
    if (!activeRun || activeRun.execution_status !== "running") return;

    let cancelled = false;
    const threadId = activeRun.thread_id;

    const poll = async () => {
      try {
        const [nextStatus, nextState] = await Promise.all([
          fetchRunStatus(threadId),
          fetchRunState(threadId),
        ]);
        if (cancelled || selectedThreadRef.current !== threadId) return;
        setActiveRun(nextStatus);
        setRunState(nextState);

        if (
          nextStatus.execution_status === "completed" &&
          nextStatus.has_market_brief
        ) {
          void loadCompletedArtifacts(threadId);
        }
      } catch (err) {
        if (cancelled || selectedThreadRef.current !== threadId) return;
        setRunError(err instanceof Error ? err.message : "Polling failed");
      }
    };

    const interval = window.setInterval(() => {
      void poll();
    }, 800);
    void poll();

    return () => {
      cancelled = true;
      window.clearInterval(interval);
    };
  }, [activeRun?.thread_id, activeRun?.execution_status, loadCompletedArtifacts]);

  const handleStartRun = async (payload: StartRunRequest) => {
    if (submitLockRef.current) return;
    submitLockRef.current = true;
    setSubmitting(true);
    setRunError(null);
    setResultsError(null);
    setMetrics(null);
    setBrief(null);
    setEvidenceRecords([]);
    setSelectedPostingId(null);
    loadedArtifactsThreadRef.current = null;
    selectedThreadRef.current = null;

    try {
      const created = await startRun(payload);
      selectedThreadRef.current = created.thread_id;
      saveActiveThreadId(created.thread_id);
      setActiveRun(created);
      const initialState = await fetchRunState(created.thread_id);
      if (selectedThreadRef.current !== created.thread_id) return;
      setRunState(initialState);
      if (created.execution_status === "completed" && created.has_market_brief) {
        await loadCompletedArtifacts(created.thread_id);
      }
    } catch (err) {
      setRunError(err instanceof Error ? err.message : "Failed to start research run");
    } finally {
      submitLockRef.current = false;
      setSubmitting(false);
    }
  };

  const handleResumeClarification = async (answers: Record<string, string>) => {
    if (!activeRun || submitLockRef.current) return;
    const threadId = activeRun.thread_id;
    submitLockRef.current = true;
    setSubmitting(true);
    setRunError(null);
    try {
      const resumed = await resumeRun(threadId, {
        answers,
        background: true,
      });
      if (selectedThreadRef.current !== threadId) return;
      setActiveRun(resumed);
      const nextState = await fetchRunState(threadId);
      if (selectedThreadRef.current !== threadId) return;
      setRunState(nextState);
    } catch (err) {
      setRunError(err instanceof Error ? err.message : "Failed to resume run");
    } finally {
      submitLockRef.current = false;
      setSubmitting(false);
    }
  };

  const handleApprovePlan = async (edits: Partial<SearchPlan>) => {
    if (!activeRun || submitLockRef.current) return;
    const threadId = activeRun.thread_id;
    submitLockRef.current = true;
    setSubmitting(true);
    setRunError(null);
    try {
      const resumed = await resumeRun(threadId, {
        approved: true,
        plan_edits: edits,
        background: true,
      });
      if (selectedThreadRef.current !== threadId) return;
      setActiveRun(resumed);
      const nextState = await fetchRunState(threadId);
      if (selectedThreadRef.current !== threadId) return;
      setRunState(nextState);
    } catch (err) {
      setRunError(err instanceof Error ? err.message : "Failed to approve plan");
    } finally {
      submitLockRef.current = false;
      setSubmitting(false);
    }
  };

  const handleCancelRun = async () => {
    if (!activeRun || submitLockRef.current) return;
    const threadId = activeRun.thread_id;
    submitLockRef.current = true;
    setSubmitting(true);
    setRunError(null);
    try {
      const cancelled = await cancelRun(threadId);
      if (selectedThreadRef.current !== threadId) return;
      setActiveRun(cancelled);
      const nextState = await fetchRunState(threadId);
      if (selectedThreadRef.current !== threadId) return;
      setRunState(nextState);
    } catch (err) {
      setRunError(err instanceof Error ? err.message : "Failed to cancel run");
    } finally {
      submitLockRef.current = false;
      setSubmitting(false);
    }
  };

  const handleResetWorkspace = () => {
    selectedThreadRef.current = null;
    saveActiveThreadId(null);
    setActiveRun(null);
    setRunState(null);
    setMetrics(null);
    setBrief(null);
    setEvidenceRecords([]);
    setSelectedPostingId(null);
    setRunError(null);
    setResultsError(null);
    loadedArtifactsThreadRef.current = null;
    setResetVersion((v) => v + 1);
  };

  const handleSelectHistoryRun = async (run: RunStatusResponse) => {
    const threadId = run.thread_id;
    selectedThreadRef.current = threadId;
    saveActiveThreadId(threadId);
    setRunError(null);
    setResultsError(null);
    setMetrics(null);
    setBrief(null);
    setEvidenceRecords([]);
    setSelectedPostingId(null);
    loadedArtifactsThreadRef.current = null;
    setActiveRun(run);
    try {
      const state = await fetchRunState(threadId);
      if (selectedThreadRef.current !== threadId) return;
      setRunState(state);
      if (run.execution_status === "completed" && run.has_market_brief) {
        await loadCompletedArtifacts(threadId);
        if (selectedThreadRef.current === threadId) {
          setActiveSection("market-brief");
        }
      } else {
        const ev = await fetchRunEvidence(threadId);
        if (selectedThreadRef.current !== threadId) return;
        setEvidenceRecords(ev.records);
        setActiveSection("new-research");
      }
    } catch (err) {
      if (selectedThreadRef.current === threadId) {
        setRunError(err instanceof Error ? err.message : "Failed to load selected run");
      }
    }
  };

  const handleInspectPosting = (postingId: string) => {
    setSelectedPostingId(postingId);
    setActiveSection("job-evidence");
  };

  const handleSaveSettings = (next: ResearchSettings) => {
    setSettings(next);
    try {
      localStorage.setItem(SETTINGS_STORAGE_KEY, JSON.stringify(next));
    } catch {
      // ignore storage quota errors
    }
  };

  return (
    <AppShell
      activeSection={activeSection}
      onNavigate={setActiveSection}
      activeRun={activeRun}
      health={health}
      healthError={healthError}
    >
      {activeSection === "new-research" ? (
        <NewResearchPage
          settings={settings}
          resetVersion={resetVersion}
          backendOffline={health === null}
          healthError={healthError}
          activeRun={activeRun}
          runState={runState}
          submitting={submitting}
          errorMessage={runError}
          onStartRun={handleStartRun}
          onResumeClarification={handleResumeClarification}
          onApprovePlan={handleApprovePlan}
          onCancelRun={handleCancelRun}
          onResetWorkspace={handleResetWorkspace}
          onNavigate={setActiveSection}
        />
      ) : null}

      {activeSection === "market-brief" ? (
        <MarketBriefPage
          runStatus={activeRun}
          searchPlan={runState?.search_plan ?? null}
          metrics={metrics}
          brief={brief}
          loading={resultsLoading}
          error={resultsError}
          onNavigate={setActiveSection}
          onInspectPosting={handleInspectPosting}
        />
      ) : null}

      {activeSection === "job-evidence" ? (
        <JobEvidencePage
          runStatus={activeRun}
          records={evidenceRecords}
          loading={resultsLoading}
          error={resultsError}
          selectedPostingId={selectedPostingId}
          onSelectPostingId={setSelectedPostingId}
          onNavigate={setActiveSection}
        />
      ) : null}

      {activeSection === "agent-workflow" ? (
        <AgentWorkflowPage
          topology={topology}
          topologyError={topologyError}
          runStatus={activeRun}
          runState={runState}
        />
      ) : null}

      {activeSection === "history" ? (
        <HistoryPage
          runs={historyRuns}
          activeThreadId={activeRun?.thread_id ?? null}
          loading={historyLoading}
          error={historyError}
          onRefresh={refreshHistory}
          onSelectRun={handleSelectHistoryRun}
        />
      ) : null}

      {activeSection === "settings" ? (
        <SettingsPage settings={settings} onSave={handleSaveSettings} />
      ) : null}
    </AppShell>
  );
}

export default App;
