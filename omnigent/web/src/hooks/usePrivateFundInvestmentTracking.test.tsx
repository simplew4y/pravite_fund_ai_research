import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, renderHook, waitFor } from "@testing-library/react";
import type { ReactNode } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import {
  useLatestPrivateFundInvestmentDailySnapshot,
  privateFundInvestmentTrackingKeys,
  usePrivateFundInvestmentDailySettings,
  usePrivateFundInvestmentDailySnapshots,
  useRevisePrivateFundInvestmentBaseline,
} from "./usePrivateFundInvestmentTracking";
import {
  getLatestPrivateFundInvestmentDailySnapshot,
  getPrivateFundInvestmentDailySettings,
  listPrivateFundInvestmentDailySnapshots,
  PrivateFundInvestmentApiError,
  revisePrivateFundInvestmentBaseline,
} from "@/lib/privateFundInvestmentApi";

vi.mock("@/lib/privateFundInvestmentApi", async (importOriginal) => {
  const original = await importOriginal<typeof import("@/lib/privateFundInvestmentApi")>();
  return {
    ...original,
    getPrivateFundInvestmentDailySettings: vi.fn(),
    listPrivateFundInvestmentDailySnapshots: vi.fn(),
    getLatestPrivateFundInvestmentDailySnapshot: vi.fn(),
    revisePrivateFundInvestmentBaseline: vi.fn(),
  };
});

describe("baseline revision mutation", () => {
  beforeEach(() => vi.clearAllMocks());

  it("stores the new current version and refreshes version-dependent queries", async () => {
    const revisedBaseline = {
      baselineVersionId: "baseline-v2",
      datasetId: "sungrow",
      versionNo: 2,
      status: "confirmed",
      changeReason: "根据最新年报调整",
      confirmedAt: "2026-08-24T15:00:00Z",
      fields: [],
    };
    vi.mocked(revisePrivateFundInvestmentBaseline).mockResolvedValue(revisedBaseline);
    const queryClient = new QueryClient({
      defaultOptions: { queries: { retry: false } },
    });
    const invalidateSpy = vi.spyOn(queryClient, "invalidateQueries");
    const wrapper = ({ children }: { children: ReactNode }) => (
      <QueryClientProvider client={queryClient}>{children}</QueryClientProvider>
    );
    const { result } = renderHook(() => useRevisePrivateFundInvestmentBaseline("sungrow"), {
      wrapper,
    });

    await act(async () => {
      await result.current.mutateAsync({
        baseBaselineVersionId: "baseline-v1",
        changeReason: "根据最新年报调整",
        fieldUpdates: [{ baselineFieldId: "baseline-field-profit", valueNumeric: 484000000 }],
      });
    });

    expect(
      queryClient.getQueryData(privateFundInvestmentTrackingKeys.currentBaseline("sungrow")),
    ).toEqual(revisedBaseline);
    for (const queryKey of [
      privateFundInvestmentTrackingKeys.baselines("sungrow"),
      privateFundInvestmentTrackingKeys.target("sungrow"),
      privateFundInvestmentTrackingKeys.candidates("sungrow"),
      privateFundInvestmentTrackingKeys.postEvents("sungrow"),
      privateFundInvestmentTrackingKeys.postRules("sungrow"),
    ]) {
      expect(invalidateSpy).toHaveBeenCalledWith({ queryKey });
    }
  });

  it("refreshes current and history only for an explicit stale-version conflict", async () => {
    vi.mocked(revisePrivateFundInvestmentBaseline).mockRejectedValue(
      new PrivateFundInvestmentApiError(
        "base investment baseline is no longer current",
        409,
        "stale_baseline_version",
      ),
    );
    const queryClient = new QueryClient({
      defaultOptions: { queries: { retry: false } },
    });
    const invalidateSpy = vi.spyOn(queryClient, "invalidateQueries");
    const wrapper = ({ children }: { children: ReactNode }) => (
      <QueryClientProvider client={queryClient}>{children}</QueryClientProvider>
    );
    const { result } = renderHook(() => useRevisePrivateFundInvestmentBaseline("sungrow"), {
      wrapper,
    });

    await act(async () => {
      try {
        await result.current.mutateAsync({
          baseBaselineVersionId: "baseline-v1",
          changeReason: "调整",
          fieldUpdates: [{ baselineFieldId: "baseline-field-profit", valueNumeric: 484000000 }],
        });
      } catch {
        // Expected conflict.
      }
    });

    expect(invalidateSpy).toHaveBeenCalledTimes(2);
    expect(invalidateSpy).toHaveBeenCalledWith({
      queryKey: privateFundInvestmentTrackingKeys.currentBaseline("sungrow"),
    });
    expect(invalidateSpy).toHaveBeenCalledWith({
      queryKey: privateFundInvestmentTrackingKeys.baselines("sungrow"),
    });
    queryClient.clear();
  });

  it("does not refresh baseline queries for a non-stale 409 conflict", async () => {
    vi.mocked(revisePrivateFundInvestmentBaseline).mockRejectedValue(
      new PrivateFundInvestmentApiError(
        "investment tracking target is not active",
        409,
        "investment_target_not_active",
      ),
    );
    const queryClient = new QueryClient({
      defaultOptions: { queries: { retry: false } },
    });
    const invalidateSpy = vi.spyOn(queryClient, "invalidateQueries");
    const wrapper = ({ children }: { children: ReactNode }) => (
      <QueryClientProvider client={queryClient}>{children}</QueryClientProvider>
    );
    const { result } = renderHook(() => useRevisePrivateFundInvestmentBaseline("sungrow"), {
      wrapper,
    });

    await act(async () => {
      try {
        await result.current.mutateAsync({
          baseBaselineVersionId: "baseline-v1",
          changeReason: "调整",
          fieldUpdates: [{ baselineFieldId: "baseline-field-profit", valueNumeric: 484000000 }],
        });
      } catch {
        // Expected conflict.
      }
    });

    expect(invalidateSpy).not.toHaveBeenCalled();
    queryClient.clear();
  });
});

describe("daily investment tracking query refresh", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(getPrivateFundInvestmentDailySettings).mockResolvedValue(null);
    vi.mocked(listPrivateFundInvestmentDailySnapshots).mockResolvedValue({
      snapshots: [],
      summary: null,
    });
    vi.mocked(getLatestPrivateFundInvestmentDailySnapshot).mockResolvedValue(null);
  });

  it("polls active daily queries every minute and refreshes them on window focus", async () => {
    const queryClient = new QueryClient({
      defaultOptions: { queries: { retry: false } },
    });
    const wrapper = ({ children }: { children: ReactNode }) => (
      <QueryClientProvider client={queryClient}>{children}</QueryClientProvider>
    );

    renderHook(
      () => {
        usePrivateFundInvestmentDailySettings("sungrow");
        usePrivateFundInvestmentDailySnapshots("sungrow", { limit: 90 });
        useLatestPrivateFundInvestmentDailySnapshot("sungrow");
      },
      { wrapper },
    );

    await waitFor(() => {
      expect(getPrivateFundInvestmentDailySettings).toHaveBeenCalledOnce();
      expect(listPrivateFundInvestmentDailySnapshots).toHaveBeenCalledOnce();
      expect(getLatestPrivateFundInvestmentDailySnapshot).toHaveBeenCalledOnce();
    });

    const dailyQueries = queryClient.getQueryCache().getAll();
    expect(dailyQueries).toHaveLength(3);
    for (const query of dailyQueries) {
      const options = query.options as typeof query.options & {
        refetchInterval: number;
        refetchIntervalInBackground: boolean;
        refetchOnWindowFocus: boolean;
      };
      expect(options.refetchInterval).toBe(60_000);
      expect(options.refetchIntervalInBackground).toBe(false);
      expect(options.refetchOnWindowFocus).toBe(true);
    }

    queryClient.clear();
  });
});
