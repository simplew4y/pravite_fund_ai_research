"""HTTP routes for the first phase of investment target tracking."""

from __future__ import annotations

import logging
import os
import re
import sqlite3
import unicodedata
from collections import Counter
from datetime import date
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import AliasChoices, BaseModel, ConfigDict, Field

from omnigent.server import (
    private_fund_investment_agent,
)
from omnigent.server import (
    private_fund_investment_portfolio as portfolio_service,
)
from omnigent.server import (
    private_fund_investment_tracking as service,
)
from omnigent.server.auth import AuthProvider
from omnigent.server.private_fund_tenant import (
    current_dataset_root,
    current_tenant,
    tenant_scope_dependency,
)

_REPOSITORY_ROOT = Path(__file__).resolve().parents[4]
_DEFAULT_DATASET_ROOT = _REPOSITORY_ROOT / "output" / "private_fund_datasets"
_DATASET_ID_PATTERN = re.compile(r"^[\w\u3400-\u9fff.-]{1,160}$", re.UNICODE)
_LOGGER = logging.getLogger(__name__)


def _sync_valuation_model_candidates(collection_db: Path, dataset_id: str) -> None:
    """Best-effort reconciliation for the derived valuation candidate cache."""

    try:
        existing = service.list_candidates(
            collection_db, dataset_id, category="valuation_assumption"
        )
        if any(
            (item.get("metadata") or {}).get("candidate_owner") == "valuation_model"
            or (item.get("metadata") or {}).get("extraction_method")
            == "valuation_model_deterministic"
            for item in existing
        ):
            return
        from omnigent.server import private_fund_valuation_tracking

        private_fund_valuation_tracking.sync_investment_valuation_candidates(
            collection_db,
            dataset_id,
        )
    except Exception:
        _LOGGER.exception("failed to reconcile valuation candidates for dataset=%s", dataset_id)


class InvestmentTargetInput(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    security_name: str = Field(
        min_length=1,
        max_length=240,
        validation_alias=AliasChoices("security_name", "company_name"),
    )
    security_code: str = Field(
        min_length=1,
        max_length=40,
        validation_alias=AliasChoices("security_code", "company_ticker"),
    )
    market: str = Field(default="", max_length=80)
    exchange: str = Field(default="", max_length=80)
    currency: str = Field(default="CNY", max_length=12)
    status: str = Field(
        default="active",
        max_length=40,
        validation_alias=AliasChoices("status", "tracking_status"),
    )
    metadata: dict[str, Any] = Field(default_factory=dict)


class InvestmentCandidateUpdate(BaseModel):
    field_name: str | None = Field(default=None, min_length=1, max_length=240)
    value_numeric: float | None = None
    value_text: str | None = None
    unit: str | None = Field(default=None, max_length=80)
    currency: str | None = Field(default=None, max_length=12)
    report_period: str | None = Field(default=None, max_length=80)
    scope: str | None = Field(default=None, max_length=160)
    status: str | None = Field(default=None, max_length=40)
    review_note: str | None = Field(default=None, max_length=4_000)


class ConfirmInvestmentBaselineInput(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    candidate_ids: list[str] = Field(default_factory=list, max_length=500)
    change_reason: str = Field(
        default="",
        max_length=4_000,
        validation_alias=AliasChoices("change_reason", "confirmation_note"),
    )


class InvestmentBaselineFieldRevisionInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    baseline_field_id: str = Field(min_length=1, max_length=160)
    value_numeric: float | None = None
    value_text: str | None = None


class ReviseInvestmentBaselineInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    base_baseline_version_id: str = Field(min_length=1, max_length=160)
    change_reason: str = Field(min_length=1, max_length=4_000)
    field_updates: list[InvestmentBaselineFieldRevisionInput] = Field(min_length=1, max_length=500)


class ExtractInvestmentCandidatesInput(BaseModel):
    document_ids: list[str] | None = Field(default=None, max_length=500)
    view: str = "all"


class ExtractInvestmentPostEventInput(BaseModel):
    document_ids: list[str] | None = Field(default=None, max_length=500)
    event_type: str = Field(default="document_update", min_length=1, max_length=80)
    title: str = Field(default="", max_length=240)


class InvestmentPostRuleInput(BaseModel):
    comparison_mode: str = Field(min_length=1, max_length=80)
    threshold_numeric: float
    severity: str = Field(default="medium", min_length=1, max_length=40)
    active: bool = True


class InvestmentPostAlertUpdate(BaseModel):
    status: str = Field(min_length=1, max_length=40)


class InvestmentPostJudgmentInput(BaseModel):
    decision: str = Field(min_length=1, max_length=80)
    note: str = Field(min_length=1, max_length=4_000)
    replacement_observation_ids: list[str] = Field(default_factory=list, max_length=500)


class InvestmentDailySettingsInput(BaseModel):
    enabled: bool | None = None
    buy_cost: float | None = None
    position_quantity: float | None = None
    invested_amount: float | None = None
    target_price: float | None = None
    daily_change_threshold_pct: float | None = None
    cost_drawdown_threshold_pct: float | None = None
    max_drawdown_threshold_pct: float | None = None


class InvestmentDailySyncInput(BaseModel):
    trade_date: date | None = None
    force: bool = False


def _safe_dataset_id(value: str) -> str:
    dataset_id = unicodedata.normalize("NFKC", str(value or "")).strip()
    if (
        not dataset_id
        or dataset_id in {".", ".."}
        or not _DATASET_ID_PATTERN.fullmatch(dataset_id)
    ):
        raise HTTPException(status_code=400, detail="Invalid private-fund project id.")
    return dataset_id


def _dataset_workspace_root() -> Path:
    tenant_root = current_dataset_root(_DEFAULT_DATASET_ROOT)
    if tenant_root != _DEFAULT_DATASET_ROOT:
        return tenant_root
    configured = os.environ.get("PRIVATE_FUND_DATASET_WORKSPACE", "").strip()
    return Path(configured).expanduser().resolve() if configured else _DEFAULT_DATASET_ROOT


def _collection_db_path(dataset_id: str) -> Path:
    safe_id = _safe_dataset_id(dataset_id)
    workspace = _dataset_workspace_root().resolve()
    dataset_root = (workspace / safe_id).resolve()
    if not dataset_root.is_relative_to(workspace):
        raise HTTPException(status_code=400, detail="Invalid private-fund project path.")
    return dataset_root / "meta" / "collection.sqlite3"


def _require_project_collection(dataset_id: str) -> Path:
    collection_db = _collection_db_path(dataset_id)
    workspace = _dataset_workspace_root()
    registry = workspace / "datasets.sqlite3"
    registered = False
    if registry.is_file():
        try:
            with sqlite3.connect(str(registry), timeout=5) as conn:
                registered = (
                    conn.execute(
                        "SELECT 1 FROM datasets WHERE dataset_id=?", (dataset_id,)
                    ).fetchone()
                    is not None
                )
        except sqlite3.Error as exc:
            raise HTTPException(
                status_code=500, detail="Private-fund project registry is unavailable."
            ) from exc
    if not registered and not collection_db.is_file():
        raise HTTPException(
            status_code=404, detail=f"Private-fund project not found: {dataset_id}"
        )
    return collection_db


def _refresh_portfolio_projection(collection_db: Path, dataset_id: str) -> None:
    """Keep dashboard reads cheap without making project mutations fragile."""

    try:
        portfolio_service.refresh_project_projection(collection_db, dataset_id)
    except Exception:
        _LOGGER.exception("failed to refresh portfolio projection for dataset=%s", dataset_id)


def _table_columns(conn: sqlite3.Connection, table_name: str) -> set[str]:
    exists = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table_name,)
    ).fetchone()
    if exists is None:
        return set()
    return {str(row[1]) for row in conn.execute(f"PRAGMA table_info({table_name})")}


def _meaningful_project_name(value: Any, dataset_id: str) -> str:
    name = unicodedata.normalize("NFKC", str(value or "")).strip()
    if not name or name.casefold() == dataset_id.casefold():
        return ""
    if re.fullmatch(r"(?:dataset|project)[_-]?[0-9a-f]{6,}", name, flags=re.IGNORECASE):
        return ""
    if re.fullmatch(r"\d+", name):
        return ""
    return name


def _filename_security_identity(filename: Any) -> tuple[str, str]:
    stem = unicodedata.normalize("NFKC", Path(str(filename or "")).stem)
    stem = re.sub(r"^\d{10,}[_\s-]+", "", stem)
    structured = re.match(
        r"^(?P<company>.+?)_(?P<symbol>[A-Za-z0-9]{1,12})"
        r"(?:_[A-Za-z])?\.(?P<market>[A-Za-z]{1,5})(?:_|$)",
        stem,
    )
    if structured:
        company = re.sub(r"[_\s]+", " ", structured.group("company")).strip(" ._-")
        ticker = f"{structured.group('symbol').upper()}.{structured.group('market').upper()}"
        return company, ticker

    company_and_ticker = re.match(
        r"^(?P<company>[\u3400-\u9fff·（）()]{2,30}?)[-_\s]*"
        r"(?P<symbol>\d{6})(?=\D|$)",
        stem,
    )
    if company_and_ticker:
        return company_and_ticker.group("company"), company_and_ticker.group("symbol")

    company_match = re.match(
        r"^(?P<company>[\u3400-\u9fff·（）()]{2,30}?)(?="
        r"(?:20\d{2}|年度|近况|交流|调研|研究|报告|纪要|[-_]))",
        stem,
    )
    ticker_match = re.search(
        r"(?<!\d)(?P<symbol>\d{6})(?:[ ._-]*(?P<market>HK|SZ|SH|BJ))?(?!\d)",
        stem,
        flags=re.IGNORECASE,
    )
    company_name = company_match.group("company") if company_match else ""
    company_ticker = ticker_match.group("symbol") if ticker_match else ""
    if ticker_match and ticker_match.group("market"):
        company_ticker += f".{ticker_match.group('market').upper()}"
    return company_name, company_ticker


def _most_common_identity(values: list[str]) -> str:
    normalized = [
        unicodedata.normalize("NFKC", str(value or "")).strip()
        for value in values
        if str(value or "").strip()
    ]
    if not normalized:
        return ""
    counts = Counter(normalized)
    return sorted(counts, key=lambda value: (-counts[value], -len(value), value))[0]


def _document_identity(collection_db: Path, dataset_id: str) -> dict[str, str]:
    if not collection_db.is_file():
        return {"company_name": "", "company_ticker": ""}
    try:
        uri = collection_db.resolve().as_uri() + "?mode=ro"
        with sqlite3.connect(uri, uri=True, timeout=5) as conn:
            conn.row_factory = sqlite3.Row
            columns = _table_columns(conn, "documents")
            if not {"dataset_id", "original_filename"}.issubset(columns):
                return {"company_name": "", "company_ticker": ""}
            selected = ["original_filename"]
            for column in ("company_name", "company_ticker"):
                selected.append(column if column in columns else f"NULL AS {column}")
            predicates = ["dataset_id=?"]
            if "status" in columns:
                predicates.append("COALESCE(status,'indexed')='indexed'")
            if "is_current" in columns:
                predicates.append("COALESCE(is_current,1)=1")
            if "lifecycle_state" in columns:
                predicates.append("COALESCE(lifecycle_state,'active')='active'")
            if "deleted_at" in columns:
                predicates.append("deleted_at IS NULL")
            rows = conn.execute(
                f"SELECT {', '.join(selected)} FROM documents "
                f"WHERE {' AND '.join(predicates)} "
                f"ORDER BY {'doc_id' if 'doc_id' in columns else 'original_filename'}",
                (dataset_id,),
            ).fetchall()
    except sqlite3.Error:
        _LOGGER.exception("failed to read indexed-document identity for dataset=%s", dataset_id)
        return {"company_name": "", "company_ticker": ""}

    names = [str(row["company_name"] or "") for row in rows]
    tickers = [str(row["company_ticker"] or "") for row in rows]
    for row in rows:
        filename_name, filename_ticker = _filename_security_identity(row["original_filename"])
        names.append(filename_name)
        tickers.append(filename_ticker)
    return {
        "company_name": _most_common_identity(names),
        "company_ticker": _most_common_identity(tickers),
    }


def _canonical_security_defaults(ticker: Any) -> dict[str, str]:
    raw = re.sub(r"\s+", "", unicodedata.normalize("NFKC", str(ticker or ""))).upper()
    hk_match = re.fullmatch(r"(\d{1,5})\.HK", raw)
    if hk_match:
        digits = hk_match.group(1).lstrip("0") or "0"
        return {
            "company_ticker": f"{digits}.HK",
            "market": "港股",
            "exchange": "HK",
            "currency": "HKD",
        }
    a_share_match = re.fullmatch(r"(\d{6})(?:\.(SZ|SH|SS|BJ))?", raw)
    if a_share_match:
        digits, exchange = a_share_match.groups()
        if exchange == "SS":
            exchange = "SH"
        if not exchange:
            if digits.startswith(("4", "8")):
                exchange = "BJ"
            elif digits.startswith(("5", "6", "9")):
                exchange = "SH"
            else:
                exchange = "SZ"
        return {
            "company_ticker": f"{digits}.{exchange}",
            "market": "A股",
            "exchange": exchange,
            "currency": "CNY",
        }
    if re.fullmatch(r"[A-Z][A-Z0-9.-]{0,19}", raw):
        return {
            "company_ticker": raw,
            "market": "美股",
            "exchange": "US",
            "currency": "USD",
        }
    return {"company_ticker": raw, "market": "", "exchange": "", "currency": "CNY"}


def _project_registry_identity(dataset_id: str) -> dict[str, str]:
    registry = _dataset_workspace_root() / "datasets.sqlite3"
    if not registry.is_file():
        return {"company_name": "", "company_ticker": "", "project_name": ""}
    try:
        with sqlite3.connect(str(registry), timeout=5) as conn:
            conn.row_factory = sqlite3.Row
            columns = _table_columns(conn, "datasets")
            if "dataset_id" not in columns:
                return {"company_name": "", "company_ticker": "", "project_name": ""}
            selected = [
                column if column in columns else f"NULL AS {column}"
                for column in ("name", "company_name", "company_ticker")
            ]
            row = conn.execute(
                f"SELECT {', '.join(selected)} FROM datasets WHERE dataset_id=?",
                (dataset_id,),
            ).fetchone()
    except sqlite3.Error:
        _LOGGER.exception("failed to read project identity for dataset=%s", dataset_id)
        return {"company_name": "", "company_ticker": "", "project_name": ""}
    if row is None:
        return {"company_name": "", "company_ticker": "", "project_name": ""}
    return {
        "company_name": str(row["company_name"] or "").strip(),
        "company_ticker": str(row["company_ticker"] or "").strip(),
        "project_name": _meaningful_project_name(row["name"], dataset_id),
    }


def _security_directory_identity(
    collection_db: Path, dataset_id: str, ticker: str
) -> dict[str, str]:
    if not ticker:
        return {}
    try:
        from omnigent.server import private_fund_valuation_tracking

        candidates = private_fund_valuation_tracking.search_security_directory(
            collection_db, dataset_id, query=ticker, limit=5
        )
    except (ImportError, sqlite3.Error, ValueError):
        _LOGGER.debug("security directory lookup failed for dataset=%s", dataset_id, exc_info=True)
        return {}
    canonical = _canonical_security_defaults(ticker)["company_ticker"]
    for candidate in candidates:
        candidate_ticker = _canonical_security_defaults(candidate.get("ticker"))["company_ticker"]
        if candidate_ticker == canonical:
            market = str(candidate.get("market") or "")
            return {
                "company_name": str(candidate.get("company_name") or "").strip(),
                "company_ticker": candidate_ticker,
                "market": {"a_share": "A股", "hk": "港股"}.get(market, market),
                "exchange": str(candidate.get("exchange") or "").strip(),
            }
    return {}


def _automatic_target_payload(collection_db: Path, dataset_id: str) -> dict[str, Any] | None:
    project = _project_registry_identity(dataset_id)
    documents = _document_identity(collection_db, dataset_id)
    ticker = project["company_ticker"] or documents["company_ticker"]
    directory = _security_directory_identity(collection_db, dataset_id, ticker)
    company_name = (
        project["company_name"]
        or documents["company_name"]
        or directory.get("company_name", "")
        or project["project_name"]
    )
    ticker = directory.get("company_ticker", "") or ticker
    if not company_name or not ticker:
        return None
    defaults = _canonical_security_defaults(ticker)
    sources = []
    if project["company_name"] or project["company_ticker"]:
        sources.append("project_registry")
    if documents["company_name"] or documents["company_ticker"]:
        sources.append("indexed_documents")
    if directory:
        sources.append("security_directory")
    if (
        project["project_name"]
        and not project["company_name"]
        and not documents["company_name"]
        and not directory.get("company_name")
    ):
        sources.append("project_name")
    return {
        "company_name": company_name,
        "company_ticker": defaults["company_ticker"],
        "market": directory.get("market") or defaults["market"],
        "exchange": directory.get("exchange") or defaults["exchange"],
        "currency": defaults["currency"],
        "tracking_status": "active",
        "metadata": {
            "identity_auto_created": True,
            "identity_source": "project_and_documents",
            "identity_sources": list(dict.fromkeys(sources)),
        },
    }


def _get_or_create_target(collection_db: Path, dataset_id: str) -> dict[str, Any] | None:
    target = service.get_target(collection_db, dataset_id)
    if target is not None:
        return target
    automatic = _automatic_target_payload(collection_db, dataset_id)
    return service.put_target(collection_db, dataset_id, automatic) if automatic else None


def _actor() -> str:
    tenant = current_tenant()
    return tenant.user_id if tenant is not None else ""


def _load_investment_extraction_llm_client(dataset_id: str) -> Any | None:
    tenant = current_tenant()
    return private_fund_investment_agent.load_user_scoped_llm_client(
        tenant.user_id if tenant is not None else "",
        dataset_id,
    )


def _public_target(target: dict[str, Any]) -> dict[str, Any]:
    payload = dict(target)
    payload["security_name"] = payload.pop("company_name", "")
    payload["security_code"] = payload.pop("company_ticker", "")
    payload["status"] = payload.pop("tracking_status", "")
    return payload


def _public_baseline(baseline: dict[str, Any] | None) -> dict[str, Any] | None:
    if baseline is None:
        return None
    payload = dict(baseline)
    payload["change_reason"] = payload.pop("confirmation_note", "")
    target_snapshot = payload.get("target_snapshot")
    if isinstance(target_snapshot, dict):
        payload["target_snapshot"] = _public_target(target_snapshot)
    fields = payload.get("fields")
    if isinstance(fields, list):
        payload["fields"] = [
            {
                **field,
                "dataset_id": payload.get("dataset_id", ""),
                "status": "verified",
                "included": True,
            }
            if isinstance(field, dict)
            else field
            for field in fields
        ]
    return payload


def _domain_http_error(exc: Exception) -> HTTPException:
    if isinstance(exc, service.InvestmentTrackingNotFoundError):
        return HTTPException(status_code=404, detail=str(exc))
    if isinstance(exc, service.InvestmentTrackingConflictError):
        detail: str | dict[str, str] = str(exc)
        if exc.code:
            detail = {"code": exc.code, "message": str(exc)}
        return HTTPException(status_code=409, detail=detail)
    if isinstance(exc, ValueError):
        return HTTPException(status_code=400, detail=str(exc))
    return HTTPException(status_code=500, detail="Investment tracking operation failed.")


def create_private_fund_investment_tracking_router(
    *,
    auth_provider: AuthProvider | None = None,
    account_store: Any | None = None,
    market_data_provider: Any | None = None,
) -> APIRouter:
    router = APIRouter(
        dependencies=[Depends(tenant_scope_dependency(auth_provider, account_store))]
    )

    @router.get("/private-fund/investment-portfolio/overview")
    def get_investment_portfolio_overview() -> dict[str, Any]:
        try:
            return portfolio_service.list_portfolio_overview(_dataset_workspace_root())
        except Exception as exc:
            raise _domain_http_error(exc) from exc

    @router.get("/private-fund/investment-portfolio/series")
    def get_investment_portfolio_series(
        dataset_ids: str = Query(default="", max_length=8_000),
        window: int = Query(default=30, ge=2, le=90),
    ) -> dict[str, Any]:
        selected = [item.strip() for item in dataset_ids.split(",") if item.strip()]
        if len(selected) > 50:
            raise HTTPException(status_code=422, detail="At most 50 projects may be compared.")
        try:
            return portfolio_service.list_portfolio_series(
                _dataset_workspace_root(),
                dataset_ids=selected,
                window=window,
            )
        except Exception as exc:
            raise _domain_http_error(exc) from exc

    @router.get("/private-fund/projects/{dataset_id}/investment-tracking/target")
    def get_investment_target(dataset_id: str) -> dict[str, Any]:
        collection_db = _require_project_collection(dataset_id)
        try:
            target = _get_or_create_target(collection_db, dataset_id)
        except Exception as exc:
            raise _domain_http_error(exc) from exc
        if target is None:
            raise HTTPException(
                status_code=404,
                detail=(
                    "The project and indexed documents do not contain a complete security "
                    "identity. Confirm the security name and code to continue."
                ),
            )
        _refresh_portfolio_projection(collection_db, dataset_id)
        return {"target": _public_target(target)}

    @router.put("/private-fund/projects/{dataset_id}/investment-tracking/target")
    def put_investment_target(dataset_id: str, request: InvestmentTargetInput) -> dict[str, Any]:
        collection_db = _require_project_collection(dataset_id)
        try:
            target = service.put_target(
                collection_db,
                dataset_id,
                {
                    "company_name": request.security_name,
                    "company_ticker": request.security_code,
                    "market": request.market,
                    "exchange": request.exchange,
                    "currency": request.currency,
                    "tracking_status": request.status,
                    "metadata": request.metadata,
                },
            )
        except Exception as exc:
            raise _domain_http_error(exc) from exc
        _refresh_portfolio_projection(collection_db, dataset_id)
        return {"target": _public_target(target)}

    @router.get("/private-fund/projects/{dataset_id}/investment-tracking/candidates")
    def get_investment_candidates(
        dataset_id: str,
        status: str | None = Query(default=None),
        category: str | None = Query(default=None),
        view: str = Query(default="all"),
    ) -> dict[str, Any]:
        collection_db = _require_project_collection(dataset_id)
        try:
            if view == "decision":
                _sync_valuation_model_candidates(collection_db, dataset_id)
                candidates = service.list_decision_candidates(collection_db, dataset_id)
            elif view == "all":
                candidates = service.list_candidates(
                    collection_db, dataset_id, status=status, category=category
                )
            else:
                raise ValueError("unsupported candidate view")
        except Exception as exc:
            raise _domain_http_error(exc) from exc
        return {"candidates": candidates}

    @router.post("/private-fund/projects/{dataset_id}/investment-tracking/extract")
    def extract_investment_candidates(
        dataset_id: str,
        request: ExtractInvestmentCandidatesInput | None = None,
    ) -> dict[str, Any]:
        collection_db = _require_project_collection(dataset_id)
        try:
            if _get_or_create_target(collection_db, dataset_id) is None:
                raise ValueError(
                    "The project and indexed documents do not contain a complete security "
                    "identity. Confirm the security name and code before parsing."
                )
            view = request.view if request is not None else "all"
            if view not in {"all", "decision"}:
                raise ValueError("unsupported candidate view")
            replace_unreviewed = request is None or request.document_ids is None
            try:
                from omnigent.server.private_fund_investment_extraction import (
                    extract_and_persist_investment_candidates,
                    investment_extraction_summary,
                )
            except ImportError:
                # Rolling-upgrade compatibility for workers that still expose only
                # the original pure extraction entry point.
                from omnigent.server.private_fund_investment_extraction import (
                    extract_investment_candidates as legacy_extract,
                )

                legacy_result = legacy_extract(
                    collection_db,
                    dataset_id,
                    document_ids=request.document_ids if request is not None else None,
                    llm_client=_load_investment_extraction_llm_client(dataset_id),
                )
                if isinstance(legacy_result, dict):
                    raw_candidates = legacy_result.get("candidates") or []
                    summary = legacy_result.get("summary") or {}
                else:
                    raw_candidates = legacy_result
                    summary = {}
                if not isinstance(raw_candidates, list):
                    raise ValueError(
                        "investment extraction returned invalid candidates"
                    ) from None
                persisted_candidates = (
                    service.upsert_candidates(
                        collection_db,
                        dataset_id,
                        raw_candidates,
                        actor=_actor(),
                        replace_unreviewed=replace_unreviewed,
                    )
                    if raw_candidates or replace_unreviewed
                    else []
                )
                investment_extraction_summary = None
            else:
                extraction = extract_and_persist_investment_candidates(
                    collection_db,
                    dataset_id,
                    document_ids=request.document_ids if request is not None else None,
                    llm_client=_load_investment_extraction_llm_client(dataset_id),
                    actor=_actor(),
                    replace_unreviewed=replace_unreviewed,
                )
                persisted_candidates = extraction.get("candidates") or []
                summary = extraction.get("summary") or {}
            if not isinstance(persisted_candidates, list):
                raise ValueError("investment extraction returned invalid candidates")
            if not isinstance(summary, dict):
                summary = {"detail": str(summary)}
            if view == "decision":
                _sync_valuation_model_candidates(collection_db, dataset_id)
                candidates = service.list_decision_candidates(collection_db, dataset_id)
                if investment_extraction_summary is None:
                    summary = {
                        **summary,
                        "raw_candidate_count": len(raw_candidates),
                        "candidate_count": len(candidates),
                    }
                else:
                    summary = investment_extraction_summary(
                        candidates,
                        raw_candidate_count=int(summary.get("raw_candidate_count") or 0),
                    )
            else:
                candidates = persisted_candidates
                summary = {**summary, "candidate_count": len(candidates)}
        except Exception as exc:
            raise _domain_http_error(exc) from exc
        return {"candidates": candidates, "summary": summary}

    @router.patch(
        "/private-fund/projects/{dataset_id}/investment-tracking/candidates/{candidate_id}"
    )
    def update_investment_candidate(
        dataset_id: str,
        candidate_id: str,
        request: InvestmentCandidateUpdate,
    ) -> dict[str, Any]:
        collection_db = _require_project_collection(dataset_id)
        try:
            candidate = service.update_candidate(
                collection_db,
                dataset_id,
                candidate_id,
                request.model_dump(exclude_unset=True),
                actor=_actor(),
            )
        except Exception as exc:
            raise _domain_http_error(exc) from exc
        return {"candidate": candidate}

    @router.post(
        "/private-fund/projects/{dataset_id}/investment-tracking/baselines/confirm",
        status_code=201,
    )
    def confirm_investment_baseline(
        dataset_id: str, request: ConfirmInvestmentBaselineInput | None = None
    ) -> dict[str, Any]:
        collection_db = _require_project_collection(dataset_id)
        try:
            baseline = service.confirm_baseline(
                collection_db,
                dataset_id,
                candidate_ids=request.candidate_ids if request is not None else None,
                confirmed_by=_actor(),
                confirmation_note=request.change_reason if request is not None else "",
            )
        except Exception as exc:
            raise _domain_http_error(exc) from exc
        _refresh_portfolio_projection(collection_db, dataset_id)
        return {"baseline": _public_baseline(baseline)}

    @router.post(
        "/private-fund/projects/{dataset_id}/investment-tracking/baselines/revise",
        status_code=201,
    )
    def revise_investment_baseline(
        dataset_id: str, request: ReviseInvestmentBaselineInput
    ) -> dict[str, Any]:
        collection_db = _require_project_collection(dataset_id)
        try:
            baseline = service.revise_baseline(
                collection_db,
                dataset_id,
                base_baseline_version_id=request.base_baseline_version_id,
                change_reason=request.change_reason,
                field_updates=[
                    item.model_dump(exclude_unset=True) for item in request.field_updates
                ],
                actor=_actor(),
            )
        except Exception as exc:
            raise _domain_http_error(exc) from exc
        _refresh_portfolio_projection(collection_db, dataset_id)
        return {"baseline": _public_baseline(baseline)}

    @router.get("/private-fund/projects/{dataset_id}/investment-tracking/baselines/current")
    def get_current_investment_baseline(dataset_id: str) -> dict[str, Any]:
        collection_db = _require_project_collection(dataset_id)
        try:
            baseline = service.get_current_baseline(collection_db, dataset_id)
        except Exception as exc:
            raise _domain_http_error(exc) from exc
        return {"baseline": _public_baseline(baseline)}

    @router.get("/private-fund/projects/{dataset_id}/investment-tracking/baselines")
    def list_investment_baselines(dataset_id: str) -> dict[str, Any]:
        collection_db = _require_project_collection(dataset_id)
        try:
            baselines = service.list_baselines(collection_db, dataset_id)
        except Exception as exc:
            raise _domain_http_error(exc) from exc
        return {"baselines": [_public_baseline(item) for item in baselines]}

    @router.get("/private-fund/projects/{dataset_id}/investment-tracking/daily-settings")
    def get_investment_daily_settings(dataset_id: str) -> dict[str, Any]:
        collection_db = _require_project_collection(dataset_id)
        try:
            settings = service.get_daily_settings(collection_db, dataset_id)
        except Exception as exc:
            raise _domain_http_error(exc) from exc
        _refresh_portfolio_projection(collection_db, dataset_id)
        return {"settings": settings}

    @router.put("/private-fund/projects/{dataset_id}/investment-tracking/daily-settings")
    def put_investment_daily_settings(
        dataset_id: str,
        request: InvestmentDailySettingsInput,
    ) -> dict[str, Any]:
        collection_db = _require_project_collection(dataset_id)
        try:
            settings = service.put_daily_settings(
                collection_db,
                dataset_id,
                request.model_dump(exclude_unset=True),
            )
        except Exception as exc:
            raise _domain_http_error(exc) from exc
        _refresh_portfolio_projection(collection_db, dataset_id)
        return {"settings": settings}

    @router.get("/private-fund/projects/{dataset_id}/investment-tracking/daily-snapshots")
    def list_investment_daily_snapshots(
        dataset_id: str,
        date_from: date | None = None,
        date_to: date | None = None,
        limit: int = Query(default=180, ge=1, le=1_000),
    ) -> dict[str, Any]:
        collection_db = _require_project_collection(dataset_id)
        try:
            snapshots = service.list_daily_snapshots(
                collection_db,
                dataset_id,
                date_from=date_from,
                date_to=date_to,
                limit=limit,
            )
        except Exception as exc:
            raise _domain_http_error(exc) from exc
        return {
            "snapshots": snapshots,
            "summary": {
                "count": len(snapshots),
                "date_from": snapshots[0]["trade_date"] if snapshots else None,
                "date_to": snapshots[-1]["trade_date"] if snapshots else None,
            },
        }

    @router.get("/private-fund/projects/{dataset_id}/investment-tracking/daily-snapshots/latest")
    def get_latest_investment_daily_snapshot(dataset_id: str) -> dict[str, Any]:
        collection_db = _require_project_collection(dataset_id)
        try:
            snapshot = service.get_latest_daily_snapshot(collection_db, dataset_id)
        except Exception as exc:
            raise _domain_http_error(exc) from exc
        return {"snapshot": snapshot}

    @router.post("/private-fund/projects/{dataset_id}/investment-tracking/daily-snapshots/sync")
    def sync_investment_daily_snapshots(
        dataset_id: str,
        request: InvestmentDailySyncInput | None = None,
    ) -> dict[str, Any]:
        collection_db = _require_project_collection(dataset_id)
        try:
            result = service.sync_daily_snapshots(
                collection_db,
                dataset_id,
                provider=market_data_provider,
                trade_date=request.trade_date if request is not None else None,
                force=request.force if request is not None else False,
            )
        except Exception as exc:
            raise _domain_http_error(exc) from exc
        _refresh_portfolio_projection(collection_db, dataset_id)
        return result

    @router.post("/private-fund/projects/{dataset_id}/investment-tracking/post-events/extract")
    def extract_investment_post_event(
        dataset_id: str,
        request: ExtractInvestmentPostEventInput | None = None,
    ) -> dict[str, Any]:
        collection_db = _require_project_collection(dataset_id)
        requested_document_ids = request.document_ids if request is not None else None
        event_type = request.event_type if request is not None else "document_update"
        title = request.title if request is not None else ""
        try:
            if requested_document_ids:
                existing = service.find_post_event_for_documents(
                    collection_db,
                    dataset_id,
                    document_ids=requested_document_ids,
                    event_type=event_type,
                )
                if existing is not None:
                    return {
                        "event": existing,
                        "summary": {
                            "document_count": len(existing["source_document_ids"]),
                            "observation_count": len(existing["observations"]),
                            "reused": True,
                        },
                    }
            selected_document_ids = service.list_unprocessed_post_document_ids(
                collection_db,
                dataset_id,
                document_ids=requested_document_ids,
            )
            if not selected_document_ids:
                return {
                    "event": None,
                    "summary": {
                        "document_count": 0,
                        "observation_count": 0,
                        "message": "没有尚未处理的投后资料",
                    },
                }

            from omnigent.server.private_fund_investment_extraction import (
                extract_investment_candidates as extract,
            )

            extraction = extract(
                collection_db,
                dataset_id,
                document_ids=selected_document_ids,
                llm_client=None,
            )
            if isinstance(extraction, dict):
                raw_candidates = extraction.get("candidates") or []
                extraction_summary = extraction.get("summary") or {}
            else:
                raw_candidates = extraction
                extraction_summary = {}
            if not isinstance(raw_candidates, list):
                raise ValueError("investment extraction returned invalid candidates")
            if not isinstance(extraction_summary, dict):
                extraction_summary = {"detail": str(extraction_summary)}
            event = service.create_post_event(
                collection_db,
                dataset_id,
                raw_candidates,
                document_ids=selected_document_ids,
                event_type=event_type,
                title=title,
                summary=(
                    f"解析 {len(selected_document_ids)} 份资料，"
                    f"形成 {len(raw_candidates)} 条投后观测"
                ),
                actor=_actor(),
            )
            summary = {
                **extraction_summary,
                "document_count": len(selected_document_ids),
                "observation_count": len(event["observations"]),
                "matched_count": sum(
                    1 for item in event["observations"] if item["baseline_field_id"] is not None
                ),
                "alert_count": len(event["alerts"]),
            }
        except Exception as exc:
            raise _domain_http_error(exc) from exc
        _refresh_portfolio_projection(collection_db, dataset_id)
        return {"event": event, "summary": summary}

    @router.get("/private-fund/projects/{dataset_id}/investment-tracking/post-events")
    def list_investment_post_events(
        dataset_id: str,
        status: str | None = Query(default=None),
    ) -> dict[str, Any]:
        collection_db = _require_project_collection(dataset_id)
        try:
            events = service.list_post_events(collection_db, dataset_id, status=status)
        except Exception as exc:
            raise _domain_http_error(exc) from exc
        return {"events": events}

    @router.get("/private-fund/projects/{dataset_id}/investment-tracking/post-events/{event_id}")
    def get_investment_post_event(dataset_id: str, event_id: str) -> dict[str, Any]:
        collection_db = _require_project_collection(dataset_id)
        try:
            event = service.get_post_event(collection_db, dataset_id, event_id)
        except Exception as exc:
            raise _domain_http_error(exc) from exc
        return {"event": event}

    @router.get("/private-fund/projects/{dataset_id}/investment-tracking/post-rules")
    def list_investment_post_rules(dataset_id: str) -> dict[str, Any]:
        collection_db = _require_project_collection(dataset_id)
        try:
            rules = service.list_alert_rules(collection_db, dataset_id)
        except Exception as exc:
            raise _domain_http_error(exc) from exc
        return {"rules": rules}

    @router.get("/private-fund/projects/{dataset_id}/investment-tracking/metric-links")
    def get_investment_metric_links(dataset_id: str) -> dict[str, Any]:
        collection_db = _require_project_collection(dataset_id)
        try:
            return service.get_post_metric_links(collection_db, dataset_id)
        except Exception as exc:
            raise _domain_http_error(exc) from exc

    @router.put(
        "/private-fund/projects/{dataset_id}/investment-tracking/post-rules/{baseline_field_id}"
    )
    def put_investment_post_rule(
        dataset_id: str,
        baseline_field_id: str,
        request: InvestmentPostRuleInput,
    ) -> dict[str, Any]:
        collection_db = _require_project_collection(dataset_id)
        try:
            rule = service.put_alert_rule(
                collection_db,
                dataset_id,
                baseline_field_id,
                request.model_dump(),
                actor=_actor(),
            )
        except Exception as exc:
            raise _domain_http_error(exc) from exc
        return {"rule": rule}

    @router.patch("/private-fund/projects/{dataset_id}/investment-tracking/post-alerts/{alert_id}")
    def update_investment_post_alert(
        dataset_id: str,
        alert_id: str,
        request: InvestmentPostAlertUpdate,
    ) -> dict[str, Any]:
        collection_db = _require_project_collection(dataset_id)
        try:
            alert = service.update_post_alert(
                collection_db,
                dataset_id,
                alert_id,
                status=request.status,
            )
        except Exception as exc:
            raise _domain_http_error(exc) from exc
        _refresh_portfolio_projection(collection_db, dataset_id)
        return {"alert": alert}

    @router.post(
        "/private-fund/projects/{dataset_id}/investment-tracking/post-events/{event_id}/judgments",
        status_code=201,
    )
    def create_investment_post_judgment(
        dataset_id: str,
        event_id: str,
        request: InvestmentPostJudgmentInput,
    ) -> dict[str, Any]:
        collection_db = _require_project_collection(dataset_id)
        try:
            judgment = service.create_post_judgment(
                collection_db,
                dataset_id,
                event_id,
                decision=request.decision,
                note=request.note,
                replacement_observation_ids=request.replacement_observation_ids,
                actor=_actor(),
            )
            event = service.get_post_event(collection_db, dataset_id, event_id)
            baseline = (
                service.get_current_baseline(collection_db, dataset_id)
                if judgment["result_baseline_version_id"]
                else None
            )
        except Exception as exc:
            raise _domain_http_error(exc) from exc
        _refresh_portfolio_projection(collection_db, dataset_id)
        return {
            "judgment": judgment,
            "event": event,
            "baseline": _public_baseline(baseline),
        }

    return router
