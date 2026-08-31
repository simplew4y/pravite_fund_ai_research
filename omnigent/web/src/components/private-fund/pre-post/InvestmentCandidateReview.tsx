import { Check, CircleDashed, Loader2, Pencil, ShieldCheck, X } from "lucide-react";
import { type FormEvent, useState } from "react";
import { useTranslation } from "react-i18next";

import type {
  PrivateFundInvestmentCandidate,
  UpdateInvestmentCandidateInput,
} from "@/lib/privateFundInvestmentApi";
import { cn } from "@/lib/utils";
import { InvestmentEvidenceSummary } from "./InvestmentEvidenceSummary";
import { InvestmentNumericDetails } from "./InvestmentNumericDetails";
import { buildInvestmentDecisionSlots } from "./investmentDecisionSlots";
import {
  investmentFieldDisplayName,
  investmentScopeDisplayName,
  investmentUnitDisplayName,
} from "./investmentFieldLocalization";

const NUMERIC_TYPES = new Set(["number", "money", "percent", "percentage", "ratio"]);

export function formatInvestmentCandidateValue(candidate: PrivateFundInvestmentCandidate): string {
  if (candidate.valueNumeric !== null && candidate.valueNumeric !== undefined) {
    const sourcePercentDisplay = candidate.valueText?.trim();
    const percentage =
      candidate.valueType === "percent" ||
      candidate.valueType === "percentage" ||
      /^(?:%|pct|percent|percentage|百分比)$/i.test(candidate.unit?.trim() ?? "");
    if (
      percentage &&
      sourcePercentDisplay &&
      /^[+-]?(?:\d+(?:\.\d+)?|\.\d+)\s*%$/.test(sourcePercentDisplay)
    ) {
      return sourcePercentDisplay;
    }
    const targetPrice =
      candidate.fieldKey.endsWith(".target_price") ||
      /(?:\/share|每股|元\/股)/i.test(candidate.unit ?? "");
    const value = new Intl.NumberFormat(undefined, {
      maximumFractionDigits: targetPrice ? 2 : 4,
      minimumFractionDigits: targetPrice ? 2 : 0,
    }).format(candidate.valueNumeric);
    return `${value}${investmentUnitDisplayName(candidate.unit, candidate.currency)}`;
  }
  if (candidate.valueText?.trim()) return candidate.valueText.trim();
  return "暂无";
}

function statusStyle(status: string): string {
  if (status === "verified") {
    return "bg-[var(--pf-success-soft)] text-[var(--pf-success-ink)]";
  }
  if (status === "rejected") {
    return "bg-[var(--pf-panel-subtle)] text-[var(--pf-ink-muted)]";
  }
  return "bg-[var(--pf-review-soft)] text-[var(--pf-review-ink)]";
}

function CandidateEditor({
  candidate,
  pending,
  onCancel,
  onSave,
}: {
  candidate: PrivateFundInvestmentCandidate;
  pending: boolean;
  onCancel: () => void;
  onSave: (input: UpdateInvestmentCandidateInput) => Promise<void>;
}) {
  const { t } = useTranslation();
  const numeric = candidate.valueNumeric !== null || NUMERIC_TYPES.has(candidate.valueType);
  const displayName = investmentFieldDisplayName(candidate);
  const [fieldName, setFieldName] = useState(displayName);
  const [value, setValue] = useState(
    numeric ? String(candidate.valueNumeric ?? "") : (candidate.valueText ?? ""),
  );
  const [unit, setUnit] = useState(candidate.unit ?? "");
  const [currency, setCurrency] = useState(candidate.currency ?? "");
  const [reportPeriod, setReportPeriod] = useState(candidate.reportPeriod ?? "");
  const [scope, setScope] = useState(candidate.scope ?? "");
  const [validationError, setValidationError] = useState("");

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    const parsed = numeric && value.trim() ? Number(value) : null;
    if (numeric && value.trim() && !Number.isFinite(parsed)) {
      setValidationError(t("prePost.candidates.invalidNumber"));
      return;
    }
    setValidationError("");
    try {
      await onSave({
        fieldName: fieldName.trim(),
        ...(numeric ? { valueNumeric: parsed } : { valueText: value.trim() }),
        unit: unit.trim() || null,
        currency: currency.trim() || null,
        reportPeriod: reportPeriod.trim() || null,
        scope: scope.trim() || null,
        status: "pending_confirmation",
      });
      onCancel();
    } catch {
      // Mutation state renders the server error in the parent card.
    }
  };

  return (
    <form className="mt-4 space-y-3 border-t border-[var(--pf-line)] pt-4" onSubmit={submit}>
      <div className="grid gap-2 sm:grid-cols-2 lg:grid-cols-3">
        <label className="space-y-1">
          <span className="text-[9px] font-semibold text-[var(--pf-ink-muted)]">
            {t("prePost.candidates.fieldName")}
          </span>
          <input
            aria-label={t("prePost.candidates.fieldName")}
            className="pf-filter-input"
            onChange={(event) => setFieldName(event.target.value)}
            value={fieldName}
          />
        </label>
        <label className="space-y-1 sm:col-span-1 lg:col-span-2">
          <span className="text-[9px] font-semibold text-[var(--pf-ink-muted)]">
            {t("prePost.candidates.value")}
          </span>
          <input
            aria-label={`${displayName} ${t("prePost.candidates.value")}`}
            className="pf-filter-input"
            inputMode={numeric ? "decimal" : undefined}
            onChange={(event) => setValue(event.target.value)}
            value={value}
          />
        </label>
        <label className="space-y-1">
          <span className="text-[9px] font-semibold text-[var(--pf-ink-muted)]">
            {t("prePost.candidates.unit")}
          </span>
          <input
            aria-label={t("prePost.candidates.unit")}
            className="pf-filter-input"
            onChange={(event) => setUnit(event.target.value)}
            value={unit}
          />
        </label>
        <label className="space-y-1">
          <span className="text-[9px] font-semibold text-[var(--pf-ink-muted)]">
            {t("prePost.candidates.currency")}
          </span>
          <input
            aria-label={t("prePost.candidates.currency")}
            className="pf-filter-input"
            onChange={(event) => setCurrency(event.target.value)}
            value={currency}
          />
        </label>
        <label className="space-y-1">
          <span className="text-[9px] font-semibold text-[var(--pf-ink-muted)]">
            {t("prePost.candidates.reportPeriod")}
          </span>
          <input
            aria-label={t("prePost.candidates.reportPeriod")}
            className="pf-filter-input"
            onChange={(event) => setReportPeriod(event.target.value)}
            value={reportPeriod}
          />
        </label>
        <label className="space-y-1 sm:col-span-2 lg:col-span-3">
          <span className="text-[9px] font-semibold text-[var(--pf-ink-muted)]">
            {t("prePost.candidates.scope")}
          </span>
          <input
            aria-label={t("prePost.candidates.scope")}
            className="pf-filter-input"
            onChange={(event) => setScope(event.target.value)}
            value={scope}
          />
        </label>
      </div>
      {validationError ? (
        <p className="text-xs text-[var(--pf-danger-ink)]">{validationError}</p>
      ) : null}
      <div className="flex justify-end gap-2">
        <button className="pf-secondary-button" disabled={pending} onClick={onCancel} type="button">
          {t("common.cancel")}
        </button>
        <button className="pf-primary-button" disabled={pending || !fieldName.trim()} type="submit">
          {pending ? <Loader2 className="size-3.5 animate-spin" /> : <Check className="size-3.5" />}
          {t("common.save")}
        </button>
      </div>
    </form>
  );
}

function DecisionCard({
  index,
  slotKey,
  datasetId,
  candidate,
  selected,
  selectionEnabled,
  pending,
  onSelect,
  onUpdate,
}: {
  index: number;
  slotKey: string;
  datasetId: string;
  candidate?: PrivateFundInvestmentCandidate;
  selected: boolean;
  selectionEnabled: boolean;
  pending: boolean;
  onSelect: (selected: boolean) => void;
  onUpdate: (input: UpdateInvestmentCandidateInput) => Promise<void>;
}) {
  const { t } = useTranslation();
  const [editing, setEditing] = useState(false);
  const slotName = t(`prePost.decisionSlots.${slotKey}.title`);

  if (!candidate) {
    return (
      <li
        className={cn("min-w-0", index === 4 && "lg:col-span-2")}
        data-testid="investment-decision-slot"
      >
        <article className="flex min-h-40 h-full flex-col rounded-lg border border-dashed border-[var(--pf-line-strong)] bg-[var(--pf-panel-subtle)] px-4 pb-5 pt-4">
          <header className="flex items-start gap-3">
            <span className="font-mono text-[10px] font-semibold tracking-[0.08em] text-[var(--pf-ink-muted)]">
              {String(index + 1).padStart(2, "0")}
            </span>
            <div className="min-w-0 flex-1">
              <p className="text-xs font-semibold text-[var(--pf-ink)]">{slotName}</p>
              <p className="mt-1 text-[10px] leading-4 text-[var(--pf-ink-muted)]">
                {t(`prePost.decisionSlots.${slotKey}.description`)}
              </p>
            </div>
            <span className="shrink-0 rounded-md bg-[var(--pf-panel-raised)] px-2 py-1 text-[9px] font-semibold text-[var(--pf-ink-muted)]">
              {t("prePost.candidates.awaitingRecognition")}
            </span>
          </header>
          <div className="mt-auto flex items-center gap-2 pt-5 text-[10px] text-[var(--pf-ink-muted)]">
            <CircleDashed className="size-3.5" />
            {t("prePost.candidates.missingSlot")}
          </div>
        </article>
      </li>
    );
  }

  const verified = candidate.status === "verified";
  const displayName = investmentFieldDisplayName(candidate);
  const contextText = [candidate.reportPeriod, investmentScopeDisplayName(candidate.scope)]
    .filter(Boolean)
    .join(" · ");
  const valuationModelStale = candidate.metadata.valuation_model_stale === true;
  const valuationDate =
    typeof candidate.metadata.valuation_date === "string"
      ? candidate.metadata.valuation_date
      : candidate.reportPeriod;
  const statusLabel = t(`prePost.candidates.status.${candidate.status}`, {
    defaultValue: candidate.status,
  });

  const updateStatus = async (status: "verified" | "rejected") => {
    try {
      await onUpdate({ status });
      onSelect(status === "verified");
    } catch {
      // Mutation state renders the server error above the cards.
    }
  };

  return (
    <li
      className={cn("min-w-0", index === 4 && "lg:col-span-2")}
      data-testid="investment-decision-slot"
    >
      <article
        className={cn(
          "h-full rounded-lg border bg-[var(--pf-panel-raised)] px-4 pb-4 pt-4 transition-[border-color,background-color,transform] duration-200",
          selected
            ? "border-[var(--pf-accent)] bg-[var(--pf-accent-soft)]/30"
            : "border-[var(--pf-line)] hover:border-[var(--pf-line-strong)]",
        )}
      >
        <header className="flex items-start gap-3">
          <span className="font-mono text-[10px] font-semibold tracking-[0.08em] text-[var(--pf-accent)]">
            {String(index + 1).padStart(2, "0")}
          </span>
          <div className="min-w-0 flex-1">
            <div className="flex flex-wrap items-center gap-2">
              <p className="text-xs font-semibold text-[var(--pf-ink)]">{slotName}</p>
              <span
                className={cn(
                  "rounded-md px-2 py-0.5 text-[9px] font-semibold",
                  statusStyle(candidate.status),
                )}
              >
                {statusLabel}
              </span>
            </div>
            <p className="mt-1 text-[9px] text-[var(--pf-ink-muted)]">
              {t("prePost.candidates.confidence", {
                value: Math.round(candidate.confidence * 100),
              })}
            </p>
          </div>
          {selectionEnabled ? (
            <label className="flex shrink-0 cursor-pointer items-center gap-2 rounded-md px-2 py-1 text-[10px] font-medium text-[var(--pf-ink-secondary)] outline-none transition-colors hover:bg-[var(--pf-panel-subtle)] focus-within:ring-2 focus-within:ring-[var(--pf-accent)]">
              <input
                aria-label={t("prePost.candidates.includeInBaseline", { name: displayName })}
                checked={verified && selected}
                className="size-3.5 accent-[var(--pf-accent)]"
                disabled={!verified || pending}
                onChange={(event) => onSelect(event.target.checked)}
                type="checkbox"
              />
              {t("prePost.candidates.selectShort")}
            </label>
          ) : null}
        </header>

        <div className="mt-4 border-l-2 border-[var(--pf-accent)] pl-3">
          <p className="text-[10px] font-medium text-[var(--pf-ink-secondary)]">{displayName}</p>
          <p
            className={cn(
              "mt-1 tabular-nums text-[var(--pf-ink)]",
              candidate.valueNumeric !== null && candidate.valueNumeric !== undefined
                ? "font-mono text-xl font-semibold leading-7 tracking-tight"
                : "text-xs font-medium leading-5",
            )}
          >
            {formatInvestmentCandidateValue(candidate)}
          </p>
          {contextText ? (
            <p className="mt-1 text-[9px] text-[var(--pf-ink-muted)]">{contextText}</p>
          ) : null}
          {valuationModelStale ? (
            <p className="mt-2 rounded-md bg-[var(--pf-warning-soft)] px-2 py-1.5 text-[10px] leading-4 text-[var(--pf-warning-ink)]">
              {t("prePost.candidates.staleValuationModel", { date: valuationDate })}
            </p>
          ) : null}
        </div>

        <InvestmentNumericDetails candidate={candidate} compact />

        <div className="mt-4">
          <InvestmentEvidenceSummary compact datasetId={datasetId} evidence={candidate.evidence} />
        </div>

        {editing && selectionEnabled ? (
          <CandidateEditor
            candidate={candidate}
            onCancel={() => setEditing(false)}
            onSave={onUpdate}
            pending={pending}
          />
        ) : selectionEnabled ? (
          <div className="mt-4 flex flex-wrap items-center gap-1.5 border-t border-[var(--pf-line)] pt-3">
            <button
              aria-label={t("prePost.candidates.editField", { name: displayName })}
              className="pf-secondary-button"
              disabled={pending}
              onClick={() => setEditing(true)}
              type="button"
            >
              <Pencil className="size-3.5" />
              {t("common.edit")}
            </button>
            {!verified ? (
              <button
                aria-label={t("prePost.candidates.verifyField", { name: displayName })}
                className="pf-secondary-button text-[var(--pf-success-ink)]"
                disabled={pending}
                onClick={() => void updateStatus("verified")}
                type="button"
              >
                {pending ? (
                  <Loader2 className="size-3.5 animate-spin" />
                ) : (
                  <Check className="size-3.5" />
                )}
                {t("prePost.candidates.verify")}
              </button>
            ) : null}
            {candidate.status !== "rejected" ? (
              <button
                aria-label={t("prePost.candidates.rejectField", { name: displayName })}
                className="pf-secondary-button text-[var(--pf-danger-ink)]"
                disabled={pending}
                onClick={() => void updateStatus("rejected")}
                type="button"
              >
                <X className="size-3.5" />
                {t("prePost.candidates.reject")}
              </button>
            ) : null}
          </div>
        ) : null}
      </article>
    </li>
  );
}

export function InvestmentCandidateReview({
  datasetId,
  candidates,
  selectedIds,
  selectionEnabled = true,
  pendingCandidateId,
  mutationError,
  onSelectionChange,
  onUpdate,
}: {
  datasetId: string;
  candidates: PrivateFundInvestmentCandidate[];
  selectedIds: Set<string>;
  selectionEnabled?: boolean;
  pendingCandidateId?: string;
  mutationError?: string;
  onSelectionChange: (candidateId: string, selected: boolean) => void;
  onUpdate: (candidateId: string, input: UpdateInvestmentCandidateInput) => Promise<void>;
}) {
  const { t } = useTranslation();
  const slots = buildInvestmentDecisionSlots(candidates);
  const recognizedCount = slots.filter((slot) => slot.candidate).length;

  return (
    <section className="overflow-hidden rounded-xl border border-[var(--pf-line)] bg-[var(--pf-panel-raised)] shadow-[var(--pf-shadow)]">
      <header className="flex flex-wrap items-start justify-between gap-4 border-b border-[var(--pf-line)] px-4 py-4 sm:px-5">
        <div>
          <p className="pf-section-label">{t("prePost.candidates.eyebrow")}</p>
          <h2 className="mt-1 text-sm font-semibold tracking-tight text-[var(--pf-ink)]">
            {t("prePost.candidates.title")}
          </h2>
          <p className="mt-1 max-w-2xl text-[10px] leading-4 text-[var(--pf-ink-muted)]">
            {t("prePost.candidates.description")}
          </p>
        </div>
        <div className="flex items-center gap-3">
          <div className="text-right">
            <p className="font-mono text-base font-semibold tabular-nums text-[var(--pf-ink)]">
              {recognizedCount}
              <span className="text-[var(--pf-ink-muted)]">/5</span>
            </p>
            <p className="text-[9px] text-[var(--pf-ink-muted)]">
              {t("prePost.candidates.recognized")}
            </p>
          </div>
          <span className="inline-flex items-center gap-1.5 rounded-md bg-[var(--pf-accent-soft)] px-2.5 py-1.5 text-[10px] font-semibold text-[var(--pf-accent-ink)]">
            <ShieldCheck className="size-3" />
            {selectionEnabled
              ? t("prePost.candidates.selectedCount", { count: selectedIds.size })
              : t("prePost.candidates.baselineLocked")}
          </span>
        </div>
      </header>
      {mutationError ? (
        <p className="border-b border-[var(--pf-line)] bg-[var(--pf-danger-soft)] px-4 py-2 text-xs text-[var(--pf-danger-ink)]">
          {mutationError}
        </p>
      ) : null}
      {!selectionEnabled ? (
        <p className="border-b border-[var(--pf-line)] bg-[var(--pf-panel-subtle)] px-4 py-2.5 text-[10px] leading-4 text-[var(--pf-ink-muted)]">
          {t("prePost.candidates.baselineLockedHint")}
        </p>
      ) : null}
      <ol className="grid gap-3 p-3 sm:p-4 lg:grid-cols-2">
        {slots.map((slot, index) => (
          <DecisionCard
            candidate={slot.candidate}
            datasetId={datasetId}
            index={index}
            key={slot.key}
            onSelect={(selected) => {
              if (slot.candidate) onSelectionChange(slot.candidate.candidateId, selected);
            }}
            onUpdate={(input) => {
              if (!slot.candidate) return Promise.resolve();
              return onUpdate(slot.candidate.candidateId, input);
            }}
            pending={pendingCandidateId === slot.candidate?.candidateId}
            selected={slot.candidate ? selectedIds.has(slot.candidate.candidateId) : false}
            selectionEnabled={selectionEnabled}
            slotKey={slot.key}
          />
        ))}
      </ol>
    </section>
  );
}
