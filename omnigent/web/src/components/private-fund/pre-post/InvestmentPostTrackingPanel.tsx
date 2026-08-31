import {
  AlertTriangle,
  BellRing,
  Check,
  ChevronDown,
  ClipboardCheck,
  History,
  Loader2,
  RefreshCw,
  Save,
  ShieldAlert,
  SlidersHorizontal,
  X,
} from "lucide-react";
import { type FormEvent, useEffect, useMemo, useRef, useState } from "react";
import { useTranslation } from "react-i18next";

import {
  useCreatePrivateFundInvestmentPostJudgment,
  useExtractPrivateFundInvestmentPostEvent,
  usePrivateFundInvestmentPostEvents,
  usePrivateFundInvestmentPostRules,
  useUpdatePrivateFundInvestmentPostAlert,
  useUpdatePrivateFundInvestmentPostRule,
} from "@/hooks/usePrivateFundInvestmentTracking";
import type {
  PrivateFundInvestmentBaseline,
  PrivateFundInvestmentCandidate,
  PrivateFundInvestmentPostAlert,
  PrivateFundInvestmentPostComparisonMode,
  PrivateFundInvestmentPostDecision,
  PrivateFundInvestmentPostEvent,
  PrivateFundInvestmentPostObservation,
  PrivateFundInvestmentPostRule,
  PrivateFundInvestmentPostSeverity,
} from "@/lib/privateFundInvestmentApi";
import { currentAppLocale } from "@/lib/localeFormat";
import { cn } from "@/lib/utils";
import { InvestmentEvidenceSummary } from "./InvestmentEvidenceSummary";
import { InvestmentDailyTrackingPanel } from "./InvestmentDailyTrackingPanel";
import { InvestmentMetricLinkageOverview } from "./InvestmentMetricLinkageOverview";
import {
  investmentFieldDisplayName,
  investmentScopeDisplayName,
  investmentUnitDisplayName,
} from "./investmentFieldLocalization";

const RELATIVE_MODES = new Set<PrivateFundInvestmentPostComparisonMode>([
  "relative_drop",
  "relative_rise",
  "relative_abs",
]);

const COMPARISON_MODES: PrivateFundInvestmentPostComparisonMode[] = [
  "relative_drop",
  "relative_rise",
  "relative_abs",
  "absolute_below",
  "absolute_above",
];

const SEVERITIES: PrivateFundInvestmentPostSeverity[] = ["low", "medium", "high", "critical"];

const DECISIONS: PrivateFundInvestmentPostDecision[] = [
  "logic_holds",
  "adjust_baseline",
  "end_tracking",
];

function errorText(error: unknown): string | undefined {
  return error instanceof Error ? error.message : undefined;
}

function summaryText(value: Record<string, unknown> | string | null): string {
  if (typeof value === "string") return value;
  if (!value) return "";
  for (const key of ["message", "summary", "detail"]) {
    if (typeof value[key] === "string") return value[key];
  }
  return "";
}

function formatDate(value?: string | null): string {
  if (!value) return "";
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

function formatNumber(value: number): string {
  return new Intl.NumberFormat(currentAppLocale(), { maximumFractionDigits: 4 }).format(value);
}

function signedNumber(value: number): string {
  return `${value > 0 ? "+" : ""}${formatNumber(value)}`;
}

function observationDisplayName(observation: PrivateFundInvestmentPostObservation): string {
  return investmentFieldDisplayName({
    category: observation.category,
    fieldKey: observation.fieldKey,
    fieldName: observation.name,
  });
}

function formatObservationValue(
  observation: PrivateFundInvestmentPostObservation,
  baseline = false,
): string {
  const numeric = baseline ? observation.baselineValueNumeric : observation.valueNumeric;
  if (numeric !== null && numeric !== undefined) {
    return `${formatNumber(numeric)}${investmentUnitDisplayName(
      observation.unit,
      observation.currency,
    )}`;
  }
  if (!baseline && observation.valueText?.trim()) return observation.valueText.trim();
  return "暂无";
}

function formatDeviation(observation: PrivateFundInvestmentPostObservation): string {
  const values: string[] = [];
  if (observation.absoluteDeviation !== null && observation.absoluteDeviation !== undefined) {
    values.push(
      `${signedNumber(observation.absoluteDeviation)}${investmentUnitDisplayName(
        observation.unit,
        observation.currency,
      )}`,
    );
  }
  if (observation.relativeDeviation !== null && observation.relativeDeviation !== undefined) {
    values.push(`${signedNumber(observation.relativeDeviation * 100)}%`);
  }
  return values.join(" / ") || "待匹配";
}

function fieldId(field: PrivateFundInvestmentCandidate): string {
  return field.baselineFieldId || field.candidateId;
}

function comparisonStatusStyle(status: string): string {
  if (["triggered", "breached", "alert"].includes(status)) {
    return "bg-[var(--pf-danger-soft)] text-[var(--pf-danger-ink)]";
  }
  if (["within_threshold", "normal", "matched", "comparable"].includes(status)) {
    return "bg-[var(--pf-success-soft)] text-[var(--pf-success-ink)]";
  }
  return "bg-[var(--pf-review-soft)] text-[var(--pf-review-ink)]";
}

function alertPriorityStyle(priority: string): string {
  if (priority === "critical" || priority === "high") {
    return "bg-[var(--pf-danger-soft)] text-[var(--pf-danger-ink)]";
  }
  if (priority === "medium") {
    return "bg-[var(--pf-review-soft)] text-[var(--pf-review-ink)]";
  }
  return "bg-[var(--pf-panel-subtle)] text-[var(--pf-ink-secondary)]";
}

function RuleEditor({
  field,
  rule,
  mutation,
}: {
  field: PrivateFundInvestmentCandidate;
  rule?: PrivateFundInvestmentPostRule;
  mutation: ReturnType<typeof useUpdatePrivateFundInvestmentPostRule>;
}) {
  const { t } = useTranslation();
  const baselineFieldId = fieldId(field);
  const displayName = investmentFieldDisplayName(field);
  const initialMode = (rule?.comparisonMode ??
    "relative_drop") as PrivateFundInvestmentPostComparisonMode;
  const [comparisonMode, setComparisonMode] =
    useState<PrivateFundInvestmentPostComparisonMode>(initialMode);
  const [threshold, setThreshold] = useState(rule ? String(rule.thresholdNumeric) : "");
  const [severity, setSeverity] = useState<PrivateFundInvestmentPostSeverity>(
    (rule?.severity ?? "medium") as PrivateFundInvestmentPostSeverity,
  );
  const [active, setActive] = useState(rule?.active ?? true);
  const [validationError, setValidationError] = useState("");

  useEffect(() => {
    setComparisonMode(
      (rule?.comparisonMode ?? "relative_drop") as PrivateFundInvestmentPostComparisonMode,
    );
    setThreshold(rule ? String(rule.thresholdNumeric) : "");
    setSeverity((rule?.severity ?? "medium") as PrivateFundInvestmentPostSeverity);
    setActive(rule?.active ?? true);
  }, [rule]);

  const pending = mutation.isPending && mutation.variables?.baselineFieldId === baselineFieldId;
  const saved = mutation.data?.baselineFieldId === baselineFieldId && !mutation.isPending;
  const mutationError =
    mutation.variables?.baselineFieldId === baselineFieldId ? errorText(mutation.error) : undefined;
  const relative = RELATIVE_MODES.has(comparisonMode);

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    const numeric = Number(threshold);
    if (!threshold.trim() || !Number.isFinite(numeric) || (relative && numeric < 0)) {
      setValidationError(t("prePost.post.rules.invalidThreshold"));
      return;
    }
    setValidationError("");
    mutation.reset();
    try {
      await mutation.mutateAsync({
        baselineFieldId,
        input: { comparisonMode, thresholdNumeric: numeric, severity, active },
      });
    } catch {
      // The mutation error remains visible in this form.
    }
  };

  return (
    <form
      className="grid gap-3 border-t border-[var(--pf-line)] px-4 py-3 first:border-t-0 lg:grid-cols-[minmax(160px,1fr)_minmax(150px,0.9fr)_minmax(120px,0.6fr)_minmax(110px,0.55fr)_auto] lg:items-end"
      onSubmit={submit}
    >
      <div className="min-w-0 lg:self-center">
        <p className="truncate text-xs font-semibold text-[var(--pf-ink)]">{displayName}</p>
        <p className="mt-1 truncate font-mono text-[10px] tabular-nums text-[var(--pf-ink-muted)]">
          {t("prePost.post.rules.baselineValue", {
            value:
              field.valueNumeric === null || field.valueNumeric === undefined
                ? t("prePost.post.notAvailable")
                : `${formatNumber(field.valueNumeric)}${investmentUnitDisplayName(
                    field.unit,
                    field.currency,
                  )}`,
          })}
        </p>
      </div>
      <label className="space-y-1">
        <span className="text-[9px] font-semibold text-[var(--pf-ink-muted)]">
          {t("prePost.post.rules.mode")}
        </span>
        <select
          aria-label={t("prePost.post.rules.modeFor", { name: displayName })}
          className="pf-filter-input"
          onChange={(event) =>
            setComparisonMode(event.target.value as PrivateFundInvestmentPostComparisonMode)
          }
          value={comparisonMode}
        >
          {COMPARISON_MODES.map((mode) => (
            <option key={mode} value={mode}>
              {t(`prePost.post.rules.modes.${mode}`)}
            </option>
          ))}
        </select>
      </label>
      <label className="space-y-1">
        <span className="text-[9px] font-semibold text-[var(--pf-ink-muted)]">
          {t("prePost.post.rules.threshold", {
            unit: relative
              ? "%"
              : investmentUnitDisplayName(field.unit, field.currency) ||
                t("prePost.post.rules.originalUnit"),
          })}
        </span>
        <input
          aria-label={t("prePost.post.rules.thresholdFor", { name: displayName })}
          className="pf-filter-input font-mono tabular-nums"
          inputMode="decimal"
          min={relative ? "0" : undefined}
          onChange={(event) => setThreshold(event.target.value)}
          step="any"
          type="number"
          value={threshold}
        />
      </label>
      <label className="space-y-1">
        <span className="text-[9px] font-semibold text-[var(--pf-ink-muted)]">
          {t("prePost.post.rules.severity")}
        </span>
        <select
          aria-label={t("prePost.post.rules.severityFor", { name: displayName })}
          className="pf-filter-input"
          onChange={(event) => setSeverity(event.target.value as PrivateFundInvestmentPostSeverity)}
          value={severity}
        >
          {SEVERITIES.map((item) => (
            <option key={item} value={item}>
              {t(`prePost.post.severity.${item}`)}
            </option>
          ))}
        </select>
      </label>
      <div className="flex flex-wrap items-center gap-3 lg:justify-end">
        <label className="inline-flex cursor-pointer items-center gap-2 text-[10px] font-semibold text-[var(--pf-ink-secondary)]">
          <input
            aria-label={t("prePost.post.rules.activeFor", { name: displayName })}
            checked={active}
            className="size-4 accent-[var(--pf-accent)]"
            onChange={(event) => setActive(event.target.checked)}
            type="checkbox"
          />
          {t("prePost.post.rules.active")}
        </label>
        <button
          aria-label={t("prePost.post.rules.saveFor", { name: displayName })}
          className="pf-secondary-button"
          disabled={pending}
          type="submit"
        >
          {pending ? <Loader2 className="size-3.5 animate-spin" /> : <Save className="size-3.5" />}
          {t("common.save")}
        </button>
      </div>
      {validationError || mutationError ? (
        <p className="text-xs text-[var(--pf-danger-ink)] lg:col-span-5">
          {validationError || mutationError}
        </p>
      ) : saved ? (
        <p className="text-[10px] text-[var(--pf-success-ink)] lg:col-span-5">
          {t("prePost.post.rules.saved")}
        </p>
      ) : null}
    </form>
  );
}

function AlertRow({
  alert,
  mutation,
}: {
  alert: PrivateFundInvestmentPostAlert;
  mutation: ReturnType<typeof useUpdatePrivateFundInvestmentPostAlert>;
}) {
  const { t } = useTranslation();
  const pending = mutation.isPending && mutation.variables?.alertId === alert.alertId;
  const actionable = alert.status === "new";

  return (
    <article className="flex flex-col gap-3 border-t border-[var(--pf-line)] px-4 py-3 first:border-t-0 sm:flex-row sm:items-start sm:justify-between">
      <div className="min-w-0">
        <div className="flex flex-wrap items-center gap-2">
          <span
            className={cn(
              "rounded-full px-2 py-0.5 text-[9px] font-semibold",
              alertPriorityStyle(alert.priority),
            )}
          >
            {t(`prePost.post.severity.${alert.priority}`, { defaultValue: alert.priority })}
          </span>
          <span className="rounded-full bg-[var(--pf-panel-subtle)] px-2 py-0.5 text-[9px] font-semibold text-[var(--pf-ink-secondary)]">
            {t(`prePost.post.alerts.status.${alert.status}`, { defaultValue: alert.status })}
          </span>
          <h5 className="text-xs font-semibold text-[var(--pf-ink)]">
            {alert.title || t("prePost.post.alerts.untitled")}
          </h5>
        </div>
        {alert.summary ? (
          <p className="mt-1 text-[10px] leading-4 text-[var(--pf-ink-secondary)]">
            {alert.summary}
          </p>
        ) : null}
      </div>
      {actionable ? (
        <div className="flex shrink-0 gap-2">
          <button
            className="pf-secondary-button"
            disabled={pending}
            onClick={() => mutation.mutate({ alertId: alert.alertId, status: "acknowledged" })}
            type="button"
          >
            {pending ? (
              <Loader2 className="size-3.5 animate-spin" />
            ) : (
              <Check className="size-3.5" />
            )}
            {t("prePost.post.alerts.acknowledge")}
          </button>
          <button
            className="pf-secondary-button"
            disabled={pending}
            onClick={() => mutation.mutate({ alertId: alert.alertId, status: "dismissed" })}
            type="button"
          >
            <X className="size-3.5" />
            {t("prePost.post.alerts.dismiss")}
          </button>
        </div>
      ) : null}
    </article>
  );
}

function ObservationRow({
  datasetId,
  observation,
  replacementSelected,
  showReplacement,
  onReplacementChange,
}: {
  datasetId: string;
  observation: PrivateFundInvestmentPostObservation;
  replacementSelected: boolean;
  showReplacement: boolean;
  onReplacementChange: (selected: boolean) => void;
}) {
  const { t } = useTranslation();
  const displayName = observationDisplayName(observation);
  const context = [observation.period, investmentScopeDisplayName(observation.scope)].filter(
    Boolean,
  );

  return (
    <article className="border-t border-[var(--pf-line)] px-4 py-3 first:border-t-0">
      <div className="grid gap-3 lg:grid-cols-[minmax(170px,1fr)_minmax(130px,0.75fr)_minmax(130px,0.75fr)_minmax(130px,0.7fr)_minmax(90px,0.5fr)] lg:items-start">
        <div className="min-w-0">
          <div className="flex items-start gap-2">
            {showReplacement ? (
              <input
                aria-label={t("prePost.post.judgment.replaceWith", { name: displayName })}
                checked={replacementSelected}
                className="mt-0.5 size-4 shrink-0 accent-[var(--pf-accent)]"
                onChange={(event) => onReplacementChange(event.target.checked)}
                type="checkbox"
              />
            ) : null}
            <div className="min-w-0">
              <h5 className="text-xs font-semibold text-[var(--pf-ink)]">{displayName}</h5>
              {context.length ? (
                <p className="mt-1 truncate text-[9px] text-[var(--pf-ink-muted)]">
                  {context.join(" · ")}
                </p>
              ) : null}
            </div>
          </div>
        </div>
        <div>
          <p className="text-[9px] text-[var(--pf-ink-muted)] lg:hidden">
            {t("prePost.post.observations.baseline")}
          </p>
          <p className="font-mono text-xs font-semibold tabular-nums text-[var(--pf-ink)]">
            {formatObservationValue(observation, true)}
          </p>
        </div>
        <div>
          <p className="text-[9px] text-[var(--pf-ink-muted)] lg:hidden">
            {t("prePost.post.observations.latest")}
          </p>
          <p className="font-mono text-xs font-semibold tabular-nums text-[var(--pf-ink)]">
            {formatObservationValue(observation)}
          </p>
        </div>
        <div>
          <p className="text-[9px] text-[var(--pf-ink-muted)] lg:hidden">
            {t("prePost.post.observations.deviation")}
          </p>
          <p className="font-mono text-xs tabular-nums text-[var(--pf-ink-secondary)]">
            {formatDeviation(observation)}
          </p>
        </div>
        <div className="lg:text-right">
          <span
            className={cn(
              "inline-flex rounded-full px-2 py-0.5 text-[9px] font-semibold",
              comparisonStatusStyle(observation.comparisonStatus),
            )}
          >
            {t(`prePost.post.comparisonStatus.${observation.comparisonStatus}`, {
              defaultValue: observation.comparisonStatus,
            })}
          </span>
        </div>
      </div>
      <details className="mt-3 rounded-lg border border-[var(--pf-line)] bg-[var(--pf-panel-subtle)]">
        <summary className="cursor-pointer list-none px-3 py-2 text-[10px] font-semibold text-[var(--pf-accent-ink)]">
          {t("prePost.post.observations.evidence", { count: observation.evidence.length })}
        </summary>
        <div className="border-t border-[var(--pf-line)] p-3">
          <InvestmentEvidenceSummary
            compact
            datasetId={datasetId}
            evidence={observation.evidence}
          />
        </div>
      </details>
    </article>
  );
}

function ExistingJudgment({ event }: { event: PrivateFundInvestmentPostEvent }) {
  const { t } = useTranslation();
  if (!event.judgment) return null;
  return (
    <div className="border-t border-[var(--pf-line)] bg-[var(--pf-success-soft)] px-4 py-3">
      <div className="flex flex-wrap items-center gap-2">
        <ClipboardCheck className="size-4 text-[var(--pf-success-ink)]" />
        <p className="text-xs font-semibold text-[var(--pf-success-ink)]">
          {t("prePost.post.judgment.recorded")}
        </p>
        <span className="text-[10px] text-[var(--pf-success-ink)]">
          {t(`prePost.post.judgment.decisions.${event.judgment.decision}`, {
            defaultValue: event.judgment.decision,
          })}
        </span>
      </div>
      <p className="mt-1 text-xs leading-5 text-[var(--pf-ink-secondary)]">{event.judgment.note}</p>
    </div>
  );
}

function EventDetail({
  datasetId,
  event,
  alertMutation,
  judgmentMutation,
}: {
  datasetId: string;
  event: PrivateFundInvestmentPostEvent;
  alertMutation: ReturnType<typeof useUpdatePrivateFundInvestmentPostAlert>;
  judgmentMutation: ReturnType<typeof useCreatePrivateFundInvestmentPostJudgment>;
}) {
  const { t } = useTranslation();
  const [decision, setDecision] = useState<PrivateFundInvestmentPostDecision>("logic_holds");
  const [note, setNote] = useState("");
  const [selectedObservationIds, setSelectedObservationIds] = useState<Set<string>>(new Set());
  const eligibleReplacements = useMemo(
    () =>
      event.observations.filter(
        (item) =>
          Boolean(item.baselineFieldId) &&
          item.valueNumeric !== null &&
          item.valueNumeric !== undefined,
      ),
    [event.observations],
  );
  const selectingReplacements = decision === "adjust_baseline";
  const pending =
    judgmentMutation.isPending && judgmentMutation.variables?.eventId === event.eventId;
  const mutationError =
    judgmentMutation.variables?.eventId === event.eventId
      ? errorText(judgmentMutation.error)
      : undefined;

  const toggleReplacement = (observationId: string, selected: boolean) => {
    setSelectedObservationIds((current) => {
      const next = new Set(current);
      if (selected) next.add(observationId);
      else next.delete(observationId);
      return next;
    });
  };

  const submitJudgment = async (submitEvent: FormEvent) => {
    submitEvent.preventDefault();
    if (!note.trim()) return;
    if (selectingReplacements && !selectedObservationIds.size) return;
    judgmentMutation.reset();
    try {
      await judgmentMutation.mutateAsync({
        eventId: event.eventId,
        input: {
          decision,
          note: note.trim(),
          replacementObservationIds: selectingReplacements ? [...selectedObservationIds] : [],
        },
      });
      setNote("");
      setSelectedObservationIds(new Set());
    } catch {
      // The mutation error remains visible below the form.
    }
  };

  return (
    <div className="border-t border-[var(--pf-line)]">
      {summaryText(event.summary) ? (
        <p className="border-b border-[var(--pf-line)] bg-[var(--pf-panel-subtle)] px-4 py-3 text-xs leading-5 text-[var(--pf-ink-secondary)]">
          {summaryText(event.summary)}
        </p>
      ) : null}

      <section aria-label={t("prePost.post.observations.title")}>
        <div className="hidden grid-cols-[minmax(170px,1fr)_minmax(130px,0.75fr)_minmax(130px,0.75fr)_minmax(130px,0.7fr)_minmax(90px,0.5fr)] gap-3 bg-[var(--pf-panel-subtle)] px-4 py-2 text-[9px] font-semibold text-[var(--pf-ink-muted)] lg:grid">
          <span>{t("prePost.post.observations.metric")}</span>
          <span>{t("prePost.post.observations.baseline")}</span>
          <span>{t("prePost.post.observations.latest")}</span>
          <span>{t("prePost.post.observations.deviation")}</span>
          <span className="text-right">{t("prePost.post.observations.status")}</span>
        </div>
        {event.observations.length ? (
          event.observations.map((observation) => (
            <ObservationRow
              datasetId={datasetId}
              key={observation.observationId}
              observation={observation}
              onReplacementChange={(selected) =>
                toggleReplacement(observation.observationId, selected)
              }
              replacementSelected={selectedObservationIds.has(observation.observationId)}
              showReplacement={
                selectingReplacements &&
                eligibleReplacements.some(
                  (item) => item.observationId === observation.observationId,
                )
              }
            />
          ))
        ) : (
          <p className="px-4 py-5 text-center text-xs text-[var(--pf-ink-muted)]">
            {t("prePost.post.observations.empty")}
          </p>
        )}
      </section>

      {event.alerts.length ? (
        <section
          aria-label={t("prePost.post.alerts.title")}
          className="border-t border-[var(--pf-line)]"
        >
          <header className="flex items-center gap-2 bg-[var(--pf-panel-subtle)] px-4 py-2.5">
            <BellRing className="size-3.5 text-[var(--pf-danger-ink)]" />
            <h4 className="text-xs font-semibold text-[var(--pf-ink)]">
              {t("prePost.post.alerts.title")}
            </h4>
            <span className="text-[10px] text-[var(--pf-ink-muted)]">{event.alerts.length}</span>
          </header>
          {event.alerts.map((alert) => (
            <AlertRow alert={alert} key={alert.alertId} mutation={alertMutation} />
          ))}
          {alertMutation.isError ? (
            <p className="border-t border-[var(--pf-line)] bg-[var(--pf-danger-soft)] px-4 py-2 text-xs text-[var(--pf-danger-ink)]">
              {errorText(alertMutation.error) || t("prePost.post.alerts.updateFailed")}
            </p>
          ) : null}
        </section>
      ) : null}

      {event.judgment ? (
        <ExistingJudgment event={event} />
      ) : (
        <form
          className="space-y-3 border-t border-[var(--pf-line)] bg-[var(--pf-panel-subtle)] p-4"
          onSubmit={submitJudgment}
        >
          <div>
            <h4 className="text-xs font-semibold text-[var(--pf-ink)]">
              {t("prePost.post.judgment.title")}
            </h4>
            <p className="mt-1 text-[10px] leading-4 text-[var(--pf-ink-muted)]">
              {t("prePost.post.judgment.description")}
            </p>
          </div>
          <fieldset className="grid gap-2 sm:grid-cols-3">
            <legend className="sr-only">{t("prePost.post.judgment.decision")}</legend>
            {DECISIONS.map((item) => (
              <label
                className={cn(
                  "flex cursor-pointer items-center gap-2 rounded-lg border px-3 py-2 text-xs font-semibold",
                  decision === item
                    ? "border-[var(--pf-accent)] bg-[var(--pf-accent-soft)] text-[var(--pf-accent-ink)]"
                    : "border-[var(--pf-line)] bg-[var(--pf-panel-raised)] text-[var(--pf-ink-secondary)]",
                )}
                key={item}
              >
                <input
                  checked={decision === item}
                  className="size-4 accent-[var(--pf-accent)]"
                  name={`judgment-${event.eventId}`}
                  onChange={() => {
                    setDecision(item);
                    if (item !== "adjust_baseline") setSelectedObservationIds(new Set());
                  }}
                  type="radio"
                  value={item}
                />
                {t(`prePost.post.judgment.decisions.${item}`)}
              </label>
            ))}
          </fieldset>
          {selectingReplacements ? (
            <p className="rounded-lg bg-[var(--pf-review-soft)] px-3 py-2 text-[10px] leading-4 text-[var(--pf-review-ink)]">
              {eligibleReplacements.length
                ? t("prePost.post.judgment.selectReplacement")
                : t("prePost.post.judgment.noReplacement")}
            </p>
          ) : null}
          <label className="block space-y-1">
            <span className="text-[10px] font-semibold text-[var(--pf-ink-secondary)]">
              {t("prePost.post.judgment.note")}
            </span>
            <textarea
              aria-label={t("prePost.post.judgment.note")}
              className="pf-filter-input min-h-20 resize-y py-2"
              onChange={(inputEvent) => setNote(inputEvent.target.value)}
              placeholder={t("prePost.post.judgment.notePlaceholder")}
              required
              value={note}
            />
          </label>
          {mutationError ? (
            <p className="rounded-lg bg-[var(--pf-danger-soft)] px-3 py-2 text-xs text-[var(--pf-danger-ink)]">
              {mutationError}
            </p>
          ) : null}
          <div className="flex flex-col gap-2 sm:flex-row sm:items-center sm:justify-between">
            <p className="text-[10px] leading-4 text-[var(--pf-ink-muted)]">
              {t("prePost.post.judgment.disclaimer")}
            </p>
            <button
              className="pf-primary-button shrink-0"
              disabled={
                pending || !note.trim() || (selectingReplacements && !selectedObservationIds.size)
              }
              type="submit"
            >
              {pending ? (
                <Loader2 className="size-3.5 animate-spin" />
              ) : (
                <ClipboardCheck className="size-3.5" />
              )}
              {pending ? t("prePost.post.judgment.saving") : t("prePost.post.judgment.submit")}
            </button>
          </div>
        </form>
      )}
    </div>
  );
}

function EventTimeline({
  datasetId,
  events,
  alertMutation,
  judgmentMutation,
}: {
  datasetId: string;
  events: PrivateFundInvestmentPostEvent[];
  alertMutation: ReturnType<typeof useUpdatePrivateFundInvestmentPostAlert>;
  judgmentMutation: ReturnType<typeof useCreatePrivateFundInvestmentPostJudgment>;
}) {
  const { t } = useTranslation();
  const sortedEvents = useMemo(
    () =>
      [...events].sort((left, right) =>
        String(right.createdAt ?? "").localeCompare(String(left.createdAt ?? "")),
      ),
    [events],
  );
  const latestId = sortedEvents[0]?.eventId;
  const [expandedIds, setExpandedIds] = useState<Set<string>>(new Set());
  const autoExpandedId = useRef<string | undefined>(undefined);

  useEffect(() => {
    if (!latestId || autoExpandedId.current === latestId) return;
    autoExpandedId.current = latestId;
    setExpandedIds(new Set([latestId]));
  }, [latestId]);

  if (!sortedEvents.length) {
    return (
      <section className="rounded-xl border border-dashed border-[var(--pf-line-strong)] bg-[var(--pf-panel-raised)] p-7 text-center">
        <History className="mx-auto size-6 text-[var(--pf-ink-muted)]" />
        <h3 className="mt-3 text-sm font-semibold text-[var(--pf-ink)]">
          {t("prePost.post.events.emptyTitle")}
        </h3>
        <p className="mx-auto mt-1 max-w-xl text-xs leading-5 text-[var(--pf-ink-muted)]">
          {t("prePost.post.events.emptyDescription")}
        </p>
      </section>
    );
  }

  return (
    <section
      aria-label={t("prePost.post.events.title")}
      className="overflow-hidden rounded-xl border border-[var(--pf-line)] bg-[var(--pf-panel-raised)] shadow-[var(--pf-shadow)]"
    >
      <header className="flex items-center justify-between gap-3 border-b border-[var(--pf-line)] px-4 py-3">
        <div>
          <p className="pf-section-label">{t("prePost.post.events.eyebrow")}</p>
          <h3 className="mt-1 text-sm font-semibold text-[var(--pf-ink)]">
            {t("prePost.post.events.title")}
          </h3>
        </div>
        <span className="text-[10px] text-[var(--pf-ink-muted)]">
          {t("prePost.post.events.count", { count: sortedEvents.length })}
        </span>
      </header>
      {sortedEvents.map((event, index) => {
        const expanded = expandedIds.has(event.eventId);
        const contentId = `investment-post-event-${event.eventId}`;
        return (
          <article
            className="border-t border-[var(--pf-line)] first:border-t-0"
            key={event.eventId}
          >
            <button
              aria-controls={contentId}
              aria-expanded={expanded}
              className="flex w-full items-start justify-between gap-3 px-4 py-3 text-left hover:bg-[var(--pf-panel-subtle)]"
              onClick={() =>
                setExpandedIds((current) => {
                  const next = new Set(current);
                  if (expanded) next.delete(event.eventId);
                  else next.add(event.eventId);
                  return next;
                })
              }
              type="button"
            >
              <div className="min-w-0">
                <div className="flex flex-wrap items-center gap-2">
                  {index === 0 ? (
                    <span className="rounded-full bg-[var(--pf-accent-soft)] px-2 py-0.5 text-[9px] font-semibold text-[var(--pf-accent-ink)]">
                      {t("prePost.post.events.latest")}
                    </span>
                  ) : null}
                  <h4 className="truncate text-xs font-semibold text-[var(--pf-ink)]">
                    {event.title || t("prePost.post.events.untitled")}
                  </h4>
                  <span className="rounded-full bg-[var(--pf-panel-subtle)] px-2 py-0.5 text-[9px] font-semibold text-[var(--pf-ink-secondary)]">
                    {t(`prePost.post.eventTypes.${event.eventType}`, {
                      defaultValue: event.eventType,
                    })}
                  </span>
                </div>
                <p className="mt-1 text-[10px] text-[var(--pf-ink-muted)]">
                  {[event.reportPeriod, formatDate(event.createdAt)].filter(Boolean).join(" · ")}
                  {event.observations.length
                    ? ` ${t("prePost.post.events.observationCount", {
                        count: event.observations.length,
                      })}`
                    : ""}
                  {event.alerts.length
                    ? ` ${t("prePost.post.events.alertCount", { count: event.alerts.length })}`
                    : ""}
                </p>
              </div>
              <ChevronDown
                className={cn(
                  "mt-0.5 size-4 shrink-0 text-[var(--pf-ink-muted)] transition-transform",
                  expanded && "rotate-180",
                )}
              />
            </button>
            {expanded ? (
              <div id={contentId}>
                <EventDetail
                  alertMutation={alertMutation}
                  datasetId={datasetId}
                  event={event}
                  judgmentMutation={judgmentMutation}
                />
              </div>
            ) : null}
          </article>
        );
      })}
    </section>
  );
}

function InvestmentDocumentEventPanel({
  datasetId,
  baseline,
}: {
  datasetId: string;
  baseline: PrivateFundInvestmentBaseline;
}) {
  const { t } = useTranslation();
  const eventsQuery = usePrivateFundInvestmentPostEvents(datasetId);
  const rulesQuery = usePrivateFundInvestmentPostRules(datasetId);
  const extractMutation = useExtractPrivateFundInvestmentPostEvent(datasetId);
  const ruleMutation = useUpdatePrivateFundInvestmentPostRule(datasetId);
  const alertMutation = useUpdatePrivateFundInvestmentPostAlert(datasetId);
  const judgmentMutation = useCreatePrivateFundInvestmentPostJudgment(datasetId);
  const events = eventsQuery.data ?? [];
  const rules = rulesQuery.data ?? [];
  const numericFields = baseline.fields.filter(
    (field) =>
      Boolean(fieldId(field)) &&
      field.valueNumeric !== null &&
      field.valueNumeric !== undefined &&
      Number.isFinite(field.valueNumeric),
  );
  const extractedNoEvent = extractMutation.isSuccess && !extractMutation.data.event;
  const extractionNotice = extractMutation.data
    ? extractMutation.data.event
      ? summaryText(extractMutation.data.summary) || t("prePost.post.extract.complete")
      : t("prePost.post.extract.noNewDocuments")
    : "";
  const loadErrors = [eventsQuery.error, rulesQuery.error].map(errorText).filter(Boolean);

  return (
    <div className="space-y-4">
      <header className="flex flex-col gap-3 rounded-xl border border-[var(--pf-line)] bg-[var(--pf-panel-raised)] p-4 shadow-[var(--pf-shadow)] sm:flex-row sm:items-center sm:justify-between">
        <div>
          <div className="flex items-center gap-2">
            <History className="size-4 text-[var(--pf-accent)]" />
            <h3 className="text-sm font-semibold text-[var(--pf-ink)]">
              {t("prePost.post.tabs.events")}
            </h3>
          </div>
          <p className="mt-1 max-w-3xl text-[10px] leading-4 text-[var(--pf-ink-muted)]">
            {t("prePost.post.eventsDescription", { version: baseline.versionNo })}
          </p>
        </div>
        <button
          className="pf-primary-button shrink-0"
          disabled={extractMutation.isPending}
          onClick={() => extractMutation.mutate({})}
          type="button"
        >
          {extractMutation.isPending ? (
            <Loader2 className="size-3.5 animate-spin" />
          ) : (
            <RefreshCw className="size-3.5" />
          )}
          {extractMutation.isPending
            ? t("prePost.post.extract.processing")
            : t("prePost.post.extract.action")}
        </button>
      </header>

      {loadErrors.length ? (
        <p className="flex items-start gap-2 rounded-lg bg-[var(--pf-danger-soft)] px-3 py-2 text-xs text-[var(--pf-danger-ink)]">
          <AlertTriangle className="mt-0.5 size-3.5 shrink-0" />
          {loadErrors.join("；")}
        </p>
      ) : null}
      {extractMutation.isError ? (
        <p className="rounded-lg bg-[var(--pf-danger-soft)] px-3 py-2 text-xs text-[var(--pf-danger-ink)]">
          {errorText(extractMutation.error) || t("prePost.post.extract.failed")}
        </p>
      ) : extractionNotice ? (
        <p
          className={cn(
            "rounded-lg px-3 py-2 text-xs",
            extractedNoEvent
              ? "bg-[var(--pf-panel-subtle)] text-[var(--pf-ink-secondary)]"
              : "bg-[var(--pf-success-soft)] text-[var(--pf-success-ink)]",
          )}
        >
          {extractionNotice}
        </p>
      ) : null}

      <section className="overflow-hidden rounded-xl border border-[var(--pf-line)] bg-[var(--pf-panel-raised)] shadow-[var(--pf-shadow)]">
        <header className="flex items-start gap-3 border-b border-[var(--pf-line)] px-4 py-3">
          <SlidersHorizontal className="mt-0.5 size-4 text-[var(--pf-accent)]" />
          <div>
            <h3 className="text-sm font-semibold text-[var(--pf-ink)]">
              {t("prePost.post.rules.title")}
            </h3>
            <p className="mt-1 text-[10px] leading-4 text-[var(--pf-ink-muted)]">
              {t("prePost.post.rules.description")}
            </p>
          </div>
        </header>
        {rulesQuery.isLoading ? (
          <div className="space-y-2 p-4">
            <div className="h-8 animate-pulse rounded-md bg-[var(--pf-panel-subtle)]" />
            <div className="h-8 animate-pulse rounded-md bg-[var(--pf-panel-subtle)]" />
          </div>
        ) : numericFields.length ? (
          numericFields.map((field) => (
            <RuleEditor
              field={field}
              key={fieldId(field)}
              mutation={ruleMutation}
              rule={rules.find((item) => item.baselineFieldId === fieldId(field))}
            />
          ))
        ) : (
          <p className="px-4 py-5 text-center text-xs text-[var(--pf-ink-muted)]">
            {t("prePost.post.rules.noNumericFields")}
          </p>
        )}
      </section>

      {eventsQuery.isLoading ? (
        <div className="space-y-2 rounded-xl border border-[var(--pf-line)] bg-[var(--pf-panel-raised)] p-4">
          <div className="h-10 animate-pulse rounded-md bg-[var(--pf-panel-subtle)]" />
          <div className="h-10 animate-pulse rounded-md bg-[var(--pf-panel-subtle)]" />
        </div>
      ) : (
        <EventTimeline
          alertMutation={alertMutation}
          datasetId={datasetId}
          events={events}
          judgmentMutation={judgmentMutation}
        />
      )}
    </div>
  );
}

export function InvestmentPostTrackingPanel({
  datasetId,
  baseline,
  initialView = "daily",
}: {
  datasetId: string;
  baseline: PrivateFundInvestmentBaseline;
  initialView?: "daily" | "events";
}) {
  const { t } = useTranslation();
  const [activeView, setActiveView] = useState<"daily" | "events">(initialView);
  const defaultCurrency = baseline.fields.find((field) => field.currency)?.currency ?? null;

  useEffect(() => setActiveView(initialView), [datasetId, initialView]);

  return (
    <section aria-label={t("prePost.post.title")} className="space-y-4">
      <header className="rounded-xl border border-[var(--pf-line)] bg-[var(--pf-panel-raised)] p-4 shadow-[var(--pf-shadow)]">
        <div className="flex items-start gap-3">
          <ShieldAlert className="mt-0.5 size-4 shrink-0 text-[var(--pf-accent)]" />
          <div>
            <h2 className="text-sm font-semibold text-[var(--pf-ink)]">
              {t("prePost.post.title")}
            </h2>
            <p className="mt-1 max-w-3xl text-[10px] leading-4 text-[var(--pf-ink-muted)]">
              {t("prePost.post.description", { version: baseline.versionNo })}
            </p>
          </div>
        </div>
        <div
          aria-label={t("prePost.post.tabs.navigation")}
          className="mt-4 inline-grid grid-cols-2 rounded-lg border border-[var(--pf-line)] bg-[var(--pf-panel-subtle)] p-1"
          role="tablist"
        >
          {(["daily", "events"] as const).map((view) => (
            <button
              aria-controls={`investment-post-${view}-panel`}
              aria-selected={activeView === view}
              className={cn(
                "rounded-md px-4 py-2 text-xs font-semibold transition-colors focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--pf-accent)]",
                activeView === view
                  ? "bg-[var(--pf-panel-raised)] text-[var(--pf-accent-ink)] shadow-[var(--pf-shadow)]"
                  : "text-[var(--pf-ink-muted)] hover:text-[var(--pf-ink)]",
              )}
              id={`investment-post-${view}-tab`}
              key={view}
              onClick={() => setActiveView(view)}
              role="tab"
              type="button"
            >
              {t(`prePost.post.tabs.${view}`)}
            </button>
          ))}
        </div>
      </header>

      <InvestmentMetricLinkageOverview datasetId={datasetId} />

      <div
        aria-labelledby={`investment-post-${activeView}-tab`}
        id={`investment-post-${activeView}-panel`}
        role="tabpanel"
      >
        {activeView === "daily" ? (
          <InvestmentDailyTrackingPanel datasetId={datasetId} defaultCurrency={defaultCurrency} />
        ) : (
          <InvestmentDocumentEventPanel baseline={baseline} datasetId={datasetId} />
        )}
      </div>
    </section>
  );
}
