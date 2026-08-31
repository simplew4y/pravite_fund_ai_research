"""Cross-project projection and read model for post-investment tracking.

Each private-fund project owns its detailed investment-tracking tables in a
separate ``collection.sqlite3`` database.  This module projects the small set
of fields needed by the portfolio dashboard into the tenant's central
``datasets.sqlite3`` registry so the browser can load one bounded response
instead of issuing one request per project.
"""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Iterable
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

_SEVERITY_RANK = {"": 0, "low": 1, "medium": 2, "high": 3, "critical": 4}
_ATTENTION_RANK = {
    "urgent": 0,
    "attention": 1,
    "normal": 2,
    "unconfigured": 3,
    "stopped": 4,
}
_SYNC_ISSUE_STATUSES = {"provider_error", "no_data", "delayed_or_no_data"}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _connect(path: Path, *, readonly: bool = False) -> sqlite3.Connection:
    if readonly:
        conn = sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True, timeout=5)
    else:
        path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(str(path), timeout=30)
        conn.execute("PRAGMA journal_mode=WAL")
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA busy_timeout=30000")
    return conn


def ensure_portfolio_schema(conn: sqlite3.Connection) -> None:
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS investment_portfolio_project_states (
            dataset_id TEXT PRIMARY KEY,
            attention_status TEXT NOT NULL,
            highest_severity TEXT NOT NULL DEFAULT '',
            unresolved_alert_count INTEGER NOT NULL DEFAULT 0,
            source_updated_at TEXT NOT NULL DEFAULT '',
            projected_at TEXT NOT NULL,
            error_message TEXT NOT NULL DEFAULT '',
            payload_json TEXT NOT NULL DEFAULT '{}'
        );

        CREATE INDEX IF NOT EXISTS ix_investment_portfolio_attention
            ON investment_portfolio_project_states(
                attention_status, highest_severity, unresolved_alert_count
            );
        """
    )


def _tables(conn: sqlite3.Connection) -> set[str]:
    return {
        str(row[0])
        for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
    }


def _json_object(value: Any) -> dict[str, Any]:
    if isinstance(value, dict):
        return value
    if not value:
        return {}
    try:
        parsed = json.loads(str(value))
    except (TypeError, ValueError, json.JSONDecodeError):
        return {}
    return parsed if isinstance(parsed, dict) else {}


def _json_list(value: Any) -> list[Any]:
    if isinstance(value, list):
        return value
    if not value:
        return []
    try:
        parsed = json.loads(str(value))
    except (TypeError, ValueError, json.JSONDecodeError):
        return []
    return parsed if isinstance(parsed, list) else []


def _number(value: Any) -> float | None:
    if value is None:
        return None
    try:
        result = float(value)
    except (TypeError, ValueError):
        return None
    return result


def _max_timestamp(values: Iterable[Any]) -> str:
    normalized = [str(value) for value in values if value]
    return max(normalized, default="")


def _highest_severity(values: Iterable[str]) -> str:
    return max(values, key=lambda value: _SEVERITY_RANK.get(value, 0), default="")


def _base_payload(dataset_id: str) -> dict[str, Any]:
    return {
        "dataset_id": dataset_id,
        "tracking_configured": False,
        "tracking_status": "",
        "company_name": "",
        "company_ticker": "",
        "market": "",
        "exchange": "",
        "currency": "",
        "baseline_version_no": None,
        "daily_enabled": False,
        "last_sync_attempt_at": None,
        "last_sync_status": "",
        "latest_snapshot": None,
        "series": [],
        "pending_event_count": 0,
        "latest_event_at": None,
        "new_post_alert_count": 0,
        "daily_alert_count": 0,
        "unresolved_alert_count": 0,
        "highest_severity": "",
        "attention_status": "unconfigured",
        "attention_reasons": ["tracking_not_configured"],
        "top_alerts": [],
        "source_updated_at": "",
        "projected_at": _now(),
        "error_message": "",
    }


def _read_project_state(collection_db: Path, dataset_id: str) -> dict[str, Any]:
    payload = _base_payload(dataset_id)
    if not collection_db.is_file():
        return payload

    with _connect(collection_db, readonly=True) as conn:
        tables = _tables(conn)
        if "investment_tracking_targets" not in tables:
            return payload

        target = conn.execute(
            "SELECT * FROM investment_tracking_targets WHERE dataset_id=?", (dataset_id,)
        ).fetchone()
        if target is None:
            return payload

        target_data = dict(target)
        payload.update(
            {
                "tracking_configured": bool(target_data.get("current_baseline_version_id")),
                "tracking_status": str(target_data.get("tracking_status") or ""),
                "company_name": str(target_data.get("company_name") or ""),
                "company_ticker": str(target_data.get("company_ticker") or ""),
                "market": str(target_data.get("market") or ""),
                "exchange": str(target_data.get("exchange") or ""),
                "currency": str(target_data.get("currency") or ""),
            }
        )
        source_timestamps: list[Any] = [target_data.get("updated_at")]

        baseline_version_id = target_data.get("current_baseline_version_id")
        if baseline_version_id and "investment_baseline_versions" in tables:
            baseline = conn.execute(
                """
                SELECT version_no, confirmed_at, created_at
                FROM investment_baseline_versions
                WHERE dataset_id=? AND baseline_version_id=?
                """,
                (dataset_id, baseline_version_id),
            ).fetchone()
            if baseline is not None:
                payload["baseline_version_no"] = int(baseline["version_no"])
                source_timestamps.extend([baseline["confirmed_at"], baseline["created_at"]])

        settings: sqlite3.Row | None = None
        if "investment_daily_settings" in tables:
            settings = conn.execute(
                "SELECT * FROM investment_daily_settings WHERE dataset_id=?", (dataset_id,)
            ).fetchone()
        settings_data = dict(settings) if settings is not None else {}
        payload.update(
            {
                "daily_enabled": bool(settings_data.get("enabled")),
                "last_sync_attempt_at": settings_data.get("last_sync_attempt_at"),
                "last_sync_status": str(settings_data.get("last_sync_status") or ""),
            }
        )
        source_timestamps.append(settings_data.get("updated_at"))

        latest: sqlite3.Row | None = None
        series_rows: list[sqlite3.Row] = []
        if "investment_daily_snapshots" in tables:
            latest = conn.execute(
                """
                SELECT * FROM investment_daily_snapshots
                WHERE dataset_id=?
                ORDER BY trade_date DESC, snapshot_id DESC LIMIT 1
                """,
                (dataset_id,),
            ).fetchone()
            series_rows = conn.execute(
                """
                SELECT trade_date, close, position_return_pct, status
                FROM investment_daily_snapshots
                WHERE dataset_id=?
                ORDER BY trade_date DESC, snapshot_id DESC LIMIT 90
                """,
                (dataset_id,),
            ).fetchall()

        daily_alerts: list[dict[str, Any]] = []
        if latest is not None:
            latest_data = dict(latest)
            raw_daily_alerts = _json_list(latest_data.get("alerts_json"))
            daily_alerts = [item for item in raw_daily_alerts if isinstance(item, dict)]
            position_quantity = _number(latest_data.get("position_quantity"))
            close = _number(latest_data.get("close"))
            market_value = (
                close * position_quantity
                if close is not None and position_quantity is not None
                else None
            )
            payload["latest_snapshot"] = {
                "trade_date": latest_data.get("trade_date"),
                "close": close,
                "change_pct": _number(latest_data.get("change_pct")),
                "buy_cost": _number(latest_data.get("buy_cost")),
                "position_quantity": position_quantity,
                "invested_amount": _number(latest_data.get("invested_amount")),
                "market_value": market_value,
                "unrealized_pnl": _number(latest_data.get("unrealized_pnl")),
                "position_return_pct": _number(latest_data.get("position_return_pct")),
                "target_gap_pct": _number(latest_data.get("target_gap_pct")),
                "max_drawdown_pct": _number(latest_data.get("max_drawdown_pct")),
                "status": str(latest_data.get("status") or "incomplete"),
                "currency": str(latest_data.get("currency") or payload["currency"]),
                "source": str(latest_data.get("source") or ""),
                "synced_at": latest_data.get("synced_at"),
            }
            if payload["latest_snapshot"]["currency"]:
                payload["currency"] = payload["latest_snapshot"]["currency"]
            source_timestamps.extend([latest_data.get("updated_at"), latest_data.get("synced_at")])
        payload["series"] = [
            {
                "trade_date": row["trade_date"],
                "close": _number(row["close"]),
                "position_return_pct": _number(row["position_return_pct"]),
                "status": str(row["status"] or ""),
            }
            for row in reversed(series_rows)
        ]

        pending_event_count = 0
        latest_event_at: str | None = None
        if "investment_post_events" in tables:
            event_summary = conn.execute(
                """
                SELECT
                    SUM(CASE WHEN status='pending_review' THEN 1 ELSE 0 END) AS pending_count,
                    MAX(created_at) AS latest_created_at,
                    MAX(updated_at) AS latest_updated_at
                FROM investment_post_events WHERE dataset_id=?
                """,
                (dataset_id,),
            ).fetchone()
            if event_summary is not None:
                pending_event_count = int(event_summary["pending_count"] or 0)
                latest_event_at = event_summary["latest_created_at"]
                source_timestamps.extend(
                    [event_summary["latest_created_at"], event_summary["latest_updated_at"]]
                )
        payload["pending_event_count"] = pending_event_count
        payload["latest_event_at"] = latest_event_at

        post_alert_rows: list[sqlite3.Row] = []
        if "investment_post_alerts" in tables:
            post_alert_rows = conn.execute(
                """
                SELECT alert_id, priority, title, summary, created_at, updated_at
                FROM investment_post_alerts
                WHERE dataset_id=? AND status='new'
                ORDER BY
                    CASE priority
                        WHEN 'critical' THEN 4 WHEN 'high' THEN 3
                        WHEN 'medium' THEN 2 WHEN 'low' THEN 1 ELSE 0
                    END DESC,
                    created_at DESC
                """,
                (dataset_id,),
            ).fetchall()
        source_timestamps.extend(row["updated_at"] for row in post_alert_rows)

        severity_values = [str(row["priority"] or "") for row in post_alert_rows]
        severity_values.extend(str(item.get("severity") or "") for item in daily_alerts)
        highest_severity = _highest_severity(severity_values)
        unresolved_alert_count = len(post_alert_rows) + len(daily_alerts)
        payload.update(
            {
                "new_post_alert_count": len(post_alert_rows),
                "daily_alert_count": len(daily_alerts),
                "unresolved_alert_count": unresolved_alert_count,
                "highest_severity": highest_severity,
            }
        )

        top_alerts = [
            {
                "alert_id": str(row["alert_id"]),
                "source_type": "post_event",
                "severity": str(row["priority"] or ""),
                "title": str(row["title"] or ""),
                "summary": str(row["summary"] or ""),
                "created_at": row["created_at"],
            }
            for row in post_alert_rows[:5]
        ]
        top_alerts.extend(
            {
                "alert_id": f"daily:{dataset_id}:{item.get('alert_type') or index}",
                "source_type": "daily",
                "severity": str(item.get("severity") or ""),
                "title": str(item.get("title") or item.get("alert_type") or ""),
                "summary": str(item.get("message") or ""),
                "created_at": payload.get("latest_snapshot", {}).get("trade_date")
                if isinstance(payload.get("latest_snapshot"), dict)
                else None,
            }
            for index, item in enumerate(daily_alerts)
        )
        payload["top_alerts"] = sorted(
            top_alerts,
            key=lambda item: (
                _SEVERITY_RANK.get(str(item.get("severity") or ""), 0),
                str(item.get("created_at") or ""),
            ),
            reverse=True,
        )[:5]

        tracking_status = str(payload["tracking_status"])
        sync_status = str(payload["last_sync_status"])
        latest_snapshot = payload.get("latest_snapshot")
        attention_reasons: list[str] = []
        if tracking_status in {"ended", "archived"}:
            attention_status = "stopped"
        elif not payload["tracking_configured"]:
            attention_status = "unconfigured"
            attention_reasons.append("tracking_not_configured")
        else:
            if highest_severity in {"critical", "high"}:
                attention_reasons.append("high_severity_alert")
            elif unresolved_alert_count:
                attention_reasons.append("unresolved_alert")
            if pending_event_count:
                attention_reasons.append("pending_event_review")
            if sync_status in _SYNC_ISSUE_STATUSES:
                attention_reasons.append("sync_issue")
            if payload["daily_enabled"] and latest_snapshot is None:
                attention_reasons.append("daily_data_missing")

            if highest_severity in {"critical", "high"}:
                attention_status = "urgent"
            elif attention_reasons:
                attention_status = "attention"
            else:
                attention_status = "normal"
        payload["attention_status"] = attention_status
        payload["attention_reasons"] = attention_reasons
        payload["source_updated_at"] = _max_timestamp(source_timestamps)
        payload["projected_at"] = _now()
        return payload


def registry_path_for_collection(collection_db: Path) -> Path:
    if collection_db.name != "collection.sqlite3" or collection_db.parent.name != "meta":
        raise ValueError("collection database must use <project>/meta/collection.sqlite3")
    try:
        workspace = collection_db.resolve().parents[2]
    except IndexError as exc:
        raise ValueError("collection database is not inside a project workspace") from exc
    return workspace / "datasets.sqlite3"


def refresh_project_projection(
    collection_db: Path,
    dataset_id: str,
    *,
    registry: Path | None = None,
) -> dict[str, Any]:
    registry_path = registry or registry_path_for_collection(collection_db)
    try:
        payload = _read_project_state(collection_db, dataset_id)
    except (OSError, sqlite3.Error, ValueError) as exc:
        payload = _base_payload(dataset_id)
        payload.update(
            {
                "attention_status": "attention",
                "attention_reasons": ["projection_error"],
                "error_message": str(exc),
                "projected_at": _now(),
            }
        )

    # A registered project always has a central registry.  Some low-level
    # service tests and recovery tools operate on a standalone collection DB;
    # do not create a partial registry that would make later project lookups
    # believe the registry exists but lacks its canonical ``datasets`` table.
    if not registry_path.is_file():
        return payload

    with _connect(registry_path) as conn:
        ensure_portfolio_schema(conn)
        conn.execute(
            """
            INSERT INTO investment_portfolio_project_states
                (dataset_id, attention_status, highest_severity,
                 unresolved_alert_count, source_updated_at, projected_at,
                 error_message, payload_json)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(dataset_id) DO UPDATE SET
                attention_status=excluded.attention_status,
                highest_severity=excluded.highest_severity,
                unresolved_alert_count=excluded.unresolved_alert_count,
                source_updated_at=excluded.source_updated_at,
                projected_at=excluded.projected_at,
                error_message=excluded.error_message,
                payload_json=excluded.payload_json
            """,
            (
                dataset_id,
                payload["attention_status"],
                payload["highest_severity"],
                payload["unresolved_alert_count"],
                payload["source_updated_at"],
                payload["projected_at"],
                payload["error_message"],
                json.dumps(payload, ensure_ascii=False, sort_keys=True),
            ),
        )
        conn.commit()
    return payload


def _project_registry_rows(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    columns = {str(row[1]) for row in conn.execute("PRAGMA table_info(datasets)").fetchall()}
    if "dataset_id" not in columns:
        return []

    def select(column: str, fallback: str = "''") -> str:
        return column if column in columns else f"{fallback} AS {column}"

    rows = conn.execute(
        f"""
        SELECT dataset_id,
               {select("name")},
               {select("status")},
               {select("dataset_root", "NULL")},
               {select("company_name")},
               {select("company_ticker")}
        FROM datasets
        ORDER BY name, dataset_id
        """
    ).fetchall()
    return [dict(row) for row in rows]


def _collection_path(workspace: Path, project: dict[str, Any]) -> Path:
    root = project.get("dataset_root")
    project_root = Path(str(root)).expanduser() if root else workspace / str(project["dataset_id"])
    return project_root / "meta" / "collection.sqlite3"


def _load_states(conn: sqlite3.Connection) -> dict[str, dict[str, Any]]:
    rows = conn.execute(
        "SELECT dataset_id, payload_json FROM investment_portfolio_project_states"
    ).fetchall()
    return {str(row["dataset_id"]): _json_object(row["payload_json"]) for row in rows}


def list_portfolio_overview(workspace: Path) -> dict[str, Any]:
    registry = workspace / "datasets.sqlite3"
    if not registry.is_file():
        return {
            "summary": {
                "total_projects": 0,
                "tracked_projects": 0,
                "attention_projects": 0,
                "unresolved_alerts": 0,
                "data_issue_projects": 0,
                "unconfigured_projects": 0,
            },
            "currency_buckets": [],
            "projects": [],
            "top_alerts": [],
            "generated_at": _now(),
        }

    with _connect(registry) as conn:
        ensure_portfolio_schema(conn)
        projects = _project_registry_rows(conn)
        states = _load_states(conn)

    # Existing projects are backfilled lazily once.  Normal updates are pushed
    # by the investment-tracking mutation routes and background worker.
    missing = [project for project in projects if project["dataset_id"] not in states]
    for project in missing:
        state = refresh_project_projection(
            _collection_path(workspace, project),
            str(project["dataset_id"]),
            registry=registry,
        )
        states[str(project["dataset_id"])] = state

    items: list[dict[str, Any]] = []
    top_alerts: list[dict[str, Any]] = []
    currency_buckets: dict[str, dict[str, Any]] = {}
    for project in projects:
        dataset_id = str(project["dataset_id"])
        state = states.get(dataset_id) or _base_payload(dataset_id)
        item = {key: value for key, value in state.items() if key != "series"}
        item.update(
            {
                "project_name": str(project.get("name") or dataset_id),
                "project_status": str(project.get("status") or ""),
                "company_name": str(
                    state.get("company_name") or project.get("company_name") or ""
                ),
                "company_ticker": str(
                    state.get("company_ticker") or project.get("company_ticker") or ""
                ),
            }
        )
        items.append(item)

        for alert in state.get("top_alerts") or []:
            if isinstance(alert, dict):
                top_alerts.append(
                    {
                        **alert,
                        "dataset_id": dataset_id,
                        "project_name": item["project_name"],
                    }
                )

        snapshot = state.get("latest_snapshot")
        if isinstance(snapshot, dict):
            currency = str(snapshot.get("currency") or state.get("currency") or "").upper()
            if currency:
                bucket = currency_buckets.setdefault(
                    currency,
                    {
                        "currency": currency,
                        "project_count": 0,
                        "market_value": 0.0,
                        "invested_amount": 0.0,
                        "unrealized_pnl": 0.0,
                    },
                )
                bucket["project_count"] += 1
                for key in ("market_value", "invested_amount", "unrealized_pnl"):
                    value = _number(snapshot.get(key))
                    if value is not None:
                        bucket[key] += value

    items.sort(
        key=lambda item: (
            _ATTENTION_RANK.get(str(item.get("attention_status") or ""), 99),
            -_SEVERITY_RANK.get(str(item.get("highest_severity") or ""), 0),
            -int(item.get("unresolved_alert_count") or 0),
            str(item.get("project_name") or ""),
        )
    )
    top_alerts.sort(
        key=lambda item: (
            _SEVERITY_RANK.get(str(item.get("severity") or ""), 0),
            str(item.get("created_at") or ""),
        ),
        reverse=True,
    )

    attention_count = sum(
        1 for item in items if item.get("attention_status") in {"urgent", "attention"}
    )
    summary = {
        "total_projects": len(items),
        "tracked_projects": sum(1 for item in items if item.get("tracking_configured")),
        "attention_projects": attention_count,
        "unresolved_alerts": sum(int(item.get("unresolved_alert_count") or 0) for item in items),
        "data_issue_projects": sum(
            1
            for item in items
            if item.get("error_message") or item.get("last_sync_status") in _SYNC_ISSUE_STATUSES
        ),
        "unconfigured_projects": sum(
            1 for item in items if item.get("attention_status") == "unconfigured"
        ),
    }
    return {
        "summary": summary,
        "currency_buckets": sorted(currency_buckets.values(), key=lambda item: item["currency"]),
        "projects": items,
        "top_alerts": top_alerts[:10],
        "generated_at": _now(),
    }


def list_portfolio_series(
    workspace: Path,
    *,
    dataset_ids: list[str] | None = None,
    window: int = 30,
) -> dict[str, Any]:
    if not 2 <= int(window) <= 90:
        raise ValueError("window must be between 2 and 90")
    registry = workspace / "datasets.sqlite3"
    if not registry.is_file():
        return {"series": [], "window": int(window), "generated_at": _now()}
    selected = set(dataset_ids or [])
    with _connect(registry) as conn:
        ensure_portfolio_schema(conn)
        projects = _project_registry_rows(conn)
        states = _load_states(conn)
    names = {
        str(project["dataset_id"]): str(project.get("name") or project["dataset_id"])
        for project in projects
    }
    series = []
    for dataset_id, state in states.items():
        if selected and dataset_id not in selected:
            continue
        points = state.get("series")
        if not isinstance(points, list) or not points:
            continue
        series.append(
            {
                "dataset_id": dataset_id,
                "project_name": names.get(dataset_id, dataset_id),
                "currency": state.get("currency") or "",
                "points": points[-int(window) :],
            }
        )
    return {"series": series, "window": int(window), "generated_at": _now()}
