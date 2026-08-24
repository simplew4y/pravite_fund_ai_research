import type { PrivateFundInvestmentCandidate } from "@/lib/privateFundInvestmentApi";

const FINANCIAL_FIELD_NAMES: Record<string, string> = {
  adjusted_net_profit: "扣非净利润",
  attributable_net_profit: "归母净利润",
  net_profit: "净利润",
  revenue_growth: "营业收入增长率",
  net_profit_growth: "净利润增长率",
  gross_margin: "毛利率",
  gross_profit: "毛利润",
  revenue: "营业收入",
  ebitda: "息税折旧摊销前利润",
  ebitda_margin: "息税折旧摊销前利润率",
  operating_profit: "营业利润",
  operating_margin: "营业利润率",
  operating_cash_flow: "经营活动现金流",
  free_cash_flow: "自由现金流",
  eps: "每股收益",
  roe: "净资产收益率",
  debt: "有息负债",
  debt_to_assets: "资产负债率",
  net_debt: "净负债",
  cash: "货币资金",
  accounts_receivable: "应收账款",
  accounts_payable: "应付账款",
  inventory: "存货",
  capital_expenditure: "资本开支",
};

const VALUATION_FIELD_NAMES: Record<string, string> = {
  target_price: "目标价",
  wacc: "加权平均资本成本",
  terminal_growth: "永续增长率",
  discount_rate: "折现率",
  risk_free_rate: "无风险利率",
  beta: "贝塔系数",
  equity_risk_premium: "股权风险溢价",
  target_pe: "目标市盈率",
  target_pb: "目标市净率",
  target_ev_ebitda: "目标企业价值倍数",
};

const SOURCE_NAME_RULES: Array<[RegExp, string]> = [
  [/target price|price target|fair value/i, "目标价"],
  [/% difference|percentage difference/i, "百分比差异"],
  [/% impact|percentage impact/i, "百分比影响"],
  [/sales tax/i, "销售税金及附加"],
  [/revenue growth|sales growth/i, "营业收入增长率"],
  [/net profit growth|net income growth/i, "净利润增长率"],
  [/gross margin/i, "毛利率"],
  [/gross profit/i, "毛利润"],
  [/recurring net profit|adjusted net profit/i, "扣非净利润"],
  [/attributable net profit|net profit attributable/i, "归母净利润"],
  [/net profit|net income/i, "净利润"],
  [/ebitda margin|adj_ebitda_margin/i, "息税折旧摊销前利润率"],
  [/ebitda/i, "息税折旧摊销前利润"],
  [/ebit margin/i, "营业利润率"],
  [/operating profit|\bebit\b/i, "营业利润"],
  [/operating cash flow/i, "经营活动现金流"],
  [/free cash flow|\bfcf\b/i, "自由现金流"],
  [/basic eps|diluted eps|cons_eps|wind eps|daiwa eps|^eps$/i, "每股收益"],
  [/return on equity|^roe$/i, "净资产收益率"],
  [/cash and cash equivalents \(begin/i, "期初现金及现金等价物"],
  [/cash and cash equivalents \(end/i, "期末现金及现金等价物"],
  [/cash and cash equivalents/i, "现金及现金等价物"],
  [/accounts payable|accts_pay/i, "应付账款"],
  [/accounts receivable|accts_rec/i, "应收账款"],
  [/acc_rec_to/i, "应收账款周转率"],
  [/acc_depr|accumulated depreciation/i, "累计折旧"],
  [/debt asset ratio/i, "资产负债率"],
  [/cost of debt/i, "债务融资成本"],
  [/debt beta/i, "债务贝塔系数"],
  [/debt premium/i, "债务风险溢价"],
  [/net debt/i, "净负债"],
  [/interest-bearing debt/i, "有息负债"],
  [/average debt/i, "平均负债"],
  [/boy debt/i, "期初负债"],
  [/eoy debt/i, "期末负债"],
  [/^revenue$|sales_ind/i, "营业收入"],
];

function fieldKeySuffix(fieldKey: string): string {
  const parts = fieldKey.split(".");
  return parts.at(-1) ?? fieldKey;
}

export function investmentFieldDisplayName(
  candidate: Pick<PrivateFundInvestmentCandidate, "category" | "fieldKey" | "fieldName">,
): string {
  const sourceName = candidate.fieldName.trim();
  if (/[\u3400-\u9fff]/u.test(sourceName) && !/[A-Za-z]/u.test(sourceName)) return sourceName;

  for (const [pattern, displayName] of SOURCE_NAME_RULES) {
    if (pattern.test(sourceName)) return displayName;
  }

  const suffix = fieldKeySuffix(candidate.fieldKey);
  if (candidate.category === "financial_metric" || candidate.category === "financial") {
    if (sourceName === "%") return "百分比";
    return FINANCIAL_FIELD_NAMES[suffix] ?? "其他财务指标";
  }
  if (candidate.category === "valuation_assumption") {
    return VALUATION_FIELD_NAMES[suffix] ?? "估值假设";
  }
  return (
    {
      investment_logic: "投资逻辑",
      risk: "风险点",
      invalidation_condition: "逻辑失效条件",
    }[candidate.category] ?? "待确认字段"
  );
}

export function investmentScopeDisplayName(scope?: string | null): string {
  const value = scope?.trim() ?? "";
  const normalized = value.toLowerCase();
  if (!value) return "";
  if (["consolidated", "group", "group level"].includes(normalized)) return "合并口径";
  if (["parent", "parent company", "standalone"].includes(normalized)) return "母公司口径";
  if (["domestic", "china", "mainland china"].includes(normalized)) return "境内";
  if (["overseas", "international"].includes(normalized)) return "境外";
  return /[\u3400-\u9fff]/u.test(value) ? value : "其他口径";
}

export function investmentUnitDisplayName(unit?: string | null, currency?: string | null): string {
  const normalizedUnit = unit?.trim().toLowerCase() ?? "";
  const normalizedCurrency = currency?.trim().toUpperCase() ?? "";
  const currencyName =
    { CNY: "元", HKD: "港元", USD: "美元", EUR: "欧元" }[normalizedCurrency] ?? "";
  if (normalizedUnit === "%") return "%";
  if (normalizedUnit === "bps" || normalizedUnit === "bp") return "基点";
  if (normalizedUnit === "x") return "倍";
  if (normalizedUnit === "million") return `百万${currencyName}`;
  if (normalizedUnit === "billion") return `十亿${currencyName}`;
  if (/^(?:cny|rmb)\/share$/i.test(normalizedUnit)) return "元/股";
  if (unit?.trim()) return unit.trim();
  return currencyName;
}
