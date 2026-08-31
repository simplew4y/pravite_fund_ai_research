import {
  AlertTriangle,
  BellRing,
  ChartNoAxesCombined,
  ChevronRight,
  CircleAlert,
  CircleCheckBig,
  Clock3,
  FolderKanban,
  RefreshCw,
  Search,
  ShieldAlert,
  WalletCards,
} from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import {
  CartesianGrid,
  Legend,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";

import {
  usePrivateFundInvestmentPortfolioOverview,
  usePrivateFundInvestmentPortfolioSeries,
} from "@/hooks/usePrivateFundInvestmentPortfolio";
import type {
  PrivateFundInvestmentPortfolioAttentionStatus,
  PrivateFundInvestmentPortfolioProject,
  PrivateFundInvestmentPortfolioSeries,
} from "@/lib/privateFundInvestmentApi";
import { currentAppLocale } from "@/lib/localeFormat";
import { writeActivePrivateFundProjectId } from "@/lib/privateFundApi";
import { useNavigate } from "@/lib/routing";
import { cn } from "@/lib/utils";

const SERIES_COLORS = ["#2f6f5e", "#a2762c", "#6579a8", "#a6574d", "#6d5e86"];
const SYNC_ISSUE_STATUSES = new Set(["provider_error", "no_data", "delayed_or_no_data"]);
const EMPTY_PROJECTS: PrivateFundInvestmentPortfolioProject[] = [];
const EMPTY_SERIES: PrivateFundInvestmentPortfolioSeries[] = [];

type StatusFilter = "all" | "attention" | "normal" | "unconfigured";

function formatDate(value?: string | null): string {
  if (!value) return "—";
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

function formatTradeDate(value?: string | null): string {
  if (!value) return "—";
  const date = new Date(`${value}T00:00:00`);
  if (Number.isNaN(date.getTime())) return value;
  return new Intl.DateTimeFormat(currentAppLocale(), {
    month: "2-digit",
    day: "2-digit",
  }).format(date);
}

function formatNumber(value?: number | null, maximumFractionDigits = 2): string {
  if (value === null || value === undefined || !Number.isFinite(value)) return "—";
  return new Intl.NumberFormat(currentAppLocale(), { maximumFractionDigits }).format(value);
}

function formatPercent(value?: number | null): string {
  if (value === null || value === undefined || !Number.isFinite(value)) return "—";
  return `${value > 0 ? "+" : ""}${formatNumber(value)}%`;
}

function formatMoney(value?: number | null, currency?: string | null): string {
  if (value === null || value === undefined || !Number.isFinite(value)) return "—";
  const code = currency?.trim().toUpperCase();
  if (code && /^[A-Z]{3}$/.test(code)) {
    try {
      return new Intl.NumberFormat(currentAppLocale(), {
        style: "currency",
        currency: code,
        maximumFractionDigits: 0,
      }).format(value);
    } catch {
      // Fall through to the compact numeric representation.
    }
  }
  return `${code ? `${code} ` : ""}${formatNumber(value, 0)}`;
}

function statusStyle(status: PrivateFundInvestmentPortfolioAttentionStatus): string {
  if (status === "urgent") return "bg-[var(--pf-danger-soft)] text-[var(--pf-danger-ink)]";
  if (status === "attention") return "bg-[var(--pf-review-soft)] text-[var(--pf-review-ink)]";
  if (status === "normal") return "bg-[var(--pf-success-soft)] text-[var(--pf-success-ink)]";
  return "bg-[var(--pf-panel-subtle)] text-[var(--pf-ink-muted)]";
}

function valueTone(value?: number | null): string {
  if (value === null || value === undefined || value === 0) return "text-[var(--pf-ink)]";
  return value > 0 ? "text-[var(--pf-success-ink)]" : "text-[var(--pf-danger-ink)]";
}

function shortChartDate(value: string): string {
  return value.length >= 10 ? value.slice(5) : value;
}

function buildChartData(series: PrivateFundInvestmentPortfolioSeries[]) {
  const rows = new Map<string, Record<string, string | number | null>>();
  const lines = series.map((item, index) => {
    const key = `project_${index}`;
    const firstClose = item.points.find((point) => point.close !== null)?.close ?? null;
    for (const point of item.points) {
      const row = rows.get(point.tradeDate) ?? { tradeDate: point.tradeDate };
      row[key] =
        point.positionReturnPct ??
        (firstClose && point.close !== null ? (point.close / firstClose - 1) * 100 : null);
      rows.set(point.tradeDate, row);
    }
    return { key, datasetId: item.datasetId, name: item.projectName, color: SERIES_COLORS[index] };
  });
  return {
    data: [...rows.values()].sort((left, right) =>
      String(left.tradeDate).localeCompare(String(right.tradeDate)),
    ),
    lines,
  };
}

function SummaryCard({
  icon,
  label,
  value,
  detail,
  tone,
}: {
  icon: React.ReactNode;
  label: string;
  value: string | number;
  detail: string;
  tone?: string;
}) {
  return (
    <article className="rounded-xl border border-[var(--pf-line)] bg-[var(--pf-panel-raised)] p-4 shadow-[var(--pf-shadow)]">
      <div className="flex items-center justify-between gap-3">
        <p className="text-[10px] font-semibold text-[var(--pf-ink-muted)]">{label}</p>
        <span className={cn("text-[var(--pf-accent)]", tone)}>{icon}</span>
      </div>
      <p className={cn("mt-3 font-mono text-2xl font-semibold tabular-nums", tone)}>{value}</p>
      <p className="mt-1 text-[10px] leading-4 text-[var(--pf-ink-muted)]">{detail}</p>
    </article>
  );
}

export function PrivateFundInvestmentPortfolioPage() {
  const { t } = useTranslation();
  const navigate = useNavigate();
  const overviewQuery = usePrivateFundInvestmentPortfolioOverview();
  const overview = overviewQuery.data;
  const projects = overview?.projects ?? EMPTY_PROJECTS;
  const [statusFilter, setStatusFilter] = useState<StatusFilter>("all");
  const [marketFilter, setMarketFilter] = useState("all");
  const [search, setSearch] = useState("");
  const [selectedIds, setSelectedIds] = useState<string[]>([]);
  const selectionInitialized = useRef(false);

  useEffect(() => {
    if (selectionInitialized.current || projects.length === 0) return;
    selectionInitialized.current = true;
    setSelectedIds(
      projects
        .filter((project) => project.trackingConfigured && project.latestSnapshot)
        .slice(0, 5)
        .map((project) => project.datasetId),
    );
  }, [projects]);

  const seriesQuery = usePrivateFundInvestmentPortfolioSeries(selectedIds, 30);
  const chart = useMemo(() => buildChartData(seriesQuery.data ?? EMPTY_SERIES), [seriesQuery.data]);
  const markets = useMemo(
    () => [...new Set(projects.map((project) => project.market).filter(Boolean))].sort(),
    [projects],
  );
  const filteredProjects = useMemo(() => {
    const query = search.trim().toLocaleLowerCase();
    return projects.filter((project) => {
      const matchesStatus =
        statusFilter === "all" ||
        (statusFilter === "attention" &&
          ["urgent", "attention"].includes(project.attentionStatus)) ||
        project.attentionStatus === statusFilter;
      const matchesMarket = marketFilter === "all" || project.market === marketFilter;
      const matchesSearch =
        !query ||
        project.projectName.toLocaleLowerCase().includes(query) ||
        project.companyName.toLocaleLowerCase().includes(query) ||
        project.companyTicker.toLocaleLowerCase().includes(query);
      return matchesStatus && matchesMarket && matchesSearch;
    });
  }, [marketFilter, projects, search, statusFilter]);

  const openProject = (project: PrivateFundInvestmentPortfolioProject) => {
    writeActivePrivateFundProjectId(project.datasetId);
    const params = new URLSearchParams({
      private_fund_project: project.datasetId,
      workspace: "prePost",
      stage: "post",
      post_view: "daily",
    });
    navigate(`/?${params}`);
  };

  const toggleSeries = (datasetId: string) => {
    setSelectedIds((current) => {
      if (current.includes(datasetId)) return current.filter((item) => item !== datasetId);
      if (current.length >= 5) return [...current.slice(1), datasetId];
      return [...current, datasetId];
    });
  };

  if (overviewQuery.isLoading && !overview) {
    return (
      <div
        aria-busy="true"
        aria-label={t("investmentPortfolio.loading", "正在加载投后总览")}
        className="private-fund-research-workbench min-h-0 flex-1 overflow-y-auto bg-[var(--pf-canvas)] p-4 lg:p-6"
      >
        <div className="mx-auto max-w-[1480px] space-y-4">
          <div className="h-24 animate-pulse rounded-xl bg-[var(--pf-panel-subtle)]" />
          <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
            {Array.from({ length: 4 }, (_, index) => (
              <div
                className="h-28 animate-pulse rounded-xl bg-[var(--pf-panel-subtle)]"
                key={index}
              />
            ))}
          </div>
          <div className="h-80 animate-pulse rounded-xl bg-[var(--pf-panel-subtle)]" />
        </div>
      </div>
    );
  }

  if (overviewQuery.isError && !overview) {
    return (
      <div className="private-fund-research-workbench flex min-h-0 flex-1 items-center justify-center bg-[var(--pf-canvas)] p-6">
        <section className="max-w-lg rounded-xl border border-[var(--pf-line)] bg-[var(--pf-panel-raised)] p-8 text-center shadow-[var(--pf-shadow)]">
          <AlertTriangle className="mx-auto size-7 text-[var(--pf-danger-ink)]" />
          <h1 className="mt-3 text-base font-semibold text-[var(--pf-ink)]">
            {t("investmentPortfolio.loadFailed", "无法读取投后总览")}
          </h1>
          <p className="mt-2 text-xs leading-5 text-[var(--pf-ink-muted)]">
            {overviewQuery.error instanceof Error ? overviewQuery.error.message : ""}
          </p>
          <button
            className="pf-primary-button mx-auto mt-4"
            onClick={() => overviewQuery.refetch()}
            type="button"
          >
            <RefreshCw className="size-3.5" /> {t("common.retry")}
          </button>
        </section>
      </div>
    );
  }

  const summary = overview?.summary ?? {
    totalProjects: 0,
    trackedProjects: 0,
    attentionProjects: 0,
    unresolvedAlerts: 0,
    dataIssueProjects: 0,
    unconfiguredProjects: 0,
  };
  const currencyDetail =
    overview?.currencyBuckets
      .map((bucket) => `${bucket.currency} ${formatMoney(bucket.marketValue, bucket.currency)}`)
      .join(" · ") || t("investmentPortfolio.noPositionData", "暂无可汇总持仓");
  const currencyBuckets = overview?.currencyBuckets ?? [];
  const marketValue =
    currencyBuckets.length === 0
      ? "—"
      : currencyBuckets.length === 1
        ? formatMoney(currencyBuckets[0].marketValue, currencyBuckets[0].currency)
        : t("investmentPortfolio.summary.currencyCount", {
            defaultValue: `${currencyBuckets.length} 个币种`,
            count: currencyBuckets.length,
          });

  return (
    <div className="private-fund-research-workbench min-h-0 flex-1 overflow-y-auto bg-[var(--pf-canvas)] text-[var(--pf-ink)]">
      <div className="mx-auto max-w-[1480px] space-y-5 p-4 lg:p-6">
        <header className="flex flex-col gap-4 border-b border-[var(--pf-line)] pb-5 lg:flex-row lg:items-end lg:justify-between">
          <div>
            <div className="flex items-center gap-2 text-[10px] font-semibold tracking-[0.12em] text-[var(--pf-accent)]">
              <FolderKanban className="size-3.5" />
              {t("investmentPortfolio.eyebrow", "PORTFOLIO MONITORING")}
            </div>
            <h1 className="mt-2 text-xl font-semibold tracking-tight">
              {t("investmentPortfolio.title", "投后总览")}
            </h1>
            <p className="mt-1 max-w-3xl text-xs leading-5 text-[var(--pf-ink-secondary)]">
              {t(
                "investmentPortfolio.description",
                "集中查看所有项目的收益、预警、投后事件与数据新鲜度，并下钻到单项目处理。",
              )}
            </p>
          </div>
          <div className="flex flex-wrap items-center gap-3">
            <span className="text-[10px] text-[var(--pf-ink-muted)]">
              {t("investmentPortfolio.generatedAt", "总览更新")}:{" "}
              {formatDate(overview?.generatedAt)}
            </span>
            <button
              className="pf-secondary-button"
              disabled={overviewQuery.isFetching || seriesQuery.isFetching}
              onClick={() => void Promise.all([overviewQuery.refetch(), seriesQuery.refetch()])}
              type="button"
            >
              <RefreshCw
                className={cn(
                  "size-3.5",
                  (overviewQuery.isFetching || seriesQuery.isFetching) && "animate-spin",
                )}
              />
              {t("investmentPortfolio.refresh", "刷新总览")}
            </button>
          </div>
        </header>

        <section className="grid gap-3 sm:grid-cols-2 xl:grid-cols-5">
          <SummaryCard
            detail={t("investmentPortfolio.summary.trackedDetail", {
              defaultValue: `全部项目 ${summary.totalProjects} 个`,
              count: summary.totalProjects,
            })}
            icon={<FolderKanban className="size-4" />}
            label={t("investmentPortfolio.summary.tracked", "正在跟踪")}
            value={summary.trackedProjects}
          />
          <SummaryCard
            detail={t("investmentPortfolio.summary.attentionDetail", "按严重程度优先排序")}
            icon={<ShieldAlert className="size-4" />}
            label={t("investmentPortfolio.summary.attention", "需要关注")}
            tone={summary.attentionProjects ? "text-[var(--pf-danger-ink)]" : undefined}
            value={summary.attentionProjects}
          />
          <SummaryCard
            detail={t("investmentPortfolio.summary.alertsDetail", "行情与投后资料预警合计")}
            icon={<BellRing className="size-4" />}
            label={t("investmentPortfolio.summary.alerts", "未处理预警")}
            tone={summary.unresolvedAlerts ? "text-[var(--pf-review-ink)]" : undefined}
            value={summary.unresolvedAlerts}
          />
          <SummaryCard
            detail={t("investmentPortfolio.summary.dataIssuesDetail", {
              defaultValue: `另有 ${summary.unconfiguredProjects} 个项目尚未配置`,
              count: summary.unconfiguredProjects,
            })}
            icon={<CircleAlert className="size-4" />}
            label={t("investmentPortfolio.summary.dataIssues", "数据异常")}
            tone={summary.dataIssueProjects ? "text-[var(--pf-review-ink)]" : undefined}
            value={summary.dataIssueProjects}
          />
          <SummaryCard
            detail={currencyDetail}
            icon={<WalletCards className="size-4" />}
            label={t("investmentPortfolio.summary.marketValue", "组合市值")}
            value={marketValue}
          />
        </section>

        <section className="grid gap-4 xl:grid-cols-[minmax(0,1.65fr)_minmax(300px,0.75fr)]">
          <article className="overflow-hidden rounded-xl border border-[var(--pf-line)] bg-[var(--pf-panel-raised)] shadow-[var(--pf-shadow)]">
            <header className="flex flex-col gap-3 border-b border-[var(--pf-line)] px-4 py-3 sm:flex-row sm:items-start sm:justify-between">
              <div>
                <p className="pf-section-label">
                  {t("investmentPortfolio.chart.eyebrow", "RELATIVE PERFORMANCE")}
                </p>
                <h2 className="mt-1 text-sm font-semibold">
                  {t("investmentPortfolio.chart.title", "近 30 日项目收益对比")}
                </h2>
                <p className="mt-1 text-[10px] text-[var(--pf-ink-muted)]">
                  {t(
                    "investmentPortfolio.chart.description",
                    "优先使用持仓收益率；缺少持仓成本时，以区间首日收盘价归一化。最多比较 5 个项目。",
                  )}
                </p>
              </div>
              <span className="rounded-full bg-[var(--pf-panel-subtle)] px-2 py-1 text-[9px] font-semibold text-[var(--pf-ink-muted)]">
                {selectedIds.length} / 5
              </span>
            </header>
            <div className="flex flex-wrap gap-1.5 border-b border-[var(--pf-line)] px-4 py-2.5">
              {projects
                .filter((project) => project.latestSnapshot)
                .map((project) => (
                  <button
                    aria-pressed={selectedIds.includes(project.datasetId)}
                    className={cn(
                      "rounded-full border px-2.5 py-1 text-[10px] font-semibold transition-colors",
                      selectedIds.includes(project.datasetId)
                        ? "border-[var(--pf-accent)] bg-[var(--pf-accent-soft)] text-[var(--pf-accent-ink)]"
                        : "border-[var(--pf-line)] text-[var(--pf-ink-muted)] hover:text-[var(--pf-ink)]",
                    )}
                    key={project.datasetId}
                    onClick={() => toggleSeries(project.datasetId)}
                    type="button"
                  >
                    {project.projectName}
                  </button>
                ))}
            </div>
            <div
              aria-label={t("investmentPortfolio.chart.label", "项目收益对比图")}
              className="h-72 px-2 pb-3 pt-4"
              role="img"
            >
              {chart.data.length ? (
                <ResponsiveContainer height="100%" width="100%">
                  <LineChart data={chart.data} margin={{ top: 4, right: 18, bottom: 2, left: -10 }}>
                    <CartesianGrid stroke="var(--pf-line)" strokeDasharray="3 4" vertical={false} />
                    <XAxis
                      dataKey="tradeDate"
                      fontSize={10}
                      minTickGap={24}
                      stroke="var(--pf-ink-muted)"
                      tickFormatter={shortChartDate}
                      tickLine={false}
                    />
                    <YAxis
                      fontSize={10}
                      stroke="var(--pf-ink-muted)"
                      tickFormatter={(value) => `${value}%`}
                      tickLine={false}
                      width={50}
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
                        formatPercent(typeof value === "number" ? value : Number(value))
                      }
                      labelFormatter={(label) => String(label)}
                    />
                    <Legend iconType="line" wrapperStyle={{ fontSize: 10 }} />
                    {chart.lines.map((line) => (
                      <Line
                        connectNulls
                        dataKey={line.key}
                        dot={false}
                        isAnimationActive={false}
                        key={line.datasetId}
                        name={line.name}
                        stroke={line.color}
                        strokeWidth={2}
                        type="monotone"
                      />
                    ))}
                  </LineChart>
                </ResponsiveContainer>
              ) : (
                <div className="flex h-full flex-col items-center justify-center text-center">
                  <ChartNoAxesCombined className="size-6 text-[var(--pf-ink-muted)]" />
                  <p className="mt-2 text-xs font-semibold">
                    {t("investmentPortfolio.chart.empty", "暂无可比较走势")}
                  </p>
                  <p className="mt-1 max-w-md text-[10px] leading-4 text-[var(--pf-ink-muted)]">
                    {t(
                      "investmentPortfolio.chart.emptyDescription",
                      "启用项目每日追踪并同步行情后，这里会显示跨项目收益曲线。",
                    )}
                  </p>
                </div>
              )}
            </div>
          </article>

          <article className="overflow-hidden rounded-xl border border-[var(--pf-line)] bg-[var(--pf-panel-raised)] shadow-[var(--pf-shadow)]">
            <header className="border-b border-[var(--pf-line)] px-4 py-3">
              <p className="pf-section-label">
                {t("investmentPortfolio.attention.eyebrow", "ATTENTION QUEUE")}
              </p>
              <h2 className="mt-1 text-sm font-semibold">
                {t("investmentPortfolio.attention.title", "关注队列")}
              </h2>
            </header>
            {overview?.topAlerts.length ? (
              <div className="max-h-[346px] overflow-y-auto">
                {overview.topAlerts.map((alert) => {
                  const project = projects.find((item) => item.datasetId === alert.datasetId);
                  return (
                    <button
                      className="block w-full border-t border-[var(--pf-line)] px-4 py-3 text-left first:border-t-0 hover:bg-[var(--pf-panel-subtle)]"
                      key={`${alert.datasetId}-${alert.alertId}`}
                      onClick={() => project && openProject(project)}
                      type="button"
                    >
                      <div className="flex items-center justify-between gap-2">
                        <span
                          className={cn(
                            "rounded-full px-2 py-0.5 text-[9px] font-semibold",
                            statusStyle(
                              alert.severity === "critical" || alert.severity === "high"
                                ? "urgent"
                                : "attention",
                            ),
                          )}
                        >
                          {alert.severity || t("investmentPortfolio.attention.pending", "待处理")}
                        </span>
                        <span className="text-[9px] text-[var(--pf-ink-muted)]">
                          {alert.projectName}
                        </span>
                      </div>
                      <p className="mt-2 line-clamp-2 text-xs font-semibold leading-5">
                        {alert.title || t("investmentPortfolio.attention.untitled", "未命名预警")}
                      </p>
                      {alert.summary ? (
                        <p className="mt-1 line-clamp-2 text-[10px] leading-4 text-[var(--pf-ink-muted)]">
                          {alert.summary}
                        </p>
                      ) : null}
                    </button>
                  );
                })}
              </div>
            ) : (
              <div className="flex min-h-72 flex-col items-center justify-center px-6 text-center">
                <CircleCheckBig className="size-7 text-[var(--pf-success-ink)]" />
                <p className="mt-3 text-sm font-semibold">
                  {t("investmentPortfolio.attention.empty", "暂无待处理预警")}
                </p>
                <p className="mt-1 text-[10px] leading-4 text-[var(--pf-ink-muted)]">
                  {t(
                    "investmentPortfolio.attention.emptyDescription",
                    "新的行情阈值或投后资料预警会集中出现在这里。",
                  )}
                </p>
              </div>
            )}
          </article>
        </section>

        <section className="overflow-hidden rounded-xl border border-[var(--pf-line)] bg-[var(--pf-panel-raised)] shadow-[var(--pf-shadow)]">
          <header className="flex flex-col gap-3 border-b border-[var(--pf-line)] px-4 py-3 xl:flex-row xl:items-center xl:justify-between">
            <div>
              <p className="pf-section-label">
                {t("investmentPortfolio.table.eyebrow", "PROJECT LEDGER")}
              </p>
              <h2 className="mt-1 text-sm font-semibold">
                {t("investmentPortfolio.table.title", "全部项目")}
              </h2>
            </div>
            <div className="flex flex-wrap items-center gap-2">
              <div className="inline-flex rounded-lg border border-[var(--pf-line)] bg-[var(--pf-panel-subtle)] p-0.5">
                {(["all", "attention", "normal", "unconfigured"] as const).map((filter) => (
                  <button
                    aria-pressed={statusFilter === filter}
                    className={cn(
                      "rounded-md px-2.5 py-1.5 text-[10px] font-semibold",
                      statusFilter === filter
                        ? "bg-[var(--pf-panel-raised)] text-[var(--pf-ink)] shadow-sm"
                        : "text-[var(--pf-ink-muted)]",
                    )}
                    key={filter}
                    onClick={() => setStatusFilter(filter)}
                    type="button"
                  >
                    {t(`investmentPortfolio.filters.${filter}`, {
                      defaultValue:
                        filter === "all"
                          ? "全部"
                          : filter === "attention"
                            ? "需关注"
                            : filter === "normal"
                              ? "正常"
                              : "未配置",
                    })}
                  </button>
                ))}
              </div>
              <select
                aria-label={t("investmentPortfolio.filters.market", "按市场筛选")}
                className="pf-filter-input min-w-28"
                onChange={(event) => setMarketFilter(event.target.value)}
                value={marketFilter}
              >
                <option value="all">
                  {t("investmentPortfolio.filters.allMarkets", "全部市场")}
                </option>
                {markets.map((market) => (
                  <option key={market}>{market}</option>
                ))}
              </select>
              <label className="relative min-w-48">
                <Search className="pointer-events-none absolute left-2.5 top-1/2 size-3.5 -translate-y-1/2 text-[var(--pf-ink-muted)]" />
                <input
                  aria-label={t("investmentPortfolio.filters.search", "搜索项目")}
                  className="pf-filter-input w-full pl-8"
                  onChange={(event) => setSearch(event.target.value)}
                  placeholder={t(
                    "investmentPortfolio.filters.searchPlaceholder",
                    "项目、公司或代码",
                  )}
                  type="search"
                  value={search}
                />
              </label>
            </div>
          </header>

          {filteredProjects.length ? (
            <div className="overflow-x-auto">
              <table className="w-full min-w-[1180px] border-collapse text-left">
                <thead className="bg-[var(--pf-panel-subtle)] text-[9px] font-semibold tracking-[0.04em] text-[var(--pf-ink-muted)]">
                  <tr>
                    <th className="px-4 py-2.5">
                      {t("investmentPortfolio.table.project", "项目 / 标的")}
                    </th>
                    <th className="px-3 py-2.5">
                      {t("investmentPortfolio.table.status", "综合状态")}
                    </th>
                    <th className="px-3 py-2.5">
                      {t("investmentPortfolio.table.tradeDate", "最新交易日")}
                    </th>
                    <th className="px-3 py-2.5 text-right">
                      {t("investmentPortfolio.table.dailyChange", "当日涨跌")}
                    </th>
                    <th className="px-3 py-2.5 text-right">
                      {t("investmentPortfolio.table.positionReturn", "持仓收益")}
                    </th>
                    <th className="px-3 py-2.5 text-right">
                      {t("investmentPortfolio.table.targetGap", "目标价空间")}
                    </th>
                    <th className="px-3 py-2.5 text-right">
                      {t("investmentPortfolio.table.drawdown", "最大回撤")}
                    </th>
                    <th className="px-3 py-2.5 text-right">
                      {t("investmentPortfolio.table.pending", "待处理")}
                    </th>
                    <th className="px-3 py-2.5">
                      {t("investmentPortfolio.table.freshness", "数据状态")}
                    </th>
                    <th className="w-10 px-3 py-2.5">
                      <span className="sr-only">
                        {t("investmentPortfolio.table.open", "进入项目")}
                      </span>
                    </th>
                  </tr>
                </thead>
                <tbody>
                  {filteredProjects.map((project) => {
                    const latest = project.latestSnapshot;
                    const syncIssue =
                      SYNC_ISSUE_STATUSES.has(project.lastSyncStatus) ||
                      Boolean(project.errorMessage);
                    return (
                      <tr
                        className="cursor-pointer border-t border-[var(--pf-line)] transition-colors hover:bg-[var(--pf-panel-subtle)]"
                        key={project.datasetId}
                        onClick={() => openProject(project)}
                      >
                        <td className="px-4 py-3">
                          <p className="max-w-52 truncate text-xs font-semibold">
                            {project.projectName}
                          </p>
                          <p className="mt-0.5 max-w-52 truncate text-[9px] text-[var(--pf-ink-muted)]">
                            {[project.companyName, project.companyTicker, project.market]
                              .filter(Boolean)
                              .join(" · ") || "—"}
                          </p>
                        </td>
                        <td className="px-3 py-3">
                          <span
                            className={cn(
                              "inline-flex rounded-full px-2 py-0.5 text-[9px] font-semibold",
                              statusStyle(project.attentionStatus),
                            )}
                          >
                            {t(`investmentPortfolio.status.${project.attentionStatus}`, {
                              defaultValue:
                                project.attentionStatus === "urgent"
                                  ? "紧急"
                                  : project.attentionStatus === "attention"
                                    ? "关注"
                                    : project.attentionStatus === "normal"
                                      ? "正常"
                                      : project.attentionStatus === "stopped"
                                        ? "已停止"
                                        : "未配置",
                            })}
                          </span>
                        </td>
                        <td className="px-3 py-3 font-mono text-[10px] tabular-nums">
                          {formatTradeDate(latest?.tradeDate)}
                        </td>
                        <td
                          className={cn(
                            "px-3 py-3 text-right font-mono text-[10px] tabular-nums",
                            valueTone(latest?.changePct),
                          )}
                        >
                          {formatPercent(latest?.changePct)}
                        </td>
                        <td className="px-3 py-3 text-right">
                          <p
                            className={cn(
                              "font-mono text-[10px] font-semibold tabular-nums",
                              valueTone(latest?.positionReturnPct),
                            )}
                          >
                            {formatPercent(latest?.positionReturnPct)}
                          </p>
                          <p className="mt-0.5 font-mono text-[9px] tabular-nums text-[var(--pf-ink-muted)]">
                            {formatMoney(latest?.unrealizedPnl, project.currency)}
                          </p>
                        </td>
                        <td
                          className={cn(
                            "px-3 py-3 text-right font-mono text-[10px] tabular-nums",
                            valueTone(latest?.targetGapPct),
                          )}
                        >
                          {formatPercent(latest?.targetGapPct)}
                        </td>
                        <td
                          className={cn(
                            "px-3 py-3 text-right font-mono text-[10px] tabular-nums",
                            valueTone(latest?.maxDrawdownPct),
                          )}
                        >
                          {formatPercent(latest?.maxDrawdownPct)}
                        </td>
                        <td className="px-3 py-3 text-right font-mono text-[10px] font-semibold tabular-nums">
                          {project.unresolvedAlertCount + project.pendingEventCount}
                        </td>
                        <td className="px-3 py-3">
                          <div
                            className={cn(
                              "flex items-center gap-1.5 text-[9px]",
                              syncIssue
                                ? "text-[var(--pf-review-ink)]"
                                : "text-[var(--pf-ink-muted)]",
                            )}
                          >
                            {syncIssue ? (
                              <CircleAlert className="size-3" />
                            ) : (
                              <Clock3 className="size-3" />
                            )}
                            <span>
                              {project.errorMessage
                                ? t("investmentPortfolio.table.readError", "读取异常")
                                : project.lastSyncAttemptAt
                                  ? formatDate(project.lastSyncAttemptAt)
                                  : t("investmentPortfolio.table.notSynced", "尚未同步")}
                            </span>
                          </div>
                        </td>
                        <td className="px-3 py-3 text-right">
                          <ChevronRight className="size-4 text-[var(--pf-ink-muted)]" />
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          ) : (
            <div className="p-10 text-center">
              <Search className="mx-auto size-6 text-[var(--pf-ink-muted)]" />
              <p className="mt-3 text-sm font-semibold">
                {t("investmentPortfolio.table.empty", "没有符合条件的项目")}
              </p>
              <p className="mt-1 text-[10px] text-[var(--pf-ink-muted)]">
                {t(
                  "investmentPortfolio.table.emptyDescription",
                  "调整筛选条件，或先创建并配置一个投后跟踪项目。",
                )}
              </p>
            </div>
          )}
        </section>
      </div>
    </div>
  );
}
