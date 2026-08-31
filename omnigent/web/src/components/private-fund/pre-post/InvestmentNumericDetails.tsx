import type { PrivateFundInvestmentCandidate } from "@/lib/privateFundInvestmentApi";
import { cn } from "@/lib/utils";
import { investmentUnitDisplayName } from "./investmentFieldLocalization";
import {
  investmentCandidateNumericMetrics,
  investmentCandidateNumericSummary,
} from "./investmentNumericMetrics";

function formatMetricValue(value: number, unit?: string | null, currency?: string | null): string {
  const formatted = new Intl.NumberFormat(undefined, {
    maximumFractionDigits: 4,
  }).format(value);
  return `${formatted}${investmentUnitDisplayName(unit, currency)}`;
}

export function InvestmentNumericDetails({
  candidate,
  compact = false,
}: {
  candidate: PrivateFundInvestmentCandidate;
  compact?: boolean;
}) {
  const metrics = investmentCandidateNumericMetrics(candidate);
  const summary = investmentCandidateNumericSummary(candidate);
  if (!metrics.length && !summary) return null;

  return (
    <div className={cn("space-y-2.5", compact ? "mt-3" : "mt-4")}>
      {metrics.length ? (
        <dl
          className="grid grid-cols-2 gap-px overflow-hidden rounded-lg border border-[var(--pf-line)] bg-[var(--pf-line)]"
          data-testid="investment-numeric-metrics"
        >
          {metrics.map((metric) => (
            <div
              className={cn(
                "min-w-0 bg-[var(--pf-panel-subtle)] px-3 py-2.5",
                metric.role === "threshold" && "bg-[var(--pf-review-soft)]/65",
              )}
              key={metric.key}
            >
              <dt className="truncate text-[9px] font-medium leading-4 text-[var(--pf-ink-muted)]">
                {metric.label}
              </dt>
              <dd className="mt-0.5 font-mono text-sm font-semibold leading-5 tabular-nums text-[var(--pf-ink)]">
                {formatMetricValue(metric.value, metric.unit, metric.currency)}
              </dd>
            </div>
          ))}
        </dl>
      ) : null}
      {summary ? (
        <p className="text-[10px] leading-[1.65] text-[var(--pf-ink-secondary)]">{summary}</p>
      ) : null}
    </div>
  );
}
