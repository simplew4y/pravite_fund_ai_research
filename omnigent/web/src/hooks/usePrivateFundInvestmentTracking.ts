import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import {
  confirmPrivateFundInvestmentBaseline,
  createPrivateFundInvestmentPostJudgment,
  extractPrivateFundInvestmentCandidates,
  extractPrivateFundInvestmentPostEvent,
  getCurrentPrivateFundInvestmentBaseline,
  getPrivateFundInvestmentMetricLinks,
  getLatestPrivateFundInvestmentDailySnapshot,
  getPrivateFundInvestmentDailySettings,
  getPrivateFundInvestmentTarget,
  listPrivateFundInvestmentDailySnapshots,
  listPrivateFundInvestmentBaselines,
  listPrivateFundInvestmentCandidates,
  listPrivateFundInvestmentPostEvents,
  listPrivateFundInvestmentPostRules,
  PrivateFundInvestmentApiError,
  revisePrivateFundInvestmentBaseline,
  syncPrivateFundInvestmentDailySnapshot,
  updatePrivateFundInvestmentCandidate,
  updatePrivateFundInvestmentDailySettings,
  updatePrivateFundInvestmentPostAlert,
  updatePrivateFundInvestmentPostRule,
  updatePrivateFundInvestmentTarget,
  type CreateInvestmentPostJudgmentInput,
  type ExtractInvestmentPostEventInput,
  type PrivateFundInvestmentDailySnapshotFilters,
  type PrivateFundInvestmentPostAlertStatus,
  type ReviseInvestmentBaselineInput,
  type UpdateInvestmentPostRuleInput,
  type UpdateInvestmentDailySettingsInput,
  type UpdateInvestmentCandidateInput,
  type UpdateInvestmentTargetInput,
} from "@/lib/privateFundInvestmentApi";

const DAILY_QUERY_REFRESH_OPTIONS = {
  refetchInterval: 60_000,
  refetchIntervalInBackground: false,
  refetchOnWindowFocus: true,
} as const;

export const privateFundInvestmentTrackingKeys = {
  all: (datasetId: string | null | undefined) =>
    ["private-fund-investment-tracking", datasetId] as const,
  target: (datasetId: string | null | undefined) =>
    [...privateFundInvestmentTrackingKeys.all(datasetId), "target"] as const,
  candidates: (datasetId: string | null | undefined) =>
    [...privateFundInvestmentTrackingKeys.all(datasetId), "candidates"] as const,
  currentBaseline: (datasetId: string | null | undefined) =>
    [...privateFundInvestmentTrackingKeys.all(datasetId), "baseline", "current"] as const,
  baselines: (datasetId: string | null | undefined) =>
    [...privateFundInvestmentTrackingKeys.all(datasetId), "baselines"] as const,
  postEvents: (datasetId: string | null | undefined) =>
    [...privateFundInvestmentTrackingKeys.all(datasetId), "post-events"] as const,
  postRules: (datasetId: string | null | undefined) =>
    [...privateFundInvestmentTrackingKeys.all(datasetId), "post-rules"] as const,
  metricLinks: (datasetId: string | null | undefined) =>
    [...privateFundInvestmentTrackingKeys.all(datasetId), "metric-links"] as const,
  dailySettings: (datasetId: string | null | undefined) =>
    [...privateFundInvestmentTrackingKeys.all(datasetId), "daily-settings"] as const,
  dailySnapshots: (
    datasetId: string | null | undefined,
    filters: PrivateFundInvestmentDailySnapshotFilters = {},
  ) => [...privateFundInvestmentTrackingKeys.all(datasetId), "daily-snapshots", filters] as const,
  latestDailySnapshot: (datasetId: string | null | undefined) =>
    [...privateFundInvestmentTrackingKeys.all(datasetId), "daily-snapshots", "latest"] as const,
};

export function usePrivateFundInvestmentTarget(datasetId: string | null | undefined) {
  return useQuery({
    queryKey: privateFundInvestmentTrackingKeys.target(datasetId),
    queryFn: () => getPrivateFundInvestmentTarget(datasetId!),
    enabled: Boolean(datasetId),
  });
}

export function usePrivateFundInvestmentCandidates(datasetId: string | null | undefined) {
  return useQuery({
    queryKey: privateFundInvestmentTrackingKeys.candidates(datasetId),
    queryFn: () => listPrivateFundInvestmentCandidates(datasetId!),
    enabled: Boolean(datasetId),
    refetchInterval: 5_000,
    refetchIntervalInBackground: false,
    refetchOnWindowFocus: true,
  });
}

export function useCurrentPrivateFundInvestmentBaseline(datasetId: string | null | undefined) {
  return useQuery({
    queryKey: privateFundInvestmentTrackingKeys.currentBaseline(datasetId),
    queryFn: () => getCurrentPrivateFundInvestmentBaseline(datasetId!),
    enabled: Boolean(datasetId),
  });
}

export function usePrivateFundInvestmentBaselines(datasetId: string | null | undefined) {
  return useQuery({
    queryKey: privateFundInvestmentTrackingKeys.baselines(datasetId),
    queryFn: () => listPrivateFundInvestmentBaselines(datasetId!),
    enabled: Boolean(datasetId),
  });
}

export function usePrivateFundInvestmentPostEvents(datasetId: string | null | undefined) {
  return useQuery({
    queryKey: privateFundInvestmentTrackingKeys.postEvents(datasetId),
    queryFn: () => listPrivateFundInvestmentPostEvents(datasetId!),
    enabled: Boolean(datasetId),
  });
}

export function usePrivateFundInvestmentPostRules(datasetId: string | null | undefined) {
  return useQuery({
    queryKey: privateFundInvestmentTrackingKeys.postRules(datasetId),
    queryFn: () => listPrivateFundInvestmentPostRules(datasetId!),
    enabled: Boolean(datasetId),
  });
}

export function usePrivateFundInvestmentMetricLinks(datasetId: string | null | undefined) {
  return useQuery({
    queryKey: privateFundInvestmentTrackingKeys.metricLinks(datasetId),
    queryFn: () => getPrivateFundInvestmentMetricLinks(datasetId!),
    enabled: Boolean(datasetId),
    ...DAILY_QUERY_REFRESH_OPTIONS,
  });
}

export function usePrivateFundInvestmentDailySettings(datasetId: string | null | undefined) {
  return useQuery({
    queryKey: privateFundInvestmentTrackingKeys.dailySettings(datasetId),
    queryFn: () => getPrivateFundInvestmentDailySettings(datasetId!),
    enabled: Boolean(datasetId),
    ...DAILY_QUERY_REFRESH_OPTIONS,
  });
}

export function usePrivateFundInvestmentDailySnapshots(
  datasetId: string | null | undefined,
  filters: PrivateFundInvestmentDailySnapshotFilters = { limit: 90 },
) {
  return useQuery({
    queryKey: privateFundInvestmentTrackingKeys.dailySnapshots(datasetId, filters),
    queryFn: () => listPrivateFundInvestmentDailySnapshots(datasetId!, filters),
    enabled: Boolean(datasetId),
    ...DAILY_QUERY_REFRESH_OPTIONS,
  });
}

export function useLatestPrivateFundInvestmentDailySnapshot(datasetId: string | null | undefined) {
  return useQuery({
    queryKey: privateFundInvestmentTrackingKeys.latestDailySnapshot(datasetId),
    queryFn: () => getLatestPrivateFundInvestmentDailySnapshot(datasetId!),
    enabled: Boolean(datasetId),
    ...DAILY_QUERY_REFRESH_OPTIONS,
  });
}

export function useUpdatePrivateFundInvestmentTarget(datasetId: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (input: UpdateInvestmentTargetInput) =>
      updatePrivateFundInvestmentTarget(datasetId, input),
    onSuccess: (target) => {
      queryClient.setQueryData(privateFundInvestmentTrackingKeys.target(datasetId), target);
    },
  });
}

export function useExtractPrivateFundInvestmentCandidates(datasetId: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: () => extractPrivateFundInvestmentCandidates(datasetId),
    onSuccess: async () => {
      await Promise.all([
        queryClient.invalidateQueries({
          queryKey: privateFundInvestmentTrackingKeys.candidates(datasetId),
        }),
        queryClient.invalidateQueries({
          queryKey: privateFundInvestmentTrackingKeys.target(datasetId),
        }),
      ]);
    },
  });
}

export function useUpdatePrivateFundInvestmentCandidate(datasetId: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({
      candidateId,
      input,
    }: {
      candidateId: string;
      input: UpdateInvestmentCandidateInput;
    }) => updatePrivateFundInvestmentCandidate(datasetId, candidateId, input),
    onSuccess: async (candidate) => {
      queryClient.setQueryData(
        privateFundInvestmentTrackingKeys.candidates(datasetId),
        (current: (typeof candidate)[] | undefined) =>
          current?.map((item) =>
            item.candidateId === candidate.candidateId ? candidate : item,
          ) ?? [candidate],
      );
      // The server owns the five-slot ranking. A rejection can promote the
      // next-best candidate for that slot, so always refresh the decision view.
      await queryClient.invalidateQueries({
        queryKey: privateFundInvestmentTrackingKeys.candidates(datasetId),
      });
    },
  });
}

export function useConfirmPrivateFundInvestmentBaseline(datasetId: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (input: { candidateIds?: string[]; changeReason?: string }) =>
      confirmPrivateFundInvestmentBaseline(datasetId, input),
    onSuccess: async (baseline) => {
      queryClient.setQueryData(
        privateFundInvestmentTrackingKeys.currentBaseline(datasetId),
        baseline,
      );
      await Promise.all([
        queryClient.invalidateQueries({
          queryKey: privateFundInvestmentTrackingKeys.baselines(datasetId),
        }),
        queryClient.invalidateQueries({
          queryKey: privateFundInvestmentTrackingKeys.target(datasetId),
        }),
        queryClient.invalidateQueries({
          queryKey: privateFundInvestmentTrackingKeys.candidates(datasetId),
        }),
      ]);
    },
  });
}

export function useRevisePrivateFundInvestmentBaseline(datasetId: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (input: ReviseInvestmentBaselineInput) =>
      revisePrivateFundInvestmentBaseline(datasetId, input),
    onSuccess: async (baseline) => {
      queryClient.setQueryData(
        privateFundInvestmentTrackingKeys.currentBaseline(datasetId),
        baseline,
      );
      await Promise.all([
        queryClient.invalidateQueries({
          queryKey: privateFundInvestmentTrackingKeys.baselines(datasetId),
        }),
        queryClient.invalidateQueries({
          queryKey: privateFundInvestmentTrackingKeys.target(datasetId),
        }),
        queryClient.invalidateQueries({
          queryKey: privateFundInvestmentTrackingKeys.candidates(datasetId),
        }),
        queryClient.invalidateQueries({
          queryKey: privateFundInvestmentTrackingKeys.postEvents(datasetId),
        }),
        queryClient.invalidateQueries({
          queryKey: privateFundInvestmentTrackingKeys.postRules(datasetId),
        }),
        queryClient.invalidateQueries({
          queryKey: privateFundInvestmentTrackingKeys.metricLinks(datasetId),
        }),
      ]);
    },
    onError: async (error) => {
      if (
        !(error instanceof PrivateFundInvestmentApiError) ||
        error.status !== 409 ||
        error.code !== "stale_baseline_version"
      ) {
        return;
      }
      await Promise.all([
        queryClient.invalidateQueries({
          queryKey: privateFundInvestmentTrackingKeys.currentBaseline(datasetId),
        }),
        queryClient.invalidateQueries({
          queryKey: privateFundInvestmentTrackingKeys.baselines(datasetId),
        }),
      ]);
    },
  });
}

export function useExtractPrivateFundInvestmentPostEvent(datasetId: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (input: ExtractInvestmentPostEventInput = {}) =>
      extractPrivateFundInvestmentPostEvent(datasetId, input),
    onSuccess: async () => {
      await Promise.all([
        queryClient.invalidateQueries({
          queryKey: privateFundInvestmentTrackingKeys.postEvents(datasetId),
        }),
        queryClient.invalidateQueries({
          queryKey: privateFundInvestmentTrackingKeys.postRules(datasetId),
        }),
        queryClient.invalidateQueries({
          queryKey: privateFundInvestmentTrackingKeys.metricLinks(datasetId),
        }),
      ]);
    },
  });
}

export function useUpdatePrivateFundInvestmentPostRule(datasetId: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({
      baselineFieldId,
      input,
    }: {
      baselineFieldId: string;
      input: UpdateInvestmentPostRuleInput;
    }) => updatePrivateFundInvestmentPostRule(datasetId, baselineFieldId, input),
    onSuccess: async (rule) => {
      queryClient.setQueryData(
        privateFundInvestmentTrackingKeys.postRules(datasetId),
        (current: (typeof rule)[] | undefined) => {
          const rules = current ?? [];
          const existingIndex = rules.findIndex(
            (item) => item.baselineFieldId === rule.baselineFieldId,
          );
          if (existingIndex < 0) return [...rules, rule];
          return rules.map((item, index) => (index === existingIndex ? rule : item));
        },
      );
      await queryClient.invalidateQueries({
        queryKey: privateFundInvestmentTrackingKeys.postEvents(datasetId),
      });
      await queryClient.invalidateQueries({
        queryKey: privateFundInvestmentTrackingKeys.metricLinks(datasetId),
      });
    },
  });
}

export function useUpdatePrivateFundInvestmentPostAlert(datasetId: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({
      alertId,
      status,
    }: {
      alertId: string;
      status: PrivateFundInvestmentPostAlertStatus;
    }) => updatePrivateFundInvestmentPostAlert(datasetId, alertId, status),
    onSuccess: async () => {
      await queryClient.invalidateQueries({
        queryKey: privateFundInvestmentTrackingKeys.postEvents(datasetId),
      });
    },
  });
}

export function useCreatePrivateFundInvestmentPostJudgment(datasetId: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({
      eventId,
      input,
    }: {
      eventId: string;
      input: CreateInvestmentPostJudgmentInput;
    }) => createPrivateFundInvestmentPostJudgment(datasetId, eventId, input),
    onSuccess: async (result) => {
      if (result.baseline) {
        queryClient.setQueryData(
          privateFundInvestmentTrackingKeys.currentBaseline(datasetId),
          result.baseline,
        );
      }
      await Promise.all([
        queryClient.invalidateQueries({
          queryKey: privateFundInvestmentTrackingKeys.postEvents(datasetId),
        }),
        queryClient.invalidateQueries({
          queryKey: privateFundInvestmentTrackingKeys.postRules(datasetId),
        }),
        queryClient.invalidateQueries({
          queryKey: privateFundInvestmentTrackingKeys.metricLinks(datasetId),
        }),
        queryClient.invalidateQueries({
          queryKey: privateFundInvestmentTrackingKeys.baselines(datasetId),
        }),
        queryClient.invalidateQueries({
          queryKey: privateFundInvestmentTrackingKeys.target(datasetId),
        }),
        queryClient.invalidateQueries({
          queryKey: privateFundInvestmentTrackingKeys.candidates(datasetId),
        }),
      ]);
    },
  });
}

export function useUpdatePrivateFundInvestmentDailySettings(datasetId: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (input: UpdateInvestmentDailySettingsInput) =>
      updatePrivateFundInvestmentDailySettings(datasetId, input),
    onSuccess: async (settings) => {
      queryClient.setQueryData(
        privateFundInvestmentTrackingKeys.dailySettings(datasetId),
        settings,
      );
      await Promise.all([
        queryClient.invalidateQueries({
          queryKey: privateFundInvestmentTrackingKeys.latestDailySnapshot(datasetId),
        }),
        queryClient.invalidateQueries({
          queryKey: privateFundInvestmentTrackingKeys.metricLinks(datasetId),
        }),
        queryClient.invalidateQueries({
          queryKey: [...privateFundInvestmentTrackingKeys.all(datasetId), "daily-snapshots"],
        }),
      ]);
    },
  });
}

export function useSyncPrivateFundInvestmentDailySnapshot(datasetId: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: () => syncPrivateFundInvestmentDailySnapshot(datasetId),
    onSuccess: async (result) => {
      if (result.snapshot) {
        queryClient.setQueryData(
          privateFundInvestmentTrackingKeys.latestDailySnapshot(datasetId),
          result.snapshot,
        );
      }
      await Promise.all([
        queryClient.invalidateQueries({
          queryKey: privateFundInvestmentTrackingKeys.dailySettings(datasetId),
        }),
        queryClient.invalidateQueries({
          queryKey: [...privateFundInvestmentTrackingKeys.all(datasetId), "daily-snapshots"],
        }),
        queryClient.invalidateQueries({
          queryKey: privateFundInvestmentTrackingKeys.metricLinks(datasetId),
        }),
      ]);
    },
  });
}
