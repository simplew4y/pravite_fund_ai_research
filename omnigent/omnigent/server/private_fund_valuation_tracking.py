"""Durable valuation-model snapshots, diffs, jobs, rules, and alerts.

This module deliberately stays separate from ``private_fund_tracking``.  The
generic tracker extracts narrative research items; valuation tracking needs a
model-series boundary and deterministic comparisons across thousands of Excel
facts.  Excel files remain immutable evidence.  This first version reads the
facts already produced by the private-fund ingest pipeline and never executes
macros or rewrites a workbook.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
import sqlite3
import unicodedata
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from omnigent.server import (
    private_fund_valuation_impact_agent,
    private_fund_valuation_metrics,
    private_fund_valuation_overview,
)

VALUATION_TRACKING_SCHEMA_VERSION = 4
VALUATION_ANALYZER_VERSION = "valuation-tracking-v1"
ALERT_STATUSES = frozenset({"new", "acknowledged", "dismissed", "snoozed"})
JOB_STATUSES = frozenset({"queued", "running", "completed", "failed"})
VALUATION_MODEL_SUBTYPES = frozenset(
    {
        "dcf_model",
        "comparable_company_model",
        "financial_forecast_model",
        "integrated_valuation_model",
    }
)
MATERIALITY_RANK = {"low": 0, "medium": 1, "high": 2, "critical": 3}
_RETRY_DELAYS_SECONDS = (30, 120, 600)
SECURITY_DIRECTORY_CACHE_TTL_HOURS = 24


def _current_user_locale() -> str:
    from omnigent.server.private_fund_locale import read_user_locale
    from omnigent.server.private_fund_tenant import current_tenant

    tenant = current_tenant()
    if tenant is None:
        return "zh-CN"
    try:
        return read_user_locale(tenant.data_namespace)
    except ValueError:
        return "zh-CN"


_METRIC_PROFILES: tuple[tuple[str, str, tuple[str, ...]], ...] = (
    (
        "target_price",
        "output",
        (
            "target price",
            "price target",
            "目标价",
            "目标价格",
            "implied share price",
            "fair value per share",
            "每股价值",
        ),
    ),
    (
        "enterprise_value",
        "output",
        ("enterprise value", "企业价值", "ev value", "implied ev"),
    ),
    (
        "equity_value",
        "output",
        ("equity value", "股权价值", "market value of equity", "implied equity"),
    ),
    (
        "upside_downside",
        "output",
        ("upside", "downside", "上涨空间", "下跌空间", "return potential"),
    ),
    ("wacc", "assumption", ("wacc", "weighted average cost of capital", "加权平均资本成本")),
    (
        "terminal_growth",
        "assumption",
        ("terminal growth", "perpetual growth", "永续增长", "永续增长率"),
    ),
    (
        "risk_free_rate",
        "assumption",
        ("risk free rate", "risk-free rate", "无风险利率"),
    ),
    ("cost_of_debt", "assumption", ("cost of debt", "债务成本", "借款成本")),
    ("beta", "assumption", ("beta", "贝塔")),
    ("tax_rate", "assumption", ("tax rate", "effective tax", "税率", "所得税率")),
    ("net_debt", "assumption", ("net debt", "净债务", "net cash", "净现金")),
    (
        "shares_outstanding",
        "assumption",
        ("shares outstanding", "diluted shares", "share count", "总股本", "稀释股本"),
    ),
    ("revenue", "forecast", ("revenue", "sales", "turnover", "营业收入", "收入")),
    (
        "gross_margin",
        "forecast",
        ("gross margin", "gross profit margin", "毛利率"),
    ),
    ("ebitda", "forecast", ("ebitda",)),
    ("ebit", "forecast", ("ebit", "operating profit", "营业利润")),
    (
        "net_profit",
        "forecast",
        ("net profit", "net income", "归母净利润", "净利润"),
    ),
    (
        "free_cash_flow",
        "forecast",
        ("free cash flow", "fcf", "自由现金流"),
    ),
    ("capex", "forecast", ("capex", "capital expenditure", "资本开支", "资本支出")),
    ("eps", "forecast", ("eps", "earnings per share", "每股收益")),
)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _now_iso() -> str:
    return _now().isoformat()


def _json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True)


def _decode(value: Any, default: Any) -> Any:
    if value in (None, ""):
        return default
    try:
        return json.loads(str(value))
    except (TypeError, ValueError, json.JSONDecodeError):
        return default


def _digest(*parts: Any, length: int = 24) -> str:
    payload = "\0".join(str(part or "") for part in parts)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:length]


def _normalize(value: Any) -> str:
    text = unicodedata.normalize("NFKC", str(value or "")).strip().lower()
    text = text.replace("_", " ").replace("/", " ")
    text = re.sub(r"[^a-z0-9%\u3400-\u9fff.-]+", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def _key_part(value: Any, *, fallback: str = "unknown") -> str:
    text = _normalize(value)
    text = re.sub(r"[^a-z0-9\u3400-\u9fff]+", "-", text).strip("-")
    return text[:100] or fallback


def _safe_float(value: Any) -> float | None:
    if value in (None, ""):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _connect(collection_db: Path) -> sqlite3.Connection:
    collection_db.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(collection_db), timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA busy_timeout=30000")
    return conn


def _tables(conn: sqlite3.Connection) -> set[str]:
    return {
        str(row[0]) for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")
    }


def _canonical_security_ticker(value: Any) -> tuple[str, str, str, str]:
    raw = unicodedata.normalize("NFKC", str(value or "")).strip().upper()
    hk = re.fullmatch(r"(\d{1,5})\.HK", raw)
    if hk:
        digits = hk.group(1).lstrip("0") or "0"
        return f"{digits}.HK", "hk", "HK", digits.zfill(5)
    a_share = re.fullmatch(r"(\d{6})(?:\.(SZ|SH|SS|BJ))?", raw)
    if a_share:
        digits, exchange = a_share.groups()
        if exchange == "SS":
            exchange = "SH"
        if not exchange:
            if digits.startswith(("4", "8")):
                exchange = "BJ"
            elif digits.startswith(("5", "6", "9")):
                exchange = "SH"
            else:
                exchange = "SZ"
        return f"{digits}.{exchange}", "a_share", exchange, digits
    raise ValueError(
        "unsupported security ticker format; first phase supports A-share and HK .HK tickers"
    )


def _security_cache_seed(now: str) -> list[dict[str, str]]:
    entries = [
        ("阳光电源", "300274.SZ", "a_share", "SZ"),
        ("宁德时代", "300750.SZ", "a_share", "SZ"),
        ("贵州茅台", "600519.SH", "a_share", "SH"),
        ("寒武纪", "688256.SH", "a_share", "SH"),
        ("腾讯控股", "700.HK", "hk", "HK"),
        ("阿里巴巴-W", "9988.HK", "hk", "HK"),
    ]
    return [
        {
            "security_id": f"vsd_{_digest(market, ticker, length=20)}",
            "market": market,
            "exchange": exchange,
            "company_name": name,
            "ticker": ticker,
            "normalized_name": _normalize(name),
            "normalized_ticker": _normalize(ticker),
            "source": "builtin:first_phase_ahk_directory",
            "source_updated_at": now,
            "created_at": now,
            "updated_at": now,
        }
        for name, ticker, market, exchange in entries
    ]


def _ensure_security_directory_cache(conn: sqlite3.Connection) -> None:
    if "valuation_security_directory" not in _tables(conn):
        return
    now = _now_iso()
    for entry in _security_cache_seed(now):
        conn.execute(
            """
            INSERT OR IGNORE INTO valuation_security_directory
                (security_id, market, exchange, company_name, ticker,
                 normalized_name, normalized_ticker, source, source_updated_at,
                 cache_status, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'active', ?, ?)
            """,
            (
                entry["security_id"],
                entry["market"],
                entry["exchange"],
                entry["company_name"],
                entry["ticker"],
                entry["normalized_name"],
                entry["normalized_ticker"],
                entry["source"],
                entry["source_updated_at"],
                entry["created_at"],
                entry["updated_at"],
            ),
        )


def _security_candidate_payload(row: sqlite3.Row) -> dict[str, Any]:
    payload = dict(row)
    payload["label"] = f"{payload['company_name']}（{payload['ticker']}）"
    return payload


def _find_security_candidate(
    conn: sqlite3.Connection,
    *,
    company_name: str,
    ticker: str,
) -> tuple[dict[str, Any] | None, list[str]]:
    reasons: list[str] = []
    normalized_name = _normalize(company_name)
    try:
        canonical_ticker, market, _exchange, _provider_symbol = _canonical_security_ticker(ticker)
    except ValueError as exc:
        return None, [str(exc)]
    row = conn.execute(
        """
        SELECT * FROM valuation_security_directory
        WHERE cache_status='active' AND market=? AND normalized_ticker=?
        LIMIT 1
        """,
        (market, _normalize(canonical_ticker)),
    ).fetchone()
    if row is None:
        return None, ["security_not_found_in_supported_directory"]
    candidate = _security_candidate_payload(row)
    candidate_name = _normalize(candidate["company_name"])
    if (
        normalized_name
        and normalized_name not in candidate_name
        and candidate_name not in normalized_name
    ):
        reasons.append("company_name_and_ticker_do_not_match_same_directory_record")
    if reasons:
        return candidate, reasons
    return candidate, []


def search_security_directory(
    collection_db: Path,
    dataset_id: str,
    *,
    query: str,
    limit: int = 10,
) -> list[dict[str, Any]]:
    del dataset_id
    needle = _normalize(query)
    if not needle:
        return []
    with _connect(collection_db) as conn:
        ensure_valuation_schema(conn)
        rows = conn.execute(
            """
            SELECT * FROM valuation_security_directory
            WHERE cache_status='active'
              AND (normalized_name LIKE ? OR normalized_ticker LIKE ?)
            ORDER BY CASE WHEN normalized_ticker=? THEN 0 ELSE 1 END,
                     company_name
            LIMIT ?
            """,
            (f"%{needle}%", f"%{needle}%", needle, max(1, min(limit, 20))),
        ).fetchall()
        return [_security_candidate_payload(row) for row in rows]


def ensure_valuation_schema(conn: sqlite3.Connection, dataset_id: str | None = None) -> None:
    """Create the additive valuation-tracking schema in one collection DB."""

    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS valuation_model_series (
            series_id TEXT PRIMARY KEY,
            dataset_id TEXT NOT NULL,
            series_key TEXT NOT NULL,
            name TEXT NOT NULL,
            company_name TEXT,
            company_ticker TEXT,
            identity_source TEXT NOT NULL DEFAULT 'auto_detected',
            identity_status TEXT NOT NULL DEFAULT 'unverified',
            identity_updated_at TEXT,
            model_type TEXT,
            current_model_version_id TEXT,
            current_version_no INTEGER NOT NULL DEFAULT 0,
            status TEXT NOT NULL DEFAULT 'active',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            UNIQUE(dataset_id, series_key)
        );

        CREATE TABLE IF NOT EXISTS valuation_model_versions (
            model_version_id TEXT PRIMARY KEY,
            series_id TEXT NOT NULL,
            dataset_id TEXT NOT NULL,
            doc_id TEXT NOT NULL,
            logical_doc_id TEXT,
            document_version_no INTEGER NOT NULL,
            parent_model_version_id TEXT,
            reverted_to_version_id TEXT,
            checksum TEXT NOT NULL,
            snapshot_hash TEXT NOT NULL,
            original_filename TEXT NOT NULL,
            document_date TEXT,
            model_type TEXT,
            node_count INTEGER NOT NULL DEFAULT 0,
            formula_node_count INTEGER NOT NULL DEFAULT 0,
            review_required_count INTEGER NOT NULL DEFAULT 0,
            analyzer_version TEXT NOT NULL,
            created_at TEXT NOT NULL,
            UNIQUE(doc_id, analyzer_version)
        );

        CREATE TABLE IF NOT EXISTS valuation_model_nodes (
            node_id TEXT PRIMARY KEY,
            series_id TEXT NOT NULL,
            canonical_key TEXT NOT NULL,
            node_kind TEXT NOT NULL,
            metric_key TEXT NOT NULL,
            display_name TEXT NOT NULL,
            scope TEXT NOT NULL,
            period TEXT,
            scenario TEXT,
            first_seen_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            UNIQUE(series_id, canonical_key)
        );

        CREATE TABLE IF NOT EXISTS valuation_model_node_values (
            node_value_id TEXT PRIMARY KEY,
            model_version_id TEXT NOT NULL,
            node_id TEXT NOT NULL,
            value_numeric REAL,
            value_text TEXT,
            unit TEXT,
            formula TEXT,
            formula_fingerprint TEXT,
            sheet_name TEXT NOT NULL,
            cell_ref TEXT NOT NULL,
            evidence_id TEXT NOT NULL,
            quality_status TEXT NOT NULL,
            confidence REAL NOT NULL DEFAULT 0.5,
            metadata_json TEXT NOT NULL DEFAULT '{}',
            created_at TEXT NOT NULL,
            UNIQUE(model_version_id, node_id)
        );

        CREATE TABLE IF NOT EXISTS valuation_model_changes (
            change_id TEXT PRIMARY KEY,
            dataset_id TEXT NOT NULL,
            series_id TEXT NOT NULL,
            from_model_version_id TEXT NOT NULL,
            to_model_version_id TEXT NOT NULL,
            node_id TEXT NOT NULL,
            change_type TEXT NOT NULL,
            materiality TEXT NOT NULL,
            summary TEXT NOT NULL,
            old_value_json TEXT NOT NULL DEFAULT '{}',
            new_value_json TEXT NOT NULL DEFAULT '{}',
            absolute_change REAL,
            relative_change REAL,
            evidence_ids_json TEXT NOT NULL DEFAULT '[]',
            created_at TEXT NOT NULL,
            UNIQUE(from_model_version_id, to_model_version_id, node_id, change_type)
        );

        CREATE TABLE IF NOT EXISTS valuation_analysis_versions (
            analysis_version_id TEXT PRIMARY KEY,
            dataset_id TEXT NOT NULL,
            series_id TEXT NOT NULL,
            model_version_id TEXT NOT NULL,
            previous_analysis_version_id TEXT,
            status TEXT NOT NULL,
            summary_markdown TEXT NOT NULL,
            analysis_json TEXT NOT NULL DEFAULT '{}',
            analyzer_version TEXT NOT NULL,
            created_at TEXT NOT NULL,
            UNIQUE(model_version_id, analyzer_version)
        );

        CREATE TABLE IF NOT EXISTS valuation_model_overviews (
            overview_id TEXT PRIMARY KEY,
            dataset_id TEXT NOT NULL,
            series_id TEXT NOT NULL,
            model_version_id TEXT NOT NULL,
            doc_id TEXT NOT NULL,
            status TEXT NOT NULL,
            overview_json TEXT NOT NULL DEFAULT '{}',
            html TEXT NOT NULL,
            overview_version TEXT NOT NULL,
            created_at TEXT NOT NULL,
            UNIQUE(model_version_id, overview_version)
        );

        CREATE TABLE IF NOT EXISTS valuation_watch_rules (
            rule_id TEXT PRIMARY KEY,
            dataset_id TEXT NOT NULL,
            series_id TEXT,
            name TEXT NOT NULL,
            min_materiality TEXT NOT NULL DEFAULT 'medium',
            change_types_json TEXT NOT NULL DEFAULT '[]',
            active INTEGER NOT NULL DEFAULT 1,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS valuation_alerts (
            alert_id TEXT PRIMARY KEY,
            dataset_id TEXT NOT NULL,
            series_id TEXT NOT NULL,
            rule_id TEXT,
            change_id TEXT NOT NULL,
            alert_type TEXT NOT NULL,
            priority TEXT NOT NULL,
            title TEXT NOT NULL,
            summary TEXT NOT NULL,
            evidence_ids_json TEXT NOT NULL DEFAULT '[]',
            status TEXT NOT NULL DEFAULT 'new',
            snoozed_until TEXT,
            dedupe_key TEXT NOT NULL UNIQUE,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS valuation_security_directory (
            security_id TEXT PRIMARY KEY,
            market TEXT NOT NULL,
            exchange TEXT NOT NULL,
            company_name TEXT NOT NULL,
            ticker TEXT NOT NULL,
            normalized_name TEXT NOT NULL,
            normalized_ticker TEXT NOT NULL,
            source TEXT NOT NULL,
            source_updated_at TEXT NOT NULL,
            cache_status TEXT NOT NULL DEFAULT 'active',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            UNIQUE(market, normalized_ticker)
        );

        CREATE TABLE IF NOT EXISTS valuation_model_identity_audit (
            audit_id TEXT PRIMARY KEY,
            dataset_id TEXT NOT NULL,
            series_id TEXT NOT NULL,
            old_company_name TEXT,
            old_company_ticker TEXT,
            new_company_name TEXT,
            new_company_ticker TEXT,
            change_source TEXT NOT NULL,
            actor TEXT NOT NULL,
            validation_status TEXT NOT NULL,
            validation_reasons_json TEXT NOT NULL DEFAULT '[]',
            candidate_json TEXT NOT NULL DEFAULT '{}',
            created_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS valuation_tracking_jobs (
            job_id TEXT PRIMARY KEY,
            dataset_id TEXT NOT NULL,
            job_type TEXT NOT NULL,
            source_id TEXT NOT NULL,
            payload_json TEXT NOT NULL DEFAULT '{}',
            analyzer_version TEXT NOT NULL,
            status TEXT NOT NULL,
            priority INTEGER NOT NULL DEFAULT 100,
            attempt_count INTEGER NOT NULL DEFAULT 0,
            max_attempts INTEGER NOT NULL DEFAULT 4,
            available_at TEXT NOT NULL,
            locked_at TEXT,
            started_at TEXT,
            finished_at TEXT,
            result_json TEXT,
            last_error TEXT,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            UNIQUE(dataset_id, job_type, source_id, analyzer_version)
        );

        CREATE TABLE IF NOT EXISTS valuation_agent_analyses (
            analysis_id TEXT PRIMARY KEY,
            dataset_id TEXT NOT NULL,
            series_id TEXT NOT NULL,
            base_model_version_id TEXT NOT NULL,
            comparison_model_version_id TEXT,
            status TEXT NOT NULL DEFAULT 'pending',
            focus TEXT NOT NULL DEFAULT '',
            valuation_method TEXT,
            executive_summary TEXT,
            investment_conclusion TEXT,
            analysis_json TEXT NOT NULL DEFAULT '{}',
            planner_json TEXT NOT NULL DEFAULT '{}',
            evidence_ids_json TEXT NOT NULL DEFAULT '[]',
            raw_response TEXT,
            model_name TEXT,
            agent_version TEXT NOT NULL,
            error_message TEXT,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            completed_at TEXT,
            UNIQUE(base_model_version_id, comparison_model_version_id, focus, agent_version)
        );

        CREATE TABLE IF NOT EXISTS valuation_derived_models (
            derived_model_id TEXT PRIMARY KEY,
            dataset_id TEXT NOT NULL,
            series_id TEXT NOT NULL,
            analysis_id TEXT NOT NULL,
            base_model_version_id TEXT NOT NULL,
            derived_version_no INTEGER NOT NULL,
            output_filename TEXT NOT NULL,
            output_path TEXT NOT NULL,
            checksum TEXT NOT NULL,
            applied_changes_json TEXT NOT NULL DEFAULT '[]',
            skipped_changes_json TEXT NOT NULL DEFAULT '[]',
            resource_file_name TEXT,
            resource_pipeline_job_id TEXT,
            resource_status TEXT NOT NULL DEFAULT 'not_added',
            resource_doc_id TEXT,
            resource_added_at TEXT,
            resource_error TEXT,
            created_at TEXT NOT NULL,
            UNIQUE(analysis_id)
        );

        CREATE INDEX IF NOT EXISTS ix_valuation_versions_series
            ON valuation_model_versions(series_id, document_version_no DESC);
        CREATE INDEX IF NOT EXISTS ix_valuation_values_version
            ON valuation_model_node_values(model_version_id, node_id);
        CREATE INDEX IF NOT EXISTS ix_valuation_overviews_version
            ON valuation_model_overviews(model_version_id, overview_version);
        CREATE INDEX IF NOT EXISTS ix_valuation_changes_series
            ON valuation_model_changes(series_id, created_at DESC);
        CREATE INDEX IF NOT EXISTS ix_valuation_alerts_dataset_status
            ON valuation_alerts(dataset_id, status, created_at DESC);
        CREATE INDEX IF NOT EXISTS ix_valuation_jobs_claim
            ON valuation_tracking_jobs(status, available_at, priority, created_at);
        CREATE INDEX IF NOT EXISTS ix_valuation_agent_series
            ON valuation_agent_analyses(series_id, created_at DESC);
        CREATE INDEX IF NOT EXISTS ix_valuation_derived_series
            ON valuation_derived_models(series_id, created_at DESC);
        """
    )
    series_columns = {
        str(row[1]) for row in conn.execute("PRAGMA table_info(valuation_model_series)")
    }
    for column_name, definition in (
        ("identity_source", "TEXT NOT NULL DEFAULT 'auto_detected'"),
        ("identity_status", "TEXT NOT NULL DEFAULT 'unverified'"),
        ("identity_updated_at", "TEXT"),
    ):
        if column_name not in series_columns:
            conn.execute(
                f"ALTER TABLE valuation_model_series ADD COLUMN {column_name} {definition}"
            )
    _ensure_security_directory_cache(conn)

    derived_columns = {
        str(row[1]) for row in conn.execute("PRAGMA table_info(valuation_derived_models)")
    }
    for column_name, definition in (
        ("resource_file_name", "TEXT"),
        ("resource_pipeline_job_id", "TEXT"),
        ("resource_status", "TEXT NOT NULL DEFAULT 'not_added'"),
        ("resource_doc_id", "TEXT"),
        ("resource_added_at", "TEXT"),
        ("resource_error", "TEXT"),
    ):
        if column_name not in derived_columns:
            conn.execute(
                f"ALTER TABLE valuation_derived_models ADD COLUMN {column_name} {definition}"
            )
    private_fund_valuation_metrics.ensure_metric_schema(conn)
    if dataset_id:
        _ensure_default_rule(conn, dataset_id)


def _ensure_default_rule(conn: sqlite3.Connection, dataset_id: str) -> None:
    now = _now_iso()
    rule_id = f"vwr_{_digest(dataset_id, 'default-material-changes')}"
    conn.execute(
        """
        INSERT OR IGNORE INTO valuation_watch_rules
            (rule_id, dataset_id, name, min_materiality, change_types_json,
             active, created_at, updated_at)
        VALUES (?, ?, '自动追踪重大估值变化', 'medium', '[]', 1, ?, ?)
        """,
        (rule_id, dataset_id, now, now),
    )


def _model_documents(
    conn: sqlite3.Connection,
    dataset_id: str,
    *,
    document_ids: list[str] | None = None,
    current_only: bool = False,
) -> list[dict[str, Any]]:
    if "documents" not in _tables(conn):
        return []
    model_subtypes = ",".join(f"'{value}'" for value in sorted(VALUATION_MODEL_SUBTYPES))
    model_predicates = [
        "doc_type='valuation_model'",  # v1 compatibility
        f"COALESCE(doc_subtype,'') IN ({model_subtypes})",
    ]
    if "excel_workbooks" in _tables(conn):
        model_predicates.append(
            "EXISTS (SELECT 1 FROM excel_workbooks ew "
            "WHERE ew.doc_id=documents.doc_id AND ew.workbook_type='valuation_model')"
        )
    predicates = [
        "dataset_id=?",
        f"({' OR '.join(model_predicates)})",
        "status='indexed'",
    ]
    params: list[Any] = [dataset_id]
    if current_only:
        predicates.extend(
            ["COALESCE(is_current,1)=1", "COALESCE(lifecycle_state,'active')='active'"]
        )
    else:
        predicates.append("COALESCE(lifecycle_state,'active') IN ('active','superseded')")
    if document_ids:
        placeholders = ",".join("?" for _ in document_ids)
        predicates.append(f"doc_id IN ({placeholders})")
        params.extend(document_ids)
    rows = conn.execute(
        f"""
        SELECT * FROM documents
        WHERE {" AND ".join(predicates)}
        ORDER BY COALESCE(logical_doc_id, doc_id), version_no, created_at
        """,
        params,
    ).fetchall()
    return [dict(row) for row in rows]


def _clean_model_name(filename: str) -> str:
    stem = Path(filename).stem
    stem = re.sub(r"^\d{10,}_", "", stem)
    return stem.replace("+", " ").strip() or "估值模型"


def _series_key(document: dict[str, Any]) -> str:
    return str(document.get("logical_doc_id") or document["doc_id"])


def _ensure_series(
    conn: sqlite3.Connection, dataset_id: str, document: dict[str, Any]
) -> sqlite3.Row:
    key = _series_key(document)
    series_id = f"vms_{_digest(dataset_id, key)}"
    now = _now_iso()
    conn.execute(
        """
        INSERT INTO valuation_model_series
            (series_id, dataset_id, series_key, name, company_name, company_ticker,
             model_type, created_at, updated_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(dataset_id, series_key) DO UPDATE SET
            model_type=COALESCE(NULLIF(excluded.model_type,''), valuation_model_series.model_type),
            updated_at=excluded.updated_at
        """,
        (
            series_id,
            dataset_id,
            key,
            _clean_model_name(str(document.get("original_filename") or "估值模型")),
            str(document.get("company_name") or ""),
            str(document.get("company_ticker") or ""),
            (
                str(document.get("doc_subtype"))
                if str(document.get("doc_subtype") or "") in VALUATION_MODEL_SUBTYPES
                else "integrated_valuation_model"
            ),
            now,
            now,
        ),
    )
    row = conn.execute(
        "SELECT * FROM valuation_model_series WHERE dataset_id=? AND series_key=?",
        (dataset_id, key),
    ).fetchone()
    if row is None:
        raise RuntimeError("failed to create valuation model series")
    return row


def _metric_profile(metric_name: str) -> tuple[str, str] | None:
    text = _normalize(metric_name)
    for metric_key, node_kind, terms in _METRIC_PROFILES:
        if any(_normalize(term) in text for term in terms):
            return metric_key, node_kind
    return None


def _scenario(metric_name: str, sheet_name: str) -> str:
    text = _normalize(f"{metric_name} {sheet_name}")
    if any(term in text for term in ("bull", "upside", "进取", "乐观")):
        return "upside"
    if any(term in text for term in ("bear", "downside", "防守", "悲观")):
        return "downside"
    return "base"


def _formula_fingerprint(formula: Any) -> str:
    text = unicodedata.normalize("NFKC", str(formula or "")).strip().lower()
    if not text:
        return ""
    text = text.replace("$", "")
    return re.sub(r"\s+", "", text)


def _candidate_score(candidate: dict[str, Any]) -> float:
    score = float(candidate.get("confidence") or 0)
    if candidate.get("quality_status") == "candidate_complete":
        score += 2.0
    if candidate.get("value_numeric") is not None:
        score += 0.6
    if candidate.get("formula"):
        score += 0.2
    return score


def _extract_snapshot_nodes(
    conn: sqlite3.Connection, document: dict[str, Any]
) -> list[dict[str, Any]]:
    tables = _tables(conn)
    if "metric_facts" not in tables:
        return []
    sheet_join = (
        "LEFT JOIN excel_sheets s ON s.doc_id=f.doc_id AND s.sheet_name=f.sheet_name"
        if "excel_sheets" in tables
        else ""
    )
    sheet_role = "COALESCE(s.sheet_role, 'worksheet')" if sheet_join else "'worksheet'"
    rows = conn.execute(
        f"""
        SELECT f.*, {sheet_role} AS sheet_role
        FROM metric_facts f
        {sheet_join}
        WHERE f.doc_id=? AND COALESCE(f.quality_status,'review_required')<>'rejected'
        ORDER BY f.sheet_name, f.cell_ref, f.fact_id
        """,
        (document["doc_id"],),
    ).fetchall()
    selected: dict[str, dict[str, Any]] = {}
    for row in rows:
        profile = _metric_profile(str(row["metric_name"] or ""))
        if profile is None:
            continue
        metric_key, node_kind = profile
        sheet_role_value = str(row["sheet_role"] or "worksheet")
        if sheet_role_value == "sensitivity":
            node_kind = "sensitivity"
        scope = (
            sheet_role_value
            if sheet_role_value not in {"worksheet", "output_table", "table"}
            else _key_part(row["sheet_name"], fallback="worksheet")
        )
        period = _normalize(row["period"] or "current") or "current"
        scenario = _scenario(str(row["metric_name"] or ""), str(row["sheet_name"] or ""))
        canonical_key = "/".join(
            (
                node_kind,
                _key_part(scope),
                metric_key,
                _key_part(period, fallback="current"),
                scenario,
            )
        )
        metadata = _decode(row["metadata_json"], {})
        candidate = {
            "canonical_key": canonical_key,
            "node_kind": node_kind,
            "metric_key": metric_key,
            "display_name": str(row["metric_name"] or metric_key)[:240],
            "scope": scope,
            "period": period,
            "scenario": scenario,
            "value_numeric": _safe_float(row["value_numeric"]),
            "value_text": str(row["value_text"] or "")[:500],
            "unit": str(row["unit"] or "")[:80],
            "formula": str(row["formula"] or "")[:4000],
            "formula_fingerprint": _formula_fingerprint(row["formula"]),
            "sheet_name": str(row["sheet_name"] or ""),
            "cell_ref": str(row["cell_ref"] or ""),
            "evidence_id": f"fact:{row['fact_id']}",
            "quality_status": str(row["quality_status"] or "review_required"),
            "confidence": float(row["confidence"] or 0.5),
            "metadata": {
                "source_range": row["source_range"],
                "fact_status": row["fact_status"],
                "quality_issues": _decode(row["quality_issues_json"], []),
                "sheet_role": sheet_role_value,
                "formula_cache_status": metadata.get("formula_cache_status"),
            },
        }
        current = selected.get(canonical_key)
        if current is None or _candidate_score(candidate) > _candidate_score(current):
            selected[canonical_key] = candidate
    return [selected[key] for key in sorted(selected)]


def _snapshot_hash(nodes: list[dict[str, Any]]) -> str:
    payload = [
        {
            "key": node["canonical_key"],
            "value_numeric": node["value_numeric"],
            "value_text": node["value_text"],
            "unit": node["unit"],
            "formula": node["formula_fingerprint"],
        }
        for node in nodes
    ]
    return hashlib.sha256(_json(payload).encode("utf-8")).hexdigest()


def _value_payload(row: sqlite3.Row | dict[str, Any] | None) -> dict[str, Any]:
    if row is None:
        return {}
    payload = dict(row)
    payload["metadata"] = _decode(payload.pop("metadata_json", None), {})
    return payload


def _version_values(conn: sqlite3.Connection, model_version_id: str) -> dict[str, dict[str, Any]]:
    rows = conn.execute(
        """
        SELECT n.canonical_key, n.node_kind, n.metric_key, n.display_name,
               n.scope, n.period, n.scenario, v.*
        FROM valuation_model_node_values v
        JOIN valuation_model_nodes n ON n.node_id=v.node_id
        WHERE v.model_version_id=?
        ORDER BY n.canonical_key
        """,
        (model_version_id,),
    ).fetchall()
    return {str(row["canonical_key"]): _value_payload(row) for row in rows}


def _numeric_change(
    old: dict[str, Any], new: dict[str, Any]
) -> tuple[bool, float | None, float | None]:
    old_number = _safe_float(old.get("value_numeric"))
    new_number = _safe_float(new.get("value_numeric"))
    if old_number is not None and new_number is not None:
        absolute = new_number - old_number
        relative = absolute / abs(old_number) if abs(old_number) > 1e-12 else None
        tolerance = max(1e-9, abs(old_number) * 1e-9)
        return abs(absolute) > tolerance, absolute, relative
    changed = _normalize(old.get("value_text")) != _normalize(new.get("value_text"))
    return changed, None, None


def _materiality(
    *,
    node_kind: str,
    metric_key: str,
    change_type: str,
    absolute_change: float | None,
    relative_change: float | None,
    old: dict[str, Any],
    new: dict[str, Any],
) -> str:
    if change_type == "removed" and node_kind in {"assumption", "output"}:
        return "high"
    if change_type in {"formula_changed", "value_and_formula_changed"}:
        return "high" if node_kind in {"assumption", "output"} else "medium"
    relative = abs(relative_change or 0.0)
    if metric_key == "target_price":
        return "high" if relative >= 0.10 else "medium" if relative >= 0.05 else "low"
    if metric_key in {"wacc", "terminal_growth", "risk_free_rate", "cost_of_debt"}:
        old_number = abs(_safe_float(old.get("value_numeric")) or 0.0)
        new_number = abs(_safe_float(new.get("value_numeric")) or 0.0)
        scale = 1.0 if max(old_number, new_number) <= 1.0 else 100.0
        normalized_absolute = abs(absolute_change or 0.0) / scale
        if normalized_absolute >= 0.005:
            return "high"
        return "medium" if normalized_absolute >= 0.0025 else "low"
    if node_kind in {"forecast", "output"}:
        return "high" if relative >= 0.10 else "medium" if relative >= 0.05 else "low"
    if change_type == "added" and node_kind == "output":
        return "medium"
    return "medium" if relative >= 0.10 else "low"


def _diff_value_maps(
    old_values: dict[str, dict[str, Any]], new_values: dict[str, dict[str, Any]]
) -> list[dict[str, Any]]:
    changes: list[dict[str, Any]] = []
    for canonical_key in sorted(set(old_values) | set(new_values)):
        old = old_values.get(canonical_key, {})
        new = new_values.get(canonical_key, {})
        current = new or old
        if not old:
            change_type = "added"
            value_changed, absolute_change, relative_change = True, None, None
            formula_changed = bool(new.get("formula_fingerprint"))
        elif not new:
            change_type = "removed"
            value_changed, absolute_change, relative_change = True, None, None
            formula_changed = bool(old.get("formula_fingerprint"))
        else:
            value_changed, absolute_change, relative_change = _numeric_change(old, new)
            formula_changed = str(old.get("formula_fingerprint") or "") != str(
                new.get("formula_fingerprint") or ""
            )
            if not value_changed and not formula_changed:
                continue
            if value_changed and formula_changed:
                change_type = "value_and_formula_changed"
            elif formula_changed:
                change_type = "formula_changed"
            else:
                change_type = "value_changed"
        materiality = _materiality(
            node_kind=str(current.get("node_kind") or "forecast"),
            metric_key=str(current.get("metric_key") or "unknown"),
            change_type=change_type,
            absolute_change=absolute_change,
            relative_change=relative_change,
            old=old,
            new=new,
        )
        old_display = old.get("value_text") or old.get("value_numeric") or "—"
        new_display = new.get("value_text") or new.get("value_numeric") or "—"
        title = str(current.get("display_name") or current.get("metric_key") or canonical_key)
        changes.append(
            {
                "canonical_key": canonical_key,
                "node_id": current.get("node_id"),
                "node_kind": current.get("node_kind"),
                "metric_key": current.get("metric_key"),
                "display_name": title,
                "scope": current.get("scope"),
                "period": current.get("period"),
                "scenario": current.get("scenario"),
                "change_type": change_type,
                "materiality": materiality,
                "summary": f"{title}：{old_display} → {new_display}",
                "old_value": old,
                "new_value": new,
                "absolute_change": absolute_change,
                "relative_change": relative_change,
                "evidence_ids": list(
                    dict.fromkeys(
                        value
                        for value in (old.get("evidence_id"), new.get("evidence_id"))
                        if value
                    )
                ),
            }
        )
    return sorted(
        changes,
        key=lambda item: (
            -MATERIALITY_RANK.get(str(item["materiality"]), 0),
            str(item["node_kind"]),
            str(item["display_name"]),
        ),
    )


def _matching_rules(
    conn: sqlite3.Connection,
    dataset_id: str,
    series_id: str,
    change: dict[str, Any],
) -> list[sqlite3.Row]:
    rules = conn.execute(
        """
        SELECT * FROM valuation_watch_rules
        WHERE dataset_id=? AND active=1 AND (series_id IS NULL OR series_id='' OR series_id=?)
        ORDER BY created_at
        """,
        (dataset_id, series_id),
    ).fetchall()
    matched = []
    for rule in rules:
        if MATERIALITY_RANK.get(str(change["materiality"]), 0) < MATERIALITY_RANK.get(
            str(rule["min_materiality"]), 1
        ):
            continue
        change_types = _decode(rule["change_types_json"], [])
        if change_types and change["change_type"] not in change_types:
            continue
        matched.append(rule)
    return matched


def _persist_changes_and_alerts(
    conn: sqlite3.Connection,
    *,
    dataset_id: str,
    series_id: str,
    from_model_version_id: str,
    to_model_version_id: str,
    changes: list[dict[str, Any]],
) -> tuple[int, int]:
    now = _now_iso()
    changes_created = 0
    alerts_created = 0
    for change in changes:
        node_id = str(change.get("node_id") or "")
        if not node_id:
            continue
        change_digest = _digest(
            from_model_version_id,
            to_model_version_id,
            node_id,
            change["change_type"],
        )
        change_id = f"vmc_{change_digest}"
        cursor = conn.execute(
            """
            INSERT OR IGNORE INTO valuation_model_changes
                (change_id, dataset_id, series_id, from_model_version_id,
                 to_model_version_id, node_id, change_type, materiality, summary,
                 old_value_json, new_value_json, absolute_change, relative_change,
                 evidence_ids_json, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                change_id,
                dataset_id,
                series_id,
                from_model_version_id,
                to_model_version_id,
                node_id,
                change["change_type"],
                change["materiality"],
                change["summary"],
                _json(change["old_value"]),
                _json(change["new_value"]),
                change["absolute_change"],
                change["relative_change"],
                _json(change["evidence_ids"]),
                now,
            ),
        )
        changes_created += int(cursor.rowcount > 0)
        for rule in _matching_rules(conn, dataset_id, series_id, change):
            dedupe_key = _digest(rule["rule_id"], change_id, length=40)
            alert_cursor = conn.execute(
                """
                INSERT OR IGNORE INTO valuation_alerts
                    (alert_id, dataset_id, series_id, rule_id, change_id,
                     alert_type, priority, title, summary, evidence_ids_json,
                     status, dedupe_key, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'new', ?, ?, ?)
                """,
                (
                    f"val_{_digest(dataset_id, dedupe_key)}",
                    dataset_id,
                    series_id,
                    rule["rule_id"],
                    change_id,
                    change["change_type"],
                    change["materiality"],
                    change["display_name"],
                    change["summary"],
                    _json(change["evidence_ids"]),
                    dedupe_key,
                    now,
                    now,
                ),
            )
            alerts_created += int(alert_cursor.rowcount > 0)
    return changes_created, alerts_created


def _analysis_markdown(
    series: sqlite3.Row,
    version: dict[str, Any],
    changes: list[dict[str, Any]],
    *,
    reverted_to_version_id: str,
) -> tuple[str, dict[str, Any]]:
    counts: dict[str, int] = {}
    for change in changes:
        materiality = str(change["materiality"])
        counts[materiality] = counts.get(materiality, 0) + 1
    highlights = changes[:20]
    lines = [
        f"# {series['name']} 估值模型分析 v{version['document_version_no']}",
        "",
        f"- 模型文件：`{version['original_filename']}`",
        f"- 结构化节点：{version['node_count']} 个",
        f"- 需要复核：{version['review_required_count']} 个",
    ]
    if reverted_to_version_id:
        lines.append(f"- 版本判断：当前快照恢复为历史版本 `{reverted_to_version_id}` 的内容")
    if not changes:
        lines.extend(["", "## 变化摘要", "", "这是该模型的基线版本，或没有识别到实质变化。"])
    else:
        lines.extend(["", "## 变化摘要", ""])
        for change in highlights:
            lines.append(
                f"- **{str(change['materiality']).upper()}** {change['summary']} "
                f"（{change['change_type']}）"
            )
    analysis = {
        "series_id": series["series_id"],
        "model_version_id": version["model_version_id"],
        "model_version_no": version["document_version_no"],
        "node_count": version["node_count"],
        "formula_node_count": version["formula_node_count"],
        "review_required_count": version["review_required_count"],
        "change_counts": counts,
        "reverted_to_version_id": reverted_to_version_id or None,
        "highlights": [
            {
                key: change.get(key)
                for key in (
                    "change_type",
                    "materiality",
                    "summary",
                    "metric_key",
                    "period",
                    "relative_change",
                    "evidence_ids",
                )
            }
            for change in highlights
        ],
    }
    return "\n".join(lines), analysis


def build_model_version(collection_db: Path, dataset_id: str, doc_id: str) -> dict[str, Any]:
    """Build one immutable valuation snapshot and compare it with its predecessor."""

    with _connect(collection_db) as conn:
        ensure_valuation_schema(conn, dataset_id)
        documents = _model_documents(conn, dataset_id, document_ids=[doc_id])
        if not documents:
            raise KeyError(doc_id)
        document = documents[0]
        series = _ensure_series(conn, dataset_id, document)
        existing = conn.execute(
            "SELECT * FROM valuation_model_versions WHERE doc_id=? AND analyzer_version=?",
            (doc_id, VALUATION_ANALYZER_VERSION),
        ).fetchone()
        if existing:
            overview = private_fund_valuation_overview.ensure_model_overview(
                conn,
                dataset_id=dataset_id,
                series=dict(series),
                version=dict(existing),
            )
            conn.commit()
            return {
                "model_version_id": existing["model_version_id"],
                "series_id": existing["series_id"],
                "node_count": existing["node_count"],
                "changes_created": 0,
                "alerts_created": 0,
                "overview_id": overview["overview_id"],
                "already_processed": True,
            }

        nodes = _extract_snapshot_nodes(conn, document)
        snapshot_hash = _snapshot_hash(nodes)
        previous = conn.execute(
            """
            SELECT * FROM valuation_model_versions
            WHERE series_id=? AND document_version_no<?
            ORDER BY document_version_no DESC, created_at DESC LIMIT 1
            """,
            (series["series_id"], int(document.get("version_no") or 1)),
        ).fetchone()
        reverted = conn.execute(
            """
            SELECT * FROM valuation_model_versions
            WHERE series_id=? AND snapshot_hash=?
            ORDER BY document_version_no LIMIT 1
            """,
            (series["series_id"], snapshot_hash),
        ).fetchone()
        model_version_id = (
            f"vmv_{_digest(series['series_id'], doc_id, VALUATION_ANALYZER_VERSION)}"
        )
        now = _now_iso()
        review_required_count = sum(
            1 for node in nodes if node["quality_status"] != "candidate_complete"
        )
        version_payload = {
            "model_version_id": model_version_id,
            "document_version_no": int(document.get("version_no") or 1),
            "original_filename": str(document.get("original_filename") or ""),
            "node_count": len(nodes),
            "formula_node_count": sum(1 for node in nodes if node["formula"]),
            "review_required_count": review_required_count,
        }
        conn.execute(
            """
            INSERT INTO valuation_model_versions
                (model_version_id, series_id, dataset_id, doc_id, logical_doc_id,
                 document_version_no, parent_model_version_id, reverted_to_version_id,
                 checksum, snapshot_hash, original_filename, document_date, model_type,
                 node_count, formula_node_count, review_required_count,
                 analyzer_version, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                model_version_id,
                series["series_id"],
                dataset_id,
                doc_id,
                document.get("logical_doc_id"),
                version_payload["document_version_no"],
                previous["model_version_id"] if previous else None,
                reverted["model_version_id"] if reverted else None,
                str(document.get("checksum") or ""),
                snapshot_hash,
                version_payload["original_filename"],
                document.get("document_date"),
                document.get("doc_subtype"),
                version_payload["node_count"],
                version_payload["formula_node_count"],
                review_required_count,
                VALUATION_ANALYZER_VERSION,
                now,
            ),
        )
        for node in nodes:
            node_id = f"vmn_{_digest(series['series_id'], node['canonical_key'])}"
            conn.execute(
                """
                INSERT INTO valuation_model_nodes
                    (node_id, series_id, canonical_key, node_kind, metric_key,
                     display_name, scope, period, scenario, first_seen_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(series_id, canonical_key) DO UPDATE SET
                    display_name=excluded.display_name, updated_at=excluded.updated_at
                """,
                (
                    node_id,
                    series["series_id"],
                    node["canonical_key"],
                    node["node_kind"],
                    node["metric_key"],
                    node["display_name"],
                    node["scope"],
                    node["period"],
                    node["scenario"],
                    now,
                    now,
                ),
            )

            conn.execute(
                """
                INSERT INTO valuation_model_node_values
                    (node_value_id, model_version_id, node_id, value_numeric,
                     value_text, unit, formula, formula_fingerprint, sheet_name,
                     cell_ref, evidence_id, quality_status, confidence,
                     metadata_json, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    f"vmnv_{_digest(model_version_id, node_id)}",
                    model_version_id,
                    node_id,
                    node["value_numeric"],
                    node["value_text"],
                    node["unit"],
                    node["formula"],
                    node["formula_fingerprint"],
                    node["sheet_name"],
                    node["cell_ref"],
                    node["evidence_id"],
                    node["quality_status"],
                    node["confidence"],
                    _json(node["metadata"]),
                    now,
                ),
            )

        overview_payload = private_fund_valuation_overview.ensure_model_overview(
            conn,
            dataset_id=dataset_id,
            series=dict(series),
            version={**dict(document), **version_payload, "doc_id": doc_id},
        )

        changes: list[dict[str, Any]] = []
        changes_created = alerts_created = 0
        if previous:
            changes = _diff_value_maps(
                _version_values(conn, str(previous["model_version_id"])),
                _version_values(conn, model_version_id),
            )
            changes_created, alerts_created = _persist_changes_and_alerts(
                conn,
                dataset_id=dataset_id,
                series_id=str(series["series_id"]),
                from_model_version_id=str(previous["model_version_id"]),
                to_model_version_id=model_version_id,
                changes=changes,
            )
        analysis_markdown, analysis = _analysis_markdown(
            series,
            version_payload,
            changes,
            reverted_to_version_id=str(reverted["model_version_id"]) if reverted else "",
        )
        previous_analysis = (
            conn.execute(
                """
                SELECT analysis_version_id FROM valuation_analysis_versions
                WHERE series_id=? ORDER BY created_at DESC LIMIT 1
                """,
                (series["series_id"],),
            ).fetchone()
            if previous
            else None
        )
        conn.execute(
            """
            INSERT INTO valuation_analysis_versions
                (analysis_version_id, dataset_id, series_id, model_version_id,
                 previous_analysis_version_id, status, summary_markdown,
                 analysis_json, analyzer_version, created_at)
            VALUES (?, ?, ?, ?, ?, 'completed', ?, ?, ?, ?)
            """,
            (
                f"vma_{_digest(model_version_id, VALUATION_ANALYZER_VERSION)}",
                dataset_id,
                series["series_id"],
                model_version_id,
                previous_analysis["analysis_version_id"] if previous_analysis else None,
                analysis_markdown,
                _json(analysis),
                VALUATION_ANALYZER_VERSION,
                now,
            ),
        )
        current_version_no = int(series["current_version_no"] or 0)
        if version_payload["document_version_no"] >= current_version_no:
            conn.execute(
                """
                UPDATE valuation_model_series
                SET current_model_version_id=?, current_version_no=?, updated_at=?
                WHERE series_id=?
                """,
                (
                    model_version_id,
                    version_payload["document_version_no"],
                    now,
                    series["series_id"],
                ),
            )
        conn.commit()
        return {
            "model_version_id": model_version_id,
            "series_id": series["series_id"],
            "node_count": len(nodes),
            "changes_created": changes_created,
            "alerts_created": alerts_created,
            "overview_id": overview_payload["overview_id"],
            "reverted_to_version_id": reverted["model_version_id"] if reverted else None,
            "already_processed": False,
        }


def _job_payload(row: sqlite3.Row | None) -> dict[str, Any]:
    if row is None:
        return {}
    payload = dict(row)
    payload["payload"] = _decode(payload.pop("payload_json"), {})
    payload["result"] = _decode(payload.pop("result_json"), None)
    return payload


def enqueue_job(
    collection_db: Path,
    dataset_id: str,
    *,
    job_type: str,
    source_id: str,
    payload: dict[str, Any] | None = None,
    priority: int = 100,
    max_attempts: int = 4,
    requeue_failed: bool = False,
    replace_pending: bool = False,
) -> dict[str, Any]:
    now = _now_iso()
    job_id = f"vtj_{_digest(dataset_id, job_type, source_id, VALUATION_ANALYZER_VERSION)}"
    with _connect(collection_db) as conn:
        ensure_valuation_schema(conn, dataset_id)
        scope = payload or {}
        if replace_pending and scope.get("series_id") and scope.get("model_version_id"):
            conn.execute(
                """
                UPDATE valuation_tracking_jobs
                SET status='failed', finished_at=?, locked_at=NULL,
                    last_error='Superseded by a newer refresh request.', updated_at=?
                WHERE dataset_id=? AND job_type=? AND status='queued'
                  AND json_extract(payload_json, '$.series_id')=?
                  AND json_extract(payload_json, '$.model_version_id')=?
                """,
                (
                    now,
                    now,
                    dataset_id,
                    job_type,
                    str(scope["series_id"]),
                    str(scope["model_version_id"]),
                ),
            )
        conn.execute(
            """
            INSERT OR IGNORE INTO valuation_tracking_jobs
                (job_id, dataset_id, job_type, source_id, payload_json,
                 analyzer_version, status, priority, max_attempts,
                 available_at, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, 'queued', ?, ?, ?, ?, ?)
            """,
            (
                job_id,
                dataset_id,
                job_type,
                source_id,
                _json(payload or {}),
                VALUATION_ANALYZER_VERSION,
                int(priority),
                max(1, int(max_attempts)),
                now,
                now,
                now,
            ),
        )
        if requeue_failed:
            conn.execute(
                """
                UPDATE valuation_tracking_jobs
                SET status='queued', attempt_count=0, available_at=?, locked_at=NULL,
                    finished_at=NULL, last_error=NULL, updated_at=?
                WHERE job_id=? AND status='failed'
                """,
                (now, now, job_id),
            )
        conn.commit()
        row = conn.execute(
            "SELECT * FROM valuation_tracking_jobs WHERE job_id=?", (job_id,)
        ).fetchone()
        return _job_payload(row)


def enqueue_model_documents(
    collection_db: Path,
    dataset_id: str,
    *,
    document_ids: list[str] | None = None,
    include_history: bool = True,
    requeue_failed: bool = False,
) -> list[dict[str, Any]]:
    """Discover valuation models and enqueue one idempotent snapshot job per document version."""

    with _connect(collection_db) as conn:
        ensure_valuation_schema(conn, dataset_id)
        documents = _model_documents(
            conn,
            dataset_id,
            document_ids=document_ids,
            current_only=not include_history,
        )
        conn.commit()
    return [
        enqueue_job(
            collection_db,
            dataset_id,
            job_type="model_version_ingested",
            source_id=str(document["doc_id"]),
            payload={
                "doc_id": document["doc_id"],
                "logical_doc_id": document.get("logical_doc_id"),
                "document_version_no": document.get("version_no"),
            },
            priority=40 + int(document.get("version_no") or 1),
            requeue_failed=requeue_failed,
        )
        for document in documents
    ]


def _current_document_fingerprint(conn: sqlite3.Connection, dataset_id: str) -> str:
    """Return a stable fingerprint for the current project evidence set."""

    if "documents" not in _tables(conn):
        return "empty"
    rows = conn.execute(
        """
        SELECT doc_id, checksum, doc_type, version_no
        FROM documents
        WHERE dataset_id=? AND status='indexed' AND COALESCE(is_current,1)=1
          AND COALESCE(lifecycle_state,'active')='active'
        ORDER BY doc_id
        """,
        (dataset_id,),
    ).fetchall()
    return _digest(
        *(
            f"{row['doc_id']}:{row['checksum']}:{row['doc_type']}:{row['version_no']}"
            for row in rows
        ),
        length=40,
    )


def enqueue_context_refresh(
    collection_db: Path,
    dataset_id: str,
    *,
    source_id: str = "",
    series_id: str = "",
    model_version_id: str = "",
    requeue_failed: bool = False,
    replace_pending: bool = False,
    document_ids: list[str] | None = None,
) -> dict[str, Any]:
    """Queue one version-scoped auxiliary-card and impact-card refresh."""

    with _connect(collection_db) as conn:
        ensure_valuation_schema(conn, dataset_id)
        fingerprint = _current_document_fingerprint(conn, dataset_id)
        conn.commit()
    selected_document_ids = list(
        dict.fromkeys(str(item).strip() for item in (document_ids or []) if str(item).strip())
    )
    normalized_document_ids = selected_document_ids or None
    selection_mode = "selected_documents" if normalized_document_ids else "all_current"
    scope = {
        "document_fingerprint": fingerprint,
        "parent_ingest_job_id": source_id,
        "series_id": str(series_id or ""),
        "model_version_id": str(model_version_id or ""),
        "selection_mode": selection_mode,
        "document_ids": normalized_document_ids,
    }
    manual_run_key = source_id if str(source_id).startswith("manual-") else ""
    refresh_source = (
        "context:"
        f"{scope['model_version_id']}:{fingerprint}:"
        f"{private_fund_valuation_impact_agent.EXTRACTOR_VERSION}:"
        f"{selection_mode}:{_digest(_json(normalized_document_ids))}:{manual_run_key}"
        if scope["model_version_id"]
        else f"{fingerprint}:{source_id}"
        if source_id
        else fingerprint
    )
    return enqueue_job(
        collection_db,
        dataset_id,
        job_type="valuation_context_refresh",
        source_id=refresh_source,
        payload=scope,
        priority=90,
        requeue_failed=requeue_failed,
        replace_pending=replace_pending,
    )


def enqueue_model_metric_refresh(
    collection_db: Path,
    dataset_id: str,
    *,
    series_id: str,
    model_version_id: str,
    refresh_bucket: str,
    trigger: str = "manual_refresh",
    requeue_failed: bool = False,
    replace_pending: bool = False,
) -> dict[str, Any]:
    """Queue a scoped model-only five-metric rebuild before market refresh."""

    bucket = str(refresh_bucket or "").strip()
    if not bucket:
        raise ValueError("model metric refresh bucket is required")
    scope = {
        "refresh_bucket": bucket,
        "trigger": str(trigger or "manual_refresh"),
        "series_id": str(series_id),
        "model_version_id": str(model_version_id),
    }
    return enqueue_job(
        collection_db,
        dataset_id,
        job_type="model_metric_refresh",
        source_id=f"model-metrics:{scope['model_version_id']}:{bucket}",
        payload=scope,
        priority=70,
        max_attempts=2,
        requeue_failed=requeue_failed,
        replace_pending=replace_pending,
    )


def enqueue_market_data_refresh(
    collection_db: Path,
    dataset_id: str,
    *,
    refresh_bucket: str,
    trigger: str = "scheduled_interval",
    series_id: str = "",
    model_version_id: str = "",
    requeue_failed: bool = False,
    replace_pending: bool = False,
) -> dict[str, Any]:
    """Queue one idempotent, optionally version-scoped market refresh."""

    bucket = str(refresh_bucket or "").strip()
    if not bucket:
        raise ValueError("market refresh bucket is required")
    scope = {
        "refresh_bucket": bucket,
        "trigger": str(trigger or "scheduled_interval"),
        "series_id": str(series_id or ""),
        "model_version_id": str(model_version_id or ""),
    }
    source = (
        f"market-data:{scope['model_version_id']}:{bucket}"
        if scope["model_version_id"]
        else f"market-data:{bucket}"
    )
    return enqueue_job(
        collection_db,
        dataset_id,
        job_type="market_data_refresh",
        source_id=source,
        payload=scope,
        priority=80,
        max_attempts=4,
        requeue_failed=requeue_failed,
        replace_pending=replace_pending,
    )


def _valuation_candidate_currency(unit: Any) -> str:
    normalized = str(unit or "").strip().upper()
    if normalized.startswith(("CNY", "RMB")):
        return "CNY"
    if normalized.startswith("HKD"):
        return "HKD"
    if normalized.startswith("USD"):
        return "USD"
    if normalized.startswith("EUR"):
        return "EUR"
    return ""


def _valuation_candidate_evidence(
    *,
    version: dict[str, Any],
    analysis: dict[str, Any],
) -> list[dict[str, Any]]:
    labels = {"upside": "乐观目标价", "base": "基准目标价", "downside": "悲观目标价"}
    evidence: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    entries = [
        (scenario, labels.get(str(scenario.get("scenario") or ""), "模型目标价"))
        for scenario in analysis.get("scenarios") or []
        if isinstance(scenario, dict)
    ]
    bvps = analysis.get("bvps")
    if isinstance(bvps, dict):
        entries.append((bvps, "每股净资产"))
    valuation_date = analysis.get("valuation_date")
    if isinstance(valuation_date, dict):
        entries.append((valuation_date, "估值日期"))
    for entry, label in entries:
        evidence_ids = [str(item) for item in entry.get("evidence_ids") or [] if str(item)]
        if not evidence_ids and entry.get("evidence_id"):
            evidence_ids = [str(entry["evidence_id"])]
        source_cells = [str(item) for item in entry.get("source_cells") or [] if str(item)]
        if not source_cells and entry.get("source"):
            source_cells = [str(entry["source"])]
        for index, evidence_id in enumerate(evidence_ids or [""]):
            source_ref = source_cells[min(index, len(source_cells) - 1)] if source_cells else ""
            key = (evidence_id, source_ref)
            if key in seen:
                continue
            seen.add(key)
            sheet_name, cell_range = "", ""
            if "!" in source_ref:
                sheet_name, cell_range = source_ref.rsplit("!", 1)
            assumption_name = str(entry.get("assumption_name") or "").strip()
            assumption_value = _safe_float(entry.get("assumption_value"))
            is_assumption_source = bool(
                assumption_name
                and assumption_value is not None
                and source_ref
                and source_ref != str(entry.get("source") or "")
            )
            if is_assumption_source:
                scenario_label = {
                    "upside": "乐观情景",
                    "base": "基准情景",
                    "downside": "悲观情景",
                }.get(str(entry.get("scenario") or ""), "估值情景")
                displayed_assumption = (
                    assumption_value * 100 if abs(assumption_value) <= 1 else assumption_value
                )
                source_text = f"{scenario_label} {assumption_name}：{displayed_assumption:.2f}%"
                evidence_role = "scenario_assumption"
            else:
                source_text = f"{label}：{entry.get('value')} {entry.get('unit') or ''}".strip()
                evidence_role = "derived_value"
            evidence.append(
                {
                    "evidence_id": evidence_id,
                    "evidence_type": "cell",
                    "document_id": str(version.get("doc_id") or ""),
                    "document_name": str(version.get("original_filename") or ""),
                    "sheet_name": sheet_name,
                    "cell_range": cell_range,
                    "source_ref": source_ref,
                    "source_text": source_text,
                    "content_type": "excel_cell",
                    "document_date": str(version.get("document_date") or ""),
                    "metadata": {
                        "scenario": str(entry.get("scenario") or ""),
                        "derivation_method": str(entry.get("derivation_method") or ""),
                        "evidence_role": evidence_role,
                    },
                }
            )
    return evidence


def _investment_valuation_candidate(
    *,
    dataset_id: str,
    series: dict[str, Any],
    version: dict[str, Any],
    analysis: dict[str, Any],
) -> dict[str, Any] | None:
    scenarios = [dict(item) for item in analysis.get("scenarios") or [] if isinstance(item, dict)]
    base = next((item for item in scenarios if item.get("scenario") == "base"), None)
    if base is None and len(scenarios) == 1:
        base = scenarios[0]
    base_value = _safe_float((base or {}).get("value"))
    if base is None or base_value is None:
        return None
    unit = str(base.get("unit") or "")
    currency = _valuation_candidate_currency(unit)
    numeric_metrics: list[dict[str, Any]] = []
    scenario_specs = {
        "upside": ("target_price_high", "乐观目标价", "range_upper"),
        "downside": ("target_price_low", "悲观目标价", "range_lower"),
    }
    for scenario in scenarios:
        spec = scenario_specs.get(str(scenario.get("scenario") or ""))
        value = _safe_float(scenario.get("value"))
        if spec is None or value is None:
            continue
        key, label, comparison = spec
        numeric_metrics.append(
            {
                "key": key,
                "label": label,
                "value": value,
                "unit": str(scenario.get("unit") or unit),
                "currency": _valuation_candidate_currency(scenario.get("unit") or unit),
                "role": "supporting",
                "comparison": comparison,
            }
        )
    assumption_value = _safe_float(base.get("assumption_value"))
    if assumption_value is not None and str(base.get("assumption_name") or "").upper() == "WACC":
        numeric_metrics.append(
            {
                "key": "wacc",
                "label": "基准 WACC",
                "value": assumption_value * 100
                if abs(assumption_value) <= 1
                else assumption_value,
                "unit": "%",
                "currency": "",
                "role": "supporting",
            }
        )
    bvps = analysis.get("bvps")
    if isinstance(bvps, dict) and (bvps_value := _safe_float(bvps.get("value"))) is not None:
        numeric_metrics.append(
            {
                "key": "bvps",
                "label": f"BVPS · {(bvps.get('period') or '期间未注明')!s}",
                "value": bvps_value,
                "unit": str(bvps.get("unit") or unit),
                "currency": _valuation_candidate_currency(bvps.get("unit") or unit),
                "role": "supporting",
            }
        )
    if (pbv := _safe_float(base.get("pbv_implied"))) is not None:
        numeric_metrics.append(
            {
                "key": "pbv_implied",
                "label": "基准 P/BV Implied",
                "value": pbv,
                "unit": "x",
                "currency": "",
                "role": "supporting",
            }
        )
    scenario_labels = {"upside": "乐观", "base": "基准", "downside": "悲观"}
    scenario_summary = " / ".join(
        f"{scenario_labels.get(str(item.get('scenario') or ''), '情景')}"
        f" {float(item['value']):.2f}"
        for item in scenarios
        if _safe_float(item.get("value")) is not None
    )
    method = str(analysis.get("method") or "")
    valuation_date = analysis.get("valuation_date")
    valuation_date_value = (
        str(valuation_date.get("value") or "") if isinstance(valuation_date, dict) else ""
    )
    valuation_age_days: int | None = None
    if valuation_date_value:
        try:
            valuation_age_days = (
                datetime.now(timezone.utc).date()
                - datetime.fromisoformat(valuation_date_value).date()
            ).days
        except ValueError:
            valuation_age_days = None
    return {
        "candidate_id": f"ifc_{_digest(dataset_id, series['series_id'], 'valuation_target')}",
        "category": "valuation_assumption",
        "field_key": "valuation_assumption.target_price",
        "field_name": "DCF每股合理价值" if method == "dcf_wacc_sensitivity" else "目标价",
        "value_type": "number",
        "value_numeric": base_value,
        "value_text": str(base_value),
        "unit": unit,
        "currency": currency,
        "report_period": str(
            valuation_date_value or base.get("period") or version.get("document_date") or "估值日"
        ),
        "scope": "base",
        "status": "pending_confirmation",
        "confidence": float(base.get("confidence") or 0.85),
        "evidence": _valuation_candidate_evidence(version=version, analysis=analysis),
        "metadata": {
            "candidate_owner": "valuation_model",
            "extraction_method": "valuation_model_deterministic",
            "series_id": str(series.get("series_id") or ""),
            "model_version_id": str(version.get("model_version_id") or ""),
            "target_scenario_method": method,
            "target_scenarios": scenarios,
            "numeric_metrics": numeric_metrics,
            "valuation_date": valuation_date_value,
            "valuation_date_source": (
                str(valuation_date.get("source") or "") if isinstance(valuation_date, dict) else ""
            ),
            "valuation_age_days": valuation_age_days,
            "valuation_model_stale": bool(
                valuation_age_days is not None and valuation_age_days > 365
            ),
            "valuation_stale_threshold_days": 365,
            "numeric_summary": (
                f"{scenario_summary}。幅度比仅衡量目标价涨跌空间，不代表情景发生概率。"
                if scenario_summary
                else ""
            ),
        },
    }


def sync_investment_valuation_candidates(
    collection_db: Path,
    dataset_id: str,
    *,
    series_id: str = "",
    model_version_id: str = "",
) -> dict[str, Any]:
    """Reconcile Agent-owned target-price candidates without creating rule-owned values.

    Target-price semantics belong to the pre-investment extraction Agent. Valuation
    tracking consumes that candidate as evidence, but must not manufacture a second
    candidate from metric-name, period, or unit heuristics.
    """

    del series_id, model_version_id  # retained for the public reconciliation API
    with _connect(collection_db) as conn:
        ensure_valuation_schema(conn, dataset_id)
        if "investment_tracking_targets" not in _tables(conn):
            return {"status": "skipped", "reason": "investment_target_missing", "candidates": []}
        target = conn.execute(
            "SELECT 1 FROM investment_tracking_targets WHERE dataset_id=?",
            (dataset_id,),
        ).fetchone()
        if target is None:
            return {"status": "skipped", "reason": "investment_target_missing", "candidates": []}
        if "investment_field_candidates" not in _tables(conn):
            return {
                "status": "completed",
                "reason": "agent_target_price_unavailable",
                "candidates": [],
            }
        rows = conn.execute(
            """
            SELECT candidate_id
            FROM investment_field_candidates
            WHERE dataset_id=?
              AND field_key='valuation_assumption.target_price'
              AND status<>'rejected'
              AND COALESCE(json_extract(metadata_json, '$.extraction_method'), '')
                  IN ('llm_agent_tool_retrieval', 'llm_evidence_whitelist')
            ORDER BY CASE status WHEN 'verified' THEN 0 ELSE 1 END,
                     confidence DESC, updated_at DESC, candidate_id
            """,
            (dataset_id,),
        ).fetchall()
    candidate_ids = [str(row["candidate_id"]) for row in rows]
    return {
        "status": "completed",
        "reason": "" if candidate_ids else "agent_target_price_unavailable",
        "candidates": candidate_ids,
    }


def refresh_current_model_metrics(
    collection_db: Path,
    dataset_id: str,
    *,
    series_id: str = "",
    model_version_id: str = "",
) -> dict[str, Any]:
    """Recompute current model values without depending on a market provider."""

    refreshed: list[dict[str, Any]] = []
    with _connect(collection_db) as conn:
        ensure_valuation_schema(conn, dataset_id)
        series_rows = conn.execute(
            """
            SELECT * FROM valuation_model_series
            WHERE dataset_id=? AND current_model_version_id IS NOT NULL
              AND (?='' OR series_id=?)
              AND (?='' OR current_model_version_id=?)
            ORDER BY updated_at DESC
            """,
            (
                dataset_id,
                str(series_id or ""),
                str(series_id or ""),
                str(model_version_id or ""),
                str(model_version_id or ""),
            ),
        ).fetchall()
        for series_row in series_rows:
            version_row = conn.execute(
                """
                SELECT * FROM valuation_model_versions
                WHERE dataset_id=? AND model_version_id=?
                """,
                (dataset_id, series_row["current_model_version_id"]),
            ).fetchone()
            if version_row is None:
                continue
            result = private_fund_valuation_metrics.refresh_model_metric_values(
                conn,
                dataset_id=dataset_id,
                series=dict(series_row),
                version=dict(version_row),
            )
            refreshed.append(
                {
                    "series_id": series_row["series_id"],
                    "model_version_id": version_row["model_version_id"],
                    "model_metric_count": result["model_metric_count"],
                }
            )
        conn.commit()
    investment_candidate_sync = sync_investment_valuation_candidates(
        collection_db,
        dataset_id,
        series_id=series_id,
        model_version_id=model_version_id,
    )
    return {
        "series": refreshed,
        "series_count": len(refreshed),
        "investment_candidate_sync": investment_candidate_sync,
    }


def refresh_current_market_data(
    collection_db: Path,
    dataset_id: str,
    *,
    provider: private_fund_valuation_metrics.MarketDataProvider | None = None,
    series_id: str = "",
    model_version_id: str = "",
) -> dict[str, Any]:
    """Refresh market snapshots without rerunning cards or LLM analysis."""

    provider = provider or private_fund_valuation_metrics.default_market_data_provider()
    refreshed: list[dict[str, Any]] = []
    failed_series: list[str] = []
    with _connect(collection_db) as conn:
        ensure_valuation_schema(conn, dataset_id)
        series_rows = conn.execute(
            """
            SELECT * FROM valuation_model_series
            WHERE dataset_id=? AND current_model_version_id IS NOT NULL
              AND (?='' OR series_id=?)
              AND (?='' OR current_model_version_id=?)
            ORDER BY updated_at DESC
            """,
            (
                dataset_id,
                str(series_id or ""),
                str(series_id or ""),
                str(model_version_id or ""),
                str(model_version_id or ""),
            ),
        ).fetchall()
        for series_row in series_rows:
            version_row = conn.execute(
                """
                SELECT * FROM valuation_model_versions
                WHERE dataset_id=? AND model_version_id=?
                """,
                (dataset_id, series_row["current_model_version_id"]),
            ).fetchone()
            if version_row is None:
                continue
            comparison = private_fund_valuation_metrics.refresh_metric_comparison(
                conn,
                dataset_id=dataset_id,
                series=dict(series_row),
                version=dict(version_row),
                provider=provider,
            )
            status = str(comparison.get("status") or "unknown")
            error_message = str(comparison.get("error_message") or "").lower()
            retryable_unavailable = status == "unavailable" and any(
                marker in error_message
                for marker in ("did not respond within", "timed out", "timeout", "connection")
            )
            if status == "failed" or retryable_unavailable:
                failed_series.append(str(series_row["series_id"]))
            refreshed.append(
                {
                    "series_id": series_row["series_id"],
                    "model_version_id": version_row["model_version_id"],
                    "snapshot_id": comparison.get("snapshot_id"),
                    "provider": comparison.get("provider"),
                    "status": status,
                    "as_of": comparison.get("as_of"),
                    "error_message": comparison.get("error_message"),
                }
            )
        conn.commit()
    if failed_series:
        raise RuntimeError("market-data refresh failed for series: " + ", ".join(failed_series))
    return {"series": refreshed, "series_count": len(refreshed)}


def refresh_current_context_cards(
    collection_db: Path,
    dataset_id: str,
    *,
    llm_client: Any | None = None,
    series_id: str = "",
    model_version_id: str = "",
    document_ids: list[str] | None = None,
) -> dict[str, Any]:
    """Generate auxiliary context and valuation-impact cards from stored facts."""

    refreshed: list[dict[str, Any]] = []
    with _connect(collection_db) as conn:
        ensure_valuation_schema(conn, dataset_id)
        series_rows = conn.execute(
            """
            SELECT * FROM valuation_model_series
            WHERE dataset_id=? AND current_model_version_id IS NOT NULL
              AND (?='' OR series_id=?)
              AND (?='' OR current_model_version_id=?)
            ORDER BY updated_at DESC
            """,
            (
                dataset_id,
                str(series_id or ""),
                str(series_id or ""),
                str(model_version_id or ""),
                str(model_version_id or ""),
            ),
        ).fetchall()
        for series_row in series_rows:
            version_row = conn.execute(
                """
                SELECT * FROM valuation_model_versions
                WHERE dataset_id=? AND model_version_id=?
                """,
                (dataset_id, series_row["current_model_version_id"]),
            ).fetchone()
            if version_row is None:
                continue
            cards = private_fund_valuation_metrics.refresh_context_cards(
                conn,
                dataset_id=dataset_id,
                model_version_id=str(version_row["model_version_id"]),
            )
            valuation_impacts = private_fund_valuation_metrics.refresh_valuation_impacts(
                conn,
                dataset_id=dataset_id,
                series_id=str(series_row["series_id"]),
                model_version_id=str(version_row["model_version_id"]),
                llm_client=llm_client,
                document_ids=document_ids,
                locale=_current_user_locale(),
            )
            refreshed.append(
                {
                    "series_id": series_row["series_id"],
                    "model_version_id": version_row["model_version_id"],
                    "context_card_count": len(cards),
                    "valuation_impact_status": valuation_impacts.get("status"),
                    "valuation_impact_count": len(valuation_impacts.get("cards") or []),
                }
            )
        conn.commit()
    return {"series": refreshed, "series_count": len(refreshed)}


def refresh_current_metric_analysis(
    collection_db: Path,
    dataset_id: str,
    *,
    provider: private_fund_valuation_metrics.MarketDataProvider | None = None,
    llm_client: Any | None = None,
    document_ids: list[str] | None = None,
) -> dict[str, Any]:
    """Refresh the five comparisons and auxiliary cards for every current model."""

    provider = provider or private_fund_valuation_metrics.default_market_data_provider()
    refreshed: list[dict[str, Any]] = []
    with _connect(collection_db) as conn:
        ensure_valuation_schema(conn, dataset_id)
        series_rows = conn.execute(
            """
            SELECT * FROM valuation_model_series
            WHERE dataset_id=? AND current_model_version_id IS NOT NULL
            ORDER BY updated_at DESC
            """,
            (dataset_id,),
        ).fetchall()
        for series_row in series_rows:
            version_row = conn.execute(
                """
                SELECT * FROM valuation_model_versions
                WHERE dataset_id=? AND model_version_id=?
                """,
                (dataset_id, series_row["current_model_version_id"]),
            ).fetchone()
            if version_row is None:
                continue
            comparison = private_fund_valuation_metrics.refresh_metric_comparison(
                conn,
                dataset_id=dataset_id,
                series=dict(series_row),
                version=dict(version_row),
                provider=provider,
                llm_client=llm_client,
            )
            cards = private_fund_valuation_metrics.refresh_context_cards(
                conn,
                dataset_id=dataset_id,
                model_version_id=str(version_row["model_version_id"]),
            )
            valuation_impacts = private_fund_valuation_metrics.refresh_valuation_impacts(
                conn,
                dataset_id=dataset_id,
                series_id=str(series_row["series_id"]),
                model_version_id=str(version_row["model_version_id"]),
                llm_client=llm_client,
                document_ids=document_ids,
            )
            refreshed.append(
                {
                    "series_id": series_row["series_id"],
                    "model_version_id": version_row["model_version_id"],
                    "market_data": {
                        key: comparison.get(key)
                        for key in ("snapshot_id", "provider", "status", "as_of", "error_message")
                    },
                    "skill_extraction": {
                        key: (comparison.get("skill_extraction") or {}).get(key)
                        for key in (
                            "status",
                            "extraction_id",
                            "skill_name",
                            "extractor_version",
                            "applied_metric_keys",
                            "conflict_metric_keys",
                            "manual_metric_keys",
                            "error_message",
                        )
                    },
                    "comparison_count": len(comparison.get("comparisons") or []),
                    "context_card_count": len(cards),
                    "valuation_impact_status": valuation_impacts.get("status"),
                    "valuation_impact_count": len(valuation_impacts.get("cards") or []),
                }
            )
        conn.commit()
    return {"series": refreshed, "series_count": len(refreshed)}


def _claim_job(conn: sqlite3.Connection) -> sqlite3.Row | None:
    now = _now_iso()
    conn.execute("BEGIN IMMEDIATE")
    row = conn.execute(
        """
        SELECT * FROM valuation_tracking_jobs
        WHERE status='queued' AND available_at<=?
        ORDER BY priority, created_at LIMIT 1
        """,
        (now,),
    ).fetchone()
    if row is None:
        conn.commit()
        return None
    conn.execute(
        """
        UPDATE valuation_tracking_jobs
        SET status='running', attempt_count=attempt_count+1, locked_at=?,
            started_at=COALESCE(started_at, ?), updated_at=?
        WHERE job_id=? AND status='queued'
        """,
        (now, now, now, row["job_id"]),
    )
    conn.commit()
    return conn.execute(
        "SELECT * FROM valuation_tracking_jobs WHERE job_id=?", (row["job_id"],)
    ).fetchone()


def recover_stale_jobs(
    collection_db: Path, dataset_id: str, *, stale_after_minutes: int = 30
) -> int:
    cutoff = (_now() - timedelta(minutes=stale_after_minutes)).isoformat()
    now = _now_iso()
    with _connect(collection_db) as conn:
        ensure_valuation_schema(conn, dataset_id)
        cursor = conn.execute(
            """
            UPDATE valuation_tracking_jobs
            SET status=CASE WHEN attempt_count>=max_attempts THEN 'failed' ELSE 'queued' END,
                locked_at=NULL, available_at=?,
                finished_at=CASE WHEN attempt_count>=max_attempts THEN ? ELSE NULL END,
                last_error=COALESCE(last_error,'worker lease expired'), updated_at=?
            WHERE dataset_id=? AND status='running' AND locked_at<?
            """,
            (now, now, now, dataset_id, cutoff),
        )
        conn.commit()
        return cursor.rowcount


def process_next_job(
    collection_db: Path,
    dataset_id: str,
    *,
    llm_client: Any | None = None,
) -> dict[str, Any] | None:
    with _connect(collection_db) as conn:
        ensure_valuation_schema(conn, dataset_id)
        conn.commit()
        job = _claim_job(conn)
    if job is None:
        return None
    try:
        job_payload = _decode(job["payload_json"], {})
        scope_series_id = str(job_payload.get("series_id") or "")
        scope_model_version_id = str(job_payload.get("model_version_id") or "")
        if job["job_type"] == "model_version_ingested":
            result = build_model_version(collection_db, dataset_id, str(job["source_id"]))
            scope_series_id = str(result.get("series_id") or "")
            scope_model_version_id = str(result.get("model_version_id") or "")
            if scope_series_id and scope_model_version_id:
                identity_sync = sync_model_series_identity_from_investment_target(
                    collection_db,
                    dataset_id,
                    series_id=scope_series_id,
                    actor="valuation_model_ingest",
                )
                result["identity_sync"] = identity_sync
                enqueue_model_metric_refresh(
                    collection_db,
                    dataset_id,
                    refresh_bucket=f"model-{scope_model_version_id}",
                    trigger="model_ingested",
                    series_id=scope_series_id,
                    model_version_id=scope_model_version_id,
                )
                identity_updated_series = {
                    str(item.get("series_id") or "")
                    for item in identity_sync.get("updated") or []
                    if isinstance(item, dict)
                }
                if scope_series_id not in identity_updated_series:
                    enqueue_market_data_refresh(
                        collection_db,
                        dataset_id,
                        refresh_bucket=f"model-{scope_model_version_id}",
                        trigger="model_ingested",
                        series_id=scope_series_id,
                        model_version_id=scope_model_version_id,
                    )
                enqueue_context_refresh(
                    collection_db,
                    dataset_id,
                    source_id=str(job["job_id"]),
                    series_id=scope_series_id,
                    model_version_id=scope_model_version_id,
                )
        elif job["job_type"] == "model_metric_refresh":
            result = refresh_current_model_metrics(
                collection_db,
                dataset_id,
                series_id=scope_series_id,
                model_version_id=scope_model_version_id,
            )
        elif job["job_type"] == "market_data_refresh":
            result = refresh_current_market_data(
                collection_db,
                dataset_id,
                series_id=scope_series_id,
                model_version_id=scope_model_version_id,
            )
        elif job["job_type"] == "valuation_context_refresh":
            selected_document_ids = [
                str(item).strip()
                for item in (job_payload.get("document_ids") or [])
                if str(item).strip()
            ]
            result = refresh_current_context_cards(
                collection_db,
                dataset_id,
                llm_client=llm_client,
                series_id=scope_series_id,
                model_version_id=scope_model_version_id,
                document_ids=selected_document_ids or None,
            )
        elif job["job_type"] == "agent_analysis":
            from omnigent.server import private_fund_valuation_agent

            analysis = private_fund_valuation_agent.run_agent_analysis(
                collection_db,
                dataset_id,
                str(job["source_id"]),
                llm_client=llm_client,
            )
            result = {
                "analysis_id": analysis["analysis_id"],
                "status": analysis["status"],
                "evidence_count": len(analysis.get("evidence_ids") or []),
                "recommendation_count": len(
                    (analysis.get("analysis") or {}).get("recommended_changes") or []
                ),
            }
        else:
            raise ValueError(f"unsupported valuation job type: {job['job_type']}")
        now = _now_iso()
        with _connect(collection_db) as conn:
            conn.execute(
                """
                UPDATE valuation_tracking_jobs
                SET status='completed', result_json=?, finished_at=?, locked_at=NULL,
                    last_error=NULL, updated_at=? WHERE job_id=?
                """,
                (_json(result), now, now, job["job_id"]),
            )
            conn.commit()
            return _job_payload(
                conn.execute(
                    "SELECT * FROM valuation_tracking_jobs WHERE job_id=?", (job["job_id"],)
                ).fetchone()
            )
    except Exception as exc:  # noqa: BLE001
        attempt_count = int(job["attempt_count"] or 0)
        max_attempts = int(job["max_attempts"] or 4)
        status = "failed" if attempt_count >= max_attempts else "queued"
        retry_index = min(max(0, attempt_count - 1), len(_RETRY_DELAYS_SECONDS) - 1)
        available_at = (_now() + timedelta(seconds=_RETRY_DELAYS_SECONDS[retry_index])).isoformat()
        now = _now_iso()
        with _connect(collection_db) as conn:
            conn.execute(
                """
                UPDATE valuation_tracking_jobs
                SET status=?, available_at=?, locked_at=NULL, finished_at=?,
                    last_error=?, updated_at=? WHERE job_id=?
                """,
                (
                    status,
                    available_at,
                    now if status == "failed" else None,
                    str(exc)[:2000],
                    now,
                    job["job_id"],
                ),
            )
            conn.commit()
            return _job_payload(
                conn.execute(
                    "SELECT * FROM valuation_tracking_jobs WHERE job_id=?", (job["job_id"],)
                ).fetchone()
            )


def _version_payload(conn: sqlite3.Connection, row: sqlite3.Row) -> dict[str, Any]:
    payload = dict(row)
    analysis = conn.execute(
        "SELECT * FROM valuation_analysis_versions WHERE model_version_id=?",
        (row["model_version_id"],),
    ).fetchone()
    if analysis:
        payload["analysis"] = {
            **dict(analysis),
            "analysis": _decode(analysis["analysis_json"], {}),
        }
        payload["analysis"].pop("analysis_json", None)
    else:
        payload["analysis"] = None
    return payload


def list_series(collection_db: Path, dataset_id: str) -> list[dict[str, Any]]:
    with _connect(collection_db) as conn:
        ensure_valuation_schema(conn, dataset_id)
        conn.commit()
        payloads = []
        for row in conn.execute(
            "SELECT * FROM valuation_model_series WHERE dataset_id=? ORDER BY updated_at DESC",
            (dataset_id,),
        ):
            payload = dict(row)
            versions = [
                _version_payload(conn, version)
                for version in conn.execute(
                    """
                    SELECT * FROM valuation_model_versions
                    WHERE series_id=? ORDER BY document_version_no DESC, created_at DESC
                    """,
                    (row["series_id"],),
                )
            ]
            payload["versions"] = versions
            payload["version_count"] = len(versions)
            latest_id = payload.get("current_model_version_id")
            latest = next(
                (version for version in versions if version["model_version_id"] == latest_id),
                versions[0] if versions else None,
            )
            payload["current_version"] = latest
            payload["identity_audit"] = [
                {
                    **dict(audit_row),
                    "validation_reasons": _decode(audit_row["validation_reasons_json"], []),
                    "candidate": _decode(audit_row["candidate_json"], {}),
                }
                for audit_row in conn.execute(
                    """
                    SELECT * FROM valuation_model_identity_audit
                    WHERE dataset_id=? AND series_id=?
                    ORDER BY created_at DESC LIMIT 20
                    """,
                    (dataset_id, row["series_id"]),
                )
            ]
            for audit_item in payload["identity_audit"]:
                audit_item.pop("validation_reasons_json", None)
                audit_item.pop("candidate_json", None)
            payload["metric_analysis"] = (
                private_fund_valuation_metrics.latest_metric_payload(
                    conn,
                    dataset_id=dataset_id,
                    series_id=str(row["series_id"]),
                    model_version_id=str(latest["model_version_id"]),
                )
                if latest
                else {
                    "market_data": {
                        "status": "pending",
                        "provider": "",
                        "as_of": "",
                        "error_message": "等待估值模型版本。",
                    },
                    "metric_comparisons": [],
                    "context_cards": [],
                    "valuation_impacts": {
                        "status": "pending",
                        "cards": [],
                        "error_message": "等待基于项目资料生成估值影响。",
                    },
                }
            )
            payloads.append(payload)
        return payloads


def get_model_version(
    collection_db: Path,
    dataset_id: str,
    model_version_id: str,
) -> dict[str, Any]:
    with _connect(collection_db) as conn:
        ensure_valuation_schema(conn, dataset_id)
        row = conn.execute(
            """
            SELECT * FROM valuation_model_versions
            WHERE dataset_id=? AND model_version_id=?
            """,
            (dataset_id, model_version_id),
        ).fetchone()
        if row is None:
            raise KeyError(model_version_id)
        return _version_payload(conn, row)


def get_model_overview(
    collection_db: Path,
    dataset_id: str,
    series_id: str,
    model_version_id: str,
) -> dict[str, Any]:
    """Return or idempotently backfill the structured and HTML model overview."""

    with _connect(collection_db) as conn:
        ensure_valuation_schema(conn, dataset_id)
        series = conn.execute(
            "SELECT * FROM valuation_model_series WHERE dataset_id=? AND series_id=?",
            (dataset_id, series_id),
        ).fetchone()
        version = conn.execute(
            """
            SELECT * FROM valuation_model_versions
            WHERE dataset_id=? AND series_id=? AND model_version_id=?
            """,
            (dataset_id, series_id, model_version_id),
        ).fetchone()
        if series is None or version is None:
            raise KeyError(model_version_id)
        overview = private_fund_valuation_overview.ensure_model_overview(
            conn,
            dataset_id=dataset_id,
            series=dict(series),
            version=dict(version),
        )
        conn.commit()
        return overview


def compare_versions(
    collection_db: Path,
    dataset_id: str,
    series_id: str,
    from_model_version_id: str,
    to_model_version_id: str,
) -> dict[str, Any]:
    with _connect(collection_db) as conn:
        ensure_valuation_schema(conn, dataset_id)
        series = conn.execute(
            "SELECT * FROM valuation_model_series WHERE dataset_id=? AND series_id=?",
            (dataset_id, series_id),
        ).fetchone()
        if series is None:
            raise KeyError(series_id)
        versions = {
            str(row["model_version_id"]): row
            for row in conn.execute(
                """
                SELECT * FROM valuation_model_versions
                WHERE series_id=? AND model_version_id IN (?, ?)
                """,
                (series_id, from_model_version_id, to_model_version_id),
            )
        }
        if from_model_version_id not in versions or to_model_version_id not in versions:
            raise KeyError("valuation model version")
        changes = _diff_value_maps(
            _version_values(conn, from_model_version_id),
            _version_values(conn, to_model_version_id),
        )
        return {
            "series": dict(series),
            "from_version": _version_payload(conn, versions[from_model_version_id]),
            "to_version": _version_payload(conn, versions[to_model_version_id]),
            "changes": changes,
        }


def update_model_series_identity(
    collection_db: Path,
    dataset_id: str,
    series_id: str,
    *,
    company_name: str,
    company_ticker: str,
    actor: str = "user",
    change_source: str = "manual_entry",
) -> dict[str, Any]:
    name = str(company_name or "").strip()
    ticker = str(company_ticker or "").strip()
    if not name:
        raise ValueError("company_name is required")
    if not ticker:
        raise ValueError("company_ticker is required")
    with _connect(collection_db) as conn:
        ensure_valuation_schema(conn, dataset_id)
        series = conn.execute(
            "SELECT * FROM valuation_model_series WHERE dataset_id=? AND series_id=?",
            (dataset_id, series_id),
        ).fetchone()
        if series is None:
            raise KeyError(series_id)
        candidate, validation_reasons = _find_security_candidate(
            conn,
            company_name=name,
            ticker=ticker,
        )
        if validation_reasons:
            raise ValueError("; ".join(validation_reasons))
        if candidate is None:
            raise ValueError("security_not_found_in_supported_directory")
        canonical_ticker = str(candidate["ticker"])
        canonical_name = str(candidate["company_name"])
        now = _now_iso()
        audit_id = f"vmia_{_digest(dataset_id, series_id, now, change_source)}"
        conn.execute(
            """
            INSERT INTO valuation_model_identity_audit
                (audit_id, dataset_id, series_id, old_company_name, old_company_ticker,
                 new_company_name, new_company_ticker, change_source, actor,
                 validation_status, validation_reasons_json, candidate_json, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'validated_directory_match', ?, ?, ?)
            """,
            (
                audit_id,
                dataset_id,
                series_id,
                series["company_name"],
                series["company_ticker"],
                canonical_name,
                canonical_ticker,
                change_source,
                actor or "user",
                _json([]),
                _json(candidate),
                now,
            ),
        )
        conn.execute(
            """
            UPDATE valuation_model_series
            SET company_name=?, company_ticker=?, identity_source=?,
                identity_status='validated_directory_match', identity_updated_at=?, updated_at=?
            WHERE dataset_id=? AND series_id=?
            """,
            (canonical_name, canonical_ticker, change_source, now, now, dataset_id, series_id),
        )
        if "valuation_market_snapshots" in _tables(conn):
            snapshot_columns = {
                str(row[1])
                for row in conn.execute("PRAGMA table_info(valuation_market_snapshots)")
            }
            if "is_stale" in snapshot_columns:
                conn.execute(
                    """
                    UPDATE valuation_market_snapshots
                    SET is_stale=1
                    WHERE dataset_id=? AND series_id=? AND COALESCE(is_stale,0)=0
                    """,
                    (dataset_id, series_id),
                )
        updated = conn.execute(
            "SELECT * FROM valuation_model_series WHERE dataset_id=? AND series_id=?",
            (dataset_id, series_id),
        ).fetchone()
        current_model_version_id = (
            str(updated["current_model_version_id"] or "") if updated else ""
        )
        conn.commit()
    jobs: list[dict[str, Any]] = []
    if current_model_version_id:
        bucket = f"identity-{_digest(series_id, canonical_ticker, _now_iso(), length=16)}"
        jobs.append(
            enqueue_market_data_refresh(
                collection_db,
                dataset_id,
                refresh_bucket=bucket,
                trigger="identity_update",
                series_id=series_id,
                model_version_id=current_model_version_id,
                requeue_failed=True,
                replace_pending=True,
            )
        )
    series_payload = next(
        (
            item
            for item in list_series(collection_db, dataset_id)
            if item["series_id"] == series_id
        ),
        None,
    )
    return {
        "series": series_payload,
        "jobs": jobs,
        "audit_id": audit_id,
        "candidate": candidate,
    }


def sync_model_series_identity_from_investment_target(
    collection_db: Path,
    dataset_id: str,
    *,
    series_id: str = "",
    actor: str = "system",
) -> dict[str, Any]:
    """Bind unverified valuation series to the reviewed investment target identity."""

    with _connect(collection_db) as conn:
        ensure_valuation_schema(conn, dataset_id)
        if "investment_tracking_targets" not in _tables(conn):
            return {"status": "skipped", "reason": "investment_target_missing", "updated": []}
        target = conn.execute(
            "SELECT * FROM investment_tracking_targets WHERE dataset_id=?",
            (dataset_id,),
        ).fetchone()
        if target is None:
            return {"status": "skipped", "reason": "investment_target_missing", "updated": []}
        company_name = str(target["company_name"] or "").strip()
        company_ticker = str(target["company_ticker"] or "").strip()
        if not company_name or not company_ticker:
            return {"status": "skipped", "reason": "investment_identity_incomplete", "updated": []}
        try:
            canonical_ticker, _market, _exchange, _provider_symbol = _canonical_security_ticker(
                company_ticker
            )
        except ValueError as exc:
            return {"status": "skipped", "reason": str(exc), "updated": []}
        rows = conn.execute(
            """
            SELECT * FROM valuation_model_series
            WHERE dataset_id=? AND (?='' OR series_id=?)
            ORDER BY updated_at DESC
            """,
            (dataset_id, str(series_id or ""), str(series_id or "")),
        ).fetchall()
        pending_series_ids = [
            str(row["series_id"])
            for row in rows
            if str(row["company_ticker"] or "").upper() != canonical_ticker
            or str(row["identity_status"] or "") != "validated_directory_match"
        ]

    updated: list[dict[str, Any]] = []
    errors: list[dict[str, str]] = []
    for pending_series_id in pending_series_ids:
        try:
            result = update_model_series_identity(
                collection_db,
                dataset_id,
                pending_series_id,
                company_name=company_name,
                company_ticker=company_ticker,
                actor=actor,
                change_source="investment_tracking_target",
            )
            updated.append(
                {
                    "series_id": pending_series_id,
                    "company_name": str((result.get("candidate") or {}).get("company_name") or ""),
                    "company_ticker": str((result.get("candidate") or {}).get("ticker") or ""),
                    "job_count": len(result.get("jobs") or []),
                }
            )
        except (KeyError, ValueError) as exc:
            errors.append({"series_id": pending_series_id, "error": str(exc)})
    return {
        "status": "completed" if not errors else "partial",
        "reason": "",
        "updated": updated,
        "errors": errors,
    }


def list_jobs(collection_db: Path, dataset_id: str, *, limit: int = 50) -> list[dict[str, Any]]:
    with _connect(collection_db) as conn:
        ensure_valuation_schema(conn, dataset_id)
        rows = conn.execute(
            """
            SELECT * FROM valuation_tracking_jobs WHERE dataset_id=?
            ORDER BY created_at DESC LIMIT ?
            """,
            (dataset_id, max(1, min(limit, 200))),
        ).fetchall()
        return [_job_payload(row) for row in rows]


def list_rules(collection_db: Path, dataset_id: str) -> list[dict[str, Any]]:
    with _connect(collection_db) as conn:
        ensure_valuation_schema(conn, dataset_id)
        conn.commit()
        payloads = []
        for row in conn.execute(
            "SELECT * FROM valuation_watch_rules WHERE dataset_id=? ORDER BY created_at",
            (dataset_id,),
        ):
            payload = dict(row)
            payload["change_types"] = _decode(payload.pop("change_types_json"), [])
            payloads.append(payload)
        return payloads


def update_rule(
    collection_db: Path,
    dataset_id: str,
    rule_id: str,
    *,
    active: bool | None = None,
    min_materiality: str | None = None,
) -> dict[str, Any]:
    if min_materiality is not None and min_materiality not in MATERIALITY_RANK:
        raise ValueError("unsupported minimum materiality")
    with _connect(collection_db) as conn:
        ensure_valuation_schema(conn, dataset_id)
        current = conn.execute(
            "SELECT * FROM valuation_watch_rules WHERE dataset_id=? AND rule_id=?",
            (dataset_id, rule_id),
        ).fetchone()
        if current is None:
            raise KeyError(rule_id)
        conn.execute(
            """
            UPDATE valuation_watch_rules SET active=?, min_materiality=?, updated_at=?
            WHERE dataset_id=? AND rule_id=?
            """,
            (
                int(active) if active is not None else current["active"],
                min_materiality or current["min_materiality"],
                _now_iso(),
                dataset_id,
                rule_id,
            ),
        )
        conn.commit()
        payload = dict(
            conn.execute(
                "SELECT * FROM valuation_watch_rules WHERE rule_id=?", (rule_id,)
            ).fetchone()
        )
        payload["change_types"] = _decode(payload.pop("change_types_json"), [])
        return payload


def list_alerts(
    collection_db: Path,
    dataset_id: str,
    *,
    status: str | None = None,
    limit: int = 200,
) -> list[dict[str, Any]]:
    with _connect(collection_db) as conn:
        ensure_valuation_schema(conn, dataset_id)
        sql = "SELECT * FROM valuation_alerts WHERE dataset_id=?"
        params: list[Any] = [dataset_id]
        if status:
            sql += " AND status=?"
            params.append(status)
        sql += (
            " ORDER BY CASE priority WHEN 'critical' THEN 3 WHEN 'high' THEN 2 "
            "WHEN 'medium' THEN 1 ELSE 0 END DESC, created_at DESC LIMIT ?"
        )
        params.append(max(1, min(limit, 500)))
        payloads = []
        for row in conn.execute(sql, params):
            payload = dict(row)
            payload["evidence_ids"] = _decode(payload.pop("evidence_ids_json"), [])
            payloads.append(payload)
        return payloads


def list_metric_alerts(
    collection_db: Path,
    dataset_id: str,
    *,
    status: str | None = None,
    limit: int = 200,
) -> list[dict[str, Any]]:
    """Return only alerts caused by one of the five model-versus-actual gaps."""

    with _connect(collection_db) as conn:
        ensure_valuation_schema(conn, dataset_id)
        sql = "SELECT * FROM valuation_alerts WHERE dataset_id=? AND alert_type='model_actual_gap'"
        params: list[Any] = [dataset_id]
        if status:
            sql += " AND status=?"
            params.append(status)
        sql += (
            " ORDER BY CASE priority WHEN 'critical' THEN 3 WHEN 'high' THEN 2 "
            "WHEN 'medium' THEN 1 ELSE 0 END DESC, created_at DESC LIMIT ?"
        )
        params.append(max(1, min(limit, 500)))
        payloads = []
        for row in conn.execute(sql, params):
            payload = dict(row)
            payload["evidence_ids"] = _decode(payload.pop("evidence_ids_json"), [])
            payloads.append(payload)
        return payloads


def update_alert_status(
    collection_db: Path,
    dataset_id: str,
    alert_id: str,
    *,
    status: str,
    snoozed_until: str = "",
) -> dict[str, Any]:
    if status not in ALERT_STATUSES:
        raise ValueError("unsupported alert status")
    normalized_snooze = ""
    if status == "snoozed":
        if not str(snoozed_until or "").strip():
            raise ValueError("snoozed_until is required when status is snoozed")
        parsed = datetime.fromisoformat(str(snoozed_until).replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        normalized_snooze = parsed.astimezone(timezone.utc).isoformat()
    with _connect(collection_db) as conn:
        ensure_valuation_schema(conn, dataset_id)
        cursor = conn.execute(
            """
            UPDATE valuation_alerts
            SET status=?, snoozed_until=?, updated_at=?
            WHERE dataset_id=? AND alert_id=?
            """,
            (status, normalized_snooze or None, _now_iso(), dataset_id, alert_id),
        )
        if cursor.rowcount == 0:
            raise KeyError(alert_id)
        conn.commit()
        payload = dict(
            conn.execute("SELECT * FROM valuation_alerts WHERE alert_id=?", (alert_id,)).fetchone()
        )
        payload["evidence_ids"] = _decode(payload.pop("evidence_ids_json"), [])
        return payload


def tracking_overview(collection_db: Path, dataset_id: str) -> dict[str, Any]:
    from omnigent.server import private_fund_valuation_agent

    with _connect(collection_db) as conn:
        ensure_valuation_schema(conn, dataset_id)
        now = _now_iso()
        conn.execute(
            """
            UPDATE valuation_alerts SET status='new', snoozed_until=NULL, updated_at=?
            WHERE dataset_id=? AND status='snoozed' AND snoozed_until IS NOT NULL
              AND snoozed_until<=?
            """,
            (now, dataset_id, now),
        )
        conn.commit()
        unread = int(
            conn.execute(
                "SELECT COUNT(*) FROM valuation_alerts WHERE dataset_id=? AND status='new'",
                (dataset_id,),
            ).fetchone()[0]
        )
        unread_metric = int(
            conn.execute(
                """
                SELECT COUNT(*) FROM valuation_alerts
                WHERE dataset_id=? AND status='new' AND alert_type='model_actual_gap'
                """,
                (dataset_id,),
            ).fetchone()[0]
        )
        change_counts = {
            str(row["materiality"]): int(row["count"])
            for row in conn.execute(
                """
                SELECT materiality, COUNT(*) AS count FROM valuation_model_changes
                WHERE dataset_id=? GROUP BY materiality
                """,
                (dataset_id,),
            )
        }
    series = list_series(collection_db, dataset_id)
    return {
        "dataset_id": dataset_id,
        "series": series,
        "alerts": list_alerts(collection_db, dataset_id, limit=100),
        "metric_alerts": list_metric_alerts(collection_db, dataset_id, limit=100),
        "watch_rules": list_rules(collection_db, dataset_id),
        "jobs": list_jobs(collection_db, dataset_id, limit=50),
        "agent_analyses": private_fund_valuation_agent.list_analyses(
            collection_db, dataset_id, limit=50
        ),
        "derived_models": private_fund_valuation_agent.list_derived_models(
            collection_db, dataset_id, limit=50
        ),
        "unread_alert_count": unread,
        "unread_metric_alert_count": unread_metric,
        "change_counts": change_counts,
        "analyzer_version": VALUATION_ANALYZER_VERSION,
    }
