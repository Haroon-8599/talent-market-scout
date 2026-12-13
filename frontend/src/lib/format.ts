import type { ConfidenceTag, ExecutionStatus } from "@/types/scout";

export function formatCurrencyValue(
  amount: number | null | undefined,
  currency: string | null | undefined
): string {
  if (amount === null || amount === undefined || Number.isNaN(amount)) {
    return "Unavailable";
  }
  const code = (currency || "USD").toUpperCase();
  try {
    return new Intl.NumberFormat(code === "INR" ? "en-IN" : "en-US", {
      style: "currency",
      currency: code,
      maximumFractionDigits: 0,
    }).format(amount);
  } catch {
    return `${code} ${Math.round(amount).toLocaleString()}`;
  }
}

export function formatAxisCurrency(
  value: number,
  currency: string | null | undefined
): string {
  const code = (currency || "USD").toUpperCase();
  if (code === "INR") {
    if (value >= 100000) {
      return `₹${(value / 100000).toFixed(1)}L`;
    }
    return `₹${Math.round(value / 1000)}k`;
  }
  const symbol = code === "USD" ? "$" : `${code} `;
  if (value >= 1000) {
    return `${symbol}${Math.round(value / 1000)}k`;
  }
  return `${symbol}${Math.round(value)}`;
}

export function formatSalaryRange(
  min: number | null | undefined,
  max: number | null | undefined,
  currency: string | null | undefined,
  period?: string | null
): string {
  if ((min === null || min === undefined) && (max === null || max === undefined)) {
    return "Not disclosed";
  }
  const suffix =
    period && period !== "unknown" && period !== "annual" ? ` / ${period}` : "";
  if (min !== null && min !== undefined && max !== null && max !== undefined) {
    if (Math.round(min) === Math.round(max)) {
      return `${formatCurrencyValue(min, currency)}${suffix}`;
    }
    return `${formatCurrencyValue(min, currency)} – ${formatCurrencyValue(max, currency)}${suffix}`;
  }
  const single = min ?? max;
  return `${formatCurrencyValue(single, currency)}${suffix}`;
}

export function formatShortDate(value: string | null | undefined): string {
  if (!value) return "Unknown";
  const parsed = new Date(value);
  if (Number.isNaN(parsed.getTime())) return value;
  return parsed.toLocaleDateString("en-US", {
    month: "short",
    day: "numeric",
    year: "numeric",
  });
}

export function statusBadgeVariant(
  status: ExecutionStatus
): "default" | "success" | "warning" | "destructive" | "neutral" {
  switch (status) {
    case "completed":
      return "success";
    case "awaiting_clarification":
    case "awaiting_plan_approval":
      return "warning";
    case "failed":
      return "destructive";
    case "cancelled":
      return "neutral";
    case "running":
    default:
      return "default";
  }
}

export function statusLabel(status: ExecutionStatus): string {
  switch (status) {
    case "awaiting_clarification":
      return "Clarification needed";
    case "awaiting_plan_approval":
      return "Plan review";
    case "completed":
      return "Completed";
    case "failed":
      return "Failed";
    case "cancelled":
      return "Cancelled";
    case "running":
    default:
      return "Running";
  }
}

export function confidenceBadgeVariant(
  tag: ConfidenceTag
): "success" | "warning" | "destructive" {
  if (tag === "High") return "success";
  if (tag === "Medium") return "warning";
  return "destructive";
}
