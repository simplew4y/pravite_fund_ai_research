import type { PrivateFundInvestmentCandidate } from "@/lib/privateFundInvestmentApi";

export const INVESTMENT_DECISION_SLOT_KEYS = [
  "investment_logic",
  "financial_metric",
  "valuation_assumption",
  "risk",
  "invalidation_condition",
] as const;

export type InvestmentDecisionSlotKey = (typeof INVESTMENT_DECISION_SLOT_KEYS)[number];

export interface InvestmentDecisionSlot {
  key: InvestmentDecisionSlotKey;
  candidate?: PrivateFundInvestmentCandidate;
}

const CATEGORY_ALIASES: Record<string, InvestmentDecisionSlotKey> = {
  investment_logic: "investment_logic",
  investment_thesis: "investment_logic",
  thesis: "investment_logic",
  financial_metric: "financial_metric",
  financial: "financial_metric",
  valuation_assumption: "valuation_assumption",
  valuation: "valuation_assumption",
  risk: "risk",
  invalidation_condition: "invalidation_condition",
};

function slotKeyForCandidate(
  candidate: Pick<PrivateFundInvestmentCandidate, "category" | "fieldKey">,
): InvestmentDecisionSlotKey | undefined {
  const category = candidate.category.trim().toLowerCase();
  if (CATEGORY_ALIASES[category]) return CATEGORY_ALIASES[category];

  const fieldPrefix = candidate.fieldKey.split(".", 1)[0]?.trim().toLowerCase();
  return fieldPrefix ? CATEGORY_ALIASES[fieldPrefix] : undefined;
}

export function buildInvestmentDecisionSlots(
  candidates: PrivateFundInvestmentCandidate[],
): InvestmentDecisionSlot[] {
  const selected = new Map<InvestmentDecisionSlotKey, PrivateFundInvestmentCandidate>();
  for (const candidate of candidates) {
    if (candidate.status === "rejected") continue;
    const key = slotKeyForCandidate(candidate);
    if (!key) continue;
    // The decision API has already ranked candidates. Preserve its first choice
    // instead of applying a second, weaker ranking in the browser.
    if (!selected.has(key)) selected.set(key, candidate);
  }
  return INVESTMENT_DECISION_SLOT_KEYS.map((key) => ({
    key,
    candidate: selected.get(key),
  })).sort((left, right) => {
    const displayRank = (slot: InvestmentDecisionSlot): number => {
      if (!slot.candidate) return 3;
      if (slot.candidate.status === "verified") return 0;
      return 1;
    };
    const rankDifference = displayRank(left) - displayRank(right);
    if (rankDifference !== 0) return rankDifference;

    // A confirmed valuation or target price is the most actionable pre-investment
    // conclusion, so surface it before other confirmed fields.
    if (left.candidate?.status === "verified" && right.candidate?.status === "verified") {
      if (left.key === "valuation_assumption" && right.key !== "valuation_assumption") return -1;
      if (right.key === "valuation_assumption" && left.key !== "valuation_assumption") return 1;
    }

    return (
      INVESTMENT_DECISION_SLOT_KEYS.indexOf(left.key) -
      INVESTMENT_DECISION_SLOT_KEYS.indexOf(right.key)
    );
  });
}
