import { authenticatedFetch } from "./identity";

export type InvestmentCandidateStatus = "pending_confirmation" | "verified" | "rejected";

export interface PrivateFundInvestmentTarget {
  datasetId: string;
  securityName: string;
  securityCode: string;
  market: string;
  exchange: string;
  currency: string;
  status: string;
  metadata: Record<string, unknown>;
  currentBaselineVersionId?: string | null;
  createdAt?: string | null;
  updatedAt?: string | null;
}

export interface PrivateFundInvestmentEvidence {
  documentId: string;
  documentName: string;
  pageNumber?: number | null;
  pageEnd?: number | null;
  sheetName?: string | null;
  cellRange?: string | null;
  sourceText: string;
  evidenceId?: string | null;
}

export interface PrivateFundInvestmentCandidate {
  candidateId: string;
  baselineFieldId?: string | null;
  datasetId: string;
  category: string;
  fieldKey: string;
  fieldName: string;
  valueType: string;
  valueNumeric?: number | null;
  valueText?: string | null;
  unit?: string | null;
  currency?: string | null;
  reportPeriod?: string | null;
  scope?: string | null;
  status: InvestmentCandidateStatus;
  confidence: number;
  evidence: PrivateFundInvestmentEvidence[];
  metadata: Record<string, unknown>;
  createdAt?: string | null;
  updatedAt?: string | null;
}

export interface PrivateFundInvestmentBaseline {
  baselineVersionId: string;
  datasetId: string;
  versionNo: number;
  status: string;
  changeReason?: string | null;
  confirmedAt?: string | null;
  fields: PrivateFundInvestmentCandidate[];
}

export interface PrivateFundInvestmentExtraction {
  candidates: PrivateFundInvestmentCandidate[];
  summary: Record<string, unknown> | string | null;
}

export type PrivateFundInvestmentPostComparisonMode =
  | "relative_drop"
  | "relative_rise"
  | "relative_abs"
  | "absolute_below"
  | "absolute_above";

export type PrivateFundInvestmentPostSeverity = "low" | "medium" | "high" | "critical";

export type PrivateFundInvestmentPostDecision = "logic_holds" | "adjust_baseline" | "end_tracking";

export type PrivateFundInvestmentPostAlertStatus =
  | "new"
  | "acknowledged"
  | "dismissed"
  | "resolved";

export interface PrivateFundInvestmentPostObservation {
  observationId: string;
  category: string;
  fieldKey: string;
  name: string;
  valueType: string;
  valueNumeric?: number | null;
  valueText?: string | null;
  unit?: string | null;
  currency?: string | null;
  period?: string | null;
  scope?: string | null;
  evidence: PrivateFundInvestmentEvidence[];
  baselineFieldId?: string | null;
  baselineValueNumeric?: number | null;
  absoluteDeviation?: number | null;
  relativeDeviation?: number | null;
  comparisonStatus: string;
}

export interface PrivateFundInvestmentPostAlert {
  alertId: string;
  eventId?: string | null;
  observationId?: string | null;
  baselineFieldId?: string | null;
  priority: string;
  status: string;
  title: string;
  summary: string;
  createdAt?: string | null;
  updatedAt?: string | null;
}

export interface PrivateFundInvestmentPostJudgment {
  judgmentId: string;
  eventId: string;
  decision: string;
  note: string;
  replacementObservationIds: string[];
  createdAt?: string | null;
}

export interface PrivateFundInvestmentPostEvent {
  eventId: string;
  datasetId: string;
  baselineVersionId?: string | null;
  eventType: string;
  title: string;
  reportPeriod?: string | null;
  sourceDocumentIds: string[];
  status: string;
  summary: Record<string, unknown> | string | null;
  createdAt?: string | null;
  updatedAt?: string | null;
  observations: PrivateFundInvestmentPostObservation[];
  alerts: PrivateFundInvestmentPostAlert[];
  judgment?: PrivateFundInvestmentPostJudgment | null;
}

export interface PrivateFundInvestmentPostRule {
  ruleId: string;
  datasetId: string;
  baselineFieldId: string;
  comparisonMode: string;
  thresholdNumeric: number;
  severity: string;
  active: boolean;
  createdAt?: string | null;
  updatedAt?: string | null;
}

export interface PrivateFundInvestmentPostExtraction {
  event: PrivateFundInvestmentPostEvent | null;
  summary: Record<string, unknown> | string | null;
}

export interface PrivateFundInvestmentMetricLink {
  linkId: string;
  baselineVersionId: string;
  parentBaselineFieldId: string;
  category: string;
  group: "valuation" | "operating" | "risk" | "thesis" | "other";
  metricKey: string;
  trackingKey: string;
  name: string;
  baselineValue: number;
  latestValue: number | null;
  absoluteDeviation: number | null;
  relativeDeviation: number | null;
  unit: string;
  currency: string;
  role: string;
  comparison: string;
  cadence: "daily" | "report" | "valuation_model" | "event" | "milestone" | string;
  sourceType: string;
  latestPeriod: string;
  latestSource: string;
  status: string;
  ruleActive: boolean;
  topLevel: boolean;
}

export interface PrivateFundInvestmentMetricLinks {
  datasetId: string;
  baselineVersionId: string;
  baselineVersionNo: number;
  links: PrivateFundInvestmentMetricLink[];
  summary: {
    metricCount: number;
    linkedCount: number;
    awaitingCount: number;
    alertCount: number;
  };
}

export interface ExtractInvestmentPostEventInput {
  documentIds?: string[];
  eventType?: string;
  title?: string;
}

export interface UpdateInvestmentPostRuleInput {
  comparisonMode: PrivateFundInvestmentPostComparisonMode;
  thresholdNumeric: number;
  severity: PrivateFundInvestmentPostSeverity;
  active: boolean;
}

export interface CreateInvestmentPostJudgmentInput {
  decision: PrivateFundInvestmentPostDecision;
  note: string;
  replacementObservationIds: string[];
}

export interface PrivateFundInvestmentPostJudgmentResult {
  event: PrivateFundInvestmentPostEvent;
  baseline?: PrivateFundInvestmentBaseline | null;
}

export type PrivateFundInvestmentDailyRiskStatus =
  | "normal"
  | "warning"
  | "critical"
  | "no_data"
  | string;

export interface PrivateFundInvestmentDailySettings {
  datasetId: string;
  enabled: boolean;
  appliesToFutureSnapshots: boolean;
  buyCost: number | null;
  positionQuantity: number | null;
  investedAmount: number | null;
  targetPrice: number | null;
  dailyChangeThresholdPct: number | null;
  costDrawdownThresholdPct: number | null;
  maxDrawdownThresholdPct: number | null;
  lastSyncAttemptAt: string | null;
  lastSyncStatus: string;
  createdAt?: string | null;
  updatedAt?: string | null;
}

export interface PrivateFundInvestmentDailyAlert {
  alertType: string;
  severity: string;
  title: string;
  message: string;
  actualValue?: number | null;
  threshold?: number | null;
}

export interface PrivateFundInvestmentDailySnapshot {
  snapshotId: string;
  datasetId: string;
  tradeDate: string;
  close: number | null;
  previousClose: number | null;
  changePct: number | null;
  buyCost: number | null;
  positionQuantity: number | null;
  investedAmount: number | null;
  targetPrice: number | null;
  dailyChangeThresholdPct: number | null;
  costDrawdownThresholdPct: number | null;
  maxDrawdownThresholdPct: number | null;
  marketValue: number | null;
  unrealizedPnl: number | null;
  positionReturnPct: number | null;
  targetGapPct: number | null;
  costDrawdownPct: number | null;
  maxDrawdownPct: number | null;
  status: PrivateFundInvestmentDailyRiskStatus;
  alerts: PrivateFundInvestmentDailyAlert[];
  currency?: string | null;
  source?: string | null;
  syncedAt?: string | null;
  createdAt?: string | null;
}

export interface PrivateFundInvestmentDailySnapshotList {
  snapshots: PrivateFundInvestmentDailySnapshot[];
  summary: Record<string, unknown> | string | null;
}

export interface PrivateFundInvestmentDailySnapshotFilters {
  dateFrom?: string;
  dateTo?: string;
  limit?: number;
}

export interface PrivateFundInvestmentDailySyncResult {
  snapshot: PrivateFundInvestmentDailySnapshot | null;
  summary: Record<string, unknown> | string | null;
  status?: string | null;
}

export type PrivateFundInvestmentPortfolioAttentionStatus =
  | "urgent"
  | "attention"
  | "normal"
  | "unconfigured"
  | "stopped";

export interface PrivateFundInvestmentPortfolioAlert {
  alertId: string;
  datasetId: string;
  projectName: string;
  sourceType: "daily" | "post_event" | string;
  severity: string;
  title: string;
  summary: string;
  createdAt?: string | null;
}

export interface PrivateFundInvestmentPortfolioProject {
  datasetId: string;
  projectName: string;
  projectStatus: string;
  companyName: string;
  companyTicker: string;
  market: string;
  exchange: string;
  currency: string;
  trackingConfigured: boolean;
  trackingStatus: string;
  baselineVersionNo: number | null;
  dailyEnabled: boolean;
  lastSyncAttemptAt?: string | null;
  lastSyncStatus: string;
  latestSnapshot: PrivateFundInvestmentDailySnapshot | null;
  pendingEventCount: number;
  latestEventAt?: string | null;
  newPostAlertCount: number;
  dailyAlertCount: number;
  unresolvedAlertCount: number;
  highestSeverity: string;
  attentionStatus: PrivateFundInvestmentPortfolioAttentionStatus;
  attentionReasons: string[];
  topAlerts: PrivateFundInvestmentPortfolioAlert[];
  sourceUpdatedAt?: string | null;
  projectedAt?: string | null;
  errorMessage: string;
}

export interface PrivateFundInvestmentPortfolioOverview {
  summary: {
    totalProjects: number;
    trackedProjects: number;
    attentionProjects: number;
    unresolvedAlerts: number;
    dataIssueProjects: number;
    unconfiguredProjects: number;
  };
  currencyBuckets: Array<{
    currency: string;
    projectCount: number;
    marketValue: number;
    investedAmount: number;
    unrealizedPnl: number;
  }>;
  projects: PrivateFundInvestmentPortfolioProject[];
  topAlerts: PrivateFundInvestmentPortfolioAlert[];
  generatedAt?: string | null;
}

export interface PrivateFundInvestmentPortfolioSeriesPoint {
  tradeDate: string;
  close: number | null;
  positionReturnPct: number | null;
  status: string;
}

export interface PrivateFundInvestmentPortfolioSeries {
  datasetId: string;
  projectName: string;
  currency: string;
  points: PrivateFundInvestmentPortfolioSeriesPoint[];
}

export interface UpdateInvestmentDailySettingsInput {
  enabled: boolean;
  buyCost: number | null;
  positionQuantity: number | null;
  investedAmount: number | null;
  targetPrice: number | null;
  dailyChangeThresholdPct: number | null;
  costDrawdownThresholdPct: number | null;
  maxDrawdownThresholdPct: number | null;
}

export interface UpdateInvestmentTargetInput {
  securityName: string;
  securityCode: string;
  market: string;
  exchange: string;
  currency: string;
  metadata?: Record<string, unknown>;
  status?: string;
}

export interface UpdateInvestmentCandidateInput {
  fieldName?: string;
  valueNumeric?: number | null;
  valueText?: string | null;
  unit?: string | null;
  currency?: string | null;
  reportPeriod?: string | null;
  scope?: string | null;
  status?: InvestmentCandidateStatus;
  reviewNote?: string | null;
}

export interface ReviseInvestmentBaselineFieldUpdate {
  baselineFieldId: string;
  valueNumeric?: number | null;
  valueText?: string | null;
}

export interface ReviseInvestmentBaselineInput {
  baseBaselineVersionId: string;
  changeReason: string;
  fieldUpdates: ReviseInvestmentBaselineFieldUpdate[];
}

export class PrivateFundInvestmentApiError extends Error {
  readonly status: number;
  readonly code?: string;

  constructor(message: string, status: number, code?: string) {
    super(message);
    this.name = "PrivateFundInvestmentApiError";
    this.status = status;
    this.code = code;
  }
}

interface InvestmentTargetWire {
  dataset_id?: string;
  security_name?: string;
  security_code?: string;
  company_name?: string;
  company_ticker?: string;
  market?: string;
  exchange?: string;
  currency?: string;
  metadata?: Record<string, unknown> | null;
  status?: string;
  tracking_status?: string;
  current_baseline_version_id?: string | null;
  created_at?: string | null;
  updated_at?: string | null;
}

interface InvestmentEvidenceWire {
  document_id?: string;
  document_name?: string | null;
  page_number?: number | null;
  page?: number | null;
  page_end?: number | null;
  sheet_name?: string | null;
  sheet?: string | null;
  cell_range?: string | null;
  cell?: string | null;
  source_text?: string | null;
  evidence_id?: string | null;
}

interface InvestmentCandidateWire {
  candidate_id?: string;
  baseline_field_id?: string | null;
  dataset_id?: string;
  category?: string;
  field_key?: string;
  field_name?: string;
  value_type?: string;
  value_numeric?: number | null;
  value_text?: string | null;
  unit?: string | null;
  currency?: string | null;
  report_period?: string | null;
  scope?: string | null;
  status?: string;
  confidence?: number;
  evidence?: InvestmentEvidenceWire[];
  metadata?: Record<string, unknown> | null;
  created_at?: string | null;
  updated_at?: string | null;
}

interface InvestmentBaselineWire {
  baseline_version_id?: string;
  dataset_id?: string;
  version_no?: number;
  status?: string;
  change_reason?: string | null;
  confirmation_note?: string | null;
  confirmed_at?: string | null;
  fields?: InvestmentCandidateWire[];
}

interface InvestmentPostObservationWire {
  observation_id?: string;
  category?: string;
  field_key?: string;
  field_name?: string;
  name?: string;
  value_type?: string;
  value_numeric?: number | null;
  value_text?: string | null;
  unit?: string | null;
  currency?: string | null;
  report_period?: string | null;
  period?: string | null;
  scope?: string | null;
  evidence?: InvestmentEvidenceWire[];
  baseline_field_id?: string | null;
  baseline_value_numeric?: number | null;
  baseline_value?: number | null;
  absolute_deviation?: number | null;
  relative_deviation?: number | null;
  comparison_status?: string;
}

interface InvestmentPostAlertWire {
  alert_id?: string;
  event_id?: string | null;
  observation_id?: string | null;
  baseline_field_id?: string | null;
  priority?: string;
  severity?: string;
  status?: string;
  title?: string | null;
  summary?: string | null;
  message?: string | null;
  created_at?: string | null;
  updated_at?: string | null;
}

interface InvestmentPostJudgmentWire {
  judgment_id?: string;
  event_id?: string;
  decision?: string;
  note?: string | null;
  replacement_observation_ids?: string[];
  created_at?: string | null;
}

interface InvestmentPostEventWire {
  event_id?: string;
  dataset_id?: string;
  baseline_version_id?: string | null;
  event_type?: string;
  title?: string;
  report_period?: string | null;
  source_document_ids?: string[];
  status?: string;
  summary?: Record<string, unknown> | string | null;
  created_at?: string | null;
  updated_at?: string | null;
  observations?: InvestmentPostObservationWire[];
  alerts?: InvestmentPostAlertWire[];
  judgment?: InvestmentPostJudgmentWire | null;
  latest_judgment?: InvestmentPostJudgmentWire | null;
}

interface InvestmentPostRuleWire {
  rule_id?: string;
  dataset_id?: string;
  baseline_field_id?: string;
  comparison_mode?: string;
  threshold_numeric?: number;
  severity?: string;
  active?: boolean;
  created_at?: string | null;
  updated_at?: string | null;
}

interface InvestmentMetricLinkWire {
  link_id?: string;
  baseline_version_id?: string;
  parent_baseline_field_id?: string;
  category?: string;
  group?: string;
  metric_key?: string;
  tracking_key?: string;
  name?: string;
  baseline_value?: number;
  latest_value?: number | null;
  absolute_deviation?: number | null;
  relative_deviation?: number | null;
  unit?: string;
  currency?: string;
  role?: string;
  comparison?: string;
  cadence?: string;
  source_type?: string;
  latest_period?: string;
  latest_source?: string;
  status?: string;
  rule_active?: boolean;
  top_level?: boolean;
}

interface InvestmentDailySettingsWire {
  dataset_id?: string;
  enabled?: boolean;
  applies_to_future_snapshots?: boolean;
  buy_cost?: number | null;
  position_quantity?: number | null;
  invested_amount?: number | null;
  target_price?: number | null;
  daily_change_threshold_pct?: number | null;
  daily_change_alert_pct?: number | null;
  cost_drawdown_threshold_pct?: number | null;
  cost_drawdown_alert_pct?: number | null;
  max_drawdown_threshold_pct?: number | null;
  max_drawdown_alert_pct?: number | null;
  last_sync_attempt_at?: string | null;
  last_sync_status?: string | null;
  created_at?: string | null;
  updated_at?: string | null;
}

interface InvestmentDailyAlertWire {
  alert_type?: string;
  type?: string;
  rule_key?: string;
  severity?: string;
  title?: string;
  message?: string;
  summary?: string;
  actual_value?: number | null;
  actual_pct?: number | null;
  threshold?: number | null;
  threshold_pct?: number | null;
}

interface InvestmentDailySnapshotWire {
  snapshot_id?: string;
  dataset_id?: string;
  trade_date?: string;
  close?: number | null;
  close_price?: number | null;
  prev_close?: number | null;
  previous_close?: number | null;
  change_pct?: number | null;
  daily_change_pct?: number | null;
  buy_cost?: number | null;
  position_quantity?: number | null;
  invested_amount?: number | null;
  target_price?: number | null;
  daily_change_threshold_pct?: number | null;
  cost_drawdown_threshold_pct?: number | null;
  max_drawdown_threshold_pct?: number | null;
  market_value?: number | null;
  position_market_value?: number | null;
  unrealized_pnl?: number | null;
  position_pnl?: number | null;
  position_return_pct?: number | null;
  target_gap_pct?: number | null;
  target_price_distance_pct?: number | null;
  cost_drawdown_pct?: number | null;
  max_drawdown_pct?: number | null;
  peak_drawdown_pct?: number | null;
  status?: string;
  risk_status?: string;
  alerts?: Array<InvestmentDailyAlertWire | string>;
  triggered_rules?: Array<InvestmentDailyAlertWire | string>;
  currency?: string | null;
  source?: string | null;
  data_source?: string | null;
  synced_at?: string | null;
  created_at?: string | null;
}

interface InvestmentPortfolioAlertWire {
  alert_id?: string;
  dataset_id?: string;
  project_name?: string;
  source_type?: string;
  severity?: string;
  title?: string;
  summary?: string;
  created_at?: string | null;
}

interface InvestmentPortfolioProjectWire {
  dataset_id?: string;
  project_name?: string;
  project_status?: string;
  company_name?: string;
  company_ticker?: string;
  market?: string;
  exchange?: string;
  currency?: string;
  tracking_configured?: boolean;
  tracking_status?: string;
  baseline_version_no?: number | null;
  daily_enabled?: boolean;
  last_sync_attempt_at?: string | null;
  last_sync_status?: string;
  latest_snapshot?: InvestmentDailySnapshotWire | null;
  pending_event_count?: number;
  latest_event_at?: string | null;
  new_post_alert_count?: number;
  daily_alert_count?: number;
  unresolved_alert_count?: number;
  highest_severity?: string;
  attention_status?: string;
  attention_reasons?: string[];
  top_alerts?: InvestmentPortfolioAlertWire[];
  source_updated_at?: string | null;
  projected_at?: string | null;
  error_message?: string;
}

interface InvestmentPortfolioSeriesWire {
  dataset_id?: string;
  project_name?: string;
  currency?: string;
  points?: Array<{
    trade_date?: string;
    close?: number | null;
    position_return_pct?: number | null;
    status?: string;
  }>;
}

type JsonRecord = Record<string, unknown>;

function isRecord(value: unknown): value is JsonRecord {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

async function jsonOrThrow<T>(response: Response): Promise<T> {
  if (response.ok) return (await response.json()) as T;
  let message = `${response.status} ${response.statusText}`.trim();
  let code: string | undefined;
  try {
    const payload = (await response.json()) as unknown;
    if (isRecord(payload)) {
      if (typeof payload.code === "string") code = payload.code;
      if (typeof payload.detail === "string") {
        message = payload.detail;
      } else if (isRecord(payload.detail)) {
        if (typeof payload.detail.code === "string") code = payload.detail.code;
        if (typeof payload.detail.message === "string") message = payload.detail.message;
        else if (typeof payload.detail.detail === "string") message = payload.detail.detail;
      }
    }
  } catch {
    // Keep the HTTP status fallback.
  }
  throw new PrivateFundInvestmentApiError(message, response.status, code);
}

function investmentBase(datasetId: string): string {
  return `/v1/private-fund/projects/${encodeURIComponent(datasetId)}/investment-tracking`;
}

function unwrap<T>(payload: unknown, key: string): T | null {
  if (isRecord(payload) && key in payload) return (payload[key] ?? null) as T | null;
  return (payload ?? null) as T | null;
}

function unwrapList<T>(payload: unknown, key: string): T[] {
  const value = unwrap<unknown>(payload, key);
  return Array.isArray(value) ? (value as T[]) : [];
}

function targetFromWire(wire: InvestmentTargetWire): PrivateFundInvestmentTarget {
  return {
    datasetId: wire.dataset_id ?? "",
    securityName: wire.security_name ?? wire.company_name ?? "",
    securityCode: wire.security_code ?? wire.company_ticker ?? "",
    market: wire.market ?? "",
    exchange: wire.exchange ?? "",
    currency: wire.currency ?? "CNY",
    status: wire.status ?? wire.tracking_status ?? "draft",
    metadata: isRecord(wire.metadata) ? wire.metadata : {},
    currentBaselineVersionId: wire.current_baseline_version_id ?? null,
    createdAt: wire.created_at ?? null,
    updatedAt: wire.updated_at ?? null,
  };
}

function evidenceFromWire(wire: InvestmentEvidenceWire): PrivateFundInvestmentEvidence {
  return {
    documentId: wire.document_id ?? "",
    documentName: wire.document_name ?? "",
    pageNumber: wire.page_number ?? wire.page ?? null,
    pageEnd: wire.page_end ?? null,
    sheetName: wire.sheet_name ?? wire.sheet ?? null,
    cellRange: wire.cell_range ?? wire.cell ?? null,
    sourceText: wire.source_text ?? "",
    evidenceId: wire.evidence_id ?? null,
  };
}

function candidateStatusFromWire(value: string | undefined): InvestmentCandidateStatus {
  if (value === "verified" || value === "rejected") return value;
  return "pending_confirmation";
}

function candidateFromWire(wire: InvestmentCandidateWire): PrivateFundInvestmentCandidate {
  return {
    candidateId: wire.candidate_id ?? "",
    baselineFieldId: wire.baseline_field_id ?? null,
    datasetId: wire.dataset_id ?? "",
    category: wire.category ?? "other",
    fieldKey: wire.field_key ?? "",
    fieldName: wire.field_name ?? "",
    valueType: wire.value_type ?? "text",
    valueNumeric:
      typeof wire.value_numeric === "number" && Number.isFinite(wire.value_numeric)
        ? wire.value_numeric
        : null,
    valueText: wire.value_text ?? null,
    unit: wire.unit ?? null,
    currency: wire.currency ?? null,
    reportPeriod: wire.report_period ?? null,
    scope: wire.scope ?? null,
    status: candidateStatusFromWire(wire.status),
    confidence:
      typeof wire.confidence === "number" && Number.isFinite(wire.confidence) ? wire.confidence : 0,
    evidence: (wire.evidence ?? []).map(evidenceFromWire),
    metadata: isRecord(wire.metadata) ? wire.metadata : {},
    createdAt: wire.created_at ?? null,
    updatedAt: wire.updated_at ?? null,
  };
}

function baselineFromWire(wire: InvestmentBaselineWire): PrivateFundInvestmentBaseline {
  return {
    baselineVersionId: wire.baseline_version_id ?? "",
    datasetId: wire.dataset_id ?? "",
    versionNo: wire.version_no ?? 0,
    status: wire.status ?? "confirmed",
    changeReason: wire.change_reason ?? wire.confirmation_note ?? null,
    confirmedAt: wire.confirmed_at ?? null,
    fields: (wire.fields ?? []).map(candidateFromWire),
  };
}

function finiteNumber(value: unknown): number | null {
  return typeof value === "number" && Number.isFinite(value) ? value : null;
}

function normalizedSummary(value: unknown): Record<string, unknown> | string | null {
  return isRecord(value) || typeof value === "string" ? value : null;
}

function postObservationFromWire(
  wire: InvestmentPostObservationWire,
): PrivateFundInvestmentPostObservation {
  return {
    observationId: wire.observation_id ?? "",
    category: wire.category ?? "other",
    fieldKey: wire.field_key ?? "",
    name: wire.name ?? wire.field_name ?? "",
    valueType: wire.value_type ?? "text",
    valueNumeric: finiteNumber(wire.value_numeric),
    valueText: wire.value_text ?? null,
    unit: wire.unit ?? null,
    currency: wire.currency ?? null,
    period: wire.period ?? wire.report_period ?? null,
    scope: wire.scope ?? null,
    evidence: (wire.evidence ?? []).map(evidenceFromWire),
    baselineFieldId: wire.baseline_field_id ?? null,
    baselineValueNumeric: finiteNumber(wire.baseline_value ?? wire.baseline_value_numeric),
    absoluteDeviation: finiteNumber(wire.absolute_deviation),
    relativeDeviation: finiteNumber(wire.relative_deviation),
    comparisonStatus: wire.comparison_status ?? "unmatched",
  };
}

function postAlertFromWire(wire: InvestmentPostAlertWire): PrivateFundInvestmentPostAlert {
  return {
    alertId: wire.alert_id ?? "",
    eventId: wire.event_id ?? null,
    observationId: wire.observation_id ?? null,
    baselineFieldId: wire.baseline_field_id ?? null,
    priority: wire.priority ?? wire.severity ?? "medium",
    status: wire.status ?? "new",
    title: wire.title ?? "",
    summary: wire.summary ?? wire.message ?? "",
    createdAt: wire.created_at ?? null,
    updatedAt: wire.updated_at ?? null,
  };
}

function postJudgmentFromWire(wire: InvestmentPostJudgmentWire): PrivateFundInvestmentPostJudgment {
  return {
    judgmentId: wire.judgment_id ?? "",
    eventId: wire.event_id ?? "",
    decision: wire.decision ?? "",
    note: wire.note ?? "",
    replacementObservationIds: Array.isArray(wire.replacement_observation_ids)
      ? wire.replacement_observation_ids
      : [],
    createdAt: wire.created_at ?? null,
  };
}

function postEventFromWire(wire: InvestmentPostEventWire): PrivateFundInvestmentPostEvent {
  return {
    eventId: wire.event_id ?? "",
    datasetId: wire.dataset_id ?? "",
    baselineVersionId: wire.baseline_version_id ?? null,
    eventType: wire.event_type ?? "other",
    title: wire.title ?? "",
    reportPeriod: wire.report_period ?? null,
    sourceDocumentIds: Array.isArray(wire.source_document_ids) ? wire.source_document_ids : [],
    status: wire.status ?? "processed",
    summary: normalizedSummary(wire.summary),
    createdAt: wire.created_at ?? null,
    updatedAt: wire.updated_at ?? null,
    observations: (wire.observations ?? []).map(postObservationFromWire),
    alerts: (wire.alerts ?? []).map(postAlertFromWire),
    judgment: wire.judgment
      ? postJudgmentFromWire(wire.judgment)
      : wire.latest_judgment
        ? postJudgmentFromWire(wire.latest_judgment)
        : null,
  };
}

function postRuleFromWire(wire: InvestmentPostRuleWire): PrivateFundInvestmentPostRule {
  const comparisonMode = wire.comparison_mode ?? "relative_drop";
  const threshold = finiteNumber(wire.threshold_numeric) ?? 0;
  return {
    ruleId: wire.rule_id ?? "",
    datasetId: wire.dataset_id ?? "",
    baselineFieldId: wire.baseline_field_id ?? "",
    comparisonMode,
    thresholdNumeric: comparisonMode.startsWith("relative_") ? threshold * 100 : threshold,
    severity: wire.severity ?? "medium",
    active: wire.active ?? true,
    createdAt: wire.created_at ?? null,
    updatedAt: wire.updated_at ?? null,
  };
}

function metricLinkFromWire(wire: InvestmentMetricLinkWire): PrivateFundInvestmentMetricLink {
  const group = wire.group;
  return {
    linkId: wire.link_id ?? "",
    baselineVersionId: wire.baseline_version_id ?? "",
    parentBaselineFieldId: wire.parent_baseline_field_id ?? "",
    category: wire.category ?? "other",
    group:
      group === "valuation" || group === "operating" || group === "risk" || group === "thesis"
        ? group
        : "other",
    metricKey: wire.metric_key ?? "",
    trackingKey: wire.tracking_key ?? "",
    name: wire.name ?? "",
    baselineValue: finiteNumber(wire.baseline_value) ?? 0,
    latestValue: finiteNumber(wire.latest_value),
    absoluteDeviation: finiteNumber(wire.absolute_deviation),
    relativeDeviation: finiteNumber(wire.relative_deviation),
    unit: wire.unit ?? "",
    currency: wire.currency ?? "",
    role: wire.role ?? "supporting",
    comparison: wire.comparison ?? "",
    cadence: wire.cadence ?? "event",
    sourceType: wire.source_type ?? "",
    latestPeriod: wire.latest_period ?? "",
    latestSource: wire.latest_source ?? "",
    status: wire.status ?? "awaiting_update",
    ruleActive: wire.rule_active ?? false,
    topLevel: wire.top_level ?? false,
  };
}

function dailySettingsFromWire(
  wire: InvestmentDailySettingsWire,
): PrivateFundInvestmentDailySettings {
  return {
    datasetId: wire.dataset_id ?? "",
    enabled: wire.enabled ?? false,
    appliesToFutureSnapshots: wire.applies_to_future_snapshots ?? true,
    buyCost: finiteNumber(wire.buy_cost),
    positionQuantity: finiteNumber(wire.position_quantity),
    investedAmount: finiteNumber(wire.invested_amount),
    targetPrice: finiteNumber(wire.target_price),
    dailyChangeThresholdPct: finiteNumber(
      wire.daily_change_threshold_pct ?? wire.daily_change_alert_pct,
    ),
    costDrawdownThresholdPct: finiteNumber(
      wire.cost_drawdown_threshold_pct ?? wire.cost_drawdown_alert_pct,
    ),
    maxDrawdownThresholdPct: finiteNumber(
      wire.max_drawdown_threshold_pct ?? wire.max_drawdown_alert_pct,
    ),
    lastSyncAttemptAt: wire.last_sync_attempt_at ?? null,
    lastSyncStatus: wire.last_sync_status ?? "",
    createdAt: wire.created_at ?? null,
    updatedAt: wire.updated_at ?? null,
  };
}

function dailyAlertFromWire(
  wire: InvestmentDailyAlertWire | string,
): PrivateFundInvestmentDailyAlert {
  if (typeof wire === "string") {
    return {
      alertType: wire,
      severity: "warning",
      title: "",
      message: "",
      actualValue: null,
      threshold: null,
    };
  }
  return {
    alertType: wire.alert_type ?? wire.type ?? wire.rule_key ?? "unknown",
    severity: wire.severity ?? "warning",
    title: wire.title ?? "",
    message: wire.message ?? wire.summary ?? "",
    actualValue: finiteNumber(wire.actual_value ?? wire.actual_pct),
    threshold: finiteNumber(wire.threshold ?? wire.threshold_pct),
  };
}

function dailySnapshotFromWire(
  wire: InvestmentDailySnapshotWire,
): PrivateFundInvestmentDailySnapshot {
  const alerts = wire.alerts ?? wire.triggered_rules ?? [];
  return {
    snapshotId: wire.snapshot_id ?? wire.trade_date ?? "",
    datasetId: wire.dataset_id ?? "",
    tradeDate: wire.trade_date ?? "",
    close: finiteNumber(wire.close ?? wire.close_price),
    previousClose: finiteNumber(wire.prev_close ?? wire.previous_close),
    changePct: finiteNumber(wire.change_pct ?? wire.daily_change_pct),
    buyCost: finiteNumber(wire.buy_cost),
    positionQuantity: finiteNumber(wire.position_quantity),
    investedAmount: finiteNumber(wire.invested_amount),
    targetPrice: finiteNumber(wire.target_price),
    dailyChangeThresholdPct: finiteNumber(wire.daily_change_threshold_pct),
    costDrawdownThresholdPct: finiteNumber(wire.cost_drawdown_threshold_pct),
    maxDrawdownThresholdPct: finiteNumber(wire.max_drawdown_threshold_pct),
    marketValue: finiteNumber(wire.market_value ?? wire.position_market_value),
    unrealizedPnl: finiteNumber(wire.unrealized_pnl ?? wire.position_pnl),
    positionReturnPct: finiteNumber(wire.position_return_pct),
    targetGapPct: finiteNumber(wire.target_gap_pct ?? wire.target_price_distance_pct),
    costDrawdownPct: finiteNumber(wire.cost_drawdown_pct),
    maxDrawdownPct: finiteNumber(wire.max_drawdown_pct ?? wire.peak_drawdown_pct),
    status: wire.status ?? wire.risk_status ?? "incomplete",
    alerts: alerts.map(dailyAlertFromWire),
    currency: wire.currency ?? null,
    source: wire.source ?? wire.data_source ?? null,
    syncedAt: wire.synced_at ?? null,
    createdAt: wire.created_at ?? null,
  };
}

function portfolioAttentionStatusFromWire(
  value: string | undefined,
): PrivateFundInvestmentPortfolioAttentionStatus {
  if (value === "urgent" || value === "attention" || value === "normal" || value === "stopped") {
    return value;
  }
  return "unconfigured";
}

function portfolioAlertFromWire(
  wire: InvestmentPortfolioAlertWire,
  defaults: { datasetId?: string; projectName?: string } = {},
): PrivateFundInvestmentPortfolioAlert {
  return {
    alertId: wire.alert_id ?? "",
    datasetId: wire.dataset_id ?? defaults.datasetId ?? "",
    projectName: wire.project_name ?? defaults.projectName ?? "",
    sourceType: wire.source_type ?? "post_event",
    severity: wire.severity ?? "",
    title: wire.title ?? "",
    summary: wire.summary ?? "",
    createdAt: wire.created_at ?? null,
  };
}

function portfolioProjectFromWire(
  wire: InvestmentPortfolioProjectWire,
): PrivateFundInvestmentPortfolioProject {
  const datasetId = wire.dataset_id ?? "";
  const projectName = wire.project_name ?? datasetId;
  const latestSnapshot = wire.latest_snapshot;
  return {
    datasetId,
    projectName,
    projectStatus: wire.project_status ?? "",
    companyName: wire.company_name ?? "",
    companyTicker: wire.company_ticker ?? "",
    market: wire.market ?? "",
    exchange: wire.exchange ?? "",
    currency: wire.currency ?? "",
    trackingConfigured: Boolean(wire.tracking_configured),
    trackingStatus: wire.tracking_status ?? "",
    baselineVersionNo: finiteNumber(wire.baseline_version_no),
    dailyEnabled: Boolean(wire.daily_enabled),
    lastSyncAttemptAt: wire.last_sync_attempt_at ?? null,
    lastSyncStatus: wire.last_sync_status ?? "",
    latestSnapshot:
      latestSnapshot && isRecord(latestSnapshot)
        ? dailySnapshotFromWire({ ...latestSnapshot, dataset_id: datasetId })
        : null,
    pendingEventCount: wire.pending_event_count ?? 0,
    latestEventAt: wire.latest_event_at ?? null,
    newPostAlertCount: wire.new_post_alert_count ?? 0,
    dailyAlertCount: wire.daily_alert_count ?? 0,
    unresolvedAlertCount: wire.unresolved_alert_count ?? 0,
    highestSeverity: wire.highest_severity ?? "",
    attentionStatus: portfolioAttentionStatusFromWire(wire.attention_status),
    attentionReasons: Array.isArray(wire.attention_reasons) ? wire.attention_reasons : [],
    topAlerts: (wire.top_alerts ?? []).map((alert) =>
      portfolioAlertFromWire(alert, { datasetId, projectName }),
    ),
    sourceUpdatedAt: wire.source_updated_at ?? null,
    projectedAt: wire.projected_at ?? null,
    errorMessage: wire.error_message ?? "",
  };
}

function dailySettingsToWire(input: UpdateInvestmentDailySettingsInput): Record<string, unknown> {
  return {
    enabled: input.enabled,
    buy_cost: input.buyCost,
    position_quantity: input.positionQuantity,
    invested_amount: input.investedAmount,
    target_price: input.targetPrice,
    daily_change_threshold_pct: input.dailyChangeThresholdPct,
    cost_drawdown_threshold_pct: input.costDrawdownThresholdPct,
    max_drawdown_threshold_pct: input.maxDrawdownThresholdPct,
  };
}

function candidateToWire(input: UpdateInvestmentCandidateInput): Record<string, unknown> {
  const wire: Record<string, unknown> = {};
  if (input.fieldName !== undefined) wire.field_name = input.fieldName;
  if (input.valueNumeric !== undefined) wire.value_numeric = input.valueNumeric;
  if (input.valueText !== undefined) wire.value_text = input.valueText;
  if (input.unit !== undefined) wire.unit = input.unit;
  if (input.currency !== undefined) wire.currency = input.currency;
  if (input.reportPeriod !== undefined) wire.report_period = input.reportPeriod;
  if (input.scope !== undefined) wire.scope = input.scope;
  if (input.status !== undefined) wire.status = input.status;
  if (input.reviewNote !== undefined) wire.review_note = input.reviewNote;
  return wire;
}

export async function getPrivateFundInvestmentTarget(
  datasetId: string,
): Promise<PrivateFundInvestmentTarget | null> {
  const response = await authenticatedFetch(`${investmentBase(datasetId)}/target`);
  if (response.status === 404) return null;
  const payload = await jsonOrThrow<unknown>(response);
  const wire = unwrap<InvestmentTargetWire>(payload, "target");
  return wire && isRecord(wire) ? targetFromWire(wire) : null;
}

export async function updatePrivateFundInvestmentTarget(
  datasetId: string,
  input: UpdateInvestmentTargetInput,
): Promise<PrivateFundInvestmentTarget> {
  const payload = await jsonOrThrow<unknown>(
    await authenticatedFetch(`${investmentBase(datasetId)}/target`, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        security_name: input.securityName,
        security_code: input.securityCode,
        market: input.market,
        exchange: input.exchange,
        currency: input.currency,
        metadata: input.metadata ?? {},
        ...(input.status === undefined ? {} : { status: input.status }),
      }),
    }),
  );
  const wire = unwrap<InvestmentTargetWire>(payload, "target");
  if (!wire || !isRecord(wire)) throw new Error("Investment target response is missing target");
  return targetFromWire(wire);
}

export async function listPrivateFundInvestmentCandidates(
  datasetId: string,
): Promise<PrivateFundInvestmentCandidate[]> {
  const payload = await jsonOrThrow<unknown>(
    await authenticatedFetch(`${investmentBase(datasetId)}/candidates?view=decision`),
  );
  return unwrapList<InvestmentCandidateWire>(payload, "candidates").map(candidateFromWire);
}

export async function extractPrivateFundInvestmentCandidates(
  datasetId: string,
): Promise<PrivateFundInvestmentExtraction> {
  const payload = await jsonOrThrow<unknown>(
    await authenticatedFetch(`${investmentBase(datasetId)}/extract`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ view: "decision" }),
    }),
  );
  const record = isRecord(payload) ? payload : {};
  const candidates = Array.isArray(record.candidates)
    ? (record.candidates as InvestmentCandidateWire[]).map(candidateFromWire)
    : [];
  const summary = record.summary;
  return {
    candidates,
    summary: isRecord(summary) || typeof summary === "string" ? summary : null,
  };
}

export async function updatePrivateFundInvestmentCandidate(
  datasetId: string,
  candidateId: string,
  input: UpdateInvestmentCandidateInput,
): Promise<PrivateFundInvestmentCandidate> {
  const payload = await jsonOrThrow<unknown>(
    await authenticatedFetch(
      `${investmentBase(datasetId)}/candidates/${encodeURIComponent(candidateId)}`,
      {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(candidateToWire(input)),
      },
    ),
  );
  const wire = unwrap<InvestmentCandidateWire>(payload, "candidate");
  if (!wire || !isRecord(wire))
    throw new Error("Investment candidate response is missing candidate");
  return candidateFromWire(wire);
}

export async function confirmPrivateFundInvestmentBaseline(
  datasetId: string,
  input: { candidateIds?: string[]; changeReason?: string } = {},
): Promise<PrivateFundInvestmentBaseline> {
  const payload = await jsonOrThrow<unknown>(
    await authenticatedFetch(`${investmentBase(datasetId)}/baselines/confirm`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        ...(input.candidateIds === undefined ? {} : { candidate_ids: input.candidateIds }),
        ...(input.changeReason === undefined ? {} : { change_reason: input.changeReason }),
      }),
    }),
  );
  const wire = unwrap<InvestmentBaselineWire>(payload, "baseline");
  if (!wire || !isRecord(wire)) throw new Error("Investment baseline response is missing baseline");
  return baselineFromWire(wire);
}

export async function revisePrivateFundInvestmentBaseline(
  datasetId: string,
  input: ReviseInvestmentBaselineInput,
): Promise<PrivateFundInvestmentBaseline> {
  const payload = await jsonOrThrow<unknown>(
    await authenticatedFetch(`${investmentBase(datasetId)}/baselines/revise`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        base_baseline_version_id: input.baseBaselineVersionId,
        change_reason: input.changeReason,
        field_updates: input.fieldUpdates.map((update) => ({
          baseline_field_id: update.baselineFieldId,
          ...(update.valueNumeric === undefined ? {} : { value_numeric: update.valueNumeric }),
          ...(update.valueText === undefined ? {} : { value_text: update.valueText }),
        })),
      }),
    }),
  );
  const wire = unwrap<InvestmentBaselineWire>(payload, "baseline");
  if (!wire || !isRecord(wire)) throw new Error("Investment baseline response is missing baseline");
  return baselineFromWire(wire);
}

export async function getCurrentPrivateFundInvestmentBaseline(
  datasetId: string,
): Promise<PrivateFundInvestmentBaseline | null> {
  const response = await authenticatedFetch(`${investmentBase(datasetId)}/baselines/current`);
  if (response.status === 404) return null;
  const payload = await jsonOrThrow<unknown>(response);
  const wire = unwrap<InvestmentBaselineWire>(payload, "baseline");
  return wire && isRecord(wire) ? baselineFromWire(wire) : null;
}

export async function listPrivateFundInvestmentBaselines(
  datasetId: string,
): Promise<PrivateFundInvestmentBaseline[]> {
  const payload = await jsonOrThrow<unknown>(
    await authenticatedFetch(`${investmentBase(datasetId)}/baselines`),
  );
  return unwrapList<InvestmentBaselineWire>(payload, "baselines").map(baselineFromWire);
}

export async function extractPrivateFundInvestmentPostEvent(
  datasetId: string,
  input: ExtractInvestmentPostEventInput = {},
): Promise<PrivateFundInvestmentPostExtraction> {
  const payload = await jsonOrThrow<unknown>(
    await authenticatedFetch(`${investmentBase(datasetId)}/post-events/extract`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        ...(input.documentIds === undefined ? {} : { document_ids: input.documentIds }),
        ...(input.eventType === undefined ? {} : { event_type: input.eventType }),
        ...(input.title === undefined ? {} : { title: input.title }),
      }),
    }),
  );
  const record = isRecord(payload) ? payload : {};
  const event = record.event;
  return {
    event: isRecord(event) ? postEventFromWire(event as InvestmentPostEventWire) : null,
    summary: normalizedSummary(record.summary),
  };
}

export async function listPrivateFundInvestmentPostEvents(
  datasetId: string,
): Promise<PrivateFundInvestmentPostEvent[]> {
  const payload = await jsonOrThrow<unknown>(
    await authenticatedFetch(`${investmentBase(datasetId)}/post-events`),
  );
  return unwrapList<InvestmentPostEventWire>(payload, "events").map(postEventFromWire);
}

export async function getPrivateFundInvestmentPostEvent(
  datasetId: string,
  eventId: string,
): Promise<PrivateFundInvestmentPostEvent> {
  const payload = await jsonOrThrow<unknown>(
    await authenticatedFetch(
      `${investmentBase(datasetId)}/post-events/${encodeURIComponent(eventId)}`,
    ),
  );
  const wire = unwrap<InvestmentPostEventWire>(payload, "event");
  if (!wire || !isRecord(wire)) throw new Error("Investment post-event response is missing event");
  return postEventFromWire(wire);
}

export async function listPrivateFundInvestmentPostRules(
  datasetId: string,
): Promise<PrivateFundInvestmentPostRule[]> {
  const payload = await jsonOrThrow<unknown>(
    await authenticatedFetch(`${investmentBase(datasetId)}/post-rules`),
  );
  return unwrapList<InvestmentPostRuleWire>(payload, "rules").map(postRuleFromWire);
}

export async function getPrivateFundInvestmentMetricLinks(
  datasetId: string,
): Promise<PrivateFundInvestmentMetricLinks> {
  const payload = await jsonOrThrow<unknown>(
    await authenticatedFetch(`${investmentBase(datasetId)}/metric-links`),
  );
  const record = isRecord(payload) ? payload : {};
  const rawSummary = isRecord(record.summary) ? record.summary : {};
  return {
    datasetId: typeof record.dataset_id === "string" ? record.dataset_id : datasetId,
    baselineVersionId:
      typeof record.baseline_version_id === "string" ? record.baseline_version_id : "",
    baselineVersionNo: finiteNumber(record.baseline_version_no) ?? 0,
    links: Array.isArray(record.links)
      ? (record.links as InvestmentMetricLinkWire[]).map(metricLinkFromWire)
      : [],
    summary: {
      metricCount: finiteNumber(rawSummary.metric_count) ?? 0,
      linkedCount: finiteNumber(rawSummary.linked_count) ?? 0,
      awaitingCount: finiteNumber(rawSummary.awaiting_count) ?? 0,
      alertCount: finiteNumber(rawSummary.alert_count) ?? 0,
    },
  };
}

export async function updatePrivateFundInvestmentPostRule(
  datasetId: string,
  baselineFieldId: string,
  input: UpdateInvestmentPostRuleInput,
): Promise<PrivateFundInvestmentPostRule> {
  const payload = await jsonOrThrow<unknown>(
    await authenticatedFetch(
      `${investmentBase(datasetId)}/post-rules/${encodeURIComponent(baselineFieldId)}`,
      {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          comparison_mode: input.comparisonMode,
          threshold_numeric: input.comparisonMode.startsWith("relative_")
            ? input.thresholdNumeric / 100
            : input.thresholdNumeric,
          severity: input.severity,
          active: input.active,
        }),
      },
    ),
  );
  const wire = unwrap<InvestmentPostRuleWire>(payload, "rule");
  if (!wire || !isRecord(wire)) throw new Error("Investment post-rule response is missing rule");
  return postRuleFromWire(wire);
}

export async function updatePrivateFundInvestmentPostAlert(
  datasetId: string,
  alertId: string,
  status: PrivateFundInvestmentPostAlertStatus,
): Promise<PrivateFundInvestmentPostAlert> {
  const payload = await jsonOrThrow<unknown>(
    await authenticatedFetch(
      `${investmentBase(datasetId)}/post-alerts/${encodeURIComponent(alertId)}`,
      {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ status }),
      },
    ),
  );
  const wire = unwrap<InvestmentPostAlertWire>(payload, "alert");
  if (!wire || !isRecord(wire)) throw new Error("Investment post-alert response is missing alert");
  return postAlertFromWire(wire);
}

export async function createPrivateFundInvestmentPostJudgment(
  datasetId: string,
  eventId: string,
  input: CreateInvestmentPostJudgmentInput,
): Promise<PrivateFundInvestmentPostJudgmentResult> {
  const payload = await jsonOrThrow<unknown>(
    await authenticatedFetch(
      `${investmentBase(datasetId)}/post-events/${encodeURIComponent(eventId)}/judgments`,
      {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          decision: input.decision,
          note: input.note,
          replacement_observation_ids: input.replacementObservationIds,
        }),
      },
    ),
  );
  const record = isRecord(payload) ? payload : {};
  const event = record.event;
  if (!isRecord(event)) throw new Error("Investment post-judgment response is missing event");
  const baseline = record.baseline;
  return {
    event: postEventFromWire(event as InvestmentPostEventWire),
    baseline: isRecord(baseline) ? baselineFromWire(baseline as InvestmentBaselineWire) : null,
  };
}

export async function getPrivateFundInvestmentDailySettings(
  datasetId: string,
): Promise<PrivateFundInvestmentDailySettings | null> {
  const response = await authenticatedFetch(`${investmentBase(datasetId)}/daily-settings`);
  if (response.status === 404) return null;
  const payload = await jsonOrThrow<unknown>(response);
  const wire = unwrap<InvestmentDailySettingsWire>(payload, "settings");
  return wire && isRecord(wire) ? dailySettingsFromWire(wire) : null;
}

export async function updatePrivateFundInvestmentDailySettings(
  datasetId: string,
  input: UpdateInvestmentDailySettingsInput,
): Promise<PrivateFundInvestmentDailySettings> {
  const payload = await jsonOrThrow<unknown>(
    await authenticatedFetch(`${investmentBase(datasetId)}/daily-settings`, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(dailySettingsToWire(input)),
    }),
  );
  const wire = unwrap<InvestmentDailySettingsWire>(payload, "settings");
  if (!wire || !isRecord(wire)) {
    throw new Error("Investment daily-settings response is missing settings");
  }
  return dailySettingsFromWire(wire);
}

export async function listPrivateFundInvestmentDailySnapshots(
  datasetId: string,
  filters: PrivateFundInvestmentDailySnapshotFilters = {},
): Promise<PrivateFundInvestmentDailySnapshotList> {
  const params = new URLSearchParams();
  if (filters.dateFrom) params.set("date_from", filters.dateFrom);
  if (filters.dateTo) params.set("date_to", filters.dateTo);
  if (typeof filters.limit === "number" && Number.isFinite(filters.limit)) {
    params.set("limit", String(Math.max(1, Math.floor(filters.limit))));
  }
  const query = params.toString();
  const payload = await jsonOrThrow<unknown>(
    await authenticatedFetch(
      `${investmentBase(datasetId)}/daily-snapshots${query ? `?${query}` : ""}`,
    ),
  );
  const record = isRecord(payload) ? payload : {};
  const snapshots = Array.isArray(record.snapshots)
    ? (record.snapshots as InvestmentDailySnapshotWire[]).map(dailySnapshotFromWire)
    : [];
  return { snapshots, summary: normalizedSummary(record.summary) };
}

export async function getLatestPrivateFundInvestmentDailySnapshot(
  datasetId: string,
): Promise<PrivateFundInvestmentDailySnapshot | null> {
  const response = await authenticatedFetch(`${investmentBase(datasetId)}/daily-snapshots/latest`);
  if (response.status === 404) return null;
  const payload = await jsonOrThrow<unknown>(response);
  const wire = unwrap<InvestmentDailySnapshotWire>(payload, "snapshot");
  return wire && isRecord(wire) ? dailySnapshotFromWire(wire) : null;
}

export async function syncPrivateFundInvestmentDailySnapshot(
  datasetId: string,
): Promise<PrivateFundInvestmentDailySyncResult> {
  const payload = await jsonOrThrow<unknown>(
    await authenticatedFetch(`${investmentBase(datasetId)}/daily-snapshots/sync`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({}),
    }),
  );
  const record = isRecord(payload) ? payload : {};
  const snapshot = record.snapshot;
  const summary = normalizedSummary(record.summary);
  const summaryStatus =
    isRecord(summary) && typeof summary.status === "string" ? summary.status : null;
  return {
    snapshot: isRecord(snapshot)
      ? dailySnapshotFromWire(snapshot as InvestmentDailySnapshotWire)
      : null,
    summary,
    status: typeof record.status === "string" ? record.status : summaryStatus,
  };
}

export async function getPrivateFundInvestmentPortfolioOverview(): Promise<PrivateFundInvestmentPortfolioOverview> {
  const payload = await jsonOrThrow<unknown>(
    await authenticatedFetch("/v1/private-fund/investment-portfolio/overview"),
  );
  const record = isRecord(payload) ? payload : {};
  const summary = isRecord(record.summary) ? record.summary : {};
  const projects = Array.isArray(record.projects)
    ? (record.projects as InvestmentPortfolioProjectWire[]).map(portfolioProjectFromWire)
    : [];
  const topAlerts = Array.isArray(record.top_alerts)
    ? (record.top_alerts as InvestmentPortfolioAlertWire[]).map((alert) =>
        portfolioAlertFromWire(alert),
      )
    : [];
  const currencyBuckets = Array.isArray(record.currency_buckets)
    ? record.currency_buckets.filter(isRecord).map((bucket) => ({
        currency: typeof bucket.currency === "string" ? bucket.currency : "",
        projectCount: finiteNumber(bucket.project_count) ?? 0,
        marketValue: finiteNumber(bucket.market_value) ?? 0,
        investedAmount: finiteNumber(bucket.invested_amount) ?? 0,
        unrealizedPnl: finiteNumber(bucket.unrealized_pnl) ?? 0,
      }))
    : [];
  return {
    summary: {
      totalProjects: finiteNumber(summary.total_projects) ?? 0,
      trackedProjects: finiteNumber(summary.tracked_projects) ?? 0,
      attentionProjects: finiteNumber(summary.attention_projects) ?? 0,
      unresolvedAlerts: finiteNumber(summary.unresolved_alerts) ?? 0,
      dataIssueProjects: finiteNumber(summary.data_issue_projects) ?? 0,
      unconfiguredProjects: finiteNumber(summary.unconfigured_projects) ?? 0,
    },
    currencyBuckets,
    projects,
    topAlerts,
    generatedAt: typeof record.generated_at === "string" ? record.generated_at : null,
  };
}

export async function getPrivateFundInvestmentPortfolioSeries(
  datasetIds: string[],
  window = 30,
): Promise<PrivateFundInvestmentPortfolioSeries[]> {
  const params = new URLSearchParams({
    dataset_ids: datasetIds.join(","),
    window: String(Math.min(90, Math.max(2, Math.floor(window)))),
  });
  const payload = await jsonOrThrow<unknown>(
    await authenticatedFetch(`/v1/private-fund/investment-portfolio/series?${params}`),
  );
  const record = isRecord(payload) ? payload : {};
  if (!Array.isArray(record.series)) return [];
  return (record.series as InvestmentPortfolioSeriesWire[]).map((item) => ({
    datasetId: item.dataset_id ?? "",
    projectName: item.project_name ?? item.dataset_id ?? "",
    currency: item.currency ?? "",
    points: (item.points ?? []).map((point) => ({
      tradeDate: point.trade_date ?? "",
      close: finiteNumber(point.close),
      positionReturnPct: finiteNumber(point.position_return_pct),
      status: point.status ?? "",
    })),
  }));
}
