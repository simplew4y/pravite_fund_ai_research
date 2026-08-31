import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import {
  useConfirmPrivateFundInvestmentBaseline,
  useCreatePrivateFundInvestmentPostJudgment,
  useCurrentPrivateFundInvestmentBaseline,
  useExtractPrivateFundInvestmentCandidates,
  useExtractPrivateFundInvestmentPostEvent,
  useLatestPrivateFundInvestmentDailySnapshot,
  usePrivateFundInvestmentBaselines,
  usePrivateFundInvestmentCandidates,
  usePrivateFundInvestmentDailySettings,
  usePrivateFundInvestmentDailySnapshots,
  usePrivateFundInvestmentMetricLinks,
  usePrivateFundInvestmentPostEvents,
  usePrivateFundInvestmentPostRules,
  usePrivateFundInvestmentTarget,
  useRevisePrivateFundInvestmentBaseline,
  useSyncPrivateFundInvestmentDailySnapshot,
  useUpdatePrivateFundInvestmentCandidate,
  useUpdatePrivateFundInvestmentDailySettings,
  useUpdatePrivateFundInvestmentPostAlert,
  useUpdatePrivateFundInvestmentPostRule,
  useUpdatePrivateFundInvestmentTarget,
} from "@/hooks/usePrivateFundInvestmentTracking";
import type {
  PrivateFundInvestmentBaseline,
  PrivateFundInvestmentCandidate,
  PrivateFundInvestmentTarget,
} from "@/lib/privateFundInvestmentApi";
import { PrivateFundInvestmentApiError } from "@/lib/privateFundInvestmentApi";
import { PrivateFundPrePostWorkbench } from "./PrivateFundPrePostWorkbench";
import { formatInvestmentCandidateValue } from "./InvestmentCandidateReview";
import { investmentFieldDisplayName } from "./investmentFieldLocalization";

vi.mock("@/hooks/usePrivateFundInvestmentTracking", () => ({
  usePrivateFundInvestmentTarget: vi.fn(),
  usePrivateFundInvestmentCandidates: vi.fn(),
  useCurrentPrivateFundInvestmentBaseline: vi.fn(),
  usePrivateFundInvestmentBaselines: vi.fn(),
  useUpdatePrivateFundInvestmentTarget: vi.fn(),
  useUpdatePrivateFundInvestmentCandidate: vi.fn(),
  useExtractPrivateFundInvestmentCandidates: vi.fn(),
  useConfirmPrivateFundInvestmentBaseline: vi.fn(),
  useRevisePrivateFundInvestmentBaseline: vi.fn(),
  usePrivateFundInvestmentPostEvents: vi.fn(),
  usePrivateFundInvestmentPostRules: vi.fn(),
  useExtractPrivateFundInvestmentPostEvent: vi.fn(),
  useUpdatePrivateFundInvestmentPostRule: vi.fn(),
  useUpdatePrivateFundInvestmentPostAlert: vi.fn(),
  useCreatePrivateFundInvestmentPostJudgment: vi.fn(),
  usePrivateFundInvestmentDailySettings: vi.fn(),
  usePrivateFundInvestmentDailySnapshots: vi.fn(),
  usePrivateFundInvestmentMetricLinks: vi.fn(),
  useLatestPrivateFundInvestmentDailySnapshot: vi.fn(),
  useUpdatePrivateFundInvestmentDailySettings: vi.fn(),
  useSyncPrivateFundInvestmentDailySnapshot: vi.fn(),
}));

vi.mock("recharts", () => ({
  CartesianGrid: () => null,
  Line: () => null,
  LineChart: ({ children }: { children: React.ReactNode }) => <div>{children}</div>,
  ResponsiveContainer: ({ children }: { children: React.ReactNode }) => <div>{children}</div>,
  Tooltip: () => null,
  XAxis: () => null,
  YAxis: () => null,
}));

const target: PrivateFundInvestmentTarget = {
  datasetId: "sungrow",
  securityName: "阳光电源",
  securityCode: "300274",
  market: "A股",
  exchange: "SZSE",
  currency: "CNY",
  status: "draft",
  metadata: {},
};

const candidate: PrivateFundInvestmentCandidate = {
  candidateId: "candidate-profit",
  datasetId: "sungrow",
  category: "financial",
  fieldKey: "financial_metric.adjusted_net_profit",
  fieldName: "Adjusted net profit",
  valueType: "money",
  valueNumeric: 550000000,
  valueText: null,
  unit: "元",
  currency: "CNY",
  reportPeriod: "FY2025",
  scope: "合并口径",
  status: "verified",
  confidence: 0.92,
  evidence: [
    {
      documentId: "doc-1",
      documentName: "2025年报.pdf",
      pageNumber: 42,
      sourceText: "扣除非经常性损益后的净利润为5.50亿元。",
      evidenceId: "chunk:42",
    },
  ],
  metadata: {},
};

const baseline: PrivateFundInvestmentBaseline = {
  baselineVersionId: "baseline-v1",
  datasetId: "sungrow",
  versionNo: 1,
  status: "confirmed",
  changeReason: "首次确认",
  confirmedAt: "2026-08-24T10:00:00Z",
  fields: [candidate],
};

const targetMutateAsync = vi.fn();
const candidateMutateAsync = vi.fn();
const baselineMutateAsync = vi.fn();
const reviseBaselineMutateAsync = vi.fn();
const extractMutate = vi.fn();

function queryResult<T>(data: T) {
  return { data, isLoading: false, error: null };
}

function mutationResult(overrides: Record<string, unknown> = {}) {
  return {
    isPending: false,
    error: null,
    data: undefined,
    variables: undefined,
    reset: vi.fn(),
    mutate: vi.fn(),
    mutateAsync: vi.fn(),
    ...overrides,
  };
}

function renderWorkbench() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <PrivateFundPrePostWorkbench datasetId="sungrow" />
    </QueryClientProvider>,
  );
}

describe("PrivateFundPrePostWorkbench", () => {
  it("renders the canonical numeric value instead of stale extracted text", () => {
    expect(
      formatInvestmentCandidateValue({
        ...candidate,
        valueNumeric: 4.84,
        valueText: "5.50亿元",
        unit: "亿元",
      }),
    ).toBe("4.84亿元");
    expect(
      investmentFieldDisplayName({
        category: "valuation_assumption",
        fieldKey: "valuation_assumption.target_price",
        fieldName: "Target price",
      }),
    ).toBe("目标价");
    expect(
      formatInvestmentCandidateValue({
        ...candidate,
        category: "valuation_assumption",
        fieldKey: "valuation_assumption.target_price",
        valueNumeric: 107.32161372122876,
        unit: "CNY/share",
      }),
    ).toBe("107.32元/股");
    expect(
      formatInvestmentCandidateValue({
        ...candidate,
        category: "valuation_assumption",
        fieldKey: "valuation_assumption.equity_risk_premium",
        valueType: "number",
        valueNumeric: 0.065,
        valueText: "6.5%",
        unit: "%",
        currency: "",
      }),
    ).toBe("6.5%");
  });

  it("renders structured valuation numbers ahead of the supporting narrative", () => {
    const valuationCandidate: PrivateFundInvestmentCandidate = {
      ...candidate,
      candidateId: "candidate-valuation",
      category: "valuation_assumption",
      fieldKey: "valuation_assumption.fair_value_per_share",
      fieldName: "每股合理价值",
      valueType: "number",
      valueNumeric: 107.32,
      valueText: null,
      unit: "CNY/share",
      reportPeriod: "估值基准日",
      metadata: {
        valuation_model_stale: true,
        valuation_date: "2022-10-26",
        numeric_metrics: [
          { key: "target_low", label: "目标价下限", value: 100, unit: "CNY/share" },
          { key: "target_high", label: "目标价上限", value: 121, unit: "CNY/share" },
          { key: "wacc", label: "WACC", value: 8.2, unit: "%" },
        ],
        numeric_summary: "DCF估值，目标价区间为100至121元。",
      },
    };
    vi.mocked(usePrivateFundInvestmentCandidates).mockReturnValue(
      queryResult([valuationCandidate]) as unknown as ReturnType<
        typeof usePrivateFundInvestmentCandidates
      >,
    );

    renderWorkbench();

    expect(screen.getByText("107.32元/股")).toBeInTheDocument();
    expect(screen.getByText("目标价下限")).toBeInTheDocument();
    expect(screen.getByText("100元/股")).toBeInTheDocument();
    expect(screen.getByText("目标价上限")).toBeInTheDocument();
    expect(screen.getByText("121元/股")).toBeInTheDocument();
    expect(screen.getByText("WACC")).toBeInTheDocument();
    expect(screen.getByText("8.2%")).toBeInTheDocument();
    expect(screen.getByText("DCF估值，目标价区间为100至121元。")).toBeInTheDocument();
    expect(
      screen.getByText("估值模型日期为 2022-10-26，可能已过期，请更新模型后再用于投资判断。"),
    ).toBeInTheDocument();
  });

  beforeEach(() => {
    vi.clearAllMocks();
    targetMutateAsync.mockResolvedValue(target);
    candidateMutateAsync.mockResolvedValue(candidate);
    baselineMutateAsync.mockResolvedValue(baseline);
    reviseBaselineMutateAsync.mockResolvedValue({
      ...baseline,
      baselineVersionId: "baseline-v2",
      versionNo: 2,
    });

    vi.mocked(usePrivateFundInvestmentTarget).mockReturnValue(
      queryResult(target) as unknown as ReturnType<typeof usePrivateFundInvestmentTarget>,
    );
    vi.mocked(usePrivateFundInvestmentCandidates).mockReturnValue(
      queryResult([candidate]) as unknown as ReturnType<typeof usePrivateFundInvestmentCandidates>,
    );
    vi.mocked(useCurrentPrivateFundInvestmentBaseline).mockReturnValue(
      queryResult(null) as unknown as ReturnType<typeof useCurrentPrivateFundInvestmentBaseline>,
    );
    vi.mocked(usePrivateFundInvestmentBaselines).mockReturnValue(
      queryResult([]) as unknown as ReturnType<typeof usePrivateFundInvestmentBaselines>,
    );
    vi.mocked(useUpdatePrivateFundInvestmentTarget).mockReturnValue(
      mutationResult({ mutateAsync: targetMutateAsync }) as unknown as ReturnType<
        typeof useUpdatePrivateFundInvestmentTarget
      >,
    );
    vi.mocked(useUpdatePrivateFundInvestmentCandidate).mockReturnValue(
      mutationResult({ mutateAsync: candidateMutateAsync }) as unknown as ReturnType<
        typeof useUpdatePrivateFundInvestmentCandidate
      >,
    );
    vi.mocked(useExtractPrivateFundInvestmentCandidates).mockReturnValue(
      mutationResult({ mutate: extractMutate }) as unknown as ReturnType<
        typeof useExtractPrivateFundInvestmentCandidates
      >,
    );
    vi.mocked(useConfirmPrivateFundInvestmentBaseline).mockReturnValue(
      mutationResult({ mutateAsync: baselineMutateAsync }) as unknown as ReturnType<
        typeof useConfirmPrivateFundInvestmentBaseline
      >,
    );
    vi.mocked(useRevisePrivateFundInvestmentBaseline).mockReturnValue(
      mutationResult({ mutateAsync: reviseBaselineMutateAsync }) as unknown as ReturnType<
        typeof useRevisePrivateFundInvestmentBaseline
      >,
    );
    vi.mocked(usePrivateFundInvestmentPostEvents).mockReturnValue(
      queryResult([]) as unknown as ReturnType<typeof usePrivateFundInvestmentPostEvents>,
    );
    vi.mocked(usePrivateFundInvestmentPostRules).mockReturnValue(
      queryResult([]) as unknown as ReturnType<typeof usePrivateFundInvestmentPostRules>,
    );
    vi.mocked(useExtractPrivateFundInvestmentPostEvent).mockReturnValue(
      mutationResult() as unknown as ReturnType<typeof useExtractPrivateFundInvestmentPostEvent>,
    );
    vi.mocked(useUpdatePrivateFundInvestmentPostRule).mockReturnValue(
      mutationResult() as unknown as ReturnType<typeof useUpdatePrivateFundInvestmentPostRule>,
    );
    vi.mocked(useUpdatePrivateFundInvestmentPostAlert).mockReturnValue(
      mutationResult() as unknown as ReturnType<typeof useUpdatePrivateFundInvestmentPostAlert>,
    );
    vi.mocked(useCreatePrivateFundInvestmentPostJudgment).mockReturnValue(
      mutationResult() as unknown as ReturnType<typeof useCreatePrivateFundInvestmentPostJudgment>,
    );
    vi.mocked(usePrivateFundInvestmentDailySettings).mockReturnValue(
      queryResult(null) as unknown as ReturnType<typeof usePrivateFundInvestmentDailySettings>,
    );
    vi.mocked(usePrivateFundInvestmentDailySnapshots).mockReturnValue(
      queryResult({ snapshots: [], summary: null }) as unknown as ReturnType<
        typeof usePrivateFundInvestmentDailySnapshots
      >,
    );
    vi.mocked(useLatestPrivateFundInvestmentDailySnapshot).mockReturnValue(
      queryResult(null) as unknown as ReturnType<
        typeof useLatestPrivateFundInvestmentDailySnapshot
      >,
    );
    vi.mocked(usePrivateFundInvestmentMetricLinks).mockReturnValue(
      queryResult({
        datasetId: "sungrow",
        baselineVersionId: "",
        baselineVersionNo: 0,
        links: [],
        summary: { metricCount: 0, linkedCount: 0, awaitingCount: 0, alertCount: 0 },
      }) as unknown as ReturnType<typeof usePrivateFundInvestmentMetricLinks>,
    );
    vi.mocked(useUpdatePrivateFundInvestmentDailySettings).mockReturnValue(
      mutationResult() as unknown as ReturnType<typeof useUpdatePrivateFundInvestmentDailySettings>,
    );
    vi.mocked(useSyncPrivateFundInvestmentDailySnapshot).mockReturnValue(
      mutationResult() as unknown as ReturnType<typeof useSyncPrivateFundInvestmentDailySnapshot>,
    );
  });

  it("shows an automatically resolved target without asking for duplicate entry", () => {
    vi.mocked(usePrivateFundInvestmentTarget).mockReturnValue(
      queryResult({
        ...target,
        securityCode: "300274.SZ",
        metadata: { identity_auto_created: true },
      }) as unknown as ReturnType<typeof usePrivateFundInvestmentTarget>,
    );

    renderWorkbench();

    expect(screen.getByText("已从项目资料自动识别")).toBeInTheDocument();
    expect(screen.getByText("阳光电源")).toBeInTheDocument();
    expect(screen.getByText("300274.SZ")).toBeInTheDocument();
    expect(screen.queryByRole("textbox", { name: "股票名称" })).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "重新解析" })).toBeEnabled();
  });

  it("edits the tracked security and can reparse existing sources", async () => {
    renderWorkbench();

    expect(screen.getAllByTestId("investment-decision-slot")).toHaveLength(5);
    expect(screen.getAllByText("资料未识别，可留空；上传更多资料后重新解析。")).toHaveLength(4);
    expect(screen.getByRole("tab", { name: /投后跟踪/ })).toBeDisabled();
    expect(screen.getByText("阳光电源")).toBeInTheDocument();
    expect(screen.getAllByText("扣非净利润").length).toBeGreaterThan(0);
    expect(screen.queryByText("financial_metric.adjusted_net_profit")).toBeNull();
    expect(screen.getByText("2025年报.pdf · p.42")).toBeInTheDocument();
    expect(screen.getByText("扣除非经常性损益后的净利润为5.50亿元。")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "编辑" }));
    fireEvent.change(screen.getByLabelText("股票代码"), { target: { value: "300274.SZ" } });
    fireEvent.click(screen.getByRole("button", { name: "保存" }));

    await waitFor(() =>
      expect(targetMutateAsync).toHaveBeenCalledWith({
        securityName: "阳光电源",
        securityCode: "300274.SZ",
        market: "A股",
        exchange: "SZSE",
        currency: "CNY",
        metadata: {},
        status: "draft",
      }),
    );

    fireEvent.click(screen.getByRole("button", { name: "重新解析" }));
    expect(extractMutate).toHaveBeenCalledOnce();
  });

  it("marks a one-of-five parse as incomplete instead of successful", () => {
    vi.mocked(useExtractPrivateFundInvestmentCandidates).mockReturnValue(
      mutationResult({
        mutate: extractMutate,
        data: {
          candidates: [candidate],
          summary: {
            status: "partial",
            recognized_category_count: 1,
            required_category_count: 5,
            raw_candidate_count: 12,
            candidate_count: 1,
          },
        },
      }) as unknown as ReturnType<typeof useExtractPrivateFundInvestmentCandidates>,
    );

    renderWorkbench();

    expect(
      screen.getByText("本次只识别出 1/5 类字段，结果未完整；可补充资料后重新解析。"),
    ).toBeInTheDocument();
  });

  it("keeps all five slots visible when the only candidate was rejected", () => {
    vi.mocked(usePrivateFundInvestmentCandidates).mockReturnValue(
      queryResult([{ ...candidate, status: "rejected" }]) as unknown as ReturnType<
        typeof usePrivateFundInvestmentCandidates
      >,
    );

    renderWorkbench();

    expect(screen.getAllByTestId("investment-decision-slot")).toHaveLength(5);
    expect(screen.getAllByText("资料未识别，可留空；上传更多资料后重新解析。")).toHaveLength(5);
    expect(screen.queryByText("550,000,000元")).toBeNull();
  });

  it("puts confirmed valuation first, then other parsed fields, then empty slots", () => {
    const valuationCandidate: PrivateFundInvestmentCandidate = {
      ...candidate,
      candidateId: "candidate-target-price",
      category: "valuation_assumption",
      fieldKey: "valuation_assumption.target_price",
      fieldName: "目标价",
      valueType: "money",
      valueNumeric: 121,
      unit: "元/股",
      status: "verified",
    };
    const pendingFinancialCandidate: PrivateFundInvestmentCandidate = {
      ...candidate,
      status: "pending_confirmation",
    };
    vi.mocked(usePrivateFundInvestmentCandidates).mockReturnValue(
      queryResult([pendingFinancialCandidate, valuationCandidate]) as unknown as ReturnType<
        typeof usePrivateFundInvestmentCandidates
      >,
    );

    renderWorkbench();

    const slots = screen.getAllByTestId("investment-decision-slot");
    expect(within(slots[0]).getByText("估值与目标价")).toBeInTheDocument();
    expect(within(slots[0]).getByText("已确认")).toBeInTheDocument();
    expect(within(slots[1]).getByText("关键财务指标")).toBeInTheDocument();
    expect(within(slots[2]).getByText("核心投资逻辑")).toBeInTheDocument();
    expect(within(slots[2]).getByText("待识别")).toBeInTheDocument();
  });

  it("selects verified fields and confirms baseline V1", async () => {
    renderWorkbench();

    fireEvent.click(screen.getByLabelText("将 扣非净利润 纳入投前基准"));
    fireEvent.change(screen.getByLabelText("确认说明（可选）"), {
      target: { value: "首次投前确认" },
    });
    fireEvent.click(screen.getByRole("button", { name: "生成基准 V1" }));

    await waitFor(() =>
      expect(baselineMutateAsync).toHaveBeenCalledWith({
        candidateIds: ["candidate-profit"],
        changeReason: "首次投前确认",
      }),
    );
  });

  it("edits, verifies, and rejects an extracted candidate", async () => {
    vi.mocked(usePrivateFundInvestmentCandidates).mockReturnValue(
      queryResult([{ ...candidate, status: "pending_confirmation" }]) as unknown as ReturnType<
        typeof usePrivateFundInvestmentCandidates
      >,
    );
    renderWorkbench();

    fireEvent.click(screen.getByRole("button", { name: "编辑字段 扣非净利润" }));
    fireEvent.change(screen.getByLabelText("扣非净利润 字段值"), {
      target: { value: "484000000" },
    });
    fireEvent.click(screen.getAllByRole("button", { name: "保存" }).at(-1)!);
    await waitFor(() =>
      expect(candidateMutateAsync).toHaveBeenCalledWith({
        candidateId: "candidate-profit",
        input: expect.objectContaining({
          valueNumeric: 484000000,
          status: "pending_confirmation",
        }),
      }),
    );

    fireEvent.click(screen.getByRole("button", { name: "确认字段 扣非净利润" }));
    await waitFor(() =>
      expect(candidateMutateAsync).toHaveBeenCalledWith({
        candidateId: "candidate-profit",
        input: { status: "verified" },
      }),
    );

    fireEvent.click(screen.getByRole("button", { name: "驳回字段 扣非净利润" }));
    await waitFor(() =>
      expect(candidateMutateAsync).toHaveBeenCalledWith({
        candidateId: "candidate-profit",
        input: { status: "rejected" },
      }),
    );
  });

  it("edits a text candidate without clearing the submitted text", async () => {
    const riskCandidate: PrivateFundInvestmentCandidate = {
      ...candidate,
      candidateId: "candidate-risk",
      category: "risk",
      fieldKey: "risk.raw_material_cost",
      fieldName: "原材料成本风险",
      valueType: "text",
      valueNumeric: null,
      valueText: "原材料价格上涨可能压低毛利率。",
      unit: null,
      currency: null,
      status: "pending_confirmation",
    };
    vi.mocked(usePrivateFundInvestmentCandidates).mockReturnValue(
      queryResult([riskCandidate]) as unknown as ReturnType<
        typeof usePrivateFundInvestmentCandidates
      >,
    );
    renderWorkbench();

    fireEvent.click(screen.getByRole("button", { name: "编辑字段 原材料成本风险" }));
    fireEvent.change(screen.getByLabelText("原材料成本风险 字段值"), {
      target: { value: "若原材料价格持续上涨，盈利能力可能承压。" },
    });
    fireEvent.click(screen.getAllByRole("button", { name: "保存" }).at(-1)!);

    await waitFor(() => expect(candidateMutateAsync).toHaveBeenCalledOnce());
    const request = candidateMutateAsync.mock.calls[0][0];
    expect(request.input.valueText).toBe("若原材料价格持续上涨，盈利能力可能承压。");
    expect(request.input).not.toHaveProperty("valueNumeric");
  });

  it("defaults to post-investment when a baseline exists and keeps its full snapshot read-only", () => {
    vi.mocked(usePrivateFundInvestmentCandidates).mockReturnValue(
      queryResult([candidate]) as unknown as ReturnType<typeof usePrivateFundInvestmentCandidates>,
    );
    vi.mocked(useCurrentPrivateFundInvestmentBaseline).mockReturnValue(
      queryResult({
        ...baseline,
        fields: [
          { ...candidate, candidateId: "candidate-profit-q1", reportPeriod: "2025Q1" },
          { ...candidate, candidateId: "candidate-profit-q2", reportPeriod: "2025Q2" },
        ],
      }) as unknown as ReturnType<typeof useCurrentPrivateFundInvestmentBaseline>,
    );
    renderWorkbench();

    const preTab = screen.getByRole("tab", { name: /投前基准/ });
    const postTab = screen.getByRole("tab", { name: /投后跟踪/ });
    expect(postTab).toHaveAttribute("aria-selected", "true");
    expect(screen.getByRole("heading", { name: "投后跟踪" })).toBeInTheDocument();

    fireEvent.click(preTab);

    expect(preTab).toHaveAttribute("aria-selected", "true");
    expect(screen.getAllByTestId("investment-decision-slot")).toHaveLength(5);
    expect(screen.getAllByText("资料未识别，可留空；上传更多资料后重新解析。")).toHaveLength(4);
    expect(screen.getByRole("button", { name: "重新解析" })).toBeInTheDocument();
    expect(screen.getAllByText("首次确认").length).toBeGreaterThan(0);
    expect(screen.getByText("2025Q1 · 合并口径")).toBeInTheDocument();
    expect(screen.getByText("2025Q2 · 合并口径")).toBeInTheDocument();
    expect(screen.queryByText("financial_metric.adjusted_net_profit")).toBeNull();
    expect(screen.getByText(/该版本已固化为只读快照/)).toBeInTheDocument();
    expect(screen.getByText(/候选结果不会覆盖已确认基准/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "生成基准 V1" })).toBeNull();
    expect(screen.queryByRole("checkbox", { name: /纳入投前基准/ })).toBeNull();
    expect(screen.queryByRole("button", { name: /编辑字段/ })).toBeNull();
    expect(screen.queryByRole("button", { name: /驳回字段/ })).toBeNull();
  });

  it("creates V2 from the read-only baseline with a required reason and visible diff", async () => {
    const versionedBaseline: PrivateFundInvestmentBaseline = {
      ...baseline,
      fields: [{ ...candidate, baselineFieldId: "baseline-field-profit" }],
    };
    vi.mocked(useCurrentPrivateFundInvestmentBaseline).mockReturnValue(
      queryResult(versionedBaseline) as unknown as ReturnType<
        typeof useCurrentPrivateFundInvestmentBaseline
      >,
    );
    vi.mocked(usePrivateFundInvestmentBaselines).mockReturnValue(
      queryResult([versionedBaseline]) as unknown as ReturnType<
        typeof usePrivateFundInvestmentBaselines
      >,
    );

    renderWorkbench();
    fireEvent.click(screen.getByRole("tab", { name: /投前基准/ }));

    expect(screen.getByText(/该版本已固化为只读快照/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "调整基准 / 创建 V2" }));

    expect(screen.getByRole("heading", { name: /V1.*V2/ })).toBeInTheDocument();
    expect(screen.getByDisplayValue("550000000")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "创建基准 V2" })).toBeDisabled();
    expect(screen.getByText("尚未修改任何字段，无法创建新版本。")).toBeInTheDocument();

    fireEvent.change(screen.getByLabelText("编辑 扣非净利润 的值"), {
      target: { value: "" },
    });
    expect(
      screen.getByText("每个基准字段都必须保留有效值，不能以空值创建新版本。"),
    ).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "创建基准 V2" })).toBeDisabled();

    fireEvent.change(screen.getByLabelText("编辑 扣非净利润 的值"), {
      target: { value: "484000000" },
    });
    fireEvent.change(screen.getByLabelText("调整原因（必填）"), {
      target: { value: "根据最新年报下调盈利基准" },
    });

    const diff = screen.getByTestId("baseline-revision-diff");
    expect(within(diff).getByText("550,000,000元")).toBeInTheDocument();
    expect(within(diff).getByText("484,000,000元")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "创建基准 V2" }));

    await waitFor(() =>
      expect(reviseBaselineMutateAsync).toHaveBeenCalledWith({
        baseBaselineVersionId: "baseline-v1",
        changeReason: "根据最新年报下调盈利基准",
        fieldUpdates: [
          {
            baselineFieldId: "baseline-field-profit",
            valueNumeric: 484000000,
          },
        ],
      }),
    );
  });

  it("does not publish a text baseline field after its value is cleared", () => {
    const logicCandidate: PrivateFundInvestmentCandidate = {
      ...candidate,
      candidateId: "candidate-logic",
      baselineFieldId: "baseline-field-logic",
      category: "investment_logic",
      fieldKey: "investment_logic.core",
      fieldName: "Investment thesis",
      valueType: "text",
      valueNumeric: null,
      valueText: "渠道扩张推动收入与利润增长。",
      unit: null,
      currency: null,
    };
    vi.mocked(useCurrentPrivateFundInvestmentBaseline).mockReturnValue(
      queryResult({ ...baseline, fields: [logicCandidate] }) as unknown as ReturnType<
        typeof useCurrentPrivateFundInvestmentBaseline
      >,
    );

    renderWorkbench();
    fireEvent.click(screen.getByRole("tab", { name: /投前基准/ }));
    fireEvent.click(screen.getByRole("button", { name: "调整基准 / 创建 V2" }));
    fireEvent.change(screen.getByLabelText("编辑 投资逻辑 的值"), {
      target: { value: "   " },
    });
    fireEvent.change(screen.getByLabelText("调整原因（必填）"), {
      target: { value: "重新评估逻辑" },
    });

    expect(
      screen.getByText("每个基准字段都必须保留有效值，不能以空值创建新版本。"),
    ).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "创建基准 V2" })).toBeDisabled();
    expect(reviseBaselineMutateAsync).not.toHaveBeenCalled();
  });

  it("does not fall back to a candidate id when a baseline field id is missing", () => {
    vi.mocked(useCurrentPrivateFundInvestmentBaseline).mockReturnValue(
      queryResult(baseline) as unknown as ReturnType<
        typeof useCurrentPrivateFundInvestmentBaseline
      >,
    );

    renderWorkbench();
    fireEvent.click(screen.getByRole("tab", { name: /投前基准/ }));
    fireEvent.click(screen.getByRole("button", { name: "调整基准 / 创建 V2" }));
    fireEvent.change(screen.getByLabelText("编辑 扣非净利润 的值"), {
      target: { value: "484000000" },
    });
    fireEvent.change(screen.getByLabelText("调整原因（必填）"), {
      target: { value: "更新盈利预期" },
    });

    expect(screen.getByText("基准字段标识缺失，请刷新页面后重试。")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "创建基准 V2" })).toBeDisabled();
    expect(reviseBaselineMutateAsync).not.toHaveBeenCalled();
  });

  it("edits a legacy numeric-typed field as text when only valueText is populated", async () => {
    const legacyTextCandidate: PrivateFundInvestmentCandidate = {
      ...candidate,
      baselineFieldId: "baseline-field-legacy-profit",
      valueType: "money",
      valueNumeric: null,
      valueText: "盈利目标以管理层最新指引为准。",
    };
    vi.mocked(useCurrentPrivateFundInvestmentBaseline).mockReturnValue(
      queryResult({ ...baseline, fields: [legacyTextCandidate] }) as unknown as ReturnType<
        typeof useCurrentPrivateFundInvestmentBaseline
      >,
    );

    renderWorkbench();
    fireEvent.click(screen.getByRole("tab", { name: /投前基准/ }));
    fireEvent.click(screen.getByRole("button", { name: "调整基准 / 创建 V2" }));

    const valueEditor = screen.getByDisplayValue("盈利目标以管理层最新指引为准。");
    expect(valueEditor.tagName).toBe("TEXTAREA");
    expect(screen.queryByText("每个基准字段都必须保留有效值，不能以空值创建新版本。")).toBeNull();

    fireEvent.change(valueEditor, { target: { value: "盈利目标下调至最新指引区间。" } });
    fireEvent.change(screen.getByLabelText("调整原因（必填）"), {
      target: { value: "兼容旧字段并更新文字判断" },
    });
    fireEvent.click(screen.getByRole("button", { name: "创建基准 V2" }));

    await waitFor(() =>
      expect(reviseBaselineMutateAsync).toHaveBeenCalledWith({
        baseBaselineVersionId: "baseline-v1",
        changeReason: "兼容旧字段并更新文字判断",
        fieldUpdates: [
          {
            baselineFieldId: "baseline-field-legacy-profit",
            valueText: "盈利目标下调至最新指引区间。",
          },
        ],
      }),
    );
  });

  it("shows persisted versions and labels the current baseline", () => {
    const previous = { ...baseline, baselineVersionId: "baseline-v1", versionNo: 1 };
    const current = {
      ...baseline,
      baselineVersionId: "baseline-v2",
      versionNo: 2,
      changeReason: "调整盈利预期",
    };
    vi.mocked(useCurrentPrivateFundInvestmentBaseline).mockReturnValue(
      queryResult(current) as unknown as ReturnType<typeof useCurrentPrivateFundInvestmentBaseline>,
    );
    vi.mocked(usePrivateFundInvestmentBaselines).mockReturnValue(
      queryResult([current, previous]) as unknown as ReturnType<
        typeof usePrivateFundInvestmentBaselines
      >,
    );

    renderWorkbench();
    fireEvent.click(screen.getByRole("tab", { name: /投前基准/ }));
    fireEvent.click(screen.getByText("版本历史"));

    expect(screen.getByText("共 2 个版本")).toBeInTheDocument();
    expect(screen.getByText("当前版本")).toBeInTheDocument();
    expect(screen.getAllByText("V1").length).toBeGreaterThan(0);
    expect(screen.getAllByText("V2").length).toBeGreaterThan(0);
  });

  it("renders a specific stale-version message for a 409 revision conflict", () => {
    vi.mocked(useCurrentPrivateFundInvestmentBaseline).mockReturnValue(
      queryResult(baseline) as unknown as ReturnType<
        typeof useCurrentPrivateFundInvestmentBaseline
      >,
    );
    vi.mocked(useRevisePrivateFundInvestmentBaseline).mockReturnValue(
      mutationResult({
        error: new PrivateFundInvestmentApiError("baseline changed", 409, "stale_baseline_version"),
        isError: true,
        mutateAsync: reviseBaselineMutateAsync,
      }) as unknown as ReturnType<typeof useRevisePrivateFundInvestmentBaseline>,
    );

    renderWorkbench();
    fireEvent.click(screen.getByRole("tab", { name: /投前基准/ }));

    expect(
      screen.getByText(/当前基准已被其他操作更新.*请基于最新版本重新开始/),
    ).toBeInTheDocument();
  });

  it("keeps a non-stale 409 error specific instead of labeling it as stale", () => {
    vi.mocked(useCurrentPrivateFundInvestmentBaseline).mockReturnValue(
      queryResult(baseline) as unknown as ReturnType<
        typeof useCurrentPrivateFundInvestmentBaseline
      >,
    );
    vi.mocked(useRevisePrivateFundInvestmentBaseline).mockReturnValue(
      mutationResult({
        error: new PrivateFundInvestmentApiError(
          "investment tracking target is not active",
          409,
          "investment_target_not_active",
        ),
        isError: true,
        mutateAsync: reviseBaselineMutateAsync,
      }) as unknown as ReturnType<typeof useRevisePrivateFundInvestmentBaseline>,
    );

    renderWorkbench();
    fireEvent.click(screen.getByRole("tab", { name: /投前基准/ }));

    expect(screen.getByText("investment tracking target is not active")).toBeInTheDocument();
    expect(screen.queryByText(/当前基准已被其他操作更新/)).toBeNull();
  });

  it("maps the explicit no-change conflict code to the localized no-change hint", () => {
    vi.mocked(useCurrentPrivateFundInvestmentBaseline).mockReturnValue(
      queryResult(baseline) as unknown as ReturnType<
        typeof useCurrentPrivateFundInvestmentBaseline
      >,
    );
    vi.mocked(useRevisePrivateFundInvestmentBaseline).mockReturnValue(
      mutationResult({
        error: new PrivateFundInvestmentApiError(
          "baseline revision does not change any fields",
          409,
          "baseline_revision_no_changes",
        ),
        isError: true,
        mutateAsync: reviseBaselineMutateAsync,
      }) as unknown as ReturnType<typeof useRevisePrivateFundInvestmentBaseline>,
    );

    renderWorkbench();
    fireEvent.click(screen.getByRole("tab", { name: /投前基准/ }));

    expect(screen.getByText("尚未修改任何字段，无法创建新版本。")).toBeInTheDocument();
    expect(screen.queryByText(/当前基准已被其他操作更新/)).toBeNull();
  });

  it("reinitializes the default stage when switching to a project with a baseline", async () => {
    vi.mocked(useCurrentPrivateFundInvestmentBaseline).mockImplementation(
      (datasetId) =>
        queryResult(datasetId === "second-project" ? baseline : null) as unknown as ReturnType<
          typeof useCurrentPrivateFundInvestmentBaseline
        >,
    );
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    const view = render(
      <QueryClientProvider client={client}>
        <PrivateFundPrePostWorkbench datasetId="first-project" />
      </QueryClientProvider>,
    );

    expect(screen.getByRole("tab", { name: "投前基准" })).toHaveAttribute("aria-selected", "true");

    view.rerender(
      <QueryClientProvider client={client}>
        <PrivateFundPrePostWorkbench datasetId="second-project" />
      </QueryClientProvider>,
    );

    await waitFor(() =>
      expect(screen.getByRole("tab", { name: /投后跟踪/ })).toHaveAttribute(
        "aria-selected",
        "true",
      ),
    );
  });

  it("asks for confirmation only when automatic target resolution is unavailable", () => {
    vi.mocked(usePrivateFundInvestmentTarget).mockReturnValue(
      queryResult(null) as unknown as ReturnType<typeof usePrivateFundInvestmentTarget>,
    );
    vi.mocked(usePrivateFundInvestmentCandidates).mockReturnValue(
      queryResult([]) as unknown as ReturnType<typeof usePrivateFundInvestmentCandidates>,
    );

    renderWorkbench();

    expect(
      screen.getByText("系统未能从项目和资料中完整识别标的，请确认股票名称和代码后继续。"),
    ).toBeInTheDocument();
    for (const button of screen.getAllByRole("button", { name: "解析现有资料" })) {
      expect(button).toBeDisabled();
    }
  });

  it("keeps a candidate update error visible after the request settles", () => {
    vi.mocked(useUpdatePrivateFundInvestmentCandidate).mockReturnValue(
      mutationResult({
        error: new Error("字段更新失败"),
        isError: true,
        variables: { candidateId: "candidate-profit", input: { status: "verified" } },
      }) as unknown as ReturnType<typeof useUpdatePrivateFundInvestmentCandidate>,
    );

    renderWorkbench();

    expect(screen.getByText("字段更新失败")).toBeInTheDocument();
  });
});
