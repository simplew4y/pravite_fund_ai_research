import { AlertTriangle, BellRing, ChevronDown, Link2, TrendingUp } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { useTranslation } from "react-i18next";

import { usePrivateFundInvestmentMetricLinks } from "@/hooks/usePrivateFundInvestmentTracking";
import type { PrivateFundInvestmentMetricLink } from "@/lib/privateFundInvestmentApi";
import { currentAppLocale } from "@/lib/localeFormat";
import { cn } from "@/lib/utils";
import { investmentUnitDisplayName } from "./investmentFieldLocalization";

const GROUPS = ["valuation", "operating", "risk", "thesis", "other"] as const;
const PREVIEW_CARD_COUNT = 6;
const ATTENTION_STATUSES = new Set(["breached", "exceeded"]);

type MetricGroup = (typeof GROUPS)[number];
type MetricCardEntry = { group: MetricGroup; link: PrivateFundInvestmentMetricLink };

function researchPriorityScore({ group, link }: MetricCardEntry): number {
  const statusScore: Record<string, number> = {
    breached: 140,
    exceeded: 130,
    below_target: 70,
    changed: 55,
    below_reference: 40,
    above_reference: 30,
    reached: 25,
    normal: 10,
    within_range: 10,
    awaiting_update: -20,
  };
  const groupScore: Record<MetricGroup, number> = {
    valuation: 20,
    operating: 18,
    risk: 16,
    thesis: 14,
    other: 0,
  };
  const deviationScore = Math.min(Math.abs(link.relativeDeviation ?? 0) * 100, 20);
  return (
    (statusScore[link.status] ?? 0) +
    groupScore[group] +
    (link.topLevel ? 24 : 0) +
    (link.role === "primary" ? 20 : 0) +
    (link.ruleActive ? 14 : 0) +
    (link.latestValue !== null ? 10 : 0) +
    deviationScore
  );
}

function selectResearchPreview(cards: MetricCardEntry[], count: number): MetricCardEntry[] {
  const ranked = cards
    .map((card, index) => ({ card, index, score: researchPriorityScore(card) }))
    .sort((left, right) => right.score - left.score || left.index - right.index);
  const selected: MetricCardEntry[] = [];
  const selectedIds = new Set<string>();
  const add = (card?: MetricCardEntry) => {
    if (!card || selected.length >= count || selectedIds.has(card.link.linkId)) return;
    selected.push(card);
    selectedIds.add(card.link.linkId);
  };

  for (const entry of ranked) {
    if (ATTENTION_STATUSES.has(entry.card.link.status)) add(entry.card);
  }
  for (const group of GROUPS) {
    if (selected.some((card) => card.group === group)) continue;
    add(ranked.find((entry) => entry.card.group === group)?.card);
  }
  for (const entry of ranked) add(entry.card);

  return selected;
}

function formatNumber(value: number): string {
  return new Intl.NumberFormat(currentAppLocale(), {
    maximumFractionDigits: 4,
  }).format(value);
}

function formatMetricValue(link: PrivateFundInvestmentMetricLink, value: number): string {
  const suffix = investmentUnitDisplayName(link.unit, link.currency);
  return `${formatNumber(value)}${suffix}`;
}

function formatDeviation(link: PrivateFundInvestmentMetricLink): string {
  if (link.absoluteDeviation === null) return "";
  const sign = link.absoluteDeviation > 0 ? "+" : "";
  const absolute = `${sign}${formatMetricValue(link, link.absoluteDeviation)}`;
  if (link.relativeDeviation === null) return absolute;
  const relativeSign = link.relativeDeviation > 0 ? "+" : "";
  return `${absolute} / ${relativeSign}${formatNumber(link.relativeDeviation * 100)}%`;
}

function statusStyle(status: string): string {
  if (["breached", "exceeded"].includes(status)) {
    return "bg-[var(--pf-danger-soft)] text-[var(--pf-danger-ink)]";
  }
  if (["normal", "reached", "within_range"].includes(status)) {
    return "bg-[var(--pf-success-soft)] text-[var(--pf-success-ink)]";
  }
  return "bg-[var(--pf-review-soft)] text-[var(--pf-review-ink)]";
}

function errorText(error: unknown): string {
  return error instanceof Error ? error.message : "";
}

export function InvestmentMetricLinkageOverview({ datasetId }: { datasetId: string }) {
  const { t } = useTranslation();
  const [expanded, setExpanded] = useState(false);
  const query = usePrivateFundInvestmentMetricLinks(datasetId);
  const grouped = useMemo(() => {
    const links = query.data?.links ?? [];
    return GROUPS.map((group) => ({
      group,
      links: links.filter((link) => link.group === group),
    })).filter((entry) => entry.links.length > 0);
  }, [query.data?.links]);
  const cards = useMemo(
    () => grouped.flatMap(({ group, links }) => links.map((link) => ({ group, link }))),
    [grouped],
  );
  const previewCards = useMemo(() => selectResearchPreview(cards, PREVIEW_CARD_COUNT), [cards]);
  const visibleCards = expanded ? cards : previewCards;
  const featuredLatest = useMemo(() => {
    const valuationLinks = cards.filter(
      ({ group, link }) => group === "valuation" && link.latestValue !== null,
    );
    return (
      valuationLinks.find(({ link }) => link.topLevel && link.role === "primary") ??
      valuationLinks.find(({ link }) => link.role === "primary") ??
      valuationLinks.find(({ link }) => link.topLevel) ??
      valuationLinks[0]
    );
  }, [cards]);

  useEffect(() => setExpanded(false), [datasetId]);

  return (
    <section
      aria-labelledby="investment-metric-linkage-title"
      className="overflow-hidden rounded-xl border border-[var(--pf-line)] bg-[var(--pf-panel-raised)] shadow-[var(--pf-shadow)]"
    >
      <header className="flex flex-col gap-2 border-b border-[var(--pf-line)] px-4 py-3 sm:flex-row sm:items-start sm:justify-between">
        <div className="flex items-start gap-3">
          <Link2 className="mt-0.5 size-4 shrink-0 text-[var(--pf-accent)]" />
          <div>
            <h3
              className="text-sm font-semibold text-[var(--pf-ink)]"
              id="investment-metric-linkage-title"
            >
              {t("prePost.post.linkage.title")}
            </h3>
            <p className="mt-1 max-w-3xl text-[10px] leading-4 text-[var(--pf-ink-muted)]">
              {t("prePost.post.linkage.description")}
            </p>
          </div>
        </div>
        {query.data ? (
          <div className="flex shrink-0 items-center gap-3">
            <div className="text-right">
              <p className="font-mono text-[10px] tabular-nums text-[var(--pf-ink-secondary)]">
                {t("prePost.post.linkage.summary", {
                  linked: query.data.summary.linkedCount,
                  total: query.data.summary.metricCount,
                  alerts: query.data.summary.alertCount,
                })}
              </p>
              {cards.length > PREVIEW_CARD_COUNT && !expanded ? (
                <p className="mt-0.5 text-[8px] text-[var(--pf-ink-muted)]">
                  {t("prePost.post.linkage.priorityPreview", {
                    count: PREVIEW_CARD_COUNT,
                  })}
                </p>
              ) : null}
            </div>
            {cards.length > PREVIEW_CARD_COUNT ? (
              <button
                aria-controls="investment-metric-linkage-cards"
                aria-expanded={expanded}
                className="inline-flex items-center gap-1 rounded-md border border-[var(--pf-line)] bg-[var(--pf-panel-subtle)] px-2.5 py-1.5 text-[10px] font-semibold text-[var(--pf-ink-secondary)] transition-colors hover:border-[var(--pf-line-strong)] hover:text-[var(--pf-ink)] focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--pf-accent)]"
                onClick={() => setExpanded((current) => !current)}
                type="button"
              >
                {t(expanded ? "prePost.post.linkage.collapse" : "prePost.post.linkage.expand", {
                  count: expanded ? PREVIEW_CARD_COUNT : cards.length,
                })}
                <ChevronDown
                  className={cn("size-3 transition-transform", expanded && "rotate-180")}
                />
              </button>
            ) : null}
          </div>
        ) : null}
      </header>

      {query.isLoading ? (
        <div
          aria-label={t("prePost.post.linkage.loading")}
          className="grid gap-2.5 p-3 md:grid-cols-2 xl:grid-cols-3 2xl:grid-cols-4"
        >
          {Array.from({ length: PREVIEW_CARD_COUNT }, (_, index) => (
            <div
              className="h-28 animate-pulse rounded-lg bg-[var(--pf-panel-subtle)]"
              key={index}
            />
          ))}
        </div>
      ) : query.isError ? (
        <p className="m-4 flex items-start gap-2 rounded-lg bg-[var(--pf-danger-soft)] px-3 py-2 text-xs text-[var(--pf-danger-ink)]">
          <AlertTriangle className="mt-0.5 size-3.5 shrink-0" />
          {errorText(query.error) || t("prePost.post.linkage.failed")}
        </p>
      ) : cards.length ? (
        <div>
          {featuredLatest ? (
            <article
              aria-label={t("prePost.post.linkage.latest")}
              className="m-3 overflow-hidden rounded-xl border border-[var(--pf-accent)]/35 bg-[var(--pf-accent-soft)]/35"
              data-testid="investment-featured-latest-value"
            >
              <div className="flex flex-col gap-4 px-4 py-4 sm:flex-row sm:items-center sm:justify-between sm:px-5">
                <div className="flex min-w-0 items-start gap-3">
                  <span className="flex size-9 shrink-0 items-center justify-center rounded-lg bg-[var(--pf-accent)] text-white shadow-[var(--pf-shadow)]">
                    <TrendingUp className="size-4" />
                  </span>
                  <div className="min-w-0">
                    <p className="text-[10px] font-semibold tracking-[0.12em] text-[var(--pf-accent-ink)]">
                      {t("prePost.post.linkage.latest")}
                    </p>
                    <p
                      className="mt-1 font-mono text-3xl font-semibold tracking-tight tabular-nums text-[var(--pf-ink)] sm:text-4xl"
                      title={formatMetricValue(
                        featuredLatest.link,
                        featuredLatest.link.latestValue!,
                      )}
                    >
                      {formatMetricValue(featuredLatest.link, featuredLatest.link.latestValue!)}
                    </p>
                    <p className="mt-1 truncate text-[10px] text-[var(--pf-ink-secondary)]">
                      {featuredLatest.link.name}
                    </p>
                  </div>
                </div>
                <dl className="grid shrink-0 grid-cols-2 gap-x-6 gap-y-3 sm:grid-cols-3">
                  <div>
                    <dt className="text-[9px] font-semibold text-[var(--pf-ink-muted)]">
                      {t("prePost.post.linkage.baseline")}
                    </dt>
                    <dd className="mt-1 font-mono text-sm font-semibold tabular-nums text-[var(--pf-ink)]">
                      {formatMetricValue(featuredLatest.link, featuredLatest.link.baselineValue)}
                    </dd>
                  </div>
                  <div>
                    <dt className="text-[9px] font-semibold text-[var(--pf-ink-muted)]">
                      {t("prePost.post.linkage.deviation")}
                    </dt>
                    <dd className="mt-1 font-mono text-sm font-semibold tabular-nums text-[var(--pf-ink)]">
                      {formatDeviation(featuredLatest.link) || t("prePost.post.linkage.awaiting")}
                    </dd>
                  </div>
                  <div className="col-span-2 sm:col-span-1">
                    <dt className="text-[9px] font-semibold text-[var(--pf-ink-muted)]">
                      {t("prePost.post.linkage.status")}
                    </dt>
                    <dd className="mt-1">
                      <span
                        className={cn(
                          "inline-flex rounded-md px-2 py-1 text-[9px] font-semibold",
                          statusStyle(featuredLatest.link.status),
                        )}
                      >
                        {t(`prePost.post.linkage.statuses.${featuredLatest.link.status}`, {
                          defaultValue: featuredLatest.link.status,
                        })}
                      </span>
                    </dd>
                  </div>
                </dl>
              </div>
              <p className="border-t border-[var(--pf-accent)]/15 px-4 py-2 text-[9px] text-[var(--pf-ink-muted)] sm:px-5">
                {[featuredLatest.link.latestPeriod, featuredLatest.link.latestSource]
                  .filter(Boolean)
                  .join(" · ") || t("prePost.post.linkage.sourcePending")}
              </p>
            </article>
          ) : null}

          <div
            className="grid gap-2.5 p-3 pt-0 md:grid-cols-2 xl:grid-cols-3 2xl:grid-cols-4"
            id="investment-metric-linkage-cards"
          >
            {visibleCards.map(({ group, link }) => {
              const source = [link.latestPeriod, link.latestSource].filter(Boolean).join(" · ");
              return (
                <article
                  aria-label={link.name}
                  className="min-w-0 rounded-lg border border-[var(--pf-line)] bg-[var(--pf-panel-subtle)] p-3 transition-colors hover:border-[var(--pf-line-strong)] hover:bg-[var(--pf-panel-raised)]"
                  key={link.linkId}
                >
                  <header className="flex min-w-0 items-start justify-between gap-2">
                    <div className="min-w-0">
                      <div className="flex items-center gap-1.5 text-[8px] font-semibold tracking-[0.08em] text-[var(--pf-ink-muted)]">
                        <span>{t(`prePost.post.linkage.groups.${group}`)}</span>
                        <span aria-hidden="true">·</span>
                        <span>
                          {t(`prePost.post.linkage.cadence.${link.cadence}`, {
                            defaultValue: link.cadence,
                          })}
                        </span>
                        {link.ruleActive ? (
                          <BellRing
                            aria-label={t("prePost.post.linkage.ruleActive")}
                            className="size-3 shrink-0 text-[var(--pf-accent)]"
                          />
                        ) : null}
                      </div>
                      <h4
                        className="mt-1 truncate text-xs font-semibold text-[var(--pf-ink)]"
                        title={link.name}
                      >
                        {link.name}
                      </h4>
                    </div>
                    <span
                      className={cn(
                        "shrink-0 rounded px-1.5 py-0.5 text-[8px] font-semibold",
                        statusStyle(link.status),
                      )}
                    >
                      {t(`prePost.post.linkage.statuses.${link.status}`, {
                        defaultValue: link.status,
                      })}
                    </span>
                  </header>

                  <dl className="mt-2.5 grid grid-cols-3 divide-x divide-[var(--pf-line)] rounded-md bg-[var(--pf-panel-raised)] py-2">
                    <div className="min-w-0 px-2">
                      <dt className="truncate text-[8px] font-semibold text-[var(--pf-ink-muted)]">
                        {t("prePost.post.linkage.baseline")}
                      </dt>
                      <dd
                        className="mt-1 truncate font-mono text-[10px] font-semibold tabular-nums text-[var(--pf-ink)]"
                        title={formatMetricValue(link, link.baselineValue)}
                      >
                        {formatMetricValue(link, link.baselineValue)}
                      </dd>
                    </div>
                    <div className="min-w-0 px-2">
                      <dt className="truncate text-[8px] font-semibold text-[var(--pf-ink-muted)]">
                        {t("prePost.post.linkage.latest")}
                      </dt>
                      <dd
                        className="mt-1 truncate font-mono text-[10px] font-semibold tabular-nums text-[var(--pf-ink)]"
                        title={
                          link.latestValue === null
                            ? t("prePost.post.linkage.awaiting")
                            : formatMetricValue(link, link.latestValue)
                        }
                      >
                        {link.latestValue === null
                          ? t("prePost.post.linkage.awaiting")
                          : formatMetricValue(link, link.latestValue)}
                      </dd>
                    </div>
                    <div className="min-w-0 px-2">
                      <dt className="truncate text-[8px] font-semibold text-[var(--pf-ink-muted)]">
                        {t("prePost.post.linkage.deviation")}
                      </dt>
                      <dd
                        className="mt-1 truncate font-mono text-[9px] tabular-nums text-[var(--pf-ink-secondary)]"
                        title={formatDeviation(link) || t("prePost.post.linkage.awaiting")}
                      >
                        {formatDeviation(link) || t("prePost.post.linkage.awaiting")}
                      </dd>
                    </div>
                  </dl>

                  <p
                    className="mt-2 truncate text-[8px] text-[var(--pf-ink-muted)]"
                    title={source || t("prePost.post.linkage.sourcePending")}
                  >
                    {source || t("prePost.post.linkage.sourcePending")}
                  </p>
                </article>
              );
            })}
          </div>
        </div>
      ) : !query.isLoading && !grouped.length ? (
        <p className="px-4 py-6 text-center text-xs text-[var(--pf-ink-muted)]">
          {t("prePost.post.linkage.empty")}
        </p>
      ) : null}
    </section>
  );
}
