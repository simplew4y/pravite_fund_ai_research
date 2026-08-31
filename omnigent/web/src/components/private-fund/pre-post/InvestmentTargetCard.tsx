import { Check, Loader2, PencilLine } from "lucide-react";
import { type FormEvent, useEffect, useState } from "react";
import { useTranslation } from "react-i18next";

import type {
  PrivateFundInvestmentTarget,
  UpdateInvestmentTargetInput,
} from "@/lib/privateFundInvestmentApi";

export function InvestmentTargetCard({
  target,
  pending,
  error,
  onSave,
}: {
  target: PrivateFundInvestmentTarget | null | undefined;
  pending: boolean;
  error?: string;
  onSave: (input: UpdateInvestmentTargetInput) => Promise<unknown>;
}) {
  const { t } = useTranslation();
  const [editing, setEditing] = useState(!target);
  const [securityName, setSecurityName] = useState(target?.securityName ?? "");
  const [securityCode, setSecurityCode] = useState(target?.securityCode ?? "");
  const [market, setMarket] = useState(target?.market ?? "");
  const [exchange, setExchange] = useState(target?.exchange ?? "");
  const [currency, setCurrency] = useState(target?.currency ?? "CNY");
  const automaticallyResolved = target?.metadata.identity_auto_created === true;

  useEffect(() => {
    setSecurityName(target?.securityName ?? "");
    setSecurityCode(target?.securityCode ?? "");
    setMarket(target?.market ?? "");
    setExchange(target?.exchange ?? "");
    setCurrency(target?.currency ?? "CNY");
    if (!target) setEditing(true);
  }, [target]);

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    if (!securityName.trim() || !securityCode.trim() || pending) return;
    try {
      await onSave({
        securityName: securityName.trim(),
        securityCode: securityCode.trim().toUpperCase(),
        market: market.trim(),
        exchange: exchange.trim(),
        currency: currency.trim().toUpperCase() || "CNY",
        metadata: target?.metadata ?? {},
        status: target?.status ?? "active",
      });
      setEditing(false);
    } catch {
      // Mutation state renders the server error below.
    }
  };

  return (
    <section className="rounded-xl border border-[var(--pf-line)] bg-[var(--pf-panel-raised)] shadow-[var(--pf-shadow)]">
      <header className="flex items-start justify-between gap-3 border-b border-[var(--pf-line)] px-4 py-3">
        <div>
          <div className="flex flex-wrap items-center gap-2">
            <p className="pf-section-label">{t("prePost.target.eyebrow")}</p>
            {automaticallyResolved ? (
              <span className="rounded-md bg-[var(--pf-success-soft)] px-2 py-0.5 text-[9px] font-semibold text-[var(--pf-success-ink)]">
                {t("prePost.target.autoResolved")}
              </span>
            ) : null}
          </div>
          <h2 className="mt-1 text-sm font-semibold text-[var(--pf-ink)]">
            {t("prePost.target.title")}
          </h2>
        </div>
        {target && !editing ? (
          <button className="pf-secondary-button" onClick={() => setEditing(true)} type="button">
            <PencilLine className="size-3.5" />
            {t("common.edit")}
          </button>
        ) : null}
      </header>

      {editing ? (
        <form className="space-y-3 p-4" onSubmit={submit}>
          <div className="grid gap-3 sm:grid-cols-2">
            <label className="space-y-1.5">
              <span className="text-[10px] font-semibold text-[var(--pf-ink-muted)]">
                {t("prePost.target.securityName")}
              </span>
              <input
                aria-label={t("prePost.target.securityName")}
                autoFocus={!target}
                className="pf-filter-input"
                onChange={(event) => setSecurityName(event.target.value)}
                placeholder={t("prePost.target.securityNamePlaceholder")}
                value={securityName}
              />
            </label>
            <label className="space-y-1.5">
              <span className="text-[10px] font-semibold text-[var(--pf-ink-muted)]">
                {t("prePost.target.currency")}
              </span>
              <input
                aria-label={t("prePost.target.currency")}
                className="pf-filter-input font-mono"
                onChange={(event) => setCurrency(event.target.value)}
                placeholder={t("prePost.target.currencyPlaceholder")}
                value={currency}
              />
            </label>
            <label className="space-y-1.5">
              <span className="text-[10px] font-semibold text-[var(--pf-ink-muted)]">
                {t("prePost.target.securityCode")}
              </span>
              <input
                aria-label={t("prePost.target.securityCode")}
                className="pf-filter-input font-mono"
                onChange={(event) => setSecurityCode(event.target.value)}
                placeholder={t("prePost.target.securityCodePlaceholder")}
                value={securityCode}
              />
            </label>
            <label className="space-y-1.5">
              <span className="text-[10px] font-semibold text-[var(--pf-ink-muted)]">
                {t("prePost.target.market")}
              </span>
              <input
                aria-label={t("prePost.target.market")}
                className="pf-filter-input"
                onChange={(event) => setMarket(event.target.value)}
                placeholder={t("prePost.target.marketPlaceholder")}
                value={market}
              />
            </label>
            <label className="space-y-1.5">
              <span className="text-[10px] font-semibold text-[var(--pf-ink-muted)]">
                {t("prePost.target.exchange")}
              </span>
              <input
                aria-label={t("prePost.target.exchange")}
                className="pf-filter-input"
                onChange={(event) => setExchange(event.target.value)}
                placeholder={t("prePost.target.exchangePlaceholder")}
                value={exchange}
              />
            </label>
          </div>
          {error ? (
            <p className="rounded-lg bg-[var(--pf-danger-soft)] px-3 py-2 text-xs text-[var(--pf-danger-ink)]">
              {error}
            </p>
          ) : null}
          <div className="flex justify-end gap-2 border-t border-[var(--pf-line)] pt-3">
            {target ? (
              <button
                className="pf-secondary-button"
                disabled={pending}
                onClick={() => setEditing(false)}
                type="button"
              >
                {t("common.cancel")}
              </button>
            ) : null}
            <button
              className="pf-primary-button"
              disabled={pending || !securityName.trim() || !securityCode.trim()}
              type="submit"
            >
              {pending ? (
                <Loader2 className="size-3.5 animate-spin" />
              ) : (
                <Check className="size-3.5" />
              )}
              {pending ? t("prePost.target.saving") : t("common.save")}
            </button>
          </div>
        </form>
      ) : (
        <dl className="grid gap-px bg-[var(--pf-line)] sm:grid-cols-2 xl:grid-cols-5">
          {[
            [t("prePost.target.securityName"), target?.securityName || "—"],
            [t("prePost.target.securityCode"), target?.securityCode || "—"],
            [t("prePost.target.market"), target?.market || "—"],
            [t("prePost.target.exchange"), target?.exchange || "—"],
            [t("prePost.target.currency"), target?.currency || "—"],
          ].map(([label, value]) => (
            <div className="bg-[var(--pf-panel-raised)] px-4 py-3" key={label}>
              <dt className="text-[10px] text-[var(--pf-ink-muted)]">{label}</dt>
              <dd className="mt-1 truncate text-sm font-semibold text-[var(--pf-ink)]">{value}</dd>
            </div>
          ))}
        </dl>
      )}
    </section>
  );
}
