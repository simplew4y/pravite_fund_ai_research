"""HTTP routes for the first phase of investment target tracking."""

from __future__ import annotations

import os
import re
import sqlite3
import unicodedata
from datetime import date
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import AliasChoices, BaseModel, ConfigDict, Field

from omnigent.server import private_fund_investment_tracking as service
from omnigent.server.auth import AuthProvider
from omnigent.server.private_fund_tenant import (
    current_dataset_root,
    current_tenant,
    tenant_scope_dependency,
)

_REPOSITORY_ROOT = Path(__file__).resolve().parents[4]
_DEFAULT_DATASET_ROOT = _REPOSITORY_ROOT / "output" / "private_fund_datasets"
_DATASET_ID_PATTERN = re.compile(r"^[\w\u3400-\u9fff.-]{1,160}$", re.UNICODE)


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
    field_updates: list[InvestmentBaselineFieldRevisionInput] = Field(
        min_length=1, max_length=500
    )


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


def _actor() -> str:
    tenant = current_tenant()
    return tenant.user_id if tenant is not None else ""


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

    @router.get("/private-fund/projects/{dataset_id}/investment-tracking/target")
    def get_investment_target(dataset_id: str) -> dict[str, Any]:
        collection_db = _require_project_collection(dataset_id)
        target = service.get_target(collection_db, dataset_id)
        if target is None:
            raise HTTPException(status_code=404, detail="Investment tracking target not found.")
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
            view = request.view if request is not None else "all"
            if view not in {"all", "decision"}:
                raise ValueError("unsupported candidate view")
            from omnigent.server.private_fund_investment_extraction import (
                extract_investment_candidates as extract,
            )

            extraction = extract(
                collection_db,
                dataset_id,
                document_ids=request.document_ids if request is not None else None,
                llm_client=None,
            )
            if isinstance(extraction, dict):
                raw_candidates = extraction.get("candidates") or []
                summary = extraction.get("summary") or {}
            else:
                raw_candidates = extraction
                summary = {}
            if not isinstance(raw_candidates, list):
                raise ValueError("investment extraction returned invalid candidates")
            replace_unreviewed = request is None or request.document_ids is None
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
            if not isinstance(summary, dict):
                summary = {"detail": str(summary)}
            if view == "decision":
                candidates = service.list_decision_candidates(collection_db, dataset_id)
                summary = {
                    **summary,
                    "raw_candidate_count": len(raw_candidates),
                    "candidate_count": len(candidates),
                }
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

    @router.get(
        "/private-fund/projects/{dataset_id}/investment-tracking/daily-snapshots/latest"
    )
    def get_latest_investment_daily_snapshot(dataset_id: str) -> dict[str, Any]:
        collection_db = _require_project_collection(dataset_id)
        try:
            snapshot = service.get_latest_daily_snapshot(collection_db, dataset_id)
        except Exception as exc:
            raise _domain_http_error(exc) from exc
        return {"snapshot": snapshot}

    @router.post(
        "/private-fund/projects/{dataset_id}/investment-tracking/daily-snapshots/sync"
    )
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
        return {
            "judgment": judgment,
            "event": event,
            "baseline": _public_baseline(baseline),
        }

    return router
