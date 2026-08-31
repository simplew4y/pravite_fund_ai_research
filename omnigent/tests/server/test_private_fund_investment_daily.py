from __future__ import annotations

import sqlite3
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from omnigent.server import private_fund_investment_tracking as tracking
from omnigent.server import private_fund_tracking_worker as tracking_worker
from omnigent.server.routes import private_fund_investment_tracking as routes


class _DailyProvider:
    name = "daily-test"

    def __init__(self, bars: list[dict[str, Any]], *, fail: bool = False) -> None:
        self.bars = bars
        self.fail = fail
        self.calls: list[dict[str, Any]] = []

    def fetch_daily_prices(
        self, *, ticker: str, start_date: date, end_date: date
    ) -> dict[str, Any]:
        self.calls.append(
            {"ticker": ticker, "start_date": start_date, "end_date": end_date}
        )
        if self.fail:
            raise RuntimeError("market feed unavailable")
        return {
            "provider": self.name,
            "source": "Verified daily test feed",
            "currency": "CNY",
            "provider_attempts": [
                {
                    "provider": self.name,
                    "status": "completed",
                    "error_message": "",
                }
            ],
            "bars": [
                item
                for item in self.bars
                if start_date <= date.fromisoformat(str(item["trade_date"])) <= end_date
            ],
        }


def _target(database: Path, dataset_id: str = "demo") -> dict[str, Any]:
    return tracking.put_target(
        database,
        dataset_id,
        {
            "company_name": "示例股份",
            "company_ticker": "300001.SZ",
            "market": "A股",
            "exchange": "SZ",
            "currency": "CNY",
            "tracking_status": "active",
        },
    )


def _bars() -> list[dict[str, Any]]:
    return [
        {
            "trade_date": "2026-07-01",
            "open": 9.8,
            "high": 10.2,
            "low": 9.7,
            "close": 10.0,
            "volume": 1_000,
            "amount": 10_000,
            "market_cap": 1_000_000,
        },
        {
            "trade_date": "2026-07-02",
            "open": 10.2,
            "high": 12.4,
            "low": 10.1,
            "close": 12.0,
            "volume": 1_200,
            "amount": 14_400,
            "market_cap": 1_200_000,
        },
        {
            "trade_date": "2026-07-03",
            "open": 11.8,
            "high": 11.9,
            "low": 8.8,
            "close": 9.0,
            "volume": 1_500,
            "amount": 13_500,
            "market_cap": 900_000,
        },
    ]


def test_target_normalizes_yahoo_shanghai_suffix(tmp_path: Path) -> None:
    database = tmp_path / "collection.sqlite3"

    target = tracking.put_target(
        database,
        "cambricon",
        {
            "company_name": "寒武纪",
            "company_ticker": "688256.SS",
            "market": "A股",
            "exchange": "SH",
            "currency": "CNY",
            "tracking_status": "active",
        },
    )

    assert target["company_ticker"] == "688256.SH"


def test_daily_settings_updates_preserve_history_and_apply_to_new_snapshots(
    tmp_path: Path,
) -> None:
    database = tmp_path / "collection.sqlite3"
    _target(database)

    defaults = tracking.get_daily_settings(database, "demo")
    assert defaults == {
        "dataset_id": "demo",
        "enabled": False,
        "buy_cost": None,
        "position_quantity": None,
        "invested_amount": None,
        "target_price": None,
        "daily_change_threshold_pct": 5.0,
        "cost_drawdown_threshold_pct": 10.0,
        "max_drawdown_threshold_pct": 15.0,
        "last_sync_attempt_at": None,
        "last_sync_status": "",
        "created_at": None,
        "updated_at": None,
        "applies_to_future_snapshots": True,
    }
    with pytest.raises(ValueError, match="greater than zero"):
        tracking.put_daily_settings(
            database, "demo", {"daily_change_threshold_pct": 0}
        )

    settings = tracking.put_daily_settings(
        database,
        "demo",
        {
            "enabled": True,
            "buy_cost": 10,
            "position_quantity": 100,
            "invested_amount": 1_000,
            "target_price": 13,
            "daily_change_threshold_pct": 5,
            "cost_drawdown_threshold_pct": 10,
            "max_drawdown_threshold_pct": 10,
        },
    )
    assert settings["enabled"] is True
    provider = _DailyProvider(_bars())
    result = tracking.sync_daily_snapshots(
        database,
        "demo",
        provider=provider,
        trade_date="2026-07-03",
    )

    assert result["summary"]["status"] == "completed"
    assert result["summary"]["inserted"] == 3
    assert result["summary"]["updated"] == 0
    snapshots = tracking.list_daily_snapshots(database, "demo")
    assert [item["trade_date"] for item in snapshots] == [
        "2026-07-01",
        "2026-07-02",
        "2026-07-03",
    ]
    latest = snapshots[-1]
    assert latest["source"] == "Verified daily test feed"
    assert latest["currency"] == "CNY"
    assert latest["close"] == pytest.approx(9)
    assert latest["prev_close"] == pytest.approx(12)
    assert latest["change_pct"] == pytest.approx(-25)
    assert latest["position_return_pct"] == pytest.approx(-10)
    assert latest["cost_drawdown_pct"] == pytest.approx(-10)
    assert latest["unrealized_pnl"] == pytest.approx(-100)
    assert latest["market_value"] == pytest.approx(900)
    assert latest["target_gap_pct"] == pytest.approx(44.4444444)
    assert latest["max_drawdown_pct"] == pytest.approx(-25)
    assert latest["status"] == "alert"
    assert {item["alert_type"] for item in latest["alerts"]} == {
        "daily_change",
        "cost_drawdown",
        "max_drawdown",
    }
    assert all("title" in item for item in latest["alerts"])
    assert latest["provider_attempts"][0]["provider"] == "daily-test"

    updated = tracking.put_daily_settings(
        database,
        "demo",
        {
            "buy_cost": 8,
            "target_price": 9,
            "daily_change_threshold_pct": None,
            "cost_drawdown_threshold_pct": None,
            "max_drawdown_threshold_pct": None,
        },
    )
    assert updated["daily_change_threshold_pct"] is None
    assert updated["applies_to_future_snapshots"] is True
    preserved = tracking.get_latest_daily_snapshot(database, "demo")
    assert preserved is not None
    assert preserved["buy_cost"] == pytest.approx(10)
    assert preserved["position_return_pct"] == pytest.approx(-10)
    assert preserved["unrealized_pnl"] == pytest.approx(-100)
    assert preserved["target_gap_pct"] == pytest.approx(44.4444444)
    assert preserved["status"] == "alert"
    assert {item["alert_type"] for item in preserved["alerts"]} == {
        "daily_change",
        "cost_drawdown",
        "max_drawdown",
    }

    provider.bars.append(
        {
            "trade_date": "2026-07-06",
            "open": 9.0,
            "high": 9.2,
            "low": 8.9,
            "close": 9.0,
            "volume": 1_100,
            "amount": 9_900,
            "market_cap": 900_000,
        }
    )
    next_sync = tracking.sync_daily_snapshots(
        database,
        "demo",
        provider=provider,
        trade_date="2026-07-06",
    )
    assert next_sync["summary"]["inserted"] == 1
    current = next_sync["snapshot"]
    assert current["buy_cost"] == pytest.approx(8)
    assert current["position_return_pct"] == pytest.approx(12.5)
    assert current["unrealized_pnl"] == pytest.approx(100)
    assert current["target_gap_pct"] == pytest.approx(0)
    assert current["status"] == "target_reached"
    assert current["alerts"] == []
    historical = tracking.list_daily_snapshots(
        database, "demo", date_to="2026-07-03"
    )[-1]
    assert historical["updated_at"] == latest["updated_at"]
    assert historical["buy_cost"] == pytest.approx(10)
    assert historical["status"] == "alert"
    assert {item["alert_type"] for item in historical["alerts"]} == {
        "daily_change",
        "cost_drawdown",
        "max_drawdown",
    }


def test_daily_sync_is_idempotent_force_updates_and_filters_ranges(tmp_path: Path) -> None:
    database = tmp_path / "collection.sqlite3"
    _target(database)
    tracking.put_daily_settings(database, "demo", {"buy_cost": 10})
    provider = _DailyProvider(_bars())

    first = tracking.sync_daily_snapshots(
        database, "demo", provider=provider, trade_date="2026-07-03"
    )
    repeated = tracking.sync_daily_snapshots(
        database, "demo", provider=provider, trade_date="2026-07-03"
    )

    assert first["summary"]["count"] == 3
    assert repeated["summary"]["status"] == "already_synced"
    assert len(provider.calls) == 1
    assert len(tracking.list_daily_snapshots(database, "demo")) == 3

    provider.bars[-1]["close"] = 8.0
    forced = tracking.sync_daily_snapshots(
        database,
        "demo",
        provider=provider,
        trade_date="2026-07-03",
        force=True,
    )
    assert forced["summary"]["inserted"] == 0
    assert forced["summary"]["updated"] == 3
    assert forced["snapshot"]["close"] == pytest.approx(8)
    filtered = tracking.list_daily_snapshots(
        database,
        "demo",
        date_from="2026-07-02",
        date_to="2026-07-03",
        limit=1,
    )
    assert [item["trade_date"] for item in filtered] == ["2026-07-03"]


def test_daily_sync_persists_backfill_before_delayed_target_and_provider_error_is_safe(
    tmp_path: Path,
) -> None:
    database = tmp_path / "collection.sqlite3"
    _target(database)
    tracking.put_daily_settings(database, "demo", {"enabled": True})

    missing = tracking.sync_daily_snapshots(
        database,
        "demo",
        provider=_DailyProvider(_bars()[:-1]),
        trade_date="2026-07-03",
    )
    assert missing["snapshot"]["trade_date"] == "2026-07-02"
    assert missing["summary"]["status"] == "delayed_or_no_data"
    assert missing["summary"]["inserted"] == 2
    assert len(tracking.list_daily_snapshots(database, "demo")) == 2

    failed = tracking.sync_daily_snapshots(
        database,
        "demo",
        provider=_DailyProvider([], fail=True),
        trade_date="2026-07-03",
    )
    assert failed["snapshot"]["trade_date"] == "2026-07-02"
    assert failed["summary"]["status"] == "provider_error"
    assert failed["summary"]["message"] == "行情源请求失败（RuntimeError）"
    assert "market feed unavailable" not in failed["summary"]["message"]
    with sqlite3.connect(database) as conn:
        assert conn.execute(
            "SELECT COUNT(*) FROM investment_daily_snapshots"
        ).fetchone()[0] == 2
        assert conn.execute(
            "SELECT last_sync_status FROM investment_daily_settings WHERE dataset_id='demo'"
        ).fetchone()[0] == "provider_error"

    empty_database = tmp_path / "empty.sqlite3"
    _target(empty_database)
    no_bars = tracking.sync_daily_snapshots(
        empty_database,
        "demo",
        provider=_DailyProvider([]),
        trade_date="2026-07-03",
    )
    assert no_bars["snapshot"] is None
    assert no_bars["summary"]["status"] == "no_data"
    assert tracking.list_daily_snapshots(empty_database, "demo") == []
    recorded = tracking.get_daily_settings(empty_database, "demo")
    assert recorded["enabled"] is False
    assert recorded["last_sync_status"] == "no_data"
    assert recorded["last_sync_attempt_at"] is not None


def test_daily_tracking_rejects_ticker_changes_and_detects_fetch_race(
    tmp_path: Path,
) -> None:
    database = tmp_path / "collection.sqlite3"
    _target(database)
    tracking.sync_daily_snapshots(
        database,
        "demo",
        provider=_DailyProvider(_bars()),
        trade_date="2026-07-03",
    )

    equivalent = tracking.put_target(
        database,
        "demo",
        {
            "company_name": "示例股份",
            "company_ticker": "300001.sz",
            "exchange": "SZ",
        },
    )
    assert equivalent["company_ticker"] == "300001.SZ"
    with pytest.raises(
        tracking.InvestmentTrackingConflictError,
        match="cannot change after daily snapshots",
    ):
        tracking.put_target(
            database,
            "demo",
            {
                "company_name": "另一标的",
                "company_ticker": "600000.SH",
                "exchange": "SH",
            },
        )
    assert tracking.get_target(database, "demo")["company_ticker"] == "300001.SZ"  # type: ignore[index]

    race_database = tmp_path / "race.sqlite3"
    _target(race_database)
    base_provider = _DailyProvider(_bars())

    class _TickerChangingProvider:
        name = "ticker-changing-test"

        def fetch_daily_prices(
            self, *, ticker: str, start_date: date, end_date: date
        ) -> dict[str, Any]:
            tracking.put_target(
                race_database,
                "demo",
                {
                    "company_name": "并发换码标的",
                    "company_ticker": "600000.SH",
                    "exchange": "SH",
                },
            )
            return base_provider.fetch_daily_prices(
                ticker=ticker, start_date=start_date, end_date=end_date
            )

    with pytest.raises(
        tracking.InvestmentTrackingConflictError,
        match="changed while daily prices were being fetched",
    ):
        tracking.sync_daily_snapshots(
            race_database,
            "demo",
            provider=_TickerChangingProvider(),
            trade_date="2026-07-03",
        )
    assert tracking.list_daily_snapshots(race_database, "demo") == []
    assert tracking.get_target(race_database, "demo")["company_ticker"] == "600000.SH"  # type: ignore[index]


def test_future_trade_date_and_stale_sync_status_are_rejected(tmp_path: Path) -> None:
    database = tmp_path / "collection.sqlite3"
    _target(database)
    tracking.put_daily_settings(database, "demo", {"enabled": True})
    provider = _DailyProvider(_bars())

    with pytest.raises(ValueError, match="must not be in the future"):
        tracking.sync_daily_snapshots(
            database,
            "demo",
            provider=provider,
            trade_date="2026-07-04",
            now=datetime(2026, 7, 3, 8, 0, tzinfo=timezone.utc),
        )
    assert provider.calls == []

    with sqlite3.connect(database) as conn:
        conn.execute(
            """
            UPDATE investment_daily_settings
            SET last_sync_attempt_at='2026-07-03T08:00:00+00:00',
                last_sync_status='completed'
            WHERE dataset_id='demo'
            """
        )
        conn.commit()
    tracking._mark_daily_sync_attempt(
        database,
        "demo",
        status="provider_error",
        attempted_at="2026-07-03T07:00:00+00:00",
    )
    preserved = tracking.get_daily_settings(database, "demo")
    assert preserved["last_sync_attempt_at"] == "2026-07-03T08:00:00+00:00"
    assert preserved["last_sync_status"] == "completed"
    tracking._mark_daily_sync_attempt(
        database,
        "demo",
        status="no_data",
        attempted_at="2026-07-03T08:30:00+00:00",
    )
    advanced = tracking.get_daily_settings(database, "demo")
    assert advanced["last_sync_attempt_at"] == "2026-07-03T08:30:00+00:00"
    assert advanced["last_sync_status"] == "no_data"

    race_database = tmp_path / "status-race.sqlite3"
    _target(race_database)
    tracking.put_daily_settings(race_database, "demo", {"enabled": True})
    base_provider = _DailyProvider(_bars())

    class _LaterStatusProvider:
        name = "later-status-test"

        def fetch_daily_prices(
            self, *, ticker: str, start_date: date, end_date: date
        ) -> dict[str, Any]:
            with sqlite3.connect(race_database) as conn:
                conn.execute(
                    """
                    UPDATE investment_daily_settings
                    SET last_sync_attempt_at='2026-07-03T08:00:00+00:00',
                        last_sync_status='newer_completed'
                    WHERE dataset_id='demo'
                    """
                )
                conn.commit()
            return base_provider.fetch_daily_prices(
                ticker=ticker, start_date=start_date, end_date=end_date
            )

    result = tracking.sync_daily_snapshots(
        race_database,
        "demo",
        provider=_LaterStatusProvider(),
        trade_date="2026-07-03",
        now=datetime(2026, 7, 3, 7, 20, tzinfo=timezone.utc),
    )
    assert result["summary"]["status"] == "completed"
    race_settings = tracking.get_daily_settings(race_database, "demo")
    assert race_settings["last_sync_attempt_at"] == "2026-07-03T08:00:00+00:00"
    assert race_settings["last_sync_status"] == "newer_completed"


def test_auto_daily_sync_uses_shanghai_eod_and_throttles_attempts(tmp_path: Path) -> None:
    database = tmp_path / "collection.sqlite3"
    _target(database)
    tracking.put_daily_settings(database, "demo", {"enabled": True})
    provider = _DailyProvider(_bars())
    after_close = datetime(2026, 7, 3, 7, 20, tzinfo=timezone.utc)

    completed = tracking.sync_enabled_daily_snapshots(
        database,
        "demo",
        provider=provider,
        now=after_close,
        minimum_interval_seconds=900,
    )
    throttled = tracking.sync_enabled_daily_snapshots(
        database,
        "demo",
        provider=provider,
        now=after_close + timedelta(minutes=5),
        minimum_interval_seconds=900,
    )
    idle_check = tracking.sync_enabled_daily_snapshots(
        database,
        "demo",
        provider=provider,
        now=after_close + timedelta(minutes=20),
        minimum_interval_seconds=900,
    )
    idle_throttled = tracking.sync_enabled_daily_snapshots(
        database,
        "demo",
        provider=provider,
        now=after_close + timedelta(minutes=40),
        minimum_interval_seconds=900,
    )

    assert completed is not None
    assert completed["summary"]["effective_trade_date"] == "2026-07-03"
    assert throttled is None
    assert idle_check is not None
    assert idle_check["summary"]["status"] == "already_synced"
    assert idle_throttled is None
    assert len(provider.calls) == 1


def test_market_clock_uses_hong_kong_close_and_failed_sync_gets_long_backoff(
    tmp_path: Path,
) -> None:
    before_hk_close = datetime(2026, 7, 3, 8, 0, tzinfo=timezone.utc)
    assert tracking._market_clock(
        None,
        now=before_hk_close,
        market="A股",
        exchange="SZ",
        ticker="300001.SZ",
    ) == (date(2026, 7, 3), "closed")
    assert tracking._market_clock(
        None,
        now=before_hk_close,
        market="港股",
        exchange="HK",
        ticker="00700.HK",
    ) == (date(2026, 7, 2), "market_not_closed")

    database = tmp_path / "collection.sqlite3"
    _target(database)
    tracking.put_daily_settings(database, "demo", {"enabled": True})
    provider = _DailyProvider(_bars()[:-1])
    first = tracking.sync_enabled_daily_snapshots(
        database,
        "demo",
        provider=provider,
        now=datetime(2026, 7, 3, 7, 20, tzinfo=timezone.utc),
        minimum_interval_seconds=900,
    )
    backed_off = tracking.sync_enabled_daily_snapshots(
        database,
        "demo",
        provider=provider,
        now=datetime(2026, 7, 3, 7, 40, tzinfo=timezone.utc),
        minimum_interval_seconds=900,
    )
    retried = tracking.sync_enabled_daily_snapshots(
        database,
        "demo",
        provider=provider,
        now=datetime(2026, 7, 3, 7, 51, tzinfo=timezone.utc),
        minimum_interval_seconds=900,
    )
    assert first is not None
    assert first["summary"]["status"] == "delayed_or_no_data"
    assert backed_off is None
    assert retried is not None
    assert retried["summary"]["status"] == "delayed_or_no_data"
    assert len(provider.calls) == 2

    error_database = tmp_path / "provider-error.sqlite3"
    _target(error_database)
    tracking.put_daily_settings(error_database, "demo", {"enabled": True})
    failed_provider = _DailyProvider([], fail=True)
    failed_at = datetime(2026, 7, 3, 7, 20, tzinfo=timezone.utc)
    failed = tracking.sync_enabled_daily_snapshots(
        error_database, "demo", provider=failed_provider, now=failed_at
    )
    error_backed_off = tracking.sync_enabled_daily_snapshots(
        error_database,
        "demo",
        provider=failed_provider,
        now=failed_at + timedelta(minutes=59),
    )
    error_retried = tracking.sync_enabled_daily_snapshots(
        error_database,
        "demo",
        provider=failed_provider,
        now=failed_at + timedelta(minutes=61),
    )
    assert failed is not None and failed["summary"]["status"] == "provider_error"
    assert error_backed_off is None
    assert error_retried is not None
    assert error_retried["summary"]["status"] == "provider_error"
    assert len(failed_provider.calls) == 2


def test_daily_http_contract(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    database = tmp_path / "demo" / "meta" / "collection.sqlite3"
    database.parent.mkdir(parents=True)
    database.touch()
    monkeypatch.setattr(routes, "_dataset_workspace_root", lambda: tmp_path)
    provider = _DailyProvider(_bars())
    app = FastAPI()
    app.include_router(
        routes.create_private_fund_investment_tracking_router(
            market_data_provider=provider
        ),
        prefix="/v1",
    )
    client = TestClient(app)
    base = "/v1/private-fund/projects/demo/investment-tracking"

    assert client.get(f"{base}/daily-settings").json()["settings"]["enabled"] is False
    assert client.get(f"{base}/daily-snapshots/latest").json() == {"snapshot": None}
    target = client.put(
        f"{base}/target",
        json={"security_name": "示例股份", "security_code": "300001.SZ"},
    )
    assert target.status_code == 200
    future = client.post(
        f"{base}/daily-snapshots/sync",
        json={"trade_date": "2999-01-01"},
    )
    assert future.status_code == 400
    assert "must not be in the future" in future.json()["detail"]
    settings = client.put(
        f"{base}/daily-settings",
        json={
            "enabled": True,
            "buy_cost": 10,
            "position_quantity": 100,
            "target_price": 13,
        },
    )
    assert settings.status_code == 200
    assert settings.json()["settings"]["buy_cost"] == 10
    synced = client.post(
        f"{base}/daily-snapshots/sync",
        json={"trade_date": "2026-07-03"},
    )
    assert synced.status_code == 200
    assert synced.json()["summary"]["inserted"] == 3
    latest = client.get(f"{base}/daily-snapshots/latest")
    assert latest.status_code == 200
    assert latest.json()["snapshot"]["trade_date"] == "2026-07-03"
    listed = client.get(
        f"{base}/daily-snapshots",
        params={"date_from": "2026-07-02", "limit": 20},
    )
    assert listed.status_code == 200
    assert listed.json()["summary"] == {
        "count": 2,
        "date_from": "2026-07-02",
        "date_to": "2026-07-03",
    }


def test_tracking_worker_runs_due_daily_sync_without_a_new_process(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    database = tmp_path / "collection.sqlite3"
    database.touch()
    monkeypatch.setattr(
        tracking_worker,
        "_collection_dbs",
        lambda _workspace: [("namespace", "demo", database)],
    )
    monkeypatch.setattr(
        tracking_worker.private_fund_tracking,
        "recover_stale_jobs",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(
            RuntimeError("document queue unavailable")
        ),
    )
    monkeypatch.setattr(
        tracking_worker.private_fund_tracking,
        "enqueue_current_documents",
        lambda *_args, **_kwargs: 0,
    )
    monkeypatch.setattr(
        tracking_worker.private_fund_tracking,
        "enqueue_current_memo_versions",
        lambda *_args, **_kwargs: 0,
    )
    monkeypatch.setattr(
        tracking_worker.private_fund_tracking,
        "enqueue_scheduled_scan",
        lambda *_args, **_kwargs: None,
    )
    monkeypatch.setattr(
        tracking_worker.private_fund_tracking,
        "process_next_job",
        lambda *_args, **_kwargs: None,
    )
    calls: list[dict[str, Any]] = []

    def fake_daily_sync(
        collection_db: Path,
        dataset_id: str,
        **kwargs: Any,
    ) -> dict[str, Any]:
        calls.append(
            {"collection_db": collection_db, "dataset_id": dataset_id, **kwargs}
        )
        return {"summary": {"status": "completed"}}

    monkeypatch.setattr(
        tracking_worker.private_fund_investment_tracking,
        "sync_enabled_daily_snapshots",
        fake_daily_sync,
    )
    monkeypatch.setenv("PRIVATE_FUND_INVESTMENT_DAILY_AUTO_SYNC", "1")
    monkeypatch.setenv("PRIVATE_FUND_INVESTMENT_DAILY_SYNC_INTERVAL_SECONDS", "1200")

    processed = tracking_worker.run_cycle(tmp_path, object(), max_jobs_per_db=1)

    assert processed == 1
    assert calls == [
        {
            "collection_db": database,
            "dataset_id": "demo",
            "minimum_interval_seconds": 1200,
            "no_data_backoff_seconds": 1800,
            "provider_error_backoff_seconds": 3600,
        }
    ]
    health = (tmp_path / ".research-tracking-worker.json").read_text(encoding="utf-8")
    assert '"component": "document_tracking"' in health
    assert '"error": "document queue unavailable"' in health
