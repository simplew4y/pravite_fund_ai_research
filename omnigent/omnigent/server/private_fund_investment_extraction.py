"""Evidence-grounded candidate extraction for pre/post-investment tracking.

This module is intentionally read-only.  It projects the existing collection
database into a small candidate contract that a later domain service can ask a
user to confirm. Deterministic extraction is always available; an optional LLM
Agent may add candidates, but only from evidence opened through scoped read-only
tools (or from a bounded evidence packet when tool calling is unavailable).

The extractor never treats a candidate as confirmed and deliberately excludes
portfolio-entry fields such as purchase cost and invested amount.  Those values
must come from explicit user input rather than research documents.
"""

from __future__ import annotations

import errno
import hashlib
import json
import logging
import math
import re
import sqlite3
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol

from omnigent.server import private_fund_investment_agent

_LOGGER = logging.getLogger(__name__)

_CANDIDATE_STATUS = "pending_confirmation"
_ALLOWED_CATEGORIES = frozenset(
    {
        "financial_metric",
        "risk",
        "investment_logic",
        "valuation_assumption",
        "invalidation_condition",
    }
)
_CATEGORY_ORDER = {
    "investment_logic": 0,
    "financial_metric": 1,
    "valuation_assumption": 2,
    "risk": 3,
    "invalidation_condition": 4,
}
_MAX_SOURCE_TEXT = 4_000
_MAX_LLM_PROMPT_CHARS = 80_000
_MAX_LLM_EVIDENCE_UNITS = 160
_MAX_CELL_EVIDENCE_UNITS = 10_000
_MAX_AGENT_ROUNDS = 20
_MAX_AGENT_RESEARCH_ROUNDS = 12
_MAX_AGENT_TOOL_CALLS = 80
_AGENT_REQUIRED_SEARCH_CATEGORIES = frozenset(_CATEGORY_ORDER)

_PROHIBITED_FIELD_TERMS = (
    "买入成本",
    "持仓成本",
    "成本价",
    "买入价",
    "建仓价格",
    "投入金额",
    "投资金额",
    "买入金额",
    "建仓金额",
    "持仓金额",
    "购入金额",
    "purchase cost",
    "cost basis",
    "entry price",
    "entry cost",
    "invested amount",
    "investment amount",
    "position cost",
)

_INVALIDATION_TERMS = (
    "逻辑失效",
    "失效条件",
    "投资逻辑不再成立",
    "投资假设不再成立",
    "核心假设不再成立",
    "结束跟踪条件",
    "thesis invalid",
    "invalidate the thesis",
    "invalidation condition",
    "thesis no longer holds",
)
_RISK_TERMS = (
    "风险",
    "不及预期",
    "低于预期",
    "下滑",
    "恶化",
    "减值",
    "违约",
    "延期",
    "延迟",
    "监管处罚",
    "竞争加剧",
    "原材料上涨",
    "成本压力",
    "毛利率承压",
    "现金流承压",
    "uncertainty",
    "risk",
    "below expectations",
    "decline",
    "deterioration",
    "impairment",
    "default",
    "delay",
    "margin pressure",
)
_INVESTMENT_LOGIC_TERMS = (
    "投资逻辑",
    "核心逻辑",
    "核心看点",
    "看好",
    "受益于",
    "竞争优势",
    "护城河",
    "成长驱动",
    "增长驱动",
    "份额提升",
    "长期增长",
    "investment thesis",
    "key thesis",
    "we believe",
    "benefit from",
    "competitive advantage",
    "growth driver",
)
_VALUATION_TERMS = (
    "估值假设",
    "估值模型采用",
    "目标价",
    "目标价格",
    "目标股价",
    "合理价值",
    "折现率",
    "永续增长",
    "无风险利率",
    "风险溢价",
    "目标估值倍数",
    "市盈率假设",
    "市净率假设",
    "wacc",
    "terminal growth",
    "risk-free rate",
    "risk free rate",
    "discount rate",
    "valuation assumption",
    "target price",
    "price target",
    "fair value",
    "target multiple",
    "ev/ebitda",
)

_FINANCIAL_METRIC_ALIASES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("adjusted_net_profit", ("扣非归母净利润", "扣非净利润", "adjusted net profit")),
    (
        "revenue_growth",
        ("营业收入同比增长率", "营收同比增长率", "营收增速", "revenue growth", "sales growth"),
    ),
    (
        "net_profit_growth",
        ("净利润同比增长率", "净利润增速", "net profit growth", "net income growth"),
    ),
    ("ebitda_margin", ("ebitda margin", "息税折旧摊销前利润率")),
    ("operating_margin", ("营业利润率", "operating margin", "ebit margin")),
    ("debt_to_assets", ("资产负债率", "debt asset ratio", "debt-to-assets")),
    ("net_debt", ("净负债", "net debt")),
    (
        "attributable_net_profit",
        ("归属于母公司股东的净利润", "归母净利润", "attributable net profit"),
    ),
    ("net_profit", ("净利润", "net profit", "net income")),
    ("gross_margin", ("销售毛利率", "综合毛利率", "毛利率", "gross margin")),
    ("gross_profit", ("毛利润", "毛利额", "gross profit")),
    (
        "revenue",
        ("营业总收入", "营业收入", "营收", "revenue", "net sales", "total sales", "sales revenue"),
    ),
    ("ebitda", ("ebitda",)),
    ("operating_profit", ("营业利润", "operating profit", "ebit")),
    ("operating_cash_flow", ("经营活动现金流", "经营现金流", "operating cash flow")),
    ("free_cash_flow", ("自由现金流", "free cash flow", "fcf")),
    ("eps", ("每股收益", "earnings per share", "eps")),
    ("roe", ("净资产收益率", "return on equity", "roe")),
    ("debt", ("有息负债", "总负债", "debt")),
    ("cash", ("货币资金", "现金及现金等价物", "cash and cash equivalents")),
    ("accounts_receivable", ("应收账款", "accounts receivable")),
    ("accounts_payable", ("应付账款", "accounts payable")),
    ("inventory", ("存货", "inventory")),
    ("capital_expenditure", ("资本开支", "资本性支出", "capital expenditure", "capex")),
)

_VALUATION_FIELD_ALIASES: tuple[tuple[str, tuple[str, ...]], ...] = (
    (
        "target_price",
        (
            "目标价",
            "目标价格",
            "目标股价",
            "合理价值",
            "target price",
            "price target",
            "fair value",
        ),
    ),
    ("wacc", ("wacc", "加权平均资本成本")),
    ("terminal_growth", ("永续增长率", "永续增长", "terminal growth")),
    ("discount_rate", ("折现率", "discount rate")),
    ("risk_free_rate", ("无风险利率", "risk-free rate", "risk free rate")),
    ("beta", ("beta", "贝塔")),
    ("equity_risk_premium", ("股权风险溢价", "风险溢价", "equity risk premium")),
    ("target_pe", ("目标市盈率", "市盈率假设", "target pe", "target p/e")),
    ("target_pb", ("目标市净率", "市净率假设", "target pb", "target p/b")),
    ("target_ev_ebitda", ("目标ev/ebitda", "ev/ebitda", "target ev/ebitda")),
)

_FINANCIAL_FIELD_DISPLAY_NAMES = {
    "adjusted_net_profit": "扣非净利润",
    "attributable_net_profit": "归母净利润",
    "net_profit": "净利润",
    "revenue_growth": "营业收入增长率",
    "net_profit_growth": "净利润增长率",
    "gross_margin": "毛利率",
    "gross_profit": "毛利润",
    "revenue": "营业收入",
    "ebitda": "息税折旧摊销前利润",
    "ebitda_margin": "息税折旧摊销前利润率",
    "operating_profit": "营业利润",
    "operating_margin": "营业利润率",
    "operating_cash_flow": "经营活动现金流",
    "free_cash_flow": "自由现金流",
    "eps": "每股收益",
    "roe": "净资产收益率",
    "debt": "有息负债",
    "debt_to_assets": "资产负债率",
    "net_debt": "净负债",
    "cash": "货币资金",
    "accounts_receivable": "应收账款",
    "accounts_payable": "应付账款",
    "inventory": "存货",
    "capital_expenditure": "资本开支",
}
_VALUATION_FIELD_DISPLAY_NAMES = {
    "target_price": "目标价",
    "wacc": "加权平均资本成本",
    "terminal_growth": "永续增长率",
    "discount_rate": "折现率",
    "risk_free_rate": "无风险利率",
    "beta": "贝塔系数",
    "equity_risk_premium": "股权风险溢价",
    "target_pe": "目标市盈率",
    "target_pb": "目标市净率",
    "target_ev_ebitda": "目标企业价值倍数",
}
_FINANCIAL_DISPLAY_RULES: tuple[tuple[tuple[str, ...], str], ...] = (
    (("% difference", "percentage difference"), "百分比差异"),
    (("% impact", "percentage impact"), "百分比影响"),
    (("sales tax",), "销售税金及附加"),
    (("revenue growth", "sales growth"), "营业收入增长率"),
    (("net profit growth", "net income growth"), "净利润增长率"),
    (("gross margin",), "毛利率"),
    (("gross profit",), "毛利润"),
    (("recurring net profit", "adjusted net profit"), "扣非净利润"),
    (("attributable net profit", "net profit attributable"), "归母净利润"),
    (("net profit", "net income"), "净利润"),
    (("ebitda margin", "adj_ebitda_margin"), "息税折旧摊销前利润率"),
    (("ebitda",), "息税折旧摊销前利润"),
    (("ebit margin",), "营业利润率"),
    (("operating profit", "ebit"), "营业利润"),
    (("operating cash flow",), "经营活动现金流"),
    (("free cash flow", "fcf"), "自由现金流"),
    (("basic eps", "diluted eps", "cons_eps", "wind eps", "daiwa eps"), "每股收益"),
    (("return on equity", "roe"), "净资产收益率"),
    (("cash and cash equivalents (begin",), "期初现金及现金等价物"),
    (("cash and cash equivalents (end",), "期末现金及现金等价物"),
    (("cash and cash equivalents",), "现金及现金等价物"),
    (("accounts payable", "accts_pay"), "应付账款"),
    (("accounts receivable", "accts_rec"), "应收账款"),
    (("acc_rec_to",), "应收账款周转率"),
    (("acc_depr", "accumulated depreciation"), "累计折旧"),
    (("debt asset ratio",), "资产负债率"),
    (("cost of debt",), "债务融资成本"),
    (("debt beta",), "债务贝塔系数"),
    (("debt premium",), "债务风险溢价"),
    (("net debt",), "净负债"),
    (("interest-bearing debt",), "有息负债"),
    (("average debt",), "平均负债"),
    (("boy debt",), "期初负债"),
    (("eoy debt",), "期末负债"),
    (("revenue", "sales_ind"), "营业收入"),
)

_LOW_SIGNAL_FINANCIAL_NAME_TERMS = (
    "all figures in",
    "months to 31",
    "worst, 5=best",
    "check (",
    " difference",
    "% impact",
    "sensitive to",
    " contribution",
    " breakdown",
    "cumulative npv",
    "estimated terminal",
    "proceeds from",
    "gain/loss on sales",
    "sales volume",
    "inverter sales",
    "tax and surcharges",
    "(rhs)",
    "(lhs)",
    "/interest expense",
    "/interest-bearing debt",
)

_NUMBER_WITH_UNIT = re.compile(
    r"(?<![A-Za-z0-9_.])(-?\d+(?:\.\d+)?)\s*"
    r"(%|％|pct|bps|基点|倍|x|亿元|万元|港元|港币|美元|人民币|元|cny|hkd|usd)"
    r"(?![A-Za-z0-9_])",
    flags=re.IGNORECASE,
)
_QUOTED_NUMBER = re.compile(
    r"(?<![\w.])[-+]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?(?:[eE][-+]?\d+)?"
)
_SENTENCE_SPLIT = re.compile(r"(?<=[。！？!?；;])|\n+")
_MACHINE_KEY = re.compile(r"^[a-z][a-z0-9_.-]{0,159}$")


class InvestmentExtractionClient(Protocol):
    """Minimal interface for optional evidence-constrained LLM extraction."""

    def chat(
        self,
        messages: list[dict[str, str]],
        *,
        max_tokens: int | None = None,
        temperature: float | None = None,
    ) -> str: ...


class InvestmentExtractionAgentClient(InvestmentExtractionClient, Protocol):
    """Optional function-calling extension used by the extraction Agent."""

    def chat_with_tools(
        self,
        messages: list[dict[str, Any]],
        *,
        tools: list[dict[str, Any]],
        tool_choice: str | dict[str, Any] = "auto",
        max_tokens: int | None = None,
        temperature: float | None = None,
    ) -> dict[str, Any]: ...


@dataclass(frozen=True)
class _EvidenceUnit:
    evidence_id: str
    evidence_type: str
    document_id: str
    document_name: str
    source_text: str
    page_number: int | None = None
    page_end: int | None = None
    sheet_name: str = ""
    cell_ref: str = ""
    source_ref: str = ""
    content_type: str = ""
    document_date: str = ""
    metadata: dict[str, Any] = field(default_factory=dict)

    def payload(self, *, source_text: str | None = None) -> dict[str, Any]:
        return {
            "evidence_id": self.evidence_id,
            "evidence_type": self.evidence_type,
            "document_id": self.document_id,
            "document_name": self.document_name,
            "page_number": self.page_number,
            "page_end": self.page_end,
            "sheet_name": self.sheet_name,
            "cell_ref": self.cell_ref,
            "source_ref": self.source_ref,
            "source_text": _clip(source_text if source_text is not None else self.source_text),
        }


def _clip(value: Any, limit: int = _MAX_SOURCE_TEXT) -> str:
    text = unicodedata.normalize("NFKC", str(value or "")).strip()
    return text if len(text) <= limit else text[: limit - 1] + "…"


def _normalize(value: Any) -> str:
    text = unicodedata.normalize("NFKC", str(value or "")).casefold()
    return re.sub(r"\s+", " ", text).strip()


def _compact(value: Any) -> str:
    return re.sub(r"[^a-z0-9\u3400-\u9fff]+", "", _normalize(value))


def _digest(*parts: Any, length: int = 18) -> str:
    raw = "\0".join(str(part or "") for part in parts)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:length]


def _decode_json(value: Any, default: Any) -> Any:
    if value in (None, ""):
        return default
    try:
        decoded = json.loads(str(value))
    except (TypeError, ValueError, json.JSONDecodeError):
        return default
    return decoded


def _finite_number(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    number = float(value)
    return number if math.isfinite(number) else None


def _confidence(value: Any, default: float) -> float:
    number = _finite_number(value)
    return default if number is None else max(0.0, min(number, 1.0))


def _contains_prohibited_field(*values: Any) -> bool:
    haystack = _normalize(" ".join(str(value or "") for value in values))
    return any(term in haystack for term in _PROHIBITED_FIELD_TERMS)


def _table_exists(conn: sqlite3.Connection, table_name: str) -> bool:
    return (
        conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table_name,)
        ).fetchone()
        is not None
    )


def _columns(conn: sqlite3.Connection, table_name: str) -> set[str]:
    if not _table_exists(conn, table_name):
        return set()
    return {str(row[1]) for row in conn.execute(f"PRAGMA table_info({table_name})")}


def _projection(columns: set[str], names: tuple[str, ...]) -> str:
    return ", ".join(name if name in columns else f"NULL AS {name}" for name in names)


def _chunks(values: list[str], size: int = 500) -> list[list[str]]:
    return [values[index : index + size] for index in range(0, len(values), size)]


def _selected_documents(
    conn: sqlite3.Connection,
    dataset_id: str,
    document_ids: list[str] | None,
) -> list[dict[str, Any]]:
    columns = _columns(conn, "documents")
    if not columns or "doc_id" not in columns or "dataset_id" not in columns:
        return []
    fields = (
        "doc_id",
        "dataset_id",
        "original_filename",
        "document_date",
        "doc_type",
        "doc_subtype",
        "company_name",
        "company_ticker",
        "is_current",
        "lifecycle_state",
        "status",
        "deleted_at",
    )
    predicates = ["dataset_id=?"]
    params: list[Any] = [dataset_id]
    if document_ids is not None:
        selected = list(
            dict.fromkeys(str(item).strip() for item in document_ids if str(item).strip())
        )
        if not selected:
            return []
        placeholders = ",".join("?" for _ in selected)
        predicates.append(f"doc_id IN ({placeholders})")
        params.extend(selected)
    else:
        if "is_current" in columns:
            predicates.append("COALESCE(is_current,1)=1")
        if "lifecycle_state" in columns:
            predicates.append("COALESCE(lifecycle_state,'active')='active'")
        if "status" in columns:
            predicates.append("status='indexed'")
        if "deleted_at" in columns:
            predicates.append("deleted_at IS NULL")
    rows = conn.execute(
        f"SELECT {_projection(columns, fields)} FROM documents "
        f"WHERE {' AND '.join(predicates)} ORDER BY doc_id",
        params,
    ).fetchall()
    return [dict(row) for row in rows]


def _page_from_location(row: sqlite3.Row | dict[str, Any] | None) -> tuple[int | None, int | None]:
    if row is None:
        return None, None
    page_start = row["page_start"]
    page_end = row["page_end"]
    if page_start is None:
        page_numbers = _decode_json(row["page_numbers_json"], [])
        if isinstance(page_numbers, list):
            valid_pages = [int(item) for item in page_numbers if isinstance(item, int)]
            if valid_pages:
                page_start = min(valid_pages)
                page_end = max(valid_pages)
    return (
        int(page_start) if isinstance(page_start, int) else None,
        int(page_end) if isinstance(page_end, int) else None,
    )


def _load_chunk_units(
    conn: sqlite3.Connection,
    documents: dict[str, dict[str, Any]],
) -> list[_EvidenceUnit]:
    chunk_columns = _columns(conn, "chunks")
    if (
        not documents
        or not chunk_columns
        or not {"chunk_id", "doc_id", "content"} <= chunk_columns
    ):
        return []
    location_columns = _columns(conn, "chunk_locations")
    units: list[_EvidenceUnit] = []
    for doc_id_batch in _chunks(sorted(documents)):
        placeholders = ",".join("?" for _ in doc_id_batch)
        chunk_fields = (
            "chunk_id",
            "doc_id",
            "chunk_index",
            "content",
            "content_type",
            "title_path",
            "source_ref",
            "metadata_json",
        )
        chunk_rows = conn.execute(
            f"SELECT {_projection(chunk_columns, chunk_fields)} "
            f"FROM chunks WHERE doc_id IN ({placeholders}) "
            "ORDER BY doc_id, COALESCE(chunk_index,0), chunk_id",
            doc_id_batch,
        ).fetchall()
        location_by_chunk: dict[str, sqlite3.Row] = {}
        if chunk_rows and location_columns and "chunk_id" in location_columns:
            chunk_ids = [str(row["chunk_id"]) for row in chunk_rows]
            for chunk_id_batch in _chunks(chunk_ids):
                location_placeholders = ",".join("?" for _ in chunk_id_batch)
                fields = (
                    "chunk_id",
                    "location_index",
                    "page_start",
                    "page_end",
                    "page_numbers_json",
                    "sheet_name",
                    "cell_range",
                    "display_text",
                    "heading_path",
                )
                location_rows = conn.execute(
                    f"SELECT {_projection(location_columns, fields)} FROM chunk_locations "
                    f"WHERE chunk_id IN ({location_placeholders}) "
                    "ORDER BY chunk_id, COALESCE(location_index,0)",
                    chunk_id_batch,
                ).fetchall()
                for location in location_rows:
                    location_by_chunk.setdefault(str(location["chunk_id"]), location)
        for row in chunk_rows:
            doc_id = str(row["doc_id"])
            document = documents[doc_id]
            location = location_by_chunk.get(str(row["chunk_id"]))
            page_number, page_end = _page_from_location(location)
            metadata = _decode_json(row["metadata_json"], {})
            if not isinstance(metadata, dict):
                metadata = {}
            metadata["title_path"] = str(row["title_path"] or "")
            units.append(
                _EvidenceUnit(
                    evidence_id=f"chunk:{row['chunk_id']}",
                    evidence_type="chunk",
                    document_id=doc_id,
                    document_name=str(document.get("original_filename") or ""),
                    source_text=_clip(row["content"]),
                    page_number=page_number,
                    page_end=page_end,
                    sheet_name=str(location["sheet_name"] or "") if location else "",
                    cell_ref=str(location["cell_range"] or "") if location else "",
                    source_ref=str(
                        row["source_ref"] or (location["display_text"] if location else "") or ""
                    ),
                    content_type=str(row["content_type"] or ""),
                    document_date=str(document.get("document_date") or ""),
                    metadata=metadata,
                )
            )
    return units


def _cell_source_text(row: sqlite3.Row) -> str:
    labels = [str(row[key] or "").strip() for key in ("row_label", "col_label", "period")]
    labels = [item for item in labels if item]
    value = str(row["display_value"] or row["raw_value"] or row["formula"] or "").strip()
    unit = str(row["unit"] or "").strip()
    return _clip(" | ".join(item for item in [*labels, value, unit] if item))


def _load_excel_units(
    conn: sqlite3.Connection,
    documents: dict[str, dict[str, Any]],
) -> tuple[list[_EvidenceUnit], list[sqlite3.Row], dict[tuple[str, str, str], _EvidenceUnit]]:
    if not documents:
        return [], [], {}
    fact_columns = _columns(conn, "metric_facts")
    cell_columns = _columns(conn, "excel_cells")
    fact_rows: list[sqlite3.Row] = []
    cell_units: list[_EvidenceUnit] = []
    cell_by_location: dict[tuple[str, str, str], _EvidenceUnit] = {}
    for doc_id_batch in _chunks(sorted(documents)):
        placeholders = ",".join("?" for _ in doc_id_batch)
        if fact_columns and {"fact_id", "doc_id", "metric_name"} <= fact_columns:
            fact_fields = (
                "fact_id",
                "doc_id",
                "metric_name",
                "metric_alias",
                "period",
                "value_text",
                "value_numeric",
                "unit",
                "sheet_name",
                "cell_ref",
                "source_range",
                "formula",
                "confidence",
                "fact_status",
                "quality_status",
                "quality_issues_json",
                "metadata_json",
            )
            fact_rows.extend(
                conn.execute(
                    f"SELECT {_projection(fact_columns, fact_fields)} FROM metric_facts "
                    f"WHERE doc_id IN ({placeholders}) "
                    "ORDER BY doc_id, COALESCE(sheet_name,''), COALESCE(cell_ref,''), fact_id",
                    doc_id_batch,
                ).fetchall()
            )
        if cell_columns and {"cell_id", "doc_id", "sheet_name", "cell_ref"} <= cell_columns:
            cell_fields = (
                "cell_id",
                "doc_id",
                "sheet_name",
                "cell_ref",
                "display_value",
                "raw_value",
                "numeric_value",
                "formula",
                "row_label",
                "col_label",
                "period",
                "unit",
                "metadata_json",
            )
            remaining = max(0, _MAX_CELL_EVIDENCE_UNITS - len(cell_units))
            if remaining:
                rows = conn.execute(
                    f"SELECT {_projection(cell_columns, cell_fields)} FROM excel_cells "
                    f"WHERE doc_id IN ({placeholders}) "
                    "ORDER BY doc_id, sheet_name, cell_ref LIMIT ?",
                    [*doc_id_batch, remaining],
                ).fetchall()
                for row in rows:
                    doc_id = str(row["doc_id"])
                    document = documents[doc_id]
                    metadata = _decode_json(row["metadata_json"], {})
                    unit = _EvidenceUnit(
                        evidence_id=f"cell:{row['cell_id']}",
                        evidence_type="cell",
                        document_id=doc_id,
                        document_name=str(document.get("original_filename") or ""),
                        source_text=_cell_source_text(row),
                        sheet_name=str(row["sheet_name"] or ""),
                        cell_ref=str(row["cell_ref"] or ""),
                        source_ref=(
                            f"{row['sheet_name']}!{row['cell_ref']}"
                            if row["sheet_name"] and row["cell_ref"]
                            else ""
                        ),
                        content_type="excel_cell",
                        document_date=str(document.get("document_date") or ""),
                        metadata=metadata if isinstance(metadata, dict) else {},
                    )
                    cell_units.append(unit)
                    cell_by_location[(doc_id, unit.sheet_name, unit.cell_ref)] = unit
    return cell_units, fact_rows, cell_by_location


def _fact_unit(row: sqlite3.Row, document: dict[str, Any]) -> _EvidenceUnit:
    fact_value = row["value_text"]
    if fact_value in (None, ""):
        fact_value = row["value_numeric"]
    source_text = " | ".join(
        value
        for value in (
            str(row["metric_name"] or "").strip(),
            str(row["period"] or "").strip(),
            str(fact_value if fact_value is not None else "").strip(),
            str(row["unit"] or "").strip(),
        )
        if value
    )
    metadata = _decode_json(row["metadata_json"], {})
    return _EvidenceUnit(
        evidence_id=f"fact:{row['fact_id']}",
        evidence_type="fact",
        document_id=str(row["doc_id"]),
        document_name=str(document.get("original_filename") or ""),
        source_text=_clip(source_text),
        sheet_name=str(row["sheet_name"] or ""),
        cell_ref=str(row["cell_ref"] or ""),
        source_ref=str(row["source_range"] or ""),
        content_type="metric_fact",
        document_date=str(document.get("document_date") or ""),
        metadata=metadata if isinstance(metadata, dict) else {},
    )


def _normalize_report_period(value: Any) -> str:
    text = unicodedata.normalize("NFKC", str(value or "")).upper().strip()
    if not text:
        return ""
    text = re.sub(r"\s+", "", text)
    match = re.fullmatch(r"(?:FY)?(20\d{2})(E|A)?", text)
    if match:
        return f"{match.group(1)}{match.group(2) or ''}"
    match = re.fullmatch(r"(20\d{2})[-/]?Q([1-4])", text)
    if match:
        return f"{match.group(1)}Q{match.group(2)}"
    match = re.fullmatch(r"Q([1-4])[-/]?(20\d{2})", text)
    if match:
        return f"{match.group(2)}Q{match.group(1)}"
    match = re.fullmatch(r"([1-4])Q[-/]?(\d{2}|20\d{2})", text)
    if match:
        year = match.group(2)
        year = f"20{year}" if len(year) == 2 else year
        return f"{year}Q{match.group(1)}"
    match = re.fullmatch(r"(20\d{2})年(?:第?([1-4])季度|([1-4])Q)?", text)
    if match:
        quarter = match.group(2) or match.group(3)
        return f"{match.group(1)}Q{quarter}" if quarter else match.group(1)
    if re.fullmatch(r"20\d{2}-\d{2}-\d{2}", text):
        return text
    return _clip(value, 40)


def _period_from_text(value: str) -> str:
    text = unicodedata.normalize("NFKC", value).upper()
    patterns = (
        r"(?<!\d)(20\d{2})[-/]?Q([1-4])(?!\d)",
        r"(?<!\d)Q([1-4])[-/]?(20\d{2})(?!\d)",
        r"(?<!\d)([1-4])Q[-/]?(\d{2}|20\d{2})(?!\d)",
        r"(?<!\d)(20\d{2})年(?:第?([1-4])季度)?",
        r"(?<!\d)(20\d{2})(E|A)(?!\w)",
    )
    for pattern in patterns:
        match = re.search(pattern, text)
        if not match:
            continue
        groups = match.groups()
        if pattern.startswith(r"(?<!\d)Q"):
            return f"{groups[1]}Q{groups[0]}"
        if pattern.startswith(r"(?<!\d)([1-4])Q"):
            year = groups[1]
            year = f"20{year}" if len(year) == 2 else year
            return f"{year}Q{groups[0]}"
        if "年" in pattern:
            return f"{groups[0]}Q{groups[1]}" if groups[1] else groups[0]
        if groups[1] in {"E", "A"}:
            return f"{groups[0]}{groups[1]}"
        return f"{groups[0]}Q{groups[1]}"
    return ""


def _normalize_unit_currency(unit: Any, currency: Any = "") -> tuple[str, str]:
    raw = unicodedata.normalize("NFKC", str(unit or "")).strip()
    compact = re.sub(r"\s+", "", raw).casefold()
    explicit_currency = unicodedata.normalize("NFKC", str(currency or "")).upper().strip()
    canonical_currency = (
        explicit_currency if explicit_currency in {"CNY", "USD", "HKD", "EUR"} else ""
    )
    if not canonical_currency:
        if any(token in compact for token in ("hkd", "hk$", "港元", "港币")):
            canonical_currency = "HKD"
        elif any(token in compact for token in ("usd", "us$", "美元")):
            canonical_currency = "USD"
        elif any(token in compact for token in ("eur", "欧元")):
            canonical_currency = "EUR"
        elif any(token in compact for token in ("cny", "rmb", "人民币", "亿元", "万元", "元")):
            canonical_currency = "CNY"
    if compact in {"%", "pct", "percent", "percentage", "百分比"}:
        return "%", canonical_currency
    if compact in {"bps", "bp", "基点"}:
        return "bps", canonical_currency
    if compact in {"x", "倍", "multiple", "times"}:
        return "x", canonical_currency
    if canonical_currency and (
        re.search(r"(?:/|per)share", compact)
        or any(token in compact for token in ("每股", "元/股", "元股"))
    ):
        return f"{canonical_currency}/share", canonical_currency
    if re.fullmatch(r"(?:cny|rmb|usd|hkd|eur)(?:m|mn|mm|million)", compact):
        return "million", canonical_currency
    if re.fullmatch(r"(?:cny|rmb|usd|hkd|eur)(?:b|bn|billion)", compact):
        return "billion", canonical_currency
    return _clip(raw, 40), canonical_currency


def _localized_field_name(category: str, field_key: str, source_name: Any) -> str:
    source = _clip(source_name, 240)
    normalized_source = _normalize(source)
    if category == "financial_metric":
        for terms, display_name in _FINANCIAL_DISPLAY_RULES:
            if any(term in normalized_source for term in terms):
                return display_name
        suffix = field_key.removeprefix("financial_metric.")
        if suffix in _FINANCIAL_FIELD_DISPLAY_NAMES:
            return _FINANCIAL_FIELD_DISPLAY_NAMES[suffix]
        if re.search(r"[\u3400-\u9fff]", source) and not re.search(r"[A-Za-z]", source):
            return source
        if normalized_source == "%":
            return "百分比"
        return "其他财务指标"
    if category == "valuation_assumption":
        suffix = field_key.removeprefix("valuation_assumption.")
        return _VALUATION_FIELD_DISPLAY_NAMES.get(suffix, "估值假设")
    return {
        "investment_logic": "投资逻辑",
        "risk": "风险点",
        "invalidation_condition": "逻辑失效条件",
    }.get(category, source or "待确认字段")


def _is_meaningful_financial_field(
    metric_name: str,
    field_key: str,
    display_name: str,
) -> bool:
    source = unicodedata.normalize("NFKC", metric_name).strip()
    normalized = _normalize(source)
    if display_name == "其他财务指标":
        return False
    if not source or re.fullmatch(r"[-–—_%\s]+", source):
        return False
    if re.fullmatch(r"(?:19|20)\d{2}(?:-\d{2}-\d{2}t\d{2}:\d{2}:\d{2})?", normalized):
        return False
    if re.fullmatch(r"\d{1,2}q(?:\d{2,4})?", normalized):
        return False
    if re.fullmatch(r"(?:19|20)\d{2}\s+earnings", normalized):
        return False
    if "_" in source and re.fullmatch(r"[A-Z][A-Z0-9_]+", source):
        return False
    if any(term in normalized for term in _LOW_SIGNAL_FINANCIAL_NAME_TERMS):
        return False
    if ".custom." in field_key:
        return bool(re.search(r"[\u3400-\u9fff]", source)) and not bool(
            re.search(r"[A-Za-z]", source)
        )
    if not re.search(r"[\u3400-\u9fff]", source):
        suffix = field_key.removeprefix("financial_metric.")
        return display_name == _FINANCIAL_FIELD_DISPLAY_NAMES.get(suffix)
    return True


def _metric_key(metric_name: str) -> str:
    normalized = _compact(metric_name)
    for key, aliases in _FINANCIAL_METRIC_ALIASES:
        if any(_compact(alias) in normalized for alias in aliases):
            return f"financial_metric.{key}"
    return f"financial_metric.custom.{_digest(normalized or metric_name)}"


def _valuation_key(value: str) -> str:
    normalized = _compact(value)
    for key, aliases in _VALUATION_FIELD_ALIASES:
        if any(_compact(alias) in normalized for alias in aliases):
            return f"valuation_assumption.{key}"
    return f"valuation_assumption.custom.{_digest(normalized or value)}"


def _narrative_key(category: str, value: str) -> str:
    if category == "valuation_assumption":
        return _valuation_key(value)
    canonical = _normalize(value)
    canonical = re.sub(r"20\d{2}(?:[-/.年]\d{1,2})?", " ", canonical)
    canonical = re.sub(r"-?\d+(?:\.\d+)?\s*(?:%|％|pct|bps|基点|倍|x)?", " ", canonical)
    canonical = re.sub(r"[^a-z0-9\u3400-\u9fff]+", " ", canonical)
    canonical = re.sub(r"\s+", " ", canonical).strip()
    return f"{category}.statement.{_digest(canonical or value)}"


def _financial_candidates(
    fact_rows: list[sqlite3.Row],
    documents: dict[str, dict[str, Any]],
    cell_by_location: dict[tuple[str, str, str], _EvidenceUnit],
) -> tuple[list[dict[str, Any]], list[_EvidenceUnit]]:
    candidates: list[dict[str, Any]] = []
    fact_units: list[_EvidenceUnit] = []
    for row in fact_rows:
        metric_name = _clip(row["metric_name"], 240)
        if not metric_name or _contains_prohibited_field(metric_name, row["metric_alias"]):
            continue
        quality_status = str(row["quality_status"] or "review_required")
        if quality_status == "rejected":
            continue
        document = documents.get(str(row["doc_id"]))
        if document is None:
            continue
        fact_unit = _fact_unit(row, document)
        numeric = _finite_number(row["value_numeric"])
        raw_value_text = _clip(row["value_text"], 500)
        if numeric is None and not raw_value_text:
            continue
        metadata = _decode_json(row["metadata_json"], {})
        if not isinstance(metadata, dict):
            metadata = {}
        unit, currency = _normalize_unit_currency(
            row["unit"], metadata.get("currency") or metadata.get("currency_code")
        )
        evidence = [fact_unit.payload()]
        cell_unit = cell_by_location.get(
            (fact_unit.document_id, fact_unit.sheet_name, fact_unit.cell_ref)
        )
        if cell_unit is not None:
            evidence.append(cell_unit.payload())
        fact_confidence = _confidence(row["confidence"], 0.55)
        if quality_status != "candidate_complete":
            fact_confidence = min(fact_confidence, 0.69)
        field_key = _metric_key(metric_name)
        field_name = _localized_field_name("financial_metric", field_key, metric_name)
        if not _is_meaningful_financial_field(metric_name, field_key, field_name):
            continue
        fact_units.append(fact_unit)
        candidates.append(
            {
                "category": "financial_metric",
                "field_key": field_key,
                "field_name": field_name,
                "value_type": "number" if numeric is not None else "text",
                "value_numeric": numeric,
                "value_text": raw_value_text,
                "unit": unit,
                "currency": currency,
                "report_period": _normalize_report_period(row["period"]),
                "scope": _clip(metadata.get("scope"), 80),
                "status": _CANDIDATE_STATUS,
                "confidence": fact_confidence,
                "evidence": evidence,
                "metadata": {
                    "extraction_method": "metric_fact",
                    "fact_id": str(row["fact_id"]),
                    "fact_status": str(row["fact_status"] or "candidate"),
                    "source_quality_status": quality_status,
                    "quality_issues": _decode_json(row["quality_issues_json"], []),
                    "raw_unit": str(row["unit"] or ""),
                    "source_field_name": metric_name,
                    "numeric_scale": "source_value_preserved",
                },
            }
        )
    return candidates, fact_units


def _narrative_category(sentence: str, title_path: str) -> str:
    context = _normalize(f"{title_path} {sentence}")
    if any(term in context for term in _INVALIDATION_TERMS):
        return "invalidation_condition"
    if any(term in context for term in _RISK_TERMS):
        return "risk"
    if any(term in context for term in _VALUATION_TERMS):
        return "valuation_assumption"
    if any(term in context for term in _INVESTMENT_LOGIC_TERMS):
        return "investment_logic"
    return ""


def _narrative_value(category: str, sentence: str) -> tuple[str, float | None, str, str, str]:
    if category != "valuation_assumption":
        return "text", None, sentence, "", ""
    matches = list(_NUMBER_WITH_UNIT.finditer(sentence))
    if len(matches) != 1:
        return "text", None, sentence, "", ""
    number = _finite_number(float(matches[0].group(1)))
    unit, currency = _normalize_unit_currency(matches[0].group(2))
    return "number", number, matches[0].group(0), unit, currency


def _heuristic_narrative_candidates(units: list[_EvidenceUnit]) -> list[dict[str, Any]]:
    candidates: list[dict[str, Any]] = []
    for unit in units:
        if unit.evidence_type != "chunk" or unit.content_type.startswith("excel_"):
            continue
        title_path = str(unit.metadata.get("title_path") or "")
        for raw_sentence in _SENTENCE_SPLIT.split(unit.source_text):
            sentence = _clip(raw_sentence.strip(" \t-•*#"), 800)
            if len(sentence) < 8 or _contains_prohibited_field(sentence, title_path):
                continue
            category = _narrative_category(sentence, title_path)
            if not category:
                continue
            value_type, value_numeric, value_text, unit_name, currency = _narrative_value(
                category, sentence
            )
            field_key = _narrative_key(category, sentence)
            field_name = _localized_field_name(
                category,
                field_key,
                {
                    "risk": "风险点",
                    "investment_logic": "投资逻辑",
                    "valuation_assumption": "估值假设",
                    "invalidation_condition": "逻辑失效条件",
                }[category],
            )
            candidates.append(
                {
                    "category": category,
                    "field_key": field_key,
                    "field_name": field_name,
                    "value_type": value_type,
                    "value_numeric": value_numeric,
                    "value_text": value_text,
                    "unit": unit_name,
                    "currency": currency,
                    "report_period": _period_from_text(sentence),
                    "scope": "",
                    "status": _CANDIDATE_STATUS,
                    "confidence": 0.74 if category == "invalidation_condition" else 0.68,
                    "evidence": [unit.payload(source_text=sentence)],
                    "metadata": {
                        "extraction_method": "keyword_sentence",
                        "document_date": unit.document_date,
                    },
                }
            )
    return candidates


_AGENT_CELL_FIELDS = (
    "cell_id",
    "doc_id",
    "sheet_name",
    "cell_ref",
    "row_index",
    "col_index",
    "value_type",
    "display_value",
    "raw_value",
    "numeric_value",
    "formula",
    "cached_value",
    "number_format",
    "row_label",
    "col_label",
    "period",
    "unit",
    "is_formula",
    "formula_type",
    "formula_cache_status",
    "metadata_json",
)


def _agent_search_terms(value: Any) -> list[str]:
    normalized = unicodedata.normalize("NFKC", str(value or "")).casefold()
    terms = [
        item.strip("%_") for item in re.split(r"[\s,，、;；|]+", normalized) if item.strip("%_")
    ]
    return list(dict.fromkeys(item[:80] for item in terms if len(item) >= 2))[:24]


def _agent_evidence_score(unit: _EvidenceUnit, query: str, terms: list[str]) -> float:
    haystack = _normalize(
        " ".join(
            (
                unit.source_text,
                unit.sheet_name,
                unit.cell_ref,
                unit.content_type,
            )
        )
    )
    normalized_query = _normalize(query)
    score = 0.0
    if normalized_query and normalized_query in haystack:
        score += 8.0
    for term in terms:
        normalized_term = _normalize(term)
        if normalized_term and normalized_term in haystack:
            score += 2.0 + min(len(normalized_term), 12) / 6
    if score <= 0:
        return 0.0
    score += {"fact": 2.5, "cell": 1.5, "chunk": 0.5}.get(unit.evidence_type, 0.0)
    return round(score, 3)


def _agent_cell_unit(
    row: sqlite3.Row,
    documents: dict[str, dict[str, Any]],
) -> _EvidenceUnit:
    doc_id = str(row["doc_id"])
    document = documents[doc_id]
    metadata = _decode_json(row["metadata_json"], {})
    return _EvidenceUnit(
        evidence_id=f"cell:{row['cell_id']}",
        evidence_type="cell",
        document_id=doc_id,
        document_name=str(document.get("original_filename") or ""),
        source_text=_cell_source_text(row),
        sheet_name=str(row["sheet_name"] or ""),
        cell_ref=str(row["cell_ref"] or ""),
        source_ref=(
            f"{row['sheet_name']}!{row['cell_ref']}"
            if row["sheet_name"] and row["cell_ref"]
            else ""
        ),
        content_type="excel_cell",
        document_date=str(document.get("document_date") or ""),
        metadata=metadata if isinstance(metadata, dict) else {},
    )


def _agent_cell_detail(row: sqlite3.Row, unit: _EvidenceUnit) -> dict[str, Any]:
    return {
        **unit.payload(),
        "row_index": row["row_index"],
        "col_index": row["col_index"],
        "value_type": row["value_type"],
        "display_value": row["display_value"],
        "raw_value": row["raw_value"],
        "numeric_value": row["numeric_value"],
        "formula": row["formula"],
        "cached_value": row["cached_value"],
        "number_format": row["number_format"],
        "row_label": row["row_label"],
        "col_label": row["col_label"],
        "period": row["period"],
        "unit": row["unit"],
        "formula_type": row["formula_type"],
        "formula_cache_status": row["formula_cache_status"],
    }


class _InvestmentEvidenceToolRuntime:
    """Read-only, dataset-scoped tool executor for one extraction run."""

    def __init__(
        self,
        conn: sqlite3.Connection,
        documents: dict[str, dict[str, Any]],
        chunk_units: list[_EvidenceUnit],
        fact_units: list[_EvidenceUnit],
    ) -> None:
        self.conn = conn
        self.documents = documents
        self.chunk_units = chunk_units
        self.fact_units = fact_units
        self.search_results: dict[str, _EvidenceUnit] = {}
        self.detailed_units: dict[str, _EvidenceUnit] = {}
        self.workbook_overview_called = False
        self.searched_categories: set[str] = set()
        self.sheets_total = 0

    def workbook_overview(self) -> dict[str, Any]:
        self.workbook_overview_called = True
        workbook_columns = _columns(self.conn, "excel_workbooks")
        sheet_columns = _columns(self.conn, "excel_sheets")
        doc_ids = sorted(self.documents)
        if not doc_ids or not sheet_columns or "doc_id" not in sheet_columns:
            return {
                "documents_total": len(doc_ids),
                "workbooks_total": 0,
                "sheets_total": 0,
                "sheets": [],
            }

        workbook_fields = (
            "workbook_id",
            "doc_id",
            "workbook_type",
            "sheet_count",
            "visible_sheet_count",
            "formula_count",
            "non_empty_cell_count",
            "formula_density",
        )
        sheet_fields = (
            "sheet_id",
            "doc_id",
            "sheet_index",
            "sheet_name",
            "sheet_role",
            "sheet_state",
            "used_range",
            "row_count",
            "col_count",
            "non_empty_cell_count",
            "formula_count",
            "formula_density",
            "summary",
        )
        workbooks: list[dict[str, Any]] = []
        sheets: list[dict[str, Any]] = []
        for batch in _chunks(doc_ids):
            placeholders = ",".join("?" for _ in batch)
            if workbook_columns and "doc_id" in workbook_columns:
                rows = self.conn.execute(
                    f"SELECT {_projection(workbook_columns, workbook_fields)} "
                    f"FROM excel_workbooks WHERE doc_id IN ({placeholders}) ORDER BY doc_id",
                    batch,
                ).fetchall()
                for row in rows:
                    item = dict(row)
                    item["document_name"] = str(
                        self.documents[str(row["doc_id"])].get("original_filename") or ""
                    )
                    workbooks.append(item)
            rows = self.conn.execute(
                f"SELECT {_projection(sheet_columns, sheet_fields)} FROM excel_sheets "
                f"WHERE doc_id IN ({placeholders}) "
                "ORDER BY doc_id, COALESCE(sheet_index,0), sheet_name",
                batch,
            ).fetchall()
            for row in rows:
                item = dict(row)
                item["document_name"] = str(
                    self.documents[str(row["doc_id"])].get("original_filename") or ""
                )
                item["summary"] = _clip(item.get("summary"), 800)
                sheets.append(item)
        self.sheets_total = len(sheets)
        return {
            "documents_total": len(doc_ids),
            "workbooks_total": len(workbooks),
            "sheets_total": len(sheets),
            "workbooks": workbooks,
            "sheets": sheets,
            "coverage_contract": (
                "Every listed sheet is in scope. Search relevant sheet names explicitly when "
                "the sheet summary indicates decision-useful content."
            ),
        }

    def _search_cells(
        self,
        terms: list[str],
        sheet_names: list[str],
    ) -> list[_EvidenceUnit]:
        cell_columns = _columns(self.conn, "excel_cells")
        required = {"cell_id", "doc_id", "sheet_name", "cell_ref"}
        if not terms or not required <= cell_columns:
            return []
        searchable = [
            name
            for name in (
                "row_label",
                "col_label",
                "display_value",
                "raw_value",
                "formula",
                "period",
                "unit",
            )
            if name in cell_columns
        ]
        if not searchable:
            return []
        units: list[_EvidenceUnit] = []
        selected_sheets = {item.casefold() for item in sheet_names if item.strip()}
        for batch in _chunks(sorted(self.documents)):
            placeholders = ",".join("?" for _ in batch)
            term_predicates: list[str] = []
            params: list[Any] = [*batch]
            for term in terms:
                clause = " OR ".join(f"COALESCE({name},'') LIKE ?" for name in searchable)
                term_predicates.append(f"({clause})")
                params.extend([f"%{term}%"] * len(searchable))
            sheet_predicate = ""
            if sheet_names:
                sheet_placeholders = ",".join("?" for _ in sheet_names)
                sheet_predicate = f" AND sheet_name IN ({sheet_placeholders})"
                params.extend(sheet_names)
            sql = (
                f"SELECT {_projection(cell_columns, _AGENT_CELL_FIELDS)} FROM excel_cells "
                f"WHERE doc_id IN ({placeholders}) AND ({' OR '.join(term_predicates)})"
                f"{sheet_predicate} "
                "ORDER BY doc_id, sheet_name, COALESCE(row_index,0), COALESCE(col_index,0) "
                "LIMIT 2000"
            )
            for row in self.conn.execute(sql, params).fetchall():
                normalized_sheet = str(row["sheet_name"] or "").casefold()
                if selected_sheets and normalized_sheet not in selected_sheets:
                    continue
                units.append(_agent_cell_unit(row, self.documents))
        return units

    def search(self, payload: dict[str, Any]) -> dict[str, Any]:
        if not self.workbook_overview_called:
            raise ValueError("call private_fund_workbook_overview before searching")
        category = str(payload.get("category") or "").strip()
        if category not in _AGENT_REQUIRED_SEARCH_CATEGORIES:
            raise ValueError("unsupported extraction category")
        query = str(payload.get("query") or "").strip()
        terms = _agent_search_terms(query)
        if not query or not terms:
            raise ValueError("query must contain searchable terms")
        top_k_raw = payload.get("top_k", 12)
        top_k = max(1, min(int(top_k_raw) if top_k_raw is not None else 12, 20))
        raw_sheet_names = payload.get("sheet_names")
        sheet_names = (
            [str(item).strip() for item in raw_sheet_names if str(item).strip()]
            if isinstance(raw_sheet_names, list)
            else []
        )
        selected_sheets = {item.casefold() for item in sheet_names}
        candidates = [*self.chunk_units, *self.fact_units, *self._search_cells(terms, sheet_names)]
        ranked: list[tuple[float, _EvidenceUnit]] = []
        seen: set[str] = set()
        for unit in candidates:
            if unit.evidence_id in seen:
                continue
            seen.add(unit.evidence_id)
            if selected_sheets and unit.sheet_name.casefold() not in selected_sheets:
                continue
            score = _agent_evidence_score(unit, query, terms)
            if score > 0:
                ranked.append((score, unit))
        ranked.sort(
            key=lambda item: (
                -item[0],
                item[1].document_id,
                item[1].sheet_name,
                item[1].evidence_id,
            )
        )
        selected = ranked[:top_k]
        self.searched_categories.add(category)
        for _score, unit in selected:
            self.search_results[unit.evidence_id] = unit
        return {
            "category": category,
            "query": query,
            "result_count": len(selected),
            "evidence": [
                {**unit.payload(), "score": score, "preview_only": True}
                for score, unit in selected
            ],
            "next_step": (
                "Open every decisive evidence_id with private_fund_source_detail before "
                "using it in the final output."
            ),
        }

    def _cell_window(self, unit: _EvidenceUnit, radius: int) -> list[dict[str, Any]]:
        cell_columns = _columns(self.conn, "excel_cells")
        required = {"cell_id", "doc_id", "sheet_name", "cell_ref"}
        if not required <= cell_columns:
            return []
        anchor = self.conn.execute(
            f"SELECT {_projection(cell_columns, _AGENT_CELL_FIELDS)} FROM excel_cells "
            "WHERE doc_id=? AND sheet_name=? AND cell_ref=? LIMIT 1",
            (unit.document_id, unit.sheet_name, unit.cell_ref),
        ).fetchone()
        if anchor is None:
            return []
        row_index = anchor["row_index"]
        col_index = anchor["col_index"]
        if not isinstance(row_index, int) or not isinstance(col_index, int):
            context_unit = _agent_cell_unit(anchor, self.documents)
            self.detailed_units[context_unit.evidence_id] = context_unit
            return [_agent_cell_detail(anchor, context_unit)]
        rows = self.conn.execute(
            f"SELECT {_projection(cell_columns, _AGENT_CELL_FIELDS)} FROM excel_cells "
            "WHERE doc_id=? AND sheet_name=? AND row_index BETWEEN ? AND ? "
            "AND col_index BETWEEN ? AND ? ORDER BY row_index, col_index LIMIT 100",
            (
                unit.document_id,
                unit.sheet_name,
                max(1, row_index - radius),
                row_index + radius,
                max(1, col_index - radius),
                col_index + radius,
            ),
        ).fetchall()
        details: list[dict[str, Any]] = []
        for row in rows:
            context_unit = _agent_cell_unit(row, self.documents)
            self.detailed_units[context_unit.evidence_id] = context_unit
            details.append(_agent_cell_detail(row, context_unit))
        return details

    def source_detail(self, payload: dict[str, Any]) -> dict[str, Any]:
        evidence_id = str(payload.get("evidence_id") or "").strip()
        unit = self.search_results.get(evidence_id)
        if unit is None:
            raise ValueError("evidence_id must come from private_fund_dataset_search")
        radius_raw = payload.get("context_radius", 2)
        radius = max(0, min(int(radius_raw) if radius_raw is not None else 2, 3))
        self.detailed_units[evidence_id] = unit
        excel_window: list[dict[str, Any]] = []
        if unit.evidence_type in {"fact", "cell"} and unit.sheet_name and unit.cell_ref:
            excel_window = self._cell_window(unit, radius)
        return {
            "evidence": unit.payload(),
            "excel_window": excel_window,
            "citation_contract": (
                "Copy evidence_quotes exactly from source_text. Context cells may be cited "
                "using their own evidence_id because this window has opened them."
            ),
        }

    def execute(self, name: str, payload: dict[str, Any]) -> dict[str, Any]:
        if name == "private_fund_workbook_overview":
            return self.workbook_overview()
        if name == "private_fund_dataset_search":
            return self.search(payload)
        if name == "private_fund_source_detail":
            return self.source_detail(payload)
        raise ValueError(f"unsupported tool: {name}")


def _llm_prompt_units(units: list[_EvidenceUnit]) -> list[_EvidenceUnit]:
    priority = {"chunk": 0, "fact": 1, "cell": 2}
    ordered = sorted(
        units,
        key=lambda unit: (
            priority.get(unit.evidence_type, 9),
            unit.document_id,
            unit.evidence_id,
        ),
    )
    selected: list[_EvidenceUnit] = []
    used_chars = 0
    for unit in ordered:
        if len(selected) >= _MAX_LLM_EVIDENCE_UNITS:
            break
        estimated = len(unit.source_text) + 300
        if selected and used_chars + estimated > _MAX_LLM_PROMPT_CHARS:
            continue
        selected.append(unit)
        used_chars += estimated
    return selected


def _llm_messages(units: list[_EvidenceUnit]) -> list[dict[str, str]]:
    evidence = [unit.payload() for unit in units]
    return private_fund_investment_agent.build_extraction_messages(evidence)


def _exact_quote_supported(quote: str, source_text: str) -> bool:
    normalized_quote = re.sub(r"\s+", "", unicodedata.normalize("NFKC", quote))
    normalized_source = re.sub(r"\s+", "", unicodedata.normalize("NFKC", source_text))
    return len(normalized_quote) >= 8 and normalized_quote in normalized_source


def _quoted_number_supported(number: float, quotes: list[str]) -> bool:
    for quote in quotes:
        normalized = unicodedata.normalize("NFKC", quote)
        for match in _QUOTED_NUMBER.finditer(normalized):
            try:
                quoted_number = float(match.group(0).replace(",", ""))
            except ValueError:
                continue
            if math.isclose(quoted_number, number, rel_tol=1e-9, abs_tol=1e-12):
                return True
    return False


def _quoted_unit_supported(unit: str, quotes: list[str]) -> bool:
    normalized = re.sub(
        r"\s+",
        "",
        unicodedata.normalize("NFKC", " ".join(quotes)).casefold(),
    )
    aliases: dict[str, tuple[str, ...]] = {
        "%": ("%", "pct", "percent", "百分比"),
        "bps": ("bps", "bp", "基点"),
        "x": ("倍", "multiple", "times"),
        "million": ("million", "mn", "mm", "百万", "cnym", "usdm", "hkdm", "eurm"),
        "billion": ("billion", "bn", "十亿", "cnyb", "usdb", "hkdb", "eurb"),
        "cny/share": (
            "cny/share",
            "rmb/share",
            "cnyper share",
            "rmbper share",
            "valuepershare(rmb",
            "valuepershare(cny",
            "人民币/股",
            "人民币每股",
            "每股价值(人民币",
        ),
        "hkd/share": (
            "hkd/share",
            "hkdper share",
            "valuepershare(hkd",
            "港元/股",
            "港币/股",
        ),
        "usd/share": (
            "usd/share",
            "usdper share",
            "valuepershare(usd",
            "美元/股",
        ),
    }
    candidates = aliases.get(unit.casefold(), (unit.casefold(),))
    return any(alias and alias in normalized for alias in candidates)


def _validated_llm_candidate(
    raw: Any,
    evidence_by_id: dict[str, _EvidenceUnit],
    *,
    extraction_method: str = "llm_evidence_whitelist",
    extraction_metadata: dict[str, Any] | None = None,
) -> dict[str, Any] | None:
    if not isinstance(raw, dict):
        return None
    category = str(raw.get("category") or "").strip()
    value_type = str(raw.get("value_type") or "").strip()
    if category not in _ALLOWED_CATEGORIES or value_type not in {"text", "number"}:
        return None
    field_name = _clip(raw.get("field_name"), 240)
    value_text = _clip(raw.get("value_text"), 800)
    if _contains_prohibited_field(raw.get("field_key"), field_name, value_text):
        return None
    raw_evidence_ids = raw.get("evidence_ids")
    if not isinstance(raw_evidence_ids, list) or not raw_evidence_ids:
        return None
    evidence_ids = list(dict.fromkeys(str(item).strip() for item in raw_evidence_ids))
    if any(not item or item not in evidence_by_id for item in evidence_ids):
        return None
    raw_confidence = raw.get("confidence")
    confidence = _finite_number(raw_confidence)
    if confidence is None or not 0 <= confidence <= 1:
        return None
    numeric = _finite_number(raw.get("value_numeric"))
    if value_type == "number" and numeric is None:
        return None
    if value_type == "text" and not value_text:
        return None
    quotes = raw.get("evidence_quotes")
    if not isinstance(quotes, list) or not quotes:
        return None
    quote_by_id: dict[str, str] = {}
    for item in quotes:
        if not isinstance(item, dict):
            return None
        evidence_id = str(item.get("evidence_id") or "").strip()
        quote = str(item.get("quote") or "").strip()
        if evidence_id not in evidence_ids or not _exact_quote_supported(
            quote, evidence_by_id[evidence_id].source_text
        ):
            return None
        quote_by_id[evidence_id] = quote
    if set(quote_by_id) != set(evidence_ids):
        return None
    unit, currency = _normalize_unit_currency(raw.get("unit"), raw.get("currency"))
    quoted_text = list(quote_by_id.values())
    if value_type == "number" and numeric is not None:
        if not _quoted_number_supported(numeric, quoted_text):
            return None
        if unit and not _quoted_unit_supported(unit, quoted_text):
            return None
    supplied_key = str(raw.get("field_key") or "").strip().lower()
    if category == "financial_metric":
        field_key = _metric_key(f"{supplied_key} {field_name}")
    elif category == "valuation_assumption":
        field_key = _valuation_key(f"{supplied_key} {field_name} {value_text}")
    elif _MACHINE_KEY.fullmatch(supplied_key) and supplied_key.startswith(f"{category}."):
        field_key = supplied_key
    else:
        field_key = _narrative_key(category, f"{field_name} {value_text}")
    raw_metadata = raw.get("metadata")
    metadata: dict[str, Any] = dict(raw_metadata) if isinstance(raw_metadata, dict) else {}
    localized_field_name = _localized_field_name(category, field_key, field_name)
    if field_name and localized_field_name != field_name:
        metadata.setdefault("source_field_name", field_name)
    return {
        "category": category,
        "field_key": field_key,
        "field_name": localized_field_name,
        "value_type": value_type,
        "value_numeric": numeric if value_type == "number" else None,
        "value_text": value_text,
        "unit": unit,
        "currency": currency,
        "report_period": _normalize_report_period(raw.get("report_period")),
        "scope": _clip(raw.get("scope"), 80),
        "status": _CANDIDATE_STATUS,
        "confidence": confidence,
        "evidence": [evidence_by_id[item].payload() for item in evidence_ids],
        "metadata": {
            **metadata,
            **(extraction_metadata or {}),
            "extraction_method": extraction_method,
            "skill_name": private_fund_investment_agent.SKILL_NAME,
            "extractor_version": private_fund_investment_agent.EXTRACTOR_VERSION,
        },
    }


def _llm_candidates(
    client: InvestmentExtractionClient,
    units: list[_EvidenceUnit],
) -> list[dict[str, Any]]:
    prompt_units = _llm_prompt_units(units)
    if not prompt_units:
        return []
    raw_response = client.chat(
        _llm_messages(prompt_units),
        max_tokens=4_000,
        temperature=0.0,
    )
    decoded = json.loads(raw_response)
    if not isinstance(decoded, dict) or set(decoded) != {"candidates"}:
        return []
    raw_candidates = decoded["candidates"]
    if not isinstance(raw_candidates, list):
        return []
    evidence_by_id = {unit.evidence_id: unit for unit in prompt_units}
    return [
        candidate
        for raw in raw_candidates[:200]
        if (candidate := _validated_llm_candidate(raw, evidence_by_id)) is not None
    ]


def _assistant_text(message: dict[str, Any]) -> str:
    content = message.get("content")
    if isinstance(content, list):
        return "\n".join(
            str(item.get("text", item)) if isinstance(item, dict) else str(item)
            for item in content
        ).strip()
    return str(content or "").strip()


def _json_object(text: str) -> dict[str, Any]:
    candidate = str(text or "").strip()
    fenced = re.search(r"```(?:json)?\s*([\s\S]*?)```", candidate, flags=re.IGNORECASE)
    if fenced:
        candidate = fenced.group(1).strip()
    try:
        decoded = json.loads(candidate)
    except json.JSONDecodeError:
        start = candidate.find("{")
        end = candidate.rfind("}")
        if start < 0 or end <= start:
            raise
        decoded = json.loads(candidate[start : end + 1])
    if not isinstance(decoded, dict):
        raise ValueError("Agent output must be one JSON object")
    return decoded


def _candidate_evidence_ids(decoded: dict[str, Any]) -> set[str]:
    evidence_ids: set[str] = set()
    candidates = decoded.get("candidates")
    if not isinstance(candidates, list):
        return evidence_ids
    for candidate in candidates:
        if not isinstance(candidate, dict) or not isinstance(candidate.get("evidence_ids"), list):
            continue
        evidence_ids.update(
            str(item).strip() for item in candidate["evidence_ids"] if str(item).strip()
        )
    return evidence_ids


def _agent_candidates(
    client: InvestmentExtractionAgentClient,
    runtime: _InvestmentEvidenceToolRuntime,
    dataset_id: str,
    documents: dict[str, dict[str, Any]],
) -> list[dict[str, Any]]:
    chat_with_tools = getattr(client, "chat_with_tools", None)
    if not callable(chat_with_tools):
        raise TypeError("LLM client does not support tool calling")
    messages = private_fund_investment_agent.build_agent_messages(
        dataset_id=dataset_id,
        documents=[
            {
                "document_id": doc_id,
                "document_name": str(document.get("original_filename") or ""),
                "document_type": str(document.get("doc_type") or ""),
                "document_date": str(document.get("document_date") or ""),
            }
            for doc_id, document in sorted(documents.items())
        ],
    )
    tool_call_count = 0
    pending_detail_ids: set[str] = set()
    final_requested = False
    for round_index in range(_MAX_AGENT_ROUNDS):
        pending_detail_ids -= set(runtime.detailed_units)
        missing_categories = sorted(
            _AGENT_REQUIRED_SEARCH_CATEGORIES - runtime.searched_categories
        )
        force_final = bool(
            round_index >= _MAX_AGENT_RESEARCH_ROUNDS
            and runtime.workbook_overview_called
            and not missing_categories
            and not pending_detail_ids
        )
        if force_final and not final_requested:
            messages.append(
                {
                    "role": "user",
                    "content": (
                        "The research budget is complete. Do not call more tools. Return the "
                        "final JSON now, omitting any category that lacks strong opened evidence."
                    ),
                }
            )
            final_requested = True
        assistant = chat_with_tools(
            messages,
            tools=private_fund_investment_agent.AGENT_TOOL_SCHEMAS,
            tool_choice="none" if force_final else "auto",
            max_tokens=4_000,
            temperature=0.0,
        )
        if not isinstance(assistant, dict):
            raise ValueError("Agent completion did not return an assistant message")
        raw_tool_calls = assistant.get("tool_calls")
        if isinstance(raw_tool_calls, list) and raw_tool_calls:
            normalized_calls: list[dict[str, Any]] = []
            for index, raw_call in enumerate(raw_tool_calls):
                if not isinstance(raw_call, dict):
                    continue
                function = raw_call.get("function")
                if not isinstance(function, dict):
                    continue
                arguments = function.get("arguments")
                if not isinstance(arguments, str):
                    arguments = json.dumps(arguments or {}, ensure_ascii=False)
                normalized_calls.append(
                    {
                        "id": str(raw_call.get("id") or f"call_{round_index}_{index}"),
                        "type": "function",
                        "function": {
                            "name": str(function.get("name") or ""),
                            "arguments": arguments,
                        },
                    }
                )
            if not normalized_calls:
                raise ValueError("Agent returned malformed tool calls")
            messages.append(
                {
                    "role": "assistant",
                    "content": _assistant_text(assistant) or None,
                    "tool_calls": normalized_calls,
                }
            )
            for call in normalized_calls:
                tool_call_count += 1
                name = str(call["function"]["name"])
                if tool_call_count > _MAX_AGENT_TOOL_CALLS:
                    result: dict[str, Any] = {"error": "Agent tool-call limit exceeded"}
                else:
                    try:
                        arguments = json.loads(str(call["function"]["arguments"]) or "{}")
                        if not isinstance(arguments, dict):
                            raise ValueError("tool arguments must be a JSON object")
                        result = runtime.execute(name, arguments)
                    except Exception as exc:  # noqa: BLE001 - return safe tool error to Agent
                        result = {"error": str(exc), "tool": name}
                messages.append(
                    {
                        "role": "tool",
                        "tool_call_id": call["id"],
                        "name": name,
                        "content": json.dumps(result, ensure_ascii=False, sort_keys=True),
                    }
                )
            continue

        messages.append({"role": "assistant", "content": _assistant_text(assistant)})
        if not runtime.workbook_overview_called or missing_categories:
            requirements: list[str] = []
            if not runtime.workbook_overview_called:
                requirements.append("call private_fund_workbook_overview")
            if missing_categories:
                requirements.append(
                    "search these unchecked categories: " + ", ".join(missing_categories)
                )
            messages.append(
                {
                    "role": "user",
                    "content": (
                        "Research is incomplete. "
                        + "; ".join(requirements)
                        + ". Use the tools now, then return the final JSON."
                    ),
                }
            )
            continue

        decoded = _json_object(_assistant_text(assistant))
        if set(decoded) != {"candidates"} or not isinstance(decoded["candidates"], list):
            raise ValueError("Agent output did not match the candidate envelope")
        cited = _candidate_evidence_ids(decoded)
        unopened = sorted(cited - set(runtime.detailed_units))
        retrievable = [item for item in unopened if item in runtime.search_results]
        if retrievable:
            pending_detail_ids.update(retrievable)
            final_requested = False
            messages.append(
                {
                    "role": "user",
                    "content": (
                        "Open every cited preview with private_fund_source_detail before the "
                        "final answer. Still unopened: " + ", ".join(retrievable)
                    ),
                }
            )
            continue
        extraction_metadata = {
            "agent_tool_calls": tool_call_count,
            "agent_categories_searched": sorted(runtime.searched_categories),
            "agent_sheets_total": runtime.sheets_total,
            "agent_workbook_overview": runtime.workbook_overview_called,
        }
        return [
            candidate
            for raw in decoded["candidates"][:200]
            if (
                candidate := _validated_llm_candidate(
                    raw,
                    runtime.detailed_units,
                    extraction_method="llm_agent_tool_retrieval",
                    extraction_metadata=extraction_metadata,
                )
            )
            is not None
        ]
    raise RuntimeError("pre-investment Agent exceeded its tool-call rounds")


def _candidate_identity(candidate: dict[str, Any]) -> tuple[Any, ...]:
    numeric = candidate.get("value_numeric")
    numeric_key = format(float(numeric), ".15g") if isinstance(numeric, (int, float)) else ""
    return (
        candidate.get("category"),
        candidate.get("field_key"),
        candidate.get("report_period"),
        candidate.get("scope"),
        candidate.get("value_type"),
        numeric_key,
        _normalize(candidate.get("value_text")),
        candidate.get("unit"),
        candidate.get("currency"),
    )


def _merge_candidates(candidates: list[dict[str, Any]]) -> list[dict[str, Any]]:
    merged: dict[tuple[Any, ...], dict[str, Any]] = {}
    for candidate in candidates:
        identity = _candidate_identity(candidate)
        current = merged.get(identity)
        if current is None:
            cloned = dict(candidate)
            cloned["evidence"] = list(candidate.get("evidence") or [])
            cloned["metadata"] = dict(candidate.get("metadata") or {})
            merged[identity] = cloned
            continue
        evidence_by_id = {str(item.get("evidence_id") or ""): item for item in current["evidence"]}
        for item in candidate.get("evidence") or []:
            evidence_id = str(item.get("evidence_id") or "")
            existing = evidence_by_id.get(evidence_id)
            if existing is None or len(str(item.get("source_text") or "")) < len(
                str(existing.get("source_text") or "")
            ):
                evidence_by_id[evidence_id] = item
        current["evidence"] = [evidence_by_id[key] for key in sorted(evidence_by_id) if key]
        current["confidence"] = max(
            float(current.get("confidence") or 0), float(candidate.get("confidence") or 0)
        )
    for candidate in merged.values():
        candidate["evidence"] = sorted(
            candidate["evidence"], key=lambda item: str(item.get("evidence_id") or "")
        )
    return sorted(
        merged.values(),
        key=lambda item: (
            _CATEGORY_ORDER.get(str(item.get("category")), 99),
            str(item.get("field_key") or ""),
            str(item.get("report_period") or ""),
            str(item.get("value_text") or ""),
        ),
    )


def extract_investment_candidates(
    collection_db: Path | str,
    dataset_id: str,
    document_ids: list[str] | None = None,
    llm_client: InvestmentExtractionClient | None = None,
) -> list[dict[str, Any]]:
    """Extract unconfirmed, evidence-backed investment tracking candidates.

    ``document_ids=None`` selects current indexed documents.  An explicit empty
    list selects no documents.  LLM errors or invalid output are ignored so the
    deterministic result remains available.
    """

    database_path = Path(collection_db).expanduser().resolve()
    if not database_path.is_file():
        raise FileNotFoundError(
            errno.ENOENT, "Collection database does not exist", str(database_path)
        )
    normalized_dataset_id = str(dataset_id or "").strip()
    if not normalized_dataset_id:
        raise ValueError("dataset_id is required")
    uri = database_path.as_uri() + "?mode=ro"
    with sqlite3.connect(uri, uri=True, timeout=30) as conn:
        conn.row_factory = sqlite3.Row
        documents_list = _selected_documents(conn, normalized_dataset_id, document_ids)
        documents = {str(item["doc_id"]): item for item in documents_list}
        if not documents:
            return []
        chunk_units = _load_chunk_units(conn, documents)
        cell_units, fact_rows, cell_by_location = _load_excel_units(conn, documents)
        financial_candidates, fact_units = _financial_candidates(
            fact_rows, documents, cell_by_location
        )
        deterministic = [
            *financial_candidates,
            *_heuristic_narrative_candidates(chunk_units),
        ]
        all_units = [*chunk_units, *fact_units, *cell_units]
        model_candidates: list[dict[str, Any]] = []
        if llm_client is not None:
            try:
                if callable(getattr(llm_client, "chat_with_tools", None)):
                    runtime = _InvestmentEvidenceToolRuntime(
                        conn,
                        documents,
                        chunk_units,
                        fact_units,
                    )
                    model_candidates = _agent_candidates(
                        llm_client,  # type: ignore[arg-type]
                        runtime,
                        normalized_dataset_id,
                        documents,
                    )
                else:
                    model_candidates = _llm_candidates(llm_client, all_units)
            except Exception:  # noqa: BLE001 - evidence-packet fallback remains available
                _LOGGER.warning(
                    "pre-investment Agent tool loop failed; using bounded evidence packet",
                    exc_info=True,
                )
                try:
                    model_candidates = _llm_candidates(llm_client, all_units)
                except Exception:  # noqa: BLE001 - deterministic extraction remains available
                    model_candidates = []
    return _merge_candidates([*deterministic, *model_candidates])


_DECISION_CATEGORIES = frozenset(
    {
        "investment_logic",
        "financial_metric",
        "valuation_assumption",
        "risk",
        "invalidation_condition",
    }
)


def investment_extraction_summary(
    candidates: list[dict[str, Any]],
    *,
    raw_candidate_count: int | None = None,
) -> dict[str, Any]:
    """Describe whether the five-field decision extraction is actually complete."""

    recognized_categories = sorted(
        {
            str(candidate.get("category") or "")
            for candidate in candidates
            if str(candidate.get("status") or "") != "rejected"
            and str(candidate.get("category") or "") in _DECISION_CATEGORIES
        }
    )
    missing_categories = sorted(_DECISION_CATEGORIES - set(recognized_categories))
    if not missing_categories:
        status = "completed"
        message = "All five pre-investment decision fields were extracted."
    elif recognized_categories:
        status = "partial"
        message = (
            f"Extracted {len(recognized_categories)} of 5 pre-investment decision fields; "
            "the remaining fields need more evidence or another parse."
        )
    else:
        status = "no_candidates"
        message = "No pre-investment decision fields could be supported by the indexed evidence."
    extraction_methods = sorted(
        {
            str((candidate.get("metadata") or {}).get("extraction_method") or "")
            for candidate in candidates
            if isinstance(candidate.get("metadata"), dict)
            and str((candidate.get("metadata") or {}).get("extraction_method") or "")
        }
    )
    return {
        "status": status,
        "message": message,
        "required_category_count": len(_DECISION_CATEGORIES),
        "recognized_category_count": len(recognized_categories),
        "recognized_categories": recognized_categories,
        "missing_categories": missing_categories,
        "candidate_count": len(candidates),
        "raw_candidate_count": (
            len(candidates) if raw_candidate_count is None else int(raw_candidate_count)
        ),
        "extraction_methods": extraction_methods,
    }


def extract_and_persist_investment_candidates(
    collection_db: Path | str,
    dataset_id: str,
    *,
    document_ids: list[str] | None = None,
    llm_client: InvestmentExtractionClient | None = None,
    actor: str = "",
    replace_unreviewed: bool = True,
) -> dict[str, Any]:
    """Run extraction and persist it without overwriting reviewed or baseline-backed fields."""

    from omnigent.server import private_fund_investment_tracking

    database_path = Path(collection_db).expanduser().resolve()
    raw_candidates = extract_investment_candidates(
        database_path,
        dataset_id,
        document_ids=document_ids,
        llm_client=llm_client,
    )
    persisted_candidates = (
        private_fund_investment_tracking.upsert_candidates(
            database_path,
            dataset_id,
            raw_candidates,
            actor=actor,
            replace_unreviewed=replace_unreviewed,
        )
        if raw_candidates or replace_unreviewed
        else []
    )
    decision_candidates = private_fund_investment_tracking.list_decision_candidates(
        database_path,
        dataset_id,
    )
    return {
        "candidates": persisted_candidates,
        "decision_candidates": decision_candidates,
        "summary": investment_extraction_summary(
            decision_candidates,
            raw_candidate_count=len(raw_candidates),
        ),
    }


__all__ = [
    "InvestmentExtractionClient",
    "extract_and_persist_investment_candidates",
    "extract_investment_candidates",
    "investment_extraction_summary",
]
