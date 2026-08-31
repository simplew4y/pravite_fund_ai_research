from __future__ import annotations

import sqlite3
import sys
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from omnigent.server import private_fund_investment_tracking as tracking
from omnigent.server.private_fund_tenant import bind_tenant_namespace
from omnigent.server.routes import private_fund_investment_tracking as routes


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
            "metadata": {"sector": "新能源"},
        },
    )


def _candidate(
    *,
    field_key: str = "financial.adjusted_net_profit",
    field_name: str = "扣非净利润",
    value: float = 5.5,
    status: str = "pending_confirmation",
    document_id: str = "doc-annual-report",
) -> dict[str, Any]:
    return {
        "category": "financial_metric",
        "field_key": field_key,
        "field_name": field_name,
        "value_type": "money",
        "value_numeric": value,
        "value_text": f"{value:.2f}亿元",
        "unit": "亿元",
        "currency": "CNY",
        "report_period": "FY2025",
        "scope": "consolidated",
        "status": status,
        "confidence": 0.94,
        "evidence": [
            {
                "evidence_id": "chunk:chunk-42",
                "document_id": document_id,
                "document_name": "2025年年度报告.pdf",
                "page_number": 42,
                "sheet_name": "",
                "cell_range": "",
                "source_text": "2025年扣除非经常性损益后的净利润为5.50亿元。",
            }
        ],
        "metadata": {"extraction_method": "deterministic_test"},
    }


def _create_documents(database: Path, *document_ids: str, dataset_id: str = "demo") -> None:
    with sqlite3.connect(database) as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS documents (
                doc_id TEXT PRIMARY KEY,
                dataset_id TEXT NOT NULL,
                original_filename TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'indexed',
                is_current INTEGER NOT NULL DEFAULT 1,
                lifecycle_state TEXT NOT NULL DEFAULT 'active',
                deleted_at TEXT
            )
            """
        )
        conn.executemany(
            """
            INSERT INTO documents
                (doc_id, dataset_id, original_filename, status, is_current, lifecycle_state)
            VALUES (?, ?, ?, 'indexed', 1, 'active')
            """,
            ((document_id, dataset_id, f"{document_id}.pdf") for document_id in document_ids),
        )


def _register_project(
    workspace: Path,
    dataset_id: str,
    *,
    name: str,
    company_name: str = "",
    company_ticker: str = "",
) -> None:
    with sqlite3.connect(workspace / "datasets.sqlite3") as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS datasets (
                dataset_id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                company_name TEXT NOT NULL DEFAULT '',
                company_ticker TEXT NOT NULL DEFAULT ''
            )
            """
        )
        conn.execute(
            """
            INSERT INTO datasets (dataset_id, name, company_name, company_ticker)
            VALUES (?, ?, ?, ?)
            """,
            (dataset_id, name, company_name, company_ticker),
        )


def _confirmed_baseline(database: Path, *candidates: dict[str, Any]) -> dict[str, Any]:
    _target(database)
    tracking.upsert_candidates(
        database,
        "demo",
        [dict(candidate, status="verified") for candidate in candidates],
        actor="reviewer@example.com",
    )
    return tracking.confirm_baseline(
        database,
        "demo",
        confirmed_by="manager@example.com",
        confirmation_note="首次投前基准",
    )


def test_target_and_candidate_upsert_preserve_review_decision(tmp_path: Path) -> None:
    database = tmp_path / "collection.sqlite3"
    target = _target(database)
    assert target["company_ticker"] == "300001.SZ"

    first = tracking.upsert_candidates(database, "demo", [_candidate()])[0]
    repeated = tracking.upsert_candidates(database, "demo", [_candidate()])[0]
    assert repeated["candidate_id"] == first["candidate_id"]
    assert len(tracking.list_candidates(database, "demo")) == 1
    assert repeated["evidence"][0]["evidence_id"] == "chunk:chunk-42"
    assert repeated["evidence"][0]["document_id"] == "doc-annual-report"
    assert repeated["evidence"][0]["document_name"] == "2025年年度报告.pdf"
    assert repeated["evidence"][0]["page_number"] == 42
    assert repeated["evidence"][0]["source_text"] == (
        "2025年扣除非经常性损益后的净利润为5.50亿元。"
    )

    manually_edited = tracking.update_candidate(
        database,
        "demo",
        first["candidate_id"],
        {"value_numeric": 5.55, "review_note": "人工修正，待复核"},
        actor="analyst@example.com",
    )
    assert manually_edited["status"] == "pending_confirmation"
    assert manually_edited["manual_override"] is True
    assert manually_edited["manually_edited_at"]

    parser_retry = _candidate(value=5.6, status="pending_confirmation")
    protected_edit = tracking.upsert_candidates(database, "demo", [parser_retry])[0]
    assert protected_edit["value_numeric"] == 5.55
    assert protected_edit["value_text"] is None

    verified = tracking.update_candidate(
        database,
        "demo",
        first["candidate_id"],
        {"status": "verified", "review_note": "已核对年报原文"},
        actor="analyst@example.com",
    )
    assert verified["status"] == "verified"
    assert verified["decided_by"] == "analyst@example.com"

    preserved = tracking.upsert_candidates(
        database, "demo", [_candidate(value=5.7, status="pending_confirmation")]
    )[0]
    assert preserved["candidate_id"] == first["candidate_id"]
    assert preserved["status"] == "verified"
    assert preserved["value_numeric"] == 5.55
    assert preserved["review_note"] == "已核对年报原文"


def test_text_candidate_edit_keeps_text_when_client_clears_numeric_value(tmp_path: Path) -> None:
    database = tmp_path / "collection.sqlite3"
    _target(database)
    payload = _candidate(
        field_key="risk.raw_material_cost",
        field_name="原材料成本风险",
        document_id="doc-risk",
    )
    payload.update(
        {
            "category": "risk",
            "value_type": "text",
            "value_numeric": None,
            "value_text": "原材料价格上涨可能压低毛利率。",
            "unit": "",
            "currency": "",
        }
    )
    candidate = tracking.upsert_candidates(database, "demo", [payload])[0]

    updated = tracking.update_candidate(
        database,
        "demo",
        candidate["candidate_id"],
        {
            "value_numeric": None,
            "value_text": "若原材料价格持续上涨，盈利能力可能承压。",
        },
        actor="analyst@example.com",
    )

    assert updated["value_numeric"] is None
    assert updated["value_text"] == "若原材料价格持续上涨，盈利能力可能承压。"
    assert updated["manual_override"] is True


def test_parser_can_localize_an_unedited_reviewed_label_without_changing_its_value(
    tmp_path: Path,
) -> None:
    database = tmp_path / "collection.sqlite3"
    _target(database)
    english_payload = _candidate(field_name="Adjusted net profit")
    candidate = tracking.upsert_candidates(database, "demo", [english_payload])[0]
    verified = tracking.update_candidate(
        database,
        "demo",
        candidate["candidate_id"],
        {"status": "verified"},
        actor="analyst@example.com",
    )
    assert verified["manual_override"] is False

    localized_payload = _candidate(field_name="扣非净利润", value=9.9)
    localized = tracking.upsert_candidates(database, "demo", [localized_payload])[0]

    assert localized["field_name"] == "扣非净利润"
    assert localized["status"] == "verified"
    assert localized["value_numeric"] == 5.5


def test_same_value_model_projection_refreshes_provenance_without_changing_review(
    tmp_path: Path,
) -> None:
    database = tmp_path / "collection.sqlite3"
    _target(database)
    original = _candidate(
        field_key="valuation_assumption.target_price",
        field_name="目标价",
        value=107.32161372122876,
        document_id="doc-model",
    )
    original.update(
        {
            "candidate_id": "ifc_valuation_target",
            "category": "valuation_assumption",
            "unit": "CNY/share",
            "report_period": "估值日",
            "metadata": {
                "candidate_owner": "valuation_model",
                "extraction_method": "valuation_model_deterministic",
            },
        }
    )
    tracking.upsert_candidates(database, "demo", [dict(original, status="verified")])

    refreshed_payload = dict(original, field_name="DCF每股合理价值", report_period="2022-10-26")
    refreshed_payload["evidence"] = [
        {
            "evidence_id": "cell-target",
            "document_id": "doc-model",
            "document_name": "model.xlsx",
            "sheet_name": "DCF",
            "cell_range": "N27",
            "source_text": "基准目标价：107.32161372122876 CNY/share",
        }
    ]
    refreshed_payload["metadata"] = {
        **original["metadata"],
        "valuation_date": "2022-10-26",
        "valuation_model_stale": True,
    }
    refreshed = tracking.upsert_candidates(database, "demo", [refreshed_payload])[0]

    assert refreshed["status"] == "verified"
    assert refreshed["value_numeric"] == pytest.approx(107.32161372122876)
    assert refreshed["field_name"] == "DCF每股合理价值"
    assert refreshed["report_period"] == "2022-10-26"
    assert refreshed["metadata"]["valuation_model_stale"] is True
    assert refreshed["evidence"][0]["cell_range"] == "N27"

    changed_value = dict(refreshed_payload, value_numeric=108.0)
    changed_value["metadata"] = {**refreshed_payload["metadata"], "valuation_date": "2023-01-01"}
    protected = tracking.upsert_candidates(database, "demo", [changed_value])[0]
    assert protected["value_numeric"] == pytest.approx(107.32161372122876)
    assert protected["metadata"]["valuation_date"] == "2022-10-26"


def test_full_refresh_removes_only_stale_unreviewed_parser_candidates(tmp_path: Path) -> None:
    database = tmp_path / "collection.sqlite3"
    _target(database)
    current_payload = _candidate(document_id="doc-current")
    current_payload["metadata"] = {"extraction_method": "metric_fact"}
    stale_payload = _candidate(
        field_key="financial.gross_margin",
        field_name="毛利率",
        value=32,
        document_id="doc-stale",
    )
    stale_payload["metadata"] = {"extraction_method": "metric_fact"}
    current, _stale = tracking.upsert_candidates(
        database,
        "demo",
        [current_payload, stale_payload],
    )

    refreshed = tracking.upsert_candidates(
        database,
        "demo",
        [current_payload],
        replace_unreviewed=True,
    )

    assert [item["candidate_id"] for item in refreshed] == [current["candidate_id"]]
    assert [item["candidate_id"] for item in tracking.list_candidates(database, "demo")] == [
        current["candidate_id"]
    ]

    manually_edited = tracking.upsert_candidates(database, "demo", [stale_payload])[0]
    tracking.update_candidate(
        database,
        "demo",
        manually_edited["candidate_id"],
        {"value_numeric": 33, "review_note": "保留人工判断"},
        actor="analyst@example.com",
    )
    noted_payload = _candidate(
        field_key="financial.eps",
        field_name="每股收益",
        value=1.2,
        document_id="doc-noted",
    )
    noted = tracking.upsert_candidates(database, "demo", [noted_payload])[0]
    tracking.update_candidate(
        database,
        "demo",
        noted["candidate_id"],
        {"review_note": "先保留，稍后复核"},
        actor="analyst@example.com",
    )
    tracking.upsert_candidates(database, "demo", [], replace_unreviewed=True)

    preserved = tracking.list_candidates(database, "demo")
    assert {item["candidate_id"] for item in preserved} == {
        manually_edited["candidate_id"],
        noted["candidate_id"],
    }
    assert (
        next(
            item for item in preserved if item["candidate_id"] == manually_edited["candidate_id"]
        )["manual_override"]
        is True
    )
    assert (
        next(item for item in preserved if item["candidate_id"] == noted["candidate_id"])[
            "review_note"
        ]
        == "先保留，稍后复核"
    )


def test_decision_candidates_are_capped_ordered_and_prioritize_current_baseline(
    tmp_path: Path,
) -> None:
    database = tmp_path / "collection.sqlite3"
    _target(database)
    expected_categories = list(tracking.DECISION_CANDIDATE_CATEGORIES)
    payloads: list[dict[str, Any]] = []
    for index, category in enumerate(expected_categories):
        payload = _candidate(
            field_key=f"{category}.primary",
            field_name=f"{category} 主字段",
            value=float(index + 1),
            status="verified",
            document_id=f"doc-{category}",
        )
        payload["category"] = category
        payload["confidence"] = 0.8
        payloads.append(payload)
    payloads[1]["confidence"] = 0.1
    payloads[1]["report_period"] = "FY2020"
    inserted = tracking.upsert_candidates(database, "demo", payloads, actor="reviewer")
    baseline_financial = inserted[1]
    tracking.confirm_baseline(
        database,
        "demo",
        candidate_ids=[baseline_financial["candidate_id"]],
        confirmed_by="manager",
    )

    newer_financial = _candidate(
        field_key="financial_metric.newer",
        field_name="更新且高置信度的财务字段",
        value=99,
        status="verified",
        document_id="doc-newer-financial",
    )
    newer_financial.update(
        {"category": "financial_metric", "confidence": 0.99, "report_period": "FY2026"}
    )
    unsupported = _candidate(
        field_key="miscellaneous.extra",
        field_name="非决策视图字段",
        document_id="doc-miscellaneous",
    )
    unsupported["category"] = "miscellaneous"
    tracking.upsert_candidates(database, "demo", [newer_financial, unsupported])

    decision_candidates = tracking.list_decision_candidates(database, "demo")

    assert len(decision_candidates) == 5
    assert [item["category"] for item in decision_candidates] == expected_categories
    selected_financial = decision_candidates[1]
    assert selected_financial["candidate_id"] == baseline_financial["candidate_id"]
    assert selected_financial["included"] is True


def test_decision_candidates_omit_rejected_only_category_and_isolate_dataset(
    tmp_path: Path,
) -> None:
    database = tmp_path / "collection.sqlite3"
    _target(database, "demo")
    _target(database, "another")
    demo_logic = _candidate(
        field_key="investment_logic.core",
        field_name="核心投资逻辑",
        document_id="doc-demo-logic",
    )
    demo_logic["category"] = "investment_logic"
    rejected_risk = _candidate(
        field_key="risk.rejected",
        field_name="已排除风险",
        status="rejected",
        document_id="doc-demo-rejected-risk",
    )
    rejected_risk["category"] = "risk"
    tracking.upsert_candidates(database, "demo", [demo_logic, rejected_risk])
    another_risk = _candidate(
        field_key="risk.other_dataset",
        field_name="另一项目风险",
        document_id="doc-another-risk",
    )
    another_risk["category"] = "risk"
    tracking.upsert_candidates(database, "another", [another_risk])

    demo_candidates = tracking.list_decision_candidates(database, "demo")
    another_candidates = tracking.list_decision_candidates(database, "another")

    assert [item["category"] for item in demo_candidates] == ["investment_logic"]
    assert [item["dataset_id"] for item in demo_candidates] == ["demo"]
    assert [item["category"] for item in another_candidates] == ["risk"]
    assert [item["dataset_id"] for item in another_candidates] == ["another"]


def test_unreviewed_decision_candidates_prefer_canonical_financial_and_valuation_fields(
    tmp_path: Path,
) -> None:
    database = tmp_path / "collection.sqlite3"
    _target(database)
    adjusted_profit = _candidate(
        field_key="financial_metric.adjusted_net_profit",
        field_name="扣非净利润",
        document_id="doc-adjusted-profit",
    )
    adjusted_profit.update(
        {"category": "financial_metric", "confidence": 0.2, "report_period": "FY24"}
    )
    incidental_financial = _candidate(
        field_key="financial_metric.accounts_receivable",
        field_name="应收账款",
        document_id="doc-accounts-receivable",
    )
    incidental_financial.update(
        {"category": "financial_metric", "confidence": 0.99, "report_period": "预测2029"}
    )
    target_price = _candidate(
        field_key="valuation_assumption.target_price",
        field_name="目标价",
        document_id="doc-target-price",
    )
    target_price.update(
        {"category": "valuation_assumption", "confidence": 0.15, "report_period": "2024A"}
    )
    high_confidence_beta = _candidate(
        field_key="valuation_assumption.beta",
        field_name="贝塔系数",
        document_id="doc-beta",
    )
    high_confidence_beta.update(
        {"category": "valuation_assumption", "confidence": 0.98, "report_period": "2029E"}
    )
    tracking.upsert_candidates(
        database,
        "demo",
        [adjusted_profit, incidental_financial, target_price, high_confidence_beta],
    )

    decision_candidates = tracking.list_decision_candidates(database, "demo")

    assert [item["field_key"] for item in decision_candidates] == [
        "financial_metric.adjusted_net_profit",
        "valuation_assumption.target_price",
    ]
    assert len(tracking.list_candidates(database, "demo")) == 4


def test_target_price_remains_visible_when_secondary_valuation_assumption_is_verified(
    tmp_path: Path,
) -> None:
    database = tmp_path / "collection.sqlite3"
    _target(database)
    equity_risk_premium = _candidate(
        field_key="valuation_assumption.equity_risk_premium",
        field_name="股权风险溢价",
        value=0.065,
        status="verified",
        document_id="doc-risk-premium",
    )
    equity_risk_premium.update(
        {
            "category": "valuation_assumption",
            "value_text": "6.5%",
            "unit": "%",
            "confidence": 0.95,
            "report_period": "2018",
        }
    )
    target_price = _candidate(
        field_key="valuation_assumption.target_price",
        field_name="目标价",
        value=1840.7,
        document_id="doc-target-price",
    )
    target_price.update(
        {
            "category": "valuation_assumption",
            "value_text": "1,841",
            "unit": "CNY/share",
            "currency": "CNY",
            "confidence": 0.9,
            "report_period": "2027E",
        }
    )
    inserted = tracking.upsert_candidates(
        database,
        "demo",
        [equity_risk_premium, target_price],
        actor="agent",
    )
    tracking.confirm_baseline(
        database,
        "demo",
        candidate_ids=[inserted[0]["candidate_id"]],
        confirmed_by="reviewer",
    )

    decision_candidates = tracking.list_decision_candidates(database, "demo")

    assert len(decision_candidates) == 1
    assert decision_candidates[0]["field_key"] == "valuation_assumption.target_price"
    assert decision_candidates[0]["value_numeric"] == pytest.approx(1840.7)
    assert decision_candidates[0]["status"] == "pending_confirmation"


def test_decision_period_ranking_is_semantic_and_stable_for_mixed_periods(
    tmp_path: Path,
) -> None:
    database = tmp_path / "collection.sqlite3"
    _target(database)
    periods = ("FY24", "2025Q1", "2029E")
    candidates: list[dict[str, Any]] = []
    for index, period in enumerate(periods):
        candidate = _candidate(
            field_key="financial_metric.net_profit",
            field_name="净利润",
            value=float(index + 1),
            document_id=f"doc-net-profit-{index}",
        )
        candidate.update(
            {"category": "financial_metric", "confidence": 0.8, "report_period": period}
        )
        candidates.append(candidate)
    tracking.upsert_candidates(database, "demo", candidates)

    first = tracking.list_decision_candidates(database, "demo")
    second = tracking.list_decision_candidates(database, "demo")

    assert first == second
    assert first[0]["report_period"] == "2025Q1"
    assert len(tracking.list_candidates(database, "demo")) == 3


def test_decision_period_rank_orders_complete_quarter_and_half_year_tokens() -> None:
    quarter_ranks = [
        tracking._decision_report_period_rank(f"2021Q{quarter}") for quarter in range(1, 5)
    ]

    assert quarter_ranks == sorted(quarter_ranks)
    assert len(set(quarter_ranks)) == 4
    assert tracking._decision_report_period_rank("Q1-2021") == quarter_ranks[0]
    assert tracking._decision_report_period_rank("1Q2021") == quarter_ranks[0]
    assert tracking._decision_report_period_rank("2021H1") < tracking._decision_report_period_rank(
        "2021H2"
    )
    assert tracking._decision_report_period_rank(
        "2021上半年"
    ) < tracking._decision_report_period_rank("2021下半年")
    assert tracking._decision_report_period_rank("FY24E") < tracking._decision_report_period_rank(
        "2023A"
    )


def test_current_baseline_beats_history_and_uses_latest_period_within_same_field(
    tmp_path: Path,
) -> None:
    database = tmp_path / "collection.sqlite3"
    _target(database)
    historical_core = _candidate(
        field_key="financial_metric.adjusted_net_profit",
        field_name="扣非净利润",
        status="verified",
        document_id="doc-historical-core",
    )
    historical_core.update({"category": "financial_metric", "report_period": "2024A"})
    historical = tracking.upsert_candidates(database, "demo", [historical_core])[0]
    tracking.confirm_baseline(
        database,
        "demo",
        candidate_ids=[historical["candidate_id"]],
    )
    current_payloads: list[dict[str, Any]] = []
    for quarter in ("2025Q1", "2025Q2"):
        margin = _candidate(
            field_key="financial_metric.gross_margin",
            field_name="毛利率",
            status="verified",
            document_id=f"doc-margin-{quarter}",
        )
        margin.update(
            {
                "candidate_id": (
                    "candidate-a-quarter-one" if quarter == "2025Q1" else "candidate-z-quarter-two"
                ),
                "category": "financial_metric",
                "confidence": 0.8,
                "report_period": quarter,
            }
        )
        current_payloads.append(margin)
    current = tracking.upsert_candidates(database, "demo", current_payloads)
    second_baseline = tracking.confirm_baseline(
        database,
        "demo",
        candidate_ids=[item["candidate_id"] for item in current],
    )

    decision_candidate = tracking.list_decision_candidates(database, "demo")[0]

    assert second_baseline["version_no"] == 2
    assert decision_candidate["field_key"] == "financial_metric.gross_margin"
    assert decision_candidate["report_period"] == "2025Q2"
    assert decision_candidate["included_baseline_version_ids"] == [
        second_baseline["baseline_version_id"]
    ]


def test_confirmed_baselines_are_versioned_and_database_immutable(tmp_path: Path) -> None:
    database = tmp_path / "collection.sqlite3"
    _target(database)
    candidate = tracking.upsert_candidates(
        database, "demo", [_candidate(status="verified")], actor="reviewer"
    )[0]

    first = tracking.confirm_baseline(
        database,
        "demo",
        confirmed_by="manager@example.com",
        confirmation_note="首次投前基准",
    )
    assert first["version_no"] == 1
    assert first["status"] == "confirmed"
    assert first["fields"][0]["value_numeric"] == 5.5
    assert tracking.get_current_baseline(database, "demo") == first
    assert (
        tracking.confirm_baseline(database, "demo", confirmation_note="首次投前基准")[
            "baseline_version_id"
        ]
        == first["baseline_version_id"]
    )
    included = tracking.list_candidates(database, "demo")[0]
    assert included["included"] is True
    assert included["included_baseline_version_ids"] == [first["baseline_version_id"]]

    tracking.update_candidate(
        database,
        "demo",
        candidate["candidate_id"],
        {"value_numeric": 4.84},
        actor="analyst@example.com",
    )
    second = tracking.confirm_baseline(database, "demo", confirmed_by="manager@example.com")
    assert second["version_no"] == 2
    assert second["fields"][0]["value_numeric"] == 4.84
    assert second["fields"][0]["value_text"] is None
    assert tracking.list_baselines(database, "demo")[1]["fields"][0]["value_numeric"] == 5.5

    second_candidate = tracking.upsert_candidates(
        database,
        "demo",
        [
            _candidate(
                field_key="financial.gross_margin",
                field_name="毛利率",
                value=0.32,
                status="verified",
                document_id="doc-margin",
            )
        ],
    )[0]
    with sqlite3.connect(database) as conn:
        with pytest.raises(sqlite3.IntegrityError, match="immutable"):
            conn.execute(
                """
                UPDATE investment_baseline_versions SET confirmation_note='tampered'
                WHERE baseline_version_id=?
                """,
                (first["baseline_version_id"],),
            )
        conn.execute(
            """
            INSERT INTO investment_baseline_versions
                (baseline_version_id, dataset_id, version_no, status,
                 target_snapshot_json, field_count, content_hash, created_at)
            VALUES ('building-baseline', 'demo', 99, 'building', '{}', 1,
                    'building-hash', '2026-08-24')
            """
        )
        conn.execute(
            """
            INSERT INTO investment_baseline_fields
                (baseline_field_id, baseline_version_id, candidate_id, sort_order,
                 category, field_key, field_name, value_type, value_numeric,
                 value_text, unit, currency, report_period, scope, confidence,
                 evidence_json, metadata_json, created_at)
            VALUES ('building-field', 'building-baseline', ?, 0,
                    'financial_metric', 'financial.gross_margin', '毛利率', 'number',
                    0.32, NULL, '', '', 'FY2025', 'consolidated', 0.9,
                    '[]', '{}', '2026-08-24')
            """,
            (second_candidate["candidate_id"],),
        )
        with pytest.raises(sqlite3.IntegrityError, match="immutable"):
            conn.execute(
                """
                UPDATE investment_baseline_fields SET baseline_version_id=?
                WHERE baseline_field_id='building-field'
                """,
                (first["baseline_version_id"],),
            )
        with pytest.raises(sqlite3.IntegrityError, match="immutable"):
            conn.execute(
                """
                UPDATE investment_baseline_fields SET value_numeric=999
                WHERE baseline_version_id=?
                """,
                (first["baseline_version_id"],),
            )


def test_baseline_confirmation_rejects_unverified_or_ambiguous_candidates(
    tmp_path: Path,
) -> None:
    database = tmp_path / "collection.sqlite3"
    _target(database)
    pending = tracking.upsert_candidates(database, "demo", [_candidate()])[0]
    with pytest.raises(tracking.InvestmentTrackingConflictError, match="verified"):
        tracking.confirm_baseline(database, "demo", candidate_ids=[pending["candidate_id"]])
    assert tracking.list_baselines(database, "demo") == []

    first = tracking.update_candidate(
        database, "demo", pending["candidate_id"], {"status": "verified"}
    )
    second_payload = _candidate(document_id="doc-research-report", status="verified")
    second = tracking.upsert_candidates(database, "demo", [second_payload])[0]
    with pytest.raises(tracking.InvestmentTrackingConflictError, match="multiple verified"):
        tracking.confirm_baseline(
            database,
            "demo",
            candidate_ids=[first["candidate_id"], second["candidate_id"]],
        )
    assert tracking.list_baselines(database, "demo") == []


def test_manual_baseline_revision_creates_version_and_copies_rules(
    tmp_path: Path,
) -> None:
    database = tmp_path / "collection.sqlite3"
    margin = _candidate(
        field_key="financial.gross_margin",
        field_name="毛利率",
        value=0.32,
        document_id="doc-margin-baseline",
    )
    margin.update({"value_type": "percent", "unit": "%", "currency": ""})
    first = _confirmed_baseline(database, _candidate(), margin)
    first_order = [field["field_key"] for field in first["fields"]]
    profit_field = next(
        field for field in first["fields"] if field["field_key"] == "financial.adjusted_net_profit"
    )
    tracking.put_alert_rule(
        database,
        "demo",
        profit_field["baseline_field_id"],
        {
            "comparison_mode": "relative_drop",
            "threshold_numeric": 0.10,
            "severity": "high",
            "active": True,
        },
        actor="risk@example.com",
    )

    second = tracking.revise_baseline(
        database,
        "demo",
        base_baseline_version_id=first["baseline_version_id"],
        change_reason="更新盈利基准",
        field_updates=[
            {
                "baseline_field_id": profit_field["baseline_field_id"],
                "value_numeric": 4.84,
            }
        ],
        actor="manager@example.com",
    )

    assert second["version_no"] == 2
    assert second["confirmation_note"] == "更新盈利基准"
    assert second["confirmed_by"] == "manager@example.com"
    assert [field["field_key"] for field in second["fields"]] == first_order
    revised_profit = next(
        field
        for field in second["fields"]
        if field["field_key"] == "financial.adjusted_net_profit"
    )
    revised_margin = next(
        field for field in second["fields"] if field["field_key"] == "financial.gross_margin"
    )
    assert revised_profit["value_numeric"] == pytest.approx(4.84)
    assert revised_profit["value_text"] is None
    assert revised_profit["report_period"] == profit_field["report_period"]
    assert revised_profit["evidence"] == profit_field["evidence"]
    assert revised_margin["value_numeric"] == pytest.approx(0.32)

    preserved_first = next(
        baseline
        for baseline in tracking.list_baselines(database, "demo")
        if baseline["baseline_version_id"] == first["baseline_version_id"]
    )
    assert preserved_first == first
    assert tracking.get_current_baseline(database, "demo") == second

    rules = tracking.list_alert_rules(database, "demo")
    assert len(rules) == 1
    assert rules[0]["baseline_field_id"] == revised_profit["baseline_field_id"]
    assert rules[0]["comparison_mode"] == "relative_drop"
    assert rules[0]["threshold_numeric"] == pytest.approx(0.10)
    candidates = tracking.list_candidates(database, "demo")
    revised_candidate = next(
        candidate
        for candidate in candidates
        if candidate["candidate_id"] == revised_profit["candidate_id"]
    )
    assert revised_candidate["manual_override"] is True
    assert revised_candidate["manually_edited_at"]
    assert revised_candidate["review_note"] == "更新盈利基准"
    assert revised_candidate["metadata"] == {
        "extraction_method": "deterministic_test",
        "manual_baseline_revision": True,
        "manual_baseline_revision_changed": True,
        "revision_actor": "manager@example.com",
        "revision_reason": "更新盈利基准",
        "source_baseline_field_id": profit_field["baseline_field_id"],
        "source_baseline_version_id": first["baseline_version_id"],
    }


def test_manual_baseline_revision_rejects_invalid_noop_stale_and_inactive_requests(
    tmp_path: Path,
) -> None:
    database = tmp_path / "collection.sqlite3"
    numeric_only = _candidate()
    numeric_only["value_text"] = None
    first = _confirmed_baseline(database, numeric_only)
    field = first["fields"][0]

    with pytest.raises(ValueError, match="at least one baseline field update"):
        tracking.revise_baseline(
            database,
            "demo",
            base_baseline_version_id=first["baseline_version_id"],
            change_reason="空修订",
            field_updates=[],
        )
    with pytest.raises(ValueError, match="duplicate baseline_field_id"):
        tracking.revise_baseline(
            database,
            "demo",
            base_baseline_version_id=first["baseline_version_id"],
            change_reason="重复字段",
            field_updates=[
                {"baseline_field_id": field["baseline_field_id"], "value_numeric": 5.4},
                {"baseline_field_id": field["baseline_field_id"], "value_numeric": 5.3},
            ],
        )
    with pytest.raises(tracking.InvestmentTrackingNotFoundError, match="baseline field not found"):
        tracking.revise_baseline(
            database,
            "demo",
            base_baseline_version_id=first["baseline_version_id"],
            change_reason="错误字段",
            field_updates=[{"baseline_field_id": "ibf_missing", "value_numeric": 5.4}],
        )
    with pytest.raises(ValueError, match="unsupported baseline revision fields"):
        tracking.revise_baseline(
            database,
            "demo",
            base_baseline_version_id=first["baseline_version_id"],
            change_reason="禁止修改单位",
            field_updates=[
                {"baseline_field_id": field["baseline_field_id"], "unit": field["unit"]}
            ],
        )
    with pytest.raises(
        tracking.InvestmentTrackingConflictError, match="does not change"
    ) as no_change:
        tracking.revise_baseline(
            database,
            "demo",
            base_baseline_version_id=first["baseline_version_id"],
            change_reason="无实际变化",
            field_updates=[
                {
                    "baseline_field_id": field["baseline_field_id"],
                    "value_numeric": field["value_numeric"],
                }
            ],
        )
    assert no_change.value.code == "baseline_revision_no_changes"
    with pytest.raises(ValueError, match="cannot switch between numeric and text"):
        tracking.revise_baseline(
            database,
            "demo",
            base_baseline_version_id=first["baseline_version_id"],
            change_reason="错误值类型",
            field_updates=[
                {"baseline_field_id": field["baseline_field_id"], "value_text": "待确认"}
            ],
        )
    assert len(tracking.list_baselines(database, "demo")) == 1
    with sqlite3.connect(database) as conn:
        assert (
            conn.execute(
                "SELECT COUNT(*) FROM investment_field_candidates "
                "WHERE candidate_id LIKE 'ifc_revision_%'"
            ).fetchone()[0]
            == 0
        )

    second = tracking.revise_baseline(
        database,
        "demo",
        base_baseline_version_id=first["baseline_version_id"],
        change_reason="有效修订",
        field_updates=[{"baseline_field_id": field["baseline_field_id"], "value_numeric": 5.4}],
    )
    with pytest.raises(
        tracking.InvestmentTrackingConflictError, match="no longer current"
    ) as stale:
        tracking.revise_baseline(
            database,
            "demo",
            base_baseline_version_id=first["baseline_version_id"],
            change_reason="陈旧版本",
            field_updates=[
                {"baseline_field_id": field["baseline_field_id"], "value_numeric": 5.3}
            ],
        )
    assert stale.value.code == "stale_baseline_version"
    second_field = second["fields"][0]
    with pytest.raises(
        tracking.InvestmentTrackingNotFoundError,
        match="baseline field not found in base baseline",
    ):
        tracking.revise_baseline(
            database,
            "demo",
            base_baseline_version_id=second["baseline_version_id"],
            change_reason="错用旧版字段",
            field_updates=[
                {"baseline_field_id": field["baseline_field_id"], "value_numeric": 5.2}
            ],
        )
    with sqlite3.connect(database) as conn:
        conn.execute(
            "UPDATE investment_tracking_targets SET tracking_status='ended' "
            "WHERE dataset_id='demo'"
        )
    with pytest.raises(tracking.InvestmentTrackingConflictError, match="not active") as inactive:
        tracking.revise_baseline(
            database,
            "demo",
            base_baseline_version_id=second["baseline_version_id"],
            change_reason="已结束后修订",
            field_updates=[
                {
                    "baseline_field_id": second_field["baseline_field_id"],
                    "value_numeric": 5.2,
                }
            ],
        )
    assert inactive.value.code == "investment_target_not_active"


def test_manual_baseline_revision_rejects_preset_candidate_id_collision(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    database = tmp_path / "collection.sqlite3"
    first = _confirmed_baseline(database, _candidate())
    field = first["fields"][0]
    collision = _candidate(
        field_key="financial.gross_margin",
        field_name="毛利率",
        value=0.32,
        status="verified",
        document_id="doc-collision",
    )
    collision["candidate_id"] = "ifc_revision_collision"
    tracking.upsert_candidates(
        database,
        "demo",
        [collision],
        actor="unexpected@example.com",
    )
    monkeypatch.setattr(tracking, "_digest", lambda *_parts, **_kwargs: "collision")

    with pytest.raises(
        tracking.InvestmentTrackingConflictError,
        match="candidate_id collision with different snapshot payload",
    ):
        tracking.revise_baseline(
            database,
            "demo",
            base_baseline_version_id=first["baseline_version_id"],
            change_reason="触发候选快照碰撞",
            field_updates=[
                {"baseline_field_id": field["baseline_field_id"], "value_numeric": 4.84}
            ],
            actor="manager@example.com",
        )

    assert tracking.get_current_baseline(database, "demo") == first
    assert len(tracking.list_baselines(database, "demo")) == 1


def test_manual_baseline_revision_rolls_back_when_rule_copy_fails(tmp_path: Path) -> None:
    database = tmp_path / "collection.sqlite3"
    first = _confirmed_baseline(database, _candidate())
    field = first["fields"][0]
    tracking.put_alert_rule(
        database,
        "demo",
        field["baseline_field_id"],
        {
            "comparison_mode": "relative_drop",
            "threshold_numeric": 0.10,
            "severity": "high",
            "active": True,
        },
    )
    with sqlite3.connect(database) as conn:
        conn.execute(
            """
            CREATE TRIGGER fail_revised_rule_copy
            BEFORE INSERT ON investment_alert_rules
            WHEN NEW.baseline_field_id <> '{}'
            BEGIN
                SELECT RAISE(ABORT, 'injected revision rule failure');
            END
            """.format(field["baseline_field_id"])
        )

    with pytest.raises(sqlite3.IntegrityError, match="injected revision rule failure"):
        tracking.revise_baseline(
            database,
            "demo",
            base_baseline_version_id=first["baseline_version_id"],
            change_reason="测试原子回滚",
            field_updates=[
                {"baseline_field_id": field["baseline_field_id"], "value_numeric": 4.84}
            ],
        )

    assert tracking.get_current_baseline(database, "demo") == first
    assert len(tracking.list_baselines(database, "demo")) == 1
    with sqlite3.connect(database) as conn:
        assert (
            conn.execute(
                "SELECT COUNT(*) FROM investment_field_candidates "
                "WHERE candidate_id LIKE 'ifc_revision_%'"
            ).fetchone()[0]
            == 0
        )
        assert conn.execute("SELECT COUNT(*) FROM investment_alert_rules").fetchone()[0] == 1


def test_manual_baseline_revision_http_contract_and_stale_conflict(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    database = tmp_path / "demo" / "meta" / "collection.sqlite3"
    database.parent.mkdir(parents=True)
    first = _confirmed_baseline(database, _candidate())
    field = first["fields"][0]
    monkeypatch.setattr(routes, "_dataset_workspace_root", lambda: tmp_path)
    app = FastAPI()
    app.include_router(routes.create_private_fund_investment_tracking_router(), prefix="/v1")
    client = TestClient(app)
    endpoint = "/v1/private-fund/projects/demo/investment-tracking/baselines/revise"
    request = {
        "base_baseline_version_id": first["baseline_version_id"],
        "change_reason": "人工更新盈利假设",
        "field_updates": [
            {"baseline_field_id": field["baseline_field_id"], "value_numeric": 4.84}
        ],
    }

    response = client.post(endpoint, json=request)
    assert response.status_code == 201
    assert response.json()["baseline"]["version_no"] == 2
    assert response.json()["baseline"]["change_reason"] == "人工更新盈利假设"
    stale = client.post(endpoint, json=request)
    assert stale.status_code == 409
    assert stale.json()["detail"] == {
        "code": "stale_baseline_version",
        "message": "base investment baseline is no longer current",
    }
    second = response.json()["baseline"]
    second_field = second["fields"][0]
    no_change = client.post(
        endpoint,
        json={
            "base_baseline_version_id": second["baseline_version_id"],
            "change_reason": "重复提交相同值",
            "field_updates": [
                {
                    "baseline_field_id": second_field["baseline_field_id"],
                    "value_numeric": 4.84,
                }
            ],
        },
    )
    assert no_change.status_code == 409
    assert no_change.json()["detail"] == {
        "code": "baseline_revision_no_changes",
        "message": "baseline revision does not change any fields",
    }
    with sqlite3.connect(database) as conn:
        conn.execute(
            "UPDATE investment_tracking_targets SET tracking_status='ended' "
            "WHERE dataset_id='demo'"
        )
    inactive = client.post(
        endpoint,
        json={
            "base_baseline_version_id": second["baseline_version_id"],
            "change_reason": "结束后尝试修改",
            "field_updates": [
                {
                    "baseline_field_id": second_field["baseline_field_id"],
                    "value_numeric": 4.7,
                }
            ],
        },
    )
    assert inactive.status_code == 409
    assert inactive.json()["detail"] == {
        "code": "investment_target_not_active",
        "message": "investment tracking target is not active",
    }


def test_http_contract_uses_security_and_locator_names(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    database = tmp_path / "demo" / "meta" / "collection.sqlite3"
    database.parent.mkdir(parents=True)
    database.touch()
    monkeypatch.setattr(routes, "_dataset_workspace_root", lambda: tmp_path)
    app = FastAPI()
    app.include_router(routes.create_private_fund_investment_tracking_router(), prefix="/v1")
    client = TestClient(app)
    base = "/v1/private-fund/projects/demo/investment-tracking"

    assert client.get(f"{base}/candidates").json() == {"candidates": []}
    assert client.get(f"{base}/baselines/current").json() == {"baseline": None}

    created = client.put(
        f"{base}/target",
        json={
            "security_name": "示例股份",
            "security_code": "300001.sz",
            "market": "A股",
            "exchange": "SZ",
            "currency": "CNY",
            "status": "active",
        },
    )
    assert created.status_code == 200
    assert created.json()["target"]["security_code"] == "300001.SZ"
    assert "company_ticker" not in created.json()["target"]

    assert (
        client.post(f"{base}/candidates", json={"candidates": [_candidate()]}).status_code == 405
    )
    tracking.upsert_candidates(database, "demo", [_candidate()])
    candidate = client.get(f"{base}/candidates").json()["candidates"][0]
    assert candidate["evidence"][0]["page_number"] == 42
    assert candidate["evidence"][0]["document_name"] == "2025年年度报告.pdf"
    assert client.get(f"{base}/candidates?view=decision").json()["candidates"] == [candidate]
    unsupported_view = client.get(f"{base}/candidates?view=compact")
    assert unsupported_view.status_code == 400
    assert unsupported_view.json()["detail"] == "unsupported candidate view"

    verified = client.patch(
        f"{base}/candidates/{candidate['candidate_id']}",
        json={"status": "verified", "value_numeric": 5.52},
    )
    assert verified.status_code == 200
    confirmed = client.post(f"{base}/baselines/confirm", json={"change_reason": "首次投前基准"})
    assert confirmed.status_code == 201
    baseline = confirmed.json()["baseline"]
    assert baseline["change_reason"] == "首次投前基准"
    assert baseline["target_snapshot"]["security_name"] == "示例股份"
    assert baseline["target_snapshot"]["security_code"] == "300001.SZ"
    assert client.get(f"{base}/baselines/current").json()["baseline"]["version_no"] == 1


def test_target_is_created_automatically_from_project_identity(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    database = tmp_path / "sungrow" / "meta" / "collection.sqlite3"
    database.parent.mkdir(parents=True)
    database.touch()
    _register_project(
        tmp_path,
        "sungrow",
        name="阳光电源",
        company_ticker="300274",
    )
    monkeypatch.setattr(routes, "_dataset_workspace_root", lambda: tmp_path)
    app = FastAPI()
    app.include_router(routes.create_private_fund_investment_tracking_router(), prefix="/v1")
    client = TestClient(app)

    response = client.get("/v1/private-fund/projects/sungrow/investment-tracking/target")

    assert response.status_code == 200
    target = response.json()["target"]
    assert target["security_name"] == "阳光电源"
    assert target["security_code"] == "300274.SZ"
    assert target["market"] == "A股"
    assert target["exchange"] == "SZ"
    assert target["currency"] == "CNY"
    assert target["metadata"]["identity_auto_created"] is True
    assert target["metadata"]["identity_sources"] == [
        "project_registry",
        "security_directory",
    ]
    assert tracking.get_target(database, "sungrow") is not None


def test_target_identity_falls_back_to_indexed_document_filename(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    dataset_id = "dataset_abcdef"
    database = tmp_path / dataset_id / "meta" / "collection.sqlite3"
    database.parent.mkdir(parents=True)
    _create_documents(database, "doc-sungrow", dataset_id=dataset_id)
    with sqlite3.connect(database) as conn:
        conn.execute(
            "UPDATE documents SET original_filename=? WHERE doc_id=?",
            ("阳光电源300274近况交流会.pdf", "doc-sungrow"),
        )
    _register_project(tmp_path, dataset_id, name=dataset_id)
    monkeypatch.setattr(routes, "_dataset_workspace_root", lambda: tmp_path)
    app = FastAPI()
    app.include_router(routes.create_private_fund_investment_tracking_router(), prefix="/v1")
    client = TestClient(app)

    response = client.get(f"/v1/private-fund/projects/{dataset_id}/investment-tracking/target")

    assert response.status_code == 200
    target = response.json()["target"]
    assert target["security_name"] == "阳光电源"
    assert target["security_code"] == "300274.SZ"
    assert target["metadata"]["identity_sources"] == [
        "indexed_documents",
        "security_directory",
    ]


def test_extract_route_upserts_deterministic_candidates(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    database = tmp_path / "demo" / "meta" / "collection.sqlite3"
    database.parent.mkdir(parents=True)
    database.touch()
    _register_project(
        tmp_path,
        "demo",
        name="示例股份",
        company_name="示例股份",
        company_ticker="300001",
    )
    monkeypatch.setattr(routes, "_dataset_workspace_root", lambda: tmp_path)
    extraction_client = object()
    monkeypatch.setattr(
        routes,
        "_load_investment_extraction_llm_client",
        lambda dataset_id: extraction_client if dataset_id == "demo" else None,
    )
    fake_module = ModuleType("omnigent.server.private_fund_investment_extraction")

    def fake_extract(
        collection_db: Path,
        dataset_id: str,
        document_ids: list[str] | None = None,
        llm_client: Any | None = None,
    ) -> dict[str, Any]:
        assert collection_db == database
        assert dataset_id == "demo"
        assert document_ids == ["doc-annual-report"]
        assert llm_client is extraction_client
        return {"candidates": [_candidate()], "summary": {"document_count": 1}}

    fake_module.extract_investment_candidates = fake_extract  # type: ignore[attr-defined]
    monkeypatch.setitem(
        sys.modules, "omnigent.server.private_fund_investment_extraction", fake_module
    )
    app = FastAPI()
    app.include_router(routes.create_private_fund_investment_tracking_router(), prefix="/v1")
    client = TestClient(app)
    base = "/v1/private-fund/projects/demo/investment-tracking"

    response = client.post(f"{base}/extract", json={"document_ids": ["doc-annual-report"]})
    assert response.status_code == 200
    assert response.json()["summary"] == {"document_count": 1, "candidate_count": 1}
    assert response.json()["candidates"][0]["field_key"] == "financial.adjusted_net_profit"
    assert response.json()["candidates"][0]["dataset_id"] == "demo"
    assert tracking.get_target(database, "demo")["company_ticker"] == "300001.SZ"  # type: ignore[index]


def test_extract_route_decision_view_returns_five_and_persists_every_raw_candidate(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    database = tmp_path / "demo" / "meta" / "collection.sqlite3"
    database.parent.mkdir(parents=True)
    database.touch()
    monkeypatch.setattr(routes, "_dataset_workspace_root", lambda: tmp_path)
    fake_module = ModuleType("omnigent.server.private_fund_investment_extraction")
    raw_candidates: list[dict[str, Any]] = []
    for index, category in enumerate(tracking.DECISION_CANDIDATE_CATEGORIES):
        payload = _candidate(
            field_key=f"{category}.primary",
            field_name=f"{category} 主字段",
            value=float(index + 1),
            document_id=f"doc-{category}",
        )
        payload["category"] = category
        raw_candidates.append(payload)
    second_financial = _candidate(
        field_key="financial_metric.secondary",
        field_name="备选财务指标",
        document_id="doc-secondary-financial",
    )
    second_financial["category"] = "financial_metric"
    miscellaneous = _candidate(
        field_key="miscellaneous.extra",
        field_name="其他原始字段",
        document_id="doc-miscellaneous",
    )
    miscellaneous["category"] = "miscellaneous"
    raw_candidates.extend([second_financial, miscellaneous])

    def fake_extract(
        collection_db: Path,
        dataset_id: str,
        document_ids: list[str] | None = None,
        llm_client: Any | None = None,
    ) -> dict[str, Any]:
        assert collection_db == database
        assert dataset_id == "demo"
        assert document_ids is None
        assert llm_client is None
        return {"candidates": raw_candidates, "summary": {"document_count": 1}}

    fake_module.extract_investment_candidates = fake_extract  # type: ignore[attr-defined]
    monkeypatch.setitem(
        sys.modules, "omnigent.server.private_fund_investment_extraction", fake_module
    )
    app = FastAPI()
    app.include_router(routes.create_private_fund_investment_tracking_router(), prefix="/v1")
    client = TestClient(app)
    base = "/v1/private-fund/projects/demo/investment-tracking"
    assert (
        client.put(
            f"{base}/target",
            json={"security_name": "示例股份", "security_code": "300001.SZ"},
        ).status_code
        == 200
    )

    response = client.post(f"{base}/extract", json={"view": "decision"})

    assert response.status_code == 200
    assert response.json()["summary"] == {
        "document_count": 1,
        "raw_candidate_count": 7,
        "candidate_count": 5,
    }
    assert [item["category"] for item in response.json()["candidates"]] == list(
        tracking.DECISION_CANDIDATE_CATEGORIES
    )
    assert len(client.get(f"{base}/candidates").json()["candidates"]) == 7
    unsupported_view = client.post(f"{base}/extract", json={"view": "compact"})
    assert unsupported_view.status_code == 400
    assert unsupported_view.json()["detail"] == "unsupported candidate view"


def test_full_extract_route_removes_stale_unreviewed_candidates(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    database = tmp_path / "demo" / "meta" / "collection.sqlite3"
    database.parent.mkdir(parents=True)
    database.touch()
    monkeypatch.setattr(routes, "_dataset_workspace_root", lambda: tmp_path)
    fake_module = ModuleType("omnigent.server.private_fund_investment_extraction")

    def fake_extract(
        collection_db: Path,
        dataset_id: str,
        document_ids: list[str] | None = None,
        llm_client: Any | None = None,
    ) -> dict[str, Any]:
        assert collection_db == database
        assert dataset_id == "demo"
        assert document_ids is None
        assert llm_client is None
        return {"candidates": [], "summary": {"document_count": 0}}

    fake_module.extract_investment_candidates = fake_extract  # type: ignore[attr-defined]
    monkeypatch.setitem(
        sys.modules, "omnigent.server.private_fund_investment_extraction", fake_module
    )
    app = FastAPI()
    app.include_router(routes.create_private_fund_investment_tracking_router(), prefix="/v1")
    client = TestClient(app)
    base = "/v1/private-fund/projects/demo/investment-tracking"
    assert (
        client.put(
            f"{base}/target",
            json={"security_name": "示例股份", "security_code": "300001.SZ"},
        ).status_code
        == 200
    )
    tracking.upsert_candidates(database, "demo", [_candidate()])

    response = client.post(f"{base}/extract", json={})

    assert response.status_code == 200
    assert response.json()["summary"] == {"document_count": 0, "candidate_count": 0}
    assert client.get(f"{base}/candidates").json() == {"candidates": []}


def test_post_event_matches_baseline_calculates_deviation_and_recalculates_alerts(
    tmp_path: Path,
) -> None:
    database = tmp_path / "collection.sqlite3"
    baseline = _confirmed_baseline(database, _candidate())
    baseline_field_id = baseline["fields"][0]["baseline_field_id"]
    _create_documents(database, "doc-annual-report", "doc-post-report")

    assert tracking.list_unprocessed_post_document_ids(database, "demo") == ["doc-post-report"]
    rule = tracking.put_alert_rule(
        database,
        "demo",
        baseline_field_id,
        {
            "comparison_mode": "relative_drop",
            "threshold_numeric": 0.10,
            "severity": "high",
            "active": True,
        },
        actor="manager@example.com",
    )
    assert rule["threshold_numeric"] == pytest.approx(0.10)
    with pytest.raises(ValueError, match="must not be negative"):
        tracking.put_alert_rule(
            database,
            "demo",
            baseline_field_id,
            {
                "comparison_mode": "relative_abs",
                "threshold_numeric": -0.01,
                "severity": "medium",
                "active": True,
            },
        )

    event = tracking.create_post_event(
        database,
        "demo",
        [_candidate(value=4.84, document_id="doc-post-report")],
        document_ids=["doc-post-report"],
        event_type="financial_report",
        title="2025 年报更新",
        actor="analyst@example.com",
    )
    observation = event["observations"][0]
    assert observation["baseline_field_id"] == baseline_field_id
    assert observation["baseline_value"] == pytest.approx(5.5)
    assert observation["absolute_deviation"] == pytest.approx(-0.66)
    assert observation["relative_deviation"] == pytest.approx(-0.12)
    assert observation["comparison_status"] == "comparable"
    assert event["alerts"][0]["priority"] == "high"
    assert event["alerts"][0]["status"] == "new"
    assert event["judgment"] is None
    assert tracking.list_unprocessed_post_document_ids(database, "demo") == []

    repeated = tracking.create_post_event(
        database,
        "demo",
        [_candidate(value=1.0, document_id="doc-post-report")],
        document_ids=["doc-post-report"],
        event_type="financial_report",
    )
    assert repeated["event_id"] == event["event_id"]
    assert repeated["observations"][0]["value_numeric"] == pytest.approx(4.84)
    assert len(tracking.list_post_events(database, "demo")) == 1

    alert_id = event["alerts"][0]["alert_id"]
    acknowledged = tracking.update_post_alert(database, "demo", alert_id, status="acknowledged")
    assert acknowledged["status"] == "acknowledged"
    tracking.put_alert_rule(
        database,
        "demo",
        baseline_field_id,
        {
            "comparison_mode": "relative_drop",
            "threshold_numeric": 0.20,
            "severity": "medium",
            "active": True,
        },
    )
    assert (
        tracking.get_post_event(database, "demo", event["event_id"])["alerts"][0]["status"]
        == "resolved"
    )
    tracking.put_alert_rule(
        database,
        "demo",
        baseline_field_id,
        {
            "comparison_mode": "relative_drop",
            "threshold_numeric": 0.10,
            "severity": "critical",
            "active": True,
        },
    )
    retriggered = tracking.get_post_event(database, "demo", event["event_id"])["alerts"][0]
    assert retriggered["status"] == "new"
    assert retriggered["priority"] == "critical"
    with pytest.raises(tracking.InvestmentTrackingNotFoundError):
        tracking.get_post_event(database, "another-dataset", event["event_id"])


def test_post_metric_linkage_matches_aliases_across_periods_and_aligns_percentages(
    tmp_path: Path,
) -> None:
    database = tmp_path / "collection.sqlite3"
    margin = _candidate(
        field_key="financial_metric.storage_gross_margin",
        field_name="储能业务毛利率",
        value=27.0,
        document_id="doc-margin-baseline",
    )
    margin.update(
        {
            "value_type": "percent",
            "unit": "%",
            "currency": "",
            "report_period": "2026E",
            "scope": "储能业务",
            "metadata": {
                "numeric_metrics": [
                    {
                        "key": "gross_margin_low",
                        "label": "毛利率下限",
                        "value": 25.0,
                        "unit": "%",
                        "role": "range_lower",
                        "comparison": "floor",
                    }
                ]
            },
        }
    )
    baseline = _confirmed_baseline(database, margin)
    baseline_field_id = baseline["fields"][0]["baseline_field_id"]
    tracking.put_alert_rule(
        database,
        "demo",
        baseline_field_id,
        {
            "comparison_mode": "absolute_below",
            "threshold_numeric": 25.0,
            "severity": "critical",
            "active": True,
        },
    )
    later_margin = _candidate(
        field_key="financial_metric.gross_margin",
        field_name="毛利率",
        value=0.24,
        document_id="doc-margin-2027",
    )
    later_margin.update(
        {
            "value_type": "percent",
            "unit": "%",
            "currency": "",
            "report_period": "FY2027",
            "scope": "",
        }
    )

    event = tracking.create_post_event(
        database,
        "demo",
        [later_margin],
        document_ids=["doc-margin-2027"],
        event_type="financial_report",
    )

    observation = event["observations"][0]
    assert observation["baseline_field_id"] == baseline_field_id
    assert observation["value_numeric"] == pytest.approx(24.0)
    assert observation["baseline_value"] == pytest.approx(27.0)
    assert observation["absolute_deviation"] == pytest.approx(-3.0)
    assert observation["relative_deviation"] == pytest.approx(-3 / 27)

    linkage = tracking.get_post_metric_links(database, "demo")
    assert linkage["summary"] == {
        "metric_count": 2,
        "linked_count": 2,
        "awaiting_count": 0,
        "alert_count": 1,
    }
    primary, floor = linkage["links"]
    assert primary["latest_value"] == pytest.approx(24.0)
    assert primary["latest_period"] == "FY2027"
    assert primary["rule_active"] is True
    assert floor["baseline_value"] == pytest.approx(25.0)
    assert floor["latest_value"] == pytest.approx(24.0)
    assert floor["status"] == "breached"


def test_adjust_baseline_is_versioned_preserves_fields_and_is_idempotent(
    tmp_path: Path,
) -> None:
    database = tmp_path / "collection.sqlite3"
    margin = _candidate(
        field_key="financial.gross_margin",
        field_name="毛利率",
        value=0.32,
        document_id="doc-margin-baseline",
    )
    margin.update({"value_type": "percent", "unit": "%", "currency": ""})
    first = _confirmed_baseline(database, _candidate(), margin)
    profit_field = next(
        field for field in first["fields"] if field["field_key"] == "financial.adjusted_net_profit"
    )
    tracking.put_alert_rule(
        database,
        "demo",
        profit_field["baseline_field_id"],
        {
            "comparison_mode": "relative_drop",
            "threshold_numeric": 0.10,
            "severity": "high",
            "active": True,
        },
    )
    event = tracking.create_post_event(
        database,
        "demo",
        [_candidate(value=4.84, document_id="doc-post")],
        document_ids=["doc-post"],
        event_type="financial_report",
    )
    observation_id = event["observations"][0]["observation_id"]

    with pytest.raises(ValueError, match="note is required"):
        tracking.create_post_judgment(
            database,
            "demo",
            event["event_id"],
            decision="adjust_baseline",
            note="",
            replacement_observation_ids=[observation_id],
        )
    judgment = tracking.create_post_judgment(
        database,
        "demo",
        event["event_id"],
        decision="adjust_baseline",
        note="年报低于投前预期，调整跟踪基准",
        replacement_observation_ids=[observation_id],
        actor="manager@example.com",
    )
    assert judgment["result_baseline_version_id"]
    second = tracking.get_current_baseline(database, "demo")
    assert second is not None
    assert second["version_no"] == 2
    assert {field["field_key"]: field["value_numeric"] for field in second["fields"]} == {
        "financial.adjusted_net_profit": pytest.approx(4.84),
        "financial.gross_margin": pytest.approx(0.32),
    }
    assert tracking.list_baselines(database, "demo")[1]["fields"] == first["fields"]
    assert len(tracking.list_alert_rules(database, "demo")) == 1
    reviewed = tracking.get_post_event(database, "demo", event["event_id"])
    assert reviewed["status"] == "reviewed"
    assert reviewed["judgment"]["judgment_id"] == judgment["judgment_id"]

    repeated = tracking.create_post_judgment(
        database,
        "demo",
        event["event_id"],
        decision="adjust_baseline",
        note="年报低于投前预期，调整跟踪基准",
        replacement_observation_ids=[observation_id],
        actor="manager@example.com",
    )
    assert repeated == judgment
    assert len(tracking.list_baselines(database, "demo")) == 2


def test_adjust_baseline_rolls_back_every_write_when_judgment_insert_fails(
    tmp_path: Path,
) -> None:
    database = tmp_path / "collection.sqlite3"
    first = _confirmed_baseline(database, _candidate())
    event = tracking.create_post_event(
        database,
        "demo",
        [_candidate(value=4.84, document_id="doc-post")],
        document_ids=["doc-post"],
    )
    observation_id = event["observations"][0]["observation_id"]
    with sqlite3.connect(database) as conn:
        conn.execute(
            """
            CREATE TRIGGER fail_post_judgment_insert
            BEFORE INSERT ON investment_post_judgments
            BEGIN
                SELECT RAISE(ABORT, 'injected judgment failure');
            END
            """
        )
    with pytest.raises(sqlite3.IntegrityError, match="injected judgment failure"):
        tracking.create_post_judgment(
            database,
            "demo",
            event["event_id"],
            decision="adjust_baseline",
            note="测试原子回滚",
            replacement_observation_ids=[observation_id],
        )

    current = tracking.get_current_baseline(database, "demo")
    assert current is not None
    assert current["baseline_version_id"] == first["baseline_version_id"]
    assert len(tracking.list_baselines(database, "demo")) == 1
    with sqlite3.connect(database) as conn:
        assert (
            conn.execute(
                "SELECT COUNT(*) FROM investment_field_candidates "
                "WHERE candidate_id LIKE 'ifc_post_%'"
            ).fetchone()[0]
            == 0
        )
        assert conn.execute("SELECT COUNT(*) FROM investment_post_judgments").fetchone()[0] == 0
        conn.execute("DROP TRIGGER fail_post_judgment_insert")

    retried = tracking.create_post_judgment(
        database,
        "demo",
        event["event_id"],
        decision="adjust_baseline",
        note="测试原子回滚",
        replacement_observation_ids=[observation_id],
    )
    assert retried["result_baseline_version_id"]
    assert len(tracking.list_baselines(database, "demo")) == 2


def test_end_tracking_closes_event_and_prevents_new_post_events(tmp_path: Path) -> None:
    database = tmp_path / "collection.sqlite3"
    _confirmed_baseline(database, _candidate())
    event = tracking.create_post_event(
        database,
        "demo",
        [_candidate(value=4.84, document_id="doc-post")],
        document_ids=["doc-post"],
    )

    judgment = tracking.create_post_judgment(
        database,
        "demo",
        event["event_id"],
        decision="end_tracking",
        note="核心逻辑已失效，结束跟踪",
        actor="manager@example.com",
    )

    assert judgment["decision"] == "end_tracking"
    assert tracking.get_post_event(database, "demo", event["event_id"])["status"] == "closed"
    target = tracking.get_target(database, "demo")
    assert target is not None
    assert target["tracking_status"] == "ended"
    with pytest.raises(tracking.InvestmentTrackingConflictError, match="not active"):
        tracking.create_post_event(
            database,
            "demo",
            [_candidate(value=4.0, document_id="doc-later")],
            document_ids=["doc-later"],
        )


def test_post_investment_http_flow_extracts_warns_and_records_judgment(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    database = tmp_path / "demo" / "meta" / "collection.sqlite3"
    database.parent.mkdir(parents=True)
    baseline = _confirmed_baseline(database, _candidate())
    baseline_field_id = baseline["fields"][0]["baseline_field_id"]
    _create_documents(database, "doc-annual-report", "doc-post-report")
    monkeypatch.setattr(routes, "_dataset_workspace_root", lambda: tmp_path)
    fake_module = ModuleType("omnigent.server.private_fund_investment_extraction")

    def fake_extract(
        collection_db: Path,
        dataset_id: str,
        document_ids: list[str] | None = None,
        llm_client: Any | None = None,
    ) -> dict[str, Any]:
        assert collection_db == database
        assert dataset_id == "demo"
        assert document_ids == ["doc-post-report"]
        assert llm_client is None
        return {
            "candidates": [_candidate(value=4.84, document_id="doc-post-report")],
            "summary": {"parser": "deterministic"},
        }

    fake_module.extract_investment_candidates = fake_extract  # type: ignore[attr-defined]
    monkeypatch.setitem(
        sys.modules, "omnigent.server.private_fund_investment_extraction", fake_module
    )
    app = FastAPI()
    app.include_router(routes.create_private_fund_investment_tracking_router(), prefix="/v1")
    client = TestClient(app)
    base = "/v1/private-fund/projects/demo/investment-tracking"

    rule_response = client.put(
        f"{base}/post-rules/{baseline_field_id}",
        json={
            "comparison_mode": "relative_drop",
            "threshold_numeric": 0.10,
            "severity": "high",
            "active": True,
        },
    )
    assert rule_response.status_code == 200
    assert client.get(f"{base}/post-rules").json()["rules"][0][
        "threshold_numeric"
    ] == pytest.approx(0.10)

    extracted = client.post(
        f"{base}/post-events/extract",
        json={
            "document_ids": ["doc-post-report"],
            "event_type": "financial_report",
            "title": "2025 年报更新",
        },
    )
    assert extracted.status_code == 200
    body = extracted.json()
    assert body["summary"]["matched_count"] == 1
    assert body["summary"]["alert_count"] == 1
    event = body["event"]
    event_id = event["event_id"]
    assert event["observations"][0]["relative_deviation"] == pytest.approx(-0.12)
    assert client.get(f"{base}/post-events").json()["events"][0]["event_id"] == event_id
    assert client.get(f"{base}/post-events/{event_id}").json()["event"] == event
    metric_links = client.get(f"{base}/metric-links")
    assert metric_links.status_code == 200
    assert metric_links.json()["summary"]["linked_count"] == 1
    assert metric_links.json()["links"][0]["latest_value"] == pytest.approx(4.84)

    repeated = client.post(
        f"{base}/post-events/extract",
        json={
            "document_ids": ["doc-post-report"],
            "event_type": "financial_report",
        },
    )
    assert repeated.status_code == 200
    assert repeated.json()["event"]["event_id"] == event_id
    assert repeated.json()["summary"]["reused"] is True
    alert_id = event["alerts"][0]["alert_id"]
    assert (
        client.patch(f"{base}/post-alerts/{alert_id}", json={"status": "acknowledged"}).json()[
            "alert"
        ]["status"]
        == "acknowledged"
    )

    judged = client.post(
        f"{base}/post-events/{event_id}/judgments",
        json={"decision": "logic_holds", "note": "订单仍在兑现，逻辑继续成立"},
    )
    assert judged.status_code == 201
    assert judged.json()["judgment"]["decision"] == "logic_holds"
    assert judged.json()["event"]["status"] == "reviewed"
    assert judged.json()["event"]["judgment"]["note"] == "订单仍在兑现，逻辑继续成立"
    assert judged.json()["baseline"] is None

    no_new_material = client.post(f"{base}/post-events/extract", json={})
    assert no_new_material.status_code == 200
    assert no_new_material.json()["event"] is None
    assert no_new_material.json()["summary"]["document_count"] == 0


def test_dataset_workspace_follows_bound_tenant_namespace(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PRIVATE_FUND_USER_DATA_ROOT", str(tmp_path))
    with bind_tenant_namespace("tenant-a"):
        first = routes._dataset_workspace_root()
    with bind_tenant_namespace("tenant-b"):
        second = routes._dataset_workspace_root()

    assert first == tmp_path / "tenant-a" / "private_fund_datasets"
    assert second == tmp_path / "tenant-b" / "private_fund_datasets"
    assert first != second
