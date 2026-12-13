import { useState } from "react";
import {
  AlertCircle,
  ChevronDown,
  ChevronRight,
  Download,
  ExternalLink,
  FileCode2,
  FileText,
  HelpCircle,
} from "lucide-react";
import {
  Bar,
  BarChart,
  CartesianGrid,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  confidenceBadgeVariant,
  formatAxisCurrency,
  formatCurrencyValue,
  formatShortDate,
} from "@/lib/format";
import { downloadBriefExport } from "@/services/api";
import type { NavSection } from "@/components/layout/AppShell";
import type {
  ComputedMarketMetrics,
  MarketBrief,
  RunStatusResponse,
  SearchPlan,
} from "@/types/scout";

interface MarketBriefPageProps {
  runStatus: RunStatusResponse | null;
  searchPlan: SearchPlan | null;
  metrics: ComputedMarketMetrics | null;
  brief: MarketBrief | null;
  loading: boolean;
  error: string | null;
  onNavigate: (section: NavSection) => void;
  onInspectPosting: (postingId: string) => void;
}

export function MarketBriefPage({
  runStatus,
  searchPlan,
  metrics,
  brief,
  loading,
  error,
  onNavigate,
  onInspectPosting,
}: MarketBriefPageProps) {
  const [expandedInsightIds, setExpandedInsightIds] = useState<Record<number, boolean>>({});
  const [showRunNotes, setShowRunNotes] = useState(false);
  const [exportError, setExportError] = useState<string | null>(null);
  const [downloading, setDownloading] = useState<"json" | "markdown" | null>(null);

  if (!runStatus) {
    return (
      <div className="rounded-lg border border-[#E2E8F0] bg-white p-10 text-center">
        <h1 className="text-base font-semibold text-[#172033]">
          No active research run
        </h1>
        <p className="mt-1 text-sm text-[#64748B]">
          Start a research query in New Research or select a previous run from Research History.
        </p>
        <div className="mt-4">
          <Button size="sm" onClick={() => onNavigate("new-research")}>
            Go to New Research
          </Button>
        </div>
      </div>
    );
  }

  if (loading && !brief) {
    return (
      <div className="rounded-lg border border-[#E2E8F0] bg-white p-8 text-sm text-[#64748B]">
        Loading validated market brief and computed metrics...
      </div>
    );
  }

  if (!brief || !metrics) {
    return (
      <div className="rounded-lg border border-[#E2E8F0] bg-white p-8">
        <h1 className="text-base font-semibold text-[#172033]">
          Market Brief not yet generated
        </h1>
        <p className="mt-1 text-sm text-[#64748B]">
          {error ??
            `Current status is "${runStatus.execution_status}". Complete or resume the research run to view the brief.`}
        </p>
        <div className="mt-4">
          <Button size="sm" variant="outline" onClick={() => onNavigate("new-research")}>
            Return to Research Workspace
          </Button>
        </div>
      </div>
    );
  }

  const handleExport = async (fmt: "json" | "markdown") => {
    setExportError(null);
    setDownloading(fmt);
    try {
      await downloadBriefExport(runStatus.thread_id, fmt);
    } catch (err) {
      setExportError(err instanceof Error ? err.message : "Export failed.");
    } finally {
      setDownloading(null);
    }
  };

  const { demand, compensation, skills, confidence, hiring_outlook } = metrics;

  const recencyData = [
    { window: "0–7d", count: demand.posting_recency.last_7_days },
    {
      window: "8–14d",
      count: Math.max(
        0,
        demand.posting_recency.last_14_days - demand.posting_recency.last_7_days
      ),
    },
    {
      window: "15–30d",
      count: Math.max(
        0,
        demand.posting_recency.last_30_days - demand.posting_recency.last_14_days
      ),
    },
    { window: "30d+", count: demand.posting_recency.older_than_30_days },
  ];

  const salaryChartData =
    compensation.salary_recommendation_available &&
    compensation.min_annual !== null &&
    compensation.p25_annual !== null &&
    compensation.median_annual !== null &&
    compensation.p75_annual !== null &&
    compensation.max_annual !== null
      ? [
          { band: "Min", value: compensation.min_annual },
          { band: "P25", value: compensation.p25_annual },
          { band: "Median", value: compensation.median_annual },
          { band: "P75", value: compensation.p75_annual },
          { band: "Max", value: compensation.max_annual },
        ]
      : [];

  const topSkillsChartData = skills.top_skills.slice(0, 10).map((s) => ({
    name: s.skill_name,
    frequency: s.frequency,
    percentage: s.percentage,
  }));

  const outlookVariant =
    hiring_outlook.category === "Favourable"
      ? "success"
      : hiring_outlook.category === "Competitive"
        ? "warning"
        : "destructive";

  return (
    <div className="space-y-6">
      {/* Header */}
      <div className="flex flex-wrap items-start justify-between gap-4 border-b border-[#E2E8F0] pb-5">
        <div className="space-y-1.5">
          <div className="flex flex-wrap items-center gap-2">
            <h1 className="text-[26px] font-semibold leading-tight tracking-tight text-[#172033]">
              {searchPlan?.canonical_role ?? brief.recommendations.suggested_job_title}
            </h1>
            <Badge
              variant={confidenceBadgeVariant(confidence.demand_confidence)}
              title={confidence.methodology_notes.join(" ")}
            >
              Demand Confidence: {confidence.demand_confidence}
            </Badge>
            <Badge variant={confidenceBadgeVariant(confidence.skills_confidence)}>
              Skills: {confidence.skills_confidence}
            </Badge>
            <Badge variant={confidenceBadgeVariant(confidence.compensation_confidence)}>
              Compensation: {confidence.compensation_confidence}
            </Badge>
            {confidence.hiring_outlook_confidence ? (
              <Badge variant={confidenceBadgeVariant(confidence.hiring_outlook_confidence)}>
                Outlook: {confidence.hiring_outlook_confidence}
              </Badge>
            ) : null}
          </div>
          <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-xs text-[#64748B]">
            <span>
              Location:{" "}
              <strong className="font-medium text-[#172033]">
                {searchPlan?.location ?? runStatus.resolved_location ?? runStatus.parsed_location ?? "Specified market"}
                {searchPlan ? ` (${searchPlan.country.toUpperCase()} · ${searchPlan.geographic_scope ?? "city"})` : ""}
              </strong>
            </span>
            <span>Research date: {formatShortDate(runStatus.updated_at)}</span>
            <span>Search period: Last {searchPlan?.date_range_days ?? 30} days</span>
            <span>Data source: Adzuna Jobs API</span>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <Button
            size="sm"
            variant="outline"
            onClick={() => void handleExport("json")}
            disabled={downloading !== null}
          >
            <FileCode2 className="h-3.5 w-3.5" />
            {downloading === "json" ? "Exporting..." : "Export JSON"}
          </Button>
          <Button
            size="sm"
            onClick={() => void handleExport("markdown")}
            disabled={downloading !== null}
          >
            <Download className="h-3.5 w-3.5" />
            {downloading === "markdown" ? "Exporting..." : "Export Markdown"}
          </Button>
        </div>
      </div>

      {exportError ? (
        <div className="flex items-center gap-2 rounded-md border border-[#FECACA] bg-[#FEF2F2] px-3 py-2 text-xs text-[#B91C1C]">
          <AlertCircle className="h-4 w-4 shrink-0" />
          <span>{exportError}</span>
        </div>
      ) : null}

      {/* Executive Summary */}
      <section className="rounded-lg border border-[#E2E8F0] bg-white px-5 py-4">
        <h2 className="text-xs font-semibold uppercase tracking-wider text-[#64748B]">
          Executive Summary
        </h2>
        <p className="mt-2 text-sm leading-relaxed text-[#172033]">
          {brief.summary}
        </p>
        {skills.soft_skills && skills.soft_skills.length > 0 ? (
          <p className="border-t border-[#E2E8F0] pt-3 text-xs text-[#64748B]">
            <strong className="text-[#172033]">Soft skills separated from technical ranking:</strong>{" "}
            {skills.soft_skills.map((ss) => `${ss.skill_name} (${ss.frequency})`).join(", ")}
          </p>
        ) : null}
      </section>

      {/* KPI Row */}
      <section
        aria-label="Key market metrics"
        className="grid grid-cols-1 divide-y divide-[#E2E8F0] rounded-lg border border-[#E2E8F0] bg-white sm:grid-cols-2 sm:divide-x sm:divide-y-0 lg:grid-cols-4"
      >
        <div className="p-4">
          <div className="text-xs font-medium text-[#64748B]">
            Relevant postings analysed
          </div>
          <div className="mt-1 text-2xl font-semibold text-[#172033] tabular-nums">
            {demand.analyzed_count}
            <span className="ml-1.5 text-sm font-normal text-[#64748B]">
              / {demand.relevant_count} relevant
            </span>
          </div>
          <div className="mt-1 text-[11px] text-[#64748B] tabular-nums">
            {demand.provider_reported_total !== null
              ? `Provider search total: ${demand.provider_reported_total.toLocaleString()}`
              : `${demand.retrieved_count} retrieved`}
          </div>
        </div>

        <div className="p-4">
          <div className="text-xs font-medium text-[#64748B]">
            Unique employers
          </div>
          <div className="mt-1 text-2xl font-semibold text-[#172033] tabular-nums">
            {demand.unique_employers_count}
          </div>
          <div className="mt-1 text-[11px] text-[#64748B]">
            Across {demand.relevant_count} relevant listings
          </div>
        </div>

        <div className="p-4">
          <div className="text-xs font-medium text-[#64748B]">
            {compensation.limited_sample_label ?? "Median annual salary"}
          </div>
          <div className="mt-1 text-2xl font-semibold text-[#172033] tabular-nums">
            {compensation.median_annual !== null
              ? formatCurrencyValue(
                  compensation.median_annual,
                  compensation.target_currency
                )
              : "Unavailable"}
          </div>
          <div className="mt-1 text-[11px] text-[#64748B] tabular-nums">
            {compensation.valid_salary_sample_count} valid {compensation.target_currency} sample(s)
            {compensation.disclosed_salary_count > 0 && compensation.normalization_coverage !== undefined
              ? ` · ${(compensation.normalization_coverage * 100).toFixed(0)}% normalized`
              : ""}
            {compensation.excluded_incompatible_currency_count > 0
              ? ` (${compensation.excluded_incompatible_currency_count} other currency excluded)`
              : ""}
          </div>
        </div>

        <div className="p-4">
          <div
            className="inline-flex items-center gap-1 text-xs font-medium text-[#64748B]"
            title="Employer-disclosed salary postings divided by total relevant postings, independent of currency conversion."
          >
            Salary disclosure rate
            <HelpCircle className="h-3 w-3 text-[#94A3B8]" />
          </div>
          <div className="mt-1 text-2xl font-semibold text-[#172033] tabular-nums">
            {demand.relevant_count > 0
              ? `${(compensation.salary_disclosure_rate * 100).toFixed(1)}%`
              : "Unavailable"}
          </div>
          <div className="mt-1 text-[11px] text-[#64748B] tabular-nums">
            {compensation.disclosed_salary_count} disclosed / {demand.relevant_count} relevant ({compensation.predicted_salary_excluded_count} predicted excluded)
          </div>
        </div>
        {skills.soft_skills && skills.soft_skills.length > 0 ? (
          <p className="border-t border-[#E2E8F0] pt-3 text-xs text-[#64748B]">
            <strong className="text-[#172033]">Soft skills separated from technical ranking:</strong>{" "}
            {skills.soft_skills.map((ss) => `${ss.skill_name} (${ss.frequency})`).join(", ")}
          </p>
        ) : null}
      </section>

      {/* Two-Column Analytics: Demand + Compensation */}
      <div className="grid gap-6 lg:grid-cols-2">
        {/* Demand & Volume */}
        <section className="rounded-lg border border-[#E2E8F0] bg-white p-5 space-y-5">
          <div className="flex items-center justify-between">
            <div>
              <h2 className="text-[16px] font-semibold text-[#172033]">
                Demand &amp; Posting Activity
              </h2>
              <p className="text-xs text-[#64748B]">
                Posting age distribution and top hiring employers
              </p>
            </div>
            <Badge variant={confidenceBadgeVariant(confidence.demand_confidence)}>
              {confidence.demand_confidence}
            </Badge>
          </div>

          <div className="h-44 w-full">
            <ResponsiveContainer width="100%" height="100%">
              <BarChart
                data={recencyData}
                margin={{ top: 8, right: 8, left: -16, bottom: 0 }}
              >
                <CartesianGrid strokeDasharray="3 3" stroke="#E2E8F0" vertical={false} />
                <XAxis
                  dataKey="window"
                  tick={{ fontSize: 12, fill: "#64748B" }}
                  axisLine={{ stroke: "#E2E8F0" }}
                  tickLine={false}
                />
                <YAxis
                  allowDecimals={false}
                  tick={{ fontSize: 12, fill: "#64748B" }}
                  axisLine={false}
                  tickLine={false}
                />
                <Tooltip
                  contentStyle={{
                    backgroundColor: "#FFFFFF",
                    borderColor: "#E2E8F0",
                    borderRadius: "6px",
                    fontSize: "12px",
                  }}
                />
                <Bar dataKey="count" name="Postings" fill="#3157A4" radius={[4, 4, 0, 0]} />
              </BarChart>
            </ResponsiveContainer>
          </div>

          <div className="border-t border-[#E2E8F0] pt-4">
            <h3 className="mb-2 text-xs font-medium uppercase tracking-wider text-[#64748B]">
              Top Hiring Employers
            </h3>
            {demand.top_hiring_employers.length === 0 ? (
              <p className="text-xs text-[#64748B]">No employer metadata reported.</p>
            ) : (
              <table className="w-full text-xs">
                <thead>
                  <tr className="border-b border-[#E2E8F0] text-left text-[#64748B]">
                    <th className="pb-1.5 font-medium">Employer</th>
                    <th className="pb-1.5 text-right font-medium">Postings</th>
                    <th className="pb-1.5 text-right font-medium">Share</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-[#F1F5F9]">
                  {demand.top_hiring_employers.slice(0, 6).map((emp) => (
                    <tr key={emp.employer}>
                      <td className="py-1.5 font-medium text-[#172033]">
                        {emp.employer}
                      </td>
                      <td className="py-1.5 text-right tabular-nums text-[#172033]">
                        {emp.count}
                      </td>
                      <td className="py-1.5 text-right tabular-nums text-[#64748B]">
                        {emp.share_percent.toFixed(1)}%
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </div>

          <div className="rounded-md border border-[#E2E8F0] bg-[#F7F8FA] px-3 py-2 text-xs text-[#64748B]">
            Coverage note: {demand.retrieved_count} postings retrieved ({demand.unique_count} unique,{" "}
            {demand.relevant_count} relevant, {demand.analyzed_count} analysed).
            {demand.provider_reported_total !== null
              ? ` Provider reported ${demand.provider_reported_total.toLocaleString()} total search matches; the retrieved sample is not the entire market.`
              : ""}
            {runStatus.search_termination_reason
              ? ` Search status: ${runStatus.search_termination_reason.replaceAll("_", " ")}.`
              : ""}
          </div>
          {skills.soft_skills && skills.soft_skills.length > 0 ? (
          <p className="border-t border-[#E2E8F0] pt-3 text-xs text-[#64748B]">
            <strong className="text-[#172033]">Soft skills separated from technical ranking:</strong>{" "}
            {skills.soft_skills.map((ss) => `${ss.skill_name} (${ss.frequency})`).join(", ")}
          </p>
        ) : null}
      </section>

        {/* Compensation */}
        <section className="rounded-lg border border-[#E2E8F0] bg-white p-5 space-y-5">
          <div className="flex items-center justify-between">
            <div>
              <div className="inline-flex items-center gap-1.5">
                <h2 className="text-[16px] font-semibold text-[#172033]">
                  Compensation Benchmark
                </h2>
                <span
                  title="Hourly (×40×52), weekly (×52), and monthly (×12) disclosed salaries are normalized to annual totals in the target currency without inventing exchange rates. Predicted salaries are excluded."
                  className="inline-flex cursor-help items-center text-[#94A3B8] hover:text-[#64748B]"
                >
                  <HelpCircle className="h-3.5 w-3.5" />
                </span>
              </div>
              <p className="text-xs text-[#64748B]">
                Employer-disclosed annual figures ({compensation.target_currency})
              </p>
            </div>
            <Badge
              variant={confidenceBadgeVariant(confidence.compensation_confidence)}
              title={confidence.methodology_notes.join(" ")}
            >
              {confidence.compensation_confidence}
            </Badge>
          </div>

          <dl className="grid grid-cols-2 gap-4 border-b border-[#E2E8F0] pb-4 text-sm">
            <div>
              <dt className="text-xs text-[#64748B]">
                {compensation.limited_sample_label ?? "Median annual (observed)"}
              </dt>
              <dd className="mt-0.5 font-semibold text-[#172033] tabular-nums">
                {formatCurrencyValue(
                  compensation.median_annual,
                  compensation.target_currency
                )}
              </dd>
            </div>
            <div>
              <dt className="text-xs text-[#64748B]">Middle 50% (P25 – P75)</dt>
              <dd className="mt-0.5 font-semibold text-[#172033] tabular-nums">
                {compensation.middle_50_range
                  ? `${formatCurrencyValue(
                      compensation.middle_50_range[0],
                      compensation.target_currency
                    )} – ${formatCurrencyValue(
                      compensation.middle_50_range[1],
                      compensation.target_currency
                    )}`
                  : "Unavailable"}
              </dd>
            </div>
            <div>
              <dt className="text-xs text-[#64748B]">Disclosed sample count</dt>
              <dd className="mt-0.5 font-semibold text-[#172033] tabular-nums">
                {compensation.valid_salary_sample_count}
              </dd>
            </div>
            <div>
              <dt className="text-xs text-[#64748B]">Observed min – max</dt>
              <dd className="mt-0.5 font-semibold text-[#172033] tabular-nums">
                {compensation.min_annual !== null && compensation.max_annual !== null
                  ? `${formatCurrencyValue(
                      compensation.min_annual,
                      compensation.target_currency
                    )} – ${formatCurrencyValue(
                      compensation.max_annual,
                      compensation.target_currency
                    )}`
                  : "Unavailable"}
              </dd>
            </div>
          </dl>

          {salaryChartData.length > 0 ? (
            <div className="h-44 w-full">
              <ResponsiveContainer width="100%" height="100%">
                <BarChart
                  data={salaryChartData}
                  margin={{ top: 8, right: 8, left: 8, bottom: 0 }}
                >
                  <CartesianGrid strokeDasharray="3 3" stroke="#E2E8F0" vertical={false} />
                  <XAxis
                    dataKey="band"
                    tick={{ fontSize: 12, fill: "#64748B" }}
                    axisLine={{ stroke: "#E2E8F0" }}
                    tickLine={false}
                  />
                  <YAxis
                    width={60}
                    tick={{ fontSize: 11, fill: "#64748B" }}
                    axisLine={false}
                    tickLine={false}
                    tickFormatter={(v: number) =>
                      formatAxisCurrency(v, compensation.target_currency)
                    }
                  />
                  <Tooltip
                    formatter={(val: number) =>
                      formatCurrencyValue(val, compensation.target_currency)
                    }
                    contentStyle={{
                      backgroundColor: "#FFFFFF",
                      borderColor: "#E2E8F0",
                      borderRadius: "6px",
                      fontSize: "12px",
                    }}
                  />
                  <Bar dataKey="value" name="Annual Salary" fill="#3157A4" radius={[4, 4, 0, 0]} />
                </BarChart>
              </ResponsiveContainer>
            </div>
          ) : (
            <div className="rounded-md border border-dashed border-[#E2E8F0] bg-[#F7F8FA]/70 p-4 text-xs text-[#64748B]">
              Salary distribution chart suppressed because fewer than 5 valid employer-disclosed{" "}
              {compensation.target_currency} postings were available (
              {compensation.valid_salary_sample_count} valid {compensation.target_currency},{" "}
              {compensation.disclosed_salary_count} total disclosed,{" "}
              {compensation.excluded_incompatible_currency_count} incompatible currency excluded,{" "}
              {compensation.unknown_provenance_excluded_count ?? 0} unknown provenance excluded,{" "}
              {compensation.predicted_salary_excluded_count} predicted excluded).
            </div>
          )}

          {compensation.wide_range_warning ? (
            <div className="rounded-md border border-[#FDE68A] bg-[#FFFBEB] px-3 py-2 text-xs text-[#B45309]">
              Wide dispersion detected in the disclosed salary range (max &gt; 3× P25). Figures likely span multiple seniority bands or contract scopes.
            </div>
          ) : null}

          {compensation.limitations.length > 0 ? (
            <ul className="space-y-1 text-xs text-[#64748B]">
              {compensation.limitations.map((lim) => (
                <li key={lim}>• {lim}</li>
              ))}
            </ul>
          ) : null}
          {skills.soft_skills && skills.soft_skills.length > 0 ? (
          <p className="border-t border-[#E2E8F0] pt-3 text-xs text-[#64748B]">
            <strong className="text-[#172033]">Soft skills separated from technical ranking:</strong>{" "}
            {skills.soft_skills.map((ss) => `${ss.skill_name} (${ss.frequency})`).join(", ")}
          </p>
        ) : null}
      </section>
      </div>

      {/* Skills Section */}
      <section className="rounded-lg border border-[#E2E8F0] bg-white p-5 space-y-5">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <h2 className="text-[16px] font-semibold text-[#172033]">
              Skills Demand
            </h2>
            <p className="text-xs text-[#64748B]">
              Normalized technical &amp; domain skills across {demand.analyzed_count || skills.total_postings_evaluated} analysed postings ({skills.postings_with_descriptions_analyzed} with descriptions)
              {skills.filtered_generic_terms_count
                ? ` · Filtered ${skills.filtered_generic_terms_count} generic responsibility phrases`
                : ""}
            </p>
          </div>
          <Badge variant={confidenceBadgeVariant(confidence.skills_confidence)}>
            {confidence.skills_confidence}
          </Badge>
        </div>

        {skills.coverage_breakdown && Object.keys(skills.coverage_breakdown).length > 0 ? (
          <div className="flex flex-wrap items-center gap-3 rounded-md border border-[#E2E8F0] bg-[#F7F8FA] px-3 py-2 text-[11px] text-[#64748B] tabular-nums">
            <span className="font-medium text-[#172033]">Extraction coverage:</span>
            {Object.entries(skills.coverage_breakdown).map(([status, count]) => (
              <span key={status}>
                {status.replaceAll("_", " ")}: <strong className="text-[#172033]">{count}</strong>
              </span>
            ))}
          </div>
        ) : null}

        {topSkillsChartData.length === 0 ? (
          <p className="text-sm text-[#64748B]">
            No explicit skill mentions were extracted from the analysed postings.
          </p>
        ) : (
          <div className="grid gap-6 lg:grid-cols-12 items-start">
            <div
              className="w-full lg:col-span-6"
              style={{ height: `${Math.max(240, topSkillsChartData.length * 32)}px` }}
            >
              <ResponsiveContainer width="100%" height="100%">
                <BarChart
                  data={topSkillsChartData}
                  layout="vertical"
                  margin={{ top: 4, right: 20, left: 4, bottom: 4 }}
                >
                  <CartesianGrid strokeDasharray="3 3" stroke="#E2E8F0" horizontal={false} />
                  <XAxis
                    type="number"
                    allowDecimals={false}
                    tick={{ fontSize: 11, fill: "#64748B" }}
                    axisLine={{ stroke: "#E2E8F0" }}
                    tickLine={false}
                  />
                  <YAxis
                    type="category"
                    dataKey="name"
                    width={175}
                    interval={0}
                    tick={{ fontSize: 12, fill: "#172033" }}
                    axisLine={false}
                    tickLine={false}
                  />
                  <Tooltip
                    contentStyle={{
                      backgroundColor: "#FFFFFF",
                      borderColor: "#E2E8F0",
                      borderRadius: "6px",
                      fontSize: "12px",
                    }}
                  />
                  <Bar dataKey="frequency" name="Postings" fill="#3157A4" radius={[0, 4, 4, 0]} />
                </BarChart>
              </ResponsiveContainer>
            </div>

            <div className="overflow-x-auto lg:col-span-6">
              <table className="w-full text-xs">
                <thead>
                  <tr className="border-b border-[#E2E8F0] text-left text-[#64748B]">
                    <th className="pb-2 font-medium">Skill</th>
                    <th className="pb-2 text-right font-medium">Count</th>
                    <th className="pb-2 text-right font-medium">% Postings</th>
                    <th className="pb-2 text-right font-medium" title="Explicitly required / preferred / general mentions in descriptions">
                      Req / Pref
                    </th>
                    <th className="pb-2 text-right font-medium">Confidence</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-[#F1F5F9]">
                  {skills.top_skills.slice(0, 10).map((sk) => (
                    <tr key={sk.skill_name}>
                      <td className="py-2 font-medium text-[#172033]">
                        {sk.skill_name}
                      </td>
                      <td className="py-2 text-right tabular-nums text-[#172033]">
                        {sk.frequency}
                      </td>
                      <td className="py-2 text-right tabular-nums text-[#64748B]">
                        {sk.percentage.toFixed(1)}%
                      </td>
                      <td className="py-2 text-right tabular-nums text-[#64748B]">
                        {sk.required_count > 0 || sk.preferred_count > 0
                          ? `${sk.required_count} / ${sk.preferred_count}`
                          : "—"}
                      </td>
                      <td className="py-2 text-right">
                        <Badge variant={confidenceBadgeVariant(sk.confidence)}>
                          {sk.confidence}
                        </Badge>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        )}
        {skills.soft_skills && skills.soft_skills.length > 0 ? (
          <p className="border-t border-[#E2E8F0] pt-3 text-xs text-[#64748B]">
            <strong className="text-[#172033]">Soft skills separated from technical ranking:</strong>{" "}
            {skills.soft_skills.map((ss) => `${ss.skill_name} (${ss.frequency})`).join(", ")}
          </p>
        ) : null}
      </section>

      {/* Recommendations & Hiring Outlook */}
      <section className="rounded-lg border border-[#E2E8F0] bg-white p-5 space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[#E2E8F0] pb-3">
          <div className="inline-flex items-center gap-1.5">
            <h2 className="text-[16px] font-semibold text-[#172033]">
              Recommendations &amp; Hiring Outlook
            </h2>
            <span
              title="Demand-side heuristic based on relevant posting volume, unique hiring employers, and 7-day posting share. Does not measure candidate supply."
              className="inline-flex cursor-help items-center text-[#94A3B8] hover:text-[#64748B]"
            >
              <HelpCircle className="h-3.5 w-3.5" />
            </span>
          </div>
          <div className="flex items-center gap-2">
            <Badge variant={outlookVariant}>{brief.hiring_outlook.category}</Badge>
            {brief.hiring_outlook.is_provisional ? (
              <Badge variant="warning">Provisional</Badge>
            ) : null}
          </div>
        </div>

        <div className="grid gap-5 md:grid-cols-2">
          <dl className="space-y-3 text-sm">
            <div>
              <dt className="text-xs font-medium text-[#64748B]">
                Recommended job title
              </dt>
              <dd className="mt-0.5 font-medium text-[#172033]">
                {brief.recommendations.suggested_job_title}
              </dd>
            </div>
            <div>
              <dt className="text-xs font-medium text-[#64748B]">
                Recommended salary band
              </dt>
              <dd className="mt-0.5 text-[#172033]">
                {brief.recommendations.salary_band}
              </dd>
            </div>
            <div>
              <dt className="text-xs font-medium text-[#64748B]">
                Top skills to lead with
              </dt>
              <dd className="mt-1 flex flex-wrap gap-1.5">
                {brief.recommendations.top_skills_to_lead.length > 0 ? (
                  brief.recommendations.top_skills_to_lead.map((skill) => (
                    <span
                      key={skill}
                      className="rounded-md border border-[#E2E8F0] bg-[#F7F8FA] px-2 py-0.5 text-xs font-medium text-[#172033]"
                    >
                      {skill}
                    </span>
                  ))
                ) : (
                  <span className="text-xs text-[#64748B]">Unavailable</span>
                )}
              </dd>
            </div>
          </dl>

          <div className="space-y-2 rounded-md border border-[#E2E8F0] bg-[#F7F8FA] p-4 text-sm">
            <p className="font-medium text-[#172033]">
              {brief.hiring_outlook.one_line_reason}
            </p>
            <p className="text-xs leading-relaxed text-[#64748B]">
              {brief.hiring_outlook.uncertainty}
            </p>
          </div>
        </div>
        {skills.soft_skills && skills.soft_skills.length > 0 ? (
          <p className="border-t border-[#E2E8F0] pt-3 text-xs text-[#64748B]">
            <strong className="text-[#172033]">Soft skills separated from technical ranking:</strong>{" "}
            {skills.soft_skills.map((ss) => `${ss.skill_name} (${ss.frequency})`).join(", ")}
          </p>
        ) : null}
      </section>

      {/* Insights Section (Structured Rows) */}
      <section className="rounded-lg border border-[#E2E8F0] bg-white">
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[#E2E8F0] px-5 py-3.5">
          <h2 className="text-[16px] font-semibold text-[#172033]">
            Key Findings &amp; Supporting Evidence
          </h2>
          <span
            title="Evidence confidence rules: High (≥50 supporting postings with sufficient coverage), Medium (20–49), Low (<20 or limited disclosure/coverage)."
            className="inline-flex cursor-help items-center gap-1 text-xs text-[#64748B]"
          >
            Confidence rubric
            <HelpCircle className="h-3.5 w-3.5 text-[#94A3B8]" />
          </span>
        </div>

        <div className="divide-y divide-[#E2E8F0]">
          {brief.insights.map((insight, idx) => {
            const isExpanded = Boolean(expandedInsightIds[idx]);
            const exampleIds =
              insight.example_posting_ids && insight.example_posting_ids.length > 0
                ? insight.example_posting_ids
                : insight.supporting_posting_ids.slice(0, 3);
            const denominatorText =
              insight.denominator_count && insight.denominator_count > 0
                ? ` out of ${insight.denominator_count} analysed`
                : "";
            return (
              <div key={idx} className="px-5 py-4 space-y-2">
                <div className="flex flex-wrap items-start justify-between gap-3">
                  <p className="flex-1 text-sm font-medium text-[#172033]">
                    {insight.finding}
                  </p>
                  <div className="flex items-center gap-2 shrink-0">
                    <span className="text-xs text-[#64748B] tabular-nums">
                      {insight.evidence_count} supporting posting
                      {insight.evidence_count === 1 ? "" : "s"}
                      {denominatorText}
                    </span>
                    <Badge variant={confidenceBadgeVariant(insight.confidence)}>
                      {insight.confidence}
                    </Badge>
                  </div>
                </div>

                <p className="text-xs text-[#64748B]">Caveat: {insight.caveat}</p>

                {exampleIds.length > 0 ? (
                  <div>
                    <button
                      type="button"
                      onClick={() =>
                        setExpandedInsightIds((prev) => ({
                          ...prev,
                          [idx]: !prev[idx],
                        }))
                      }
                      className="inline-flex items-center gap-1 text-xs font-medium text-[#3157A4] hover:underline cursor-pointer"
                    >
                      {isExpanded ? (
                        <ChevronDown className="h-3.5 w-3.5" />
                      ) : (
                        <ChevronRight className="h-3.5 w-3.5" />
                      )}
                      {isExpanded ? "Hide" : "View"} {exampleIds.length} example posting
                      {exampleIds.length === 1 ? "" : "s"}
                    </button>

                    {isExpanded ? (
                      <div className="mt-2 flex flex-wrap gap-1.5">
                        {exampleIds.map((pid) => (
                          <button
                            key={pid}
                            type="button"
                            onClick={() => onInspectPosting(pid)}
                            className="inline-flex items-center gap-1 rounded-md border border-[#E2E8F0] bg-[#F7F8FA] px-2 py-1 font-mono text-xs text-[#3157A4] hover:border-[#3157A4] cursor-pointer"
                          >
                            {pid}
                            <ExternalLink className="h-3 w-3" />
                          </button>
                        ))}
                      </div>
                    ) : null}
                  </div>
                ) : null}
              </div>
            );
          })}
        </div>
        {skills.soft_skills && skills.soft_skills.length > 0 ? (
          <p className="border-t border-[#E2E8F0] pt-3 text-xs text-[#64748B]">
            <strong className="text-[#172033]">Soft skills separated from technical ranking:</strong>{" "}
            {skills.soft_skills.map((ss) => `${ss.skill_name} (${ss.frequency})`).join(", ")}
          </p>
        ) : null}
      </section>

      {/* Expandable Run Notes */}
      <section className="rounded-lg border border-[#E2E8F0] bg-white">
        <button
          type="button"
          onClick={() => setShowRunNotes((v) => !v)}
          className="flex w-full items-center justify-between px-5 py-3.5 text-left cursor-pointer"
        >
          <span className="flex items-center gap-2 text-sm font-semibold text-[#172033]">
            <FileText className="h-4 w-4 text-[#64748B]" />
            Run Notes &amp; Methodology
          </span>
          {showRunNotes ? (
            <ChevronDown className="h-4 w-4 text-[#64748B]" />
          ) : (
            <ChevronRight className="h-4 w-4 text-[#64748B]" />
          )}
        </button>

        {showRunNotes ? (
          <div className="space-y-4 border-t border-[#E2E8F0] px-5 py-4 text-xs text-[#475569]">
            <div className="grid gap-3 sm:grid-cols-4">
              <div>
                <span className="font-medium text-[#172033]">Original request:</span>{" "}
                {brief.run_notes.original_request}
              </div>
              <div className="tabular-nums">
                <span className="font-medium text-[#172033]">Search retries:</span>{" "}
                {brief.run_notes.search_retries}
              </div>
              <div className="tabular-nums">
                <span className="font-medium text-[#172033]">
                  Postings analysed / Salary n:
                </span>{" "}
                {brief.run_notes.postings_analysed} /{" "}
                {brief.run_notes.salary_sample_count}
              </div>
              <div>
                <span className="font-medium text-[#172033]">Search stop reason:</span>{" "}
                {(brief.run_notes.search_termination_reason ?? "completed").replaceAll("_", " ")}
              </div>
            </div>

            {brief.run_notes.questions_asked.length > 0 ||
            brief.run_notes.answers_given.length > 0 ? (
              <div className="grid gap-3 sm:grid-cols-2">
                {brief.run_notes.questions_asked.length > 0 ? (
                  <div>
                    <p className="font-medium text-[#172033]">Clarification Questions</p>
                    <ul className="mt-1 list-disc space-y-0.5 pl-5">
                      {brief.run_notes.questions_asked.map((q, i) => (
                        <li key={i}>{q}</li>
                      ))}
                    </ul>
                  </div>
                ) : null}
                {brief.run_notes.answers_given.length > 0 ? (
                  <div>
                    <p className="font-medium text-[#172033]">Provided Answers</p>
                    <ul className="mt-1 list-disc space-y-0.5 pl-5">
                      {brief.run_notes.answers_given.map((a, i) => (
                        <li key={i}>
                          {typeof a === "string"
                            ? a
                            : Object.entries(a)
                                .map(([k, v]) => `${k}: ${v}`)
                                .join("; ")}
                        </li>
                      ))}
                    </ul>
                  </div>
                ) : null}
              </div>
            ) : null}

            {brief.run_notes.search_queries.length > 0 ? (
              <div>
                <p className="font-medium text-[#172033]">Executed Search Queries</p>
                <div className="mt-1.5 overflow-x-auto rounded-md border border-[#E2E8F0]">
                  <table className="w-full text-[11px]">
                    <thead>
                      <tr className="border-b border-[#E2E8F0] bg-[#F7F8FA] text-left text-[#64748B]">
                        <th className="px-2.5 py-1.5 font-medium">Role Query</th>
                        <th className="px-2.5 py-1.5 font-medium">Location</th>
                        <th className="px-2.5 py-1.5 font-medium">Country</th>
                        <th className="px-2.5 py-1.5 font-medium">Page</th>
                        <th className="px-2.5 py-1.5 font-medium">Max Age</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-[#F1F5F9]">
                      {brief.run_notes.search_queries.map((q, i) => (
                        <tr key={i}>
                          <td className="px-2.5 py-1.5 font-medium text-[#172033]">
                            {String(q.job_title ?? q.what ?? "—")}
                          </td>
                          <td className="px-2.5 py-1.5 text-[#475569]">
                            {q.location ? String(q.location) : "Country-wide"}
                          </td>
                          <td className="px-2.5 py-1.5 uppercase text-[#475569]">
                            {String(q.country ?? "—")}
                          </td>
                          <td className="px-2.5 py-1.5 tabular-nums text-[#475569]">
                            {String(q.page ?? 1)}
                          </td>
                          <td className="px-2.5 py-1.5 tabular-nums text-[#475569]">
                            {q.max_days_old ? `${String(q.max_days_old)}d` : "—"}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </div>
            ) : null}

            {brief.run_notes.assumptions.length > 0 ? (
              <div>
                <p className="font-medium text-[#172033]">Assumptions</p>
                <ul className="mt-1 list-disc space-y-0.5 pl-5">
                  {brief.run_notes.assumptions.map((a, i) => (
                    <li key={i}>{a}</li>
                  ))}
                </ul>
              </div>
            ) : null}

            {brief.run_notes.api_errors.length > 0 ? (
              <div>
                <p className="font-medium text-[#B91C1C]">Provider / API Errors</p>
                <ul className="mt-1 list-disc space-y-0.5 pl-5 text-[#B91C1C]">
                  {brief.run_notes.api_errors.map((e, i) => (
                    <li key={i}>{e}</li>
                  ))}
                </ul>
              </div>
            ) : null}

            {brief.run_notes.data_limitations.length > 0 ? (
              <div>
                <p className="font-medium text-[#172033]">Data Limitations</p>
                <ul className="mt-1 list-disc space-y-0.5 pl-5">
                  {brief.run_notes.data_limitations.map((l, i) => (
                    <li key={i}>{l}</li>
                  ))}
                </ul>
              </div>
            ) : null}
          </div>
        ) : null}
        {skills.soft_skills && skills.soft_skills.length > 0 ? (
          <p className="border-t border-[#E2E8F0] pt-3 text-xs text-[#64748B]">
            <strong className="text-[#172033]">Soft skills separated from technical ranking:</strong>{" "}
            {skills.soft_skills.map((ss) => `${ss.skill_name} (${ss.frequency})`).join(", ")}
          </p>
        ) : null}
      </section>
    </div>
  );
}
