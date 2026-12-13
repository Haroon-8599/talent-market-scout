import type {
  ComputedMetricsResponse,
  EvidenceRegistryResponse,
  GraphTopologyResponse,
  HealthResponse,
  MarketBriefResponse,
  ResumeRunRequest,
  RunStatusResponse,
  SanitizedRunStateResponse,
  StartRunRequest,
} from "@/types/scout";

export const API_BASE_URL =
  import.meta.env.VITE_API_BASE_URL?.replace(/\/+$/, "") ||
  "http://localhost:8000";

export class ApiError extends Error {
  status: number;

  constructor(message: string, status: number) {
    super(message);
    this.name = "ApiError";
    this.status = status;
  }
}

const DEFAULT_TIMEOUT_MS = 12000;

async function requestJson<T>(
  path: string,
  init?: RequestInit & { timeoutMs?: number }
): Promise<T> {
  const timeoutMs = init?.timeoutMs ?? DEFAULT_TIMEOUT_MS;
  const controller = new AbortController();
  const externalSignal = init?.signal;

  const onExternalAbort = () => controller.abort();
  if (externalSignal) {
    if (externalSignal.aborted) {
      controller.abort();
    } else {
      externalSignal.addEventListener("abort", onExternalAbort, { once: true });
    }
  }
  const timer = window.setTimeout(() => controller.abort(), timeoutMs);

  let response: Response;
  try {
    response = await fetch(`${API_BASE_URL}${path}`, {
      ...init,
      signal: controller.signal,
      headers: {
        Accept: "application/json",
        ...(init?.body ? { "Content-Type": "application/json" } : {}),
        ...(init?.headers ?? {}),
      },
    });
  } catch (err) {
    if (err instanceof DOMException && err.name === "AbortError") {
      if (externalSignal?.aborted) throw err;
      throw new ApiError("Backend request timed out. Check if the server is responsive.", 408);
    }
    throw new ApiError(
      "Unable to reach the backend API. Ensure the FastAPI server is running.",
      0
    );
  } finally {
    window.clearTimeout(timer);
    if (externalSignal) {
      externalSignal.removeEventListener("abort", onExternalAbort);
    }
  }

  if (!response.ok) {
    let detail = `Request failed with HTTP ${response.status}`;
    try {
      const payload = (await response.json()) as { detail?: string };
      if (payload.detail) {
        detail = payload.detail;
      }
    } catch {
      // keep default HTTP status message
    }
    throw new ApiError(detail, response.status);
  }

  return (await response.json()) as T;
}

export function fetchHealth(signal?: AbortSignal): Promise<HealthResponse> {
  return requestJson<HealthResponse>("/api/health", { method: "GET", signal });
}

export function fetchGraphTopology(
  signal?: AbortSignal
): Promise<GraphTopologyResponse> {
  return requestJson<GraphTopologyResponse>("/api/runs/graph/topology", {
    method: "GET",
    signal,
  });
}

export function listRuns(signal?: AbortSignal): Promise<RunStatusResponse[]> {
  return requestJson<RunStatusResponse[]>("/api/runs", {
    method: "GET",
    signal,
  });
}

export function startRun(payload: StartRunRequest): Promise<RunStatusResponse> {
  return requestJson<RunStatusResponse>("/api/runs", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function fetchRunStatus(
  threadId: string,
  signal?: AbortSignal
): Promise<RunStatusResponse> {
  return requestJson<RunStatusResponse>(
    `/api/runs/${encodeURIComponent(threadId)}`,
    { method: "GET", signal }
  );
}

export function resumeRun(
  threadId: string,
  payload: ResumeRunRequest
): Promise<RunStatusResponse> {
  return requestJson<RunStatusResponse>(
    `/api/runs/${encodeURIComponent(threadId)}/resume`,
    {
      method: "POST",
      body: JSON.stringify(payload),
    }
  );
}

export function cancelRun(threadId: string): Promise<RunStatusResponse> {
  return requestJson<RunStatusResponse>(
    `/api/runs/${encodeURIComponent(threadId)}/cancel`,
    { method: "POST" }
  );
}

export function fetchRunState(
  threadId: string,
  signal?: AbortSignal
): Promise<SanitizedRunStateResponse> {
  return requestJson<SanitizedRunStateResponse>(
    `/api/runs/${encodeURIComponent(threadId)}/state`,
    { method: "GET", signal }
  );
}

export function fetchRunMetrics(
  threadId: string,
  signal?: AbortSignal
): Promise<ComputedMetricsResponse> {
  return requestJson<ComputedMetricsResponse>(
    `/api/runs/${encodeURIComponent(threadId)}/metrics`,
    { method: "GET", signal }
  );
}

export function fetchRunBrief(
  threadId: string,
  signal?: AbortSignal
): Promise<MarketBriefResponse> {
  return requestJson<MarketBriefResponse>(
    `/api/runs/${encodeURIComponent(threadId)}/brief`,
    { method: "GET", signal }
  );
}

export function fetchRunEvidence(
  threadId: string,
  signal?: AbortSignal
): Promise<EvidenceRegistryResponse> {
  return requestJson<EvidenceRegistryResponse>(
    `/api/runs/${encodeURIComponent(threadId)}/evidence`,
    { method: "GET", signal }
  );
}

export async function downloadBriefExport(
  threadId: string,
  format: "json" | "markdown"
): Promise<void> {
  const url = `${API_BASE_URL}/api/runs/${encodeURIComponent(threadId)}/export?format=${format}`;
  const response = await fetch(url, {
    method: "GET",
    signal: AbortSignal.timeout(DEFAULT_TIMEOUT_MS),
  });
  if (!response.ok) {
    throw new ApiError(`Export failed with HTTP ${response.status}`, response.status);
  }
  const disposition = response.headers.get("content-disposition") ?? "";
  const matched = disposition.match(/filename="?([^"]+)"?/i);
  const resolvedFilename =
    matched?.[1]?.trim() ||
    `talent-market-scout-${threadId}.${format === "json" ? "json" : "md"}`;

  const blob = await response.blob();
  const objectUrl = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = objectUrl;
  link.download = resolvedFilename;
  document.body.appendChild(link);
  link.click();
  link.remove();
  URL.revokeObjectURL(objectUrl);
}
