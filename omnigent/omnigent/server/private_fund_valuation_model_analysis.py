"""Read-only, auditable valuation-workbook analysis primitives.

The LLM chooses what to inspect and how to explain it.  This module owns the
deterministic boundary: document locking, cell/range reads, formula dependency
tracing, metric normalization, and EPS sensitivity arithmetic.
"""

from __future__ import annotations

import math
import re
import sqlite3
import unicodedata
from collections.abc import Iterable
from pathlib import Path
from typing import Any
from urllib.parse import urlencode

_CELL_REF_RE = re.compile(r"^\$?([A-Z]{1,3})\$?([1-9][0-9]*)$", re.IGNORECASE)
_RANGE_REF_RE = re.compile(
    r"^\$?([A-Z]{1,3})\$?([1-9][0-9]*)(?::\$?([A-Z]{1,3})\$?([1-9][0-9]*))?$",
    re.IGNORECASE,
)
_FORMULA_ERROR_RE = re.compile(r"#(?:REF!|VALUE!|DIV/0!|NAME\?|N/A|NUM!|NULL!)", re.I)
_MAX_RANGE_CELLS = 500
_MAX_TRACE_RANGE_CELLS = 200
_EXCEL_SOURCE_HASH = "#private-fund-excel-source"

_METRIC_ALIASES: dict[str, tuple[str, ...]] = {
    "eps": (
        "eps",
        "diluted eps",
        "basic eps",
        "earnings per share",
        "每股收益",
        "稀释每股收益",
        "基本每股收益",
    ),
    "net_profit": (
        "net profit attributable",
        "attributable net profit",
        "net income attributable",
        "parent net profit",
        "net income",
        "net profit",
        "归母净利润",
        "归属于母公司股东的净利润",
        "净利润",
    ),
    "revenue": (
        "operating revenue",
        "total revenue",
        "revenue",
        "sales",
        "营业收入",
        "营业总收入",
        "营收",
    ),
    "gross_margin": (
        "gross profit margin",
        "gross margin",
        "毛利率",
        "综合毛利率",
    ),
    "diluted_shares": (
        "diluted weighted average shares",
        "weighted average diluted shares",
        "diluted shares",
        "weighted average shares",
        "加权平均稀释股数",
        "稀释后股本",
        "加权平均股本",
    ),
    "tax_rate": (
        "effective tax rate",
        "income tax rate",
        "tax rate",
        "实际税率",
        "所得税率",
        "税率",
    ),
    "pretax_profit": (
        "profit before tax",
        "income before tax",
        "earnings before tax",
        "税前利润",
        "利润总额",
    ),
    "tax_expense": (
        "income tax expense",
        "income tax",
        "tax expense",
        "所得税费用",
        "所得税",
    ),
}


def _connect(path: Path | str) -> sqlite3.Connection:
    conn = sqlite3.connect(Path(path))
    conn.row_factory = sqlite3.Row
    return conn


def _tables(conn: sqlite3.Connection) -> set[str]:
    return {
        str(row[0]) for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")
    }


def _columns(conn: sqlite3.Connection, table: str) -> set[str]:
    if table not in _tables(conn):
        return set()
    return {str(row[1]) for row in conn.execute(f"PRAGMA table_info({table})")}


def _active_document_sql(conn: sqlite3.Connection, alias: str = "d") -> str:
    columns = _columns(conn, "documents")
    predicates: list[str] = []
    if "is_current" in columns:
        predicates.append(f"COALESCE({alias}.is_current, 1)=1")
    if "lifecycle_state" in columns:
        predicates.append(f"COALESCE({alias}.lifecycle_state, 'active')='active'")
    if "deleted_at" in columns:
        predicates.append(f"{alias}.deleted_at IS NULL")
    return " AND ".join(predicates) or "1=1"


def _normalize(value: Any) -> str:
    return re.sub(
        r"\s+",
        " ",
        unicodedata.normalize("NFKC", str(value or "")).strip().casefold(),
    )


def _column_number(letters: str) -> int:
    value = 0
    for char in letters.upper():
        value = value * 26 + ord(char) - 64
    return value


def _column_letters(number: int) -> str:
    result = ""
    while number:
        number, remainder = divmod(number - 1, 26)
        result = chr(65 + remainder) + result
    return result


def _canonical_cell_ref(value: Any) -> str:
    text = str(value or "").strip().replace("$", "").upper()
    match = _CELL_REF_RE.fullmatch(text)
    if match is None:
        raise ValueError(f"invalid Excel cell reference: {value!r}")
    return f"{match.group(1).upper()}{int(match.group(2))}"


def _range_bounds(value: Any) -> tuple[int, int, int, int]:
    text = str(value or "").strip().replace("$", "").upper()
    match = _RANGE_REF_RE.fullmatch(text)
    if match is None:
        raise ValueError(f"invalid Excel range: {value!r}")
    min_col = _column_number(match.group(1))
    min_row = int(match.group(2))
    max_col = _column_number(match.group(3) or match.group(1))
    max_row = int(match.group(4) or match.group(2))
    if min_col > max_col or min_row > max_row:
        raise ValueError("Excel range must run from top-left to bottom-right")
    if (max_col - min_col + 1) * (max_row - min_row + 1) > _MAX_RANGE_CELLS:
        raise ValueError(f"Excel range exceeds {_MAX_RANGE_CELLS} cells")
    return min_col, min_row, max_col, max_row


def _range_refs(value: str, *, limit: int = _MAX_TRACE_RANGE_CELLS) -> list[str]:
    min_col, min_row, max_col, max_row = _range_bounds(value)
    count = (max_col - min_col + 1) * (max_row - min_row + 1)
    if count > limit:
        raise ValueError(f"formula range {value} exceeds trace limit {limit}")
    return [
        f"{_column_letters(column)}{row}"
        for row in range(min_row, max_row + 1)
        for column in range(min_col, max_col + 1)
    ]


def _document_row(
    conn: sqlite3.Connection,
    dataset_id: str,
    document_id: str,
) -> sqlite3.Row:
    active = _active_document_sql(conn)
    row = conn.execute(
        f"SELECT d.* FROM documents d WHERE d.dataset_id=? AND d.doc_id=? AND {active}",
        (dataset_id, document_id),
    ).fetchone()
    if row is None:
        raise KeyError(f"active workbook document not found: {document_id}")
    if not any(
        table in _tables(conn)
        and conn.execute(
            f"SELECT 1 FROM {table} WHERE doc_id=? LIMIT 1", (document_id,)
        ).fetchone()
        for table in ("excel_workbooks", "excel_sheets", "excel_cells")
    ):
        raise ValueError(f"document is not an indexed Excel workbook: {document_id}")
    return row


def _row_value(row: sqlite3.Row, key: str, default: Any = None) -> Any:
    try:
        return row[key]
    except IndexError:
        return default


def _cell_payload(row: sqlite3.Row) -> dict[str, Any]:
    cell_id = str(_row_value(row, "cell_id") or "")
    sheet_name = str(_row_value(row, "sheet_name") or "")
    cell_ref = _canonical_cell_ref(_row_value(row, "cell_ref"))
    return {
        "evidence_id": f"cell:{cell_id}" if cell_id else "",
        "sheet_name": sheet_name,
        "cell_ref": cell_ref,
        "source_ref": f"{sheet_name}!{cell_ref}",
        "row_index": int(_row_value(row, "row_index") or 0),
        "col_index": int(_row_value(row, "col_index") or 0),
        "display_value": _row_value(row, "display_value"),
        "raw_value": _row_value(row, "raw_value"),
        "numeric_value": _row_value(row, "numeric_value"),
        "cached_value": _row_value(row, "cached_value"),
        "formula": _row_value(row, "formula"),
        "number_format": _row_value(row, "number_format"),
        "row_label": _row_value(row, "row_label"),
        "col_label": _row_value(row, "col_label"),
        "period": _row_value(row, "period"),
        "unit": _row_value(row, "unit"),
        "is_formula": bool(_row_value(row, "is_formula")),
        "formula_cache_status": _row_value(row, "formula_cache_status"),
    }


def _markdown_link_text(value: str) -> str:
    return value.replace("\\", "\\\\").replace("[", "\\[").replace("]", "\\]")


def _excel_citation(
    *,
    dataset_id: str,
    workbook_name: str,
    sheet_name: str | None = None,
    range_ref: str | None = None,
) -> dict[str, str]:
    label = workbook_name
    if sheet_name and range_ref:
        label = f"{workbook_name} {sheet_name}!{range_ref}"
    elif sheet_name:
        label = f"{workbook_name} {sheet_name}"
    params = {
        "workbook_name": workbook_name,
        "label": label,
        "dataset_id": dataset_id,
    }
    if sheet_name:
        params["sheet_name"] = sheet_name
    if range_ref:
        params["range_ref"] = range_ref
    source_url = f"{_EXCEL_SOURCE_HASH}?{urlencode(params)}"
    return {
        "citation": label,
        "source_url": source_url,
        "markdown_citation": f"[{_markdown_link_text(label)}]({source_url})",
    }


def _attach_excel_citations(
    payload: Any,
    *,
    dataset_id: str,
    workbook_name: str = "",
) -> Any:
    """Add complete clickable citations to valuation-tool evidence recursively."""

    if isinstance(payload, list):
        return [
            _attach_excel_citations(
                item,
                dataset_id=dataset_id,
                workbook_name=workbook_name,
            )
            for item in payload
        ]
    if not isinstance(payload, dict):
        return payload

    enriched = dict(payload)
    current_workbook = str(enriched.get("filename") or workbook_name or "").strip()
    sheet_name = str(enriched.get("sheet_name") or "").strip()
    range_ref = str(enriched.get("cell_ref") or enriched.get("range_ref") or "").strip()
    source_ref = str(enriched.get("source_ref") or "").strip()
    if (not sheet_name or not range_ref) and "!" in source_ref:
        parsed_sheet, parsed_range = source_ref.rsplit("!", 1)
        sheet_name = sheet_name or parsed_sheet.strip()
        range_ref = range_ref or parsed_range.strip().replace("$", "")

    if current_workbook and sheet_name and range_ref:
        citation = _excel_citation(
            dataset_id=dataset_id,
            workbook_name=current_workbook,
            sheet_name=sheet_name,
            range_ref=range_ref,
        )
        for key, value in citation.items():
            enriched.setdefault(key, value)
    elif current_workbook and enriched.get("document_id"):
        citation = _excel_citation(
            dataset_id=dataset_id,
            workbook_name=current_workbook,
        )
        for key, value in citation.items():
            enriched.setdefault(key, value)

    return {
        key: _attach_excel_citations(
            value,
            dataset_id=dataset_id,
            workbook_name=current_workbook,
        )
        for key, value in enriched.items()
    }


def list_workbooks(
    collection_db: Path | str,
    dataset_id: str,
    *,
    query: str = "",
    limit: int = 20,
) -> dict[str, Any]:
    """List active indexed workbooks so an Agent can lock one source document."""

    with _connect(collection_db) as conn:
        active = _active_document_sql(conn)
        rows = conn.execute(
            f"SELECT d.* FROM documents d WHERE d.dataset_id=? AND {active} "
            "ORDER BY d.original_filename, d.doc_id",
            (dataset_id,),
        ).fetchall()
        normalized_query = _normalize(query)
        workbooks: list[dict[str, Any]] = []
        for row in rows:
            document_id = str(row["doc_id"])
            workbook_row = (
                conn.execute(
                    "SELECT * FROM excel_workbooks WHERE doc_id=? LIMIT 1", (document_id,)
                ).fetchone()
                if "excel_workbooks" in _tables(conn)
                else None
            )
            sheets = (
                conn.execute(
                    "SELECT * FROM excel_sheets WHERE doc_id=? ORDER BY sheet_index, sheet_name",
                    (document_id,),
                ).fetchall()
                if "excel_sheets" in _tables(conn)
                else []
            )
            if workbook_row is None and not sheets:
                continue
            filename = str(_row_value(row, "original_filename") or "")
            searchable = " ".join(
                str(_row_value(row, key) or "")
                for key in ("original_filename", "company_name", "company_ticker", "doc_type")
            )
            if normalized_query and normalized_query not in _normalize(searchable):
                continue
            workbooks.append(
                {
                    "document_id": document_id,
                    "filename": filename,
                    "company_name": str(_row_value(row, "company_name") or ""),
                    "company_ticker": str(_row_value(row, "company_ticker") or ""),
                    "document_date": str(_row_value(row, "document_date") or ""),
                    "document_version": _row_value(row, "version_no"),
                    "workbook_type": str(
                        _row_value(workbook_row, "workbook_type") or "excel_workbook"
                    ),
                    "sheet_count": len(sheets),
                    "formula_count": int(
                        _row_value(workbook_row, "formula_count")
                        or sum(int(_row_value(sheet, "formula_count") or 0) for sheet in sheets)
                    ),
                    "sheets": [
                        {
                            "sheet_name": str(_row_value(sheet, "sheet_name") or ""),
                            "sheet_role": str(_row_value(sheet, "sheet_role") or ""),
                            "sheet_state": str(_row_value(sheet, "sheet_state") or ""),
                            "used_range": str(_row_value(sheet, "used_range") or ""),
                            "formula_count": int(_row_value(sheet, "formula_count") or 0),
                        }
                        for sheet in sheets
                    ],
                }
            )
        limited = workbooks[: max(1, min(int(limit), 50))]
        return _attach_excel_citations(
            {
                "dataset_id": dataset_id,
                "query": query,
                "workbooks": limited,
                "workbook_count": len(limited),
                "selection_contract": (
                    "Choose exactly one document_id before reading model cells. Model numbers "
                    "must not be mixed across workbook documents or broker reports."
                ),
            },
            dataset_id=dataset_id,
        )


def read_workbook_range(
    collection_db: Path | str,
    dataset_id: str,
    *,
    document_id: str,
    sheet_name: str,
    range_ref: str,
) -> dict[str, Any]:
    """Read a bounded cell range from one locked workbook."""

    min_col, min_row, max_col, max_row = _range_bounds(range_ref)
    with _connect(collection_db) as conn:
        document = _document_row(conn, dataset_id, document_id)
        sheet = conn.execute(
            "SELECT * FROM excel_sheets WHERE doc_id=? AND sheet_name=? LIMIT 1",
            (document_id, sheet_name),
        ).fetchone()
        if sheet is None:
            raise KeyError(f"worksheet not found in locked workbook: {sheet_name}")
        rows = conn.execute(
            """
            SELECT * FROM excel_cells
            WHERE doc_id=? AND sheet_name=?
              AND row_index BETWEEN ? AND ?
              AND col_index BETWEEN ? AND ?
            ORDER BY row_index, col_index
            """,
            (document_id, sheet_name, min_row, max_row, min_col, max_col),
        ).fetchall()
        cells = [_cell_payload(row) for row in rows]
        return _attach_excel_citations(
            {
                "dataset_id": dataset_id,
                "document_id": document_id,
                "filename": str(_row_value(document, "original_filename") or ""),
                "sheet_name": sheet_name,
                "range_ref": (
                    f"{_column_letters(min_col)}{min_row}:{_column_letters(max_col)}{max_row}"
                ),
                "sheet_role": str(_row_value(sheet, "sheet_role") or ""),
                "cells": cells,
                "cell_count": len(cells),
                "evidence_contract": (
                    "Cite numeric model claims with the returned cell evidence_id and source_ref."
                ),
            },
            dataset_id=dataset_id,
        )


def _query_terms(query: str) -> list[str]:
    normalized = _normalize(query)
    terms = re.findall(r"[a-z0-9_.%+-]+|[\u3400-\u9fff]{2,}", normalized)
    return list(dict.fromkeys([normalized, *terms]))


def _text_score(values: Iterable[Any], terms: list[str]) -> float:
    fields = [_normalize(value) for value in values]
    score = 0.0
    for index, field in enumerate(fields):
        if not field:
            continue
        weight = max(1.0, 4.0 - index * 0.45)
        for term in terms:
            if term and term in field:
                score += weight * (2.0 if field == term else 1.0)
    return score


def search_workbook(
    collection_db: Path | str,
    dataset_id: str,
    *,
    document_id: str,
    query: str,
    sheet_names: list[str] | None = None,
    top_k: int = 12,
) -> dict[str, Any]:
    """Search facts and cells inside one workbook, never across documents."""

    if not str(query or "").strip():
        raise ValueError("query is required")
    terms = _query_terms(query)
    requested_sheets = [str(item) for item in sheet_names or [] if str(item).strip()]
    with _connect(collection_db) as conn:
        document = _document_row(conn, dataset_id, document_id)
        sheet_sql = ""
        params: list[Any] = [document_id]
        if requested_sheets:
            placeholders = ",".join("?" for _ in requested_sheets)
            sheet_sql = f" AND sheet_name IN ({placeholders})"
            params.extend(requested_sheets)
        evidence: list[dict[str, Any]] = []
        if "metric_facts" in _tables(conn):
            for row in conn.execute(
                f"SELECT * FROM metric_facts WHERE doc_id=?{sheet_sql}", params
            ).fetchall():
                score = _text_score(
                    (
                        _row_value(row, "metric_name"),
                        _row_value(row, "metric_alias"),
                        _row_value(row, "period"),
                        _row_value(row, "sheet_name"),
                        _row_value(row, "cell_ref"),
                        _row_value(row, "value_text"),
                        _row_value(row, "formula"),
                    ),
                    terms,
                )
                if score <= 0:
                    continue
                fact_id = str(_row_value(row, "fact_id") or "")
                evidence.append(
                    {
                        "evidence_id": f"fact:{fact_id}",
                        "evidence_type": "metric_fact",
                        "score": score + float(_row_value(row, "confidence") or 0),
                        "metric_name": _row_value(row, "metric_name"),
                        "period": _row_value(row, "period"),
                        "value_text": _row_value(row, "value_text"),
                        "value_numeric": _row_value(row, "value_numeric"),
                        "unit": _row_value(row, "unit"),
                        "sheet_name": _row_value(row, "sheet_name"),
                        "cell_ref": _row_value(row, "cell_ref"),
                        "source_ref": (
                            f"{_row_value(row, 'sheet_name')}!{_row_value(row, 'cell_ref')}"
                        ),
                        "formula": _row_value(row, "formula"),
                        "quality_status": _row_value(row, "quality_status"),
                    }
                )
        if "excel_cells" in _tables(conn):
            for row in conn.execute(
                f"SELECT * FROM excel_cells WHERE doc_id=?{sheet_sql}", params
            ).fetchall():
                score = _text_score(
                    (
                        _row_value(row, "row_label"),
                        _row_value(row, "col_label"),
                        _row_value(row, "period"),
                        _row_value(row, "sheet_name"),
                        _row_value(row, "cell_ref"),
                        _row_value(row, "display_value"),
                        _row_value(row, "raw_value"),
                        _row_value(row, "formula"),
                    ),
                    terms,
                )
                if score <= 0:
                    continue
                payload = _cell_payload(row)
                payload.update(
                    {
                        "evidence_type": "cell",
                        "score": score,
                    }
                )
                evidence.append(payload)
        evidence.sort(key=lambda item: (-float(item["score"]), str(item["evidence_id"])))
        limited = evidence[: max(1, min(int(top_k), 30))]
        return _attach_excel_citations(
            {
                "dataset_id": dataset_id,
                "document_id": document_id,
                "filename": str(_row_value(document, "original_filename") or ""),
                "query": query,
                "sheet_names": requested_sheets,
                "evidence": limited,
                "evidence_count": len(limited),
                "source_lock": "All results come from the selected workbook document_id.",
            },
            dataset_id=dataset_id,
        )


def _split_formula_range(value: str, current_sheet: str) -> tuple[str, str] | None:
    text = value.strip()
    if text.startswith("[") or "[" in text:
        return None
    if "!" in text:
        raw_sheet, raw_range = text.rsplit("!", 1)
        sheet_name = raw_sheet.strip().strip("'").replace("''", "'")
    else:
        sheet_name, raw_range = current_sheet, text
    raw_range = raw_range.replace("$", "").upper()
    if _RANGE_REF_RE.fullmatch(raw_range) is None:
        return None
    return sheet_name, raw_range


def _formula_references(
    formula: str, current_sheet: str
) -> tuple[list[tuple[str, str]], list[str]]:
    if not str(formula or "").strip():
        return [], []
    try:
        from openpyxl.formula import Tokenizer

        candidates = [
            token.value
            for token in Tokenizer(str(formula)).items
            if token.type == "OPERAND" and token.subtype == "RANGE"
        ]
    except Exception:  # noqa: BLE001 - malformed formulas remain visible as warnings
        candidates = re.findall(
            r"(?:'(?:[^']|'')+'|[A-Za-z0-9_ .]+)?!?\$?[A-Z]{1,3}\$?[1-9][0-9]*"
            r"(?::\$?[A-Z]{1,3}\$?[1-9][0-9]*)?",
            str(formula),
        )
    references: list[tuple[str, str]] = []
    unresolved: list[str] = []
    for candidate in candidates:
        parsed = _split_formula_range(str(candidate), current_sheet)
        if parsed is None:
            if str(candidate).strip() and not str(candidate).strip().replace(".", "").isdigit():
                unresolved.append(str(candidate))
            continue
        sheet_name, range_ref = parsed
        try:
            references.extend((sheet_name, ref) for ref in _range_refs(range_ref))
        except ValueError as exc:
            unresolved.append(str(exc))
    return list(dict.fromkeys(references)), list(dict.fromkeys(unresolved))


def _lookup_cell(
    conn: sqlite3.Connection,
    document_id: str,
    sheet_name: str,
    cell_ref: str,
) -> sqlite3.Row | None:
    return conn.execute(
        "SELECT * FROM excel_cells WHERE doc_id=? AND sheet_name=? AND UPPER(cell_ref)=? LIMIT 1",
        (document_id, sheet_name, _canonical_cell_ref(cell_ref)),
    ).fetchone()


def _metric_match_score(name: Any, metric_key: str) -> float:
    normalized = _normalize(name)
    if not normalized:
        return 0.0
    score = 0.0
    for alias in _METRIC_ALIASES[metric_key]:
        normalized_alias = _normalize(alias)
        if normalized == normalized_alias:
            score = max(score, 100.0)
        elif normalized_alias in normalized:
            score = max(score, 60.0)
    return score


def _metric_candidates(
    conn: sqlite3.Connection,
    document_id: str,
    metric_key: str,
    period: str | None = None,
) -> list[dict[str, Any]]:
    candidates: list[dict[str, Any]] = []
    normalized_period = _normalize(period)
    if "metric_facts" in _tables(conn):
        for row in conn.execute(
            "SELECT * FROM metric_facts WHERE doc_id=?", (document_id,)
        ).fetchall():
            score = max(
                _metric_match_score(_row_value(row, "metric_name"), metric_key),
                _metric_match_score(_row_value(row, "metric_alias"), metric_key),
            )
            if score <= 0:
                continue
            row_period = _normalize(_row_value(row, "period"))
            if normalized_period:
                if row_period == normalized_period:
                    score += 30
                elif normalized_period not in row_period and row_period not in normalized_period:
                    continue
            score += float(_row_value(row, "confidence") or 0) * 5
            if str(_row_value(row, "quality_status") or "") in {"verified", "accepted"}:
                score += 5
            candidates.append(
                {
                    "metric_key": metric_key,
                    "metric_name": str(_row_value(row, "metric_name") or ""),
                    "period": str(_row_value(row, "period") or ""),
                    "value_numeric": _row_value(row, "value_numeric"),
                    "value_text": _row_value(row, "value_text"),
                    "unit": str(_row_value(row, "unit") or ""),
                    "sheet_name": str(_row_value(row, "sheet_name") or ""),
                    "cell_ref": str(_row_value(row, "cell_ref") or ""),
                    "formula": str(_row_value(row, "formula") or ""),
                    "evidence_id": f"fact:{_row_value(row, 'fact_id')}",
                    "score": score,
                    "source": "metric_fact",
                }
            )
    if "excel_cells" in _tables(conn):
        for row in conn.execute(
            "SELECT * FROM excel_cells WHERE doc_id=?", (document_id,)
        ).fetchall():
            score = _metric_match_score(_row_value(row, "row_label"), metric_key)
            if score <= 0:
                continue
            row_period = _normalize(_row_value(row, "period") or _row_value(row, "col_label"))
            if normalized_period:
                if row_period == normalized_period:
                    score += 25
                elif normalized_period not in row_period and row_period not in normalized_period:
                    continue
            payload = _cell_payload(row)
            candidates.append(
                {
                    "metric_key": metric_key,
                    "metric_name": str(_row_value(row, "row_label") or ""),
                    "period": str(_row_value(row, "period") or _row_value(row, "col_label") or ""),
                    "value_numeric": _row_value(row, "numeric_value"),
                    "value_text": _row_value(row, "display_value"),
                    "unit": str(_row_value(row, "unit") or ""),
                    "sheet_name": payload["sheet_name"],
                    "cell_ref": payload["cell_ref"],
                    "formula": str(_row_value(row, "formula") or ""),
                    "evidence_id": payload["evidence_id"],
                    "score": score,
                    "source": "excel_cell",
                }
            )
    candidates.sort(key=lambda item: (-float(item["score"]), item["period"], item["evidence_id"]))
    return candidates


def trace_formula_dependencies(
    collection_db: Path | str,
    dataset_id: str,
    *,
    document_id: str,
    outputs: list[dict[str, str]] | None = None,
    periods: list[str] | None = None,
    max_depth: int = 6,
    max_nodes: int = 200,
) -> dict[str, Any]:
    """Trace workbook-cell dependencies backward from EPS or explicit outputs."""

    max_depth = max(1, min(int(max_depth), 12))
    max_nodes = max(10, min(int(max_nodes), 500))
    with _connect(collection_db) as conn:
        document = _document_row(conn, dataset_id, document_id)
        requested_outputs: list[dict[str, str]] = []
        for item in outputs or []:
            if not isinstance(item, dict):
                continue
            requested_outputs.append(
                {
                    "sheet_name": str(item.get("sheet_name") or ""),
                    "cell_ref": _canonical_cell_ref(item.get("cell_ref")),
                    "period": str(item.get("period") or ""),
                    "metric": str(item.get("metric") or "output"),
                }
            )
        if not requested_outputs:
            wanted_periods = [str(item) for item in periods or [] if str(item).strip()]
            eps_candidates: list[dict[str, Any]] = []
            if wanted_periods:
                for period in wanted_periods:
                    eps_candidates.extend(_metric_candidates(conn, document_id, "eps", period)[:1])
            else:
                by_period: dict[str, dict[str, Any]] = {}
                for candidate in _metric_candidates(conn, document_id, "eps"):
                    by_period.setdefault(candidate["period"], candidate)
                eps_candidates = list(by_period.values())[:3]
            requested_outputs = [
                {
                    "sheet_name": item["sheet_name"],
                    "cell_ref": _canonical_cell_ref(item["cell_ref"]),
                    "period": item["period"],
                    "metric": "eps",
                }
                for item in eps_candidates
                if item["sheet_name"] and item["cell_ref"]
            ]
        if not requested_outputs:
            return {
                "status": "unavailable",
                "document_id": document_id,
                "nodes": [],
                "edges": [],
                "warnings": ["No EPS output cell could be resolved from the locked workbook."],
            }

        nodes: dict[str, dict[str, Any]] = {}
        edges: list[dict[str, str]] = []
        warnings: list[str] = []
        output_keys: list[str] = []

        def visit(sheet_name: str, cell_ref: str, depth: int, dependent: str | None) -> None:
            key = f"{sheet_name}!{_canonical_cell_ref(cell_ref)}"
            if dependent is not None:
                edge = {"from": key, "to": dependent, "relation": "feeds"}
                if edge not in edges:
                    edges.append(edge)
            if key in nodes or len(nodes) >= max_nodes:
                return
            row = _lookup_cell(conn, document_id, sheet_name, cell_ref)
            if row is None:
                warnings.append(f"Referenced cell is not indexed: {key}")
                return
            payload = _cell_payload(row)
            payload.update({"node_id": key, "depth": depth})
            nodes[key] = payload
            formula = str(payload.get("formula") or "")
            if _FORMULA_ERROR_RE.search(
                " ".join(
                    str(payload.get(name) or "")
                    for name in ("display_value", "raw_value", "cached_value", "formula")
                )
            ):
                warnings.append(f"Formula error is on the traced path: {key}")
            if not formula or depth >= max_depth or len(nodes) >= max_nodes:
                return
            references, unresolved = _formula_references(formula, sheet_name)
            warnings.extend(f"Unresolved formula token at {key}: {item}" for item in unresolved)
            for ref_sheet, ref_cell in references:
                if len(nodes) >= max_nodes:
                    warnings.append(f"Trace stopped at max_nodes={max_nodes}.")
                    break
                visit(ref_sheet, ref_cell, depth + 1, key)

        for output in requested_outputs:
            key = f"{output['sheet_name']}!{output['cell_ref']}"
            output_keys.append(key)
            visit(output["sheet_name"], output["cell_ref"], 0, None)
            if key in nodes:
                nodes[key]["output_metric"] = output["metric"]
                nodes[key]["output_period"] = output["period"]
        formula_nodes = sum(1 for node in nodes.values() if node.get("formula"))
        return _attach_excel_citations(
            {
                "status": "completed" if nodes else "unavailable",
                "dataset_id": dataset_id,
                "document_id": document_id,
                "filename": str(_row_value(document, "original_filename") or ""),
                "outputs": output_keys,
                "nodes": list(nodes.values()),
                "edges": edges,
                "node_count": len(nodes),
                "formula_node_count": formula_nodes,
                "warnings": list(dict.fromkeys(warnings)),
                "trace_contract": (
                    "Edges point from an input/dependency cell to the formula cell it feeds. "
                    "Unresolved named ranges or external links are reported, never guessed."
                ),
            },
            dataset_id=dataset_id,
        )


def _finite(value: Any) -> float | None:
    if value in (None, ""):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _percent_value(metric: dict[str, Any] | None) -> float | None:
    if metric is None:
        return None
    value = _finite(metric.get("value_numeric"))
    if value is None:
        return None
    if abs(value) > 1:
        return value / 100
    return value


def _amount_millions(metric: dict[str, Any] | None) -> float | None:
    if metric is None:
        return None
    value = _finite(metric.get("value_numeric"))
    if value is None:
        return None
    unit = _normalize(metric.get("unit"))
    if any(token in unit for token in ("billion", "bn", "十亿")):
        return value * 1000
    if "亿元" in unit or unit == "亿":
        return value * 100
    if any(token in unit for token in ("million", "rmb m", "rmbm", "cny m", "cnym", "百万元")):
        return value
    if any(token in unit for token in ("thousand", "rmb k", "cny k", "千元")):
        return value / 1000
    if unit in {"rmb", "cny", "元", "人民币元"}:
        return value / 1_000_000
    return value


def _shares_millions(metric: dict[str, Any] | None) -> float | None:
    if metric is None:
        return None
    value = _finite(metric.get("value_numeric"))
    if value is None:
        return None
    unit = _normalize(metric.get("unit"))
    if any(token in unit for token in ("billion", "bn shares", "十亿股")):
        return value * 1000
    if "亿股" in unit:
        return value * 100
    if any(token in unit for token in ("million", "m shares", "百万股")):
        return value
    if any(token in unit for token in ("thousand", "k shares", "千股")):
        return value / 1000
    if unit in {"shares", "share", "股"}:
        return value / 1_000_000
    return value


def _select_metric(
    conn: sqlite3.Connection,
    document_id: str,
    metric_key: str,
    period: str,
) -> tuple[dict[str, Any] | None, list[str]]:
    candidates = _metric_candidates(conn, document_id, metric_key, period)
    if not candidates:
        return None, []
    warnings: list[str] = []
    if len(candidates) > 1 and abs(candidates[0]["score"] - candidates[1]["score"]) < 1e-9:
        first_value = _finite(candidates[0].get("value_numeric"))
        second_value = _finite(candidates[1].get("value_numeric"))
        if first_value != second_value:
            warnings.append(
                f"Conflicting {metric_key} candidates for {period}: "
                f"{candidates[0]['evidence_id']} and {candidates[1]['evidence_id']}"
            )
    return candidates[0], warnings


def _rounded(value: float | None, digits: int = 6) -> float | None:
    return round(value, digits) if value is not None and math.isfinite(value) else None


def run_eps_sensitivity(
    collection_db: Path | str,
    dataset_id: str,
    *,
    document_id: str,
    periods: list[str] | None = None,
    revenue_shocks: list[float] | None = None,
    gross_margin_shocks: list[float] | None = None,
    expense_ratio_shocks: list[float] | None = None,
    pe_multiples: list[float] | None = None,
) -> dict[str, Any]:
    """Calculate auditable EPS and target-price sensitivities from workbook facts.

    This is an analytical bridge, not a claim that Excel was recalculated.  Each
    scenario explicitly states its fixed-cost or constant-margin assumption.
    """

    revenue_shocks = [float(item) for item in (revenue_shocks or [-0.1, 0.0, 0.1])]
    gross_margin_shocks = [float(item) for item in (gross_margin_shocks or [-0.01, 0.0, 0.01])]
    expense_ratio_shocks = [float(item) for item in (expense_ratio_shocks or [-0.01, 0.0, 0.01])]
    pe_multiples = [float(item) for item in (pe_multiples or [])]
    if any(abs(item) > 1 for item in revenue_shocks):
        raise ValueError("revenue shocks must be decimal changes between -1 and 1")
    if any(abs(item) > 0.5 for item in [*gross_margin_shocks, *expense_ratio_shocks]):
        raise ValueError("margin and expense-ratio shocks must be decimal point changes")
    if any(item <= 0 or item > 1000 for item in pe_multiples):
        raise ValueError("P/E multiples must be positive and no greater than 1000")

    with _connect(collection_db) as conn:
        document = _document_row(conn, dataset_id, document_id)
        requested_periods = [str(item) for item in periods or [] if str(item).strip()]
        if not requested_periods:
            requested_periods = list(
                dict.fromkeys(
                    candidate["period"]
                    for candidate in _metric_candidates(conn, document_id, "eps")
                    if candidate["period"]
                )
            )[:3]
        results: list[dict[str, Any]] = []
        global_warnings: list[str] = []
        for period in requested_periods:
            selected: dict[str, dict[str, Any] | None] = {}
            warnings: list[str] = []
            for metric_key in _METRIC_ALIASES:
                selected[metric_key], metric_warnings = _select_metric(
                    conn, document_id, metric_key, period
                )
                warnings.extend(metric_warnings)

            eps = _finite((selected["eps"] or {}).get("value_numeric"))
            revenue_m = _amount_millions(selected["revenue"])
            net_profit_m = _amount_millions(selected["net_profit"])
            gross_margin = _percent_value(selected["gross_margin"])
            shares_m = _shares_millions(selected["diluted_shares"])
            shares_source = "workbook"
            if shares_m is None and net_profit_m is not None and eps not in (None, 0):
                shares_m = net_profit_m / eps
                shares_source = "inferred_from_net_profit_divided_by_eps"
            tax_rate = _percent_value(selected["tax_rate"])
            tax_source = "workbook"
            if tax_rate is None:
                pretax_m = _amount_millions(selected["pretax_profit"])
                tax_expense_m = _amount_millions(selected["tax_expense"])
                if pretax_m not in (None, 0) and tax_expense_m is not None:
                    tax_rate = abs(tax_expense_m / pretax_m)
                    tax_source = "inferred_from_tax_expense_divided_by_pretax_profit"

            citations = [
                {
                    "metric_key": metric_key,
                    "evidence_id": metric["evidence_id"],
                    "source_ref": f"{metric['sheet_name']}!{metric['cell_ref']}",
                    "value_numeric": metric["value_numeric"],
                    "unit": metric["unit"],
                }
                for metric_key, metric in selected.items()
                if metric is not None
            ]
            if eps is None:
                warnings.append(
                    f"EPS is unavailable for {period}; sensitivity cannot be anchored."
                )

            constant_net_margin = [
                {
                    "revenue_shock": shock,
                    "eps": _rounded(eps * (1 + shock)) if eps is not None else None,
                    "delta_eps": _rounded(eps * shock) if eps is not None else None,
                }
                for shock in revenue_shocks
            ]

            can_operating_bridge = all(
                value is not None for value in (eps, revenue_m, gross_margin, shares_m, tax_rate)
            )
            fixed_opex_revenue: list[dict[str, Any]] = []
            gross_margin_sensitivity: list[dict[str, Any]] = []
            expense_ratio_sensitivity: list[dict[str, Any]] = []
            matrix: list[dict[str, Any]] = []
            if can_operating_bridge:
                assert eps is not None
                assert revenue_m is not None
                assert gross_margin is not None
                assert shares_m is not None
                assert tax_rate is not None
                for shock in revenue_shocks:
                    delta_eps = revenue_m * shock * gross_margin * (1 - tax_rate) / shares_m
                    fixed_opex_revenue.append(
                        {
                            "revenue_shock": shock,
                            "eps": _rounded(eps + delta_eps),
                            "delta_eps": _rounded(delta_eps),
                        }
                    )
                for shock in gross_margin_shocks:
                    delta_eps = revenue_m * shock * (1 - tax_rate) / shares_m
                    gross_margin_sensitivity.append(
                        {
                            "gross_margin_change": shock,
                            "eps": _rounded(eps + delta_eps),
                            "delta_eps": _rounded(delta_eps),
                        }
                    )
                for shock in expense_ratio_shocks:
                    delta_eps = -revenue_m * shock * (1 - tax_rate) / shares_m
                    expense_ratio_sensitivity.append(
                        {
                            "expense_ratio_change": shock,
                            "eps": _rounded(eps + delta_eps),
                            "delta_eps": _rounded(delta_eps),
                        }
                    )
                base_gross_profit_m = revenue_m * gross_margin
                for revenue_shock in revenue_shocks:
                    row = {"revenue_shock": revenue_shock, "values": []}
                    for margin_shock in gross_margin_shocks:
                        scenario_gross_profit_m = (
                            revenue_m * (1 + revenue_shock) * (gross_margin + margin_shock)
                        )
                        delta_eps = (
                            (scenario_gross_profit_m - base_gross_profit_m)
                            * (1 - tax_rate)
                            / shares_m
                        )
                        row["values"].append(
                            {
                                "gross_margin_change": margin_shock,
                                "eps": _rounded(eps + delta_eps),
                            }
                        )
                    matrix.append(row)
            else:
                missing = [
                    name
                    for name, value in (
                        ("EPS", eps),
                        ("revenue", revenue_m),
                        ("gross margin", gross_margin),
                        ("diluted shares", shares_m),
                        ("effective tax rate", tax_rate),
                    )
                    if value is None
                ]
                warnings.append(
                    "Operating-leverage sensitivity is unavailable because these inputs are "
                    f"missing or ambiguous: {', '.join(missing)}."
                )

            target_prices = [
                {
                    "pe_multiple": multiple,
                    "target_price": _rounded(eps * multiple, 4) if eps is not None else None,
                }
                for multiple in pe_multiples
            ]
            eps_reconciliation: dict[str, Any] = {"status": "unavailable"}
            if eps is not None and net_profit_m is not None and shares_m not in (None, 0):
                derived_eps = net_profit_m / shares_m
                difference = derived_eps - eps
                eps_reconciliation = {
                    "status": "passed"
                    if abs(difference) <= max(0.01, abs(eps) * 0.005)
                    else "failed",
                    "model_eps": _rounded(eps),
                    "net_profit_divided_by_shares": _rounded(derived_eps),
                    "difference": _rounded(difference),
                }
                if eps_reconciliation["status"] == "failed":
                    warnings.append(
                        "EPS does not reconcile to net profit divided by diluted shares within "
                        "the 0.5%/0.01 tolerance."
                    )
            results.append(
                {
                    "period": period,
                    "baseline": {
                        "eps": _rounded(eps),
                        "revenue_million": _rounded(revenue_m),
                        "net_profit_million": _rounded(net_profit_m),
                        "gross_margin": _rounded(gross_margin),
                        "diluted_shares_million": _rounded(shares_m),
                        "shares_source": shares_source,
                        "effective_tax_rate": _rounded(tax_rate),
                        "tax_rate_source": tax_source,
                    },
                    "eps_reconciliation": eps_reconciliation,
                    "revenue_sensitivity_constant_net_margin": constant_net_margin,
                    "revenue_sensitivity_fixed_opex": fixed_opex_revenue,
                    "gross_margin_sensitivity": gross_margin_sensitivity,
                    "expense_ratio_sensitivity": expense_ratio_sensitivity,
                    "revenue_gross_margin_matrix": matrix,
                    "target_price_sensitivity": target_prices,
                    "citations": citations,
                    "warnings": list(dict.fromkeys(warnings)),
                }
            )
            global_warnings.extend(warnings)
        return _attach_excel_citations(
            {
                "status": "completed" if results else "unavailable",
                "dataset_id": dataset_id,
                "document_id": document_id,
                "filename": str(_row_value(document, "original_filename") or ""),
                "periods": results,
                "methodology": {
                    "classification": "system_calculation",
                    "constant_net_margin": "scenario EPS = baseline EPS × (1 + revenue shock)",
                    "fixed_opex_revenue": (
                        "ΔEPS = revenue × revenue shock × gross margin × (1-tax rate) "
                        "÷ diluted shares; operating expenses are held fixed"
                    ),
                    "gross_margin": (
                        "ΔEPS = revenue × gross-margin point change × (1-tax rate) "
                        "÷ diluted shares"
                    ),
                    "expense_ratio": (
                        "ΔEPS = -revenue × expense-ratio point change × (1-tax rate) "
                        "÷ diluted shares"
                    ),
                    "two_way_matrix": (
                        "Scenario gross profit = revenue × (1+revenue shock) × "
                        "(gross margin+margin change); other operating costs are held fixed"
                    ),
                    "target_price": "target price = scenario EPS × P/E multiple",
                },
                "warnings": list(dict.fromkeys(global_warnings)),
                "answer_contract": (
                    "Label every result as model value, system calculation, or inference. "
                    "P/E scenarios are target-price sensitivity, not EPS sensitivity."
                ),
            },
            dataset_id=dataset_id,
        )


__all__ = [
    "list_workbooks",
    "read_workbook_range",
    "run_eps_sensitivity",
    "search_workbook",
    "trace_formula_dependencies",
]
