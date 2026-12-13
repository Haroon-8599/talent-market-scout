import { useState, type FormEvent } from "react";
import { CheckCircle2, RotateCcw } from "lucide-react";

import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Select } from "@/components/ui/select";
import type { CurrencyCode, ResearchSettings } from "@/types/scout";

export const DEFAULT_RESEARCH_SETTINGS: ResearchSettings = {
  preferredCurrency: "",
  searchDateRangeDays: 30,
  targetPostings: 100,
  minimumPostings: 30,
  planApprovalDefault: false,
};

interface SettingsPageProps {
  settings: ResearchSettings;
  onSave: (next: ResearchSettings) => void;
}

export function SettingsPage({ settings, onSave }: SettingsPageProps) {
  const [preferredCurrency, setPreferredCurrency] = useState<"" | CurrencyCode>(
    settings.preferredCurrency
  );
  const [searchDateRangeDays, setSearchDateRangeDays] = useState(
    String(settings.searchDateRangeDays)
  );
  const [targetPostings, setTargetPostings] = useState(
    String(settings.targetPostings)
  );
  const [minimumPostings, setMinimumPostings] = useState(
    String(settings.minimumPostings)
  );
  const [planApprovalDefault, setPlanApprovalDefault] = useState(
    settings.planApprovalDefault
  );
  const [error, setError] = useState<string | null>(null);
  const [saved, setSaved] = useState(false);

  const handleSubmit = (event: FormEvent) => {
    event.preventDefault();
    const days = Number(searchDateRangeDays);
    const target = Number(targetPostings);
    const minimum = Number(minimumPostings);

    if (!Number.isFinite(days) || days < 1 || days > 90) {
      setError("Search date range must be between 1 and 90 days.");
      return;
    }
    if (!Number.isFinite(target) || target < 10 || target > 300) {
      setError("Target postings must be between 10 and 300.");
      return;
    }
    if (!Number.isFinite(minimum) || minimum < 5 || minimum > target) {
      setError(
        "Minimum relevant postings must be at least 5 and not exceed target postings."
      );
      return;
    }

    setError(null);
    onSave({
      preferredCurrency,
      searchDateRangeDays: days,
      targetPostings: target,
      minimumPostings: minimum,
      planApprovalDefault,
    });
    setSaved(true);
    window.setTimeout(() => setSaved(false), 2500);
  };

  const handleReset = () => {
    setPreferredCurrency(DEFAULT_RESEARCH_SETTINGS.preferredCurrency);
    setSearchDateRangeDays(String(DEFAULT_RESEARCH_SETTINGS.searchDateRangeDays));
    setTargetPostings(String(DEFAULT_RESEARCH_SETTINGS.targetPostings));
    setMinimumPostings(String(DEFAULT_RESEARCH_SETTINGS.minimumPostings));
    setPlanApprovalDefault(DEFAULT_RESEARCH_SETTINGS.planApprovalDefault);
    setError(null);
    onSave(DEFAULT_RESEARCH_SETTINGS);
    setSaved(true);
    window.setTimeout(() => setSaved(false), 2500);
  };

  return (
    <div className="max-w-2xl space-y-6">
      <div>
        <h1 className="text-[24px] font-semibold tracking-tight text-[#172033]">
          Settings
        </h1>
        <p className="mt-1 text-sm text-[#64748B]">
          Configure global default search parameters applied when starting new research runs. Run-specific role and location filters on New Research remain isolated per run.
        </p>
      </div>

      <form
        onSubmit={(e) => handleSubmit(e)}
        className="space-y-5 rounded-lg border border-[#E2E8F0] bg-white p-6"
      >
        <div className="grid gap-4 sm:grid-cols-2">
          <div className="space-y-1.5">
            <label
              htmlFor="set-currency"
              className="text-xs font-medium text-[#172033]"
            >
              Preferred currency
            </label>
            <Select
              id="set-currency"
              value={preferredCurrency}
              onChange={(e) =>
                setPreferredCurrency(e.target.value as "" | CurrencyCode)
              }
            >
              <option value="">Auto (INR India / USD US)</option>
              <option value="USD">USD ($)</option>
              <option value="INR">INR (₹)</option>
            </Select>
          </div>

          <div className="space-y-1.5">
            <label
              htmlFor="set-days"
              className="text-xs font-medium text-[#172033]"
            >
              Search date range (days)
            </label>
            <Input
              id="set-days"
              type="number"
              min={1}
              max={90}
              value={searchDateRangeDays}
              onChange={(e) => setSearchDateRangeDays(e.target.value)}
            />
          </div>

          <div className="space-y-1.5">
            <label
              htmlFor="set-target"
              className="text-xs font-medium text-[#172033]"
            >
              Target postings
            </label>
            <Input
              id="set-target"
              type="number"
              min={10}
              max={300}
              value={targetPostings}
              onChange={(e) => setTargetPostings(e.target.value)}
            />
          </div>

          <div className="space-y-1.5">
            <label
              htmlFor="set-min"
              className="text-xs font-medium text-[#172033]"
            >
              Minimum relevant threshold
            </label>
            <Input
              id="set-min"
              type="number"
              min={5}
              max={200}
              value={minimumPostings}
              onChange={(e) => setMinimumPostings(e.target.value)}
            />
          </div>
        </div>

        <label className="flex items-center gap-2 border-t border-[#E2E8F0] pt-4 text-sm text-[#172033] cursor-pointer">
          <input
            type="checkbox"
            checked={planApprovalDefault}
            onChange={(e) => setPlanApprovalDefault(e.target.checked)}
            className="h-4 w-4 rounded border-[#CBD5E1] accent-[#3157A4]"
          />
          Enable optional Search Plan approval interrupt by default
        </label>

        {error ? (
          <p className="text-xs text-[#B91C1C]" role="alert">
            {error}
          </p>
        ) : null}

        <div className="flex flex-wrap items-center justify-between gap-3 border-t border-[#E2E8F0] pt-4">
          <Button type="button" variant="outline" size="sm" onClick={handleReset}>
            <RotateCcw className="h-3.5 w-3.5" />
            Reset defaults
          </Button>
          <div className="flex items-center gap-3">
            {saved ? (
              <span className="inline-flex items-center gap-1 text-xs font-medium text-[#15803D]">
                <CheckCircle2 className="h-3.5 w-3.5" />
                Saved
              </span>
            ) : null}
            <Button type="submit">Save preferences</Button>
          </div>
        </div>
      </form>
    </div>
  );
}
