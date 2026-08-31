"""Investment tracking targets, extraction candidates, and immutable baselines.

The source documents remain owned by the private-fund ingest pipeline.  This
module stores only the reviewed, typed projection of those documents and the
confirmed pre-investment snapshots.  Every public operation is scoped by both
the collection database and ``dataset_id`` so callers cannot accidentally
mix records from different projects.
"""

from __future__ import annotations

import hashlib
import json
import logging
import math
import re
import sqlite3
import unicodedata
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

_LOGGER = logging.getLogger(__name__)

CANDIDATE_STATUSES = frozenset({"pending_confirmation", "verified", "rejected"})
DECISION_CANDIDATE_CATEGORIES = (
    "investment_logic",
    "financial_metric",
    "valuation_assumption",
    "risk",
    "invalidation_condition",
)
TARGET_STATUSES = frozenset({"draft", "active", "ended", "archived"})
VALUE_TYPES = frozenset({"text", "number", "money", "percent", "date", "boolean", "enum", "json"})
POST_EVENT_STATUSES = frozenset({"pending_review", "reviewed", "closed"})
POST_ALERT_STATUSES = frozenset({"new", "acknowledged", "dismissed", "resolved"})
POST_EVENT_TYPES = frozenset(
    {"document_update", "financial_report", "announcement", "valuation_update", "other"}
)
POST_COMPARISON_MODES = frozenset(
    {"relative_drop", "relative_rise", "relative_abs", "absolute_below", "absolute_above"}
)
POST_ALERT_SEVERITIES = frozenset({"low", "medium", "high", "critical"})
POST_JUDGMENT_DECISIONS = frozenset({"logic_holds", "adjust_baseline", "end_tracking"})
DAILY_SNAPSHOT_STATUSES = frozenset({"incomplete", "normal", "target_reached", "alert"})
BASELINE_REVISION_FIELDS = ("value_numeric", "value_text")
BASELINE_REVISION_FIELD_SET = frozenset(BASELINE_REVISION_FIELDS)

DEFAULT_DAILY_SETTINGS: dict[str, Any] = {
    "enabled": False,
    "buy_cost": None,
    "position_quantity": None,
    "invested_amount": None,
    "target_price": None,
    "daily_change_threshold_pct": 5.0,
    "cost_drawdown_threshold_pct": 10.0,
    "max_drawdown_threshold_pct": 15.0,
}

_IDENTIFIER = re.compile(r"^[A-Za-z0-9_.:-]{1,160}$")

_FINANCIAL_DECISION_FIELD_ALIASES: tuple[tuple[frozenset[str], tuple[str, ...]], ...] = (
    (
        frozenset(
            {
                "deducted_net_profit",
                "adjusted_net_profit",
                "recurring_net_profit",
                "net_profit_excluding_non_recurring",
            }
        ),
        ("扣非净利润", "扣非归母净利润", "扣除非经常性损益后的净利润"),
    ),
    (
        frozenset(
            {
                "net_profit_attributable",
                "attributable_net_profit",
                "parent_net_profit",
            }
        ),
        ("归母净利润", "归属于母公司股东的净利润"),
    ),
    (frozenset({"net_profit"}), ("净利润",)),
    (
        frozenset(
            {
                "revenue_growth",
                "sales_growth",
                "operating_revenue_growth",
                "net_profit_growth",
                "profit_growth",
            }
        ),
        ("营收增长", "营业收入增长", "净利润增长"),
    ),
    (frozenset({"gross_margin", "gross_profit_margin"}), ("毛利率",)),
    (
        frozenset(
            {
                "operating_cash_flow",
                "cash_flow_from_operations",
                "net_operating_cash_flow",
                "free_cash_flow",
                "free_cash_flow_to_firm",
            }
        ),
        ("经营现金流", "经营活动现金流", "自由现金流"),
    ),
    (
        frozenset({"revenue", "operating_revenue", "total_revenue", "sales"}),
        ("营业收入", "营业总收入", "营收"),
    ),
)
_VALUATION_DECISION_FIELD_ALIASES: tuple[tuple[frozenset[str], tuple[str, ...]], ...] = (
    (
        frozenset({"target_price", "price_target", "fair_value"}),
        ("目标价", "目标价格", "目标股价", "合理价值"),
    ),
    (
        frozenset({"target_pe", "pe", "price_earnings", "price_earnings_ratio"}),
        ("目标市盈率", "市盈率假设"),
    ),
    (
        frozenset({"target_ev_ebitda", "ev_ebitda"}),
        ("EV/EBITDA", "目标企业价值倍数"),
    ),
    (frozenset({"wacc", "weighted_average_cost_of_capital"}), ("加权平均资本成本",)),
)


def _decision_field_priority(category: Any, field_key: Any, field_name: Any) -> int:
    """Rank canonical decision fields ahead of incidental extracted metrics."""

    normalized_category = str(category or "").strip().lower()
    normalized_key = str(field_key or "").strip().lower().replace("-", "_")
    key_suffix = normalized_key.rsplit(".", 1)[-1]
    normalized_name = unicodedata.normalize("NFKC", str(field_name or "")).strip()
    aliases = {
        "financial_metric": _FINANCIAL_DECISION_FIELD_ALIASES,
        "valuation_assumption": _VALUATION_DECISION_FIELD_ALIASES,
    }.get(normalized_category)
    if aliases is None:
        return 0
    key_prefixes = {
        "financial_metric": ("financial_metric.", "financial."),
        "valuation_assumption": ("valuation_assumption.", "valuation."),
    }[normalized_category]
    for priority, (key_aliases, name_aliases) in enumerate(aliases):
        full_key_aliases = {f"{prefix}{alias}" for prefix in key_prefixes for alias in key_aliases}
        key_matches = normalized_key in full_key_aliases or key_suffix in key_aliases
        name_matches = any(
            alias.casefold() in normalized_name.casefold() for alias in name_aliases
        )
        if key_matches or name_matches:
            return priority
    return len(aliases) + 100


def _decision_report_period_rank(value: Any) -> int:
    """Return a low-priority semantic period rank without raw string ordering.

    Parsed actual periods sort above forecast periods. Within the same kind, the
    year and quarter/month determine recency. Unknown non-empty labels remain a
    stable low-priority signal and fall through to update time and candidate id.
    """

    text = unicodedata.normalize("NFKC", str(value or "")).upper().strip()
    if not text:
        return 0
    compact = re.sub(r"\s+", "", text)
    forecast = bool(
        re.search(r"(?:预测|预估|FORECAST|ESTIMATE)", compact)
        or re.search(r"(?:19|20)\d{2}E(?:$|[^A-Z])", compact)
        or re.search(r"(?<!\d)(?:FY)?\d{2}E(?:$|[^A-Z])", compact)
        or re.search(r"(?:^|[^A-Z])E(?:19|20)\d{2}", compact)
    )
    year_match = re.search(r"(?<!\d)((?:19|20)\d{2})(?!\d)", compact)
    if year_match:
        year = int(year_match.group(1))
    else:
        short_year_match = re.search(r"(?:FY)?(\d{2})(?=Q[1-4]|E|A|$)", compact)
        if short_year_match is None:
            return 1
        short_year = int(short_year_match.group(1))
        year = 2000 + short_year if short_year <= 69 else 1900 + short_year
    stage = 12
    year_quarter_match = re.search(
        r"(?<!\d)(?:(?:19|20)\d{2}|(?:FY)?\d{2})Q([1-4])(?!\d)", compact
    )
    leading_quarter_match = re.search(
        r"(?<![A-Z0-9])Q([1-4])(?:[-/]?(?:19|20)\d{2})?(?!\d)", compact
    )
    trailing_quarter_match = re.search(
        r"(?<!\d)([1-4])Q(?:[-/]?(?:\d{2}|(?:19|20)\d{2}))?(?!\d)", compact
    )
    quarter = next(
        (
            match.group(1)
            for match in (
                year_quarter_match,
                leading_quarter_match,
                trailing_quarter_match,
            )
            if match is not None
        ),
        None,
    )
    if quarter is not None:
        stage = int(quarter) * 3
    else:
        year_half_match = re.search(
            r"(?<!\d)(?:(?:19|20)\d{2}|(?:FY)?\d{2})H([12])(?!\d)", compact
        )
        leading_half_match = re.search(
            r"(?<![A-Z0-9])H([12])(?:[-/]?(?:19|20)\d{2})?(?!\d)", compact
        )
        trailing_half_match = re.search(
            r"(?<!\d)([12])H(?:[-/]?(?:\d{2}|(?:19|20)\d{2}))?(?!\d)", compact
        )
        half = next(
            (
                match.group(1)
                for match in (year_half_match, leading_half_match, trailing_half_match)
                if match is not None
            ),
            None,
        )
        if half is not None or re.search(r"上半年|半年|半年度", compact):
            stage = 12 if half == "2" or "下半年" in compact else 6
        else:
            date_match = re.search(r"(?:19|20)\d{2}[-/](0?[1-9]|1[0-2])(?:[-/]\d{1,2})?", compact)
            if date_match:
                stage = int(date_match.group(1))
    period_kind = 1 if forecast else 2
    return period_kind * 1_000_000 + year * 100 + stage


class InvestmentTrackingError(RuntimeError):
    """Base class for investment-tracking domain errors."""


class InvestmentTrackingNotFoundError(InvestmentTrackingError):
    """Raised when a requested domain object does not exist."""


class InvestmentTrackingConflictError(InvestmentTrackingError):
    """Raised when a requested transition conflicts with persisted state."""

    def __init__(self, message: str, *, code: str = "") -> None:
        super().__init__(message)
        self.code = code


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _decode(value: Any, default: Any) -> Any:
    if value in (None, ""):
        return default
    try:
        return json.loads(str(value))
    except (TypeError, ValueError, json.JSONDecodeError):
        return default


def _digest(*parts: Any, length: int = 28) -> str:
    payload = "\0".join(str(part or "") for part in parts)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:length]


def _connect(collection_db: Path) -> sqlite3.Connection:
    collection_db.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(collection_db), timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    conn.execute("PRAGMA busy_timeout=30000")
    return conn


def ensure_investment_tracking_schema(conn: sqlite3.Connection) -> None:
    """Create the additive first-phase investment-tracking schema."""

    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS investment_tracking_targets (
            dataset_id TEXT PRIMARY KEY,
            company_name TEXT NOT NULL,
            company_ticker TEXT NOT NULL,
            market TEXT NOT NULL DEFAULT '',
            exchange TEXT NOT NULL DEFAULT '',
            currency TEXT NOT NULL DEFAULT 'CNY',
            tracking_status TEXT NOT NULL DEFAULT 'active'
                CHECK(tracking_status IN ('draft', 'active', 'ended', 'archived')),
            current_baseline_version_id TEXT,
            metadata_json TEXT NOT NULL DEFAULT '{}',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS investment_field_candidates (
            candidate_id TEXT PRIMARY KEY,
            dataset_id TEXT NOT NULL,
            category TEXT NOT NULL,
            field_key TEXT NOT NULL,
            field_name TEXT NOT NULL,
            value_type TEXT NOT NULL
                CHECK(value_type IN
                    ('text', 'number', 'money', 'percent', 'date', 'boolean', 'enum', 'json')),
            value_numeric REAL,
            value_text TEXT,
            unit TEXT NOT NULL DEFAULT '',
            currency TEXT NOT NULL DEFAULT '',
            report_period TEXT NOT NULL DEFAULT '',
            scope TEXT NOT NULL DEFAULT '',
            status TEXT NOT NULL DEFAULT 'pending_confirmation'
                CHECK(status IN ('pending_confirmation', 'verified', 'rejected')),
            confidence REAL NOT NULL DEFAULT 0.5 CHECK(confidence >= 0 AND confidence <= 1),
            evidence_json TEXT NOT NULL DEFAULT '[]',
            metadata_json TEXT NOT NULL DEFAULT '{}',
            review_note TEXT NOT NULL DEFAULT '',
            manual_override INTEGER NOT NULL DEFAULT 0
                CHECK(manual_override IN (0, 1)),
            manually_edited_at TEXT,
            decided_by TEXT,
            decided_at TEXT,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            FOREIGN KEY(dataset_id) REFERENCES investment_tracking_targets(dataset_id)
        );

        CREATE TABLE IF NOT EXISTS investment_baseline_versions (
            baseline_version_id TEXT PRIMARY KEY,
            dataset_id TEXT NOT NULL,
            version_no INTEGER NOT NULL,
            status TEXT NOT NULL CHECK(status IN ('building', 'confirmed')),
            target_snapshot_json TEXT NOT NULL,
            field_count INTEGER NOT NULL,
            content_hash TEXT NOT NULL,
            confirmation_note TEXT NOT NULL DEFAULT '',
            confirmed_by TEXT,
            confirmed_at TEXT,
            created_at TEXT NOT NULL,
            UNIQUE(dataset_id, version_no),
            FOREIGN KEY(dataset_id) REFERENCES investment_tracking_targets(dataset_id)
        );

        CREATE TABLE IF NOT EXISTS investment_baseline_fields (
            baseline_field_id TEXT PRIMARY KEY,
            baseline_version_id TEXT NOT NULL,
            candidate_id TEXT NOT NULL,
            sort_order INTEGER NOT NULL,
            category TEXT NOT NULL,
            field_key TEXT NOT NULL,
            field_name TEXT NOT NULL,
            value_type TEXT NOT NULL,
            value_numeric REAL,
            value_text TEXT,
            unit TEXT NOT NULL DEFAULT '',
            currency TEXT NOT NULL DEFAULT '',
            report_period TEXT NOT NULL DEFAULT '',
            scope TEXT NOT NULL DEFAULT '',
            confidence REAL NOT NULL,
            evidence_json TEXT NOT NULL DEFAULT '[]',
            metadata_json TEXT NOT NULL DEFAULT '{}',
            created_at TEXT NOT NULL,
            UNIQUE(baseline_version_id, candidate_id),
            FOREIGN KEY(baseline_version_id)
                REFERENCES investment_baseline_versions(baseline_version_id),
            FOREIGN KEY(candidate_id) REFERENCES investment_field_candidates(candidate_id)
        );

        CREATE TABLE IF NOT EXISTS investment_post_events (
            event_id TEXT PRIMARY KEY,
            dataset_id TEXT NOT NULL,
            baseline_version_id TEXT NOT NULL,
            event_type TEXT NOT NULL
                CHECK(event_type IN
                    ('document_update', 'financial_report', 'announcement',
                     'valuation_update', 'other')),
            title TEXT NOT NULL,
            report_period TEXT NOT NULL DEFAULT '',
            source_document_ids_json TEXT NOT NULL DEFAULT '[]',
            status TEXT NOT NULL DEFAULT 'pending_review'
                CHECK(status IN ('pending_review', 'reviewed', 'closed')),
            summary TEXT NOT NULL DEFAULT '',
            created_by TEXT,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            FOREIGN KEY(dataset_id) REFERENCES investment_tracking_targets(dataset_id),
            FOREIGN KEY(baseline_version_id)
                REFERENCES investment_baseline_versions(baseline_version_id)
        );

        CREATE TABLE IF NOT EXISTS investment_post_observations (
            observation_id TEXT PRIMARY KEY,
            event_id TEXT NOT NULL,
            dataset_id TEXT NOT NULL,
            source_candidate_id TEXT NOT NULL DEFAULT '',
            category TEXT NOT NULL,
            field_key TEXT NOT NULL,
            field_name TEXT NOT NULL,
            value_type TEXT NOT NULL
                CHECK(value_type IN
                    ('text', 'number', 'money', 'percent', 'date', 'boolean', 'enum', 'json')),
            value_numeric REAL,
            value_text TEXT,
            unit TEXT NOT NULL DEFAULT '',
            currency TEXT NOT NULL DEFAULT '',
            report_period TEXT NOT NULL DEFAULT '',
            scope TEXT NOT NULL DEFAULT '',
            confidence REAL NOT NULL DEFAULT 0.5 CHECK(confidence >= 0 AND confidence <= 1),
            evidence_json TEXT NOT NULL DEFAULT '[]',
            metadata_json TEXT NOT NULL DEFAULT '{}',
            baseline_field_id TEXT,
            baseline_value REAL,
            absolute_deviation REAL,
            relative_deviation REAL,
            comparison_status TEXT NOT NULL,
            created_at TEXT NOT NULL,
            UNIQUE(event_id, source_candidate_id),
            FOREIGN KEY(event_id) REFERENCES investment_post_events(event_id),
            FOREIGN KEY(dataset_id) REFERENCES investment_tracking_targets(dataset_id),
            FOREIGN KEY(baseline_field_id) REFERENCES investment_baseline_fields(baseline_field_id)
        );

        CREATE TABLE IF NOT EXISTS investment_alert_rules (
            rule_id TEXT PRIMARY KEY,
            dataset_id TEXT NOT NULL,
            baseline_field_id TEXT NOT NULL,
            field_key TEXT NOT NULL,
            comparison_mode TEXT NOT NULL
                CHECK(comparison_mode IN
                    ('relative_drop', 'relative_rise', 'relative_abs',
                     'absolute_below', 'absolute_above')),
            threshold_numeric REAL NOT NULL,
            severity TEXT NOT NULL DEFAULT 'medium'
                CHECK(severity IN ('low', 'medium', 'high', 'critical')),
            active INTEGER NOT NULL DEFAULT 1 CHECK(active IN (0, 1)),
            created_by TEXT,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            UNIQUE(dataset_id, baseline_field_id),
            FOREIGN KEY(dataset_id) REFERENCES investment_tracking_targets(dataset_id),
            FOREIGN KEY(baseline_field_id) REFERENCES investment_baseline_fields(baseline_field_id)
        );

        CREATE TABLE IF NOT EXISTS investment_post_alerts (
            alert_id TEXT PRIMARY KEY,
            dataset_id TEXT NOT NULL,
            event_id TEXT NOT NULL,
            observation_id TEXT NOT NULL,
            rule_id TEXT NOT NULL,
            priority TEXT NOT NULL
                CHECK(priority IN ('low', 'medium', 'high', 'critical')),
            title TEXT NOT NULL,
            summary TEXT NOT NULL DEFAULT '',
            status TEXT NOT NULL DEFAULT 'new'
                CHECK(status IN ('new', 'acknowledged', 'dismissed', 'resolved')),
            dedupe_key TEXT NOT NULL,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            UNIQUE(dataset_id, dedupe_key),
            FOREIGN KEY(event_id) REFERENCES investment_post_events(event_id),
            FOREIGN KEY(observation_id)
                REFERENCES investment_post_observations(observation_id),
            FOREIGN KEY(rule_id) REFERENCES investment_alert_rules(rule_id)
        );

        CREATE TABLE IF NOT EXISTS investment_post_judgments (
            judgment_id TEXT PRIMARY KEY,
            dataset_id TEXT NOT NULL,
            event_id TEXT NOT NULL,
            decision TEXT NOT NULL
                CHECK(decision IN ('logic_holds', 'adjust_baseline', 'end_tracking')),
            note TEXT NOT NULL DEFAULT '',
            actor TEXT,
            replacement_observation_ids_json TEXT NOT NULL DEFAULT '[]',
            result_baseline_version_id TEXT,
            created_at TEXT NOT NULL,
            FOREIGN KEY(event_id) REFERENCES investment_post_events(event_id),
            FOREIGN KEY(dataset_id) REFERENCES investment_tracking_targets(dataset_id),
            FOREIGN KEY(result_baseline_version_id)
                REFERENCES investment_baseline_versions(baseline_version_id)
        );

        CREATE TABLE IF NOT EXISTS investment_daily_settings (
            dataset_id TEXT PRIMARY KEY,
            enabled INTEGER NOT NULL DEFAULT 0 CHECK(enabled IN (0, 1)),
            buy_cost REAL,
            position_quantity REAL,
            invested_amount REAL,
            target_price REAL,
            daily_change_threshold_pct REAL,
            cost_drawdown_threshold_pct REAL,
            max_drawdown_threshold_pct REAL,
            last_sync_attempt_at TEXT,
            last_sync_status TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            FOREIGN KEY(dataset_id) REFERENCES investment_tracking_targets(dataset_id)
        );

        CREATE TABLE IF NOT EXISTS investment_daily_snapshots (
            snapshot_id TEXT PRIMARY KEY,
            dataset_id TEXT NOT NULL,
            trade_date TEXT NOT NULL,
            source TEXT NOT NULL DEFAULT '',
            currency TEXT NOT NULL DEFAULT '',
            open REAL,
            high REAL,
            low REAL,
            close REAL NOT NULL,
            prev_close REAL,
            reported_change_pct REAL,
            change_pct REAL,
            volume REAL,
            amount REAL,
            market_cap REAL,
            buy_cost REAL,
            position_quantity REAL,
            invested_amount REAL,
            target_price REAL,
            daily_change_threshold_pct REAL,
            cost_drawdown_threshold_pct REAL,
            max_drawdown_threshold_pct REAL,
            unrealized_pnl REAL,
            position_return_pct REAL,
            target_gap_pct REAL,
            peak_close REAL,
            max_drawdown_pct REAL,
            status TEXT NOT NULL DEFAULT 'incomplete'
                CHECK(status IN ('incomplete', 'normal', 'target_reached', 'alert')),
            alerts_json TEXT NOT NULL DEFAULT '[]',
            provider_attempts_json TEXT NOT NULL DEFAULT '[]',
            raw_metadata_json TEXT NOT NULL DEFAULT '{}',
            synced_at TEXT NOT NULL,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            UNIQUE(dataset_id, trade_date),
            FOREIGN KEY(dataset_id) REFERENCES investment_tracking_targets(dataset_id)
        );

        CREATE INDEX IF NOT EXISTS ix_investment_candidates_dataset_status
            ON investment_field_candidates(dataset_id, status, category, field_key);
        CREATE INDEX IF NOT EXISTS ix_investment_baselines_dataset_version
            ON investment_baseline_versions(dataset_id, version_no DESC);
        CREATE INDEX IF NOT EXISTS ix_investment_baseline_fields_version
            ON investment_baseline_fields(baseline_version_id, sort_order);
        CREATE INDEX IF NOT EXISTS ix_investment_baseline_fields_candidate
            ON investment_baseline_fields(candidate_id);
        CREATE INDEX IF NOT EXISTS ix_investment_post_events_dataset_created
            ON investment_post_events(dataset_id, created_at DESC);
        CREATE INDEX IF NOT EXISTS ix_investment_post_events_dataset_status
            ON investment_post_events(dataset_id, status, updated_at DESC);
        CREATE INDEX IF NOT EXISTS ix_investment_post_observations_event
            ON investment_post_observations(dataset_id, event_id, category, field_key);
        CREATE INDEX IF NOT EXISTS ix_investment_post_observations_baseline
            ON investment_post_observations(dataset_id, baseline_field_id);
        CREATE INDEX IF NOT EXISTS ix_investment_alert_rules_dataset
            ON investment_alert_rules(dataset_id, baseline_field_id, active);
        CREATE INDEX IF NOT EXISTS ix_investment_post_alerts_dataset_status
            ON investment_post_alerts(dataset_id, status, created_at DESC);
        CREATE INDEX IF NOT EXISTS ix_investment_post_alerts_event
            ON investment_post_alerts(dataset_id, event_id, observation_id);
        CREATE INDEX IF NOT EXISTS ix_investment_post_judgments_event
            ON investment_post_judgments(dataset_id, event_id, created_at DESC);
        CREATE INDEX IF NOT EXISTS ix_investment_daily_snapshots_dataset_date
            ON investment_daily_snapshots(dataset_id, trade_date DESC);

        CREATE TRIGGER IF NOT EXISTS trg_investment_confirmed_baseline_no_update
        BEFORE UPDATE ON investment_baseline_versions
        WHEN OLD.status = 'confirmed'
        BEGIN
            SELECT RAISE(ABORT, 'confirmed investment baseline is immutable');
        END;

        CREATE TRIGGER IF NOT EXISTS trg_investment_confirmed_baseline_no_delete
        BEFORE DELETE ON investment_baseline_versions
        WHEN OLD.status = 'confirmed'
        BEGIN
            SELECT RAISE(ABORT, 'confirmed investment baseline is immutable');
        END;

        CREATE TRIGGER IF NOT EXISTS trg_investment_confirmed_field_no_insert
        BEFORE INSERT ON investment_baseline_fields
        WHEN EXISTS (
            SELECT 1 FROM investment_baseline_versions
            WHERE baseline_version_id = NEW.baseline_version_id AND status = 'confirmed'
        )
        BEGIN
            SELECT RAISE(ABORT, 'confirmed investment baseline fields are immutable');
        END;

        CREATE TRIGGER IF NOT EXISTS trg_investment_confirmed_field_no_update
        BEFORE UPDATE ON investment_baseline_fields
        WHEN EXISTS (
            SELECT 1 FROM investment_baseline_versions
            WHERE baseline_version_id = OLD.baseline_version_id AND status = 'confirmed'
        )
        BEGIN
            SELECT RAISE(ABORT, 'confirmed investment baseline fields are immutable');
        END;

        CREATE TRIGGER IF NOT EXISTS trg_investment_confirmed_field_no_reassign
        BEFORE UPDATE ON investment_baseline_fields
        WHEN EXISTS (
            SELECT 1 FROM investment_baseline_versions
            WHERE baseline_version_id = NEW.baseline_version_id AND status = 'confirmed'
        )
        BEGIN
            SELECT RAISE(ABORT, 'confirmed investment baseline fields are immutable');
        END;

        CREATE TRIGGER IF NOT EXISTS trg_investment_confirmed_field_no_delete
        BEFORE DELETE ON investment_baseline_fields
        WHEN EXISTS (
            SELECT 1 FROM investment_baseline_versions
            WHERE baseline_version_id = OLD.baseline_version_id AND status = 'confirmed'
        )
        BEGIN
            SELECT RAISE(ABORT, 'confirmed investment baseline fields are immutable');
        END;
        """
    )
    candidate_columns = {
        str(row[1]) for row in conn.execute("PRAGMA table_info(investment_field_candidates)")
    }
    if "manual_override" not in candidate_columns:
        conn.execute(
            "ALTER TABLE investment_field_candidates "
            "ADD COLUMN manual_override INTEGER NOT NULL DEFAULT 0 "
            "CHECK(manual_override IN (0, 1))"
        )
    if "manually_edited_at" not in candidate_columns:
        conn.execute("ALTER TABLE investment_field_candidates ADD COLUMN manually_edited_at TEXT")
    snapshot_columns = {
        str(row[1]) for row in conn.execute("PRAGMA table_info(investment_daily_snapshots)")
    }
    for column in (
        "daily_change_threshold_pct",
        "cost_drawdown_threshold_pct",
        "max_drawdown_threshold_pct",
    ):
        if column not in snapshot_columns:
            conn.execute(f"ALTER TABLE investment_daily_snapshots ADD COLUMN {column} REAL")
    # Repair Yahoo-style Shanghai suffixes that may have been persisted by
    # document classifiers before canonical market identity was available.
    conn.execute(
        """
        UPDATE investment_tracking_targets
        SET company_ticker=substr(trim(company_ticker), 1, 6) || '.SH',
            exchange=CASE
                WHEN upper(trim(exchange)) IN ('', 'SS', 'SSE') THEN 'SH'
                ELSE exchange
            END,
            market=CASE WHEN trim(market)='' THEN 'A股' ELSE market END,
            updated_at=CASE WHEN updated_at='' THEN created_at ELSE updated_at END
        WHERE length(trim(company_ticker))=9
          AND upper(substr(trim(company_ticker), 7))='.SS'
          AND substr(trim(company_ticker), 1, 6) NOT GLOB '*[^0-9]*'
        """
    )
    conn.commit()


def _clean_required(value: Any, field: str, *, max_length: int = 240) -> str:
    text = str(value or "").strip()
    if not text:
        raise ValueError(f"{field} is required")
    if len(text) > max_length:
        raise ValueError(f"{field} exceeds {max_length} characters")
    return text


def _clean_optional(value: Any, *, max_length: int = 240) -> str:
    text = str(value or "").strip()
    if len(text) > max_length:
        raise ValueError(f"value exceeds {max_length} characters")
    return text


def _validate_identifier(value: Any, field: str) -> str:
    text = _clean_required(value, field, max_length=160)
    if not _IDENTIFIER.fullmatch(text):
        raise ValueError(f"{field} contains unsupported characters")
    return text


def _validate_numeric(value: Any) -> float | None:
    if value in (None, ""):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError("value_numeric must be a finite number") from exc
    if not math.isfinite(number):
        raise ValueError("value_numeric must be a finite number")
    return number


def _validate_evidence(value: Any) -> list[dict[str, Any]]:
    if value is None:
        return []
    if not isinstance(value, list):
        raise ValueError("evidence must be a list")
    normalized: list[dict[str, Any]] = []
    for item in value:
        if not isinstance(item, dict):
            raise ValueError("each evidence item must be an object")
        page = item.get("page_number", item.get("page"))
        if page is not None:
            try:
                page = int(page)
            except (TypeError, ValueError) as exc:
                raise ValueError("evidence page must be an integer") from exc
            if page < 1:
                raise ValueError("evidence page must be at least 1")
        page_end = item.get("page_end")
        if page_end is not None:
            try:
                page_end = int(page_end)
            except (TypeError, ValueError) as exc:
                raise ValueError("evidence page_end must be an integer") from exc
            if page_end < 1 or (page is not None and page_end < page):
                raise ValueError("evidence page_end must not precede page_number")
        evidence_metadata = item.get("metadata") or {}
        if not isinstance(evidence_metadata, dict):
            raise ValueError("evidence metadata must be an object")
        normalized.append(
            {
                "evidence_id": _clean_optional(item.get("evidence_id"), max_length=200),
                "evidence_type": _clean_optional(item.get("evidence_type"), max_length=80),
                "document_id": _clean_optional(item.get("document_id"), max_length=200),
                "document_name": _clean_optional(item.get("document_name"), max_length=500),
                "page_number": page,
                "page_end": page_end,
                "sheet_name": _clean_optional(
                    item.get("sheet_name", item.get("sheet")), max_length=200
                ),
                "cell_range": _clean_optional(
                    item.get("cell_range", item.get("cell_ref", item.get("cell"))),
                    max_length=80,
                ),
                "source_text": _clean_optional(item.get("source_text"), max_length=20_000),
                "source_ref": _clean_optional(item.get("source_ref"), max_length=500),
                "content_type": _clean_optional(item.get("content_type"), max_length=100),
                "document_date": _clean_optional(item.get("document_date"), max_length=80),
                "metadata": evidence_metadata,
            }
        )
    return normalized


def _target_payload(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "dataset_id": str(row["dataset_id"]),
        "company_name": str(row["company_name"]),
        "company_ticker": str(row["company_ticker"]),
        "market": str(row["market"]),
        "exchange": str(row["exchange"]),
        "currency": str(row["currency"]),
        "tracking_status": str(row["tracking_status"]),
        "current_baseline_version_id": row["current_baseline_version_id"],
        "metadata": _decode(row["metadata_json"], {}),
        "created_at": str(row["created_at"]),
        "updated_at": str(row["updated_at"]),
    }


def _ticker_identity(ticker: Any, exchange: Any = "") -> str:
    normalized = re.sub(r"\s+", "", str(ticker or "").upper())
    normalized = normalized.replace("_", ".").replace("-", ".")
    normalized_exchange = str(exchange or "").strip().upper()
    suffixes = {"SH", "SS", "SZ", "BJ", "HK"}
    parts = normalized.rsplit(".", 1)
    if len(parts) == 2 and parts[1] in suffixes:
        symbol, suffix = parts
    else:
        symbol = normalized
        suffix = normalized_exchange if normalized_exchange in suffixes else ""
    if suffix == "SS":
        suffix = "SH"
    if suffix == "HK" and symbol.isdigit():
        symbol = symbol.zfill(5)
    return f"{symbol}.{suffix}" if suffix else symbol


def put_target(
    collection_db: Path,
    dataset_id: str,
    target: dict[str, Any],
) -> dict[str, Any]:
    """Create or replace the mutable identity record for one tracked security."""

    company_name = _clean_required(target.get("company_name"), "company_name")
    company_ticker = _clean_required(
        target.get("company_ticker"), "company_ticker", max_length=40
    ).upper()
    if re.fullmatch(r"\d{6}\.SS", company_ticker):
        company_ticker = f"{company_ticker[:6]}.SH"
    market = _clean_optional(target.get("market"), max_length=80)
    exchange = _clean_optional(target.get("exchange"), max_length=80)
    currency = _clean_optional(target.get("currency") or "CNY", max_length=12).upper()
    status = str(target.get("tracking_status") or "active").strip().lower()
    if status not in TARGET_STATUSES:
        raise ValueError("unsupported tracking_status")
    metadata = target.get("metadata") or {}
    if not isinstance(metadata, dict):
        raise ValueError("metadata must be an object")
    now = _now_iso()
    with _connect(collection_db) as conn:
        ensure_investment_tracking_schema(conn)
        conn.execute("BEGIN IMMEDIATE")
        existing = conn.execute(
            "SELECT * FROM investment_tracking_targets WHERE dataset_id=?", (dataset_id,)
        ).fetchone()
        if existing is not None:
            has_daily_snapshots = conn.execute(
                """
                SELECT 1 FROM investment_daily_snapshots
                WHERE dataset_id=? LIMIT 1
                """,
                (dataset_id,),
            ).fetchone()
            old_identity = _ticker_identity(existing["company_ticker"], existing["exchange"])
            new_identity = _ticker_identity(company_ticker, exchange or existing["exchange"])
            if has_daily_snapshots is not None and old_identity != new_identity:
                raise InvestmentTrackingConflictError(
                    "security code cannot change after daily snapshots exist"
                )
        conn.execute(
            """
            INSERT INTO investment_tracking_targets
                (dataset_id, company_name, company_ticker, market, exchange, currency,
                 tracking_status, metadata_json, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(dataset_id) DO UPDATE SET
                company_name=excluded.company_name,
                company_ticker=excluded.company_ticker,
                market=excluded.market,
                exchange=excluded.exchange,
                currency=excluded.currency,
                tracking_status=excluded.tracking_status,
                metadata_json=excluded.metadata_json,
                updated_at=excluded.updated_at
            """,
            (
                dataset_id,
                company_name,
                company_ticker,
                market,
                exchange,
                currency,
                status,
                _json(metadata),
                now,
                now,
            ),
        )
        row = conn.execute(
            "SELECT * FROM investment_tracking_targets WHERE dataset_id=?", (dataset_id,)
        ).fetchone()
        conn.commit()
    assert row is not None
    payload = _target_payload(row)
    try:
        from omnigent.server import private_fund_valuation_tracking

        private_fund_valuation_tracking.sync_model_series_identity_from_investment_target(
            collection_db,
            dataset_id,
            actor="investment_tracking",
        )
    except Exception:
        _LOGGER.exception("failed to sync valuation identity for dataset=%s", dataset_id)
    try:
        from omnigent.server import private_fund_valuation_tracking

        private_fund_valuation_tracking.sync_investment_valuation_candidates(
            collection_db,
            dataset_id,
        )
    except Exception:
        _LOGGER.exception("failed to sync valuation candidates for dataset=%s", dataset_id)
    return payload


def get_target(collection_db: Path, dataset_id: str) -> dict[str, Any] | None:
    with _connect(collection_db) as conn:
        ensure_investment_tracking_schema(conn)
        row = conn.execute(
            "SELECT * FROM investment_tracking_targets WHERE dataset_id=?", (dataset_id,)
        ).fetchone()
    return _target_payload(row) if row is not None else None


def _normalize_candidate(candidate: dict[str, Any]) -> dict[str, Any]:
    category = _clean_required(candidate.get("category"), "category", max_length=100)
    field_key = _validate_identifier(candidate.get("field_key"), "field_key")
    field_name = _clean_required(candidate.get("field_name"), "field_name")
    value_type = str(candidate.get("value_type") or "").strip().lower()
    if value_type not in VALUE_TYPES:
        raise ValueError("unsupported value_type")
    value_numeric = _validate_numeric(candidate.get("value_numeric"))
    raw_text = candidate.get("value_text")
    value_text = None if raw_text is None else str(raw_text).strip()
    if value_numeric is None and not value_text:
        raise ValueError("a candidate requires value_numeric or value_text")
    status = str(candidate.get("status") or "pending_confirmation").strip().lower()
    if status not in CANDIDATE_STATUSES:
        raise ValueError("unsupported candidate status")
    confidence = _validate_numeric(candidate.get("confidence", 0.5))
    if confidence is None or not 0 <= confidence <= 1:
        raise ValueError("confidence must be between 0 and 1")
    evidence = _validate_evidence(candidate.get("evidence"))
    metadata = candidate.get("metadata") or {}
    if not isinstance(metadata, dict):
        raise ValueError("metadata must be an object")
    return {
        "category": category,
        "field_key": field_key,
        "field_name": field_name,
        "value_type": value_type,
        "value_numeric": value_numeric,
        "value_text": value_text,
        "unit": _clean_optional(candidate.get("unit"), max_length=80),
        "currency": _clean_optional(candidate.get("currency"), max_length=12).upper(),
        "report_period": _clean_optional(candidate.get("report_period"), max_length=80),
        "scope": _clean_optional(candidate.get("scope"), max_length=160),
        "status": status,
        "confidence": confidence,
        "evidence": evidence,
        "metadata": metadata,
    }


def _generated_candidate_id(dataset_id: str, candidate: dict[str, Any]) -> str:
    evidence_identity = sorted(
        (
            {
                "evidence_id": item.get("evidence_id"),
                "document_id": item.get("document_id"),
                "page_number": item.get("page_number"),
                "sheet_name": item.get("sheet_name"),
                "cell_range": item.get("cell_range"),
            }
            for item in candidate["evidence"]
        ),
        key=_json,
    )
    identity: dict[str, Any] = {
        "dataset_id": dataset_id,
        "category": candidate["category"],
        "field_key": candidate["field_key"],
        "report_period": candidate["report_period"],
        "scope": candidate["scope"],
        "evidence": evidence_identity,
    }
    has_evidence_identity = any(
        any(value not in (None, "") for value in item.values()) for item in evidence_identity
    )
    if not has_evidence_identity:
        identity["value_numeric"] = candidate["value_numeric"]
        identity["value_text"] = candidate["value_text"]
    return f"ifc_{_digest(_json(identity))}"


def _candidate_payload(
    conn: sqlite3.Connection,
    row: sqlite3.Row,
    *,
    included_baseline_version_ids: list[str] | None = None,
) -> dict[str, Any]:
    if included_baseline_version_ids is None:
        included_rows = conn.execute(
            """
            SELECT f.baseline_version_id
            FROM investment_baseline_fields f
            JOIN investment_baseline_versions v
              ON v.baseline_version_id=f.baseline_version_id
            WHERE f.candidate_id=? AND v.status='confirmed'
            ORDER BY v.version_no
            """,
            (row["candidate_id"],),
        ).fetchall()
        baseline_ids = [str(item["baseline_version_id"]) for item in included_rows]
    else:
        baseline_ids = included_baseline_version_ids
    return {
        "candidate_id": str(row["candidate_id"]),
        "dataset_id": str(row["dataset_id"]),
        "category": str(row["category"]),
        "field_key": str(row["field_key"]),
        "field_name": str(row["field_name"]),
        "value_type": str(row["value_type"]),
        "value_numeric": row["value_numeric"],
        "value_text": row["value_text"],
        "unit": str(row["unit"]),
        "currency": str(row["currency"]),
        "report_period": str(row["report_period"]),
        "scope": str(row["scope"]),
        "status": str(row["status"]),
        "confidence": float(row["confidence"]),
        "evidence": _decode(row["evidence_json"], []),
        "metadata": _decode(row["metadata_json"], {}),
        "review_note": str(row["review_note"]),
        "manual_override": bool(row["manual_override"]),
        "manually_edited_at": row["manually_edited_at"],
        "decided_by": row["decided_by"],
        "decided_at": row["decided_at"],
        "included": bool(baseline_ids),
        "included_baseline_version_ids": baseline_ids,
        "created_at": str(row["created_at"]),
        "updated_at": str(row["updated_at"]),
    }


def _require_target(conn: sqlite3.Connection, dataset_id: str) -> sqlite3.Row:
    row = conn.execute(
        "SELECT * FROM investment_tracking_targets WHERE dataset_id=?", (dataset_id,)
    ).fetchone()
    if row is None:
        raise InvestmentTrackingNotFoundError("investment tracking target not found")
    return row


def _can_refresh_protected_valuation_provenance(
    existing: sqlite3.Row,
    candidate: dict[str, Any],
) -> bool:
    """Allow a same-value model projection to refresh evidence without changing a review."""

    existing_metadata = _decode(existing["metadata_json"], {})
    candidate_metadata = candidate["metadata"]
    if not isinstance(existing_metadata, dict) or not isinstance(candidate_metadata, dict):
        return False
    existing_owned = (
        str(existing_metadata.get("candidate_owner") or "") == "valuation_model"
        or str(existing_metadata.get("extraction_method") or "")
        == "valuation_model_deterministic"
    )
    candidate_owned = (
        str(candidate_metadata.get("candidate_owner") or "") == "valuation_model"
        and str(candidate_metadata.get("extraction_method") or "")
        == "valuation_model_deterministic"
    )
    if not existing_owned or not candidate_owned:
        return False
    existing_numeric = _validate_numeric(existing["value_numeric"])
    candidate_numeric = candidate["value_numeric"]
    if existing_numeric is not None or candidate_numeric is not None:
        if existing_numeric is None or candidate_numeric is None:
            return False
        same_value = math.isclose(
            existing_numeric,
            candidate_numeric,
            rel_tol=1e-12,
            abs_tol=1e-12,
        )
    else:
        same_value = str(existing["value_text"] or "").strip() == str(
            candidate["value_text"] or ""
        ).strip()
    return bool(
        same_value
        and str(existing["unit"] or "").strip().casefold()
        == str(candidate["unit"] or "").strip().casefold()
        and str(existing["currency"] or "").strip().casefold()
        == str(candidate["currency"] or "").strip().casefold()
    )


def upsert_candidates(
    collection_db: Path,
    dataset_id: str,
    candidates: list[dict[str, Any]],
    *,
    actor: str = "",
    replace_unreviewed: bool = False,
) -> list[dict[str, Any]]:
    """Idempotently insert parser candidates without resetting human decisions.

    A full parser refresh may remove stale, untouched document-parser candidates.
    Human-edited, reviewed, baseline-backed, and independently managed valuation-model
    candidates are always preserved.
    """

    if not candidates and not replace_unreviewed:
        raise ValueError("at least one candidate is required")
    normalized = [_normalize_candidate(candidate) for candidate in candidates]
    now = _now_iso()
    result_ids: list[str] = []
    with _connect(collection_db) as conn:
        ensure_investment_tracking_schema(conn)
        conn.execute("BEGIN IMMEDIATE")
        _require_target(conn, dataset_id)
        for raw, candidate in zip(candidates, normalized, strict=True):
            supplied_id = raw.get("candidate_id")
            candidate_id = (
                _validate_identifier(supplied_id, "candidate_id")
                if supplied_id
                else _generated_candidate_id(dataset_id, candidate)
            )
            existing = conn.execute(
                """
                SELECT candidate.*,
                       EXISTS (
                           SELECT 1
                           FROM investment_baseline_fields baseline_field
                           WHERE baseline_field.candidate_id=candidate.candidate_id
                       ) AS baseline_backed
                FROM investment_field_candidates candidate
                WHERE candidate.candidate_id=?
                """,
                (candidate_id,),
            ).fetchone()
            if existing is not None and str(existing["dataset_id"]) != dataset_id:
                raise InvestmentTrackingConflictError(
                    "candidate_id already belongs to another dataset"
                )
            # A parser retry must never overwrite a value or evidence that a
            # person has already reviewed.  Further changes go through
            # ``update_candidate`` so they remain an explicit user action.
            if existing is not None and (
                str(existing["status"]) != "pending_confirmation"
                or bool(existing["manual_override"])
                or bool(existing["baseline_backed"])
            ):
                refresh_valuation_provenance = (
                    not bool(existing["manual_override"])
                    and _can_refresh_protected_valuation_provenance(existing, candidate)
                )
                # A parser-owned display label can still be localized after a
                # review decision. A label edited by a person remains protected.
                if refresh_valuation_provenance:
                    conn.execute(
                        """
                        UPDATE investment_field_candidates
                        SET field_name=?, report_period=?, evidence_json=?,
                            metadata_json=?, updated_at=?
                        WHERE candidate_id=?
                        """,
                        (
                            candidate["field_name"],
                            candidate["report_period"],
                            _json(candidate["evidence"]),
                            _json(candidate["metadata"]),
                            now,
                            candidate_id,
                        ),
                    )
                elif (
                    not bool(existing["manual_override"])
                    and str(existing["field_name"]) != candidate["field_name"]
                ):
                    conn.execute(
                        """
                        UPDATE investment_field_candidates
                        SET field_name=?, updated_at=?
                        WHERE candidate_id=?
                        """,
                        (candidate["field_name"], now, candidate_id),
                    )
                result_ids.append(candidate_id)
                continue
            status = candidate["status"]
            decided_by: str | None = (actor or None) if status != "pending_confirmation" else None
            decided_at: str | None = now if status != "pending_confirmation" else None
            conn.execute(
                """
                INSERT INTO investment_field_candidates
                    (candidate_id, dataset_id, category, field_key, field_name,
                     value_type, value_numeric, value_text, unit, currency,
                     report_period, scope, status, confidence, evidence_json,
                     metadata_json, review_note, decided_by, decided_at,
                     created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, '', ?, ?, ?, ?)
                ON CONFLICT(candidate_id) DO UPDATE SET
                    category=excluded.category,
                    field_key=excluded.field_key,
                    field_name=excluded.field_name,
                    value_type=excluded.value_type,
                    value_numeric=excluded.value_numeric,
                    value_text=excluded.value_text,
                    unit=excluded.unit,
                    currency=excluded.currency,
                    report_period=excluded.report_period,
                    scope=excluded.scope,
                    status=excluded.status,
                    confidence=excluded.confidence,
                    evidence_json=excluded.evidence_json,
                    metadata_json=excluded.metadata_json,
                    decided_by=excluded.decided_by,
                    decided_at=excluded.decided_at,
                    updated_at=excluded.updated_at
                """,
                (
                    candidate_id,
                    dataset_id,
                    candidate["category"],
                    candidate["field_key"],
                    candidate["field_name"],
                    candidate["value_type"],
                    candidate["value_numeric"],
                    candidate["value_text"],
                    candidate["unit"],
                    candidate["currency"],
                    candidate["report_period"],
                    candidate["scope"],
                    status,
                    candidate["confidence"],
                    _json(candidate["evidence"]),
                    _json(candidate["metadata"]),
                    decided_by,
                    decided_at,
                    now,
                    now,
                ),
            )
            result_ids.append(candidate_id)
        if replace_unreviewed:
            conn.execute(
                """
                CREATE TEMP TABLE active_investment_candidates (
                    candidate_id TEXT PRIMARY KEY
                )
                """
            )
            conn.executemany(
                "INSERT OR IGNORE INTO active_investment_candidates(candidate_id) VALUES (?)",
                ((candidate_id,) for candidate_id in result_ids),
            )
            conn.execute(
                """
                DELETE FROM investment_field_candidates
                WHERE dataset_id=?
                  AND status='pending_confirmation'
                  AND manual_override=0
                  AND review_note=''
                  AND NOT (
                      COALESCE(json_extract(metadata_json, '$.candidate_owner'), '')
                          = 'valuation_model'
                      OR COALESCE(
                          json_extract(metadata_json, '$.extraction_method'), ''
                      ) = 'valuation_model_deterministic'
                  )
                  AND NOT EXISTS (
                      SELECT 1
                      FROM investment_baseline_fields baseline_field
                      WHERE baseline_field.candidate_id=investment_field_candidates.candidate_id
                  )
                  AND NOT EXISTS (
                      SELECT 1
                      FROM active_investment_candidates active
                      WHERE active.candidate_id=investment_field_candidates.candidate_id
                  )
                """,
                (dataset_id,),
            )
        rows = [
            conn.execute(
                "SELECT * FROM investment_field_candidates WHERE candidate_id=?",
                (candidate_id,),
            ).fetchone()
            for candidate_id in result_ids
        ]
        conn.commit()
        return [_candidate_payload(conn, row) for row in rows if row is not None]


def list_candidates(
    collection_db: Path,
    dataset_id: str,
    *,
    status: str | None = None,
    category: str | None = None,
) -> list[dict[str, Any]]:
    if status is not None and status not in CANDIDATE_STATUSES:
        raise ValueError("unsupported candidate status")
    with _connect(collection_db) as conn:
        ensure_investment_tracking_schema(conn)
        target = conn.execute(
            "SELECT 1 FROM investment_tracking_targets WHERE dataset_id=?", (dataset_id,)
        ).fetchone()
        if target is None:
            return []
        sql = "SELECT * FROM investment_field_candidates WHERE dataset_id=?"
        params: list[Any] = [dataset_id]
        if status:
            sql += " AND status=?"
            params.append(status)
        if category:
            sql += " AND category=?"
            params.append(category)
        sql += " ORDER BY category, field_key, report_period, created_at, candidate_id"
        rows = conn.execute(sql, params).fetchall()
        return [_candidate_payload(conn, row) for row in rows]


def list_decision_candidates(
    collection_db: Path,
    dataset_id: str,
) -> list[dict[str, Any]]:
    """Return one decision-ready candidate for each supported pre-investment category.

    Raw extraction candidates remain untouched. The valuation slot always prefers
    the canonical target price so a confirmed secondary assumption (for example,
    equity risk premium) cannot hide a newly extracted target. Other categories
    continue to favor the current baseline and explicit review signals before
    canonical field priority, confidence, and semantic report-period recency.
    Candidate payloads are hydrated with one batch baseline lookup rather than one
    query per selected row.
    """

    category_placeholders = ", ".join("?" for _ in DECISION_CANDIDATE_CATEGORIES)
    with _connect(collection_db) as conn:
        ensure_investment_tracking_schema(conn)
        conn.create_function(
            "investment_decision_field_priority",
            3,
            _decision_field_priority,
            deterministic=True,
        )
        conn.create_function(
            "investment_decision_report_period_rank",
            1,
            _decision_report_period_rank,
            deterministic=True,
        )
        rows = conn.execute(
            f"""
            WITH ranked AS (
                SELECT candidate.*,
                       CASE candidate.category
                           WHEN 'investment_logic' THEN 0
                           WHEN 'financial_metric' THEN 1
                           WHEN 'valuation_assumption' THEN 2
                           WHEN 'risk' THEN 3
                           WHEN 'invalidation_condition' THEN 4
                       END AS decision_category_order,
                       ROW_NUMBER() OVER (
                           PARTITION BY candidate.category
                           ORDER BY
                               CASE WHEN candidate.category='valuation_assumption'
                                   THEN investment_decision_field_priority(
                                       candidate.category,
                                       candidate.field_key,
                                       candidate.field_name
                                   )
                                   ELSE 0
                               END ASC,
                               CASE WHEN current_field.candidate_id IS NULL
                                   THEN 0 ELSE 1 END DESC,
                               CASE WHEN candidate.status='verified'
                                   THEN 1 ELSE 0 END DESC,
                               CASE WHEN candidate.manual_override=1
                                          OR TRIM(candidate.review_note)<>''
                                          OR candidate.decided_at IS NOT NULL
                                   THEN 1 ELSE 0 END DESC,
                               investment_decision_field_priority(
                                   candidate.category,
                                   candidate.field_key,
                                   candidate.field_name
                               ) ASC,
                               candidate.confidence DESC,
                               CASE WHEN TRIM(candidate.report_period)=''
                                   THEN 0 ELSE 1 END DESC,
                               investment_decision_report_period_rank(
                                   candidate.report_period
                               ) DESC,
                               candidate.updated_at DESC,
                               candidate.candidate_id ASC
                       ) AS decision_rank
                FROM investment_field_candidates candidate
                LEFT JOIN investment_tracking_targets target
                  ON target.dataset_id=candidate.dataset_id
                LEFT JOIN investment_baseline_fields current_field
                  ON current_field.baseline_version_id=target.current_baseline_version_id
                 AND current_field.candidate_id=candidate.candidate_id
                WHERE candidate.dataset_id=?
                  AND candidate.status<>'rejected'
                  AND candidate.category IN ({category_placeholders})
            )
            SELECT *
            FROM ranked
            WHERE decision_rank=1
            ORDER BY decision_category_order
            """,
            (dataset_id, *DECISION_CANDIDATE_CATEGORIES),
        ).fetchall()
        included_rows = conn.execute(
            """
            SELECT field.candidate_id, field.baseline_version_id
            FROM investment_baseline_fields field
            JOIN investment_baseline_versions version
              ON version.baseline_version_id=field.baseline_version_id
            JOIN investment_field_candidates candidate
              ON candidate.candidate_id=field.candidate_id
            WHERE candidate.dataset_id=?
              AND version.dataset_id=?
              AND version.status='confirmed'
            ORDER BY version.version_no
            """,
            (dataset_id, dataset_id),
        ).fetchall()
        baseline_ids_by_candidate: dict[str, list[str]] = {}
        for included_row in included_rows:
            baseline_ids_by_candidate.setdefault(str(included_row["candidate_id"]), []).append(
                str(included_row["baseline_version_id"])
            )
        return [
            _candidate_payload(
                conn,
                row,
                included_baseline_version_ids=baseline_ids_by_candidate.get(
                    str(row["candidate_id"]), []
                ),
            )
            for row in rows
        ]


def update_candidate(
    collection_db: Path,
    dataset_id: str,
    candidate_id: str,
    changes: dict[str, Any],
    *,
    actor: str = "",
) -> dict[str, Any]:
    """Edit a candidate or apply one of its explicit review decisions."""

    allowed = {
        "category",
        "field_key",
        "field_name",
        "value_type",
        "value_numeric",
        "value_text",
        "unit",
        "currency",
        "report_period",
        "scope",
        "status",
        "confidence",
        "evidence",
        "metadata",
        "review_note",
    }
    unexpected = set(changes) - allowed
    if unexpected:
        raise ValueError(f"unsupported candidate fields: {', '.join(sorted(unexpected))}")
    if not changes:
        raise ValueError("at least one candidate change is required")
    now = _now_iso()
    with _connect(collection_db) as conn:
        ensure_investment_tracking_schema(conn)
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute(
            """
            SELECT * FROM investment_field_candidates
            WHERE dataset_id=? AND candidate_id=?
            """,
            (dataset_id, candidate_id),
        ).fetchone()
        if row is None:
            raise InvestmentTrackingNotFoundError("investment field candidate not found")
        merged = {
            "category": row["category"],
            "field_key": row["field_key"],
            "field_name": row["field_name"],
            "value_type": row["value_type"],
            "value_numeric": row["value_numeric"],
            "value_text": row["value_text"],
            "unit": row["unit"],
            "currency": row["currency"],
            "report_period": row["report_period"],
            "scope": row["scope"],
            "status": row["status"],
            "confidence": row["confidence"],
            "evidence": _decode(row["evidence_json"], []),
            "metadata": _decode(row["metadata_json"], {}),
        }
        merged.update({key: value for key, value in changes.items() if key != "review_note"})
        if "value_numeric" in changes and "value_text" in changes:
            if merged.get("value_numeric") is not None:
                merged["value_text"] = None
            elif str(merged.get("value_text") or "").strip():
                merged["value_numeric"] = None
        elif "value_numeric" in changes:
            merged["value_text"] = None
        elif "value_text" in changes:
            merged["value_numeric"] = None
        normalized = _normalize_candidate(merged)
        status = normalized["status"]
        decided_by = (actor or None) if status != "pending_confirmation" else None
        decided_at = now if status != "pending_confirmation" else None
        review_note = str(changes.get("review_note", row["review_note"] or "")).strip()
        manual_fields = allowed - {"status", "review_note"}
        manually_changed = bool(manual_fields.intersection(changes))
        manual_override = bool(row["manual_override"]) or manually_changed
        manually_edited_at = now if manually_changed else row["manually_edited_at"]
        conn.execute(
            """
            UPDATE investment_field_candidates
            SET category=?, field_key=?, field_name=?, value_type=?, value_numeric=?,
                value_text=?, unit=?, currency=?, report_period=?, scope=?, status=?,
                confidence=?, evidence_json=?, metadata_json=?, review_note=?,
                manual_override=?, manually_edited_at=?, decided_by=?, decided_at=?, updated_at=?
            WHERE dataset_id=? AND candidate_id=?
            """,
            (
                normalized["category"],
                normalized["field_key"],
                normalized["field_name"],
                normalized["value_type"],
                normalized["value_numeric"],
                normalized["value_text"],
                normalized["unit"],
                normalized["currency"],
                normalized["report_period"],
                normalized["scope"],
                status,
                normalized["confidence"],
                _json(normalized["evidence"]),
                _json(normalized["metadata"]),
                review_note,
                1 if manual_override else 0,
                manually_edited_at,
                decided_by,
                decided_at,
                now,
                dataset_id,
                candidate_id,
            ),
        )
        updated = conn.execute(
            "SELECT * FROM investment_field_candidates WHERE candidate_id=?",
            (candidate_id,),
        ).fetchone()
        conn.commit()
        assert updated is not None
        return _candidate_payload(conn, updated)


def _baseline_field_snapshot(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "candidate_id": str(row["candidate_id"]),
        "category": str(row["category"]),
        "field_key": str(row["field_key"]),
        "field_name": str(row["field_name"]),
        "value_type": str(row["value_type"]),
        "value_numeric": row["value_numeric"],
        "value_text": row["value_text"],
        "unit": str(row["unit"]),
        "currency": str(row["currency"]),
        "report_period": str(row["report_period"]),
        "scope": str(row["scope"]),
        "confidence": float(row["confidence"]),
        "evidence": _decode(row["evidence_json"], []),
        "metadata": _decode(row["metadata_json"], {}),
    }


def _baseline_payload(conn: sqlite3.Connection, row: sqlite3.Row) -> dict[str, Any]:
    fields = conn.execute(
        """
        SELECT * FROM investment_baseline_fields
        WHERE baseline_version_id=? ORDER BY sort_order, baseline_field_id
        """,
        (row["baseline_version_id"],),
    ).fetchall()
    return {
        "baseline_version_id": str(row["baseline_version_id"]),
        "dataset_id": str(row["dataset_id"]),
        "version_no": int(row["version_no"]),
        "status": str(row["status"]),
        "target_snapshot": _decode(row["target_snapshot_json"], {}),
        "field_count": int(row["field_count"]),
        "content_hash": str(row["content_hash"]),
        "confirmation_note": str(row["confirmation_note"]),
        "confirmed_by": row["confirmed_by"],
        "confirmed_at": row["confirmed_at"],
        "created_at": str(row["created_at"]),
        "fields": [
            {
                "baseline_field_id": str(field["baseline_field_id"]),
                **_baseline_field_snapshot(field),
            }
            for field in fields
        ],
    }


def _select_baseline_candidates(
    conn: sqlite3.Connection,
    dataset_id: str,
    candidate_ids: list[str] | None,
    *,
    preserve_order: bool = False,
) -> list[sqlite3.Row]:
    selected_ids = list(
        dict.fromkeys(_validate_identifier(item, "candidate_id") for item in candidate_ids or [])
    )
    if selected_ids:
        placeholders = ",".join("?" for _ in selected_ids)
        rows = conn.execute(
            f"""
            SELECT * FROM investment_field_candidates
            WHERE dataset_id=? AND candidate_id IN ({placeholders})
            """,
            [dataset_id, *selected_ids],
        ).fetchall()
        found = {str(row["candidate_id"]) for row in rows}
        missing = [candidate_id for candidate_id in selected_ids if candidate_id not in found]
        if missing:
            raise InvestmentTrackingNotFoundError(
                f"investment field candidate not found: {missing[0]}"
            )
    else:
        rows = conn.execute(
            """
            SELECT * FROM investment_field_candidates
            WHERE dataset_id=? AND status='verified'
            """,
            (dataset_id,),
        ).fetchall()
    if not rows:
        raise InvestmentTrackingConflictError("no verified candidates were selected")
    unverified = [str(row["candidate_id"]) for row in rows if row["status"] != "verified"]
    if unverified:
        raise InvestmentTrackingConflictError(
            f"candidate must be verified before confirmation: {unverified[0]}"
        )
    if preserve_order and selected_ids:
        rows_by_id = {str(row["candidate_id"]): row for row in rows}
        rows = [rows_by_id[candidate_id] for candidate_id in selected_ids]
    else:
        rows = sorted(
            rows,
            key=lambda row: (
                str(row["category"]),
                str(row["field_key"]),
                str(row["report_period"]),
                str(row["scope"]),
                str(row["candidate_id"]),
            ),
        )
    identities: dict[tuple[str, str, str, str], str] = {}
    for row in rows:
        identity = (
            str(row["category"]),
            str(row["field_key"]),
            str(row["report_period"]),
            str(row["scope"]),
        )
        if identity in identities:
            raise InvestmentTrackingConflictError(
                "multiple verified candidates exist for the same field and period; "
                "reject the obsolete candidate before confirming"
            )
        identities[identity] = str(row["candidate_id"])
    return rows


def _confirm_baseline_in_transaction(
    conn: sqlite3.Connection,
    dataset_id: str,
    *,
    candidate_ids: list[str] | None = None,
    confirmed_by: str = "",
    confirmation_note: str = "",
    now: str | None = None,
    preserve_candidate_order: bool = False,
) -> dict[str, Any]:
    timestamp = now or _now_iso()
    note = str(confirmation_note or "").strip()
    target = _require_target(conn, dataset_id)
    candidates = _select_baseline_candidates(
        conn,
        dataset_id,
        candidate_ids,
        preserve_order=preserve_candidate_order,
    )
    target_snapshot = {
        key: _target_payload(target)[key]
        for key in (
            "dataset_id",
            "company_name",
            "company_ticker",
            "market",
            "exchange",
            "currency",
            "tracking_status",
            "metadata",
        )
    }
    field_snapshots = [_baseline_field_snapshot(row) for row in candidates]
    content_hash = hashlib.sha256(
        _json(
            {
                "target": target_snapshot,
                "fields": field_snapshots,
                "confirmation_note": note,
            }
        ).encode("utf-8")
    ).hexdigest()
    current_id = str(target["current_baseline_version_id"] or "")
    if current_id:
        current = conn.execute(
            """
            SELECT * FROM investment_baseline_versions
            WHERE dataset_id=? AND baseline_version_id=? AND status='confirmed'
            """,
            (dataset_id, current_id),
        ).fetchone()
        if current is not None and str(current["content_hash"]) == content_hash:
            return _baseline_payload(conn, current)
    version_no = int(
        conn.execute(
            """
            SELECT COALESCE(MAX(version_no), 0) + 1
            FROM investment_baseline_versions WHERE dataset_id=?
            """,
            (dataset_id,),
        ).fetchone()[0]
    )
    baseline_version_id = f"ibv_{_digest(dataset_id, version_no, content_hash)}"
    conn.execute(
        """
        INSERT INTO investment_baseline_versions
            (baseline_version_id, dataset_id, version_no, status,
             target_snapshot_json, field_count, content_hash, confirmation_note,
             confirmed_by, confirmed_at, created_at)
        VALUES (?, ?, ?, 'building', ?, ?, ?, ?, ?, NULL, ?)
        """,
        (
            baseline_version_id,
            dataset_id,
            version_no,
            _json(target_snapshot),
            len(candidates),
            content_hash,
            note,
            confirmed_by or None,
            timestamp,
        ),
    )
    for index, row in enumerate(candidates):
        conn.execute(
            """
            INSERT INTO investment_baseline_fields
                (baseline_field_id, baseline_version_id, candidate_id, sort_order,
                 category, field_key, field_name, value_type, value_numeric,
                 value_text, unit, currency, report_period, scope, confidence,
                 evidence_json, metadata_json, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                f"ibf_{_digest(baseline_version_id, row['candidate_id'])}",
                baseline_version_id,
                row["candidate_id"],
                index,
                row["category"],
                row["field_key"],
                row["field_name"],
                row["value_type"],
                row["value_numeric"],
                row["value_text"],
                row["unit"],
                row["currency"],
                row["report_period"],
                row["scope"],
                row["confidence"],
                row["evidence_json"],
                row["metadata_json"],
                timestamp,
            ),
        )
    conn.execute(
        """
        UPDATE investment_baseline_versions
        SET status='confirmed', confirmed_at=?
        WHERE baseline_version_id=? AND status='building'
        """,
        (timestamp, baseline_version_id),
    )
    conn.execute(
        """
        UPDATE investment_tracking_targets
        SET current_baseline_version_id=?, updated_at=? WHERE dataset_id=?
        """,
        (baseline_version_id, timestamp, dataset_id),
    )
    baseline = conn.execute(
        "SELECT * FROM investment_baseline_versions WHERE baseline_version_id=?",
        (baseline_version_id,),
    ).fetchone()
    assert baseline is not None
    return _baseline_payload(conn, baseline)


def confirm_baseline(
    collection_db: Path,
    dataset_id: str,
    *,
    candidate_ids: list[str] | None = None,
    confirmed_by: str = "",
    confirmation_note: str = "",
) -> dict[str, Any]:
    """Atomically freeze selected verified candidates as the current baseline."""

    with _connect(collection_db) as conn:
        ensure_investment_tracking_schema(conn)
        conn.execute("BEGIN IMMEDIATE")
        baseline = _confirm_baseline_in_transaction(
            conn,
            dataset_id,
            candidate_ids=candidate_ids,
            confirmed_by=confirmed_by,
            confirmation_note=confirmation_note,
        )
        conn.commit()
        return baseline


def get_current_baseline(collection_db: Path, dataset_id: str) -> dict[str, Any] | None:
    with _connect(collection_db) as conn:
        ensure_investment_tracking_schema(conn)
        target = conn.execute(
            "SELECT * FROM investment_tracking_targets WHERE dataset_id=?", (dataset_id,)
        ).fetchone()
        if target is None:
            return None
        current_id = str(target["current_baseline_version_id"] or "")
        if not current_id:
            return None
        row = conn.execute(
            """
            SELECT * FROM investment_baseline_versions
            WHERE dataset_id=? AND baseline_version_id=? AND status='confirmed'
            """,
            (dataset_id, current_id),
        ).fetchone()
        return _baseline_payload(conn, row) if row is not None else None


def list_baselines(collection_db: Path, dataset_id: str) -> list[dict[str, Any]]:
    with _connect(collection_db) as conn:
        ensure_investment_tracking_schema(conn)
        target = conn.execute(
            "SELECT 1 FROM investment_tracking_targets WHERE dataset_id=?", (dataset_id,)
        ).fetchone()
        if target is None:
            return []
        rows = conn.execute(
            """
            SELECT * FROM investment_baseline_versions
            WHERE dataset_id=? AND status='confirmed'
            ORDER BY version_no DESC
            """,
            (dataset_id,),
        ).fetchall()
        return [_baseline_payload(conn, row) for row in rows]


def _table_columns(conn: sqlite3.Connection, table_name: str) -> set[str]:
    exists = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table_name,)
    ).fetchone()
    if exists is None:
        return set()
    return {str(row[1]) for row in conn.execute(f"PRAGMA table_info({table_name})")}


def _require_current_baseline(
    conn: sqlite3.Connection, dataset_id: str, *, allow_ended: bool = True
) -> tuple[sqlite3.Row, sqlite3.Row]:
    target = _require_target(conn, dataset_id)
    if not allow_ended and str(target["tracking_status"]) != "active":
        raise InvestmentTrackingConflictError("investment tracking target is not active")
    baseline_version_id = str(target["current_baseline_version_id"] or "")
    if not baseline_version_id:
        raise InvestmentTrackingConflictError(
            "confirm a pre-investment baseline before creating post-investment events"
        )
    baseline = conn.execute(
        """
        SELECT * FROM investment_baseline_versions
        WHERE dataset_id=? AND baseline_version_id=? AND status='confirmed'
        """,
        (dataset_id, baseline_version_id),
    ).fetchone()
    if baseline is None:
        raise InvestmentTrackingConflictError("current investment baseline is unavailable")
    return target, baseline


def _evidence_document_ids(value: Any) -> set[str]:
    result: set[str] = set()
    evidence = _decode(value, [])
    if not isinstance(evidence, list):
        return result
    for item in evidence:
        if not isinstance(item, dict):
            continue
        document_id = str(item.get("document_id") or "").strip()
        if document_id:
            result.add(document_id)
    return result


def list_unprocessed_post_document_ids(
    collection_db: Path,
    dataset_id: str,
    *,
    document_ids: list[str] | None = None,
) -> list[str]:
    """Return current documents that are neither baseline evidence nor post-event input."""

    requested = (
        list(
            dict.fromkeys(
                _validate_identifier(document_id, "document_id") for document_id in document_ids
            )
        )
        if document_ids is not None
        else None
    )
    with _connect(collection_db) as conn:
        ensure_investment_tracking_schema(conn)
        _require_current_baseline(conn, dataset_id)
        columns = _table_columns(conn, "documents")
        if not {"doc_id", "dataset_id"}.issubset(columns):
            return []
        predicates = ["dataset_id=?"]
        params: list[Any] = [dataset_id]
        if "is_current" in columns:
            predicates.append("COALESCE(is_current, 1)=1")
        if "lifecycle_state" in columns:
            predicates.append("COALESCE(lifecycle_state, 'active')='active'")
        if "status" in columns:
            predicates.append("status='indexed'")
        if "deleted_at" in columns:
            predicates.append("deleted_at IS NULL")
        if requested is not None:
            if not requested:
                return []
            placeholders = ",".join("?" for _ in requested)
            predicates.append(f"doc_id IN ({placeholders})")
            params.extend(requested)
        current_ids = [
            str(row["doc_id"])
            for row in conn.execute(
                f"SELECT doc_id FROM documents WHERE {' AND '.join(predicates)} ORDER BY doc_id",
                params,
            )
        ]
        if requested is not None:
            found = set(current_ids)
            missing = [document_id for document_id in requested if document_id not in found]
            if missing:
                raise InvestmentTrackingNotFoundError(
                    f"current investment document not found: {missing[0]}"
                )

        handled: set[str] = set()
        for row in conn.execute(
            """
            SELECT field.evidence_json
            FROM investment_baseline_fields field
            JOIN investment_baseline_versions version
              ON version.baseline_version_id=field.baseline_version_id
            WHERE version.dataset_id=? AND version.status='confirmed'
            """,
            (dataset_id,),
        ):
            handled.update(_evidence_document_ids(row["evidence_json"]))
        for row in conn.execute(
            "SELECT source_document_ids_json FROM investment_post_events WHERE dataset_id=?",
            (dataset_id,),
        ):
            source_ids = _decode(row["source_document_ids_json"], [])
            if isinstance(source_ids, list):
                handled.update(str(item).strip() for item in source_ids if str(item).strip())
        return [document_id for document_id in current_ids if document_id not in handled]


def _observation_payload(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "observation_id": str(row["observation_id"]),
        "event_id": str(row["event_id"]),
        "dataset_id": str(row["dataset_id"]),
        "source_candidate_id": str(row["source_candidate_id"]),
        "category": str(row["category"]),
        "field_key": str(row["field_key"]),
        "field_name": str(row["field_name"]),
        "value_type": str(row["value_type"]),
        "value_numeric": row["value_numeric"],
        "value_text": row["value_text"],
        "unit": str(row["unit"]),
        "currency": str(row["currency"]),
        "report_period": str(row["report_period"]),
        "scope": str(row["scope"]),
        "confidence": float(row["confidence"]),
        "evidence": _decode(row["evidence_json"], []),
        "metadata": _decode(row["metadata_json"], {}),
        "baseline_field_id": row["baseline_field_id"],
        "baseline_value": row["baseline_value"],
        "absolute_deviation": row["absolute_deviation"],
        "relative_deviation": row["relative_deviation"],
        "comparison_status": str(row["comparison_status"]),
        "created_at": str(row["created_at"]),
    }


def _rule_payload(row: sqlite3.Row) -> dict[str, Any]:
    payload = {
        "rule_id": str(row["rule_id"]),
        "dataset_id": str(row["dataset_id"]),
        "baseline_field_id": str(row["baseline_field_id"]),
        "field_key": str(row["field_key"]),
        "comparison_mode": str(row["comparison_mode"]),
        "threshold_numeric": float(row["threshold_numeric"]),
        "severity": str(row["severity"]),
        "active": bool(row["active"]),
        "created_by": row["created_by"],
        "created_at": str(row["created_at"]),
        "updated_at": str(row["updated_at"]),
    }
    if "field_name" in row:
        payload["field_name"] = str(row["field_name"])
        payload["unit"] = str(row["unit"])
        payload["currency"] = str(row["currency"])
        payload["report_period"] = str(row["report_period"])
        payload["scope"] = str(row["scope"])
    return payload


def _alert_payload(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "alert_id": str(row["alert_id"]),
        "dataset_id": str(row["dataset_id"]),
        "event_id": str(row["event_id"]),
        "observation_id": str(row["observation_id"]),
        "rule_id": str(row["rule_id"]),
        "priority": str(row["priority"]),
        "title": str(row["title"]),
        "summary": str(row["summary"]),
        "status": str(row["status"]),
        "dedupe_key": str(row["dedupe_key"]),
        "created_at": str(row["created_at"]),
        "updated_at": str(row["updated_at"]),
    }


def _judgment_payload(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "judgment_id": str(row["judgment_id"]),
        "dataset_id": str(row["dataset_id"]),
        "event_id": str(row["event_id"]),
        "decision": str(row["decision"]),
        "note": str(row["note"]),
        "actor": row["actor"],
        "replacement_observation_ids": _decode(row["replacement_observation_ids_json"], []),
        "result_baseline_version_id": row["result_baseline_version_id"],
        "created_at": str(row["created_at"]),
    }


def _event_payload(conn: sqlite3.Connection, row: sqlite3.Row) -> dict[str, Any]:
    observations = conn.execute(
        """
        SELECT * FROM investment_post_observations
        WHERE dataset_id=? AND event_id=?
        ORDER BY category, field_key, report_period, scope, observation_id
        """,
        (row["dataset_id"], row["event_id"]),
    ).fetchall()
    alerts = conn.execute(
        """
        SELECT * FROM investment_post_alerts
        WHERE dataset_id=? AND event_id=?
        ORDER BY created_at, alert_id
        """,
        (row["dataset_id"], row["event_id"]),
    ).fetchall()
    judgment = conn.execute(
        """
        SELECT * FROM investment_post_judgments
        WHERE dataset_id=? AND event_id=?
        ORDER BY created_at DESC, judgment_id DESC LIMIT 1
        """,
        (row["dataset_id"], row["event_id"]),
    ).fetchone()
    return {
        "event_id": str(row["event_id"]),
        "dataset_id": str(row["dataset_id"]),
        "baseline_version_id": str(row["baseline_version_id"]),
        "event_type": str(row["event_type"]),
        "title": str(row["title"]),
        "report_period": str(row["report_period"]),
        "source_document_ids": _decode(row["source_document_ids_json"], []),
        "status": str(row["status"]),
        "summary": str(row["summary"]),
        "created_by": row["created_by"],
        "created_at": str(row["created_at"]),
        "updated_at": str(row["updated_at"]),
        "observations": [_observation_payload(item) for item in observations],
        "alerts": [_alert_payload(item) for item in alerts],
        "judgment": _judgment_payload(judgment) if judgment is not None else None,
    }


def _comparison(
    candidate: dict[str, Any], baseline_field: sqlite3.Row | None
) -> tuple[float | None, float | None, float | None, str]:
    if baseline_field is None:
        return None, None, None, "unmatched"
    baseline_value = _validate_numeric(baseline_field["value_numeric"])
    latest_value = candidate["value_numeric"]
    if baseline_value is None or latest_value is None:
        return baseline_value, None, None, "not_numeric"
    candidate_unit = str(candidate["unit"] or "").casefold()
    baseline_unit = str(baseline_field["unit"] or "").casefold()
    candidate_currency = str(candidate["currency"] or "").casefold()
    baseline_currency = str(baseline_field["currency"] or "").casefold()
    if (candidate_unit and baseline_unit and candidate_unit != baseline_unit) or (
        candidate_currency and baseline_currency and candidate_currency != baseline_currency
    ):
        return baseline_value, None, None, "unit_mismatch"
    absolute = float(latest_value) - baseline_value
    if baseline_value == 0:
        return baseline_value, absolute, None, "baseline_zero"
    return baseline_value, absolute, absolute / abs(baseline_value), "comparable"


def _canonical_post_metric_key(category: Any, field_key: Any, field_name: Any = "") -> str:
    """Collapse parser aliases into one stable metric identity for post tracking."""

    normalized_category = str(category or "").strip().lower()
    normalized_key = str(field_key or "").strip().lower().replace("-", "_")
    suffix = normalized_key.rsplit(".", 1)[-1]
    normalized_name = unicodedata.normalize("NFKC", str(field_name or "")).casefold()
    if normalized_category == "financial_metric":
        if (
            suffix in {"gross_margin", "gross_profit_margin", "storage_gross_margin"}
            or "毛利率" in normalized_name
        ):
            return "financial_metric.gross_margin"
        if (
            suffix in {"unit_profit", "profit_per_wh", "storage_unit_profit"}
            or "单位盈利" in normalized_name
        ):
            return "financial_metric.unit_profit"
    if normalized_category == "valuation_assumption":
        if suffix in {"target_price", "price_target", "fair_value", "fair_value_per_share"}:
            return "valuation_assumption.fair_value_per_share"
        if suffix in {"wacc", "weighted_average_cost_of_capital"}:
            return "valuation_assumption.wacc"
        if suffix in {"terminal_growth", "terminal_growth_rate"}:
            return "valuation_assumption.terminal_growth"
    if normalized_category == "invalidation_condition":
        if "gross_margin" in suffix or "毛利率" in normalized_name:
            return "financial_metric.gross_margin"
        if "unit_profit" in suffix or "单位盈利" in normalized_name:
            return "financial_metric.unit_profit"
    return normalized_key


def _normalized_scope(value: Any) -> str:
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", str(value or "")).casefold())


def _match_baseline_field(
    baseline_fields: list[sqlite3.Row], candidate: dict[str, Any]
) -> sqlite3.Row | None:
    """Match a later period to the same baseline metric without making period part of identity."""

    exact_identity = (
        candidate["category"],
        candidate["field_key"],
        candidate["report_period"],
        candidate["scope"],
    )
    for field in baseline_fields:
        if (
            str(field["category"]),
            str(field["field_key"]),
            str(field["report_period"]),
            str(field["scope"]),
        ) == exact_identity:
            return field

    candidate_key = _canonical_post_metric_key(
        candidate["category"], candidate["field_key"], candidate["field_name"]
    )
    compatible = [
        field
        for field in baseline_fields
        if str(field["category"]) == candidate["category"]
        and _canonical_post_metric_key(field["category"], field["field_key"], field["field_name"])
        == candidate_key
    ]
    if not compatible:
        return None
    candidate_scope = _normalized_scope(candidate["scope"])
    scoped = [
        field
        for field in compatible
        if _normalized_scope(field["scope"]) == candidate_scope
        or not candidate_scope
        or not _normalized_scope(field["scope"])
    ]
    if len(scoped) == 1:
        return scoped[0]
    return compatible[0] if len(compatible) == 1 else None


def _align_percent_candidate(
    candidate: dict[str, Any], baseline_field: sqlite3.Row | None
) -> dict[str, Any]:
    """Align ratio-style parser output with a percentage-point baseline when unambiguous."""

    if baseline_field is None or candidate["value_numeric"] is None:
        return candidate
    unit = str(candidate["unit"] or baseline_field["unit"] or "").strip().casefold()
    if unit not in {"%", "percent", "percentage", "pct"}:
        return candidate
    baseline_value = _validate_numeric(baseline_field["value_numeric"])
    latest_value = _validate_numeric(candidate["value_numeric"])
    if baseline_value is None or latest_value is None:
        return candidate
    aligned = latest_value
    if abs(baseline_value) > 1 and abs(latest_value) <= 1:
        aligned = latest_value * 100.0
    elif abs(baseline_value) <= 1 and abs(latest_value) > 1:
        aligned = latest_value / 100.0
    if aligned == latest_value:
        return candidate
    metadata = dict(candidate.get("metadata") or {})
    metadata.update(
        {
            "source_value_numeric": latest_value,
            "post_comparison_scale": "ratio_to_percentage_points"
            if abs(baseline_value) > 1
            else "percentage_points_to_ratio",
        }
    )
    return {**candidate, "value_numeric": aligned, "metadata": metadata}


def _rule_is_triggered(rule: sqlite3.Row, observation: sqlite3.Row) -> bool:
    if not bool(rule["active"]) or str(observation["comparison_status"]) not in {
        "comparable",
        "baseline_zero",
    }:
        return False
    latest = observation["value_numeric"]
    relative = observation["relative_deviation"]
    if latest is None:
        return False
    mode = str(rule["comparison_mode"])
    threshold = float(rule["threshold_numeric"])
    if mode == "absolute_below":
        return float(latest) <= threshold
    if mode == "absolute_above":
        return float(latest) >= threshold
    if relative is None:
        return False
    if mode == "relative_drop":
        return float(relative) <= -threshold
    if mode == "relative_rise":
        return float(relative) >= threshold
    return abs(float(relative)) >= threshold


def _alert_summary(observation: sqlite3.Row) -> str:
    latest = observation["value_numeric"]
    baseline = observation["baseline_value"]
    relative = observation["relative_deviation"]
    parts = [f"最新值 {latest:g}", f"投前基准 {baseline:g}"]
    if relative is not None:
        parts.append(f"偏差 {float(relative):+.2%}")
    return "，".join(parts)


def _recalculate_post_alerts(
    conn: sqlite3.Connection,
    dataset_id: str,
    *,
    event_id: str | None = None,
    baseline_field_id: str | None = None,
) -> None:
    predicates = ["observation.dataset_id=?", "event.status='pending_review'"]
    params: list[Any] = [dataset_id]
    if event_id:
        predicates.append("observation.event_id=?")
        params.append(event_id)
    if baseline_field_id:
        predicates.append("observation.baseline_field_id=?")
        params.append(baseline_field_id)
    pairs = conn.execute(
        f"""
        SELECT observation.*,
               rule.rule_id AS joined_rule_id,
               rule.comparison_mode,
               rule.threshold_numeric,
               rule.severity,
               rule.active
        FROM investment_post_observations observation
        JOIN investment_post_events event ON event.event_id=observation.event_id
        JOIN investment_alert_rules rule
          ON rule.dataset_id=observation.dataset_id
         AND rule.baseline_field_id=observation.baseline_field_id
        WHERE {" AND ".join(predicates)}
        """,
        params,
    ).fetchall()
    now = _now_iso()
    for pair in pairs:
        rule_id = str(pair["joined_rule_id"])
        dedupe_key = f"post-rule:{rule_id}:observation:{pair['observation_id']}"
        existing = conn.execute(
            """
            SELECT * FROM investment_post_alerts
            WHERE dataset_id=? AND dedupe_key=?
            """,
            (dataset_id, dedupe_key),
        ).fetchone()
        triggered = _rule_is_triggered(pair, pair)
        if not triggered:
            if existing is not None and str(existing["status"]) in {"new", "acknowledged"}:
                conn.execute(
                    """
                    UPDATE investment_post_alerts SET status='resolved', updated_at=?
                    WHERE dataset_id=? AND alert_id=?
                    """,
                    (now, dataset_id, existing["alert_id"]),
                )
            continue
        title = f"{pair['field_name']}触发投后预警"
        summary = _alert_summary(pair)
        if existing is None:
            conn.execute(
                """
                INSERT INTO investment_post_alerts
                    (alert_id, dataset_id, event_id, observation_id, rule_id,
                     priority, title, summary, status, dedupe_key, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'new', ?, ?, ?)
                """,
                (
                    f"ipa_{_digest(dataset_id, dedupe_key)}",
                    dataset_id,
                    pair["event_id"],
                    pair["observation_id"],
                    rule_id,
                    pair["severity"],
                    title,
                    summary,
                    dedupe_key,
                    now,
                    now,
                ),
            )
        else:
            status = "new" if str(existing["status"]) == "resolved" else existing["status"]
            conn.execute(
                """
                UPDATE investment_post_alerts
                SET priority=?, title=?, summary=?, status=?, updated_at=?
                WHERE dataset_id=? AND alert_id=?
                """,
                (
                    pair["severity"],
                    title,
                    summary,
                    status,
                    now,
                    dataset_id,
                    existing["alert_id"],
                ),
            )


def create_post_event(
    collection_db: Path,
    dataset_id: str,
    candidates: list[dict[str, Any]],
    *,
    document_ids: list[str],
    event_type: str = "document_update",
    title: str = "",
    summary: str = "",
    actor: str = "",
) -> dict[str, Any]:
    """Create an idempotent post-investment event and compare it to the current baseline."""

    source_document_ids = sorted(
        dict.fromkeys(_validate_identifier(item, "document_id") for item in document_ids)
    )
    if not source_document_ids:
        raise ValueError("at least one source document is required")
    normalized_event_type = str(event_type or "document_update").strip().lower()
    if normalized_event_type not in POST_EVENT_TYPES:
        raise ValueError("unsupported post-investment event_type")
    normalized_candidates = [_normalize_candidate(candidate) for candidate in candidates]
    now = _now_iso()
    with _connect(collection_db) as conn:
        ensure_investment_tracking_schema(conn)
        conn.execute("BEGIN IMMEDIATE")
        event_id = f"ipe_{_digest(dataset_id, normalized_event_type, _json(source_document_ids))}"
        existing = conn.execute(
            "SELECT * FROM investment_post_events WHERE dataset_id=? AND event_id=?",
            (dataset_id, event_id),
        ).fetchone()
        if existing is not None:
            conn.commit()
            return _event_payload(conn, existing)
        _target, baseline = _require_current_baseline(conn, dataset_id, allow_ended=False)
        baseline_version_id = str(baseline["baseline_version_id"])
        document_columns = _table_columns(conn, "documents")
        if {"doc_id", "dataset_id"}.issubset(document_columns):
            placeholders = ",".join("?" for _ in source_document_ids)
            document_predicates = ["dataset_id=?", f"doc_id IN ({placeholders})"]
            if "is_current" in document_columns:
                document_predicates.append("COALESCE(is_current, 1)=1")
            if "lifecycle_state" in document_columns:
                document_predicates.append("COALESCE(lifecycle_state, 'active')='active'")
            if "status" in document_columns:
                document_predicates.append("status='indexed'")
            if "deleted_at" in document_columns:
                document_predicates.append("deleted_at IS NULL")
            found_documents = conn.execute(
                f"""
                SELECT doc_id FROM documents
                WHERE {" AND ".join(document_predicates)}
                """,
                [dataset_id, *source_document_ids],
            ).fetchall()
            found_ids = {str(row["doc_id"]) for row in found_documents}
            missing_ids = [item for item in source_document_ids if item not in found_ids]
            if missing_ids:
                raise InvestmentTrackingNotFoundError(
                    f"investment source document not found: {missing_ids[0]}"
                )

        periods = sorted(
            {
                candidate["report_period"]
                for candidate in normalized_candidates
                if candidate["report_period"]
            }
        )
        report_period = periods[0] if len(periods) == 1 else ""
        event_title = _clean_optional(title, max_length=240) or (
            f"{report_period}投后资料更新" if report_period else "投后资料更新"
        )
        event_summary = _clean_optional(summary, max_length=4_000)
        conn.execute(
            """
            INSERT INTO investment_post_events
                (event_id, dataset_id, baseline_version_id, event_type, title,
                 report_period, source_document_ids_json, status, summary,
                 created_by, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, 'pending_review', ?, ?, ?, ?)
            """,
            (
                event_id,
                dataset_id,
                baseline_version_id,
                normalized_event_type,
                event_title,
                report_period,
                _json(source_document_ids),
                event_summary,
                actor or None,
                now,
                now,
            ),
        )
        baseline_fields = conn.execute(
            """
            SELECT * FROM investment_baseline_fields
            WHERE baseline_version_id=?
            """,
            (baseline_version_id,),
        ).fetchall()
        for raw, candidate in zip(candidates, normalized_candidates, strict=True):
            supplied_candidate_id = raw.get("candidate_id")
            source_candidate_id = (
                _validate_identifier(supplied_candidate_id, "candidate_id")
                if supplied_candidate_id
                else _generated_candidate_id(dataset_id, candidate)
            )
            baseline_field = _match_baseline_field(baseline_fields, candidate)
            candidate = _align_percent_candidate(candidate, baseline_field)
            baseline_value, absolute, relative, comparison_status = _comparison(
                candidate, baseline_field
            )
            observation_id = f"ipo_{_digest(event_id, source_candidate_id)}"
            conn.execute(
                """
                INSERT OR IGNORE INTO investment_post_observations
                    (observation_id, event_id, dataset_id, source_candidate_id,
                     category, field_key, field_name, value_type, value_numeric,
                     value_text, unit, currency, report_period, scope, confidence,
                     evidence_json, metadata_json, baseline_field_id, baseline_value,
                     absolute_deviation, relative_deviation, comparison_status, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    observation_id,
                    event_id,
                    dataset_id,
                    source_candidate_id,
                    candidate["category"],
                    candidate["field_key"],
                    candidate["field_name"],
                    candidate["value_type"],
                    candidate["value_numeric"],
                    candidate["value_text"],
                    candidate["unit"],
                    candidate["currency"],
                    candidate["report_period"],
                    candidate["scope"],
                    candidate["confidence"],
                    _json(candidate["evidence"]),
                    _json(candidate["metadata"]),
                    baseline_field["baseline_field_id"] if baseline_field is not None else None,
                    baseline_value,
                    absolute,
                    relative,
                    comparison_status,
                    now,
                ),
            )
        _recalculate_post_alerts(conn, dataset_id, event_id=event_id)
        event = conn.execute(
            "SELECT * FROM investment_post_events WHERE dataset_id=? AND event_id=?",
            (dataset_id, event_id),
        ).fetchone()
        conn.commit()
        assert event is not None
        return _event_payload(conn, event)


def list_post_events(
    collection_db: Path, dataset_id: str, *, status: str | None = None
) -> list[dict[str, Any]]:
    if status is not None and status not in POST_EVENT_STATUSES:
        raise ValueError("unsupported post-investment event status")
    with _connect(collection_db) as conn:
        ensure_investment_tracking_schema(conn)
        target = conn.execute(
            "SELECT 1 FROM investment_tracking_targets WHERE dataset_id=?", (dataset_id,)
        ).fetchone()
        if target is None:
            return []
        sql = "SELECT * FROM investment_post_events WHERE dataset_id=?"
        params: list[Any] = [dataset_id]
        if status:
            sql += " AND status=?"
            params.append(status)
        sql += " ORDER BY created_at DESC, event_id DESC"
        return [_event_payload(conn, row) for row in conn.execute(sql, params).fetchall()]


def get_post_event(collection_db: Path, dataset_id: str, event_id: str) -> dict[str, Any]:
    with _connect(collection_db) as conn:
        ensure_investment_tracking_schema(conn)
        row = conn.execute(
            "SELECT * FROM investment_post_events WHERE dataset_id=? AND event_id=?",
            (dataset_id, event_id),
        ).fetchone()
        if row is None:
            raise InvestmentTrackingNotFoundError("post-investment event not found")
        return _event_payload(conn, row)


def find_post_event_for_documents(
    collection_db: Path,
    dataset_id: str,
    *,
    document_ids: list[str],
    event_type: str = "document_update",
) -> dict[str, Any] | None:
    normalized_type = str(event_type or "document_update").strip().lower()
    if normalized_type not in POST_EVENT_TYPES:
        raise ValueError("unsupported post-investment event_type")
    source_ids = sorted(
        dict.fromkeys(_validate_identifier(item, "document_id") for item in document_ids)
    )
    if not source_ids:
        return None
    event_id = f"ipe_{_digest(dataset_id, normalized_type, _json(source_ids))}"
    with _connect(collection_db) as conn:
        ensure_investment_tracking_schema(conn)
        row = conn.execute(
            "SELECT * FROM investment_post_events WHERE dataset_id=? AND event_id=?",
            (dataset_id, event_id),
        ).fetchone()
        return _event_payload(conn, row) if row is not None else None


def list_alert_rules(collection_db: Path, dataset_id: str) -> list[dict[str, Any]]:
    with _connect(collection_db) as conn:
        ensure_investment_tracking_schema(conn)
        target = conn.execute(
            "SELECT * FROM investment_tracking_targets WHERE dataset_id=?", (dataset_id,)
        ).fetchone()
        if target is None or not target["current_baseline_version_id"]:
            return []
        rows = conn.execute(
            """
            SELECT rule.*, field.field_name, field.unit, field.currency,
                   field.report_period, field.scope
            FROM investment_alert_rules rule
            JOIN investment_baseline_fields field
              ON field.baseline_field_id=rule.baseline_field_id
            WHERE rule.dataset_id=? AND field.baseline_version_id=?
            ORDER BY field.sort_order, rule.rule_id
            """,
            (dataset_id, target["current_baseline_version_id"]),
        ).fetchall()
        return [_rule_payload(row) for row in rows]


def _metric_group(category: str) -> str:
    return {
        "valuation_assumption": "valuation",
        "financial_metric": "operating",
        "risk": "risk",
        "invalidation_condition": "risk",
        "investment_logic": "thesis",
    }.get(category, "other")


def _supporting_metric_tracking_key(category: str, metric_key: str, label: str) -> str:
    suffix = str(metric_key or "").strip().lower().replace("-", "_")
    mappings = {
        "storage_demand_growth": "investment_logic.storage_demand_growth",
        "storage_cagr": "investment_logic.storage_cagr",
        "aidc_unit_profit_low": "financial_metric.unit_profit",
        "aidc_unit_profit_high": "financial_metric.unit_profit",
        "aidc_order": "investment_logic.aidc_order",
        "gross_margin_low": "financial_metric.gross_margin",
        "gross_margin_high": "financial_metric.gross_margin",
        "unit_profit": "financial_metric.unit_profit",
        "target_price_low": "valuation_assumption.fair_value_per_share",
        "target_price_high": "valuation_assumption.fair_value_per_share",
        "wacc": "valuation_assumption.wacc",
        "terminal_growth": "valuation_assumption.terminal_growth",
        "lithium_price_increase": "risk.lithium_price_increase",
        "unit_profit_before": "financial_metric.unit_profit",
        "unit_profit_stressed": "financial_metric.unit_profit",
        "profit_reduction": "risk.profit_reduction",
        "unit_profit_floor": "financial_metric.unit_profit",
        "aidc_delivery_checkpoint": "investment_logic.aidc_delivery",
    }
    mapped = mappings.get(suffix)
    if mapped:
        return mapped
    return _canonical_post_metric_key(category, f"{category}.{suffix}", label)


def _metric_cadence(metric_key: str, unit: str) -> tuple[str, str]:
    suffix = metric_key.rsplit(".", 1)[-1]
    tracking_category = metric_key.split(".", 1)[0]
    if tracking_category == "valuation_assumption" and suffix in {
        "fair_value_per_share",
        "target_price_low",
        "target_price_high",
    }:
        return "daily", "market_price"
    if tracking_category == "valuation_assumption" and suffix in {"wacc", "terminal_growth"}:
        return "valuation_model", "valuation_model"
    if unit == "年" or suffix in {"aidc_delivery", "aidc_delivery_checkpoint"}:
        return "milestone", "announcement"
    if tracking_category == "financial_metric":
        return "report", "financial_report"
    if tracking_category in {"risk", "invalidation_condition"}:
        return "event", "announcement"
    return "event", "research_material"


def _metric_status(
    *,
    metric_key: str,
    category: str,
    comparison: str,
    baseline_value: float,
    latest_value: float | None,
    cadence: str,
) -> str:
    if latest_value is None:
        return "awaiting_update"
    suffix = metric_key.rsplit(".", 1)[-1]
    if cadence == "daily":
        if suffix == "target_price_low":
            return "reached" if latest_value >= baseline_value else "below_target"
        if suffix == "target_price_high":
            return "exceeded" if latest_value >= baseline_value else "within_range"
        return "above_reference" if latest_value >= baseline_value else "below_reference"
    if category in {"risk", "invalidation_condition"} and any(
        token in suffix for token in ("shock", "increase", "reduction")
    ):
        return "breached" if latest_value >= baseline_value else "normal"
    if comparison in {"floor", "range_lower", "absolute_below"} or "floor" in suffix:
        return "breached" if latest_value < baseline_value else "normal"
    if comparison in {"ceiling", "range_upper", "absolute_above"}:
        return "breached" if latest_value > baseline_value else "normal"
    if math.isclose(latest_value, baseline_value, rel_tol=1e-9, abs_tol=1e-12):
        return "normal"
    return "changed"


def get_post_metric_links(collection_db: Path, dataset_id: str) -> dict[str, Any]:
    """Return the live linkage between baseline metrics and post-investment data."""

    with _connect(collection_db) as conn:
        ensure_investment_tracking_schema(conn)
        _target, baseline = _require_current_baseline(conn, dataset_id)
        baseline_version_id = str(baseline["baseline_version_id"])
        baseline_fields = conn.execute(
            """
            SELECT * FROM investment_baseline_fields
            WHERE baseline_version_id=? ORDER BY sort_order, baseline_field_id
            """,
            (baseline_version_id,),
        ).fetchall()
        latest_snapshot = conn.execute(
            """
            SELECT * FROM investment_daily_snapshots
            WHERE dataset_id=? ORDER BY trade_date DESC, snapshot_id DESC LIMIT 1
            """,
            (dataset_id,),
        ).fetchone()
        observation_rows = conn.execute(
            """
            SELECT observation.*, event.created_at AS event_created_at,
                   event.report_period AS event_report_period, event.title AS event_title
            FROM investment_post_observations observation
            JOIN investment_post_events event ON event.event_id=observation.event_id
            WHERE observation.dataset_id=? AND event.baseline_version_id=?
            ORDER BY event.created_at DESC, observation.created_at DESC
            """,
            (dataset_id, baseline_version_id),
        ).fetchall()
        latest_observation_by_key: dict[str, sqlite3.Row] = {}
        for row in observation_rows:
            key = _canonical_post_metric_key(row["category"], row["field_key"], row["field_name"])
            latest_observation_by_key.setdefault(key, row)

        model_values: dict[str, dict[str, Any]] = {}
        has_valuation_model = all(
            _table_columns(conn, table_name)
            for table_name in (
                "valuation_model_series",
                "valuation_model_versions",
                "valuation_model_nodes",
                "valuation_model_node_values",
            )
        )
        model_row = (
            conn.execute(
                """
                SELECT version.model_version_id, version.original_filename, version.created_at
                FROM valuation_model_series series
                JOIN valuation_model_versions version
                  ON version.model_version_id=series.current_model_version_id
                WHERE series.dataset_id=?
                ORDER BY version.created_at DESC LIMIT 1
                """,
                (dataset_id,),
            ).fetchone()
            if has_valuation_model
            else None
        )
        if model_row is not None and str(model_row["created_at"]) > str(baseline["confirmed_at"]):
            for metric_key in ("wacc", "terminal_growth"):
                value_row = conn.execute(
                    """
                    SELECT node.metric_key, value.value_numeric, value.unit,
                           value.sheet_name, value.cell_ref
                    FROM valuation_model_node_values value
                    JOIN valuation_model_nodes node ON node.node_id=value.node_id
                    WHERE value.model_version_id=? AND node.metric_key=?
                      AND value.value_numeric IS NOT NULL
                      AND TRIM(value.sheet_name)='DCF'
                    ORDER BY value.cell_ref LIMIT 1
                    """,
                    (model_row["model_version_id"], metric_key),
                ).fetchone()
                if value_row is not None:
                    value = float(value_row["value_numeric"])
                    if str(value_row["unit"] or "").strip() == "%" and abs(value) <= 1:
                        value *= 100.0
                    model_values[f"valuation_assumption.{metric_key}"] = {
                        "value": value,
                        "period": "估值模型更新",
                        "source": (
                            f"{model_row['original_filename']} · "
                            f"{str(value_row['sheet_name']).strip()}!{value_row['cell_ref']}"
                        ),
                    }

        active_rule_ids = {
            str(row["baseline_field_id"])
            for row in conn.execute(
                """
                SELECT baseline_field_id FROM investment_alert_rules
                WHERE dataset_id=? AND active=1
                """,
                (dataset_id,),
            )
        }

        links: list[dict[str, Any]] = []
        for field in baseline_fields:
            category = str(field["category"])
            raw_metrics: list[dict[str, Any]] = []
            if field["value_numeric"] is not None:
                raw_metrics.append(
                    {
                        "key": str(field["field_key"]),
                        "label": str(field["field_name"]),
                        "value": float(field["value_numeric"]),
                        "unit": str(field["unit"]),
                        "currency": str(field["currency"]),
                        "role": "primary",
                        "comparison": "",
                        "top_level": True,
                    }
                )
            metadata = _decode(field["metadata_json"], {})
            supporting = metadata.get("numeric_metrics", []) if isinstance(metadata, dict) else []
            if isinstance(supporting, list):
                for item in supporting:
                    if not isinstance(item, dict):
                        continue
                    value = _validate_numeric(item.get("value", item.get("value_numeric")))
                    label = str(item.get("label") or "").strip()
                    key = str(item.get("key") or "").strip()
                    if value is None or not label or not key:
                        continue
                    raw_metrics.append(
                        {
                            "key": key,
                            "label": label,
                            "value": value,
                            "unit": str(item.get("unit") or "").strip(),
                            "currency": str(item.get("currency") or "").strip(),
                            "role": str(item.get("role") or "supporting").strip(),
                            "comparison": str(item.get("comparison") or "").strip(),
                            "top_level": False,
                        }
                    )

            for metric in raw_metrics:
                raw_key = str(metric["key"])
                tracking_key = (
                    _canonical_post_metric_key(category, raw_key, metric["label"])
                    if metric["top_level"]
                    else _supporting_metric_tracking_key(category, raw_key, metric["label"])
                )
                cadence, source_type = _metric_cadence(tracking_key, metric["unit"])
                latest_value: float | None = None
                latest_period = ""
                latest_source = ""
                if cadence == "daily" and latest_snapshot is not None:
                    latest_value = float(latest_snapshot["close"])
                    latest_period = str(latest_snapshot["trade_date"])
                    latest_source = str(latest_snapshot["source"] or "每日行情")
                elif tracking_key in model_values:
                    model_value = model_values[tracking_key]
                    latest_value = float(model_value["value"])
                    latest_period = str(model_value["period"])
                    latest_source = str(model_value["source"])
                else:
                    observation = latest_observation_by_key.get(tracking_key)
                    if observation is not None and observation["value_numeric"] is not None:
                        latest_value = float(observation["value_numeric"])
                        baseline_value = float(metric["value"])
                        if str(metric["unit"]).strip() == "%":
                            if abs(baseline_value) > 1 and abs(latest_value) <= 1:
                                latest_value *= 100.0
                            elif abs(baseline_value) <= 1 and abs(latest_value) > 1:
                                latest_value /= 100.0
                        latest_period = str(
                            observation["report_period"]
                            or observation["event_report_period"]
                            or ""
                        )
                        latest_source = str(observation["event_title"] or "投后资料")

                baseline_value = float(metric["value"])
                absolute = latest_value - baseline_value if latest_value is not None else None
                relative = (
                    absolute / abs(baseline_value)
                    if absolute is not None and baseline_value != 0
                    else None
                )
                display_key = raw_key if "." in raw_key else f"{category}.{raw_key}"
                link_digest = _digest(
                    baseline_version_id,
                    field["baseline_field_id"],
                    raw_key,
                )
                links.append(
                    {
                        "link_id": f"iml_{link_digest}",
                        "baseline_version_id": baseline_version_id,
                        "parent_baseline_field_id": str(field["baseline_field_id"]),
                        "category": category,
                        "group": _metric_group(category),
                        "metric_key": display_key,
                        "tracking_key": tracking_key,
                        "name": str(metric["label"]),
                        "baseline_value": baseline_value,
                        "latest_value": latest_value,
                        "absolute_deviation": absolute,
                        "relative_deviation": relative,
                        "unit": str(metric["unit"]),
                        "currency": str(metric["currency"]),
                        "role": str(metric["role"]),
                        "comparison": str(metric["comparison"]),
                        "cadence": cadence,
                        "source_type": source_type,
                        "latest_period": latest_period,
                        "latest_source": latest_source,
                        "status": _metric_status(
                            metric_key=display_key,
                            category=category,
                            comparison=str(metric["comparison"]),
                            baseline_value=baseline_value,
                            latest_value=latest_value,
                            cadence=cadence,
                        ),
                        "rule_active": str(field["baseline_field_id"]) in active_rule_ids,
                        "top_level": bool(metric["top_level"]),
                    }
                )

        linked_count = sum(1 for item in links if item["latest_value"] is not None)
        alert_count = sum(1 for item in links if item["status"] in {"breached", "exceeded"})
        return {
            "dataset_id": dataset_id,
            "baseline_version_id": baseline_version_id,
            "baseline_version_no": int(baseline["version_no"]),
            "links": links,
            "summary": {
                "metric_count": len(links),
                "linked_count": linked_count,
                "awaiting_count": len(links) - linked_count,
                "alert_count": alert_count,
            },
        }


def put_alert_rule(
    collection_db: Path,
    dataset_id: str,
    baseline_field_id: str,
    rule: dict[str, Any],
    *,
    actor: str = "",
) -> dict[str, Any]:
    baseline_field_id = _validate_identifier(baseline_field_id, "baseline_field_id")
    comparison_mode = str(rule.get("comparison_mode") or "").strip().lower()
    if comparison_mode not in POST_COMPARISON_MODES:
        raise ValueError("unsupported alert comparison_mode")
    threshold = _validate_numeric(rule.get("threshold_numeric"))
    if threshold is None:
        raise ValueError("threshold_numeric is required")
    if comparison_mode.startswith("relative_") and threshold < 0:
        raise ValueError("relative alert threshold must not be negative")
    severity = str(rule.get("severity") or "medium").strip().lower()
    if severity not in POST_ALERT_SEVERITIES:
        raise ValueError("unsupported alert severity")
    active = rule.get("active", True)
    if not isinstance(active, bool):
        raise ValueError("active must be a boolean")
    now = _now_iso()
    with _connect(collection_db) as conn:
        ensure_investment_tracking_schema(conn)
        conn.execute("BEGIN IMMEDIATE")
        _target, baseline = _require_current_baseline(conn, dataset_id)
        field = conn.execute(
            """
            SELECT * FROM investment_baseline_fields
            WHERE baseline_field_id=? AND baseline_version_id=?
            """,
            (baseline_field_id, baseline["baseline_version_id"]),
        ).fetchone()
        if field is None:
            raise InvestmentTrackingNotFoundError("current investment baseline field not found")
        rule_id = f"iar_{_digest(dataset_id, baseline_field_id)}"
        conn.execute(
            """
            INSERT INTO investment_alert_rules
                (rule_id, dataset_id, baseline_field_id, field_key, comparison_mode,
                 threshold_numeric, severity, active, created_by, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(dataset_id, baseline_field_id) DO UPDATE SET
                field_key=excluded.field_key,
                comparison_mode=excluded.comparison_mode,
                threshold_numeric=excluded.threshold_numeric,
                severity=excluded.severity,
                active=excluded.active,
                updated_at=excluded.updated_at
            """,
            (
                rule_id,
                dataset_id,
                baseline_field_id,
                field["field_key"],
                comparison_mode,
                threshold,
                severity,
                1 if active else 0,
                actor or None,
                now,
                now,
            ),
        )
        _recalculate_post_alerts(conn, dataset_id, baseline_field_id=baseline_field_id)
        saved = conn.execute(
            """
            SELECT rule.*, field.field_name, field.unit, field.currency,
                   field.report_period, field.scope
            FROM investment_alert_rules rule
            JOIN investment_baseline_fields field
              ON field.baseline_field_id=rule.baseline_field_id
            WHERE rule.dataset_id=? AND rule.baseline_field_id=?
            """,
            (dataset_id, baseline_field_id),
        ).fetchone()
        conn.commit()
        assert saved is not None
        return _rule_payload(saved)


def update_post_alert(
    collection_db: Path,
    dataset_id: str,
    alert_id: str,
    *,
    status: str,
) -> dict[str, Any]:
    normalized_status = str(status or "").strip().lower()
    if normalized_status not in POST_ALERT_STATUSES:
        raise ValueError("unsupported post-investment alert status")
    now = _now_iso()
    with _connect(collection_db) as conn:
        ensure_investment_tracking_schema(conn)
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute(
            "SELECT * FROM investment_post_alerts WHERE dataset_id=? AND alert_id=?",
            (dataset_id, alert_id),
        ).fetchone()
        if row is None:
            raise InvestmentTrackingNotFoundError("post-investment alert not found")
        conn.execute(
            """
            UPDATE investment_post_alerts SET status=?, updated_at=?
            WHERE dataset_id=? AND alert_id=?
            """,
            (normalized_status, now, dataset_id, alert_id),
        )
        updated = conn.execute(
            "SELECT * FROM investment_post_alerts WHERE dataset_id=? AND alert_id=?",
            (dataset_id, alert_id),
        ).fetchone()
        conn.commit()
        assert updated is not None
        return _alert_payload(updated)


def _candidate_from_baseline_field(field: sqlite3.Row, *, candidate_id: str) -> dict[str, Any]:
    return {
        "candidate_id": candidate_id,
        "category": field["category"],
        "field_key": field["field_key"],
        "field_name": field["field_name"],
        "value_type": field["value_type"],
        "value_numeric": field["value_numeric"],
        "value_text": field["value_text"],
        "unit": field["unit"],
        "currency": field["currency"],
        "report_period": field["report_period"],
        "scope": field["scope"],
        "status": "verified",
        "confidence": field["confidence"],
        "evidence": _decode(field["evidence_json"], []),
        "metadata": {
            **_decode(field["metadata_json"], {}),
            "post_investment_roll_forward": True,
            "source_baseline_field_id": str(field["baseline_field_id"]),
        },
    }


def _candidate_from_observation(observation: sqlite3.Row, *, candidate_id: str) -> dict[str, Any]:
    return {
        "candidate_id": candidate_id,
        "category": observation["category"],
        "field_key": observation["field_key"],
        "field_name": observation["field_name"],
        "value_type": observation["value_type"],
        "value_numeric": observation["value_numeric"],
        "value_text": observation["value_text"],
        "unit": observation["unit"],
        "currency": observation["currency"],
        "report_period": observation["report_period"],
        "scope": observation["scope"],
        "status": "verified",
        "confidence": observation["confidence"],
        "evidence": _decode(observation["evidence_json"], []),
        "metadata": {
            **_decode(observation["metadata_json"], {}),
            "post_investment_adjustment": True,
            "source_event_id": str(observation["event_id"]),
            "source_observation_id": str(observation["observation_id"]),
        },
    }


def _copy_alert_rules_to_new_baseline(
    conn: sqlite3.Connection,
    dataset_id: str,
    old_baseline_version_id: str,
    new_baseline_version_id: str,
    *,
    actor: str,
) -> None:
    old_rows = conn.execute(
        """
        SELECT rule.*, field.category, field.report_period, field.scope
        FROM investment_alert_rules rule
        JOIN investment_baseline_fields field
          ON field.baseline_field_id=rule.baseline_field_id
        WHERE rule.dataset_id=? AND field.baseline_version_id=?
        """,
        (dataset_id, old_baseline_version_id),
    ).fetchall()
    new_fields = conn.execute(
        "SELECT * FROM investment_baseline_fields WHERE baseline_version_id=?",
        (new_baseline_version_id,),
    ).fetchall()
    fields_by_source_id = {
        str(source_field_id): field
        for field in new_fields
        if (source_field_id := _decode(field["metadata_json"], {}).get("source_baseline_field_id"))
    }
    fields_by_identity = {
        (
            str(field["category"]),
            str(field["field_key"]),
            str(field["report_period"]),
            str(field["scope"]),
        ): field
        for field in new_fields
    }
    now = _now_iso()
    for old in old_rows:
        new_field = fields_by_source_id.get(str(old["baseline_field_id"]))
        if new_field is None:
            new_field = fields_by_identity.get(
                (
                    str(old["category"]),
                    str(old["field_key"]),
                    str(old["report_period"]),
                    str(old["scope"]),
                )
            )
        if new_field is None:
            continue
        new_field_id = str(new_field["baseline_field_id"])
        conn.execute(
            """
            INSERT OR IGNORE INTO investment_alert_rules
                (rule_id, dataset_id, baseline_field_id, field_key, comparison_mode,
                 threshold_numeric, severity, active, created_by, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                f"iar_{_digest(dataset_id, new_field_id)}",
                dataset_id,
                new_field_id,
                new_field["field_key"],
                old["comparison_mode"],
                old["threshold_numeric"],
                old["severity"],
                old["active"],
                actor or old["created_by"],
                now,
                now,
            ),
        )


def _insert_verified_candidate_snapshot(
    conn: sqlite3.Connection,
    dataset_id: str,
    payload: dict[str, Any],
    *,
    actor: str,
    now: str,
    manual_override: bool = False,
    review_note: str = "",
) -> str:
    candidate_id = _validate_identifier(payload.get("candidate_id"), "candidate_id")
    normalized = _normalize_candidate(payload)
    normalized["status"] = "verified"
    normalized_review_note = str(review_note or "").strip()
    normalized_actor = actor or None
    existing = conn.execute(
        "SELECT * FROM investment_field_candidates WHERE candidate_id=?",
        (candidate_id,),
    ).fetchone()
    if existing is not None:
        if str(existing["dataset_id"]) != dataset_id:
            raise InvestmentTrackingConflictError(
                "candidate_id already belongs to another dataset"
            )
        if str(existing["status"]) != "verified":
            raise InvestmentTrackingConflictError(
                "post-investment baseline candidate is not verified"
            )
        expected_snapshot = {
            "category": normalized["category"],
            "field_key": normalized["field_key"],
            "field_name": normalized["field_name"],
            "value_type": normalized["value_type"],
            "value_numeric": normalized["value_numeric"],
            "value_text": normalized["value_text"],
            "unit": normalized["unit"],
            "currency": normalized["currency"],
            "report_period": normalized["report_period"],
            "scope": normalized["scope"],
            "status": "verified",
            "confidence": normalized["confidence"],
            "evidence": normalized["evidence"],
            "metadata": normalized["metadata"],
            "review_note": normalized_review_note,
            "manual_override": bool(manual_override),
            "has_manual_edit_timestamp": bool(manual_override),
            "decided_by": normalized_actor,
            "has_decision_timestamp": True,
        }
        persisted_snapshot = {
            "category": str(existing["category"]),
            "field_key": str(existing["field_key"]),
            "field_name": str(existing["field_name"]),
            "value_type": str(existing["value_type"]),
            "value_numeric": existing["value_numeric"],
            "value_text": existing["value_text"],
            "unit": str(existing["unit"]),
            "currency": str(existing["currency"]),
            "report_period": str(existing["report_period"]),
            "scope": str(existing["scope"]),
            "status": str(existing["status"]),
            "confidence": float(existing["confidence"]),
            "evidence": _decode(existing["evidence_json"], []),
            "metadata": _decode(existing["metadata_json"], {}),
            "review_note": str(existing["review_note"] or ""),
            "manual_override": bool(existing["manual_override"]),
            "has_manual_edit_timestamp": existing["manually_edited_at"] is not None,
            "decided_by": existing["decided_by"],
            "has_decision_timestamp": existing["decided_at"] is not None,
        }
        if persisted_snapshot != expected_snapshot:
            raise InvestmentTrackingConflictError(
                "candidate_id collision with different snapshot payload"
            )
        return candidate_id
    conn.execute(
        """
        INSERT INTO investment_field_candidates
            (candidate_id, dataset_id, category, field_key, field_name,
             value_type, value_numeric, value_text, unit, currency,
             report_period, scope, status, confidence, evidence_json,
             metadata_json, review_note, manual_override, manually_edited_at,
             decided_by, decided_at, created_at, updated_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'verified', ?, ?, ?, ?, ?,
                ?, ?, ?, ?, ?)
        """,
        (
            candidate_id,
            dataset_id,
            normalized["category"],
            normalized["field_key"],
            normalized["field_name"],
            normalized["value_type"],
            normalized["value_numeric"],
            normalized["value_text"],
            normalized["unit"],
            normalized["currency"],
            normalized["report_period"],
            normalized["scope"],
            normalized["confidence"],
            _json(normalized["evidence"]),
            _json(normalized["metadata"]),
            normalized_review_note,
            1 if manual_override else 0,
            now if manual_override else None,
            normalized_actor,
            now,
            now,
            now,
        ),
    )
    return candidate_id


def revise_baseline(
    collection_db: Path,
    dataset_id: str,
    *,
    base_baseline_version_id: str,
    change_reason: str,
    field_updates: list[dict[str, Any]],
    actor: str = "",
) -> dict[str, Any]:
    """Create a revised current baseline without mutating a confirmed version."""

    base_id = _validate_identifier(base_baseline_version_id, "base_baseline_version_id")
    reason = _clean_required(change_reason, "change_reason", max_length=4_000)
    if not isinstance(field_updates, list) or not field_updates:
        raise ValueError("at least one baseline field update is required")
    if len(field_updates) > 500:
        raise ValueError("field_updates exceeds 500 items")

    parsed_updates: list[tuple[str, dict[str, Any]]] = []
    seen_field_ids: set[str] = set()
    allowed = BASELINE_REVISION_FIELD_SET | {"baseline_field_id"}
    for index, item in enumerate(field_updates):
        if not isinstance(item, dict):
            raise ValueError(f"field_updates[{index}] must be an object")
        unexpected = set(item) - allowed
        if unexpected:
            raise ValueError(
                f"unsupported baseline revision fields: {', '.join(sorted(unexpected))}"
            )
        field_id = _validate_identifier(item.get("baseline_field_id"), "baseline_field_id")
        if field_id in seen_field_ids:
            raise ValueError(f"duplicate baseline_field_id: {field_id}")
        changes = {key: item[key] for key in BASELINE_REVISION_FIELDS if key in item}
        if not changes:
            raise ValueError(
                f"baseline field update requires at least one editable field: {field_id}"
            )
        seen_field_ids.add(field_id)
        parsed_updates.append((field_id, changes))

    now = _now_iso()
    with _connect(collection_db) as conn:
        ensure_investment_tracking_schema(conn)
        conn.execute("BEGIN IMMEDIATE")
        target = _require_target(conn, dataset_id)
        if str(target["tracking_status"]) != "active":
            raise InvestmentTrackingConflictError(
                "investment tracking target is not active",
                code="investment_target_not_active",
            )
        base = conn.execute(
            """
            SELECT * FROM investment_baseline_versions
            WHERE dataset_id=? AND baseline_version_id=?
            """,
            (dataset_id, base_id),
        ).fetchone()
        if base is None:
            raise InvestmentTrackingNotFoundError("investment baseline not found")
        if str(base["status"]) != "confirmed":
            raise InvestmentTrackingConflictError("base investment baseline is not confirmed")
        if str(target["current_baseline_version_id"] or "") != base_id:
            raise InvestmentTrackingConflictError(
                "base investment baseline is no longer current",
                code="stale_baseline_version",
            )

        baseline_fields = conn.execute(
            """
            SELECT * FROM investment_baseline_fields
            WHERE baseline_version_id=? ORDER BY sort_order, baseline_field_id
            """,
            (base_id,),
        ).fetchall()
        fields_by_id = {str(field["baseline_field_id"]): field for field in baseline_fields}
        normalized_by_field_id: dict[str, dict[str, Any]] = {}
        changed_field_ids: set[str] = set()
        for field_id, changes in parsed_updates:
            field = fields_by_id.get(field_id)
            if field is None:
                raise InvestmentTrackingNotFoundError(
                    f"investment baseline field not found in base baseline: {field_id}"
                )

            original = {
                "category": field["category"],
                "field_key": field["field_key"],
                "field_name": field["field_name"],
                "value_type": field["value_type"],
                "value_numeric": field["value_numeric"],
                "value_text": field["value_text"],
                "unit": field["unit"],
                "currency": field["currency"],
                "report_period": field["report_period"],
                "scope": field["scope"],
                "status": "verified",
                "confidence": field["confidence"],
                "evidence": _decode(field["evidence_json"], []),
                "metadata": _decode(field["metadata_json"], {}),
            }
            merged = {**original, **changes}
            if "value_numeric" in changes and "value_text" in changes:
                if merged.get("value_numeric") is not None:
                    merged["value_text"] = None
                elif str(merged.get("value_text") or "").strip():
                    merged["value_numeric"] = None
            elif "value_numeric" in changes:
                merged["value_text"] = None
            elif "value_text" in changes:
                merged["value_numeric"] = None
            normalized = _normalize_candidate(merged)
            normalized_original = _normalize_candidate(original)
            if (normalized["value_numeric"] is None) != (
                normalized_original["value_numeric"] is None
            ):
                raise ValueError(
                    "baseline revision cannot switch between numeric and text values "
                    f"without changing value_type: {field_id}"
                )
            normalized_by_field_id[field_id] = normalized
            if any(
                normalized[key] != normalized_original[key] for key in BASELINE_REVISION_FIELDS
            ):
                changed_field_ids.add(field_id)

        if not changed_field_ids:
            raise InvestmentTrackingConflictError(
                "baseline revision does not change any fields",
                code="baseline_revision_no_changes",
            )

        revision_fingerprint = _json(
            {
                "base_baseline_version_id": base_id,
                "change_reason": reason,
                "fields": [
                    {
                        "baseline_field_id": field_id,
                        **{
                            key: normalized_by_field_id[field_id][key]
                            for key in BASELINE_REVISION_FIELDS
                        },
                    }
                    for field_id, _changes in sorted(parsed_updates)
                ],
            }
        )
        candidate_ids: list[str] = []
        for field in baseline_fields:
            field_id = str(field["baseline_field_id"])
            candidate_id = f"ifc_revision_{_digest(revision_fingerprint, field_id)}"
            candidate_payload = _candidate_from_baseline_field(field, candidate_id=candidate_id)
            if field_id in normalized_by_field_id:
                normalized = normalized_by_field_id[field_id]
                for key in BASELINE_REVISION_FIELDS:
                    candidate_payload[key] = normalized[key]
            metadata = dict(candidate_payload["metadata"])
            metadata.pop("post_investment_roll_forward", None)
            metadata.update(
                {
                    "manual_baseline_revision": True,
                    "manual_baseline_revision_changed": field_id in changed_field_ids,
                    "source_baseline_version_id": base_id,
                    "source_baseline_field_id": field_id,
                    "revision_reason": reason,
                    "revision_actor": actor,
                }
            )
            candidate_payload["metadata"] = metadata
            candidate_ids.append(
                _insert_verified_candidate_snapshot(
                    conn,
                    dataset_id,
                    candidate_payload,
                    actor=actor,
                    now=now,
                    manual_override=field_id in changed_field_ids,
                    review_note=reason if field_id in changed_field_ids else "",
                )
            )

        revised = _confirm_baseline_in_transaction(
            conn,
            dataset_id,
            candidate_ids=candidate_ids,
            confirmed_by=actor,
            confirmation_note=reason,
            now=now,
            preserve_candidate_order=True,
        )
        revised_id = str(revised["baseline_version_id"])
        if revised_id == base_id:
            raise InvestmentTrackingConflictError("baseline revision did not create a new version")
        _copy_alert_rules_to_new_baseline(
            conn,
            dataset_id,
            base_id,
            revised_id,
            actor=actor,
        )
        conn.commit()
        return revised


def create_post_judgment(
    collection_db: Path,
    dataset_id: str,
    event_id: str,
    *,
    decision: str,
    note: str = "",
    replacement_observation_ids: list[str] | None = None,
    actor: str = "",
) -> dict[str, Any]:
    normalized_decision = str(decision or "").strip().lower()
    if normalized_decision not in POST_JUDGMENT_DECISIONS:
        raise ValueError("unsupported post-investment judgment decision")
    normalized_note = _clean_required(note, "note", max_length=4_000)
    replacement_ids = list(
        dict.fromkeys(
            _validate_identifier(item, "observation_id")
            for item in replacement_observation_ids or []
        )
    )
    if normalized_decision == "adjust_baseline" and not replacement_ids:
        raise ValueError("adjust_baseline requires replacement_observation_ids")
    if normalized_decision != "adjust_baseline" and replacement_ids:
        raise ValueError("replacement_observation_ids are only valid for adjust_baseline")
    judgment_id = (
        f"ipj_{_digest(event_id, normalized_decision, normalized_note, _json(replacement_ids))}"
    )
    now = _now_iso()
    with _connect(collection_db) as conn:
        ensure_investment_tracking_schema(conn)
        conn.execute("BEGIN IMMEDIATE")
        existing = conn.execute(
            "SELECT * FROM investment_post_judgments WHERE dataset_id=? AND judgment_id=?",
            (dataset_id, judgment_id),
        ).fetchone()
        if existing is not None:
            conn.commit()
            return _judgment_payload(existing)
        event = conn.execute(
            "SELECT * FROM investment_post_events WHERE dataset_id=? AND event_id=?",
            (dataset_id, event_id),
        ).fetchone()
        if event is None:
            raise InvestmentTrackingNotFoundError("post-investment event not found")
        prior = conn.execute(
            "SELECT 1 FROM investment_post_judgments WHERE dataset_id=? AND event_id=? LIMIT 1",
            (dataset_id, event_id),
        ).fetchone()
        if prior is not None:
            raise InvestmentTrackingConflictError("post-investment event already has a judgment")
        _target, current_baseline = _require_current_baseline(conn, dataset_id)
        if normalized_decision == "adjust_baseline" and str(event["baseline_version_id"]) != str(
            current_baseline["baseline_version_id"]
        ):
            raise InvestmentTrackingConflictError(
                "event baseline is no longer current; review it against the latest baseline"
            )

        observations: list[sqlite3.Row] = []
        if replacement_ids:
            placeholders = ",".join("?" for _ in replacement_ids)
            observations = conn.execute(
                f"""
                SELECT * FROM investment_post_observations
                WHERE dataset_id=? AND event_id=?
                  AND observation_id IN ({placeholders})
                """,
                [dataset_id, event_id, *replacement_ids],
            ).fetchall()
            found = {str(row["observation_id"]) for row in observations}
            missing = [item for item in replacement_ids if item not in found]
            if missing:
                raise InvestmentTrackingNotFoundError(
                    f"post-investment observation not found: {missing[0]}"
                )
            unmatched = [
                str(row["observation_id"])
                for row in observations
                if row["baseline_field_id"] is None
            ]
            if unmatched:
                raise InvestmentTrackingConflictError(
                    f"replacement observation is not matched to the baseline: {unmatched[0]}"
                )
            matched_fields = [str(row["baseline_field_id"]) for row in observations]
            if len(set(matched_fields)) != len(matched_fields):
                raise InvestmentTrackingConflictError(
                    "only one replacement observation may be selected per baseline field"
                )
        old_baseline_version_id = str(current_baseline["baseline_version_id"])
        result_baseline_version_id: str | None = None
        if normalized_decision == "adjust_baseline":
            baseline_fields = conn.execute(
                """
                SELECT * FROM investment_baseline_fields
                WHERE baseline_version_id=? ORDER BY sort_order, baseline_field_id
                """,
                (old_baseline_version_id,),
            ).fetchall()
            observation_by_field = {str(row["baseline_field_id"]): row for row in observations}
            candidate_ids: list[str] = []
            for field in baseline_fields:
                baseline_field_id = str(field["baseline_field_id"])
                replacement = observation_by_field.get(baseline_field_id)
                if replacement is not None:
                    candidate_payload = _candidate_from_observation(
                        replacement,
                        candidate_id=(
                            f"ifc_post_{_digest(event_id, replacement['observation_id'])}"
                        ),
                    )
                else:
                    candidate_payload = _candidate_from_baseline_field(
                        field,
                        candidate_id=f"ifc_roll_{_digest(event_id, baseline_field_id)}",
                    )
                candidate_ids.append(
                    _insert_verified_candidate_snapshot(
                        conn,
                        dataset_id,
                        candidate_payload,
                        actor=actor,
                        now=now,
                    )
                )
            result_baseline = _confirm_baseline_in_transaction(
                conn,
                dataset_id,
                candidate_ids=candidate_ids,
                confirmed_by=actor,
                confirmation_note=normalized_note,
                now=now,
            )
            result_baseline_version_id = str(result_baseline["baseline_version_id"])
            _copy_alert_rules_to_new_baseline(
                conn,
                dataset_id,
                old_baseline_version_id,
                result_baseline_version_id,
                actor=actor,
            )
        conn.execute(
            """
            INSERT INTO investment_post_judgments
                (judgment_id, dataset_id, event_id, decision, note, actor,
                 replacement_observation_ids_json, result_baseline_version_id, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                judgment_id,
                dataset_id,
                event_id,
                normalized_decision,
                normalized_note,
                actor or None,
                _json(replacement_ids),
                result_baseline_version_id,
                now,
            ),
        )
        event_status = "closed" if normalized_decision == "end_tracking" else "reviewed"
        conn.execute(
            """
            UPDATE investment_post_events SET status=?, updated_at=?
            WHERE dataset_id=? AND event_id=?
            """,
            (event_status, now, dataset_id, event_id),
        )
        if normalized_decision == "end_tracking":
            conn.execute(
                """
                UPDATE investment_tracking_targets
                SET tracking_status='ended', updated_at=? WHERE dataset_id=?
                """,
                (now, dataset_id),
            )
            conn.execute(
                """
                UPDATE investment_post_alerts SET status='resolved', updated_at=?
                WHERE dataset_id=? AND event_id=? AND status IN ('new', 'acknowledged')
                """,
                (now, dataset_id, event_id),
            )
        judgment = conn.execute(
            "SELECT * FROM investment_post_judgments WHERE judgment_id=?",
            (judgment_id,),
        ).fetchone()
        conn.commit()
        assert judgment is not None
        return _judgment_payload(judgment)


def _daily_settings_payload(row: sqlite3.Row | None, dataset_id: str) -> dict[str, Any]:
    payload = {
        "dataset_id": dataset_id,
        **DEFAULT_DAILY_SETTINGS,
        "applies_to_future_snapshots": True,
    }
    payload.update(
        {
            "last_sync_attempt_at": None,
            "last_sync_status": "",
            "created_at": None,
            "updated_at": None,
        }
    )
    if row is None:
        return payload
    for key in DEFAULT_DAILY_SETTINGS:
        payload[key] = bool(row[key]) if key == "enabled" else row[key]
    payload.update(
        {
            "last_sync_attempt_at": row["last_sync_attempt_at"],
            "last_sync_status": str(row["last_sync_status"] or ""),
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }
    )
    return payload


def _daily_snapshot_payload(row: sqlite3.Row | None) -> dict[str, Any] | None:
    if row is None:
        return None
    close = float(row["close"])
    position_quantity = row["position_quantity"]
    position_return_pct = row["position_return_pct"]
    return {
        "snapshot_id": str(row["snapshot_id"]),
        "dataset_id": str(row["dataset_id"]),
        "trade_date": str(row["trade_date"]),
        "source": str(row["source"] or ""),
        "currency": str(row["currency"] or ""),
        "open": row["open"],
        "high": row["high"],
        "low": row["low"],
        "close": close,
        "prev_close": row["prev_close"],
        "change_pct": row["change_pct"],
        "volume": row["volume"],
        "amount": row["amount"],
        "market_cap": row["market_cap"],
        "buy_cost": row["buy_cost"],
        "position_quantity": row["position_quantity"],
        "invested_amount": row["invested_amount"],
        "target_price": row["target_price"],
        "daily_change_threshold_pct": row["daily_change_threshold_pct"],
        "cost_drawdown_threshold_pct": row["cost_drawdown_threshold_pct"],
        "max_drawdown_threshold_pct": row["max_drawdown_threshold_pct"],
        "market_value": (
            close * float(position_quantity) if position_quantity is not None else None
        ),
        "unrealized_pnl": row["unrealized_pnl"],
        "position_return_pct": position_return_pct,
        "cost_drawdown_pct": (
            min(float(position_return_pct), 0.0) if position_return_pct is not None else None
        ),
        "target_gap_pct": row["target_gap_pct"],
        "peak_close": row["peak_close"],
        "max_drawdown_pct": row["max_drawdown_pct"],
        "status": str(row["status"]),
        "alerts": _decode(row["alerts_json"], []),
        "provider_attempts": _decode(row["provider_attempts_json"], []),
        "synced_at": str(row["synced_at"]),
        "created_at": str(row["created_at"]),
        "updated_at": str(row["updated_at"]),
    }


def _parse_daily_date(value: Any, field: str) -> date:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    text = str(value or "").strip()
    try:
        return date.fromisoformat(text)
    except ValueError as exc:
        raise ValueError(f"{field} must use YYYY-MM-DD format") from exc


def _daily_number(
    value: Any,
    field: str,
    *,
    positive: bool = False,
) -> float | None:
    number = _validate_numeric(value)
    if number is None:
        return None
    if positive and number <= 0:
        raise ValueError(f"{field} must be greater than zero")
    if not positive and number < 0:
        raise ValueError(f"{field} must not be negative")
    return number


def get_daily_settings(collection_db: Path, dataset_id: str) -> dict[str, Any]:
    with _connect(collection_db) as conn:
        ensure_investment_tracking_schema(conn)
        row = conn.execute(
            "SELECT * FROM investment_daily_settings WHERE dataset_id=?", (dataset_id,)
        ).fetchone()
        return _daily_settings_payload(row, dataset_id)


def _daily_alert(
    dataset_id: str,
    trade_date: str,
    alert_type: str,
    *,
    actual_pct: float,
    threshold_pct: float,
    message: str,
) -> dict[str, Any]:
    titles = {
        "daily_change": "日涨跌幅预警",
        "cost_drawdown": "成本回撤预警",
        "max_drawdown": "峰值回撤预警",
    }
    return {
        "alert_id": f"ida_{_digest(dataset_id, trade_date, alert_type)}",
        "alert_type": alert_type,
        "type": alert_type,
        "title": titles.get(alert_type, "日频预警"),
        "severity": (
            "critical" if threshold_pct > 0 and abs(actual_pct) >= threshold_pct * 2 else "warning"
        ),
        "actual_pct": actual_pct,
        "actual_value": actual_pct,
        "threshold_pct": threshold_pct,
        "threshold": threshold_pct,
        "message": message,
    }


def _derived_daily_values(
    *,
    dataset_id: str,
    trade_date: str,
    close: float,
    prev_close: float | None,
    reported_change_pct: float | None,
    peak_close: float,
    settings: dict[str, Any],
) -> dict[str, Any]:
    change_pct = reported_change_pct
    if prev_close is not None and prev_close > 0:
        change_pct = (close - prev_close) / prev_close * 100.0
    max_drawdown_pct = (close - peak_close) / peak_close * 100.0 if peak_close > 0 else None
    buy_cost = settings.get("buy_cost")
    position_quantity = settings.get("position_quantity")
    invested_amount = settings.get("invested_amount")
    target_price = settings.get("target_price")
    if buy_cost is None and position_quantity not in (None, 0) and invested_amount is not None:
        buy_cost = float(invested_amount) / float(position_quantity)
    if invested_amount is None and buy_cost is not None and position_quantity is not None:
        invested_amount = float(buy_cost) * float(position_quantity)
    position_return_pct = (
        (close - float(buy_cost)) / float(buy_cost) * 100.0
        if buy_cost is not None and float(buy_cost) > 0
        else None
    )
    unrealized_pnl = None
    if buy_cost is not None and position_quantity is not None:
        unrealized_pnl = (close - float(buy_cost)) * float(position_quantity)
    elif invested_amount is not None and position_return_pct is not None:
        unrealized_pnl = float(invested_amount) * position_return_pct / 100.0
    target_gap_pct = (
        (float(target_price) - close) / close * 100.0
        if target_price is not None and close > 0
        else None
    )

    alerts: list[dict[str, Any]] = []
    daily_threshold = settings.get("daily_change_threshold_pct")
    if (
        daily_threshold is not None
        and change_pct is not None
        and abs(change_pct) >= float(daily_threshold)
    ):
        alerts.append(
            _daily_alert(
                dataset_id,
                trade_date,
                "daily_change",
                actual_pct=change_pct,
                threshold_pct=float(daily_threshold),
                message=(f"日涨跌幅 {change_pct:.2f}% 已超过阈值 {float(daily_threshold):.2f}%"),
            )
        )
    cost_threshold = settings.get("cost_drawdown_threshold_pct")
    if (
        cost_threshold is not None
        and position_return_pct is not None
        and position_return_pct <= -float(cost_threshold)
    ):
        alerts.append(
            _daily_alert(
                dataset_id,
                trade_date,
                "cost_drawdown",
                actual_pct=position_return_pct,
                threshold_pct=float(cost_threshold),
                message=(
                    f"相对买入成本回撤 {abs(position_return_pct):.2f}% 已超过阈值 "
                    f"{float(cost_threshold):.2f}%"
                ),
            )
        )
    max_threshold = settings.get("max_drawdown_threshold_pct")
    if (
        max_threshold is not None
        and max_drawdown_pct is not None
        and max_drawdown_pct <= -float(max_threshold)
    ):
        alerts.append(
            _daily_alert(
                dataset_id,
                trade_date,
                "max_drawdown",
                actual_pct=max_drawdown_pct,
                threshold_pct=float(max_threshold),
                message=(
                    f"跟踪期峰值回撤 {abs(max_drawdown_pct):.2f}% 已超过阈值 "
                    f"{float(max_threshold):.2f}%"
                ),
            )
        )

    has_reference = buy_cost is not None or target_price is not None
    target_reached = target_price is not None and close >= float(target_price)
    status = (
        "alert"
        if alerts
        else "target_reached"
        if target_reached
        else "normal"
        if has_reference
        else "incomplete"
    )
    return {
        "prev_close": prev_close,
        "change_pct": change_pct,
        "buy_cost": buy_cost,
        "position_quantity": position_quantity,
        "invested_amount": invested_amount,
        "target_price": target_price,
        "unrealized_pnl": unrealized_pnl,
        "position_return_pct": position_return_pct,
        "target_gap_pct": target_gap_pct,
        "peak_close": peak_close,
        "max_drawdown_pct": max_drawdown_pct,
        "status": status,
        "alerts": alerts,
    }


def _recalculate_daily_snapshots(
    conn: sqlite3.Connection,
    dataset_id: str,
    *,
    now: str,
    settings_override: dict[str, Any] | None = None,
    update_from_date: str | None = None,
) -> int:
    rows = conn.execute(
        """
        SELECT * FROM investment_daily_snapshots
        WHERE dataset_id=? ORDER BY trade_date, snapshot_id
        """,
        (dataset_id,),
    ).fetchall()
    previous_close: float | None = None
    peak_close: float | None = None
    for row in rows:
        close = float(row["close"])
        peak_close = close if peak_close is None else max(peak_close, close)
        row_settings = settings_override or {
            "buy_cost": row["buy_cost"],
            "position_quantity": row["position_quantity"],
            "invested_amount": row["invested_amount"],
            "target_price": row["target_price"],
            "daily_change_threshold_pct": row["daily_change_threshold_pct"],
            "cost_drawdown_threshold_pct": row["cost_drawdown_threshold_pct"],
            "max_drawdown_threshold_pct": row["max_drawdown_threshold_pct"],
        }
        derived = _derived_daily_values(
            dataset_id=dataset_id,
            trade_date=str(row["trade_date"]),
            close=close,
            prev_close=previous_close,
            reported_change_pct=row["reported_change_pct"],
            peak_close=peak_close,
            settings=row_settings,
        )
        if update_from_date is not None and str(row["trade_date"]) < update_from_date:
            previous_close = close
            continue
        conn.execute(
            """
            UPDATE investment_daily_snapshots
            SET prev_close=?, change_pct=?, buy_cost=?, position_quantity=?,
                invested_amount=?, target_price=?, daily_change_threshold_pct=?,
                cost_drawdown_threshold_pct=?, max_drawdown_threshold_pct=?,
                unrealized_pnl=?, position_return_pct=?, target_gap_pct=?,
                peak_close=?, max_drawdown_pct=?, status=?, alerts_json=?, updated_at=?
            WHERE snapshot_id=?
            """,
            (
                derived["prev_close"],
                derived["change_pct"],
                derived["buy_cost"],
                derived["position_quantity"],
                derived["invested_amount"],
                derived["target_price"],
                row_settings.get("daily_change_threshold_pct"),
                row_settings.get("cost_drawdown_threshold_pct"),
                row_settings.get("max_drawdown_threshold_pct"),
                derived["unrealized_pnl"],
                derived["position_return_pct"],
                derived["target_gap_pct"],
                derived["peak_close"],
                derived["max_drawdown_pct"],
                derived["status"],
                _json(derived["alerts"]),
                now,
                row["snapshot_id"],
            ),
        )
        previous_close = close
    return len(rows)


def put_daily_settings(
    collection_db: Path,
    dataset_id: str,
    payload: dict[str, Any],
) -> dict[str, Any]:
    unsupported = set(payload) - set(DEFAULT_DAILY_SETTINGS)
    if unsupported:
        raise ValueError(f"unsupported daily setting: {sorted(unsupported)[0]}")
    now = _now_iso()
    with _connect(collection_db) as conn:
        ensure_investment_tracking_schema(conn)
        conn.execute("BEGIN IMMEDIATE")
        target = conn.execute(
            "SELECT 1 FROM investment_tracking_targets WHERE dataset_id=?", (dataset_id,)
        ).fetchone()
        if target is None:
            raise InvestmentTrackingNotFoundError("investment tracking target not found")
        row = conn.execute(
            "SELECT * FROM investment_daily_settings WHERE dataset_id=?", (dataset_id,)
        ).fetchone()
        merged = _daily_settings_payload(row, dataset_id)
        merged.update(payload)
        merged["enabled"] = bool(merged["enabled"])
        merged["buy_cost"] = _daily_number(merged["buy_cost"], "buy_cost", positive=True)
        merged["position_quantity"] = _daily_number(
            merged["position_quantity"], "position_quantity"
        )
        merged["invested_amount"] = _daily_number(merged["invested_amount"], "invested_amount")
        merged["target_price"] = _daily_number(
            merged["target_price"], "target_price", positive=True
        )
        for field in (
            "daily_change_threshold_pct",
            "cost_drawdown_threshold_pct",
            "max_drawdown_threshold_pct",
        ):
            merged[field] = _daily_number(merged[field], field, positive=True)
        created_at = str(row["created_at"]) if row is not None else now
        conn.execute(
            """
            INSERT INTO investment_daily_settings
                (dataset_id, enabled, buy_cost, position_quantity, invested_amount,
                 target_price, daily_change_threshold_pct,
                 cost_drawdown_threshold_pct, max_drawdown_threshold_pct,
                 last_sync_attempt_at, last_sync_status, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(dataset_id) DO UPDATE SET
                enabled=excluded.enabled,
                buy_cost=excluded.buy_cost,
                position_quantity=excluded.position_quantity,
                invested_amount=excluded.invested_amount,
                target_price=excluded.target_price,
                daily_change_threshold_pct=excluded.daily_change_threshold_pct,
                cost_drawdown_threshold_pct=excluded.cost_drawdown_threshold_pct,
                max_drawdown_threshold_pct=excluded.max_drawdown_threshold_pct,
                updated_at=excluded.updated_at
            """,
            (
                dataset_id,
                int(merged["enabled"]),
                merged["buy_cost"],
                merged["position_quantity"],
                merged["invested_amount"],
                merged["target_price"],
                merged["daily_change_threshold_pct"],
                merged["cost_drawdown_threshold_pct"],
                merged["max_drawdown_threshold_pct"],
                merged.get("last_sync_attempt_at"),
                merged.get("last_sync_status") or "",
                created_at,
                now,
            ),
        )
        stored = conn.execute(
            "SELECT * FROM investment_daily_settings WHERE dataset_id=?", (dataset_id,)
        ).fetchone()
        assert stored is not None
        settings = _daily_settings_payload(stored, dataset_id)
        if row is None:
            _recalculate_daily_snapshots(
                conn,
                dataset_id,
                now=now,
                settings_override=settings,
            )
        conn.commit()
        return settings


def list_daily_snapshots(
    collection_db: Path,
    dataset_id: str,
    *,
    date_from: date | str | None = None,
    date_to: date | str | None = None,
    limit: int = 180,
) -> list[dict[str, Any]]:
    if not 1 <= int(limit) <= 1_000:
        raise ValueError("limit must be between 1 and 1000")
    start = _parse_daily_date(date_from, "date_from") if date_from is not None else None
    end = _parse_daily_date(date_to, "date_to") if date_to is not None else None
    if start is not None and end is not None and start > end:
        raise ValueError("date_from must not be after date_to")
    clauses = ["dataset_id=?"]
    params: list[Any] = [dataset_id]
    if start is not None:
        clauses.append("trade_date>=?")
        params.append(start.isoformat())
    if end is not None:
        clauses.append("trade_date<=?")
        params.append(end.isoformat())
    params.append(int(limit))
    with _connect(collection_db) as conn:
        ensure_investment_tracking_schema(conn)
        rows = conn.execute(
            f"""
            SELECT * FROM investment_daily_snapshots
            WHERE {" AND ".join(clauses)}
            ORDER BY trade_date DESC, snapshot_id DESC LIMIT ?
            """,
            params,
        ).fetchall()
    return [
        payload for row in reversed(rows) if (payload := _daily_snapshot_payload(row)) is not None
    ]


def get_latest_daily_snapshot(collection_db: Path, dataset_id: str) -> dict[str, Any] | None:
    with _connect(collection_db) as conn:
        ensure_investment_tracking_schema(conn)
        row = conn.execute(
            """
            SELECT * FROM investment_daily_snapshots
            WHERE dataset_id=? ORDER BY trade_date DESC, snapshot_id DESC LIMIT 1
            """,
            (dataset_id,),
        ).fetchone()
        return _daily_snapshot_payload(row)


def _normalized_daily_bar(value: Any) -> dict[str, Any] | None:
    if not isinstance(value, dict):
        return None
    raw_date = value.get("trade_date", value.get("date"))
    try:
        trade_date = _parse_daily_date(raw_date, "trade_date")
    except ValueError:
        return None
    close = _validate_numeric(value.get("close"))
    if close is None or close <= 0:
        return None

    def optional_number(*keys: str) -> float | None:
        for key in keys:
            if key in value:
                try:
                    return _validate_numeric(value.get(key))
                except ValueError:
                    return None
        return None

    return {
        "trade_date": trade_date,
        "open": optional_number("open"),
        "high": optional_number("high"),
        "low": optional_number("low"),
        "close": close,
        "reported_change_pct": optional_number("change_pct", "changeRatio", "change_ratio"),
        "volume": optional_number("volume"),
        "amount": optional_number("amount", "turnover"),
        "market_cap": optional_number("market_cap", "marketCap", "total_market_cap"),
    }


def _daily_market_profile(
    *,
    market: str = "",
    exchange: str = "",
    ticker: str = "",
) -> tuple[ZoneInfo, str]:
    market_text = f"{market} {exchange} {ticker}".strip().casefold()
    is_hong_kong = (
        "港" in market_text
        or "hong kong" in market_text
        or "hong_kong" in market_text
        or re.search(r"(?:^|[.\s])hk(?:$|[.\s])", market_text) is not None
    )
    return (
        ZoneInfo("Asia/Hong_Kong" if is_hong_kong else "Asia/Shanghai"),
        "16:45" if is_hong_kong else "15:10",
    )


def _market_clock(
    trade_date: date | str | None,
    *,
    now: datetime | None,
    market: str = "",
    exchange: str = "",
    ticker: str = "",
) -> tuple[date, str]:
    market_timezone, market_close = _daily_market_profile(
        market=market,
        exchange=exchange,
        ticker=ticker,
    )
    local_now = (now or datetime.now(timezone.utc)).astimezone(market_timezone)
    requested = (
        _parse_daily_date(trade_date, "trade_date") if trade_date is not None else local_now.date()
    )
    if trade_date is not None and requested > local_now.date():
        raise ValueError("trade_date must not be in the future for the target market")
    if requested.weekday() >= 5:
        if trade_date is not None:
            return requested, "skipped_non_trading_day"
        effective = requested
        while effective.weekday() >= 5:
            effective -= timedelta(days=1)
        return effective, "weekend_backfill"
    if (
        requested == local_now.date()
        and local_now.time() < datetime.strptime(market_close, "%H:%M").time()
    ):
        effective = requested - timedelta(days=1)
        while effective.weekday() >= 5:
            effective -= timedelta(days=1)
        return effective, "market_not_closed"
    return requested, "closed"


def _ensure_daily_settings_row(
    conn: sqlite3.Connection,
    dataset_id: str,
    *,
    now: str,
) -> None:
    """Persist defaults so manual sync attempts remain visible even before opt-in."""

    conn.execute(
        """
        INSERT INTO investment_daily_settings
            (dataset_id, enabled, buy_cost, position_quantity, invested_amount,
             target_price, daily_change_threshold_pct,
             cost_drawdown_threshold_pct, max_drawdown_threshold_pct,
             last_sync_attempt_at, last_sync_status, created_at, updated_at)
        VALUES (?, 0, NULL, NULL, NULL, NULL, ?, ?, ?, NULL, '', ?, ?)
        ON CONFLICT(dataset_id) DO NOTHING
        """,
        (
            dataset_id,
            DEFAULT_DAILY_SETTINGS["daily_change_threshold_pct"],
            DEFAULT_DAILY_SETTINGS["cost_drawdown_threshold_pct"],
            DEFAULT_DAILY_SETTINGS["max_drawdown_threshold_pct"],
            now,
            now,
        ),
    )


def _mark_daily_sync_attempt(
    collection_db: Path,
    dataset_id: str,
    *,
    status: str,
    attempted_at: str,
) -> None:
    with _connect(collection_db) as conn:
        ensure_investment_tracking_schema(conn)
        _ensure_daily_settings_row(conn, dataset_id, now=attempted_at)
        conn.execute(
            """
            UPDATE investment_daily_settings
            SET last_sync_attempt_at=?, last_sync_status=?
            WHERE dataset_id=?
              AND (last_sync_attempt_at IS NULL OR last_sync_attempt_at<=?)
            """,
            (attempted_at, status, dataset_id, attempted_at),
        )
        conn.commit()


def sync_daily_snapshots(
    collection_db: Path,
    dataset_id: str,
    *,
    provider: Any | None = None,
    trade_date: date | str | None = None,
    force: bool = False,
    now: datetime | None = None,
    initial_lookback_days: int = 120,
) -> dict[str, Any]:
    """Fetch complete daily bars and atomically upsert/recalculate snapshots."""

    attempted_at = (now or datetime.now(timezone.utc)).astimezone(timezone.utc).isoformat()
    with _connect(collection_db) as conn:
        ensure_investment_tracking_schema(conn)
        target = conn.execute(
            "SELECT * FROM investment_tracking_targets WHERE dataset_id=?", (dataset_id,)
        ).fetchone()
        if target is None:
            raise InvestmentTrackingNotFoundError("investment tracking target not found")
        ticker = str(target["company_ticker"] or "").strip()
        target_currency = str(target["currency"] or "").strip()
        target_market = str(target["market"] or "").strip()
        target_exchange = str(target["exchange"] or "").strip()
    effective_date, calendar_status = _market_clock(
        trade_date,
        now=now,
        market=target_market,
        exchange=target_exchange,
        ticker=ticker,
    )
    market_timezone, _market_close = _daily_market_profile(
        market=target_market,
        exchange=target_exchange,
        ticker=ticker,
    )
    requested_date = (
        _parse_daily_date(trade_date, "trade_date")
        if trade_date is not None
        else (now or datetime.now(timezone.utc)).astimezone(market_timezone).date()
    )
    if calendar_status == "skipped_non_trading_day":
        _mark_daily_sync_attempt(
            collection_db,
            dataset_id,
            status=calendar_status,
            attempted_at=attempted_at,
        )
        return {
            "snapshot": get_latest_daily_snapshot(collection_db, dataset_id),
            "summary": {
                "status": calendar_status,
                "requested_trade_date": requested_date.isoformat(),
                "effective_trade_date": None,
                "inserted": 0,
                "updated": 0,
                "count": 0,
            },
        }

    with _connect(collection_db) as conn:
        ensure_investment_tracking_schema(conn)
        settings_row = conn.execute(
            "SELECT * FROM investment_daily_settings WHERE dataset_id=?", (dataset_id,)
        ).fetchone()
        settings = _daily_settings_payload(settings_row, dataset_id)
        latest_row = conn.execute(
            """
            SELECT * FROM investment_daily_snapshots
            WHERE dataset_id=? ORDER BY trade_date DESC LIMIT 1
            """,
            (dataset_id,),
        ).fetchone()
        exact_row = conn.execute(
            """
            SELECT * FROM investment_daily_snapshots
            WHERE dataset_id=? AND trade_date=?
            """,
            (dataset_id, effective_date.isoformat()),
        ).fetchone()
    if not ticker:
        raise InvestmentTrackingConflictError("investment tracking target has no security code")
    if exact_row is not None and not force:
        status = (
            calendar_status
            if calendar_status in {"weekend_backfill", "market_not_closed"}
            else "already_synced"
        )
        _mark_daily_sync_attempt(
            collection_db, dataset_id, status=status, attempted_at=attempted_at
        )
        return {
            "snapshot": _daily_snapshot_payload(exact_row),
            "summary": {
                "status": status,
                "requested_trade_date": requested_date.isoformat(),
                "effective_trade_date": effective_date.isoformat(),
                "inserted": 0,
                "updated": 0,
                "count": 0,
            },
        }

    latest_date = (
        _parse_daily_date(latest_row["trade_date"], "trade_date")
        if latest_row is not None
        else None
    )
    if latest_date is None or latest_date >= effective_date:
        start_date = effective_date - timedelta(days=max(1, initial_lookback_days))
    else:
        start_date = latest_date - timedelta(days=1)
    if provider is None:
        from omnigent.server.private_fund_valuation_metrics import (
            default_market_data_provider,
        )

        provider = default_market_data_provider()
    try:
        fetched = provider.fetch_daily_prices(
            ticker=ticker,
            start_date=start_date,
            end_date=effective_date,
        )
    except Exception as exc:  # noqa: BLE001 - provider failure is a non-destructive result
        _mark_daily_sync_attempt(
            collection_db,
            dataset_id,
            status="provider_error",
            attempted_at=attempted_at,
        )
        return {
            "snapshot": get_latest_daily_snapshot(collection_db, dataset_id),
            "summary": {
                "status": "provider_error",
                "requested_trade_date": requested_date.isoformat(),
                "effective_trade_date": effective_date.isoformat(),
                "inserted": 0,
                "updated": 0,
                "count": 0,
                "message": f"行情源请求失败（{type(exc).__name__}）",
            },
        }
    if not isinstance(fetched, dict):
        fetched = {}
    normalized_by_date: dict[date, dict[str, Any]] = {}
    for raw_bar in fetched.get("bars") or []:
        try:
            bar = _normalized_daily_bar(raw_bar)
        except (TypeError, ValueError):
            bar = None
        if bar is None:
            continue
        bar_date = bar["trade_date"]
        if start_date <= bar_date <= effective_date:
            normalized_by_date[bar_date] = bar
    target_bar_available = effective_date in normalized_by_date
    if not normalized_by_date:
        _mark_daily_sync_attempt(
            collection_db, dataset_id, status="no_data", attempted_at=attempted_at
        )
        return {
            "snapshot": get_latest_daily_snapshot(collection_db, dataset_id),
            "summary": {
                "status": "no_data",
                "requested_trade_date": requested_date.isoformat(),
                "effective_trade_date": effective_date.isoformat(),
                "inserted": 0,
                "updated": 0,
                "count": 0,
                "message": "行情源未返回任何可用的完整日线数据",
            },
        }

    source = _clean_optional(
        fetched.get("source") or fetched.get("provider") or getattr(provider, "name", ""),
        max_length=240,
    )
    currency = _clean_optional(fetched.get("currency") or target_currency, max_length=12)
    attempts = fetched.get("provider_attempts")
    if not isinstance(attempts, list):
        attempts = []
    metadata = {
        key: fetched.get(key)
        for key in (
            "provider",
            "provider_symbol",
            "canonical_ticker",
            "exchange",
            "adjustment",
        )
        if fetched.get(key) is not None
    }
    inserted = 0
    updated = 0
    affected_dates: list[str] = []
    with _connect(collection_db) as conn:
        ensure_investment_tracking_schema(conn)
        conn.execute("BEGIN IMMEDIATE")
        current_target = conn.execute(
            "SELECT * FROM investment_tracking_targets WHERE dataset_id=?", (dataset_id,)
        ).fetchone()
        if current_target is None:
            raise InvestmentTrackingNotFoundError("investment tracking target not found")
        if _ticker_identity(
            current_target["company_ticker"], current_target["exchange"]
        ) != _ticker_identity(ticker, target_exchange):
            raise InvestmentTrackingConflictError(
                "security code changed while daily prices were being fetched"
            )
        current_settings_row = conn.execute(
            "SELECT * FROM investment_daily_settings WHERE dataset_id=?", (dataset_id,)
        ).fetchone()
        settings = _daily_settings_payload(current_settings_row, dataset_id)
        for bar_date in sorted(normalized_by_date):
            bar = normalized_by_date[bar_date]
            existing = conn.execute(
                """
                SELECT snapshot_id FROM investment_daily_snapshots
                WHERE dataset_id=? AND trade_date=?
                """,
                (dataset_id, bar_date.isoformat()),
            ).fetchone()
            if existing is not None and not force:
                continue
            snapshot_id = (
                str(existing["snapshot_id"])
                if existing is not None
                else f"ids_{_digest(dataset_id, bar_date.isoformat())}"
            )
            created_at = attempted_at
            if existing is not None:
                created = conn.execute(
                    "SELECT created_at FROM investment_daily_snapshots WHERE snapshot_id=?",
                    (snapshot_id,),
                ).fetchone()
                if created is not None:
                    created_at = str(created["created_at"])
            conn.execute(
                """
                INSERT INTO investment_daily_snapshots
                    (snapshot_id, dataset_id, trade_date, source, currency,
                     open, high, low, close, reported_change_pct, volume, amount,
                     market_cap, buy_cost, position_quantity, invested_amount,
                     target_price, daily_change_threshold_pct,
                     cost_drawdown_threshold_pct, max_drawdown_threshold_pct,
                     status, alerts_json, provider_attempts_json, raw_metadata_json,
                     synced_at, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?,
                        'incomplete', '[]', ?, ?, ?, ?, ?)
                ON CONFLICT(dataset_id, trade_date) DO UPDATE SET
                    source=excluded.source,
                    currency=excluded.currency,
                    open=excluded.open,
                    high=excluded.high,
                    low=excluded.low,
                    close=excluded.close,
                    reported_change_pct=excluded.reported_change_pct,
                    volume=excluded.volume,
                    amount=excluded.amount,
                    market_cap=excluded.market_cap,
                    provider_attempts_json=excluded.provider_attempts_json,
                    raw_metadata_json=excluded.raw_metadata_json,
                    synced_at=excluded.synced_at,
                    updated_at=excluded.updated_at
                """,
                (
                    snapshot_id,
                    dataset_id,
                    bar_date.isoformat(),
                    source,
                    currency,
                    bar["open"],
                    bar["high"],
                    bar["low"],
                    bar["close"],
                    bar["reported_change_pct"],
                    bar["volume"],
                    bar["amount"],
                    bar["market_cap"],
                    settings["buy_cost"],
                    settings["position_quantity"],
                    settings["invested_amount"],
                    settings["target_price"],
                    settings["daily_change_threshold_pct"],
                    settings["cost_drawdown_threshold_pct"],
                    settings["max_drawdown_threshold_pct"],
                    _json(attempts),
                    _json(metadata),
                    attempted_at,
                    created_at,
                    attempted_at,
                ),
            )
            if existing is None:
                inserted += 1
            else:
                updated += 1
            affected_dates.append(bar_date.isoformat())
        if affected_dates:
            _recalculate_daily_snapshots(
                conn,
                dataset_id,
                now=attempted_at,
                update_from_date=min(affected_dates),
            )
        sync_status = "completed" if target_bar_available else "delayed_or_no_data"
        _ensure_daily_settings_row(conn, dataset_id, now=attempted_at)
        conn.execute(
            """
            UPDATE investment_daily_settings
            SET last_sync_attempt_at=?, last_sync_status=?
            WHERE dataset_id=?
              AND (last_sync_attempt_at IS NULL OR last_sync_attempt_at<=?)
            """,
            (attempted_at, sync_status, dataset_id, attempted_at),
        )
        if target_bar_available:
            result_row = conn.execute(
                """
                SELECT * FROM investment_daily_snapshots
                WHERE dataset_id=? AND trade_date=?
                """,
                (dataset_id, effective_date.isoformat()),
            ).fetchone()
        else:
            result_row = conn.execute(
                """
                SELECT * FROM investment_daily_snapshots
                WHERE dataset_id=? ORDER BY trade_date DESC LIMIT 1
                """,
                (dataset_id,),
            ).fetchone()
        conn.commit()
    return {
        "snapshot": _daily_snapshot_payload(result_row),
        "summary": {
            "status": sync_status,
            "calendar_status": calendar_status,
            "requested_trade_date": requested_date.isoformat(),
            "effective_trade_date": effective_date.isoformat(),
            "date_from": start_date.isoformat(),
            "date_to": effective_date.isoformat(),
            "inserted": inserted,
            "updated": updated,
            "count": inserted + updated,
            "message": (
                "行情源尚未返回目标交易日数据，已保存此前可用的历史日线"
                if not target_bar_available
                else ""
            ),
        },
    }


def sync_enabled_daily_snapshots(
    collection_db: Path,
    dataset_id: str,
    *,
    provider: Any | None = None,
    now: datetime | None = None,
    minimum_interval_seconds: int = 900,
    no_data_backoff_seconds: int = 1_800,
    provider_error_backoff_seconds: int = 3_600,
    idle_backoff_seconds: int = 3_600,
) -> dict[str, Any] | None:
    """Run a due automatic sync, returning ``None`` when disabled or throttled."""

    current = now or datetime.now(timezone.utc)
    with _connect(collection_db) as conn:
        ensure_investment_tracking_schema(conn)
        row = conn.execute(
            """
            SELECT s.*, t.tracking_status, t.market, t.exchange, t.company_ticker,
                   (SELECT MAX(d.trade_date)
                    FROM investment_daily_snapshots d
                    WHERE d.dataset_id=s.dataset_id) AS latest_trade_date
            FROM investment_daily_settings s
            JOIN investment_tracking_targets t ON t.dataset_id=s.dataset_id
            WHERE s.dataset_id=?
            """,
            (dataset_id,),
        ).fetchone()
    if row is None or not bool(row["enabled"]) or str(row["tracking_status"]) != "active":
        return None
    last_attempt = row["last_sync_attempt_at"]
    if last_attempt:
        try:
            previous = datetime.fromisoformat(str(last_attempt))
            if previous.tzinfo is None:
                previous = previous.replace(tzinfo=timezone.utc)
            elapsed_seconds = (
                current.astimezone(timezone.utc) - previous.astimezone(timezone.utc)
            ).total_seconds()
            interval_seconds = max(60, int(minimum_interval_seconds))
            last_status = str(row["last_sync_status"] or "")
            if last_status in {"no_data", "delayed_or_no_data"}:
                interval_seconds = max(interval_seconds, int(no_data_backoff_seconds))
            elif last_status == "provider_error":
                interval_seconds = max(interval_seconds, int(provider_error_backoff_seconds))
            elif last_status in {
                "already_synced",
                "weekend_backfill",
                "market_not_closed",
            }:
                interval_seconds = max(interval_seconds, int(idle_backoff_seconds))
                due_date, market_status = _market_clock(
                    None,
                    now=current,
                    market=str(row["market"] or ""),
                    exchange=str(row["exchange"] or ""),
                    ticker=str(row["company_ticker"] or ""),
                )
                latest_trade_date = str(row["latest_trade_date"] or "")
                if market_status == "closed" and latest_trade_date < due_date.isoformat():
                    interval_seconds = max(60, int(minimum_interval_seconds))
            if elapsed_seconds < interval_seconds:
                return None
        except ValueError:
            pass
    return sync_daily_snapshots(
        collection_db,
        dataset_id,
        provider=provider,
        now=current,
    )
