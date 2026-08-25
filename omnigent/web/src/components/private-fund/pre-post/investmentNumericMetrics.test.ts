import { describe, expect, it } from "vitest";

import type { PrivateFundInvestmentCandidate } from "@/lib/privateFundInvestmentApi";
import {
  investmentCandidateNumericMetrics,
  investmentCandidateNumericSummary,
} from "./investmentNumericMetrics";

function candidate(metadata: Record<string, unknown>): PrivateFundInvestmentCandidate {
  return {
    candidateId: "candidate-valuation",
    datasetId: "sungrow",
    category: "valuation_assumption",
    fieldKey: "valuation_assumption.fair_value",
    fieldName: "每股合理价值",
    valueType: "number",
    valueNumeric: 107.32,
    status: "verified",
    confidence: 0.95,
    evidence: [],
    metadata,
  };
}

describe("investment numeric metrics", () => {
  it("reads canonical numeric details and summary", () => {
    const source = candidate({
      numeric_metrics: [
        { key: "target_low", label: "目标价下限", value: 100, unit: "CNY/share" },
        { key: "wacc", label: "WACC", value: 8.2, unit: "%", role: "supporting" },
      ],
      numeric_summary: "DCF估值，目标价区间为100至121元。",
    });

    expect(investmentCandidateNumericMetrics(source)).toEqual([
      {
        key: "target_low",
        label: "目标价下限",
        value: 100,
        unit: "CNY/share",
        currency: null,
        role: "supporting",
        comparison: null,
      },
      {
        key: "wacc",
        label: "WACC",
        value: 8.2,
        unit: "%",
        currency: null,
        role: "supporting",
        comparison: null,
      },
    ]);
    expect(investmentCandidateNumericSummary(source)).toBe("DCF估值，目标价区间为100至121元。");
  });

  it("ignores malformed metadata instead of rendering misleading values", () => {
    const source = candidate({
      numeric_metrics: [{ label: "缺失数值" }, { label: "非法数值", value: "107.32" }, null],
    });

    expect(investmentCandidateNumericMetrics(source)).toEqual([]);
    expect(investmentCandidateNumericSummary(source)).toBeNull();
  });
});
