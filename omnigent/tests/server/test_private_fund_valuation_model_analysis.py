from __future__ import annotations

import sqlite3
from pathlib import Path

from omnigent.server import private_fund_valuation_model_analysis as analysis


def _model_database(path: Path) -> Path:
    with sqlite3.connect(path) as conn:
        conn.executescript(
            """
            CREATE TABLE documents (
                doc_id TEXT PRIMARY KEY,
                dataset_id TEXT NOT NULL,
                original_filename TEXT NOT NULL,
                file_type TEXT,
                doc_type TEXT,
                company_name TEXT,
                company_ticker TEXT,
                document_date TEXT,
                version_no INTEGER,
                is_current INTEGER,
                lifecycle_state TEXT,
                deleted_at TEXT
            );
            CREATE TABLE excel_workbooks (
                workbook_id TEXT PRIMARY KEY,
                dataset_id TEXT,
                doc_id TEXT,
                workbook_type TEXT,
                sheet_count INTEGER,
                visible_sheet_count INTEGER,
                formula_count INTEGER,
                non_empty_cell_count INTEGER,
                formula_density REAL,
                metadata_json TEXT
            );
            CREATE TABLE excel_sheets (
                sheet_id TEXT PRIMARY KEY,
                dataset_id TEXT,
                doc_id TEXT,
                sheet_index INTEGER,
                sheet_name TEXT,
                sheet_role TEXT,
                sheet_state TEXT,
                used_range TEXT,
                row_count INTEGER,
                col_count INTEGER,
                non_empty_cell_count INTEGER,
                formula_count INTEGER,
                formula_density REAL,
                summary TEXT,
                header_json TEXT,
                metadata_json TEXT
            );
            CREATE TABLE excel_cells (
                cell_id TEXT PRIMARY KEY,
                dataset_id TEXT,
                doc_id TEXT,
                sheet_name TEXT,
                cell_ref TEXT,
                row_index INTEGER,
                col_index INTEGER,
                value_type TEXT,
                display_value TEXT,
                raw_value TEXT,
                numeric_value REAL,
                formula TEXT,
                cached_value TEXT,
                number_format TEXT,
                row_label TEXT,
                col_label TEXT,
                period TEXT,
                unit TEXT,
                is_formula INTEGER,
                formula_type TEXT,
                formula_cache_status TEXT,
                metadata_json TEXT
            );
            CREATE TABLE metric_facts (
                fact_id TEXT PRIMARY KEY,
                dataset_id TEXT,
                doc_id TEXT,
                metric_name TEXT,
                metric_alias TEXT,
                period TEXT,
                value_text TEXT,
                value_numeric REAL,
                unit TEXT,
                sheet_name TEXT,
                cell_ref TEXT,
                source_range TEXT,
                formula TEXT,
                confidence REAL,
                fact_status TEXT,
                quality_status TEXT,
                quality_issues_json TEXT,
                metadata_json TEXT
            );
            """
        )
        conn.executemany(
            "INSERT INTO documents VALUES (?, 'demo', ?, 'xlsx', 'valuation_model', ?, ?, "
            "'2026-08-25', 1, 1, 'active', NULL)",
            [
                ("doc-gs", "高盛-寒武纪 Model-20260825.xlsx", "寒武纪", "688256.SH"),
                ("doc-other", "广发证券-寒武纪模型.xlsx", "寒武纪", "688256.SH"),
            ],
        )
        conn.executemany(
            "INSERT INTO excel_workbooks VALUES (?, 'demo', ?, 'valuation_model', 2, 2, "
            "2, 10, 0.2, '{}')",
            [("wb-gs", "doc-gs"), ("wb-other", "doc-other")],
        )
        conn.executemany(
            "INSERT INTO excel_sheets VALUES (?, 'demo', 'doc-gs', ?, ?, ?, 'visible', ?, "
            "20, 4, 10, ?, 0.2, ?, '{}', '{}')",
            [
                ("sheet-pl", 1, "PL", "financial_statement", "A1:B8", 2, "利润表与EPS"),
                ("sheet-assumption", 2, "Assumption", "assumption", "A1:B4", 0, "核心假设"),
            ],
        )

        cells = [
            ("c-b1", "PL", "B1", 1, 2, "2026E", None, None, None, "", "2026E", "", 0),
            (
                "c-b2",
                "PL",
                "B2",
                2,
                2,
                "1000",
                1000.0,
                None,
                "Revenue",
                "2026E",
                "2026E",
                "RMBm",
                0,
            ),
            (
                "c-b3",
                "PL",
                "B3",
                3,
                2,
                "50.0%",
                0.5,
                None,
                "Gross margin",
                "2026E",
                "2026E",
                "%",
                0,
            ),
            ("c-b4", "PL", "B4", 4, 2, "20.0%", 0.2, None, "Tax rate", "2026E", "2026E", "%", 0),
            (
                "c-b5",
                "PL",
                "B5",
                5,
                2,
                "100",
                100.0,
                "=(B2*B3-B8)*(1-B4)",
                "Net profit",
                "2026E",
                "2026E",
                "RMBm",
                1,
            ),
            (
                "c-b6",
                "PL",
                "B6",
                6,
                2,
                "100",
                100.0,
                None,
                "Diluted shares",
                "2026E",
                "2026E",
                "m shares",
                0,
            ),
            (
                "c-b7",
                "PL",
                "B7",
                7,
                2,
                "1.00",
                1.0,
                "=B5/B6",
                "EPS",
                "2026E",
                "2026E",
                "CNY/share",
                1,
            ),
            (
                "c-b8",
                "PL",
                "B8",
                8,
                2,
                "375",
                375.0,
                None,
                "Operating expenses",
                "2026E",
                "2026E",
                "RMBm",
                0,
            ),
        ]
        conn.executemany(
            """
            INSERT INTO excel_cells (
                cell_id, dataset_id, doc_id, sheet_name, cell_ref, row_index, col_index,
                value_type, display_value, raw_value, numeric_value, formula, cached_value,
                number_format, row_label, col_label, period, unit, is_formula,
                formula_type, formula_cache_status, metadata_json
            ) VALUES (?, 'demo', 'doc-gs', ?, ?, ?, ?, 'number', ?, NULL, ?, ?, NULL,
                      'General', ?, ?, ?, ?, ?, NULL, 'available', '{}')
            """,
            [
                (
                    cell_id,
                    sheet,
                    ref,
                    row,
                    column,
                    display,
                    numeric,
                    formula,
                    label,
                    col_label,
                    period,
                    unit,
                    is_formula,
                )
                for (
                    cell_id,
                    sheet,
                    ref,
                    row,
                    column,
                    display,
                    numeric,
                    formula,
                    label,
                    col_label,
                    period,
                    unit,
                    is_formula,
                ) in cells
            ],
        )
        facts = [
            ("f-revenue", "Revenue", "2026E", "1000", 1000.0, "RMBm", "B2", None),
            ("f-gm", "Gross margin", "2026E", "50.0%", 0.5, "%", "B3", None),
            ("f-tax", "Tax rate", "2026E", "20.0%", 0.2, "%", "B4", None),
            ("f-ni", "Net profit", "2026E", "100", 100.0, "RMBm", "B5", "=(B2*B3-B8)*(1-B4)"),
            ("f-shares", "Diluted shares", "2026E", "100", 100.0, "m shares", "B6", None),
            ("f-eps", "EPS", "2026E", "1.00", 1.0, "CNY/share", "B7", "=B5/B6"),
        ]
        conn.executemany(
            """
            INSERT INTO metric_facts VALUES (
                ?, 'demo', 'doc-gs', ?, '', ?, ?, ?, ?, 'PL', ?, ?, ?, 0.99,
                'accepted', 'verified', '[]', '{}'
            )
            """,
            [
                (fact_id, name, period, text, numeric, unit, cell_ref, cell_ref, formula)
                for fact_id, name, period, text, numeric, unit, cell_ref, formula in facts
            ],
        )
    return path


def test_workbook_tools_lock_search_and_read_one_document(tmp_path: Path) -> None:
    database = _model_database(tmp_path / "collection.sqlite3")

    listed = analysis.list_workbooks(database, "demo", query="高盛")
    assert listed["workbook_count"] == 1
    assert listed["workbooks"][0]["document_id"] == "doc-gs"
    assert listed["workbooks"][0]["markdown_citation"].startswith(
        "[高盛-寒武纪 Model-20260825.xlsx]"
    )
    assert "dataset_id=demo" in listed["workbooks"][0]["source_url"]
    assert {item["sheet_name"] for item in listed["workbooks"][0]["sheets"]} == {
        "PL",
        "Assumption",
    }

    searched = analysis.search_workbook(
        database,
        "demo",
        document_id="doc-gs",
        query="EPS 2026E",
        sheet_names=["PL"],
    )
    assert searched["evidence"]
    assert {item["evidence_id"] for item in searched["evidence"]} >= {"fact:f-eps"}
    assert all(item.get("markdown_citation") for item in searched["evidence"])
    assert searched["source_lock"].startswith("All results")

    cell_range = analysis.read_workbook_range(
        database,
        "demo",
        document_id="doc-gs",
        sheet_name="PL",
        range_ref="B2:B7",
    )
    assert cell_range["cell_count"] == 6
    assert cell_range["cells"][-1]["formula"] == "=B5/B6"
    assert cell_range["cells"][-1]["source_ref"] == "PL!B7"
    assert "PL%21B7" in cell_range["cells"][-1]["source_url"]


def test_formula_trace_builds_eps_dependency_graph(tmp_path: Path) -> None:
    database = _model_database(tmp_path / "collection.sqlite3")

    traced = analysis.trace_formula_dependencies(
        database,
        "demo",
        document_id="doc-gs",
        periods=["2026E"],
    )

    assert traced["status"] == "completed"
    assert traced["outputs"] == ["PL!B7"]
    assert {item["node_id"] for item in traced["nodes"]} == {
        "PL!B2",
        "PL!B3",
        "PL!B4",
        "PL!B5",
        "PL!B6",
        "PL!B7",
        "PL!B8",
    }
    assert {(edge["from"], edge["to"]) for edge in traced["edges"]} >= {
        ("PL!B5", "PL!B7"),
        ("PL!B6", "PL!B7"),
        ("PL!B2", "PL!B5"),
    }
    assert all(node.get("markdown_citation") for node in traced["nodes"])


def test_eps_sensitivity_is_deterministic_reconciled_and_separates_target_price(
    tmp_path: Path,
) -> None:
    database = _model_database(tmp_path / "collection.sqlite3")

    payload = analysis.run_eps_sensitivity(
        database,
        "demo",
        document_id="doc-gs",
        periods=["2026E"],
        revenue_shocks=[-0.1, 0, 0.1],
        gross_margin_shocks=[-0.01, 0, 0.01],
        expense_ratio_shocks=[-0.01, 0, 0.01],
        pe_multiples=[20, 30],
    )

    period = payload["periods"][0]
    assert period["baseline"] == {
        "eps": 1.0,
        "revenue_million": 1000.0,
        "net_profit_million": 100.0,
        "gross_margin": 0.5,
        "diluted_shares_million": 100.0,
        "shares_source": "workbook",
        "effective_tax_rate": 0.2,
        "tax_rate_source": "workbook",
    }
    assert period["eps_reconciliation"]["status"] == "passed"
    assert period["revenue_sensitivity_constant_net_margin"][-1]["eps"] == 1.1
    assert period["revenue_sensitivity_fixed_opex"][-1]["eps"] == 1.4
    assert period["gross_margin_sensitivity"][-1]["eps"] == 1.08
    assert period["expense_ratio_sensitivity"][-1]["eps"] == 0.92
    assert period["revenue_gross_margin_matrix"][-1]["values"][-1]["eps"] == 1.488
    assert period["target_price_sensitivity"] == [
        {"pe_multiple": 20.0, "target_price": 20.0},
        {"pe_multiple": 30.0, "target_price": 30.0},
    ]
    assert all(item.get("markdown_citation") for item in period["citations"])
    assert payload["methodology"]["classification"] == "system_calculation"


def test_sensitivity_abstains_when_operating_bridge_inputs_are_missing(tmp_path: Path) -> None:
    database = _model_database(tmp_path / "collection.sqlite3")
    with sqlite3.connect(database) as conn:
        conn.execute("DELETE FROM metric_facts WHERE fact_id IN ('f-gm', 'f-tax')")
        conn.execute("DELETE FROM excel_cells WHERE cell_id IN ('c-b3', 'c-b4')")

    payload = analysis.run_eps_sensitivity(
        database,
        "demo",
        document_id="doc-gs",
        periods=["2026E"],
    )

    period = payload["periods"][0]
    assert period["revenue_sensitivity_constant_net_margin"]
    assert period["revenue_sensitivity_fixed_opex"] == []
    assert period["gross_margin_sensitivity"] == []
    assert "gross margin" in " ".join(period["warnings"])
