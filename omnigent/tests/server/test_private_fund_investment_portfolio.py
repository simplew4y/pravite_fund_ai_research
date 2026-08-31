from __future__ import annotations

import sqlite3
from datetime import date
from pathlib import Path
from typing import Any

from fastapi import FastAPI
from fastapi.testclient import TestClient

from omnigent.server import private_fund_investment_portfolio as portfolio
from omnigent.server import private_fund_investment_tracking as tracking
from omnigent.server.routes import private_fund_investment_tracking as routes


class _DailyProvider:
    name = "portfolio-test"

    def __init__(self, closes: list[tuple[str, float]]) -> None:
        self.closes = closes

    def fetch_daily_prices(
        self, *, ticker: str, start_date: date, end_date: date
    ) -> dict[str, Any]:
        return {
            "provider": self.name,
            "source": "Portfolio test feed",
            "currency": "CNY",
            "bars": [
                {"trade_date": trade_date, "close": close}
                for trade_date, close in self.closes
                if start_date <= date.fromisoformat(trade_date) <= end_date
            ],
        }


def _register(workspace: Path, dataset_id: str, name: str) -> Path:
    database = workspace / dataset_id / "meta" / "collection.sqlite3"
    database.parent.mkdir(parents=True, exist_ok=True)
    database.touch()
    with sqlite3.connect(workspace / "datasets.sqlite3") as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS datasets (
                dataset_id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'completed',
                dataset_root TEXT,
                company_name TEXT,
                company_ticker TEXT
            )
            """
        )
        conn.execute(
            """
            INSERT INTO datasets
                (dataset_id, name, status, dataset_root, company_name, company_ticker)
            VALUES (?, ?, 'completed', ?, ?, ?)
            """,
            (dataset_id, name, str(database.parents[1]), name, f"{dataset_id}.SZ"),
        )
    return database


def _configure_tracking(
    database: Path,
    dataset_id: str,
    *,
    closes: list[tuple[str, float]],
    daily_threshold: float,
) -> None:
    tracking.put_target(
        database,
        dataset_id,
        {
            "company_name": f"{dataset_id}股份",
            "company_ticker": "300001.SZ",
            "market": "A股",
            "exchange": "SZ",
            "currency": "CNY",
            "tracking_status": "active",
        },
    )
    tracking.upsert_candidates(
        database,
        dataset_id,
        [
            {
                "category": "financial_metric",
                "field_key": "revenue",
                "field_name": "营业收入",
                "value_type": "money",
                "value_numeric": 100,
                "unit": "万元",
                "currency": "CNY",
                "status": "verified",
                "confidence": 1,
                "evidence": [],
            }
        ],
        actor="tester",
    )
    tracking.confirm_baseline(database, dataset_id, confirmed_by="tester")
    tracking.put_daily_settings(
        database,
        dataset_id,
        {
            "enabled": True,
            "buy_cost": 10,
            "position_quantity": 100,
            "invested_amount": 1_000,
            "target_price": 15,
            "daily_change_threshold_pct": daily_threshold,
            "cost_drawdown_threshold_pct": 50,
            "max_drawdown_threshold_pct": 50,
        },
    )
    tracking.sync_daily_snapshots(
        database,
        dataset_id,
        provider=_DailyProvider(closes),
        trade_date=closes[-1][0],
    )


def test_portfolio_projection_rolls_up_projects_and_series(tmp_path: Path) -> None:
    normal_db = _register(tmp_path, "normal", "正常项目")
    alert_db = _register(tmp_path, "alert", "预警项目")
    _register(tmp_path, "draft", "待配置项目")
    _configure_tracking(
        normal_db,
        "normal",
        closes=[("2026-07-01", 10), ("2026-07-02", 11)],
        daily_threshold=50,
    )
    _configure_tracking(
        alert_db,
        "alert",
        closes=[("2026-07-01", 10), ("2026-07-02", 8)],
        daily_threshold=5,
    )

    portfolio.refresh_project_projection(normal_db, "normal")
    portfolio.refresh_project_projection(alert_db, "alert")
    overview = portfolio.list_portfolio_overview(tmp_path)

    assert overview["summary"]["total_projects"] == 3
    assert overview["summary"]["tracked_projects"] == 2
    assert overview["summary"]["attention_projects"] == 1
    assert overview["summary"]["unconfigured_projects"] == 1
    assert overview["summary"]["unresolved_alerts"] >= 1
    assert overview["projects"][0]["dataset_id"] == "alert"
    assert overview["projects"][0]["attention_status"] in {"urgent", "attention"}
    assert overview["projects"][-1]["dataset_id"] == "draft"
    assert overview["currency_buckets"][0]["currency"] == "CNY"
    assert overview["currency_buckets"][0]["market_value"] == 1_900

    series = portfolio.list_portfolio_series(
        tmp_path,
        dataset_ids=["normal"],
        window=30,
    )
    assert [item["dataset_id"] for item in series["series"]] == ["normal"]
    assert [point["trade_date"] for point in series["series"][0]["points"]] == [
        "2026-07-01",
        "2026-07-02",
    ]


def test_portfolio_endpoint_is_tenant_level_and_tolerates_a_broken_project(
    tmp_path: Path,
    monkeypatch: Any,
) -> None:
    healthy_db = _register(tmp_path, "healthy", "健康项目")
    broken_db = _register(tmp_path, "broken", "异常项目")
    _configure_tracking(
        healthy_db,
        "healthy",
        closes=[("2026-07-01", 10), ("2026-07-02", 10.5)],
        daily_threshold=50,
    )
    broken_db.write_bytes(b"not a sqlite database")
    portfolio.refresh_project_projection(healthy_db, "healthy")
    portfolio.refresh_project_projection(broken_db, "broken")

    monkeypatch.setattr(routes, "_dataset_workspace_root", lambda: tmp_path)
    app = FastAPI()
    app.include_router(routes.create_private_fund_investment_tracking_router(), prefix="/v1")
    client = TestClient(app)

    response = client.get("/v1/private-fund/investment-portfolio/overview")
    assert response.status_code == 200
    body = response.json()
    assert body["summary"]["total_projects"] == 2
    assert body["summary"]["data_issue_projects"] == 1
    broken = next(item for item in body["projects"] if item["dataset_id"] == "broken")
    assert broken["attention_status"] == "attention"
    assert broken["error_message"]

    series = client.get(
        "/v1/private-fund/investment-portfolio/series",
        params={"dataset_ids": "healthy", "window": 30},
    )
    assert series.status_code == 200
    assert [item["dataset_id"] for item in series.json()["series"]] == ["healthy"]
