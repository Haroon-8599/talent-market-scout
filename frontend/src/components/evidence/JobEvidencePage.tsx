import { useEffect, useMemo, useState } from "react";
import {
  ArrowDownUp,
  ChevronLeft,
  ChevronRight,
  ExternalLink,
  Search,
} from "lucide-react";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Drawer } from "@/components/ui/drawer";
import { Input } from "@/components/ui/input";
import { Select } from "@/components/ui/select";
import { formatSalaryRange, formatShortDate } from "@/lib/format";
import type { NavSection } from "@/components/layout/AppShell";
import type { EvidenceRecord, RunStatusResponse } from "@/types/scout";

type SortColumn = "title" | "employer" | "location" | "posting_date" | "salary";
type SalaryFilter = "all" | "disclosed" | "predicted" | "none";

const PAGE_SIZE = 15;

interface JobEvidencePageProps {
  runStatus: RunStatusResponse | null;
  records: EvidenceRecord[];
  loading: boolean;
  error: string | null;
  selectedPostingId: string | null;
  onSelectPostingId: (postingId: string | null) => void;
  onNavigate: (section: NavSection) => void;
}

function getNumericSalary(record: EvidenceRecord): number {
  if (record.salary_min !== null && record.salary_max !== null) {
    return (record.salary_min + record.salary_max) / 2;
  }
  return record.salary_min ?? record.salary_max ?? -1;
}

export function JobEvidencePage({
  runStatus,
  records,
  loading,
  error,
  selectedPostingId,
  onSelectPostingId,
  onNavigate,
}: JobEvidencePageProps) {
  const [searchQuery, setSearchQuery] = useState("");
  const [employerFilter, setEmployerFilter] = useState("all");
  const [salaryFilter, setSalaryFilter] = useState<SalaryFilter>("all");
  const [skillFilter, setSkillFilter] = useState("all");
  const [sortCol, setSortCol] = useState<SortColumn>("posting_date");
  const [sortDir, setSortDir] = useState<"asc" | "desc">("desc");
  const [page, setPage] = useState(1);

  const employers = useMemo(() => {
    const unique = new Set<string>();
    for (const r of records) {
      if (r.employer && r.employer.trim()) unique.add(r.employer.trim());
    }
    return Array.from(unique).sort((a, b) => a.localeCompare(b));
  }, [records]);

  const availableSkills = useMemo(() => {
    const unique = new Set<string>();
    for (const r of records) {
      for (const s of r.extracted_skills) unique.add(s);
    }
    return Array.from(unique).sort((a, b) => a.localeCompare(b));
  }, [records]);

  const filteredAndSorted = useMemo(() => {
    const q = searchQuery.trim().toLowerCase();
    const filtered = records.filter((rec) => {
      if (q) {
        const hay = `${rec.title} ${rec.employer ?? ""} ${rec.location ?? ""} ${rec.posting_id}`.toLowerCase();
        if (!hay.includes(q)) return false;
      }
      if (employerFilter !== "all" && (rec.employer ?? "") !== employerFilter) {
        return false;
      }
      if (salaryFilter === "disclosed") {
        const hasSal = rec.salary_min !== null || rec.salary_max !== null;
        if (!hasSal || rec.salary_prediction_status === "predicted") return false;
      } else if (salaryFilter === "predicted") {
        if (rec.salary_prediction_status !== "predicted") return false;
      } else if (salaryFilter === "none") {
        if (rec.salary_min !== null || rec.salary_max !== null) return false;
      }
      if (skillFilter !== "all" && !rec.extracted_skills.includes(skillFilter)) {
        return false;
      }
      return true;
    });

    const sorted = [...filtered].sort((a, b) => {
      let cmp = 0;
      if (sortCol === "title") {
        cmp = a.title.localeCompare(b.title);
      } else if (sortCol === "employer") {
        cmp = (a.employer ?? "").localeCompare(b.employer ?? "");
      } else if (sortCol === "location") {
        cmp = (a.location ?? "").localeCompare(b.location ?? "");
      } else if (sortCol === "posting_date") {
        cmp = (a.posting_date ?? "").localeCompare(b.posting_date ?? "");
      } else if (sortCol === "salary") {
        cmp = getNumericSalary(a) - getNumericSalary(b);
      }
      return sortDir === "asc" ? cmp : -cmp;
    });

    return sorted;
  }, [records, searchQuery, employerFilter, salaryFilter, skillFilter, sortCol, sortDir]);

  useEffect(() => {
    setPage(1);
  }, [searchQuery, employerFilter, salaryFilter, skillFilter]);

  // If navigated directly to a posting ID (e.g. from a Market Brief insight), reset filters if hidden.
  useEffect(() => {
    if (!selectedPostingId) return;
    const isVisible = filteredAndSorted.some(
      (r) => r.posting_id === selectedPostingId
    );
    if (!isVisible && records.some((r) => r.posting_id === selectedPostingId)) {
      setSearchQuery("");
      setEmployerFilter("all");
      setSalaryFilter("all");
      setSkillFilter("all");
    }
  }, [selectedPostingId, filteredAndSorted, records]);

  const totalPages = Math.max(1, Math.ceil(filteredAndSorted.length / PAGE_SIZE));
  const safePage = Math.min(page, totalPages);
  const pageItems = filteredAndSorted.slice(
    (safePage - 1) * PAGE_SIZE,
    safePage * PAGE_SIZE
  );

  const activeDetail = useMemo(
    () =>
      selectedPostingId
        ? records.find((r) => r.posting_id === selectedPostingId) ?? null
        : null,
    [records, selectedPostingId]
  );

  const toggleSort = (col: SortColumn) => {
    if (sortCol === col) {
      setSortDir((prev) => (prev === "asc" ? "desc" : "asc"));
    } else {
      setSortCol(col);
      setSortDir(col === "posting_date" || col === "salary" ? "desc" : "asc");
    }
  };

  if (!runStatus) {
    return (
      <div className="rounded-lg border border-[#E2E8F0] bg-white p-10 text-center">
        <h1 className="text-base font-semibold text-[#172033]">
          No job evidence loaded
        </h1>
        <p className="mt-1 text-sm text-[#64748B]">
          Run a market research query to inspect verified job postings and extracted skills.
        </p>
        <div className="mt-4">
          <Button size="sm" onClick={() => onNavigate("new-research")}>
            Go to New Research
          </Button>
        </div>
      </div>
    );
  }

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="text-[24px] font-semibold tracking-tight text-[#172033]">
            Job Evidence
          </h1>
          <p className="mt-1 text-sm text-[#64748B] tabular-nums">
            Showing {filteredAndSorted.length} of {records.length} relevance-filtered retrieved posting(s)
          </p>
        </div>
      </div>

      {/* Filters toolbar */}
      <div className="grid gap-3 rounded-lg border border-[#E2E8F0] bg-white p-4 sm:grid-cols-2 lg:grid-cols-4">
        <div className="relative">
          <Search className="pointer-events-none absolute left-3 top-2.5 h-4 w-4 text-[#94A3B8]" />
          <Input
            aria-label="Search job evidence"
            className="pl-9"
            value={searchQuery}
            onChange={(e) => setSearchQuery(e.target.value)}
            placeholder="Search title, employer, or ID..."
          />
        </div>

        <Select
          aria-label="Filter by employer"
          value={employerFilter}
          onChange={(e) => setEmployerFilter(e.target.value)}
        >
          <option value="all">All employers ({employers.length})</option>
          {employers.map((emp) => (
            <option key={emp} value={emp}>
              {emp}
            </option>
          ))}
        </Select>

        <Select
          aria-label="Filter by salary availability"
          value={salaryFilter}
          onChange={(e) => setSalaryFilter(e.target.value as SalaryFilter)}
        >
          <option value="all">All salary statuses</option>
          <option value="disclosed">Disclosed salary only</option>
          <option value="predicted">Provider-predicted salary</option>
          <option value="none">No salary disclosed</option>
        </Select>

        <Select
          aria-label="Filter by skill"
          value={skillFilter}
          onChange={(e) => setSkillFilter(e.target.value)}
          disabled={availableSkills.length === 0}
        >
          <option value="all">
            {availableSkills.length > 0
              ? `All skills (${availableSkills.length})`
              : "No extracted skills yet"}
          </option>
          {availableSkills.map((sk) => (
            <option key={sk} value={sk}>
              {sk}
            </option>
          ))}
        </Select>
      </div>

      {error ? (
        <div className="rounded-md border border-[#FECACA] bg-[#FEF2F2] px-4 py-3 text-sm text-[#B91C1C]">
          {error}
        </div>
      ) : null}

      {/* Table */}
      <div className="overflow-hidden rounded-lg border border-[#E2E8F0] bg-white">
        {loading && records.length === 0 ? (
          <div className="p-8 text-sm text-[#64748B]">
            Loading posting evidence records...
          </div>
        ) : pageItems.length === 0 ? (
          <div className="p-8 text-center text-sm text-[#64748B]">
            No job postings match the current filters.
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left text-sm">
              <thead className="border-b border-[#E2E8F0] bg-[#F7F8FA] text-xs font-medium uppercase tracking-wider text-[#64748B]">
                <tr>
                  <th className="px-4 py-3">
                    <button
                      type="button"
                      onClick={() => toggleSort("title")}
                      className="inline-flex items-center gap-1 hover:text-[#172033] cursor-pointer"
                    >
                      Job title <ArrowDownUp className="h-3 w-3" />
                    </button>
                  </th>
                  <th className="px-4 py-3">
                    <button
                      type="button"
                      onClick={() => toggleSort("employer")}
                      className="inline-flex items-center gap-1 hover:text-[#172033] cursor-pointer"
                    >
                      Employer <ArrowDownUp className="h-3 w-3" />
                    </button>
                  </th>
                  <th className="px-4 py-3">
                    <button
                      type="button"
                      onClick={() => toggleSort("location")}
                      className="inline-flex items-center gap-1 hover:text-[#172033] cursor-pointer"
                    >
                      Location <ArrowDownUp className="h-3 w-3" />
                    </button>
                  </th>
                  <th className="px-4 py-3">
                    <button
                      type="button"
                      onClick={() => toggleSort("posting_date")}
                      className="inline-flex items-center gap-1 hover:text-[#172033] cursor-pointer"
                    >
                      Posting date <ArrowDownUp className="h-3 w-3" />
                    </button>
                  </th>
                  <th className="px-4 py-3">
                    <button
                      type="button"
                      onClick={() => toggleSort("salary")}
                      className="inline-flex items-center gap-1 hover:text-[#172033] cursor-pointer"
                    >
                      Salary <ArrowDownUp className="h-3 w-3" />
                    </button>
                  </th>
                  <th className="px-4 py-3">Source</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-[#E2E8F0]">
                {pageItems.map((rec) => {
                  const selected = rec.posting_id === selectedPostingId;
                  return (
                    <tr
                      key={rec.posting_id}
                      onClick={() => onSelectPostingId(rec.posting_id)}
                      onKeyDown={(e) => {
                        if (e.key === "Enter" || e.key === " ") {
                          e.preventDefault();
                          onSelectPostingId(rec.posting_id);
                        }
                      }}
                      tabIndex={0}
                      className={`transition-colors hover:bg-[#F7F8FA] focus:bg-[#EFF4FF] focus:outline-none cursor-pointer ${
                        selected ? "bg-[#EFF4FF]" : ""
                      }`}
                    >
                      <td className="px-4 py-3">
                        <div className="font-medium text-[#172033]">
                          {rec.title}
                        </div>
                        <div className="font-mono text-[11px] text-[#94A3B8]">
                          {rec.posting_id}
                        </div>
                      </td>
                      <td className="px-4 py-3 text-[#475569]">
                        {rec.employer ?? "Unknown"}
                      </td>
                      <td className="px-4 py-3 text-[#475569]">
                        {rec.location ?? "Unspecified"}
                      </td>
                      <td className="px-4 py-3 whitespace-nowrap text-xs text-[#64748B] tabular-nums">
                        {formatShortDate(rec.posting_date)}
                      </td>
                      <td className="px-4 py-3 whitespace-nowrap text-xs tabular-nums">
                        <div className="font-medium text-[#172033]">
                          {formatSalaryRange(
                            rec.salary_min,
                            rec.salary_max,
                            rec.salary_currency,
                            rec.salary_period
                          )}
                        </div>
                        <div className="flex items-center gap-1.5 text-[11px]">
                          {rec.salary_prediction_status === "predicted" ? (
                            <span className="text-[#B45309]">Predicted</span>
                          ) : rec.salary_prediction_status === "explicit" ? (
                            <span className="text-[#15803D]">Disclosed</span>
                          ) : rec.salary_min !== null || rec.salary_max !== null ? (
                            <span className="text-[#B45309]">Unknown provenance</span>
                          ) : (
                            <span className="text-[#94A3B8]">Not disclosed</span>
                          )}
                          {rec.salary_period && rec.salary_period !== "unknown" ? (
                            <span className="text-[#64748B]">· {rec.salary_period}</span>
                          ) : null}
                        </div>
                      </td>
                      <td className="px-4 py-3 text-xs uppercase text-[#64748B]">
                        {rec.source_provider ?? "adzuna"}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}

        {/* Pagination */}
        {filteredAndSorted.length > PAGE_SIZE ? (
          <div className="flex items-center justify-between border-t border-[#E2E8F0] px-4 py-3 text-xs text-[#64748B]">
            <span className="tabular-nums">
              Page {safePage} of {totalPages}
            </span>
            <div className="flex items-center gap-2">
              <Button
                size="sm"
                variant="outline"
                onClick={() => setPage((p) => Math.max(1, p - 1))}
                disabled={safePage <= 1}
              >
                <ChevronLeft className="h-3.5 w-3.5" />
                Previous
              </Button>
              <Button
                size="sm"
                variant="outline"
                onClick={() => setPage((p) => Math.min(totalPages, p + 1))}
                disabled={safePage >= totalPages}
              >
                Next
                <ChevronRight className="h-3.5 w-3.5" />
              </Button>
            </div>
          </div>
        ) : null}
      </div>

      {/* Posting Detail Drawer */}
      <Drawer
        open={activeDetail !== null}
        onClose={() => onSelectPostingId(null)}
        title={activeDetail?.title ?? "Posting Details"}
        subtitle={
          activeDetail
            ? `${activeDetail.employer ?? "Unknown employer"} · ID ${activeDetail.posting_id}`
            : undefined
        }
      >
        {activeDetail ? (
          <div className="space-y-5 text-sm">
            <dl className="grid grid-cols-2 gap-4 border-b border-[#E2E8F0] pb-4 text-xs">
              <div>
                <dt className="text-[#64748B]">Employer</dt>
                <dd className="mt-0.5 font-medium text-[#172033]">
                  {activeDetail.employer ?? "Unknown"}
                </dd>
              </div>
              <div>
                <dt className="text-[#64748B]">Location</dt>
                <dd className="mt-0.5 font-medium text-[#172033]">
                  {activeDetail.location ?? "Unspecified"}
                </dd>
              </div>
              <div>
                <dt className="text-[#64748B]">Posting date</dt>
                <dd className="mt-0.5 font-medium text-[#172033]">
                  {formatShortDate(activeDetail.posting_date)}
                </dd>
              </div>
              <div>
                <dt className="text-[#64748B]">Employment type</dt>
                <dd className="mt-0.5 font-medium text-[#172033]">
                  {activeDetail.employment_type ?? "Not specified"}
                </dd>
              </div>
              <div className="col-span-2">
                <dt className="text-[#64748B]">Compensation</dt>
                <dd className="mt-0.5 flex flex-wrap items-center gap-2 font-medium text-[#172033] tabular-nums">
                  <span>
                    {formatSalaryRange(
                      activeDetail.salary_min,
                      activeDetail.salary_max,
                      activeDetail.salary_currency,
                      activeDetail.salary_period
                    )}
                  </span>
                  {activeDetail.salary_prediction_status &&
                  activeDetail.salary_prediction_status !== "unknown" ? (
                    <Badge
                      variant={
                        activeDetail.salary_prediction_status === "explicit"
                          ? "success"
                          : "warning"
                      }
                    >
                      {activeDetail.salary_prediction_status === "explicit"
                        ? "Disclosed"
                        : "Predicted"}
                    </Badge>
                  ) : activeDetail.salary_min !== null ||
                    activeDetail.salary_max !== null ? (
                    <Badge variant="warning">Unknown provenance</Badge>
                  ) : (
                    <Badge variant="neutral">Not disclosed</Badge>
                  )}
                  {activeDetail.salary_period &&
                  activeDetail.salary_period !== "unknown" ? (
                    <span className="text-xs font-normal text-[#64748B]">
                      ({activeDetail.salary_period})
                    </span>
                  ) : null}
                </dd>
              </div>
            </dl>

            {/* Relevance compatibility */}
            {Object.keys(activeDetail.relevance_attributes).length > 0 ? (
              <div className="space-y-2 border-b border-[#E2E8F0] pb-4">
                <h3 className="text-xs font-semibold uppercase tracking-wider text-[#64748B]">
                  Relevance Check
                </h3>
                <div className="grid grid-cols-2 gap-2 text-xs">
                  {Object.entries(activeDetail.relevance_attributes).map(
                    ([key, val]) => (
                      <div
                        key={key}
                        className="flex items-center justify-between rounded-md border border-[#E2E8F0] px-2.5 py-1.5"
                      >
                        <span className="capitalize text-[#64748B]">
                          {key.replace("_", " ")}
                        </span>
                        <Badge
                          variant={
                            val === "matched"
                              ? "success"
                              : val === "mismatch"
                                ? "destructive"
                                : "neutral"
                          }
                        >
                          {val === "matched"
                            ? "Matched"
                            : val === "mismatch"
                              ? "Not matched"
                              : val === "not_applicable"
                                ? "Not applicable"
                                : "Unknown"}
                        </Badge>
                      </div>
                    )
                  )}
                </div>
              </div>
            ) : null}

            {/* Extracted skills */}
            <div className="space-y-2.5 border-b border-[#E2E8F0] pb-4">
              <h3 className="text-xs font-semibold uppercase tracking-wider text-[#64748B]">
                Extracted Skills
              </h3>
              {activeDetail.extracted_skills.length === 0 ? (
                <p className="text-xs text-[#64748B]">
                  {activeDetail.skill_coverage_status === "missing_description"
                    ? "No skills extracted: provider listing did not include a job description."
                    : activeDetail.skill_coverage_status === "insufficient_text"
                      ? "No skills extracted: available job description snippet is too brief."
                      : activeDetail.skill_coverage_status === "extraction_failed"
                        ? "Skill extraction unavailable for this posting due to a partial batch analysis error."
                        : "No explicit technical or domain skills detected in available posting text."}
                </p>
              ) : (
                <div className="flex flex-wrap gap-1.5">
                  {activeDetail.extracted_skills.map((skill) => (
                    <span
                      key={skill}
                      className="rounded-md border border-[#E2E8F0] bg-[#F7F8FA] px-2 py-0.5 text-xs font-medium text-[#172033]"
                    >
                      {skill}
                    </span>
                  ))}
                </div>
              )}

              {activeDetail.required_skills.length > 0 ? (
                <p className="text-xs text-[#64748B]">
                  <strong className="text-[#172033]">Explicitly required:</strong>{" "}
                  {activeDetail.required_skills.join(", ")}
                </p>
              ) : null}
              {activeDetail.preferred_skills.length > 0 ? (
                <p className="text-xs text-[#64748B]">
                  <strong className="text-[#172033]">Explicitly preferred:</strong>{" "}
                  {activeDetail.preferred_skills.join(", ")}
                </p>
              ) : null}
            </div>

            <div className="space-y-2">
              {activeDetail.truncation_suspected ? (
                <p className="text-[11px] text-[#B45309]">
                  Note: Provider description snippet appears truncated; additional skills may exist on the source listing.
                </p>
              ) : null}
              <p className="text-xs text-[#64748B]">
                Full job description text is omitted to comply with provider redistribution terms. Open the original listing for full text.
              </p>
              {activeDetail.source_url && /^https?:\/\//i.test(activeDetail.source_url) ? (
                <a
                  href={activeDetail.source_url}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="inline-flex items-center gap-1.5 rounded-md border border-[#3157A4] bg-[#3157A4] px-3.5 py-2 text-xs font-medium text-white hover:bg-[#27478A]"
                >
                  Open original posting
                  <ExternalLink className="h-3.5 w-3.5" />
                </a>
              ) : (
                <span className="text-xs text-[#64748B]">
                  Original posting URL unavailable.
                </span>
              )}
            </div>
          </div>
        ) : null}
      </Drawer>
    </div>
  );
}
