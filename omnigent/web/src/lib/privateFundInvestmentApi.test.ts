import { afterEach, describe, expect, it, vi } from "vitest";

import { authenticatedFetch } from "./identity";
import {
  confirmPrivateFundInvestmentBaseline,
  createPrivateFundInvestmentPostJudgment,
  extractPrivateFundInvestmentCandidates,
  extractPrivateFundInvestmentPostEvent,
  getCurrentPrivateFundInvestmentBaseline,
  getPrivateFundInvestmentPortfolioOverview,
  getPrivateFundInvestmentPortfolioSeries,
  getLatestPrivateFundInvestmentDailySnapshot,
  getPrivateFundInvestmentDailySettings,
  getPrivateFundInvestmentMetricLinks,
  getPrivateFundInvestmentTarget,
  listPrivateFundInvestmentDailySnapshots,
  listPrivateFundInvestmentBaselines,
  listPrivateFundInvestmentCandidates,
  listPrivateFundInvestmentPostEvents,
  listPrivateFundInvestmentPostRules,
  revisePrivateFundInvestmentBaseline,
  syncPrivateFundInvestmentDailySnapshot,
  updatePrivateFundInvestmentCandidate,
  updatePrivateFundInvestmentDailySettings,
  updatePrivateFundInvestmentPostAlert,
  updatePrivateFundInvestmentPostRule,
  updatePrivateFundInvestmentTarget,
} from "./privateFundInvestmentApi";

vi.mock("./identity", () => ({ authenticatedFetch: vi.fn() }));

const candidateWire = {
  candidate_id: "candidate-1",
  dataset_id: "sungrow",
  category: "financial",
  field_key: "adjusted_net_profit",
  field_name: "扣非净利润",
  value_type: "money",
  value_numeric: 550000000,
  unit: "元",
  currency: "CNY",
  report_period: "FY2025",
  scope: "consolidated",
  status: "pending_confirmation",
  confidence: 0.92,
  evidence: [
    {
      document_id: "doc-1",
      document_name: "2025年报.pdf",
      page: 42,
      page_end: 43,
      source_text: "扣除非经常性损益后的净利润为5.50亿元。",
      evidence_id: "chunk:42",
    },
  ],
  metadata: { extraction_method: "llm" },
};

const postEventWire = {
  event_id: "event-2025-report",
  dataset_id: "sungrow",
  baseline_version_id: "baseline-v1",
  event_type: "financial_report",
  title: "2025 年年度报告更新",
  report_period: "FY2025",
  source_document_ids: ["doc-2"],
  status: "pending_review",
  summary: "解析 1 份资料，形成 1 条投后观测",
  created_at: "2026-08-24T12:00:00Z",
  observations: [
    {
      observation_id: "observation-profit",
      category: "financial",
      field_key: "financial_metric.adjusted_net_profit",
      field_name: "扣非净利润",
      value_type: "money",
      value_numeric: 484000000,
      unit: "元",
      currency: "CNY",
      report_period: "FY2025",
      scope: "consolidated",
      baseline_field_id: "baseline-field-profit",
      baseline_value: 550000000,
      absolute_deviation: -66000000,
      relative_deviation: -0.12,
      comparison_status: "comparable",
      evidence: [
        {
          document_id: "doc-2",
          document_name: "2025年报更新.pdf",
          page_number: 42,
          source_text: "扣非净利润为4.84亿元。",
        },
      ],
    },
  ],
  alerts: [
    {
      alert_id: "alert-profit",
      event_id: "event-2025-report",
      observation_id: "observation-profit",
      priority: "high",
      title: "扣非净利润触发投后预警",
      summary: "偏差 -12.00%",
      status: "new",
      created_at: "2026-08-24T12:00:00Z",
    },
  ],
  latest_judgment: {
    judgment_id: "judgment-1",
    event_id: "event-2025-report",
    decision: "logic_holds",
    note: "短期扰动，继续跟踪。",
    replacement_observation_ids: [],
    created_at: "2026-08-24T13:00:00Z",
  },
};

function response(body: unknown, status = 200) {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

afterEach(() => vi.clearAllMocks());

describe("private-fund investment tracking API", () => {
  it("maps target aliases and candidate evidence locators", async () => {
    vi.mocked(authenticatedFetch)
      .mockResolvedValueOnce(
        response({
          target: {
            dataset_id: "sungrow",
            company_name: "阳光电源",
            company_ticker: "300274",
            market: "CN",
            exchange: "SZSE",
            currency: "CNY",
            tracking_status: "draft",
            metadata: { sector: "新能源" },
          },
        }),
      )
      .mockResolvedValueOnce(response({ candidates: [candidateWire] }));

    const target = await getPrivateFundInvestmentTarget("sungrow");
    const candidates = await listPrivateFundInvestmentCandidates("sungrow");

    expect(target).toMatchObject({
      datasetId: "sungrow",
      securityName: "阳光电源",
      securityCode: "300274",
      status: "draft",
      currency: "CNY",
      metadata: { sector: "新能源" },
    });
    expect(candidates[0]).toMatchObject({
      candidateId: "candidate-1",
      fieldKey: "adjusted_net_profit",
      valueNumeric: 550000000,
      evidence: [{ pageNumber: 42, pageEnd: 43, evidenceId: "chunk:42" }],
    });
    expect(authenticatedFetch).toHaveBeenNthCalledWith(
      2,
      "/v1/private-fund/projects/sungrow/investment-tracking/candidates?view=decision",
    );
  });

  it("does not expose a machine field key when the display name is absent", async () => {
    vi.mocked(authenticatedFetch).mockResolvedValueOnce(
      response({ candidates: [{ ...candidateWire, field_name: undefined }] }),
    );

    const candidates = await listPrivateFundInvestmentCandidates("sungrow");

    expect(candidates[0].fieldName).toBe("");
    expect(candidates[0].fieldKey).toBe("adjusted_net_profit");
  });

  it("writes new target fields and camelCase candidate edits as snake_case", async () => {
    vi.mocked(authenticatedFetch)
      .mockResolvedValueOnce(
        response({
          target: {
            dataset_id: "sungrow",
            security_name: "阳光电源",
            security_code: "300274",
            market: "CN",
            exchange: "SZSE",
            currency: "HKD",
            metadata: { watchlist: "core" },
            status: "draft",
          },
        }),
      )
      .mockResolvedValueOnce(response({ candidate: { ...candidateWire, status: "verified" } }));

    await updatePrivateFundInvestmentTarget("sungrow", {
      securityName: "阳光电源",
      securityCode: "300274",
      market: "CN",
      exchange: "SZSE",
      currency: "HKD",
      metadata: { watchlist: "core" },
    });
    await updatePrivateFundInvestmentCandidate("sungrow", "candidate-1", {
      valueNumeric: 484000000,
      reportPeriod: "FY2025",
      status: "verified",
    });

    expect(authenticatedFetch).toHaveBeenNthCalledWith(
      1,
      "/v1/private-fund/projects/sungrow/investment-tracking/target",
      expect.objectContaining({
        method: "PUT",
        body: JSON.stringify({
          security_name: "阳光电源",
          security_code: "300274",
          market: "CN",
          exchange: "SZSE",
          currency: "HKD",
          metadata: { watchlist: "core" },
        }),
      }),
    );
    expect(authenticatedFetch).toHaveBeenNthCalledWith(
      2,
      "/v1/private-fund/projects/sungrow/investment-tracking/candidates/candidate-1",
      expect.objectContaining({
        method: "PATCH",
        body: JSON.stringify({
          value_numeric: 484000000,
          report_period: "FY2025",
          status: "verified",
        }),
      }),
    );
  });

  it("extracts candidates and maps baseline envelopes", async () => {
    const baselineWire = {
      baseline_version_id: "baseline-v1",
      dataset_id: "sungrow",
      version_no: 1,
      status: "confirmed",
      change_reason: "首次确认",
      confirmed_at: "2026-08-24T10:00:00Z",
      fields: [{ ...candidateWire, status: "verified" }],
    };
    vi.mocked(authenticatedFetch)
      .mockResolvedValueOnce(response({ candidates: [candidateWire], summary: "提取1项" }))
      .mockResolvedValueOnce(response({ baseline: baselineWire }))
      .mockResolvedValueOnce(response({ baseline: baselineWire }))
      .mockResolvedValueOnce(response({ baselines: [baselineWire] }));

    const extraction = await extractPrivateFundInvestmentCandidates("sungrow");
    const confirmed = await confirmPrivateFundInvestmentBaseline("sungrow", {
      candidateIds: ["candidate-1"],
      changeReason: "首次确认",
    });
    const current = await getCurrentPrivateFundInvestmentBaseline("sungrow");
    const baselines = await listPrivateFundInvestmentBaselines("sungrow");

    expect(extraction).toMatchObject({
      summary: "提取1项",
      candidates: [{ candidateId: "candidate-1" }],
    });
    expect(confirmed).toMatchObject({ baselineVersionId: "baseline-v1", versionNo: 1 });
    expect(current?.fields[0].fieldName).toBe("扣非净利润");
    expect(baselines).toHaveLength(1);
    expect(authenticatedFetch).toHaveBeenNthCalledWith(
      1,
      "/v1/private-fund/projects/sungrow/investment-tracking/extract",
      expect.objectContaining({ method: "POST", body: JSON.stringify({ view: "decision" }) }),
    );
    expect(authenticatedFetch).toHaveBeenNthCalledWith(
      2,
      "/v1/private-fund/projects/sungrow/investment-tracking/baselines/confirm",
      expect.objectContaining({
        method: "POST",
        body: JSON.stringify({
          candidate_ids: ["candidate-1"],
          change_reason: "首次确认",
        }),
      }),
    );
  });

  it("treats an absent target or current baseline as an empty first-run state", async () => {
    vi.mocked(authenticatedFetch)
      .mockResolvedValueOnce(response({ detail: "not found" }, 404))
      .mockResolvedValueOnce(response({ detail: "not found" }, 404));

    await expect(getPrivateFundInvestmentTarget("new-project")).resolves.toBeNull();
    await expect(getCurrentPrivateFundInvestmentBaseline("new-project")).resolves.toBeNull();
  });

  it("revises a baseline with the canonical versioned field-update contract", async () => {
    vi.mocked(authenticatedFetch).mockResolvedValueOnce(
      response({
        baseline: {
          baseline_version_id: "baseline-v2",
          dataset_id: "sungrow",
          version_no: 2,
          status: "confirmed",
          change_reason: "根据最新年报下调盈利基准",
          fields: [
            {
              ...candidateWire,
              baseline_field_id: "baseline-field-profit",
              value_numeric: 484000000,
              status: "verified",
            },
          ],
        },
      }),
    );

    const fieldUpdateWithLegacyMetadata = {
      baselineFieldId: "baseline-field-profit",
      valueNumeric: 484000000,
      unit: "亿元",
      currency: "CNY",
      reportPeriod: "FY2026",
      scope: "consolidated",
    };
    const revised = await revisePrivateFundInvestmentBaseline("sungrow", {
      baseBaselineVersionId: "baseline-v1",
      changeReason: "根据最新年报下调盈利基准",
      fieldUpdates: [fieldUpdateWithLegacyMetadata],
    });

    expect(revised).toMatchObject({
      baselineVersionId: "baseline-v2",
      versionNo: 2,
      fields: [{ baselineFieldId: "baseline-field-profit", valueNumeric: 484000000 }],
    });
    expect(authenticatedFetch).toHaveBeenCalledWith(
      "/v1/private-fund/projects/sungrow/investment-tracking/baselines/revise",
      expect.objectContaining({
        method: "POST",
        body: JSON.stringify({
          base_baseline_version_id: "baseline-v1",
          change_reason: "根据最新年报下调盈利基准",
          field_updates: [
            {
              baseline_field_id: "baseline-field-profit",
              value_numeric: 484000000,
            },
          ],
        }),
      }),
    );
  });

  it("preserves the HTTP status and conflict code for stale baseline revisions", async () => {
    vi.mocked(authenticatedFetch).mockResolvedValueOnce(
      response(
        {
          detail: {
            code: "stale_baseline_version",
            message: "The baseline has already changed",
          },
        },
        409,
      ),
    );

    await expect(
      revisePrivateFundInvestmentBaseline("sungrow", {
        baseBaselineVersionId: "baseline-v1",
        changeReason: "调整",
        fieldUpdates: [{ baselineFieldId: "baseline-field-profit", valueNumeric: 484000000 }],
      }),
    ).rejects.toMatchObject({
      name: "PrivateFundInvestmentApiError",
      status: 409,
      code: "stale_baseline_version",
      message: "The baseline has already changed",
    });
  });

  it("maps post-investment events, observations, alerts, and judgments", async () => {
    vi.mocked(authenticatedFetch)
      .mockResolvedValueOnce(
        response({
          event: postEventWire,
          summary: { document_count: 1, observation_count: 1 },
        }),
      )
      .mockResolvedValueOnce(response({ events: [postEventWire] }));

    const extraction = await extractPrivateFundInvestmentPostEvent("sungrow");
    const events = await listPrivateFundInvestmentPostEvents("sungrow");

    expect(extraction.event).toMatchObject({
      eventId: "event-2025-report",
      baselineVersionId: "baseline-v1",
      sourceDocumentIds: ["doc-2"],
      observations: [
        {
          observationId: "observation-profit",
          name: "扣非净利润",
          period: "FY2025",
          baselineFieldId: "baseline-field-profit",
          baselineValueNumeric: 550000000,
          absoluteDeviation: -66000000,
          relativeDeviation: -0.12,
          evidence: [{ pageNumber: 42 }],
        },
      ],
      alerts: [
        {
          alertId: "alert-profit",
          priority: "high",
          summary: "偏差 -12.00%",
        },
      ],
      judgment: {
        judgmentId: "judgment-1",
        decision: "logic_holds",
      },
    });
    expect(events).toHaveLength(1);
    expect(authenticatedFetch).toHaveBeenNthCalledWith(
      1,
      "/v1/private-fund/projects/sungrow/investment-tracking/post-events/extract",
      expect.objectContaining({ method: "POST", body: JSON.stringify({}) }),
    );
  });

  it("maps threshold percentages at the API boundary and writes post-review actions", async () => {
    const ruleWire = {
      rule_id: "rule-profit",
      dataset_id: "sungrow",
      baseline_field_id: "baseline-field-profit",
      comparison_mode: "relative_drop",
      threshold_numeric: 0.1,
      severity: "high",
      active: true,
    };
    vi.mocked(authenticatedFetch)
      .mockResolvedValueOnce(response({ rules: [ruleWire] }))
      .mockResolvedValueOnce(response({ rule: ruleWire }))
      .mockResolvedValueOnce(
        response({ alert: { ...postEventWire.alerts[0], status: "acknowledged" } }),
      )
      .mockResolvedValueOnce(response({ event: postEventWire, baseline: null }));

    const rules = await listPrivateFundInvestmentPostRules("sungrow");
    await updatePrivateFundInvestmentPostRule("sungrow", "baseline-field-profit", {
      comparisonMode: "relative_drop",
      thresholdNumeric: 10,
      severity: "high",
      active: true,
    });
    await updatePrivateFundInvestmentPostAlert("sungrow", "alert-profit", "acknowledged");
    const result = await createPrivateFundInvestmentPostJudgment("sungrow", "event-2025-report", {
      decision: "adjust_baseline",
      note: "根据最新年报调整基准。",
      replacementObservationIds: ["observation-profit"],
    });

    expect(rules[0]).toMatchObject({
      baselineFieldId: "baseline-field-profit",
      comparisonMode: "relative_drop",
      thresholdNumeric: 10,
      severity: "high",
      active: true,
    });
    expect(authenticatedFetch).toHaveBeenNthCalledWith(
      2,
      "/v1/private-fund/projects/sungrow/investment-tracking/post-rules/baseline-field-profit",
      expect.objectContaining({
        method: "PUT",
        body: JSON.stringify({
          comparison_mode: "relative_drop",
          threshold_numeric: 0.1,
          severity: "high",
          active: true,
        }),
      }),
    );
    expect(authenticatedFetch).toHaveBeenNthCalledWith(
      3,
      "/v1/private-fund/projects/sungrow/investment-tracking/post-alerts/alert-profit",
      expect.objectContaining({
        method: "PATCH",
        body: JSON.stringify({ status: "acknowledged" }),
      }),
    );
    expect(authenticatedFetch).toHaveBeenNthCalledWith(
      4,
      "/v1/private-fund/projects/sungrow/investment-tracking/post-events/event-2025-report/judgments",
      expect.objectContaining({
        method: "POST",
        body: JSON.stringify({
          decision: "adjust_baseline",
          note: "根据最新年报调整基准。",
          replacement_observation_ids: ["observation-profit"],
        }),
      }),
    );
    expect(result.event.eventId).toBe("event-2025-report");
    expect(result.baseline).toBeNull();
  });

  it("maps the pre-to-post metric linkage overview", async () => {
    vi.mocked(authenticatedFetch).mockResolvedValueOnce(
      response({
        dataset_id: "sungrow",
        baseline_version_id: "baseline-v3",
        baseline_version_no: 3,
        links: [
          {
            link_id: "link-fair-value",
            baseline_version_id: "baseline-v3",
            parent_baseline_field_id: "baseline-field-valuation",
            category: "valuation_assumption",
            group: "valuation",
            metric_key: "valuation_assumption.fair_value_per_share",
            tracking_key: "valuation_assumption.fair_value_per_share",
            name: "DCF每股合理价值",
            baseline_value: 107.3216,
            latest_value: 111.5,
            absolute_deviation: 4.1784,
            relative_deviation: 0.038933,
            unit: "元/股",
            currency: "CNY",
            role: "primary",
            comparison: "",
            cadence: "daily",
            source_type: "market_price",
            latest_period: "2026-08-24",
            latest_source: "ifind",
            status: "above_reference",
            rule_active: true,
            top_level: true,
          },
        ],
        summary: {
          metric_count: 1,
          linked_count: 1,
          awaiting_count: 0,
          alert_count: 0,
        },
      }),
    );

    const linkage = await getPrivateFundInvestmentMetricLinks("sungrow");

    expect(linkage).toMatchObject({
      baselineVersionId: "baseline-v3",
      baselineVersionNo: 3,
      summary: { metricCount: 1, linkedCount: 1, awaitingCount: 0, alertCount: 0 },
      links: [
        {
          linkId: "link-fair-value",
          parentBaselineFieldId: "baseline-field-valuation",
          baselineValue: 107.3216,
          latestValue: 111.5,
          latestPeriod: "2026-08-24",
          ruleActive: true,
          topLevel: true,
        },
      ],
    });
    expect(authenticatedFetch).toHaveBeenCalledWith(
      "/v1/private-fund/projects/sungrow/investment-tracking/metric-links",
    );
  });

  it("maps daily settings aliases and writes the canonical snake_case contract", async () => {
    vi.mocked(authenticatedFetch)
      .mockResolvedValueOnce(
        response({
          settings: {
            dataset_id: "sungrow",
            enabled: false,
            applies_to_future_snapshots: true,
            buy_cost: 72.5,
            position_quantity: 1000,
            invested_amount: null,
            target_price: 110,
            daily_change_alert_pct: 5,
            cost_drawdown_alert_pct: 10,
            max_drawdown_alert_pct: 15,
            last_sync_attempt_at: "2026-08-21T12:00:00Z",
            last_sync_status: "completed",
          },
        }),
      )
      .mockResolvedValueOnce(
        response({
          settings: {
            dataset_id: "sungrow",
            enabled: true,
            buy_cost: 72.5,
            position_quantity: 1000,
            invested_amount: null,
            target_price: 110,
            daily_change_threshold_pct: 4,
            cost_drawdown_threshold_pct: 8,
            max_drawdown_threshold_pct: 12,
          },
        }),
      );

    const settings = await getPrivateFundInvestmentDailySettings("sungrow");
    await updatePrivateFundInvestmentDailySettings("sungrow", {
      enabled: true,
      buyCost: 72.5,
      positionQuantity: 1000,
      investedAmount: null,
      targetPrice: 110,
      dailyChangeThresholdPct: 4,
      costDrawdownThresholdPct: 8,
      maxDrawdownThresholdPct: 12,
    });

    expect(settings).toMatchObject({
      enabled: false,
      appliesToFutureSnapshots: true,
      buyCost: 72.5,
      dailyChangeThresholdPct: 5,
      costDrawdownThresholdPct: 10,
      maxDrawdownThresholdPct: 15,
      lastSyncAttemptAt: "2026-08-21T12:00:00Z",
      lastSyncStatus: "completed",
    });
    expect(authenticatedFetch).toHaveBeenNthCalledWith(
      2,
      "/v1/private-fund/projects/sungrow/investment-tracking/daily-settings",
      expect.objectContaining({
        method: "PUT",
        body: JSON.stringify({
          enabled: true,
          buy_cost: 72.5,
          position_quantity: 1000,
          invested_amount: null,
          target_price: 110,
          daily_change_threshold_pct: 4,
          cost_drawdown_threshold_pct: 8,
          max_drawdown_threshold_pct: 12,
        }),
      }),
    );
  });

  it("maps daily snapshots, aliases, filters, and a non-trading-day sync", async () => {
    const canonicalSnapshot = {
      snapshot_id: "daily-2026-08-21",
      dataset_id: "sungrow",
      trade_date: "2026-08-21",
      close: 86.4,
      prev_close: 84.2,
      change_pct: 2.61,
      buy_cost: 72.5,
      position_quantity: 1000,
      invested_amount: 72500,
      target_price: 110,
      daily_change_threshold_pct: 5,
      cost_drawdown_threshold_pct: 10,
      max_drawdown_threshold_pct: 15,
      unrealized_pnl: 13900,
      position_return_pct: 19.17,
      target_gap_pct: 27.31,
      cost_drawdown_pct: 0,
      max_drawdown_pct: -6.4,
      status: "warning",
      alerts: [
        {
          alert_type: "max_drawdown",
          severity: "warning",
          title: "最大回撤接近阈值",
          actual_pct: -6.4,
          threshold_pct: 8,
        },
      ],
      source: "ifind",
    };
    vi.mocked(authenticatedFetch)
      .mockResolvedValueOnce(response({ snapshots: [canonicalSnapshot], summary: { count: 1 } }))
      .mockResolvedValueOnce(
        response({
          snapshot: {
            ...canonicalSnapshot,
            snapshot_id: undefined,
            close: undefined,
            close_price: 86.4,
            prev_close: undefined,
            previous_close: 84.2,
            change_pct: undefined,
            daily_change_pct: 2.61,
            status: undefined,
            risk_status: "warning",
            alerts: undefined,
            triggered_rules: ["max_drawdown"],
          },
        }),
      )
      .mockResolvedValueOnce(
        response({
          snapshot: null,
          summary: { status: "skipped_non_trading_day", message: "非交易日，无需同步" },
        }),
      );

    const history = await listPrivateFundInvestmentDailySnapshots("sungrow", {
      dateFrom: "2026-05-01",
      dateTo: "2026-08-24",
      limit: 90,
    });
    const latest = await getLatestPrivateFundInvestmentDailySnapshot("sungrow");
    const sync = await syncPrivateFundInvestmentDailySnapshot("sungrow");

    expect(history.snapshots[0]).toMatchObject({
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
      unrealizedPnl: 13900,
      targetGapPct: 27.31,
      status: "warning",
      alerts: [{ alertType: "max_drawdown", actualValue: -6.4, threshold: 8 }],
    });
    expect(latest).toMatchObject({
      snapshotId: "2026-08-21",
      close: 86.4,
      alerts: [{ alertType: "max_drawdown", title: "" }],
    });
    expect(sync).toMatchObject({ snapshot: null, status: "skipped_non_trading_day" });
    expect(authenticatedFetch).toHaveBeenNthCalledWith(
      1,
      "/v1/private-fund/projects/sungrow/investment-tracking/daily-snapshots?date_from=2026-05-01&date_to=2026-08-24&limit=90",
    );
    expect(authenticatedFetch).toHaveBeenNthCalledWith(
      3,
      "/v1/private-fund/projects/sungrow/investment-tracking/daily-snapshots/sync",
      expect.objectContaining({ method: "POST", body: JSON.stringify({}) }),
    );
  });

  it("treats an absent latest daily snapshot as an empty state", async () => {
    vi.mocked(authenticatedFetch).mockResolvedValueOnce(response({ snapshot: null }));

    await expect(getLatestPrivateFundInvestmentDailySnapshot("sungrow")).resolves.toBeNull();
  });

  it("maps the cross-project portfolio overview and comparison series", async () => {
    vi.mocked(authenticatedFetch)
      .mockResolvedValueOnce(
        response({
          summary: {
            total_projects: 2,
            tracked_projects: 1,
            attention_projects: 1,
            unresolved_alerts: 2,
            data_issue_projects: 0,
            unconfigured_projects: 1,
          },
          currency_buckets: [
            {
              currency: "CNY",
              project_count: 1,
              market_value: 86400,
              invested_amount: 72500,
              unrealized_pnl: 13900,
            },
          ],
          projects: [
            {
              dataset_id: "sungrow",
              project_name: "阳光电源",
              company_name: "阳光电源",
              company_ticker: "300274.SZ",
              market: "A股",
              currency: "CNY",
              tracking_configured: true,
              tracking_status: "active",
              baseline_version_no: 1,
              daily_enabled: true,
              latest_snapshot: {
                trade_date: "2026-08-21",
                close: 86.4,
                change_pct: 2.61,
                market_value: 86400,
                position_return_pct: 19.17,
                status: "alert",
                currency: "CNY",
              },
              unresolved_alert_count: 2,
              highest_severity: "high",
              attention_status: "urgent",
              attention_reasons: ["high_severity_alert"],
              top_alerts: [],
            },
          ],
          top_alerts: [
            {
              alert_id: "alert-1",
              dataset_id: "sungrow",
              project_name: "阳光电源",
              source_type: "daily",
              severity: "high",
              title: "单日跌幅触发阈值",
            },
          ],
          generated_at: "2026-08-24T12:00:00Z",
        }),
      )
      .mockResolvedValueOnce(
        response({
          series: [
            {
              dataset_id: "sungrow",
              project_name: "阳光电源",
              currency: "CNY",
              points: [
                {
                  trade_date: "2026-08-21",
                  close: 86.4,
                  position_return_pct: 19.17,
                  status: "alert",
                },
              ],
            },
          ],
        }),
      );

    const overview = await getPrivateFundInvestmentPortfolioOverview();
    const series = await getPrivateFundInvestmentPortfolioSeries(["sungrow"], 30);

    expect(overview.summary).toEqual({
      totalProjects: 2,
      trackedProjects: 1,
      attentionProjects: 1,
      unresolvedAlerts: 2,
      dataIssueProjects: 0,
      unconfiguredProjects: 1,
    });
    expect(overview.projects[0]).toMatchObject({
      datasetId: "sungrow",
      attentionStatus: "urgent",
      latestSnapshot: { close: 86.4, marketValue: 86400 },
    });
    expect(overview.topAlerts[0]).toMatchObject({
      datasetId: "sungrow",
      sourceType: "daily",
    });
    expect(series[0]).toMatchObject({
      datasetId: "sungrow",
      points: [{ tradeDate: "2026-08-21", positionReturnPct: 19.17 }],
    });
    expect(authenticatedFetch).toHaveBeenNthCalledWith(
      2,
      "/v1/private-fund/investment-portfolio/series?dataset_ids=sungrow&window=30",
    );
  });
});
