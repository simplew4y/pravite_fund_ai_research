import { fireEvent, render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { MemoryRouter, Route, Routes, useLocation } from "react-router-dom";

import {
  usePrivateFundInvestmentPortfolioOverview,
  usePrivateFundInvestmentPortfolioSeries,
} from "@/hooks/usePrivateFundInvestmentPortfolio";
import { writeActivePrivateFundProjectId } from "@/lib/privateFundApi";
import { PrivateFundInvestmentPortfolioPage } from "./PrivateFundInvestmentPortfolioPage";

vi.mock("@/hooks/usePrivateFundInvestmentPortfolio", () => ({
  usePrivateFundInvestmentPortfolioOverview: vi.fn(),
  usePrivateFundInvestmentPortfolioSeries: vi.fn(),
}));

vi.mock("@/lib/privateFundApi", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@/lib/privateFundApi")>();
  return { ...actual, writeActivePrivateFundProjectId: vi.fn() };
});

vi.mock("recharts", () => ({
  CartesianGrid: () => null,
  Legend: () => null,
  Line: () => null,
  LineChart: ({ children }: { children: React.ReactNode }) => <div>{children}</div>,
  ResponsiveContainer: ({ children }: { children: React.ReactNode }) => <div>{children}</div>,
  Tooltip: () => null,
  XAxis: () => null,
  YAxis: () => null,
}));

function LocationProbe() {
  const location = useLocation();
  return <output data-testid="location">{`${location.pathname}${location.search}`}</output>;
}

const refetch = vi.fn().mockResolvedValue(undefined);

describe("PrivateFundInvestmentPortfolioPage", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(usePrivateFundInvestmentPortfolioOverview).mockReturnValue({
      data: {
        summary: {
          totalProjects: 2,
          trackedProjects: 1,
          attentionProjects: 1,
          unresolvedAlerts: 2,
          dataIssueProjects: 0,
          unconfiguredProjects: 1,
        },
        currencyBuckets: [
          {
            currency: "CNY",
            projectCount: 1,
            marketValue: 86400,
            investedAmount: 72500,
            unrealizedPnl: 13900,
          },
        ],
        projects: [
          {
            datasetId: "sungrow",
            projectName: "预警项目",
            projectStatus: "completed",
            companyName: "阳光电源",
            companyTicker: "300274.SZ",
            market: "A股",
            exchange: "SZ",
            currency: "CNY",
            trackingConfigured: true,
            trackingStatus: "active",
            baselineVersionNo: 1,
            dailyEnabled: true,
            lastSyncAttemptAt: "2026-08-24T12:00:00Z",
            lastSyncStatus: "completed",
            latestSnapshot: {
              snapshotId: "2026-08-21",
              datasetId: "sungrow",
              tradeDate: "2026-08-21",
              close: 86.4,
              previousClose: 84.2,
              changePct: -2.6,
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
              maxDrawdownPct: -6.4,
              status: "alert",
              alerts: [],
              currency: "CNY",
            },
            pendingEventCount: 1,
            latestEventAt: "2026-08-24T12:00:00Z",
            newPostAlertCount: 1,
            dailyAlertCount: 1,
            unresolvedAlertCount: 2,
            highestSeverity: "high",
            attentionStatus: "urgent",
            attentionReasons: ["high_severity_alert"],
            topAlerts: [],
            sourceUpdatedAt: "2026-08-24T12:00:00Z",
            projectedAt: "2026-08-24T12:01:00Z",
            errorMessage: "",
          },
          {
            datasetId: "draft",
            projectName: "待配置项目",
            projectStatus: "draft",
            companyName: "",
            companyTicker: "",
            market: "",
            exchange: "",
            currency: "",
            trackingConfigured: false,
            trackingStatus: "",
            baselineVersionNo: null,
            dailyEnabled: false,
            lastSyncAttemptAt: null,
            lastSyncStatus: "",
            latestSnapshot: null,
            pendingEventCount: 0,
            latestEventAt: null,
            newPostAlertCount: 0,
            dailyAlertCount: 0,
            unresolvedAlertCount: 0,
            highestSeverity: "",
            attentionStatus: "unconfigured",
            attentionReasons: ["tracking_not_configured"],
            topAlerts: [],
            sourceUpdatedAt: null,
            projectedAt: "2026-08-24T12:01:00Z",
            errorMessage: "",
          },
        ],
        topAlerts: [
          {
            alertId: "alert-1",
            datasetId: "sungrow",
            projectName: "预警项目",
            sourceType: "daily",
            severity: "high",
            title: "单日跌幅触发阈值",
            summary: "当日跌幅超过阈值",
          },
        ],
        generatedAt: "2026-08-24T12:01:00Z",
      },
      isLoading: false,
      isFetching: false,
      isError: false,
      error: null,
      refetch,
    } as unknown as ReturnType<typeof usePrivateFundInvestmentPortfolioOverview>);
    vi.mocked(usePrivateFundInvestmentPortfolioSeries).mockReturnValue({
      data: [
        {
          datasetId: "sungrow",
          projectName: "预警项目",
          currency: "CNY",
          points: [
            { tradeDate: "2026-08-20", close: 88, positionReturnPct: 21.4, status: "normal" },
            { tradeDate: "2026-08-21", close: 86.4, positionReturnPct: 19.17, status: "alert" },
          ],
        },
      ],
      isFetching: false,
      refetch,
    } as unknown as ReturnType<typeof usePrivateFundInvestmentPortfolioSeries>);
  });

  it("shows cross-project status, filters, and drills into the selected project", () => {
    render(
      <MemoryRouter initialEntries={["/investment-portfolio"]}>
        <Routes>
          <Route
            path="*"
            element={
              <>
                <PrivateFundInvestmentPortfolioPage />
                <LocationProbe />
              </>
            }
          />
        </Routes>
      </MemoryRouter>,
    );

    expect(screen.getByRole("heading", { name: "投后总览" })).toBeInTheDocument();
    expect(screen.getByRole("row", { name: /预警项目/ })).toBeInTheDocument();
    expect(screen.getByText("待配置项目")).toBeInTheDocument();
    expect(screen.getByText("单日跌幅触发阈值")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "未配置" }));
    expect(screen.queryByRole("row", { name: /预警项目/ })).not.toBeInTheDocument();
    expect(screen.getByText("待配置项目")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "全部" }));
    fireEvent.click(screen.getByRole("row", { name: /预警项目/ }));
    expect(writeActivePrivateFundProjectId).toHaveBeenCalledWith("sungrow");
    expect(screen.getByTestId("location").textContent).toContain("private_fund_project=sungrow");
    expect(screen.getByTestId("location").textContent).toContain("workspace=prePost");
    expect(screen.getByTestId("location").textContent).toContain("stage=post");
  });
});
