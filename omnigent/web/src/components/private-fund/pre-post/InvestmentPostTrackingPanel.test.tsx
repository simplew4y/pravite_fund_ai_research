import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import {
  useLatestPrivateFundInvestmentDailySnapshot,
  useCreatePrivateFundInvestmentPostJudgment,
  useExtractPrivateFundInvestmentPostEvent,
  usePrivateFundInvestmentDailySettings,
  usePrivateFundInvestmentDailySnapshots,
  usePrivateFundInvestmentMetricLinks,
  usePrivateFundInvestmentPostEvents,
  usePrivateFundInvestmentPostRules,
  useSyncPrivateFundInvestmentDailySnapshot,
  useUpdatePrivateFundInvestmentDailySettings,
  useUpdatePrivateFundInvestmentPostAlert,
  useUpdatePrivateFundInvestmentPostRule,
} from "@/hooks/usePrivateFundInvestmentTracking";
import { usePrivateFundValuationTracking } from "@/hooks/usePrivateFundProjects";
import type {
  PrivateFundInvestmentBaseline,
  PrivateFundInvestmentDailySettings,
  PrivateFundInvestmentDailySnapshot,
  PrivateFundInvestmentPostEvent,
} from "@/lib/privateFundInvestmentApi";
import { InvestmentPostTrackingPanel } from "./InvestmentPostTrackingPanel";

vi.mock("@/hooks/usePrivateFundInvestmentTracking", () => ({
  usePrivateFundInvestmentDailySettings: vi.fn(),
  usePrivateFundInvestmentDailySnapshots: vi.fn(),
  usePrivateFundInvestmentMetricLinks: vi.fn(),
  useLatestPrivateFundInvestmentDailySnapshot: vi.fn(),
  useUpdatePrivateFundInvestmentDailySettings: vi.fn(),
  useSyncPrivateFundInvestmentDailySnapshot: vi.fn(),
  usePrivateFundInvestmentPostEvents: vi.fn(),
  usePrivateFundInvestmentPostRules: vi.fn(),
  useExtractPrivateFundInvestmentPostEvent: vi.fn(),
  useUpdatePrivateFundInvestmentPostRule: vi.fn(),
  useUpdatePrivateFundInvestmentPostAlert: vi.fn(),
  useCreatePrivateFundInvestmentPostJudgment: vi.fn(),
}));

vi.mock("@/hooks/usePrivateFundProjects", () => ({
  usePrivateFundValuationTracking: vi.fn(),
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

const baseline: PrivateFundInvestmentBaseline = {
  baselineVersionId: "baseline-v1",
  datasetId: "sungrow",
  versionNo: 1,
  status: "confirmed",
  changeReason: "首次确认",
  confirmedAt: "2026-08-20T10:00:00Z",
  fields: [
    {
      candidateId: "candidate-profit",
      baselineFieldId: "baseline-field-profit",
      datasetId: "sungrow",
      category: "financial",
      fieldKey: "financial_metric.adjusted_net_profit",
      fieldName: "扣非净利润",
      valueType: "money",
      valueNumeric: 5.5,
      valueText: null,
      unit: "亿元",
      currency: "CNY",
      reportPeriod: "FY2025",
      scope: "consolidated",
      status: "verified",
      confidence: 0.96,
      evidence: [],
      metadata: {},
    },
  ],
};

const latestEvent: PrivateFundInvestmentPostEvent = {
  eventId: "event-latest",
  datasetId: "sungrow",
  baselineVersionId: "baseline-v1",
  eventType: "financial_report",
  title: "2025年报更新",
  reportPeriod: "FY2025",
  sourceDocumentIds: ["doc-latest"],
  status: "pending_review",
  summary: "最新年报已形成投后对比。",
  createdAt: "2026-08-24T12:00:00Z",
  observations: [
    {
      observationId: "observation-profit",
      category: "financial",
      fieldKey: "financial_metric.adjusted_net_profit",
      name: "扣非净利润",
      valueType: "money",
      valueNumeric: 4.84,
      valueText: null,
      unit: "亿元",
      currency: "CNY",
      period: "FY2025",
      scope: "consolidated",
      evidence: [
        {
          documentId: "doc-latest",
          documentName: "2025年报.pdf",
          pageNumber: 42,
          sourceText: "扣非净利润为4.84亿元。",
        },
      ],
      baselineFieldId: "baseline-field-profit",
      baselineValueNumeric: 5.5,
      absoluteDeviation: -0.66,
      relativeDeviation: -0.12,
      comparisonStatus: "comparable",
    },
  ],
  alerts: [
    {
      alertId: "alert-profit",
      eventId: "event-latest",
      observationId: "observation-profit",
      priority: "high",
      status: "new",
      title: "扣非净利润触发投后预警",
      summary: "最新值较投前基准下降12%。",
    },
  ],
  judgment: null,
};

const historyEvent: PrivateFundInvestmentPostEvent = {
  ...latestEvent,
  eventId: "event-history",
  title: "2025年三季报更新",
  reportPeriod: "Q3 2025",
  createdAt: "2026-07-20T12:00:00Z",
  summary: "历史事件内容",
  observations: [
    {
      ...latestEvent.observations[0],
      observationId: "observation-history",
      valueNumeric: 5.1,
      evidence: [
        {
          documentId: "doc-history",
          documentName: "2025年三季报.pdf",
          pageNumber: 18,
          sourceText: "历史事件原文证据。",
        },
      ],
    },
  ],
  alerts: [],
};

const dailySettings: PrivateFundInvestmentDailySettings = {
  datasetId: "sungrow",
  enabled: true,
  appliesToFutureSnapshots: true,
  buyCost: 72.5,
  positionQuantity: 1000,
  investedAmount: null,
  targetPrice: 110,
  dailyChangeThresholdPct: 5,
  costDrawdownThresholdPct: 10,
  maxDrawdownThresholdPct: 15,
  lastSyncAttemptAt: "2026-08-21T12:00:00Z",
  lastSyncStatus: "completed",
};

const latestDailySnapshot: PrivateFundInvestmentDailySnapshot = {
  snapshotId: "daily-2026-08-21",
  datasetId: "sungrow",
  tradeDate: "2026-08-21",
  close: 86.4,
  previousClose: 84.2,
  changePct: 2.61,
  buyCost: 72.5,
  positionQuantity: 1000,
  investedAmount: 72500,
  targetPrice: 110,
  dailyChangeThresholdPct: 5,
  costDrawdownThresholdPct: 10,
  maxDrawdownThresholdPct: 15,
  marketValue: 86400,
  unrealizedPnl: 13900,
  positionReturnPct: 19.17,
  targetGapPct: 27.31,
  costDrawdownPct: 0,
  maxDrawdownPct: 6.4,
  status: "warning",
  alerts: [
    {
      alertType: "max_drawdown",
      severity: "warning",
      title: "最大回撤接近阈值",
      message: "最大回撤为 6.4%。",
      actualValue: 6.4,
      threshold: 8,
    },
  ],
  currency: "CNY",
  source: "ifind",
  syncedAt: "2026-08-21T12:00:00Z",
};

function queryResult<T>(data: T) {
  return { data, isLoading: false, error: null };
}

function mutationResult(overrides: Record<string, unknown> = {}) {
  return {
    isPending: false,
    isSuccess: false,
    isError: false,
    error: null,
    data: undefined,
    variables: undefined,
    reset: vi.fn(),
    mutate: vi.fn(),
    mutateAsync: vi.fn(),
    ...overrides,
  };
}

describe("InvestmentPostTrackingPanel", () => {
  const extractMutate = vi.fn();
  const ruleMutateAsync = vi.fn();
  const alertMutate = vi.fn();
  const judgmentMutateAsync = vi.fn();
  const dailySettingsMutateAsync = vi.fn();
  const dailySyncMutate = vi.fn();

  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(usePrivateFundValuationTracking).mockReturnValue(
      queryResult(undefined) as unknown as ReturnType<typeof usePrivateFundValuationTracking>,
    );
    ruleMutateAsync.mockResolvedValue({
      ruleId: "rule-profit",
      datasetId: "sungrow",
      baselineFieldId: "baseline-field-profit",
      comparisonMode: "relative_drop",
      thresholdNumeric: 10,
      severity: "high",
      active: true,
    });
    judgmentMutateAsync.mockResolvedValue({ event: latestEvent, baseline: null });
    dailySettingsMutateAsync.mockResolvedValue(dailySettings);
    vi.mocked(usePrivateFundInvestmentDailySettings).mockReturnValue(
      queryResult(dailySettings) as unknown as ReturnType<
        typeof usePrivateFundInvestmentDailySettings
      >,
    );
    vi.mocked(usePrivateFundInvestmentDailySnapshots).mockReturnValue(
      queryResult({
        snapshots: [latestDailySnapshot],
        summary: { count: 1 },
      }) as unknown as ReturnType<typeof usePrivateFundInvestmentDailySnapshots>,
    );
    vi.mocked(useLatestPrivateFundInvestmentDailySnapshot).mockReturnValue(
      queryResult(latestDailySnapshot) as unknown as ReturnType<
        typeof useLatestPrivateFundInvestmentDailySnapshot
      >,
    );
    vi.mocked(usePrivateFundInvestmentMetricLinks).mockReturnValue(
      queryResult({
        datasetId: "sungrow",
        baselineVersionId: "baseline-v1",
        baselineVersionNo: 1,
        links: [],
        summary: { metricCount: 0, linkedCount: 0, awaitingCount: 0, alertCount: 0 },
      }) as unknown as ReturnType<typeof usePrivateFundInvestmentMetricLinks>,
    );
    vi.mocked(useUpdatePrivateFundInvestmentDailySettings).mockReturnValue(
      mutationResult({ mutateAsync: dailySettingsMutateAsync }) as unknown as ReturnType<
        typeof useUpdatePrivateFundInvestmentDailySettings
      >,
    );
    vi.mocked(useSyncPrivateFundInvestmentDailySnapshot).mockReturnValue(
      mutationResult({ mutate: dailySyncMutate }) as unknown as ReturnType<
        typeof useSyncPrivateFundInvestmentDailySnapshot
      >,
    );
    vi.mocked(usePrivateFundInvestmentPostEvents).mockReturnValue(
      queryResult([latestEvent, historyEvent]) as unknown as ReturnType<
        typeof usePrivateFundInvestmentPostEvents
      >,
    );
    vi.mocked(usePrivateFundInvestmentPostRules).mockReturnValue(
      queryResult([]) as unknown as ReturnType<typeof usePrivateFundInvestmentPostRules>,
    );
    vi.mocked(useExtractPrivateFundInvestmentPostEvent).mockReturnValue(
      mutationResult({ mutate: extractMutate }) as unknown as ReturnType<
        typeof useExtractPrivateFundInvestmentPostEvent
      >,
    );
    vi.mocked(useUpdatePrivateFundInvestmentPostRule).mockReturnValue(
      mutationResult({ mutateAsync: ruleMutateAsync }) as unknown as ReturnType<
        typeof useUpdatePrivateFundInvestmentPostRule
      >,
    );
    vi.mocked(useUpdatePrivateFundInvestmentPostAlert).mockReturnValue(
      mutationResult({ mutate: alertMutate }) as unknown as ReturnType<
        typeof useUpdatePrivateFundInvestmentPostAlert
      >,
    );
    vi.mocked(useCreatePrivateFundInvestmentPostJudgment).mockReturnValue(
      mutationResult({ mutateAsync: judgmentMutateAsync }) as unknown as ReturnType<
        typeof useCreatePrivateFundInvestmentPostJudgment
      >,
    );
  });

  it("shows the pre-to-post metric linkage before the daily and event views", () => {
    const extraGroups = ["operating", "risk", "thesis", "other", "valuation", "risk"] as const;
    const primaryLink = {
      linkId: "link-fair-value",
      baselineVersionId: "baseline-v1",
      parentBaselineFieldId: "baseline-field-valuation",
      category: "valuation_assumption",
      group: "valuation" as const,
      metricKey: "valuation_assumption.fair_value_per_share",
      trackingKey: "valuation_assumption.fair_value_per_share",
      name: "DCF每股合理价值",
      baselineValue: 107.32,
      latestValue: 111.5,
      absoluteDeviation: 4.18,
      relativeDeviation: 0.0389,
      unit: "元/股",
      currency: "CNY",
      role: "primary",
      comparison: "",
      cadence: "daily",
      sourceType: "market_price",
      latestPeriod: "2026-08-24",
      latestSource: "ifind",
      status: "above_reference",
      ruleActive: true,
      topLevel: true,
    };
    vi.mocked(usePrivateFundInvestmentMetricLinks).mockReturnValue(
      queryResult({
        datasetId: "sungrow",
        baselineVersionId: "baseline-v1",
        baselineVersionNo: 1,
        links: [
          primaryLink,
          ...Array.from({ length: 6 }, (_, index) => ({
            ...primaryLink,
            linkId: `link-extra-${index + 2}`,
            metricKey: `operating.extra_${index + 2}`,
            trackingKey: `operating.extra_${index + 2}`,
            name: index === 5 ? "高优先风险指标" : `补充指标 ${index + 2}`,
            group: extraGroups[index] ?? "other",
            baselineValue: 100 + index,
            latestValue: 101 + index,
            status: index === 5 ? "breached" : "awaiting_update",
            ruleActive: false,
          })),
        ],
        summary: { metricCount: 7, linkedCount: 7, awaitingCount: 0, alertCount: 1 },
      }) as unknown as ReturnType<typeof usePrivateFundInvestmentMetricLinks>,
    );

    render(<InvestmentPostTrackingPanel baseline={baseline} datasetId="sungrow" />);

    expect(screen.getByRole("heading", { name: "投前指标联动" })).toBeInTheDocument();
    expect(screen.queryByRole("columnheader", { name: "投后最新值" })).not.toBeInTheDocument();
    const linkagePanel = screen.getByRole("region", { name: "投前指标联动" });
    expect(within(linkagePanel).getAllByRole("article")).toHaveLength(7);
    expect(screen.getByRole("article", { name: "DCF每股合理价值" })).toBeInTheDocument();
    expect(screen.getByRole("article", { name: "高优先风险指标" })).toBeInTheDocument();
    expect(screen.getAllByText("DCF每股合理价值")).toHaveLength(2);
    expect(screen.getAllByText("107.32元/股")).toHaveLength(2);
    const featuredLatest = screen.getByTestId("investment-featured-latest-value");
    expect(within(featuredLatest).getByText("投后最新值")).toBeInTheDocument();
    expect(within(featuredLatest).getByText("111.5元/股")).toBeInTheDocument();
    expect(screen.getAllByText("111.5元/股")).toHaveLength(2);
    expect(screen.getAllByText("高于参考值")).toHaveLength(2);
    fireEvent.click(screen.getByRole("button", { name: "展开全部 7 项" }));
    expect(within(linkagePanel).getAllByRole("article")).toHaveLength(8);
    fireEvent.click(screen.getByRole("button", { name: "收起至前 6 项" }));
    expect(within(linkagePanel).getAllByRole("article")).toHaveLength(7);
    expect(screen.getByRole("article", { name: "DCF每股合理价值" })).toBeInTheDocument();
    expect(screen.getByRole("article", { name: "高优先风险指标" })).toBeInTheDocument();
  });

  it("overlays valuation scenarios on the daily price history", () => {
    const scenarioSnapshots = Array.from({ length: 8 }, (_, index) => ({
      ...latestDailySnapshot,
      snapshotId: `daily-range-${index}`,
      tradeDate: `2026-08-${String(14 + index).padStart(2, "0")}`,
      close: 80 + index,
    }));
    vi.mocked(usePrivateFundInvestmentDailySnapshots).mockReturnValue(
      queryResult({
        snapshots: scenarioSnapshots,
        summary: { count: scenarioSnapshots.length },
      }) as unknown as ReturnType<typeof usePrivateFundInvestmentDailySnapshots>,
    );
    vi.mocked(usePrivateFundValuationTracking).mockReturnValue(
      queryResult({
        series: [
          {
            metricAnalysis: {
              priceComparison: {
                latestClose: 100,
                latestUpside: 0.2,
                targetPrice: 120,
                targetSource: "DCF!D20",
                currency: "CNY",
                metadata: {
                  upside_to_downside: 2,
                  bvps: { value: 30, period: "2026E", source: "Upload Sheet!T183" },
                  target_scenarios: [
                    {
                      value: 150,
                      scenario: "upside",
                      period: "估值日",
                      source: "DCF!N24",
                      source_cells: ["DCF!H24", "DCF!N24"],
                      latest_upside: 0.5,
                      derivation_label: "敏感性派生",
                      assumption_name: "WACC",
                      assumption_value: 0.067,
                    },
                    {
                      value: 120,
                      scenario: "base",
                      period: "估值日",
                      source: "DCF!N27",
                      source_cells: ["DCF!H27", "DCF!N27"],
                      latest_upside: 0.2,
                      derivation_label: "敏感性派生",
                      assumption_name: "WACC",
                      assumption_value: 0.082,
                    },
                    {
                      value: 75,
                      scenario: "downside",
                      period: "估值日",
                      source: "DCF!N30",
                      source_cells: ["DCF!H30", "DCF!N30"],
                      latest_upside: -0.25,
                      derivation_label: "敏感性派生",
                      assumption_name: "WACC",
                      assumption_value: 0.097,
                    },
                  ],
                },
              },
            },
          },
        ],
      }) as unknown as ReturnType<typeof usePrivateFundValuationTracking>,
    );

    render(<InvestmentPostTrackingPanel baseline={baseline} datasetId="sungrow" />);

    expect(screen.getByText("未来情景")).toBeInTheDocument();
    expect(screen.getByText("2.0 : 1")).toBeInTheDocument();
    expect(screen.getByText("乐观")).toBeInTheDocument();
    expect(screen.getByText("基准")).toBeInTheDocument();
    expect(screen.getByText("悲观")).toBeInTheDocument();
    expect(screen.getAllByText(/敏感性派生/)).toHaveLength(3);
    expect(screen.getByText(/WACC 6.7%/)).toBeInTheDocument();
    expect(screen.getByText(/DCF!H24 \+ DCF!N24/)).toBeInTheDocument();
    expect(screen.getByText(/估值日：/)).toBeInTheDocument();
    expect(screen.getByText("幅度比不代表情景发生概率。")).toBeInTheDocument();
    expect(screen.getByText("BVPS · 2026E")).toBeInTheDocument();
    expect(screen.getByText("Upload Sheet!T183")).toBeInTheDocument();
    expect(screen.getAllByText("P/BV Implied")).toHaveLength(3);
    expect(screen.getByText("5.00x")).toBeInTheDocument();

    expect(screen.getByRole("button", { name: "近 5 日" })).toHaveAttribute("aria-pressed", "true");
    expect(screen.getByText("当前显示 5 / 8 条")).toBeInTheDocument();
    expect(screen.queryByText("2026-08-14")).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "展开更早数据（还有 3 天）" }));

    expect(screen.getByText("当前显示 8 / 8 条")).toBeInTheDocument();
    expect(screen.getByText("2026-08-14")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "收起到近 5 日" })).toHaveAttribute(
      "aria-expanded",
      "true",
    );
  });

  it("shows a friendly message when there are no unprocessed sources", () => {
    vi.mocked(useExtractPrivateFundInvestmentPostEvent).mockReturnValue(
      mutationResult({
        isSuccess: true,
        data: { event: null, summary: { message: "没有尚未处理的投后资料" } },
        mutate: extractMutate,
      }) as unknown as ReturnType<typeof useExtractPrivateFundInvestmentPostEvent>,
    );

    render(<InvestmentPostTrackingPanel baseline={baseline} datasetId="sungrow" />);

    fireEvent.click(screen.getByRole("tab", { name: "资料事件" }));
    expect(
      screen.getByText("没有发现尚未处理的新资料。请先在资料页上传财报、公告或估值模型。"),
    ).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "处理新增投后资料" }));
    expect(extractMutate).toHaveBeenCalledWith({});
  });

  it("renders the latest deviation and keeps historical event details collapsed", async () => {
    render(<InvestmentPostTrackingPanel baseline={baseline} datasetId="sungrow" />);

    fireEvent.click(screen.getByRole("tab", { name: "资料事件" }));
    await waitFor(() => expect(screen.getByText("-0.66亿元 / -12%")).toBeInTheDocument());
    expect(screen.getByText("5.5亿元")).toBeInTheDocument();
    expect(screen.getByText("4.84亿元")).toBeInTheDocument();
    expect(screen.getByText("已对比")).toBeInTheDocument();
    expect(screen.queryByText("历史事件原文证据。")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "确认" }));
    expect(alertMutate).toHaveBeenCalledWith({
      alertId: "alert-profit",
      status: "acknowledged",
    });

    fireEvent.click(screen.getByRole("button", { name: /2025年三季报更新/ }));
    await waitFor(() => expect(screen.getByText("历史事件原文证据。")).toBeInTheDocument());
  });

  it("saves a percentage threshold rule in frontend percentage units", async () => {
    render(<InvestmentPostTrackingPanel baseline={baseline} datasetId="sungrow" />);

    fireEvent.click(screen.getByRole("tab", { name: "资料事件" }));
    fireEvent.change(screen.getByLabelText("扣非净利润 阈值"), {
      target: { value: "10" },
    });
    fireEvent.change(screen.getByLabelText("扣非净利润 预警级别"), {
      target: { value: "high" },
    });
    fireEvent.click(screen.getByRole("button", { name: "保存阈值规则 扣非净利润" }));

    await waitFor(() =>
      expect(ruleMutateAsync).toHaveBeenCalledWith({
        baselineFieldId: "baseline-field-profit",
        input: {
          comparisonMode: "relative_drop",
          thresholdNumeric: 10,
          severity: "high",
          active: true,
        },
      }),
    );

    fireEvent.change(screen.getByLabelText("扣非净利润 比较方式"), {
      target: { value: "absolute_below" },
    });
    fireEvent.change(screen.getByLabelText("扣非净利润 阈值"), {
      target: { value: "-1" },
    });
    fireEvent.click(screen.getByRole("button", { name: "保存阈值规则 扣非净利润" }));
    await waitFor(() =>
      expect(ruleMutateAsync).toHaveBeenLastCalledWith({
        baselineFieldId: "baseline-field-profit",
        input: {
          comparisonMode: "absolute_below",
          thresholdNumeric: -1,
          severity: "high",
          active: true,
        },
      }),
    );
  });

  it("requires an explanation and a selected observation before adjusting the baseline", async () => {
    render(<InvestmentPostTrackingPanel baseline={baseline} datasetId="sungrow" />);

    fireEvent.click(screen.getByRole("tab", { name: "资料事件" }));
    await waitFor(() => expect(screen.getByLabelText("判断说明")).toBeInTheDocument());
    fireEvent.click(screen.getByLabelText("调整基准"));
    fireEvent.change(screen.getByLabelText("判断说明"), {
      target: { value: "根据最新年报下调盈利基准。" },
    });
    expect(screen.getByRole("button", { name: "记录判断" })).toBeDisabled();

    fireEvent.click(screen.getByLabelText("用 扣非净利润 的最新值调整基准"));
    fireEvent.click(screen.getByRole("button", { name: "记录判断" }));

    await waitFor(() =>
      expect(judgmentMutateAsync).toHaveBeenCalledWith({
        eventId: "event-latest",
        input: {
          decision: "adjust_baseline",
          note: "根据最新年报下调盈利基准。",
          replacementObservationIds: ["observation-profit"],
        },
      }),
    );
  });

  it("defaults to daily tracking and shows the latest position snapshot", () => {
    render(<InvestmentPostTrackingPanel baseline={baseline} datasetId="sungrow" />);

    expect(screen.getByRole("tab", { name: "每日追踪" })).toHaveAttribute("aria-selected", "true");
    expect(screen.getAllByText("86.4 CNY").length).toBeGreaterThan(0);
    expect(screen.getAllByText("+2.61%").length).toBeGreaterThan(0);
    expect(screen.getAllByText("+19.17%").length).toBeGreaterThan(0);
    expect(screen.getAllByText("+27.31%").length).toBeGreaterThan(0);
    expect(screen.getByText("最大回撤接近阈值")).toBeInTheDocument();
    expect(screen.getByText(/ifind · 同步于/)).toBeInTheDocument();
    expect(screen.getByText(/自动追踪最近尝试：.*最新交易日已同步/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "处理新增投后资料" })).toBeNull();

    fireEvent.click(screen.getByRole("button", { name: "同步最新交易日" }));
    expect(dailySyncMutate).toHaveBeenCalledOnce();
  });

  it("saves daily position and threshold settings in percentage units", async () => {
    render(<InvestmentPostTrackingPanel baseline={baseline} datasetId="sungrow" />);

    fireEvent.change(screen.getByLabelText("买入成本"), { target: { value: "75" } });
    fireEvent.change(screen.getByLabelText("单日涨跌阈值"), { target: { value: "0" } });
    expect(screen.getByText("价格、数量、金额和已填写的阈值都必须大于 0。")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "保存追踪设置" })).toBeDisabled();

    fireEvent.change(screen.getByLabelText("单日涨跌阈值"), { target: { value: "4" } });
    fireEvent.click(screen.getByRole("button", { name: "保存追踪设置" }));

    await waitFor(() =>
      expect(dailySettingsMutateAsync).toHaveBeenCalledWith({
        enabled: true,
        buyCost: 75,
        positionQuantity: 1000,
        investedAmount: null,
        targetPrice: 110,
        dailyChangeThresholdPct: 4,
        costDrawdownThresholdPct: 10,
        maxDrawdownThresholdPct: 15,
      }),
    );
  });

  it("keeps a non-trading-day sync result as an informational state", () => {
    vi.mocked(useSyncPrivateFundInvestmentDailySnapshot).mockReturnValue(
      mutationResult({
        isSuccess: true,
        data: {
          snapshot: null,
          status: "skipped_non_trading_day",
          summary: { message: "今天不是交易日，无需同步。" },
        },
        mutate: dailySyncMutate,
      }) as unknown as ReturnType<typeof useSyncPrivateFundInvestmentDailySnapshot>,
    );

    render(<InvestmentPostTrackingPanel baseline={baseline} datasetId="sungrow" />);

    expect(screen.getByText("今天不是交易日，无需同步。")).toBeInTheDocument();
  });

  it("renders a useful empty state and keeps an unchanged settings form disabled", () => {
    vi.mocked(usePrivateFundInvestmentDailySnapshots).mockReturnValue(
      queryResult({ snapshots: [], summary: { count: 0 } }) as unknown as ReturnType<
        typeof usePrivateFundInvestmentDailySnapshots
      >,
    );
    vi.mocked(useLatestPrivateFundInvestmentDailySnapshot).mockReturnValue(
      queryResult(null) as unknown as ReturnType<
        typeof useLatestPrivateFundInvestmentDailySnapshot
      >,
    );

    render(<InvestmentPostTrackingPanel baseline={baseline} datasetId="sungrow" />);

    expect(screen.getByRole("heading", { name: "尚无每日追踪记录" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "同步最新交易日" })).toBeEnabled();
    expect(screen.getByRole("button", { name: "保存追踪设置" })).toBeDisabled();
  });

  it("keeps settings read-only when the settings request fails without cached data", () => {
    vi.mocked(usePrivateFundInvestmentDailySettings).mockReturnValue({
      data: undefined,
      isLoading: false,
      error: new Error("追踪设置读取失败"),
      refetch: vi.fn(),
    } as unknown as ReturnType<typeof usePrivateFundInvestmentDailySettings>);

    render(<InvestmentPostTrackingPanel baseline={baseline} datasetId="sungrow" />);

    expect(screen.getByText("状态不可用")).toBeInTheDocument();
    expect(screen.getByText("追踪设置读取失败，恢复前不可编辑或提交。")).toBeInTheDocument();
    expect(screen.getByLabelText("启用每日追踪")).toBeDisabled();
    expect(screen.getByLabelText("买入成本")).toBeDisabled();
    expect(screen.getByRole("button", { name: "保存追踪设置" })).toBeDisabled();
    expect(dailySettingsMutateAsync).not.toHaveBeenCalled();
  });

  it("does not present query failures as an empty daily history", () => {
    vi.mocked(usePrivateFundInvestmentDailySnapshots).mockReturnValue({
      data: undefined,
      isLoading: false,
      error: new Error("历史读取失败"),
      refetch: vi.fn(),
    } as unknown as ReturnType<typeof usePrivateFundInvestmentDailySnapshots>);
    vi.mocked(useLatestPrivateFundInvestmentDailySnapshot).mockReturnValue({
      data: undefined,
      isLoading: false,
      error: new Error("最新快照读取失败"),
      refetch: vi.fn(),
    } as unknown as ReturnType<typeof useLatestPrivateFundInvestmentDailySnapshot>);

    render(<InvestmentPostTrackingPanel baseline={baseline} datasetId="sungrow" />);

    expect(screen.getByRole("heading", { name: "每日追踪数据暂不可用" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "历史记录暂不可用" })).toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "尚无每日追踪记录" })).toBeNull();
  });

  it("uses the newest trade date across caches and exposes each snapshot calculation basis", () => {
    vi.mocked(useLatestPrivateFundInvestmentDailySnapshot).mockReturnValue(
      queryResult({
        ...latestDailySnapshot,
        snapshotId: "daily-2026-08-20",
        tradeDate: "2026-08-20",
        close: 70,
        syncedAt: "2026-08-20T12:00:00Z",
      }) as unknown as ReturnType<typeof useLatestPrivateFundInvestmentDailySnapshot>,
    );

    render(<InvestmentPostTrackingPanel baseline={baseline} datasetId="sungrow" />);

    const closeLabel = screen
      .getAllByText("收盘价")
      .find((node) => node.closest("article") !== null);
    expect(closeLabel).toBeDefined();
    expect(within(closeLabel!.closest("article")!).getByText("86.4 CNY")).toBeInTheDocument();

    fireEvent.click(screen.getByText("查看当日基准"));
    expect(screen.getByText("72.5 CNY")).toBeInTheDocument();
    expect(screen.getByText("72,500 CNY")).toBeInTheDocument();
    expect(screen.getByText("15%")).toBeInTheDocument();
  });

  it("shows daily query failures and retries all daily resources", () => {
    const settingsRefetch = vi.fn();
    const snapshotsRefetch = vi.fn();
    const latestRefetch = vi.fn();
    vi.mocked(usePrivateFundInvestmentDailySettings).mockReturnValue({
      ...queryResult(dailySettings),
      error: new Error("每日追踪加载失败"),
      refetch: settingsRefetch,
    } as unknown as ReturnType<typeof usePrivateFundInvestmentDailySettings>);
    vi.mocked(usePrivateFundInvestmentDailySnapshots).mockReturnValue({
      ...queryResult({ snapshots: [latestDailySnapshot], summary: null }),
      refetch: snapshotsRefetch,
    } as unknown as ReturnType<typeof usePrivateFundInvestmentDailySnapshots>);
    vi.mocked(useLatestPrivateFundInvestmentDailySnapshot).mockReturnValue({
      ...queryResult(latestDailySnapshot),
      refetch: latestRefetch,
    } as unknown as ReturnType<typeof useLatestPrivateFundInvestmentDailySnapshot>);

    render(<InvestmentPostTrackingPanel baseline={baseline} datasetId="sungrow" />);
    fireEvent.click(screen.getByRole("button", { name: "重试" }));

    expect(screen.getByText("每日追踪加载失败")).toBeInTheDocument();
    expect(settingsRefetch).toHaveBeenCalledOnce();
    expect(snapshotsRefetch).toHaveBeenCalledOnce();
    expect(latestRefetch).toHaveBeenCalledOnce();
  });
});
