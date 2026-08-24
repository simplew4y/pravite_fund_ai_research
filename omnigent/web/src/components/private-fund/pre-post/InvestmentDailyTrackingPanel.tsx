import {
  AlertTriangle,
  CalendarDays,
  ChartNoAxesCombined,
  CircleAlert,
  Loader2,
  RefreshCw,
  Save,
  Settings2,
  ShieldCheck,
  Target,
  WalletCards,
} from "lucide-react";
import { type FormEvent, useEffect, useMemo, useState } from "react";
import { useTranslation } from "react-i18next";
import {
  CartesianGrid,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";

import {
  useLatestPrivateFundInvestmentDailySnapshot,
  usePrivateFundInvestmentDailySettings,
  usePrivateFundInvestmentDailySnapshots,
  useSyncPrivateFundInvestmentDailySnapshot,
  useUpdatePrivateFundInvestmentDailySettings,
} from "@/hooks/usePrivateFundInvestmentTracking";
import type {
  PrivateFundInvestmentDailySettings,
  PrivateFundInvestmentDailySnapshot,
  UpdateInvestmentDailySettingsInput,
} from "@/lib/privateFundInvestmentApi";
import { currentAppLocale } from "@/lib/localeFormat";
import { cn } from "@/lib/utils";

const HISTORY_FILTERS = { limit: 90 } as const;
const EMPTY_SNAPSHOTS: PrivateFundInvestmentDailySnapshot[] = [];

type SettingsField =
  | "buyCost"
  | "positionQuantity"
  | "investedAmount"
  | "targetPrice"
  | "dailyChangeThresholdPct"
  | "costDrawdownThresholdPct"
  | "maxDrawdownThresholdPct";

type SettingsDraft = Record<SettingsField, string> & { enabled: boolean };

const EMPTY_SETTINGS: SettingsDraft = {
  enabled: false,
  buyCost: "",
  positionQuantity: "",
  investedAmount: "",
  targetPrice: "",
  dailyChangeThresholdPct: "",
  costDrawdownThresholdPct: "",
  maxDrawdownThresholdPct: "",
};

function errorText(error: unknown): string | undefined {
  return error instanceof Error ? error.message : undefined;
}

function summaryText(value: Record<string, unknown> | string | null | undefined): string {
  if (typeof value === "string") return value;
  if (!value) return "";
  for (const key of ["message", "summary", "detail"]) {
    if (typeof value[key] === "string") return value[key];
  }
  return "";
}

function formatNumber(value: number, maximumFractionDigits = 2): string {
  return new Intl.NumberFormat(currentAppLocale(), { maximumFractionDigits }).format(value);
}

function formatSignedPercent(value: number | null): string {
  if (value === null) return "—";
  return `${value > 0 ? "+" : ""}${formatNumber(value)}%`;
}

function formatDrawdownPercent(value: number | null): string {
  if (value === null) return "—";
  if (value === 0) return "0%";
  return `-${formatNumber(Math.abs(value))}%`;
}

function formatPrice(value: number | null, currency?: string | null): string {
  if (value === null) return "—";
  const suffix = currency?.trim() ? ` ${currency.trim()}` : "";
  return `${formatNumber(value, 4)}${suffix}`;
}

function formatMoney(value: number | null, currency?: string | null): string {
  if (value === null) return "—";
  const suffix = currency?.trim() ? ` ${currency.trim()}` : "";
  return `${value > 0 ? "+" : ""}${formatNumber(value)}${suffix}`;
}

function formatAmount(value: number | null, currency?: string | null): string {
  if (value === null) return "—";
  const suffix = currency?.trim() ? ` ${currency.trim()}` : "";
  return `${formatNumber(value)}${suffix}`;
}

function formatThresholdPercent(value: number | null): string {
  return value === null ? "—" : `${formatNumber(value)}%`;
}

function formatTradeDate(value: string): string {
  if (!value) return "—";
  const date = new Date(value.includes("T") ? value : `${value}T00:00:00`);
  if (Number.isNaN(date.getTime())) return value;
  return new Intl.DateTimeFormat(currentAppLocale(), {
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
  }).format(date);
}

function formatSyncTime(value: string): string {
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

function shortTradeDate(value: string): string {
  const parts = value.slice(0, 10).split("-");
  return parts.length === 3 ? `${parts[1]}/${parts[2]}` : value;
}

function draftFromSettings(settings: PrivateFundInvestmentDailySettings | null): SettingsDraft {
  if (!settings) return EMPTY_SETTINGS;
  const text = (value: number | null) => (value === null ? "" : String(value));
  return {
    enabled: settings.enabled,
    buyCost: text(settings.buyCost),
    positionQuantity: text(settings.positionQuantity),
    investedAmount: text(settings.investedAmount),
    targetPrice: text(settings.targetPrice),
    dailyChangeThresholdPct: text(settings.dailyChangeThresholdPct),
    costDrawdownThresholdPct: text(settings.costDrawdownThresholdPct),
    maxDrawdownThresholdPct: text(settings.maxDrawdownThresholdPct),
  };
}

function newestSnapshot(
  left: PrivateFundInvestmentDailySnapshot | null,
  right: PrivateFundInvestmentDailySnapshot | null,
): PrivateFundInvestmentDailySnapshot | null {
  if (!left) return right;
  if (!right) return left;
  const leftKey = `${left.tradeDate}\u0000${left.syncedAt ?? left.createdAt ?? ""}`;
  const rightKey = `${right.tradeDate}\u0000${right.syncedAt ?? right.createdAt ?? ""}`;
  return rightKey > leftKey ? right : left;
}

function optionalNumber(value: string): number | null {
  return value.trim() ? Number(value) : null;
}

function valueTone(value: number | null): string {
  if (value === null || value === 0) return "text-[var(--pf-ink)]";
  return value > 0 ? "text-[var(--pf-success-ink)]" : "text-[var(--pf-danger-ink)]";
}

function riskStyle(status: string): string {
  if (["critical", "alert", "breached"].includes(status)) {
    return "bg-[var(--pf-danger-soft)] text-[var(--pf-danger-ink)]";
  }
  if (["warning", "needs_review"].includes(status)) {
    return "bg-[var(--pf-review-soft)] text-[var(--pf-review-ink)]";
  }
  if (["normal", "target_reached"].includes(status)) {
    return "bg-[var(--pf-success-soft)] text-[var(--pf-success-ink)]";
  }
  return "bg-[var(--pf-panel-subtle)] text-[var(--pf-ink-secondary)]";
}

function riskTextStyle(status: string): string {
  if (["critical", "alert", "breached"].includes(status)) {
    return "text-[var(--pf-danger-ink)]";
  }
  if (["warning", "needs_review"].includes(status)) {
    return "text-[var(--pf-review-ink)]";
  }
  if (["normal", "target_reached"].includes(status)) {
    return "text-[var(--pf-success-ink)]";
  }
  return "text-[var(--pf-ink)]";
}

function MetricCard({
  label,
  value,
  detail,
  icon,
  tone,
}: {
  label: string;
  value: string;
  detail?: string;
  icon: React.ReactNode;
  tone?: string;
}) {
  return (
    <article className="min-w-0 rounded-xl border border-[var(--pf-line)] bg-[var(--pf-panel-raised)] p-3 shadow-[var(--pf-shadow)]">
      <div className="flex items-center gap-2 text-[var(--pf-ink-muted)]">
        {icon}
        <p className="truncate text-[10px] font-semibold">{label}</p>
      </div>
      <p
        className={cn(
          "mt-2 truncate font-mono text-base font-semibold tabular-nums text-[var(--pf-ink)]",
          tone,
        )}
        title={value}
      >
        {value}
      </p>
      {detail ? (
        <p className="mt-1 truncate text-[10px] text-[var(--pf-ink-muted)]" title={detail}>
          {detail}
        </p>
      ) : null}
    </article>
  );
}

function DailySettingsForm({
  settings,
  loading,
  unavailable,
  mutation,
}: {
  settings: PrivateFundInvestmentDailySettings | null;
  loading: boolean;
  unavailable: boolean;
  mutation: ReturnType<typeof useUpdatePrivateFundInvestmentDailySettings>;
}) {
  const { t } = useTranslation();
  const [draft, setDraft] = useState<SettingsDraft>(() => draftFromSettings(settings));
  const [dirty, setDirty] = useState(false);

  useEffect(() => {
    if (!dirty) setDraft(draftFromSettings(settings));
  }, [dirty, settings]);

  const invalidFields = useMemo(() => {
    const invalid = new Set<SettingsField>();
    const positiveFields: SettingsField[] = [
      "buyCost",
      "positionQuantity",
      "investedAmount",
      "targetPrice",
    ];
    const thresholdFields: SettingsField[] = [
      "dailyChangeThresholdPct",
      "costDrawdownThresholdPct",
      "maxDrawdownThresholdPct",
    ];
    for (const field of positiveFields) {
      if (
        draft[field].trim() &&
        (!Number.isFinite(Number(draft[field])) || Number(draft[field]) <= 0)
      ) {
        invalid.add(field);
      }
    }
    for (const field of thresholdFields) {
      if (
        draft[field].trim() &&
        (!Number.isFinite(Number(draft[field])) || Number(draft[field]) <= 0)
      ) {
        invalid.add(field);
      }
    }
    return invalid;
  }, [draft]);

  const updateField = (field: SettingsField, value: string) => {
    setDraft((current) => ({ ...current, [field]: value }));
    setDirty(true);
    mutation.reset();
  };

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    if (invalidFields.size || unavailable || !settings) return;
    const input: UpdateInvestmentDailySettingsInput = {
      enabled: draft.enabled,
      buyCost: optionalNumber(draft.buyCost),
      positionQuantity: optionalNumber(draft.positionQuantity),
      investedAmount: optionalNumber(draft.investedAmount),
      targetPrice: optionalNumber(draft.targetPrice),
      dailyChangeThresholdPct: optionalNumber(draft.dailyChangeThresholdPct),
      costDrawdownThresholdPct: optionalNumber(draft.costDrawdownThresholdPct),
      maxDrawdownThresholdPct: optionalNumber(draft.maxDrawdownThresholdPct),
    };
    try {
      await mutation.mutateAsync(input);
      setDirty(false);
    } catch {
      // React Query keeps the request error visible below the form.
    }
  };

  const fields: Array<{
    key: SettingsField;
    label: string;
    placeholder: string;
    suffix?: string;
  }> = [
    {
      key: "buyCost",
      label: t("prePost.post.daily.settings.buyCost"),
      placeholder: t("prePost.post.daily.settings.pricePlaceholder"),
    },
    {
      key: "positionQuantity",
      label: t("prePost.post.daily.settings.positionQuantity"),
      placeholder: t("prePost.post.daily.settings.quantityPlaceholder"),
    },
    {
      key: "investedAmount",
      label: t("prePost.post.daily.settings.investedAmount"),
      placeholder: t("prePost.post.daily.settings.amountPlaceholder"),
    },
    {
      key: "targetPrice",
      label: t("prePost.post.daily.settings.targetPrice"),
      placeholder: t("prePost.post.daily.settings.pricePlaceholder"),
    },
    {
      key: "dailyChangeThresholdPct",
      label: t("prePost.post.daily.settings.dailyChangeThreshold"),
      placeholder: t("prePost.post.daily.settings.optionalThreshold"),
      suffix: "%",
    },
    {
      key: "costDrawdownThresholdPct",
      label: t("prePost.post.daily.settings.costDrawdownThreshold"),
      placeholder: t("prePost.post.daily.settings.optionalThreshold"),
      suffix: "%",
    },
    {
      key: "maxDrawdownThresholdPct",
      label: t("prePost.post.daily.settings.maxDrawdownThreshold"),
      placeholder: t("prePost.post.daily.settings.optionalThreshold"),
      suffix: "%",
    },
  ];

  return (
    <form
      aria-busy={loading || mutation.isPending}
      className="overflow-hidden rounded-xl border border-[var(--pf-line)] bg-[var(--pf-panel-raised)] shadow-[var(--pf-shadow)]"
      onSubmit={submit}
    >
      <header className="flex flex-col gap-3 border-b border-[var(--pf-line)] px-4 py-3 sm:flex-row sm:items-start sm:justify-between">
        <div className="flex items-start gap-3">
          <Settings2 className="mt-0.5 size-4 shrink-0 text-[var(--pf-accent)]" />
          <div>
            <h3 className="text-sm font-semibold text-[var(--pf-ink)]">
              {t("prePost.post.daily.settings.title")}
            </h3>
            <p className="mt-1 max-w-3xl text-[10px] leading-4 text-[var(--pf-ink-muted)]">
              {t("prePost.post.daily.settings.description")}
            </p>
          </div>
        </div>
        <label className="inline-flex shrink-0 cursor-pointer items-center gap-2 text-xs font-semibold text-[var(--pf-ink-secondary)]">
          <input
            aria-label={t("prePost.post.daily.settings.enabled")}
            checked={draft.enabled}
            className="size-4 accent-[var(--pf-accent)] focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--pf-accent)]"
            disabled={loading || unavailable || mutation.isPending}
            onChange={(event) => {
              setDraft((current) => ({ ...current, enabled: event.target.checked }));
              setDirty(true);
              mutation.reset();
            }}
            type="checkbox"
          />
          {t("prePost.post.daily.settings.enabled")}
        </label>
      </header>

      {loading ? (
        <div className="grid gap-3 p-4 sm:grid-cols-2 xl:grid-cols-4">
          {Array.from({ length: 7 }, (_, index) => (
            <div
              className="h-14 animate-pulse rounded-lg bg-[var(--pf-panel-subtle)]"
              key={index}
            />
          ))}
        </div>
      ) : (
        <div className="grid gap-3 p-4 sm:grid-cols-2 xl:grid-cols-4">
          {fields.map((field) => (
            <label className="space-y-1" key={field.key}>
              <span className="text-[10px] font-semibold text-[var(--pf-ink-muted)]">
                {field.label}
              </span>
              <div className="relative">
                <input
                  aria-invalid={invalidFields.has(field.key)}
                  aria-label={field.label}
                  className={cn(
                    "pf-filter-input font-mono tabular-nums",
                    field.suffix && "pr-8",
                    invalidFields.has(field.key) &&
                      "border-[var(--pf-danger-ink)] focus:border-[var(--pf-danger-ink)]",
                  )}
                  disabled={unavailable || mutation.isPending}
                  inputMode="decimal"
                  min="0.000001"
                  onChange={(event) => updateField(field.key, event.target.value)}
                  placeholder={field.placeholder}
                  step="any"
                  type="number"
                  value={draft[field.key]}
                />
                {field.suffix ? (
                  <span className="pointer-events-none absolute inset-y-0 right-3 flex items-center font-mono text-[10px] text-[var(--pf-ink-muted)]">
                    {field.suffix}
                  </span>
                ) : null}
              </div>
            </label>
          ))}
        </div>
      )}

      <footer className="flex flex-col gap-2 border-t border-[var(--pf-line)] bg-[var(--pf-panel-subtle)] px-4 py-3 sm:flex-row sm:items-center sm:justify-between">
        <div aria-live="polite" className="min-h-4 text-[10px]">
          {unavailable ? (
            <p className="text-[var(--pf-danger-ink)]">
              {t("prePost.post.daily.settings.unavailable")}
            </p>
          ) : invalidFields.size ? (
            <p className="text-[var(--pf-danger-ink)]">
              {t("prePost.post.daily.settings.invalidNumber")}
            </p>
          ) : mutation.isError ? (
            <p className="text-[var(--pf-danger-ink)]">
              {errorText(mutation.error) || t("prePost.post.daily.settings.saveFailed")}
            </p>
          ) : mutation.isSuccess && !dirty ? (
            <p className="text-[var(--pf-success-ink)]">{t("prePost.post.daily.settings.saved")}</p>
          ) : (
            <p className="text-[var(--pf-ink-muted)]">
              {t("prePost.post.daily.settings.positionHint")}
            </p>
          )}
        </div>
        <button
          className="pf-primary-button shrink-0"
          disabled={
            loading || unavailable || mutation.isPending || !dirty || Boolean(invalidFields.size)
          }
          type="submit"
        >
          {mutation.isPending ? (
            <Loader2 className="size-3.5 animate-spin" />
          ) : (
            <Save className="size-3.5" />
          )}
          {mutation.isPending
            ? t("prePost.post.daily.settings.saving")
            : t("prePost.post.daily.settings.save")}
        </button>
      </footer>
    </form>
  );
}

function DailyHistory({
  snapshots,
  currency,
}: {
  snapshots: PrivateFundInvestmentDailySnapshot[];
  currency?: string | null;
}) {
  const { t } = useTranslation();
  const ascending = useMemo(
    () => [...snapshots].sort((left, right) => left.tradeDate.localeCompare(right.tradeDate)),
    [snapshots],
  );
  const descending = useMemo(() => [...ascending].reverse(), [ascending]);
  const chartData = ascending.map((snapshot) => ({
    tradeDate: snapshot.tradeDate,
    close: snapshot.close,
  }));

  if (!snapshots.length) {
    return (
      <section className="rounded-xl border border-dashed border-[var(--pf-line-strong)] bg-[var(--pf-panel-raised)] p-7 text-center">
        <ChartNoAxesCombined className="mx-auto size-6 text-[var(--pf-ink-muted)]" />
        <h3 className="mt-3 text-sm font-semibold text-[var(--pf-ink)]">
          {t("prePost.post.daily.empty.title")}
        </h3>
        <p className="mx-auto mt-1 max-w-xl text-xs leading-5 text-[var(--pf-ink-muted)]">
          {t("prePost.post.daily.empty.description")}
        </p>
      </section>
    );
  }

  return (
    <section className="overflow-hidden rounded-xl border border-[var(--pf-line)] bg-[var(--pf-panel-raised)] shadow-[var(--pf-shadow)]">
      <header className="flex flex-wrap items-center justify-between gap-3 border-b border-[var(--pf-line)] px-4 py-3">
        <div>
          <p className="pf-section-label">{t("prePost.post.daily.history.eyebrow")}</p>
          <h3 className="mt-1 text-sm font-semibold text-[var(--pf-ink)]">
            {t("prePost.post.daily.history.title")}
          </h3>
        </div>
        <span className="text-[10px] text-[var(--pf-ink-muted)]">
          {t("prePost.post.daily.history.count", { count: snapshots.length })}
        </span>
      </header>

      <div
        aria-label={t("prePost.post.daily.history.chartLabel")}
        className="h-44 border-b border-[var(--pf-line)] px-2 pb-2 pt-4"
        role="img"
      >
        <ResponsiveContainer height="100%" width="100%">
          <LineChart data={chartData} margin={{ top: 4, right: 12, bottom: 2, left: -14 }}>
            <CartesianGrid stroke="var(--pf-line)" strokeDasharray="3 4" vertical={false} />
            <XAxis
              dataKey="tradeDate"
              fontSize={10}
              minTickGap={30}
              stroke="var(--pf-ink-muted)"
              tickFormatter={shortTradeDate}
              tickLine={false}
            />
            <YAxis
              domain={["auto", "auto"]}
              fontSize={10}
              stroke="var(--pf-ink-muted)"
              tickLine={false}
              width={52}
            />
            <Tooltip
              contentStyle={{
                background: "var(--pf-panel-raised)",
                border: "1px solid var(--pf-line)",
                borderRadius: 8,
                color: "var(--pf-ink)",
                fontSize: 10,
              }}
              formatter={(value) =>
                formatPrice(typeof value === "number" ? value : Number(value), currency)
              }
              labelFormatter={(label) => formatTradeDate(String(label))}
            />
            <Line
              activeDot={{ r: 3 }}
              connectNulls
              dataKey="close"
              dot={false}
              name={t("prePost.post.daily.metrics.close")}
              stroke="var(--pf-accent)"
              strokeWidth={2}
              type="monotone"
            />
          </LineChart>
        </ResponsiveContainer>
      </div>

      <div className="max-h-[420px] overflow-auto">
        <table className="w-full min-w-[1040px] border-collapse text-left text-[10px]">
          <thead className="sticky top-0 z-10 bg-[var(--pf-panel-subtle)] text-[10px] font-semibold text-[var(--pf-ink-muted)]">
            <tr>
              <th className="px-4 py-2.5">{t("prePost.post.daily.history.tradeDate")}</th>
              <th className="px-3 py-2.5 text-right">{t("prePost.post.daily.metrics.close")}</th>
              <th className="px-3 py-2.5 text-right">
                {t("prePost.post.daily.metrics.dailyChange")}
              </th>
              <th className="px-3 py-2.5 text-right">
                {t("prePost.post.daily.history.unrealizedPnl")}
              </th>
              <th className="px-3 py-2.5 text-right">
                {t("prePost.post.daily.metrics.positionReturn")}
              </th>
              <th className="px-3 py-2.5 text-right">
                {t("prePost.post.daily.metrics.targetGap")}
              </th>
              <th className="px-3 py-2.5 text-right">
                {t("prePost.post.daily.history.maxDrawdown")}
              </th>
              <th className="px-3 py-2.5">{t("prePost.post.daily.history.calculationBasis")}</th>
              <th className="px-4 py-2.5 text-right">{t("prePost.post.daily.history.status")}</th>
            </tr>
          </thead>
          <tbody className="text-[var(--pf-ink-secondary)]">
            {descending.map((snapshot) => {
              const rowCurrency = snapshot.currency || currency;
              return (
                <tr
                  className="border-t border-[var(--pf-line)] first:border-t-0 hover:bg-[var(--pf-panel-subtle)]"
                  key={snapshot.snapshotId || snapshot.tradeDate}
                >
                  <td className="whitespace-nowrap px-4 py-2.5 font-mono tabular-nums">
                    {snapshot.tradeDate}
                  </td>
                  <td className="px-3 py-2.5 text-right font-mono tabular-nums">
                    {formatPrice(snapshot.close, rowCurrency)}
                  </td>
                  <td
                    className={cn(
                      "px-3 py-2.5 text-right font-mono tabular-nums",
                      valueTone(snapshot.changePct),
                    )}
                  >
                    {formatSignedPercent(snapshot.changePct)}
                  </td>
                  <td
                    className={cn(
                      "px-3 py-2.5 text-right font-mono tabular-nums",
                      valueTone(snapshot.unrealizedPnl),
                    )}
                  >
                    {formatMoney(snapshot.unrealizedPnl, rowCurrency)}
                  </td>
                  <td
                    className={cn(
                      "px-3 py-2.5 text-right font-mono tabular-nums",
                      valueTone(snapshot.positionReturnPct),
                    )}
                  >
                    {formatSignedPercent(snapshot.positionReturnPct)}
                  </td>
                  <td className="px-3 py-2.5 text-right font-mono tabular-nums">
                    {formatSignedPercent(snapshot.targetGapPct)}
                  </td>
                  <td className="px-3 py-2.5 text-right font-mono tabular-nums">
                    {formatDrawdownPercent(snapshot.maxDrawdownPct)}
                  </td>
                  <td className="px-3 py-2.5 align-top">
                    <details className="group max-w-[260px]">
                      <summary className="cursor-pointer select-none text-[10px] font-semibold text-[var(--pf-accent-ink)] outline-none hover:underline focus-visible:rounded-sm focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--pf-accent)]">
                        {t("prePost.post.daily.history.viewCalculationBasis")}
                      </summary>
                      <dl className="mt-2 grid grid-cols-[auto_1fr] gap-x-3 gap-y-1 rounded-md bg-[var(--pf-panel-subtle)] p-2 text-[10px]">
                        <dt className="text-[var(--pf-ink-muted)]">
                          {t("prePost.post.daily.settings.buyCost")}
                        </dt>
                        <dd className="text-right font-mono tabular-nums text-[var(--pf-ink)]">
                          {formatPrice(snapshot.buyCost, rowCurrency)}
                        </dd>
                        <dt className="text-[var(--pf-ink-muted)]">
                          {t("prePost.post.daily.settings.positionQuantity")}
                        </dt>
                        <dd className="text-right font-mono tabular-nums text-[var(--pf-ink)]">
                          {snapshot.positionQuantity === null
                            ? "—"
                            : formatNumber(snapshot.positionQuantity, 4)}
                        </dd>
                        <dt className="text-[var(--pf-ink-muted)]">
                          {t("prePost.post.daily.settings.investedAmount")}
                        </dt>
                        <dd className="text-right font-mono tabular-nums text-[var(--pf-ink)]">
                          {formatAmount(snapshot.investedAmount, rowCurrency)}
                        </dd>
                        <dt className="text-[var(--pf-ink-muted)]">
                          {t("prePost.post.daily.settings.targetPrice")}
                        </dt>
                        <dd className="text-right font-mono tabular-nums text-[var(--pf-ink)]">
                          {formatPrice(snapshot.targetPrice, rowCurrency)}
                        </dd>
                        <dt className="text-[var(--pf-ink-muted)]">
                          {t("prePost.post.daily.settings.dailyChangeThreshold")}
                        </dt>
                        <dd className="text-right font-mono tabular-nums text-[var(--pf-ink)]">
                          {formatThresholdPercent(snapshot.dailyChangeThresholdPct)}
                        </dd>
                        <dt className="text-[var(--pf-ink-muted)]">
                          {t("prePost.post.daily.settings.costDrawdownThreshold")}
                        </dt>
                        <dd className="text-right font-mono tabular-nums text-[var(--pf-ink)]">
                          {formatThresholdPercent(snapshot.costDrawdownThresholdPct)}
                        </dd>
                        <dt className="text-[var(--pf-ink-muted)]">
                          {t("prePost.post.daily.settings.maxDrawdownThreshold")}
                        </dt>
                        <dd className="text-right font-mono tabular-nums text-[var(--pf-ink)]">
                          {formatThresholdPercent(snapshot.maxDrawdownThresholdPct)}
                        </dd>
                      </dl>
                    </details>
                  </td>
                  <td className="px-4 py-2.5 text-right">
                    <span
                      className={cn(
                        "inline-flex rounded-full px-2 py-0.5 text-[10px] font-semibold",
                        riskStyle(snapshot.status),
                      )}
                    >
                      {t(`prePost.post.daily.riskStatus.${snapshot.status}`, {
                        defaultValue: t("prePost.post.daily.riskStatus.unknown"),
                      })}
                    </span>
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </section>
  );
}

export function InvestmentDailyTrackingPanel({
  datasetId,
  defaultCurrency,
}: {
  datasetId: string;
  defaultCurrency?: string | null;
}) {
  const { t } = useTranslation();
  const settingsQuery = usePrivateFundInvestmentDailySettings(datasetId);
  const snapshotsQuery = usePrivateFundInvestmentDailySnapshots(datasetId, HISTORY_FILTERS);
  const latestQuery = useLatestPrivateFundInvestmentDailySnapshot(datasetId);
  const settingsMutation = useUpdatePrivateFundInvestmentDailySettings(datasetId);
  const syncMutation = useSyncPrivateFundInvestmentDailySnapshot(datasetId);
  const snapshots = snapshotsQuery.data?.snapshots ?? EMPTY_SNAPSHOTS;
  const sortedSnapshots = useMemo(
    () => [...snapshots].sort((left, right) => left.tradeDate.localeCompare(right.tradeDate)),
    [snapshots],
  );
  const latestFromHistory = sortedSnapshots.at(-1) ?? null;
  const latest = useMemo(
    () => newestSnapshot(latestFromHistory, latestQuery.data ?? null),
    [latestFromHistory, latestQuery.data],
  );
  const currency = latest?.currency || defaultCurrency;
  const loadErrors = [settingsQuery.error, snapshotsQuery.error, latestQuery.error]
    .map(errorText)
    .filter(Boolean);
  const settingsUnavailable =
    Boolean(settingsQuery.error) || (!settingsQuery.isLoading && !settingsQuery.data);
  const historyUnavailable = Boolean(snapshotsQuery.error) && !snapshotsQuery.data;
  const marketLoading =
    !latest &&
    ((snapshotsQuery.isLoading && !snapshotsQuery.data) ||
      (latestQuery.isLoading && latestQuery.data === undefined));
  const marketUnavailable = !latest && historyUnavailable && Boolean(latestQuery.error);
  const trackingState =
    settingsQuery.isLoading && !settingsQuery.data
      ? "loading"
      : settingsUnavailable
        ? "unavailable"
        : settingsQuery.data?.enabled
          ? "enabled"
          : "disabled";
  const lastSyncStatus = settingsQuery.data?.lastSyncStatus.trim() ?? "";
  const lastSyncStatusLabel = lastSyncStatus
    ? t(`prePost.post.daily.sync.status.${lastSyncStatus}`, {
        defaultValue: t("prePost.post.daily.autoSync.statusUnknown"),
      })
    : t("prePost.post.daily.autoSync.statusUnknown");
  const lastSyncTone =
    lastSyncStatus === "provider_error"
      ? "text-[var(--pf-danger-ink)]"
      : ["delayed_or_no_data", "no_data"].includes(lastSyncStatus)
        ? "text-[var(--pf-review-ink)]"
        : "text-[var(--pf-ink-muted)]";
  const syncStatus = syncMutation.data?.status;
  const syncNotice = syncMutation.data
    ? summaryText(syncMutation.data.summary) ||
      (syncStatus && syncStatus !== "completed"
        ? t(`prePost.post.daily.sync.status.${syncStatus}`, {
            defaultValue: t("prePost.post.daily.sync.noData"),
          })
        : syncMutation.data.snapshot
          ? t("prePost.post.daily.sync.complete")
          : t(`prePost.post.daily.sync.status.${syncStatus ?? "no_data"}`, {
              defaultValue: t("prePost.post.daily.sync.noData"),
            }))
    : "";
  const syncSucceeded = syncMutation.data
    ? syncStatus
      ? syncStatus === "completed"
      : Boolean(syncMutation.data.snapshot)
    : false;
  const syncProviderFailed = syncStatus === "provider_error";
  const syncNeedsAttention = ["delayed_or_no_data", "no_data"].includes(syncStatus ?? "");

  return (
    <div
      aria-busy={
        settingsQuery.isLoading ||
        snapshotsQuery.isLoading ||
        latestQuery.isLoading ||
        syncMutation.isPending
      }
      className="space-y-4"
    >
      <section className="flex flex-col gap-3 rounded-xl border border-[var(--pf-line)] bg-[var(--pf-panel-raised)] p-4 shadow-[var(--pf-shadow)] sm:flex-row sm:items-center sm:justify-between">
        <div>
          <div className="flex items-center gap-2">
            <CalendarDays className="size-4 text-[var(--pf-accent)]" />
            <h3 className="text-sm font-semibold text-[var(--pf-ink)]">
              {t("prePost.post.daily.title")}
            </h3>
            <span
              className={cn(
                "rounded-full px-2 py-0.5 text-[10px] font-semibold",
                trackingState === "enabled"
                  ? "bg-[var(--pf-success-soft)] text-[var(--pf-success-ink)]"
                  : trackingState === "unavailable"
                    ? "bg-[var(--pf-review-soft)] text-[var(--pf-review-ink)]"
                    : "bg-[var(--pf-panel-subtle)] text-[var(--pf-ink-muted)]",
              )}
            >
              {t(`prePost.post.daily.trackingState.${trackingState}`)}
            </span>
          </div>
          <p className="mt-1 max-w-3xl text-[10px] leading-4 text-[var(--pf-ink-muted)]">
            {t("prePost.post.daily.description")}
          </p>
          {settingsQuery.data ? (
            <p className={cn("mt-1 text-[10px] leading-4", lastSyncTone)}>
              {settingsQuery.data.lastSyncAttemptAt
                ? t("prePost.post.daily.autoSync.lastAttempt", {
                    time: formatSyncTime(settingsQuery.data.lastSyncAttemptAt),
                    status: lastSyncStatusLabel,
                  })
                : t("prePost.post.daily.autoSync.notAttempted")}
            </p>
          ) : null}
        </div>
        <button
          className="pf-primary-button shrink-0"
          disabled={syncMutation.isPending}
          onClick={() => {
            syncMutation.reset();
            syncMutation.mutate();
          }}
          type="button"
        >
          {syncMutation.isPending ? (
            <Loader2 className="size-3.5 animate-spin" />
          ) : (
            <RefreshCw className="size-3.5" />
          )}
          {syncMutation.isPending
            ? t("prePost.post.daily.sync.syncing")
            : t("prePost.post.daily.sync.action")}
        </button>
      </section>

      {loadErrors.length ? (
        <div
          className="flex flex-col gap-2 rounded-lg bg-[var(--pf-danger-soft)] px-3 py-2 text-xs text-[var(--pf-danger-ink)] sm:flex-row sm:items-center sm:justify-between"
          role="alert"
        >
          <p className="flex items-start gap-2">
            <AlertTriangle className="mt-0.5 size-3.5 shrink-0" />
            {loadErrors.join("；")}
          </p>
          <button
            className="pf-secondary-button shrink-0"
            onClick={() => {
              void settingsQuery.refetch();
              void snapshotsQuery.refetch();
              void latestQuery.refetch();
            }}
            type="button"
          >
            <RefreshCw className="size-3.5" />
            {t("common.retry")}
          </button>
        </div>
      ) : null}
      {syncMutation.isError ? (
        <p
          aria-live="polite"
          className="rounded-lg bg-[var(--pf-danger-soft)] px-3 py-2 text-xs text-[var(--pf-danger-ink)]"
          role="alert"
        >
          {errorText(syncMutation.error) || t("prePost.post.daily.sync.failed")}
        </p>
      ) : syncNotice ? (
        <p
          aria-live="polite"
          className={cn(
            "rounded-lg px-3 py-2 text-xs",
            syncProviderFailed
              ? "bg-[var(--pf-danger-soft)] text-[var(--pf-danger-ink)]"
              : syncNeedsAttention
                ? "bg-[var(--pf-review-soft)] text-[var(--pf-review-ink)]"
                : syncSucceeded
                  ? "bg-[var(--pf-success-soft)] text-[var(--pf-success-ink)]"
                  : "bg-[var(--pf-panel-subtle)] text-[var(--pf-ink-secondary)]",
          )}
        >
          {syncNotice}
        </p>
      ) : null}

      {marketLoading ? (
        <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-6">
          {Array.from({ length: 6 }, (_, index) => (
            <div
              className="h-24 animate-pulse rounded-xl bg-[var(--pf-panel-subtle)]"
              key={index}
            />
          ))}
        </div>
      ) : marketUnavailable ? (
        <section
          className="rounded-xl border border-dashed border-[var(--pf-line-strong)] bg-[var(--pf-panel-raised)] p-5 text-center"
          role="status"
        >
          <AlertTriangle className="mx-auto size-5 text-[var(--pf-review-ink)]" />
          <h3 className="mt-2 text-sm font-semibold text-[var(--pf-ink)]">
            {t("prePost.post.daily.unavailable.title")}
          </h3>
          <p className="mt-1 text-xs text-[var(--pf-ink-muted)]">
            {t("prePost.post.daily.unavailable.description")}
          </p>
        </section>
      ) : (
        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-6">
          <MetricCard
            detail={
              latest
                ? t("prePost.post.daily.metrics.freshness", {
                    source: latest.source?.trim() || t("prePost.post.daily.metrics.unknownSource"),
                    time: latest.syncedAt
                      ? formatSyncTime(latest.syncedAt)
                      : t("prePost.post.daily.metrics.pendingSync"),
                  })
                : t("prePost.post.daily.metrics.pendingSync")
            }
            icon={<CalendarDays className="size-3.5" />}
            label={t("prePost.post.daily.metrics.latestTradeDate")}
            value={latest ? formatTradeDate(latest.tradeDate) : "—"}
          />
          <MetricCard
            icon={<ChartNoAxesCombined className="size-3.5" />}
            label={t("prePost.post.daily.metrics.close")}
            value={formatPrice(latest?.close ?? null, currency)}
          />
          <MetricCard
            icon={<ChartNoAxesCombined className="size-3.5" />}
            label={t("prePost.post.daily.metrics.dailyChange")}
            tone={valueTone(latest?.changePct ?? null)}
            value={formatSignedPercent(latest?.changePct ?? null)}
          />
          <MetricCard
            detail={
              latest?.unrealizedPnl === null || latest?.unrealizedPnl === undefined
                ? undefined
                : t("prePost.post.daily.metrics.unrealizedPnlDetail", {
                    value: formatMoney(latest.unrealizedPnl, currency),
                  })
            }
            icon={<WalletCards className="size-3.5" />}
            label={t("prePost.post.daily.metrics.positionReturn")}
            tone={valueTone(latest?.positionReturnPct ?? null)}
            value={formatSignedPercent(latest?.positionReturnPct ?? null)}
          />
          <MetricCard
            icon={<Target className="size-3.5" />}
            label={t("prePost.post.daily.metrics.targetGap")}
            tone={
              latest?.status === "target_reached"
                ? "text-[var(--pf-success-ink)]"
                : valueTone(latest?.targetGapPct ?? null)
            }
            value={formatSignedPercent(latest?.targetGapPct ?? null)}
          />
          <MetricCard
            detail={
              latest?.alerts.length
                ? t("prePost.post.daily.metrics.alertCount", { count: latest.alerts.length })
                : t("prePost.post.daily.metrics.noAlerts")
            }
            icon={
              latest && ["normal", "target_reached"].includes(latest.status) ? (
                <ShieldCheck className="size-3.5" />
              ) : (
                <CircleAlert className="size-3.5" />
              )
            }
            label={t("prePost.post.daily.metrics.riskStatus")}
            tone={latest ? riskTextStyle(latest.status) : undefined}
            value={
              latest
                ? t(`prePost.post.daily.riskStatus.${latest.status}`, {
                    defaultValue: t("prePost.post.daily.riskStatus.unknown"),
                  })
                : "—"
            }
          />
        </div>
      )}

      {latest?.alerts.length ? (
        <section
          aria-label={t("prePost.post.daily.alerts.title")}
          className="overflow-hidden rounded-xl border border-[var(--pf-line)] bg-[var(--pf-panel-raised)] shadow-[var(--pf-shadow)]"
        >
          <header
            className={cn(
              "flex items-center gap-2 border-b border-[var(--pf-line)] px-4 py-2.5",
              riskStyle(latest.status),
            )}
          >
            <CircleAlert className="size-3.5" />
            <h3 className="text-xs font-semibold">{t("prePost.post.daily.alerts.title")}</h3>
          </header>
          {latest.alerts.map((alert) => (
            <article
              className="border-t border-[var(--pf-line)] px-4 py-3 first:border-t-0"
              key={`${alert.alertType}-${alert.threshold ?? "none"}`}
            >
              <div className="flex flex-wrap items-center gap-2">
                <span
                  className={cn(
                    "rounded-full px-2 py-0.5 text-[10px] font-semibold",
                    riskStyle(alert.severity),
                  )}
                >
                  {t(`prePost.post.daily.riskStatus.${alert.severity}`, {
                    defaultValue: t("prePost.post.daily.riskStatus.unknown"),
                  })}
                </span>
                <h4 className="text-xs font-semibold text-[var(--pf-ink)]">
                  {alert.title ||
                    t(`prePost.post.daily.alertTypes.${alert.alertType}`, {
                      defaultValue: t("prePost.post.daily.alertTypes.unknown"),
                    })}
                </h4>
              </div>
              {alert.message ? (
                <p className="mt-1 text-[10px] leading-4 text-[var(--pf-ink-secondary)]">
                  {alert.message}
                </p>
              ) : null}
            </article>
          ))}
        </section>
      ) : null}

      {snapshotsQuery.isLoading && !snapshotsQuery.data ? (
        <div className="h-64 animate-pulse rounded-xl bg-[var(--pf-panel-subtle)]" />
      ) : historyUnavailable ? (
        <section
          className="rounded-xl border border-dashed border-[var(--pf-line-strong)] bg-[var(--pf-panel-raised)] p-5 text-center"
          role="status"
        >
          <AlertTriangle className="mx-auto size-5 text-[var(--pf-review-ink)]" />
          <h3 className="mt-2 text-sm font-semibold text-[var(--pf-ink)]">
            {t("prePost.post.daily.unavailable.historyTitle")}
          </h3>
          <p className="mt-1 text-xs text-[var(--pf-ink-muted)]">
            {t("prePost.post.daily.unavailable.historyDescription")}
          </p>
        </section>
      ) : (
        <DailyHistory currency={currency} snapshots={snapshots} />
      )}

      <p className="rounded-lg bg-[var(--pf-panel-subtle)] px-3 py-2 text-[10px] leading-4 text-[var(--pf-ink-muted)]">
        {t("prePost.post.daily.disclaimer")}
      </p>

      <DailySettingsForm
        loading={settingsQuery.isLoading}
        mutation={settingsMutation}
        settings={settingsQuery.data ?? null}
        unavailable={settingsUnavailable}
      />
    </div>
  );
}
