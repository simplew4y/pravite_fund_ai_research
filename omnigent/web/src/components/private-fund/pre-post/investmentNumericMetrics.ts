import type { PrivateFundInvestmentCandidate } from "@/lib/privateFundInvestmentApi";

export type InvestmentNumericMetricRole = "primary" | "supporting" | "threshold";

export interface InvestmentNumericMetric {
  key: string;
  label: string;
  value: number;
  unit?: string | null;
  currency?: string | null;
  role?: InvestmentNumericMetricRole;
  comparison?: string | null;
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return Boolean(value) && typeof value === "object" && !Array.isArray(value);
}

function optionalString(value: unknown): string | null {
  return typeof value === "string" && value.trim() ? value.trim() : null;
}

function metricRole(value: unknown): InvestmentNumericMetricRole | undefined {
  return value === "primary" || value === "supporting" || value === "threshold" ? value : undefined;
}

export function investmentCandidateNumericMetrics(
  candidate: Pick<PrivateFundInvestmentCandidate, "metadata">,
): InvestmentNumericMetric[] {
  const rawMetrics = candidate.metadata.numeric_metrics ?? candidate.metadata.numericMetrics;
  if (!Array.isArray(rawMetrics)) return [];

  return rawMetrics.flatMap((rawMetric, index) => {
    if (!isRecord(rawMetric)) return [];
    const value =
      typeof rawMetric.value === "number"
        ? rawMetric.value
        : typeof rawMetric.value_numeric === "number"
          ? rawMetric.value_numeric
          : Number.NaN;
    const label = optionalString(rawMetric.label);
    if (!Number.isFinite(value) || !label) return [];

    return [
      {
        key: optionalString(rawMetric.key) ?? `metric-${index}`,
        label,
        value,
        unit: optionalString(rawMetric.unit),
        currency: optionalString(rawMetric.currency),
        role: metricRole(rawMetric.role) ?? "supporting",
        comparison: optionalString(rawMetric.comparison),
      },
    ];
  });
}

export function investmentCandidateNumericSummary(
  candidate: Pick<PrivateFundInvestmentCandidate, "metadata">,
): string | null {
  return (
    optionalString(candidate.metadata.numeric_summary) ??
    optionalString(candidate.metadata.numericSummary) ??
    optionalString(candidate.metadata.summary)
  );
}
