from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any

from omnigent.server import private_fund_investment_agent
from omnigent.server import private_fund_investment_extraction as extraction
from omnigent.server.private_fund_investment_extraction import (
    extract_investment_candidates,
    investment_extraction_summary,
)


class _FakeExtractionClient:
    def __init__(self) -> None:
        self.messages: list[dict[str, str]] = []

    def chat(
        self,
        messages: list[dict[str, str]],
        *,
        max_tokens: int | None = None,
        temperature: float | None = None,
    ) -> str:
        assert max_tokens == 4_000
        assert temperature == 0.0
        self.messages = messages
        return json.dumps(
            {
                "candidates": [
                    {
                        "category": "investment_logic",
                        "field_key": "investment_logic.channel_expansion",
                        "field_name": "Channel expansion",
                        "value_type": "text",
                        "value_numeric": None,
                        "value_text": "渠道覆盖扩大可能增强终端触达能力。",
                        "unit": "",
                        "currency": "",
                        "report_period": "2026E",
                        "scope": "国内渠道",
                        "confidence": 0.83,
                        "evidence_ids": ["chunk:neutral"],
                        "evidence_quotes": [
                            {
                                "evidence_id": "chunk:neutral",
                                "quote": "渠道覆盖从五十个城市扩大至八十个城市",
                            }
                        ],
                        "metadata": {"reason": "explicit expansion"},
                    },
                    {
                        "category": "risk",
                        "field_key": "risk.hallucinated",
                        "field_name": "无依据风险",
                        "value_type": "text",
                        "value_numeric": None,
                        "value_text": "该风险没有白名单证据。",
                        "unit": "",
                        "currency": "",
                        "report_period": "",
                        "scope": "",
                        "confidence": 0.91,
                        "evidence_ids": ["chunk:not-in-prompt"],
                        "metadata": {},
                    },
                    {
                        "category": "financial_metric",
                        "field_key": "financial_metric.purchase_cost",
                        "field_name": "买入成本",
                        "value_type": "number",
                        "value_numeric": 80.0,
                        "value_text": "80元",
                        "unit": "元",
                        "currency": "CNY",
                        "report_period": "",
                        "scope": "",
                        "confidence": 0.99,
                        "evidence_ids": ["chunk:manual-only"],
                        "metadata": {},
                    },
                    {
                        "category": "valuation_assumption",
                        "field_key": "valuation_assumption.discount_rate",
                        "field_name": "折现率",
                        "value_type": "number",
                        "value_numeric": 8.5,
                        "value_text": "8.5%",
                        "unit": "%",
                        "currency": "",
                        "report_period": "",
                        "scope": "",
                        "confidence": 0.9,
                        "evidence_ids": ["chunk:wacc"],
                        "metadata": {},
                    },
                    {
                        "category": "valuation_assumption",
                        "field_key": "valuation_assumption.beta",
                        "field_name": "Beta",
                        "value_type": "number",
                        "value_numeric": 99.0,
                        "value_text": "99%",
                        "unit": "%",
                        "currency": "",
                        "report_period": "",
                        "scope": "",
                        "confidence": 0.9,
                        "evidence_ids": ["chunk:wacc"],
                        "evidence_quotes": [
                            {
                                "evidence_id": "chunk:wacc",
                                "quote": "WACC假设为8.5%。",
                            }
                        ],
                        "metadata": {},
                    },
                ]
            },
            ensure_ascii=False,
        )


class _FailingExtractionClient:
    def chat(
        self,
        messages: list[dict[str, str]],
        *,
        max_tokens: int | None = None,
        temperature: float | None = None,
    ) -> str:
        del messages, max_tokens, temperature
        raise RuntimeError("model unavailable")


class _FakeAgentExtractionClient:
    def __init__(self) -> None:
        self.round = 0
        self.tool_names: set[str] = set()
        self.overview: dict[str, Any] = {}

    def chat(
        self,
        messages: list[dict[str, str]],
        *,
        max_tokens: int | None = None,
        temperature: float | None = None,
    ) -> str:
        del messages, max_tokens, temperature
        raise AssertionError("the evidence-packet fallback must not run")

    def chat_with_tools(
        self,
        messages: list[dict[str, Any]],
        *,
        tools: list[dict[str, Any]],
        tool_choice: str | dict[str, Any] = "auto",
        max_tokens: int | None = None,
        temperature: float | None = None,
    ) -> dict[str, Any]:
        assert max_tokens == 4_000
        assert temperature == 0.0
        assert tool_choice == "auto"
        self.tool_names = {str(item["function"]["name"]) for item in tools}
        self.round += 1
        if self.round == 1:
            searches = {
                "investment_logic": "渠道覆盖",
                "financial_metric": "扣非净利润",
                "valuation_assumption": "WACC",
                "risk": "原材料 风险",
                "invalidation_condition": "毛利率 低于",
            }
            calls = [
                {
                    "id": "overview",
                    "type": "function",
                    "function": {
                        "name": "private_fund_workbook_overview",
                        "arguments": "{}",
                    },
                }
            ]
            calls.extend(
                {
                    "id": f"search-{category}",
                    "type": "function",
                    "function": {
                        "name": "private_fund_dataset_search",
                        "arguments": json.dumps(
                            {"category": category, "query": query}, ensure_ascii=False
                        ),
                    },
                }
                for category, query in searches.items()
            )
            return {"role": "assistant", "content": None, "tool_calls": calls}
        if self.round == 2:
            overview_message = next(
                item for item in messages if item.get("tool_call_id") == "overview"
            )
            self.overview = json.loads(str(overview_message["content"]))
            return {
                "role": "assistant",
                "content": None,
                "tool_calls": [
                    {
                        "id": "detail-neutral",
                        "type": "function",
                        "function": {
                            "name": "private_fund_source_detail",
                            "arguments": json.dumps(
                                {"evidence_id": "chunk:neutral", "context_radius": 1}
                            ),
                        },
                    }
                ],
            }
        return {
            "role": "assistant",
            "content": json.dumps(
                {
                    "candidates": [
                        {
                            "category": "investment_logic",
                            "field_key": "investment_logic.channel_expansion",
                            "field_name": "渠道扩张",
                            "value_type": "text",
                            "value_numeric": None,
                            "value_text": "渠道覆盖扩大至八十个城市。",
                            "unit": "",
                            "currency": "",
                            "report_period": "",
                            "scope": "国内渠道",
                            "confidence": 0.86,
                            "evidence_ids": ["chunk:neutral"],
                            "evidence_quotes": [
                                {
                                    "evidence_id": "chunk:neutral",
                                    "quote": "渠道覆盖从五十个城市扩大至八十个城市",
                                }
                            ],
                            "metadata": {},
                        }
                    ]
                },
                ensure_ascii=False,
            ),
        }


def _collection_db(tmp_path: Path) -> Path:
    path = tmp_path / "demo" / "meta" / "collection.sqlite3"
    path.parent.mkdir(parents=True)
    with sqlite3.connect(path) as conn:
        conn.executescript(
            """
            CREATE TABLE documents (
                doc_id TEXT PRIMARY KEY,
                dataset_id TEXT NOT NULL,
                original_filename TEXT,
                document_date TEXT,
                doc_type TEXT,
                doc_subtype TEXT,
                company_name TEXT,
                company_ticker TEXT,
                is_current INTEGER,
                lifecycle_state TEXT,
                status TEXT,
                deleted_at TEXT
            );
            CREATE TABLE chunks (
                chunk_id TEXT PRIMARY KEY,
                dataset_id TEXT,
                doc_id TEXT,
                chunk_index INTEGER,
                content TEXT,
                content_type TEXT,
                title_path TEXT,
                source_ref TEXT,
                metadata_json TEXT
            );
            CREATE TABLE chunk_locations (
                location_id TEXT PRIMARY KEY,
                chunk_id TEXT,
                doc_id TEXT,
                location_index INTEGER,
                page_start INTEGER,
                page_end INTEGER,
                page_numbers_json TEXT,
                sheet_name TEXT,
                cell_range TEXT,
                display_text TEXT,
                heading_path TEXT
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
            CREATE TABLE excel_cells (
                cell_id TEXT PRIMARY KEY,
                dataset_id TEXT,
                doc_id TEXT,
                sheet_name TEXT,
                cell_ref TEXT,
                display_value TEXT,
                raw_value TEXT,
                numeric_value REAL,
                formula TEXT,
                row_label TEXT,
                col_label TEXT,
                period TEXT,
                unit TEXT,
                metadata_json TEXT
            );

            INSERT INTO documents VALUES
                ('doc-pdf', 'demo', '投前研究报告.pdf', '2026-08-01',
                 'meeting_third_party', 'internal_research_report', '示例公司',
                 '300001.SZ', 1, 'active', 'indexed', NULL),
                ('doc-xlsx', 'demo', '估值模型.xlsx', '2026-08-02',
                 'financial_valuation_data', 'integrated_valuation_model', '示例公司',
                 '300001.SZ', 1, 'active', 'indexed', NULL),
                ('doc-old', 'demo', '旧版报告.pdf', '2025-08-01',
                 'meeting_third_party', 'internal_research_report', '示例公司',
                 '300001.SZ', 0, 'superseded', 'indexed', '2026-08-01');

            INSERT INTO chunks VALUES
                ('logic', 'demo', 'doc-pdf', 1,
                 '核心投资逻辑：公司受益于行业渗透率提升，龙头份额有望持续增长。',
                 'pdf_paragraph', '核心投资逻辑', '投前研究报告.pdf p.7', '{}'),
                ('logic-copy', 'demo', 'doc-pdf', 2,
                 '核心投资逻辑：公司受益于行业渗透率提升，龙头份额有望持续增长。',
                 'pdf_paragraph', '核心投资逻辑', '投前研究报告.pdf p.15', '{}'),
                ('risk', 'demo', 'doc-pdf', 3,
                 '原材料价格大幅上涨可能导致毛利率下滑，存在盈利不及预期风险。',
                 'pdf_paragraph', '风险提示', '投前研究报告.pdf p.8', '{}'),
                ('invalid', 'demo', 'doc-pdf', 4,
                 '若毛利率连续两个季度低于20%，则投资逻辑失效。',
                 'pdf_paragraph', '逻辑失效条件', '投前研究报告.pdf p.9', '{}'),
                ('wacc', 'demo', 'doc-pdf', 5,
                 'WACC假设为8.5%。',
                 'pdf_paragraph', '估值假设', '投前研究报告.pdf p.10', '{}'),
                ('target-price', 'demo', 'doc-pdf', 8,
                 '基于DCF估值，目标价为168元。',
                 'pdf_paragraph', '估值结论', '投前研究报告.pdf p.13', '{}'),
                ('manual-only', 'demo', 'doc-pdf', 6,
                 '买入成本为80元，投入金额为100万元。',
                 'pdf_paragraph', '持仓信息', '投前研究报告.pdf p.11', '{}'),
                ('neutral', 'demo', 'doc-pdf', 7,
                 '渠道覆盖从五十个城市扩大至八十个城市。',
                 'pdf_paragraph', '经营进展', '投前研究报告.pdf p.12', '{}'),
                ('old-risk', 'demo', 'doc-old', 1,
                 '旧版本披露客户集中度风险。',
                 'pdf_paragraph', '风险提示', '旧版报告.pdf p.3', '{}');

            INSERT INTO chunk_locations VALUES
                ('loc-logic', 'logic', 'doc-pdf', 0, 7, 7, '[7]', NULL, NULL,
                 'p.7', '核心投资逻辑'),
                ('loc-logic-copy', 'logic-copy', 'doc-pdf', 0, 15, 15, '[15]', NULL, NULL,
                 'p.15', '核心投资逻辑'),
                ('loc-risk', 'risk', 'doc-pdf', 0, 8, 8, '[8]', NULL, NULL,
                 'p.8', '风险提示'),
                ('loc-invalid', 'invalid', 'doc-pdf', 0, 9, 9, '[9]', NULL, NULL,
                 'p.9', '逻辑失效条件'),
                ('loc-wacc', 'wacc', 'doc-pdf', 0, 10, 10, '[10]', NULL, NULL,
                 'p.10', '估值假设'),
                ('loc-target-price', 'target-price', 'doc-pdf', 0, 13, 13, '[13]', NULL, NULL,
                 'p.13', '估值结论'),
                ('loc-manual', 'manual-only', 'doc-pdf', 0, 11, 11, '[11]', NULL, NULL,
                 'p.11', '持仓信息'),
                ('loc-neutral', 'neutral', 'doc-pdf', 0, 12, 12, '[12]', NULL, NULL,
                 'p.12', '经营进展'),
                ('loc-old', 'old-risk', 'doc-old', 0, 3, 3, '[3]', NULL, NULL,
                 'p.3', '风险提示');

            INSERT INTO excel_cells VALUES
                ('profit-cell', 'demo', 'doc-xlsx', '利润表', 'B12', '4.84', '4.84',
                 4.84, NULL, '扣非净利润', 'FY2025', 'FY2025', '亿元', '{}'),
                ('revenue-cell', 'demo', 'doc-xlsx', 'Forecast', 'C8', '128', '128',
                 128, NULL, 'Revenue', '2026E', '2026E', 'CNYm', '{}'),
                ('margin-cell', 'demo', 'doc-xlsx', '利润表', 'B9', '35', '35',
                 35, NULL, '毛利率', 'FY2025', 'FY2025', '%', '{}'),
                ('cost-cell', 'demo', 'doc-xlsx', '持仓', 'B2', '80', '80',
                 80, NULL, '买入成本', NULL, NULL, '元', '{}');

            INSERT INTO metric_facts VALUES
                ('profit-fact', 'demo', 'doc-xlsx', '扣非净利润', '扣非净利润',
                 'FY2025', '4.84', 4.84, '亿元', '利润表', 'B12', '利润表!B12',
                 NULL, 0.91, 'candidate', 'candidate_complete', '[]',
                 '{"scope":"consolidated"}'),
                ('profit-fact-copy', 'demo', 'doc-xlsx', '扣非净利润', '扣非净利润',
                 'FY2025', '4.84', 4.84, '亿元', '利润表', 'B12', '利润表!B12',
                 NULL, 0.88, 'candidate', 'candidate_complete', '[]',
                 '{"scope":"consolidated"}'),
                ('revenue-fact', 'demo', 'doc-xlsx', 'Revenue', 'revenue',
                 '2026E', '128', 128, 'CNYm', 'Forecast', 'C8', 'Forecast!C8',
                 NULL, 0.86, 'candidate', 'candidate_complete', '[]', '{}'),
                ('margin-fact', 'demo', 'doc-xlsx', '毛利率', '毛利率',
                 'FY2025', '35', 35, '%', '利润表', 'B9', '利润表!B9',
                 NULL, 0.72, 'candidate', 'candidate_complete', '[]', '{}'),
                ('cost-fact', 'demo', 'doc-xlsx', '买入成本', '买入成本',
                 '', '80', 80, '元', '持仓', 'B2', '持仓!B2',
                 NULL, 0.99, 'candidate', 'candidate_complete', '[]', '{}'),
                ('amount-fact', 'demo', 'doc-xlsx', '投入金额', '投入金额',
                 '', '100', 100, '万元', '持仓', 'B3', '持仓!B3',
                 NULL, 0.99, 'candidate', 'candidate_complete', '[]', '{}'),
                ('receivable-fact', 'demo', 'doc-xlsx', 'Accounts receivable',
                 'accounts receivable', 'FY2025', '16', 16, 'CNYm', 'Balance Sheet',
                 'D20', 'Balance Sheet!D20', NULL, 0.83, 'candidate',
                 'candidate_complete', '[]', '{}'),
                ('schema-code-fact', 'demo', 'doc-xlsx', 'ACCTS_PAY_IND',
                 'ACCTS_PAY_IND', 'FY2025', '1', 1, 'x', 'Model', 'A1', 'Model!A1',
                 NULL, 0.8, 'candidate', 'candidate_complete', '[]', '{}'),
                ('difference-fact', 'demo', 'doc-xlsx', '% difference',
                 '% difference', 'FY2025', '3', 3, '%', 'Model', 'A2', 'Model!A2',
                 NULL, 0.8, 'candidate', 'candidate_complete', '[]', '{}'),
                ('date-header-fact', 'demo', 'doc-xlsx', '2022-07-07T00:00:00',
                 '2022-07-07T00:00:00', 'FY2025', '4', 4, '', 'Model', 'A3',
                 'Model!A3', NULL, 0.8, 'candidate', 'candidate_complete', '[]', '{}'),
                ('volume-fact', 'demo', 'doc-xlsx', 'Sales (GW)', 'Sales (GW)',
                 'FY2025', '5', 5, 'GW', 'Model', 'A4', 'Model!A4', NULL, 0.8,
                 'candidate', 'candidate_complete', '[]', '{}'),
                ('debt-cost-fact', 'demo', 'doc-xlsx', 'Cost of debt', 'Cost of debt',
                 'FY2025', '6', 6, '%', 'Model', 'A5', 'Model!A5', NULL, 0.8,
                 'candidate', 'candidate_complete', '[]', '{}'),
                ('mixed-header-fact', 'demo', 'doc-xlsx', '2025发货来算高位GPM',
                 '2025发货来算高位GPM', 'FY2025', '7', 7, '%', 'Model', 'A6',
                 'Model!A6', NULL, 0.8, 'candidate', 'candidate_complete', '[]', '{}');
            """
        )
    return path


def _by_key(candidates: list[dict[str, Any]], key: str) -> dict[str, Any]:
    return next(candidate for candidate in candidates if candidate["field_key"] == key)


def test_deterministic_extraction_returns_grounded_pending_candidates(tmp_path: Path) -> None:
    collection_db = _collection_db(tmp_path)

    candidates = extract_investment_candidates(collection_db, "demo")

    assert {candidate["category"] for candidate in candidates} == {
        "financial_metric",
        "risk",
        "investment_logic",
        "valuation_assumption",
        "invalidation_condition",
    }
    assert all(candidate["status"] == "pending_confirmation" for candidate in candidates)
    assert all(candidate["evidence"] for candidate in candidates)
    assert not any(
        "买入成本" in f"{candidate['field_name']} {candidate['value_text']}"
        or "投入金额" in f"{candidate['field_name']} {candidate['value_text']}"
        for candidate in candidates
    )
    assert all(
        any("\u3400" <= character <= "\u9fff" for character in candidate["field_name"])
        for candidate in candidates
    )
    source_names = {candidate["metadata"].get("source_field_name") for candidate in candidates}
    assert source_names.isdisjoint(
        {
            "ACCTS_PAY_IND",
            "% difference",
            "2022-07-07T00:00:00",
            "Sales (GW)",
            "Cost of debt",
            "2025发货来算高位GPM",
        }
    )

    profit = _by_key(candidates, "financial_metric.adjusted_net_profit")
    assert profit["value_type"] == "number"
    assert profit["value_numeric"] == 4.84
    assert profit["value_text"] == "4.84"
    assert profit["unit"] == "亿元"
    assert profit["currency"] == "CNY"
    assert profit["report_period"] == "2025"
    assert profit["scope"] == "consolidated"
    assert {item["evidence_id"] for item in profit["evidence"]} == {
        "cell:profit-cell",
        "fact:profit-fact",
        "fact:profit-fact-copy",
    }
    assert all(item["document_id"] == "doc-xlsx" for item in profit["evidence"])
    assert all(item["sheet_name"] == "利润表" for item in profit["evidence"])
    assert all(item["cell_ref"] == "B12" for item in profit["evidence"])

    receivable = _by_key(candidates, "financial_metric.accounts_receivable")
    assert receivable["field_name"] == "应收账款"
    assert receivable["metadata"]["source_field_name"] == "Accounts receivable"

    logic = next(item for item in candidates if item["category"] == "investment_logic")
    assert {item["evidence_id"] for item in logic["evidence"]} == {
        "chunk:logic",
        "chunk:logic-copy",
    }
    assert {item["page_number"] for item in logic["evidence"]} == {7, 15}
    assert all(item["source_text"].startswith("核心投资逻辑") for item in logic["evidence"])

    wacc = _by_key(candidates, "valuation_assumption.wacc")
    assert wacc["value_type"] == "number"
    assert wacc["value_numeric"] == 8.5
    assert wacc["value_text"] == "8.5%"
    assert wacc["unit"] == "%"
    assert wacc["evidence"][0]["page_number"] == 10

    target_price = _by_key(candidates, "valuation_assumption.target_price")
    assert target_price["field_name"] == "目标价"
    assert target_price["value_type"] == "number"
    assert target_price["value_numeric"] == 168
    assert target_price["value_text"] == "168元"
    assert target_price["unit"] == "元"
    assert target_price["currency"] == "CNY"
    assert target_price["evidence"][0]["page_number"] == 13


def test_units_numbers_periods_and_order_are_stable(tmp_path: Path) -> None:
    collection_db = _collection_db(tmp_path)

    first = extract_investment_candidates(collection_db, "demo")
    second = extract_investment_candidates(collection_db, "demo")

    assert first == second
    revenue = _by_key(first, "financial_metric.revenue")
    assert revenue["field_name"] == "营业收入"
    assert revenue["value_numeric"] == 128.0
    assert revenue["unit"] == "million"
    assert revenue["currency"] == "CNY"
    assert revenue["report_period"] == "2026E"

    margin = _by_key(first, "financial_metric.gross_margin")
    assert margin["value_numeric"] == 35.0
    assert margin["unit"] == "%"
    assert margin["currency"] == ""
    assert margin["metadata"]["numeric_scale"] == "source_value_preserved"


def test_current_document_default_and_explicit_document_filter(tmp_path: Path) -> None:
    collection_db = _collection_db(tmp_path)

    current = extract_investment_candidates(collection_db, "demo")
    historical = extract_investment_candidates(collection_db, "demo", ["doc-old"])

    assert not any("旧版本" in candidate["value_text"] for candidate in current)
    assert len(historical) == 1
    assert historical[0]["category"] == "risk"
    assert historical[0]["evidence"][0]["document_id"] == "doc-old"
    assert extract_investment_candidates(collection_db, "demo", []) == []
    assert extract_investment_candidates(collection_db, "another-dataset") == []


def test_optional_llm_accepts_only_strict_whitelisted_candidates(tmp_path: Path) -> None:
    collection_db = _collection_db(tmp_path)
    client = _FakeExtractionClient()

    candidates = extract_investment_candidates(
        collection_db,
        "demo",
        llm_client=client,
    )

    llm_candidates = [
        item
        for item in candidates
        if item["metadata"].get("extraction_method") == "llm_evidence_whitelist"
    ]
    assert len(llm_candidates) == 1
    candidate = llm_candidates[0]
    assert candidate["field_key"] == "investment_logic.channel_expansion"
    assert candidate["field_name"] == "投资逻辑"
    assert candidate["metadata"]["source_field_name"] == "Channel expansion"
    assert candidate["report_period"] == "2026E"
    assert candidate["evidence"][0]["evidence_id"] == "chunk:neutral"
    assert candidate["evidence"][0]["page_number"] == 12
    assert candidate["metadata"]["skill_name"] == private_fund_investment_agent.SKILL_NAME
    assert (
        candidate["metadata"]["extractor_version"]
        == private_fund_investment_agent.EXTRACTOR_VERSION
    )

    assert client.messages[0]["role"] == "system"
    assert "Return exactly one JSON object" in client.messages[0]["content"]
    assert "Every evidence_id must have an exact evidence_quote" in client.messages[0]["content"]
    assert "Private Fund Pre-Investment Extraction" in client.messages[0]["content"]
    prompt = json.loads(client.messages[1]["content"])
    assert prompt["output_schema"]["title"] == "PrivateFundPreInvestmentCandidateExtraction"
    whitelist = {item["evidence_id"] for item in prompt["evidence"]}
    assert "chunk:neutral" in whitelist
    assert "chunk:not-in-prompt" not in whitelist


def test_agent_semantically_extracts_explicit_rmb_per_share_target_price() -> None:
    source = "Value per share (Rmb, 2027E); Target Price | 2027 | 1840.7"
    unit = extraction._EvidenceUnit(
        evidence_id="cell:target-price",
        evidence_type="cell",
        document_id="doc-model",
        document_name="model.xlsx",
        source_text=source,
        sheet_name="TP",
        cell_ref="L113",
        source_ref="TP!L113",
        content_type="excel_cell",
    )

    candidate = extraction._validated_llm_candidate(
        {
            "category": "valuation_assumption",
            "field_key": "valuation_assumption.target_price",
            "field_name": "目标价",
            "value_type": "number",
            "value_numeric": 1840.7,
            "value_text": "1840.7元/股",
            "unit": "RMB/share",
            "currency": "CNY",
            "report_period": "2027E",
            "scope": "base",
            "confidence": 0.96,
            "evidence_ids": ["cell:target-price"],
            "evidence_quotes": [{"evidence_id": "cell:target-price", "quote": source}],
            "metadata": {"semantic_role": "explicit_target_price"},
        },
        {unit.evidence_id: unit},
        extraction_method="llm_agent_tool_retrieval",
    )

    assert candidate is not None
    assert candidate["field_key"] == "valuation_assumption.target_price"
    assert candidate["value_numeric"] == 1840.7
    assert candidate["unit"] == "CNY/share"
    assert candidate["currency"] == "CNY"
    assert candidate["report_period"] == "2027E"


def test_tool_calling_agent_checks_workbook_and_opens_cited_evidence(tmp_path: Path) -> None:
    collection_db = _collection_db(tmp_path)
    with sqlite3.connect(collection_db) as conn:
        conn.executescript(
            """
            CREATE TABLE excel_sheets (
                sheet_id TEXT PRIMARY KEY,
                doc_id TEXT NOT NULL,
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
                summary TEXT
            );
            INSERT INTO excel_sheets VALUES
                ('sheet-profit', 'doc-xlsx', 0, '利润表', 'financial_statement',
                 'visible', 'A1:C20', 20, 3, 28, 4, 0.143, '利润与毛利率'),
                ('sheet-forecast', 'doc-xlsx', 1, 'Forecast', 'forecast',
                 'visible', 'A1:D12', 12, 4, 35, 8, 0.229, '收入预测');
            """
        )
    client = _FakeAgentExtractionClient()

    candidates = extract_investment_candidates(collection_db, "demo", llm_client=client)

    agent_candidate = next(
        item
        for item in candidates
        if item["metadata"].get("extraction_method") == "llm_agent_tool_retrieval"
    )
    assert agent_candidate["field_key"] == "investment_logic.channel_expansion"
    assert agent_candidate["evidence"][0]["evidence_id"] == "chunk:neutral"
    assert agent_candidate["metadata"]["agent_workbook_overview"] is True
    assert agent_candidate["metadata"]["agent_sheets_total"] == 2
    assert set(agent_candidate["metadata"]["agent_categories_searched"]) == {
        "investment_logic",
        "financial_metric",
        "valuation_assumption",
        "risk",
        "invalidation_condition",
    }
    assert client.overview["sheets_total"] == 2
    assert {item["sheet_name"] for item in client.overview["sheets"]} == {
        "利润表",
        "Forecast",
    }
    assert client.tool_names == {
        "private_fund_workbook_overview",
        "private_fund_dataset_search",
        "private_fund_source_detail",
    }


def test_llm_failure_preserves_exact_deterministic_result(tmp_path: Path) -> None:
    collection_db = _collection_db(tmp_path)

    deterministic = extract_investment_candidates(collection_db, "demo")
    degraded = extract_investment_candidates(
        collection_db,
        "demo",
        llm_client=_FailingExtractionClient(),
    )

    assert degraded == deterministic


def test_invalid_path_and_dataset_id_are_rejected(tmp_path: Path) -> None:
    missing = tmp_path / "missing.sqlite3"
    try:
        extract_investment_candidates(missing, "demo")
    except FileNotFoundError as exc:
        assert exc.filename == str(missing)
    else:
        raise AssertionError("missing database must not be created")

    collection_db = _collection_db(tmp_path)
    try:
        extract_investment_candidates(collection_db, "")
    except ValueError as exc:
        assert str(exc) == "dataset_id is required"
    else:
        raise AssertionError("empty dataset_id must be rejected")


def test_extraction_summary_only_completes_after_all_five_categories() -> None:
    partial = investment_extraction_summary(
        [
            {
                "category": "valuation_assumption",
                "status": "verified",
                "metadata": {"extraction_method": "valuation_model_deterministic"},
            }
        ],
        raw_candidate_count=17,
    )

    assert partial["status"] == "partial"
    assert partial["recognized_category_count"] == 1
    assert partial["raw_candidate_count"] == 17
    assert set(partial["missing_categories"]) == {
        "investment_logic",
        "financial_metric",
        "risk",
        "invalidation_condition",
    }

    completed = investment_extraction_summary(
        [
            {"category": category, "status": "pending_confirmation", "metadata": {}}
            for category in (
                "investment_logic",
                "financial_metric",
                "valuation_assumption",
                "risk",
                "invalidation_condition",
            )
        ]
    )
    assert completed["status"] == "completed"
    assert completed["recognized_category_count"] == 5
