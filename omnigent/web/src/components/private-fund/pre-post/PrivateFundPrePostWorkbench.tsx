import {
  AlertTriangle,
  Database,
  FileCheck2,
  Loader2,
  RefreshCw,
  ScanSearch,
  Timeline,
} from "lucide-react";
import { type KeyboardEvent, useEffect, useMemo, useRef, useState } from "react";
import { useTranslation } from "react-i18next";

import {
  useConfirmPrivateFundInvestmentBaseline,
  useCurrentPrivateFundInvestmentBaseline,
  useExtractPrivateFundInvestmentCandidates,
  usePrivateFundInvestmentBaselines,
  usePrivateFundInvestmentCandidates,
  usePrivateFundInvestmentTarget,
  useRevisePrivateFundInvestmentBaseline,
  useUpdatePrivateFundInvestmentCandidate,
  useUpdatePrivateFundInvestmentTarget,
} from "@/hooks/usePrivateFundInvestmentTracking";
import {
  PrivateFundInvestmentApiError,
  type ReviseInvestmentBaselineInput,
  type UpdateInvestmentCandidateInput,
} from "@/lib/privateFundInvestmentApi";
import { cn } from "@/lib/utils";
import { InvestmentBaselineCard } from "./InvestmentBaselineCard";
import { InvestmentCandidateReview } from "./InvestmentCandidateReview";
import { buildInvestmentDecisionSlots } from "./investmentDecisionSlots";
import { InvestmentPostTrackingPanel } from "./InvestmentPostTrackingPanel";
import { InvestmentTargetCard } from "./InvestmentTargetCard";

type InvestmentStage = "pre" | "post";

function errorText(error: unknown): string | undefined {
  return error instanceof Error ? error.message : undefined;
}

function extractionSummary(value: Record<string, unknown> | string | null): string {
  if (typeof value === "string") return value;
  if (!value) return "";
  for (const key of ["message", "summary", "detail"]) {
    if (typeof value[key] === "string") return value[key];
  }
  return "";
}

function numericSummaryValue(
  value: Record<string, unknown> | string | null,
  keys: string[],
): number | undefined {
  if (!value || typeof value === "string") return undefined;
  for (const key of keys) {
    const candidate = value[key];
    if (typeof candidate === "number" && Number.isFinite(candidate)) return candidate;
  }
  return undefined;
}

function stringSummaryValue(value: Record<string, unknown> | string | null, key: string): string {
  if (!value || typeof value === "string") return "";
  return typeof value[key] === "string" ? value[key] : "";
}

function revisionErrorKind(error: unknown): "conflict" | "no_changes" | "other" {
  if (!error) return "other";
  const message = error instanceof Error ? error.message : "";
  const code = error instanceof PrivateFundInvestmentApiError ? (error.code ?? "") : "";
  if (code === "baseline_revision_no_changes") return "no_changes";
  if (
    error instanceof PrivateFundInvestmentApiError &&
    error.status === 409 &&
    (code === "stale_baseline_version" || /no longer current/i.test(message))
  ) {
    return "conflict";
  }
  return "other";
}

export function PrivateFundPrePostWorkbench({
  datasetId,
  initialStage,
  initialPostView = "daily",
}: {
  datasetId: string;
  initialStage?: InvestmentStage;
  initialPostView?: "daily" | "events";
}) {
  const { t } = useTranslation();
  const targetQuery = usePrivateFundInvestmentTarget(datasetId);
  const candidatesQuery = usePrivateFundInvestmentCandidates(datasetId);
  const baselineQuery = useCurrentPrivateFundInvestmentBaseline(datasetId);
  const baselinesQuery = usePrivateFundInvestmentBaselines(datasetId);
  const targetMutation = useUpdatePrivateFundInvestmentTarget(datasetId);
  const candidateMutation = useUpdatePrivateFundInvestmentCandidate(datasetId);
  const extractionMutation = useExtractPrivateFundInvestmentCandidates(datasetId);
  const baselineMutation = useConfirmPrivateFundInvestmentBaseline(datasetId);
  const reviseBaselineMutation = useRevisePrivateFundInvestmentBaseline(datasetId);
  const [selectedIds, setSelectedIds] = useState<Set<string>>(new Set());
  const [changeReason, setChangeReason] = useState("");
  const [stage, setStage] = useState<InvestmentStage>(
    initialStage ?? (baselineQuery.data ? "post" : "pre"),
  );
  const stageInitializedForDataset = useRef<string | null>(null);
  const preTabRef = useRef<HTMLButtonElement>(null);
  const postTabRef = useRef<HTMLButtonElement>(null);

  const candidates = useMemo(() => candidatesQuery.data ?? [], [candidatesQuery.data]);
  const slots = useMemo(() => buildInvestmentDecisionSlots(candidates), [candidates]);
  const recognizedCount = slots.filter((slot) => slot.candidate).length;
  const verifiedIds = useMemo(
    () =>
      new Set(
        candidates.filter((item) => item.status === "verified").map((item) => item.candidateId),
      ),
    [candidates],
  );
  const pendingConfirmationCount = slots.filter(
    (slot) => slot.candidate?.status === "pending_confirmation",
  ).length;
  const hasBaseline = Boolean(baselineQuery.data);

  useEffect(() => {
    setSelectedIds((current) => {
      const next = new Set([...current].filter((candidateId) => verifiedIds.has(candidateId)));
      return next.size === current.size ? current : next;
    });
  }, [verifiedIds]);

  useEffect(() => {
    setSelectedIds(new Set());
    setChangeReason("");
  }, [datasetId]);

  useEffect(() => {
    if (stageInitializedForDataset.current !== datasetId && !baselineQuery.isLoading) {
      stageInitializedForDataset.current = datasetId;
      setStage(hasBaseline ? (initialStage ?? "post") : "pre");
    }
  }, [baselineQuery.isLoading, datasetId, hasBaseline, initialStage]);

  useEffect(() => {
    if (!hasBaseline && stage === "post") setStage("pre");
  }, [hasBaseline, stage]);

  const toggleCandidate = (candidateId: string, selected: boolean) => {
    setSelectedIds((current) => {
      const next = new Set(current);
      if (selected) next.add(candidateId);
      else next.delete(candidateId);
      return next;
    });
  };

  const updateCandidate = async (candidateId: string, input: UpdateInvestmentCandidateInput) => {
    candidateMutation.reset();
    await candidateMutation.mutateAsync({ candidateId, input });
  };

  const confirmBaseline = async () => {
    const candidateIds = [...selectedIds].filter((candidateId) => verifiedIds.has(candidateId));
    if (!candidateIds.length) return;
    baselineMutation.reset();
    try {
      await baselineMutation.mutateAsync({
        candidateIds,
        ...(changeReason.trim() ? { changeReason: changeReason.trim() } : {}),
      });
      setSelectedIds(new Set());
      setChangeReason("");
    } catch {
      // The mutation error is rendered by InvestmentBaselineCard.
    }
  };

  const reviseBaseline = async (input: ReviseInvestmentBaselineInput) => {
    reviseBaselineMutation.reset();
    await reviseBaselineMutation.mutateAsync(input);
  };

  const firstLoad = targetQuery.isLoading && candidatesQuery.isLoading && baselineQuery.isLoading;
  if (firstLoad) {
    return (
      <div className="flex min-h-[420px] items-center justify-center gap-2 text-sm text-[var(--pf-ink-secondary)]">
        <Loader2 className="size-4 animate-spin" />
        {t("prePost.loading")}
      </div>
    );
  }

  const queryErrors = [
    targetQuery.error,
    candidatesQuery.error,
    baselineQuery.error,
    baselinesQuery.error,
  ]
    .map(errorText)
    .filter(Boolean);
  const extractionDataSummary = extractionMutation.data?.summary ?? null;
  const rawCandidateCount = numericSummaryValue(extractionDataSummary, [
    "raw_candidate_count",
    "rawCandidateCount",
  ]);
  const resultCandidateCount =
    numericSummaryValue(extractionDataSummary, ["candidate_count", "candidateCount"]) ??
    extractionMutation.data?.candidates.length;
  const extractionStatus = stringSummaryValue(extractionDataSummary, "status");
  const extractedCategoryCount = numericSummaryValue(extractionDataSummary, [
    "recognized_category_count",
    "recognizedCategoryCount",
  ]);
  const extractionIncomplete = ["partial", "no_candidates"].includes(extractionStatus);
  const summary = extractionMutation.data
    ? extractionIncomplete
      ? t("prePost.extract.partial", {
          count: extractedCategoryCount ?? resultCandidateCount ?? 0,
          total: 5,
        })
      : rawCandidateCount !== undefined
        ? t("prePost.extract.decisionComplete", {
            rawCount: rawCandidateCount,
            count: resultCandidateCount ?? 0,
          })
        : extractionSummary(extractionDataSummary) ||
          t("prePost.extract.complete", { count: resultCandidateCount ?? 0 })
    : "";
  const extractionDisabled = extractionMutation.isPending || !targetQuery.data;

  const onStageKeyDown = (event: KeyboardEvent<HTMLButtonElement>) => {
    if (event.key === "ArrowLeft") {
      event.preventDefault();
      setStage("pre");
      preTabRef.current?.focus();
    }
    if (event.key === "ArrowRight" && hasBaseline) {
      event.preventDefault();
      setStage("post");
      postTabRef.current?.focus();
    }
  };

  return (
    <section
      aria-label={t("prePost.title")}
      className="min-h-0 flex-1 overflow-y-auto bg-[var(--pf-canvas)]"
    >
      <div className="mx-auto max-w-[1320px] space-y-5 p-4 lg:p-6">
        <header className="flex flex-col gap-4 border-b border-[var(--pf-line)] pb-5 lg:flex-row lg:items-end lg:justify-between">
          <div>
            <div className="flex items-center gap-2 text-[10px] font-semibold tracking-[0.12em] text-[var(--pf-accent)]">
              <Database className="size-3.5" /> {t("prePost.eyebrow")}
            </div>
            <h1 className="mt-2 text-xl font-semibold tracking-tight text-[var(--pf-ink)]">
              {t("prePost.title")}
            </h1>
            <p className="mt-1 max-w-2xl text-xs leading-5 text-[var(--pf-ink-secondary)]">
              {t("prePost.description")}
            </p>
          </div>
          {stage === "pre" ? (
            <button
              className="pf-primary-button shrink-0"
              disabled={extractionDisabled}
              onClick={() => extractionMutation.mutate()}
              type="button"
            >
              {extractionMutation.isPending ? (
                <Loader2 className="size-3.5 animate-spin" />
              ) : candidates.length ? (
                <RefreshCw className="size-3.5" />
              ) : (
                <ScanSearch className="size-3.5" />
              )}
              {extractionMutation.isPending
                ? t("prePost.extract.parsing")
                : candidates.length
                  ? t("prePost.extract.reparse")
                  : t("prePost.extract.parse")}
            </button>
          ) : null}
        </header>

        <nav
          aria-label={t("prePost.stage.navigation")}
          className="grid gap-1 rounded-xl border border-[var(--pf-line)] bg-[var(--pf-panel-subtle)] p-1 sm:grid-cols-2"
          role="tablist"
        >
          <button
            aria-controls="investment-pre-panel"
            aria-label={t("prePost.stage.pre")}
            aria-selected={stage === "pre"}
            className={cn(
              "flex min-h-14 items-center gap-3 rounded-lg px-4 text-left outline-none transition-[background-color,color,transform] duration-200 active:scale-[0.99] focus-visible:ring-2 focus-visible:ring-[var(--pf-accent)]",
              stage === "pre"
                ? "bg-[var(--pf-panel-raised)] text-[var(--pf-ink)] shadow-[var(--pf-shadow)]"
                : "text-[var(--pf-ink-secondary)] hover:bg-[var(--pf-panel-raised)]/65",
            )}
            id="investment-pre-tab"
            onClick={() => setStage("pre")}
            onKeyDown={onStageKeyDown}
            ref={preTabRef}
            role="tab"
            tabIndex={stage === "pre" ? 0 : -1}
            type="button"
          >
            <FileCheck2 className="size-4 shrink-0" />
            <span>
              <span className="block text-xs font-semibold">{t("prePost.stage.pre")}</span>
              <span className="mt-0.5 block text-[9px] text-[var(--pf-ink-muted)]">
                {t("prePost.stage.preDescription")}
              </span>
            </span>
          </button>
          <button
            aria-controls="investment-post-panel"
            aria-label={t("prePost.stage.post")}
            aria-selected={stage === "post"}
            className={cn(
              "flex min-h-14 items-center gap-3 rounded-lg px-4 text-left outline-none transition-[background-color,color,transform] duration-200 active:scale-[0.99] focus-visible:ring-2 focus-visible:ring-[var(--pf-accent)] disabled:cursor-not-allowed disabled:opacity-45",
              stage === "post"
                ? "bg-[var(--pf-panel-raised)] text-[var(--pf-ink)] shadow-[var(--pf-shadow)]"
                : "text-[var(--pf-ink-secondary)] hover:bg-[var(--pf-panel-raised)]/65",
            )}
            disabled={!hasBaseline}
            id="investment-post-tab"
            onClick={() => setStage("post")}
            onKeyDown={onStageKeyDown}
            ref={postTabRef}
            role="tab"
            tabIndex={stage === "post" ? 0 : -1}
            type="button"
          >
            <Timeline className="size-4 shrink-0" />
            <span>
              <span className="block text-xs font-semibold">{t("prePost.stage.post")}</span>
              <span className="mt-0.5 block text-[9px] text-[var(--pf-ink-muted)]">
                {hasBaseline
                  ? t("prePost.stage.postDescription", {
                      version: baselineQuery.data?.versionNo,
                    })
                  : t("prePost.stage.postLocked")}
              </span>
            </span>
          </button>
        </nav>

        {queryErrors.length ? (
          <div className="flex items-start gap-2 rounded-lg border border-[var(--pf-danger-ink)]/20 bg-[var(--pf-danger-soft)] px-3 py-2 text-xs text-[var(--pf-danger-ink)]">
            <AlertTriangle className="mt-0.5 size-3.5 shrink-0" />
            <span>{queryErrors.join("；")}</span>
          </div>
        ) : null}

        {stage === "pre" ? (
          <div
            aria-labelledby="investment-pre-tab"
            className="space-y-5"
            id="investment-pre-panel"
            role="tabpanel"
          >
            {extractionMutation.isError ? (
              <div className="rounded-lg bg-[var(--pf-danger-soft)] px-3 py-2 text-xs text-[var(--pf-danger-ink)]">
                {errorText(extractionMutation.error) || t("prePost.extract.failed")}
              </div>
            ) : summary ? (
              <div
                className={cn(
                  "rounded-lg px-3 py-2 text-xs",
                  extractionIncomplete
                    ? "bg-[var(--pf-warning-soft)] text-[var(--pf-warning-ink)]"
                    : "bg-[var(--pf-success-soft)] text-[var(--pf-success-ink)]",
                )}
              >
                {summary}
              </div>
            ) : null}

            <InvestmentTargetCard
              error={errorText(targetMutation.error)}
              onSave={async (input) => {
                targetMutation.reset();
                await targetMutation.mutateAsync(input);
              }}
              pending={targetMutation.isPending}
              target={targetQuery.data}
            />

            <section
              aria-label={t("prePost.summary.title")}
              className="grid overflow-hidden rounded-xl border border-[var(--pf-line)] bg-[var(--pf-line)] sm:grid-cols-3"
            >
              {[
                [t("prePost.summary.fixedFields"), 5],
                [t("prePost.summary.recognized"), recognizedCount],
                [t("prePost.summary.pendingReview"), pendingConfirmationCount],
              ].map(([label, value]) => (
                <div className="bg-[var(--pf-panel-raised)] px-4 py-3" key={String(label)}>
                  <p className="text-[10px] text-[var(--pf-ink-muted)]">{label}</p>
                  <p className="mt-1 text-xl font-semibold tabular-nums text-[var(--pf-ink)]">
                    {value}
                  </p>
                </div>
              ))}
            </section>

            {!targetQuery.data ? (
              <p className="rounded-lg bg-[var(--pf-review-soft)] px-3 py-2 text-xs text-[var(--pf-review-ink)]">
                {t("prePost.candidates.saveTargetFirst")}
              </p>
            ) : null}

            {candidatesQuery.isLoading ? (
              <div className="grid gap-3 rounded-xl border border-[var(--pf-line)] bg-[var(--pf-panel-raised)] p-4 lg:grid-cols-2">
                {Array.from({ length: 5 }, (_, index) => (
                  <div
                    className={cn(
                      "h-40 animate-pulse rounded-lg bg-[var(--pf-panel-subtle)]",
                      index === 4 && "lg:col-span-2",
                    )}
                    key={index}
                  />
                ))}
              </div>
            ) : (
              <InvestmentCandidateReview
                candidates={candidates}
                datasetId={datasetId}
                mutationError={errorText(candidateMutation.error)}
                onSelectionChange={toggleCandidate}
                onUpdate={updateCandidate}
                pendingCandidateId={
                  candidateMutation.isPending ? candidateMutation.variables?.candidateId : undefined
                }
                selectionEnabled={!hasBaseline}
                selectedIds={selectedIds}
              />
            )}

            {baselineQuery.isLoading ? (
              <div className="h-40 animate-pulse rounded-xl bg-[var(--pf-panel-subtle)]" />
            ) : (
              <InvestmentBaselineCard
                baseline={baselineQuery.data}
                baselines={baselinesQuery.data}
                changeReason={changeReason}
                datasetId={datasetId}
                error={errorText(baselineMutation.error)}
                onChangeReason={setChangeReason}
                onConfirm={() => void confirmBaseline()}
                onResetRevisionError={() => reviseBaselineMutation.reset()}
                onRevise={reviseBaseline}
                pending={baselineMutation.isPending}
                revisionError={
                  reviseBaselineMutation.error
                    ? revisionErrorKind(reviseBaselineMutation.error) === "conflict"
                      ? t("prePost.baseline.revision.stale")
                      : revisionErrorKind(reviseBaselineMutation.error) === "no_changes"
                        ? t("prePost.baseline.revision.noChanges")
                        : errorText(reviseBaselineMutation.error)
                    : undefined
                }
                revisionErrorKind={revisionErrorKind(reviseBaselineMutation.error)}
                revisionPending={reviseBaselineMutation.isPending}
                selectedCount={selectedIds.size}
              />
            )}
          </div>
        ) : baselineQuery.data ? (
          <div aria-labelledby="investment-post-tab" id="investment-post-panel" role="tabpanel">
            <InvestmentPostTrackingPanel
              baseline={baselineQuery.data}
              datasetId={datasetId}
              initialView={initialPostView}
            />
          </div>
        ) : null}
      </div>
    </section>
  );
}
