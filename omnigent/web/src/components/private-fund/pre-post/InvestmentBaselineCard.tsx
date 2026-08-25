import {
  ArrowRight,
  CheckCircle2,
  FileClock,
  FileLock2,
  GitCompareArrows,
  History,
  Loader2,
  LockKeyhole,
  PencilLine,
  RotateCcw,
} from "lucide-react";
import { type FormEvent, useMemo, useState } from "react";
import { useTranslation } from "react-i18next";

import type {
  PrivateFundInvestmentBaseline,
  PrivateFundInvestmentCandidate,
  ReviseInvestmentBaselineFieldUpdate,
  ReviseInvestmentBaselineInput,
} from "@/lib/privateFundInvestmentApi";
import { currentAppLocale } from "@/lib/localeFormat";
import { cn } from "@/lib/utils";
import { InvestmentEvidenceSummary } from "./InvestmentEvidenceSummary";
import { InvestmentNumericDetails } from "./InvestmentNumericDetails";
import { formatInvestmentCandidateValue } from "./InvestmentCandidateReview";
import {
  investmentFieldDisplayName,
  investmentScopeDisplayName,
} from "./investmentFieldLocalization";

const NUMERIC_TYPES = new Set(["number", "money", "percent", "percentage", "ratio"]);
const EMPTY_BASELINES: PrivateFundInvestmentBaseline[] = [];

interface RevisionFieldDraft {
  key: string;
  baselineFieldId: string;
  original: PrivateFundInvestmentCandidate;
  numeric: boolean;
  value: string;
}

interface RevisionFieldDiff {
  key: string;
  name: string;
  beforeValue: string;
  afterValue: string;
  update: ReviseInvestmentBaselineFieldUpdate;
}

function formatDate(value?: string | null): string {
  if (!value) return "暂无";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value;
  return new Intl.DateTimeFormat(currentAppLocale(), {
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
  }).format(date);
}

function normalizedOptional(value: string | null | undefined): string | null {
  const normalized = value?.trim() ?? "";
  return normalized || null;
}

function createRevisionDrafts(baseline: PrivateFundInvestmentBaseline): RevisionFieldDraft[] {
  return baseline.fields.map((field, index) => {
    const hasTextValue = Boolean(field.valueText?.trim());
    const numeric =
      field.valueNumeric !== null && field.valueNumeric !== undefined
        ? true
        : !hasTextValue && NUMERIC_TYPES.has(field.valueType.toLowerCase());
    return {
      key: field.baselineFieldId || field.candidateId || String(index),
      baselineFieldId: field.baselineFieldId ?? "",
      original: field,
      numeric,
      value: numeric ? String(field.valueNumeric ?? "") : (field.valueText ?? ""),
    };
  });
}

function buildRevisionDiff(draft: RevisionFieldDraft): RevisionFieldDiff | null {
  const update: ReviseInvestmentBaselineFieldUpdate = {
    baselineFieldId: draft.baselineFieldId,
  };
  const nextCandidate: PrivateFundInvestmentCandidate = { ...draft.original };

  if (draft.numeric) {
    const rawValue = draft.value.trim();
    const value = rawValue ? Number(rawValue) : null;
    if (rawValue && !Number.isFinite(value)) return null;
    const original = draft.original.valueNumeric ?? null;
    nextCandidate.valueNumeric = value;
    if (value !== original) {
      update.valueNumeric = value;
    } else {
      return null;
    }
  } else {
    const value = normalizedOptional(draft.value);
    const original = normalizedOptional(draft.original.valueText);
    nextCandidate.valueText = value;
    if (value !== original) {
      update.valueText = value;
    } else {
      return null;
    }
  }
  return {
    key: draft.key,
    name: investmentFieldDisplayName(draft.original),
    beforeValue: formatInvestmentCandidateValue(draft.original),
    afterValue: formatInvestmentCandidateValue(nextCandidate),
    update,
  };
}

function RevisionFieldEditor({
  draft,
  index,
  disabled,
  onChange,
}: {
  draft: RevisionFieldDraft;
  index: number;
  disabled: boolean;
  onChange: (value: string) => void;
}) {
  const { t } = useTranslation();
  const name = investmentFieldDisplayName(draft.original);
  const contextItems = [
    [t("prePost.candidates.unit"), draft.original.unit],
    [t("prePost.candidates.currency"), draft.original.currency],
    [t("prePost.candidates.reportPeriod"), draft.original.reportPeriod],
    [t("prePost.candidates.scope"), investmentScopeDisplayName(draft.original.scope)],
  ].filter((item): item is [string, string] => Boolean(item[1]));

  return (
    <article className="rounded-lg border border-[var(--pf-line)] bg-[var(--pf-panel-raised)] p-4">
      <header className="flex items-start gap-3">
        <span className="font-mono text-[10px] font-semibold tracking-[0.08em] text-[var(--pf-accent)]">
          {String(index + 1).padStart(2, "0")}
        </span>
        <div className="min-w-0 flex-1">
          <h4 className="text-xs font-semibold text-[var(--pf-ink)]">{name}</h4>
          <p className="mt-1 text-[9px] text-[var(--pf-ink-muted)]">
            {t("prePost.baseline.immutableField")}
          </p>
        </div>
      </header>

      <label className="mt-4 block space-y-1.5">
        <span className="text-[9px] font-semibold text-[var(--pf-ink-muted)]">
          {t("prePost.baseline.revision.newValue")}
        </span>
        {draft.numeric ? (
          <input
            aria-label={t("prePost.baseline.revision.valueAria", { name })}
            className="pf-filter-input"
            disabled={disabled}
            inputMode="decimal"
            onChange={(event) => onChange(event.target.value)}
            value={draft.value}
          />
        ) : (
          <textarea
            aria-label={t("prePost.baseline.revision.valueAria", { name })}
            className="pf-filter-input min-h-24 resize-y py-2"
            disabled={disabled}
            onChange={(event) => onChange(event.target.value)}
            value={draft.value}
          />
        )}
      </label>

      {contextItems.length ? (
        <dl className="mt-3 flex flex-wrap gap-1.5">
          {contextItems.map(([label, value]) => (
            <div
              className="rounded-md border border-[var(--pf-line)] bg-[var(--pf-panel-subtle)] px-2 py-1 text-[9px]"
              key={label}
            >
              <dt className="inline text-[var(--pf-ink-muted)]">{label}：</dt>
              <dd className="inline font-medium text-[var(--pf-ink-secondary)]">{value}</dd>
            </div>
          ))}
        </dl>
      ) : null}

      <p className="mt-3 flex items-center gap-1.5 text-[9px] text-[var(--pf-ink-muted)]">
        <LockKeyhole className="size-3" />
        {t("prePost.baseline.revision.evidencePreserved")}
      </p>
    </article>
  );
}

function VersionHistory({
  baseline,
  baselines,
}: {
  baseline: PrivateFundInvestmentBaseline;
  baselines: PrivateFundInvestmentBaseline[];
}) {
  const { t } = useTranslation();
  const versions = useMemo(() => {
    const byId = new Map(
      [...baselines, baseline].map((item) => [item.baselineVersionId, item] as const),
    );
    return [...byId.values()].sort((left, right) => right.versionNo - left.versionNo);
  }, [baseline, baselines]);

  return (
    <details className="border-t border-[var(--pf-line)] bg-[var(--pf-panel-subtle)]/55">
      <summary className="flex cursor-pointer list-none items-center justify-between gap-3 px-4 py-3 text-xs font-semibold text-[var(--pf-ink)] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-[var(--pf-accent)]">
        <span className="inline-flex items-center gap-2">
          <History className="size-3.5 text-[var(--pf-accent)]" />
          {t("prePost.baseline.history.title")}
        </span>
        <span className="text-[10px] font-medium text-[var(--pf-ink-muted)]">
          {t("prePost.baseline.history.count", { count: versions.length })}
        </span>
      </summary>
      <ol className="grid gap-2 border-t border-[var(--pf-line)] px-4 py-3 sm:grid-cols-2 lg:grid-cols-3">
        {versions.map((version) => {
          const current = version.baselineVersionId === baseline.baselineVersionId;
          return (
            <li
              className={cn(
                "rounded-lg border px-3 py-3",
                current
                  ? "border-[var(--pf-accent)] bg-[var(--pf-accent-soft)]/35"
                  : "border-[var(--pf-line)] bg-[var(--pf-panel-raised)]",
              )}
              key={version.baselineVersionId}
            >
              <div className="flex items-center justify-between gap-2">
                <span className="text-xs font-semibold text-[var(--pf-ink)]">
                  V{version.versionNo}
                </span>
                {current ? (
                  <span className="rounded-md bg-[var(--pf-accent-soft)] px-2 py-0.5 text-[9px] font-semibold text-[var(--pf-accent-ink)]">
                    {t("prePost.baseline.history.current")}
                  </span>
                ) : null}
              </div>
              <p className="mt-1 text-[9px] text-[var(--pf-ink-muted)]">
                {formatDate(version.confirmedAt)}
              </p>
              <p className="mt-2 line-clamp-2 text-[10px] leading-4 text-[var(--pf-ink-secondary)]">
                {version.changeReason || t("prePost.baseline.history.noReason")}
              </p>
            </li>
          );
        })}
      </ol>
    </details>
  );
}

export function InvestmentBaselineCard({
  datasetId,
  baseline,
  baselines = EMPTY_BASELINES,
  selectedCount,
  changeReason,
  pending,
  error,
  revisionPending = false,
  revisionError,
  revisionErrorKind = "other",
  onChangeReason,
  onConfirm,
  onRevise,
  onResetRevisionError,
}: {
  datasetId: string;
  baseline: PrivateFundInvestmentBaseline | null | undefined;
  baselines?: PrivateFundInvestmentBaseline[];
  selectedCount: number;
  changeReason: string;
  pending: boolean;
  error?: string;
  revisionPending?: boolean;
  revisionError?: string;
  revisionErrorKind?: "conflict" | "no_changes" | "other";
  onChangeReason: (value: string) => void;
  onConfirm: () => void;
  onRevise?: (input: ReviseInvestmentBaselineInput) => Promise<void>;
  onResetRevisionError?: () => void;
}) {
  const { t } = useTranslation();
  const [revisionOpen, setRevisionOpen] = useState(false);
  const [revisionBaseId, setRevisionBaseId] = useState("");
  const [revisionBaseVersionNo, setRevisionBaseVersionNo] = useState(0);
  const [revisionReason, setRevisionReason] = useState("");
  const [revisionDrafts, setRevisionDrafts] = useState<RevisionFieldDraft[]>([]);
  const [localError, setLocalError] = useState("");

  const invalidNumericFields = revisionDrafts.filter(
    (draft) => draft.numeric && draft.value.trim() && !Number.isFinite(Number(draft.value)),
  );
  const blankValueFields = revisionDrafts.filter((draft) => !draft.value.trim());
  const unidentifiedFields = revisionDrafts.filter((draft) => !draft.baselineFieldId);
  const revisionDiffs = revisionDrafts
    .map(buildRevisionDiff)
    .filter((diff): diff is RevisionFieldDiff => diff !== null);
  const revisionBaseChanged = Boolean(
    revisionOpen && baseline && revisionBaseId !== baseline.baselineVersionId,
  );

  const startRevision = () => {
    if (!baseline) return;
    onResetRevisionError?.();
    setRevisionBaseId(baseline.baselineVersionId);
    setRevisionBaseVersionNo(baseline.versionNo);
    setRevisionReason("");
    setRevisionDrafts(createRevisionDrafts(baseline));
    setLocalError("");
    setRevisionOpen(true);
  };

  const closeRevision = () => {
    if (revisionPending) return;
    setRevisionOpen(false);
    setLocalError("");
    onResetRevisionError?.();
  };

  const updateRevisionDraft = (index: number, value: string) => {
    setLocalError("");
    onResetRevisionError?.();
    setRevisionDrafts((current) =>
      current.map((draft, draftIndex) => (draftIndex === index ? { ...draft, value } : draft)),
    );
  };

  const submitRevision = async (event: FormEvent) => {
    event.preventDefault();
    if (!onRevise || revisionBaseChanged) return;
    if (unidentifiedFields.length) {
      setLocalError(t("prePost.baseline.revision.missingFieldId"));
      return;
    }
    if (blankValueFields.length) {
      setLocalError(t("prePost.baseline.revision.valueRequired"));
      return;
    }
    if (invalidNumericFields.length) {
      setLocalError(t("prePost.baseline.revision.invalidNumber"));
      return;
    }
    if (!revisionReason.trim()) {
      setLocalError(t("prePost.baseline.revision.reasonRequired"));
      return;
    }
    if (!revisionDiffs.length) {
      setLocalError(t("prePost.baseline.revision.noChanges"));
      return;
    }
    setLocalError("");
    onResetRevisionError?.();
    try {
      await onRevise({
        baseBaselineVersionId: revisionBaseId,
        changeReason: revisionReason.trim(),
        fieldUpdates: revisionDiffs.map((diff) => diff.update),
      });
      setRevisionOpen(false);
      setRevisionReason("");
      setRevisionDrafts([]);
    } catch {
      // The mutation error is rendered below the revision form.
    }
  };

  const visibleRevisionError =
    revisionBaseChanged || revisionErrorKind === "conflict"
      ? t("prePost.baseline.revision.stale")
      : revisionError;
  const inlineValidationError = unidentifiedFields.length
    ? t("prePost.baseline.revision.missingFieldId")
    : blankValueFields.length
      ? t("prePost.baseline.revision.valueRequired")
      : invalidNumericFields.length
        ? t("prePost.baseline.revision.invalidNumber")
        : "";

  return (
    <section className="overflow-hidden rounded-xl border border-[var(--pf-line)] bg-[var(--pf-panel-raised)] shadow-[var(--pf-shadow)]">
      <header className="flex items-start justify-between gap-3 border-b border-[var(--pf-line)] px-4 py-4 sm:px-5">
        <div>
          <p className="pf-section-label">{t("prePost.baseline.eyebrow")}</p>
          <h2 className="mt-1 text-sm font-semibold tracking-tight text-[var(--pf-ink)]">
            {t("prePost.baseline.title")}
          </h2>
        </div>
        {baseline ? (
          <span className="inline-flex items-center gap-1.5 rounded-md bg-[var(--pf-success-soft)] px-2.5 py-1.5 text-[10px] font-semibold text-[var(--pf-success-ink)]">
            <CheckCircle2 className="size-3" />V{baseline.versionNo}
          </span>
        ) : (
          <FileLock2 className="size-4 text-[var(--pf-ink-muted)]" />
        )}
      </header>

      {baseline ? (
        <div>
          <dl className="grid gap-px bg-[var(--pf-line)] sm:grid-cols-3">
            <div className="bg-[var(--pf-panel-raised)] px-4 py-3">
              <dt className="text-[9px] text-[var(--pf-ink-muted)]">
                {t("prePost.baseline.version")}
              </dt>
              <dd className="mt-1 text-sm font-semibold text-[var(--pf-ink)]">
                V{baseline.versionNo}
              </dd>
            </div>
            <div className="bg-[var(--pf-panel-raised)] px-4 py-3">
              <dt className="text-[9px] text-[var(--pf-ink-muted)]">
                {t("prePost.baseline.confirmedAt")}
              </dt>
              <dd className="mt-1 text-xs font-medium text-[var(--pf-ink)]">
                {formatDate(baseline.confirmedAt)}
              </dd>
            </div>
            <div className="bg-[var(--pf-panel-raised)] px-4 py-3">
              <dt className="text-[9px] text-[var(--pf-ink-muted)]">
                {t("prePost.baseline.fieldCount")}
              </dt>
              <dd className="mt-1 text-sm font-semibold tabular-nums text-[var(--pf-ink)]">
                {baseline.fields.length}
              </dd>
            </div>
          </dl>
          {baseline.changeReason ? (
            <p className="border-t border-[var(--pf-line)] px-4 py-3 text-xs leading-5 text-[var(--pf-ink-secondary)]">
              <span className="font-semibold text-[var(--pf-ink)]">
                {t("prePost.baseline.changeReason")}：
              </span>
              {baseline.changeReason}
            </p>
          ) : null}
          <ol className="grid gap-3 border-t border-[var(--pf-line)] p-3 sm:p-4 lg:grid-cols-2">
            {baseline.fields.map((field, index) => (
              <li className="min-w-0" key={field.baselineFieldId || field.candidateId || index}>
                <article className="h-full rounded-lg border border-[var(--pf-line)] bg-[var(--pf-panel-raised)] px-4 py-4">
                  <header className="flex items-start gap-3">
                    <span className="font-mono text-[10px] font-semibold tracking-[0.08em] text-[var(--pf-ink-muted)]">
                      {String(index + 1).padStart(2, "0")}
                    </span>
                    <div className="min-w-0 flex-1">
                      <p className="text-xs font-semibold text-[var(--pf-ink)]">
                        {investmentFieldDisplayName(field)}
                      </p>
                      <p className="mt-1 text-[9px] text-[var(--pf-ink-muted)]">
                        {[field.reportPeriod, investmentScopeDisplayName(field.scope)]
                          .filter(Boolean)
                          .join(" · ") || t("prePost.baseline.immutableField")}
                      </p>
                    </div>
                    <span className="inline-flex shrink-0 items-center gap-1 text-[9px] font-medium text-[var(--pf-ink-muted)]">
                      <LockKeyhole className="size-3" />
                      {t("prePost.baseline.readOnly")}
                    </span>
                  </header>
                  <p
                    className={cn(
                      "mt-4 tabular-nums text-[var(--pf-ink)]",
                      field.valueNumeric !== null && field.valueNumeric !== undefined
                        ? "font-mono text-xl font-semibold leading-7 tracking-tight"
                        : "text-xs font-medium leading-5",
                    )}
                  >
                    {formatInvestmentCandidateValue(field)}
                  </p>
                  <InvestmentNumericDetails candidate={field} compact />
                  <div className="mt-3">
                    <InvestmentEvidenceSummary
                      compact
                      datasetId={datasetId}
                      evidence={field.evidence}
                    />
                  </div>
                </article>
              </li>
            ))}
          </ol>

          <VersionHistory baseline={baseline} baselines={baselines} />

          <div className="flex flex-col gap-3 border-t border-[var(--pf-line)] bg-[var(--pf-panel-subtle)] px-4 py-3 sm:flex-row sm:items-center sm:justify-between">
            <p className="max-w-3xl text-[10px] leading-4 text-[var(--pf-ink-muted)]">
              {t("prePost.baseline.readOnlyHint")}
            </p>
            {!revisionOpen ? (
              <button
                className="pf-secondary-button shrink-0 text-[var(--pf-accent-ink)]"
                onClick={startRevision}
                type="button"
              >
                <PencilLine className="size-3.5" />
                {t("prePost.baseline.revision.start", { version: baseline.versionNo + 1 })}
              </button>
            ) : null}
          </div>

          {!revisionOpen && revisionError ? (
            <p
              className={cn(
                "border-t border-[var(--pf-line)] px-4 py-3 text-xs",
                revisionErrorKind === "no_changes"
                  ? "bg-[var(--pf-review-soft)] text-[var(--pf-review-ink)]"
                  : "bg-[var(--pf-danger-soft)] text-[var(--pf-danger-ink)]",
              )}
            >
              {visibleRevisionError}
            </p>
          ) : null}

          {revisionOpen ? (
            <form
              className="border-t border-[var(--pf-line-strong)] bg-[var(--pf-panel-subtle)] p-4 sm:p-5"
              onSubmit={submitRevision}
            >
              <header className="flex flex-col gap-3 sm:flex-row sm:items-start sm:justify-between">
                <div>
                  <p className="pf-section-label">{t("prePost.baseline.revision.eyebrow")}</p>
                  <h3 className="mt-1 flex items-center gap-2 text-sm font-semibold text-[var(--pf-ink)]">
                    V{revisionBaseVersionNo}
                    <ArrowRight className="size-3.5 text-[var(--pf-accent)]" />V
                    {revisionBaseVersionNo + 1}
                  </h3>
                  <p className="mt-1 max-w-2xl text-[10px] leading-4 text-[var(--pf-ink-muted)]">
                    {t("prePost.baseline.revision.description")}
                  </p>
                </div>
                <button
                  className="pf-secondary-button shrink-0"
                  disabled={revisionPending}
                  onClick={closeRevision}
                  type="button"
                >
                  {t("common.cancel")}
                </button>
              </header>

              {revisionBaseChanged ? (
                <div className="mt-4 flex flex-col gap-3 rounded-lg border border-[var(--pf-danger-ink)]/20 bg-[var(--pf-danger-soft)] px-3 py-3 text-xs text-[var(--pf-danger-ink)] sm:flex-row sm:items-center sm:justify-between">
                  <span>{t("prePost.baseline.revision.stale")}</span>
                  <button
                    className="pf-secondary-button shrink-0"
                    onClick={startRevision}
                    type="button"
                  >
                    <RotateCcw className="size-3.5" />
                    {t("prePost.baseline.revision.reloadLatest", {
                      version: baseline.versionNo,
                    })}
                  </button>
                </div>
              ) : null}

              <div className="mt-4 grid gap-3 lg:grid-cols-2">
                {revisionDrafts.map((draft, index) => (
                  <RevisionFieldEditor
                    disabled={revisionPending || revisionBaseChanged}
                    draft={draft}
                    index={index}
                    key={draft.key}
                    onChange={(value) => updateRevisionDraft(index, value)}
                  />
                ))}
              </div>

              <section
                aria-label={t("prePost.baseline.revision.diffTitle")}
                className="mt-4 overflow-hidden rounded-lg border border-[var(--pf-line)] bg-[var(--pf-panel-raised)]"
                data-testid="baseline-revision-diff"
              >
                <header className="flex items-center justify-between gap-3 border-b border-[var(--pf-line)] px-4 py-3">
                  <div className="flex items-center gap-2">
                    <GitCompareArrows className="size-3.5 text-[var(--pf-accent)]" />
                    <h4 className="text-xs font-semibold text-[var(--pf-ink)]">
                      {t("prePost.baseline.revision.diffTitle")}
                    </h4>
                  </div>
                  <span className="text-[10px] font-medium text-[var(--pf-ink-muted)]">
                    {t("prePost.baseline.revision.changedCount", {
                      count: revisionDiffs.length,
                    })}
                  </span>
                </header>
                {revisionDiffs.length ? (
                  <ol className="divide-y divide-[var(--pf-line)]">
                    {revisionDiffs.map((diff) => (
                      <li className="px-4 py-3" key={diff.key}>
                        <p className="text-xs font-semibold text-[var(--pf-ink)]">{diff.name}</p>
                        <div className="mt-2 grid items-center gap-2 text-xs sm:grid-cols-[1fr_auto_1fr]">
                          <span className="rounded-md bg-[var(--pf-panel-subtle)] px-2.5 py-2 text-[var(--pf-ink-secondary)] line-through decoration-[var(--pf-danger-ink)]/55">
                            {diff.beforeValue}
                          </span>
                          <ArrowRight className="mx-auto size-3.5 text-[var(--pf-accent)]" />
                          <span className="rounded-md bg-[var(--pf-success-soft)] px-2.5 py-2 font-semibold text-[var(--pf-success-ink)]">
                            {diff.afterValue}
                          </span>
                        </div>
                      </li>
                    ))}
                  </ol>
                ) : (
                  <p className="flex items-center gap-2 px-4 py-4 text-xs text-[var(--pf-ink-muted)]">
                    <FileClock className="size-3.5" />
                    {t("prePost.baseline.revision.noChanges")}
                  </p>
                )}
              </section>

              <label className="mt-4 block space-y-1.5">
                <span className="text-[10px] font-semibold text-[var(--pf-ink-muted)]">
                  {t("prePost.baseline.revision.reason")}
                </span>
                <textarea
                  aria-label={t("prePost.baseline.revision.reason")}
                  className="pf-filter-input min-h-20 resize-y py-2"
                  disabled={revisionPending || revisionBaseChanged}
                  onChange={(event) => {
                    setLocalError("");
                    onResetRevisionError?.();
                    setRevisionReason(event.target.value);
                  }}
                  placeholder={t("prePost.baseline.revision.reasonPlaceholder")}
                  value={revisionReason}
                />
              </label>

              {localError || visibleRevisionError || inlineValidationError ? (
                <p
                  className={cn(
                    "mt-3 rounded-lg px-3 py-2 text-xs",
                    revisionErrorKind === "no_changes" && !localError
                      ? "bg-[var(--pf-review-soft)] text-[var(--pf-review-ink)]"
                      : "bg-[var(--pf-danger-soft)] text-[var(--pf-danger-ink)]",
                  )}
                >
                  {localError || visibleRevisionError || inlineValidationError}
                </p>
              ) : null}

              <footer className="mt-4 flex flex-col gap-3 border-t border-[var(--pf-line)] pt-4 sm:flex-row sm:items-center sm:justify-between">
                <p className="text-[10px] leading-4 text-[var(--pf-ink-muted)]">
                  {t("prePost.baseline.revision.publishHint", {
                    version: revisionBaseVersionNo + 1,
                  })}
                </p>
                <button
                  className="pf-primary-button shrink-0"
                  disabled={
                    revisionPending ||
                    revisionBaseChanged ||
                    unidentifiedFields.length > 0 ||
                    blankValueFields.length > 0 ||
                    invalidNumericFields.length > 0 ||
                    !revisionReason.trim() ||
                    revisionDiffs.length === 0
                  }
                  type="submit"
                >
                  {revisionPending ? (
                    <Loader2 className="size-3.5 animate-spin" />
                  ) : (
                    <FileLock2 className="size-3.5" />
                  )}
                  {revisionPending
                    ? t("prePost.baseline.revision.publishing")
                    : t("prePost.baseline.revision.publish", {
                        version: revisionBaseVersionNo + 1,
                      })}
                </button>
              </footer>
            </form>
          ) : null}
        </div>
      ) : (
        <div className="space-y-3 p-4">
          <p className="text-xs leading-5 text-[var(--pf-ink-secondary)]">
            {t("prePost.baseline.emptyDescription")}
          </p>
          <label className="block space-y-1.5">
            <span className="text-[10px] font-semibold text-[var(--pf-ink-muted)]">
              {t("prePost.baseline.changeReasonOptional")}
            </span>
            <input
              aria-label={t("prePost.baseline.changeReasonOptional")}
              className="pf-filter-input"
              onChange={(event) => onChangeReason(event.target.value)}
              placeholder={t("prePost.baseline.changeReasonPlaceholder")}
              value={changeReason}
            />
          </label>
          {error ? (
            <p className="rounded-lg bg-[var(--pf-danger-soft)] px-3 py-2 text-xs text-[var(--pf-danger-ink)]">
              {error}
            </p>
          ) : null}
          <div className="flex flex-wrap items-center justify-between gap-3 border-t border-[var(--pf-line)] pt-3">
            <p className="text-[10px] text-[var(--pf-ink-muted)]">
              {t("prePost.baseline.selectedForBaseline", { count: selectedCount })}
            </p>
            <button
              className="pf-primary-button"
              disabled={pending || selectedCount === 0}
              onClick={onConfirm}
              type="button"
            >
              {pending ? (
                <Loader2 className="size-3.5 animate-spin" />
              ) : (
                <FileLock2 className="size-3.5" />
              )}
              {pending ? t("prePost.baseline.generating") : t("prePost.baseline.generateV1")}
            </button>
          </div>
        </div>
      )}
    </section>
  );
}
