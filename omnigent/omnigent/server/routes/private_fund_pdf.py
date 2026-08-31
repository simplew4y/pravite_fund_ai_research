"""Local private-fund PDF research routes.

These endpoints intentionally run a direct PDF flow: register one local PDF,
extract native page text, answer against temporary page-paragraph evidence, and
generate a memo PDF. They do not build a persistent chunk index.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import secrets
import shutil
import sqlite3
import subprocess
import sys
import threading
import unicodedata
from dataclasses import asdict, dataclass, is_dataclass
from datetime import datetime, timezone
from html.parser import HTMLParser
from pathlib import Path
from typing import Annotated, Any
from urllib.parse import unquote_plus, urlencode

from fastapi import (
    APIRouter,
    BackgroundTasks,
    Depends,
    HTTPException,
    Query,
    Request,
    UploadFile,
)
from fastapi import (
    File as FastApiFile,
)
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from omnigent.runtime.policies.builder import load_session_usage
from omnigent.server import (
    private_fund_investment_agent,
    private_fund_investment_tracking,
    private_fund_source_folders,
    private_fund_tracking,
    private_fund_valuation_agent,
    private_fund_valuation_tracking,
    private_fund_workflow,
)
from omnigent.server.auth import AuthProvider
from omnigent.server.private_fund_tenant import (
    bind_tenant_job_payload,
    current_dataset_root,
    current_tenant,
    tenant_job_payload,
    tenant_scope_dependency,
)
from omnigent.server.routes._auth_helpers import require_user
from omnigent.stores.conversation_store import ConversationStore

_logger = logging.getLogger(__name__)

_PRIVATE_FUND_ROOT = Path(__file__).resolve().parents[4]
_PRIVATE_FUND_SRC = _PRIVATE_FUND_ROOT / "src"
if str(_PRIVATE_FUND_SRC) not in sys.path:
    sys.path.insert(0, str(_PRIVATE_FUND_SRC))

from pdf_research_demo.demo import ChatClient, MemoDraft, PdfResearchDemo  # noqa: E402
from pdf_research_demo.llm import (  # noqa: E402
    LLMConfig,
    OpenAICompatibleChatClient,
    load_llm_config,
)
from pdf_research_demo.memo_pdf import render_memo_pdf  # noqa: E402
from pdf_research_demo.models import Citation  # noqa: E402

DEFAULT_PDF_PATH = (
    _PRIVATE_FUND_ROOT
    / "output/private_fund_datasets/ygdy/raw/阳光电源300274近况交流会260701_原文.pdf"
)
SOURCE_RENDER_DIR = _PRIVATE_FUND_ROOT / "output/pdf_sources"
SOURCE_RENDER_DPI = 144
DATASET_WORKSPACE_DIR = _PRIVATE_FUND_ROOT / "output/private_fund_datasets"
# Older dataset indexes used the generic ``excel`` type while newer ones
# persist the concrete extension.  Citation resolution must support both or a
# valid workbook can be cited by the model but rejected by the source viewer.
EXCEL_FILE_TYPES = {"xlsx", "xls", "xlsm", "csv", "excel"}
EXCEL_MAX_ROW = 1_048_576
EXCEL_MAX_COLUMN = 16_384
EXCEL_SOURCE_MAX_GRID_CELLS = 4_000
EXCEL_SOURCE_MAX_ROWS = 200
EXCEL_SOURCE_MAX_COLUMNS = 80
EXCEL_SOURCE_NEARBY_RADIUS = 8
PROJECT_UPLOADS_DIRNAME = "_uploads"
PROJECT_UPLOADS_MARKER = ".source-initialized"
GLOBAL_UPLOADS_DIRNAME = "_inbox"
GLOBAL_UPLOAD_FILE_LIMIT_BYTES = 256 * 1024 * 1024
GLOBAL_UPLOAD_BATCH_LIMIT_BYTES = 1024 * 1024 * 1024
GLOBAL_UPLOAD_AUTO_MATCH_THRESHOLD = 0.92
GLOBAL_UPLOAD_AUTO_MATCH_MARGIN = 0.12
GLOBAL_UPLOAD_AUTO_CREATE_THRESHOLD = 0.92
PRIVATE_FUND_PROJECT_LABEL_ID = "private_fund.dataset_id"
PRIVATE_FUND_PROJECT_LABEL_NAME = "private_fund.dataset_name"
SUPPORTED_PROJECT_UPLOAD_SUFFIXES = {
    ".pdf",
    ".xlsx",
    ".xlsm",
    ".docx",
    ".pptx",
    ".csv",
    ".md",
    ".markdown",
    ".txt",
}
_PRIVATE_FUND_PIPELINE_JOBS_LOCK = threading.Lock()
_GLOBAL_UPLOAD_PROJECTS_LOCK = threading.Lock()
_PRIVATE_FUND_PIPELINE_JOBS: dict[str, dict[str, Any]] = {}
_PROJECT_USAGE_PAGE_SIZE = 1000
_PROJECT_USAGE_TOKEN_KEYS = (
    "input_tokens",
    "output_tokens",
    "total_tokens",
    "cache_read_input_tokens",
    "cache_creation_input_tokens",
)


@dataclass(frozen=True)
class _BboxWord:
    text: str
    x_min: float
    y_min: float
    x_max: float
    y_max: float


@dataclass(frozen=True)
class _BboxLine:
    text: str
    x_min: float
    y_min: float
    x_max: float
    y_max: float


@dataclass(frozen=True)
class _LineBlock:
    start: int
    end: int
    speaker_id: str | None


@dataclass(frozen=True)
class _DatasetPdfChunk:
    evidence_id: str
    doc_id: str
    chunk_id: str
    chunk_index: int
    content_type: str
    content: str
    citation: str
    bbox: Any
    match_score: float


class _PdfBboxParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.page_width = 0.0
        self.page_height = 0.0
        self.words: list[_BboxWord] = []
        self._word_attrs: dict[str, str] | None = None
        self._word_text: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attr_map = {key.lower(): value for key, value in attrs if value is not None}
        if tag.lower() == "page":
            self.page_width = _safe_float(attr_map.get("width"), 0.0)
            self.page_height = _safe_float(attr_map.get("height"), 0.0)
        elif tag.lower() == "word":
            self._word_attrs = attr_map
            self._word_text = []

    def handle_data(self, data: str) -> None:
        if self._word_attrs is not None:
            self._word_text.append(data)

    def handle_endtag(self, tag: str) -> None:
        if tag.lower() != "word" or self._word_attrs is None:
            return
        text = "".join(self._word_text).strip()
        attrs = self._word_attrs
        self._word_attrs = None
        self._word_text = []
        if not text:
            return
        self.words.append(
            _BboxWord(
                text=text,
                x_min=_safe_float(attrs.get("xmin"), 0.0),
                y_min=_safe_float(attrs.get("ymin"), 0.0),
                x_max=_safe_float(attrs.get("xmax"), 0.0),
                y_max=_safe_float(attrs.get("ymax"), 0.0),
            )
        )


class RegisterPdfRequest(BaseModel):
    pdf_path: str
    company_name: str | None = "阳光电源"
    ticker: str | None = "300274"


class AskPdfRequest(BaseModel):
    question: str
    top_k: int = 3


class MemoRequest(BaseModel):
    company_name: str | None = None
    ticker: str | None = None


class CreateProjectRequest(BaseModel):
    name: str
    dataset_id: str | None = None
    company_name: str | None = ""
    company_ticker: str | None = ""


class UpdateProjectRequest(BaseModel):
    name: str
    company_name: str | None = ""
    company_ticker: str | None = ""


class RunProjectPipelineRequest(BaseModel):
    reset: bool = False
    recursive: bool = True


class DeleteProjectFilesRequest(BaseModel):
    file_names: list[str] = Field(default_factory=list)


class RouteGlobalUploadRequest(BaseModel):
    dataset_id: str


class CreateSourceFolderRequest(BaseModel):
    name: str


class RenameSourceFolderRequest(BaseModel):
    name: str


class MoveSourceFolderFileRequest(BaseModel):
    file_name: str
    folder_id: str | None = None


class DeleteResearchAssetsRequest(BaseModel):
    asset_ids: list[str] = Field(default_factory=list)


class SelectResearchNodeRequest(BaseModel):
    node_id: str


class StartResearchNodeRequest(BaseModel):
    prompt_snapshot: str | None = None
    model_name: str | None = None


class CompleteResearchNodeRequest(BaseModel):
    output_markdown: str
    structured_output: dict[str, Any] | None = None
    evidence_ids: list[str] = Field(default_factory=list)
    source_response_id: str | None = None
    model_name: str | None = None


class AddResearchAssumptionRequest(BaseModel):
    content: str
    source_response_id: str | None = None


class CreateResearchReportRequest(BaseModel):
    title: str | None = None
    report_type: str = "investment_memo"


class SetResearchContextRequest(BaseModel):
    node_ids: list[str] = Field(default_factory=list)


class SaveResearchAssetRequest(BaseModel):
    asset_type: str = "information"
    title: str
    summary: str = ""
    content_markdown: str
    source_response_id: str | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)
    tags: list[str] = Field(default_factory=list)


class SetResearchAssetContextRequest(BaseModel):
    asset_ids: list[str] = Field(default_factory=list)


class CreateResearchWatchRuleRequest(BaseModel):
    name: str
    target_type: str
    target_item_id: str = ""
    query: dict[str, Any] = Field(default_factory=dict)
    min_priority: str = "medium"
    frequency: str = "on_ingest"
    active: bool = True


class UpdateResearchWatchRuleRequest(BaseModel):
    name: str | None = None
    target_type: str | None = None
    target_item_id: str | None = None
    query: dict[str, Any] | None = None
    min_priority: str | None = None
    frequency: str | None = None
    active: bool | None = None


class ResearchItemGovernanceRequest(BaseModel):
    item_ids: list[str] = Field(default_factory=list, min_length=1, max_length=500)


class UpdateResearchAlertRequest(BaseModel):
    status: str
    snoozed_until: str = ""


class UpdateValuationWatchRuleRequest(BaseModel):
    active: bool | None = None
    min_materiality: str | None = None


class UpdateValuationAlertRequest(BaseModel):
    status: str
    snoozed_until: str = ""


class RunValuationAgentAnalysisRequest(BaseModel):
    base_model_version_id: str = ""
    comparison_model_version_id: str = ""
    focus: str = Field(default="", max_length=2000)


class UpdateValuationModelIdentityRequest(BaseModel):
    company_name: str = Field(default="", max_length=240)
    company_ticker: str = Field(default="", max_length=40)
    change_source: str = Field(default="manual_entry", max_length=80)


def _jsonable(value: Any) -> Any:
    if hasattr(value, "to_dict"):
        return _jsonable(value.to_dict())
    if is_dataclass(value):
        return _jsonable(asdict(value))
    if isinstance(value, Path):
        return str(value)
    if isinstance(value, dict):
        return {key: _jsonable(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_jsonable(item) for item in value]
    if isinstance(value, tuple):
        return [_jsonable(item) for item in value]
    return value


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _safe_dataset_id(value: str, fallback: str = "dataset") -> str:
    text = unicodedata.normalize("NFKC", value or "")
    text = re.sub(r"[^\w\u4e00-\u9fff.-]+", "_", text, flags=re.UNICODE)
    text = text.strip("._-")
    return text or fallback


def _safe_upload_name(name: str | None) -> str:
    raw = Path(name or "upload").name.strip() or "upload"
    raw = unicodedata.normalize("NFKC", raw)
    raw = re.sub(r"[/\\:\0]+", "_", raw)
    raw = raw.strip(" .") or "upload"
    suffix = Path(raw).suffix.lower()
    if suffix not in SUPPORTED_PROJECT_UPLOAD_SUFFIXES:
        supported = ", ".join(sorted(SUPPORTED_PROJECT_UPLOAD_SUFFIXES))
        raise HTTPException(
            status_code=400, detail=f"Unsupported file type. Supported: {supported}"
        )
    return raw


def _project_uploads_root(workspace_root: Path | None = None) -> Path:
    root = workspace_root or _dataset_workspace_root()
    return root / PROJECT_UPLOADS_DIRNAME


def _project_uploads_dir(dataset_id: str, workspace_root: Path | None = None) -> Path:
    return _project_uploads_root(workspace_root) / _safe_dataset_id(dataset_id)


def _project_uploads_initialized(directory: Path) -> bool:
    return (directory / PROJECT_UPLOADS_MARKER).is_file() or bool(_supported_files_in(directory))


def _project_dataset_root(dataset_id: str, workspace_root: Path | None = None) -> Path:
    root = workspace_root or _dataset_workspace_root()
    return root / _safe_dataset_id(dataset_id)


def _supported_files_in(directory: Path) -> list[Path]:
    if not directory.is_dir():
        return []
    return sorted(
        (
            path
            for path in directory.glob("*")
            if path.is_file()
            and path.suffix.lower() in SUPPORTED_PROJECT_UPLOAD_SUFFIXES
            and not path.name.startswith(".")
        ),
        key=lambda path: path.name.lower(),
    )


def _connect_global_registry(workspace_root: Path | None = None) -> sqlite3.Connection:
    workspace = workspace_root or _dataset_workspace_root()
    ingest = _private_fund_ingest_module()
    conn = ingest.connect_sqlite(workspace / "datasets.sqlite3")
    ingest.ensure_global_schema(conn)
    return conn


def _global_uploads_root(workspace_root: Path | None = None) -> Path:
    return (workspace_root or _dataset_workspace_root()) / GLOBAL_UPLOADS_DIRNAME


def _normalized_identity(value: str) -> str:
    text = unicodedata.normalize("NFKC", str(value or "")).casefold()
    text = re.sub(r"[^\w\u3400-\u9fff]+", "", text, flags=re.UNICODE)
    for suffix in (
        "股份有限公司",
        "有限责任公司",
        "有限公司",
        "corporation",
        "incorporated",
        "holdings",
        "limited",
        "corp",
        "inc",
        "ltd",
    ):
        normalized_suffix = re.sub(r"\W+", "", suffix.casefold())
        if text.endswith(normalized_suffix) and len(text) > len(normalized_suffix):
            text = text[: -len(normalized_suffix)]
            break
    return text


def _normalized_ticker(value: str) -> str:
    text = re.sub(r"[^A-Za-z0-9]+", "", str(value or "")).upper()
    for suffix in ("SZ", "SH", "BJ", "HK", "OQ", "US", "CH", "PA", "DE", "L", "N"):
        if text.endswith(suffix) and len(text) > len(suffix) + 1:
            return text[: -len(suffix)]
    return text


def _identities_match(left: str, right: str) -> bool:
    left_key = _normalized_identity(left)
    right_key = _normalized_identity(right)
    if not left_key or not right_key:
        return False
    if left_key == right_key:
        return True
    min_length = min(len(left_key), len(right_key))
    return min_length >= 4 and (left_key in right_key or right_key in left_key)


@dataclass(frozen=True)
class _GlobalUploadIdentity:
    company_name: str = ""
    company_ticker: str = ""
    company_confidence: float = 0.0
    ticker_confidence: float = 0.0
    method: str = "not_detected"


def _clean_filename_company_name(value: str) -> str:
    text = unquote_plus(unicodedata.normalize("NFKC", value or ""))
    return re.sub(r"[_\s]+", " ", text).strip(" ._-")


def _filename_global_upload_identity(filename: str) -> _GlobalUploadIdentity:
    stem = unicodedata.normalize("NFKC", Path(filename).stem)
    stem = re.sub(r"^\d{10,}[_\s-]+", "", stem)
    structured = re.match(
        r"^(?P<company>.+?)_(?P<symbol>[A-Za-z0-9]{1,12})"
        r"(?:_[A-Za-z])?\.(?P<market>[A-Za-z]{1,5})(?:_|$)",
        stem,
    )
    if structured:
        company = _clean_filename_company_name(structured.group("company"))
        ticker = f"{structured.group('symbol').upper()}.{structured.group('market').upper()}"
        return _GlobalUploadIdentity(
            company_name=company,
            company_ticker=ticker,
            company_confidence=0.995,
            ticker_confidence=0.995,
            method="structured_filename",
        )

    compact_chinese = re.match(
        r"^(?P<company>[\u3400-\u9fff·（）()]{2,30}?)(?P<symbol>\d{6})(?=\D|$)",
        stem,
    )
    if compact_chinese:
        return _GlobalUploadIdentity(
            company_name=compact_chinese.group("company"),
            company_ticker=compact_chinese.group("symbol"),
            company_confidence=0.99,
            ticker_confidence=0.99,
            method="filename_company_ticker",
        )

    chinese_company = re.match(
        r"^(?P<company>[\u3400-\u9fff·（）()]{2,30}?)(?="
        r"(?:20\d{2}|年度|近况|交流|调研|研究|报告|纪要|[-_]))",
        stem,
    )
    ticker_match = re.search(
        r"(?<!\d)(?P<symbol>\d{6})(?:[ ._-]*(?P<market>CH|HK|SZ|SH|BJ))?(?!\d)",
        stem,
        flags=re.IGNORECASE,
    )
    company_name = chinese_company.group("company") if chinese_company else ""
    company_ticker = ""
    if ticker_match:
        company_ticker = ticker_match.group("symbol")
        if ticker_match.group("market"):
            company_ticker += f".{ticker_match.group('market').upper()}"
    if company_name or company_ticker:
        return _GlobalUploadIdentity(
            company_name=company_name,
            company_ticker=company_ticker,
            company_confidence=0.97 if company_name else 0.0,
            ticker_confidence=0.97 if company_ticker else 0.0,
            method=(
                "filename_company_ticker"
                if company_name and company_ticker
                else "filename_company"
                if company_name
                else "filename_ticker"
            ),
        )
    return _GlobalUploadIdentity()


def _global_upload_identity(classification: Any, filename: str) -> _GlobalUploadIdentity:
    filename_identity = _filename_global_upload_identity(filename)
    classified_name = str(getattr(classification, "company_name", "") or "").strip()
    classified_ticker = str(getattr(classification, "company_ticker", "") or "").strip()
    classified_confidence = float(getattr(classification, "company_confidence", 0) or 0)
    filename_and_document_agree = bool(
        filename_identity.company_name
        and classified_name
        and _identities_match(filename_identity.company_name, classified_name)
    )
    if filename_and_document_agree:
        company_name = classified_name
        company_confidence = max(filename_identity.company_confidence, classified_confidence)
    else:
        company_name = filename_identity.company_name or classified_name
        company_confidence = (
            filename_identity.company_confidence
            if filename_identity.company_name
            else classified_confidence
        )
    company_ticker = filename_identity.company_ticker or classified_ticker
    ticker_confidence = (
        filename_identity.ticker_confidence
        if filename_identity.company_ticker
        else classified_confidence
        if classified_ticker
        else 0.0
    )
    methods = [
        value
        for value in (
            filename_identity.method if filename_identity.method != "not_detected" else "",
            str(getattr(classification, "company_method", "") or ""),
        )
        if value
    ]
    return _GlobalUploadIdentity(
        company_name=company_name,
        company_ticker=company_ticker,
        company_confidence=company_confidence,
        ticker_confidence=ticker_confidence,
        method="+".join(dict.fromkeys(methods)) or "not_detected",
    )


def _cluster_global_upload_identities(
    identified: list[tuple[sqlite3.Row, _GlobalUploadIdentity]],
) -> list[list[tuple[sqlite3.Row, _GlobalUploadIdentity]]]:
    parents = list(range(len(identified)))

    def find(index: int) -> int:
        while parents[index] != index:
            parents[index] = parents[parents[index]]
            index = parents[index]
        return index

    def union(left: int, right: int) -> None:
        left_root = find(left)
        right_root = find(right)
        if left_root != right_root:
            parents[right_root] = left_root

    for left_index, (_left_item, left) in enumerate(identified):
        for right_index in range(left_index + 1, len(identified)):
            right = identified[right_index][1]
            same_ticker = bool(
                left.company_ticker
                and right.company_ticker
                and _normalized_ticker(left.company_ticker)
                == _normalized_ticker(right.company_ticker)
            )
            same_company = bool(
                left.company_name
                and right.company_name
                and _identities_match(left.company_name, right.company_name)
            )
            if same_ticker or same_company:
                union(left_index, right_index)

    groups: dict[int, list[tuple[sqlite3.Row, _GlobalUploadIdentity]]] = {}
    for index, entry in enumerate(identified):
        groups.setdefault(find(index), []).append(entry)
    return list(groups.values())


def _merge_global_upload_identity(
    group: list[tuple[sqlite3.Row, _GlobalUploadIdentity]],
) -> _GlobalUploadIdentity:
    identities = [identity for _item, identity in group]
    names = sorted(
        (identity for identity in identities if identity.company_name),
        key=lambda identity: (-identity.company_confidence, -len(identity.company_name)),
    )
    tickers = sorted(
        (identity for identity in identities if identity.company_ticker),
        key=lambda identity: (
            -identity.ticker_confidence,
            -int("." in identity.company_ticker),
            -len(identity.company_ticker),
        ),
    )
    methods = [identity.method for identity in identities if identity.method != "not_detected"]
    return _GlobalUploadIdentity(
        company_name=names[0].company_name if names else "",
        company_ticker=tickers[0].company_ticker if tickers else "",
        company_confidence=names[0].company_confidence if names else 0.0,
        ticker_confidence=tickers[0].ticker_confidence if tickers else 0.0,
        method="+".join(dict.fromkeys(methods)) or "not_detected",
    )


def _project_routing_aliases(row: sqlite3.Row) -> list[str]:
    aliases = [str(row["company_name"] or ""), str(row["name"] or "")]
    try:
        metadata = json.loads(str(row["metadata_json"] or "{}"))
    except (TypeError, ValueError, json.JSONDecodeError):
        metadata = {}
    configured = metadata.get("company_aliases") if isinstance(metadata, dict) else None
    if isinstance(configured, list):
        aliases.extend(str(value) for value in configured if str(value).strip())
    return list(dict.fromkeys(value.strip() for value in aliases if value.strip()))


def _canonical_global_upload_project(
    identity: _GlobalUploadIdentity,
    project_rows: list[sqlite3.Row],
) -> tuple[sqlite3.Row, float, str] | None:
    ticker_key = _normalized_ticker(identity.company_ticker)
    if ticker_key:
        ticker_matches = [
            row
            for row in project_rows
            if _normalized_ticker(str(row["company_ticker"] or "")) == ticker_key
        ]
        if ticker_matches:
            ticker_matches.sort(
                key=lambda row: (str(row["created_at"] or ""), str(row["dataset_id"]))
            )
            return ticker_matches[0], 0.995, "ticker_exact"

    if identity.company_name:
        company_matches = [
            row
            for row in project_rows
            if any(
                _identities_match(identity.company_name, alias)
                for alias in _project_routing_aliases(row)
            )
        ]
        if company_matches:
            company_matches.sort(
                key=lambda row: (str(row["created_at"] or ""), str(row["dataset_id"]))
            )
            return company_matches[0], 0.98, "company_identity"
    return None


def _merge_project_identity_metadata(
    row: sqlite3.Row,
    identity: _GlobalUploadIdentity,
    aliases: list[str],
) -> sqlite3.Row:
    try:
        metadata = json.loads(str(row["metadata_json"] or "{}"))
    except (TypeError, ValueError, json.JSONDecodeError):
        metadata = {}
    if not isinstance(metadata, dict):
        metadata = {}
    existing_aliases = metadata.get("company_aliases")
    combined_aliases = [
        str(value).strip()
        for value in [
            *(existing_aliases if isinstance(existing_aliases, list) else []),
            *aliases,
            identity.company_name,
        ]
        if str(value).strip()
    ]
    metadata["company_aliases"] = list(dict.fromkeys(str(value) for value in combined_aliases))
    metadata.setdefault("source", "global_upload_auto")
    dataset_id = str(row["dataset_id"])
    with _connect_global_registry() as conn:
        conn.execute(
            """
            UPDATE datasets
            SET company_name = ?, company_ticker = ?, metadata_json = ?, updated_at = ?
            WHERE dataset_id = ?
            """,
            (
                str(row["company_name"] or identity.company_name),
                str(row["company_ticker"] or identity.company_ticker),
                json.dumps(metadata, ensure_ascii=False),
                _now_iso(),
                dataset_id,
            ),
        )
        conn.commit()
        refreshed = conn.execute(
            "SELECT * FROM datasets WHERE dataset_id = ?", (dataset_id,)
        ).fetchone()
    if refreshed is None:
        raise RuntimeError(f"Auto-routed project disappeared: {dataset_id}")
    return refreshed


def _auto_project_dataset_id(identity: _GlobalUploadIdentity) -> str:
    seed = identity.company_ticker.lower() or identity.company_name
    base = _safe_dataset_id(seed, fallback=f"company-{secrets.token_hex(4)}")
    with _connect_global_registry() as conn:
        existing_ids = {
            str(row[0]) for row in conn.execute("SELECT dataset_id FROM datasets").fetchall()
        }
    candidate = base
    suffix = 2
    while candidate in existing_ids:
        candidate = f"{base}-{suffix}"
        suffix += 1
    return candidate


def _ensure_global_upload_project(
    identity: _GlobalUploadIdentity,
    aliases: list[str],
) -> tuple[sqlite3.Row, float, str] | None:
    with _GLOBAL_UPLOAD_PROJECTS_LOCK:
        with _connect_global_registry() as conn:
            project_rows = conn.execute(
                "SELECT * FROM datasets ORDER BY created_at, dataset_id"
            ).fetchall()
        existing = _canonical_global_upload_project(identity, project_rows)
        if existing is not None:
            row, score, method = existing
            return _merge_project_identity_metadata(row, identity, aliases), score, method

        if (
            not identity.company_name
            or identity.company_confidence < GLOBAL_UPLOAD_AUTO_CREATE_THRESHOLD
        ):
            return None
        dataset_id = _auto_project_dataset_id(identity)
        _create_project_row(
            CreateProjectRequest(
                dataset_id=dataset_id,
                name=identity.company_name,
                company_name=identity.company_name,
                company_ticker=identity.company_ticker,
            ),
            metadata_source="global_upload_auto",
            company_aliases=aliases,
        )
        row = _project_row(dataset_id)
        if row is None:
            raise RuntimeError(f"Auto-created project was not persisted: {dataset_id}")
        return row, 1.0, "auto_created"


def _global_upload_project_candidate(
    row: sqlite3.Row,
    *,
    score: float,
    method: str,
) -> dict[str, Any]:
    return {
        "dataset_id": str(row["dataset_id"]),
        "project_name": str(row["name"]),
        "company_name": str(row["company_name"] or row["name"] or ""),
        "company_ticker": str(row["company_ticker"] or ""),
        "score": round(score, 4),
        "method": method,
    }


def _match_global_upload_projects(
    classification: Any,
    filename: str,
    project_rows: list[sqlite3.Row],
) -> list[dict[str, Any]]:
    detected_company = str(getattr(classification, "company_name", "") or "")
    detected_ticker = _normalized_ticker(str(getattr(classification, "company_ticker", "") or ""))
    company_confidence = float(getattr(classification, "company_confidence", 0) or 0)
    filename_key = _normalized_identity(filename)
    generic_names = {
        "project",
        "newproject",
        "dataset",
        "research",
        "项目",
        "新项目",
        "研究项目",
        "ces",
        "test",
    }
    candidates: list[dict[str, Any]] = []
    for row in project_rows:
        score = 0.0
        methods: list[str] = []
        project_ticker = _normalized_ticker(str(row["company_ticker"] or ""))
        if detected_ticker and project_ticker and detected_ticker == project_ticker:
            score = 0.99
            methods.append("ticker_exact")
        elif project_ticker and project_ticker in re.sub(r"[^A-Za-z0-9]+", "", filename).upper():
            score = max(score, 0.97)
            methods.append("filename_ticker")

        aliases = _project_routing_aliases(row)
        for alias in aliases:
            alias_key = _normalized_identity(alias)
            if not alias_key:
                continue
            if detected_company and _identities_match(detected_company, alias):
                score = max(score, min(0.98, company_confidence + 0.02))
                methods.append("company_identity")
            if (
                alias_key not in generic_names
                and len(alias_key) >= (2 if re.search(r"[\u3400-\u9fff]", alias_key) else 4)
                and alias_key in filename_key
            ):
                score = max(score, 0.96)
                methods.append("filename_company")

        if score <= 0:
            continue
        candidates.append(
            {
                "dataset_id": str(row["dataset_id"]),
                "project_name": str(row["name"]),
                "company_name": str(row["company_name"] or row["name"] or ""),
                "company_ticker": str(row["company_ticker"] or ""),
                "score": round(score, 4),
                "method": "+".join(dict.fromkeys(methods)),
            }
        )
    candidates.sort(key=lambda item: (-float(item["score"]), item["project_name"]))
    return candidates[:8]


def _select_automatic_global_upload_project(
    candidates: list[dict[str, Any]],
) -> dict[str, Any] | None:
    if not candidates:
        return None
    top = candidates[0]
    runner_up = float(candidates[1]["score"]) if len(candidates) > 1 else 0.0
    if (
        float(top["score"]) < GLOBAL_UPLOAD_AUTO_MATCH_THRESHOLD
        or float(top["score"]) - runner_up < GLOBAL_UPLOAD_AUTO_MATCH_MARGIN
    ):
        return None
    return top


_GLOBAL_UPLOAD_ITEM_UPDATE_FIELDS = {
    "status",
    "company_name",
    "company_ticker",
    "company_confidence",
    "company_detection_method",
    "matched_dataset_id",
    "project_match_confidence",
    "project_match_method",
    "candidate_projects_json",
    "pipeline_job_id",
    "error_message",
}


def _update_global_upload_item(item_id: str, **values: Any) -> None:
    invalid = set(values) - _GLOBAL_UPLOAD_ITEM_UPDATE_FIELDS
    if invalid:
        raise ValueError(f"Unsupported global-upload fields: {sorted(invalid)}")
    if not values:
        return
    values["updated_at"] = _now_iso()
    assignments = ", ".join(f"{key} = ?" for key in values)
    with _connect_global_registry() as conn:
        conn.execute(
            f"UPDATE private_fund_upload_items SET {assignments} WHERE item_id = ?",
            (*values.values(), item_id),
        )
        conn.commit()


def _set_global_upload_batch_status(
    batch_id: str,
    status: str,
    *,
    message: str = "",
    finished: bool = False,
) -> None:
    with _connect_global_registry() as conn:
        conn.execute(
            """
            UPDATE private_fund_upload_batches
            SET status = ?, message = ?, updated_at = ?, finished_at = ?
            WHERE batch_id = ?
            """,
            (status, message, _now_iso(), _now_iso() if finished else None, batch_id),
        )
        conn.commit()


def _global_upload_batch_payload(batch_id: str) -> dict[str, Any] | None:
    with _connect_global_registry() as conn:
        batch = conn.execute(
            "SELECT * FROM private_fund_upload_batches WHERE batch_id = ?", (batch_id,)
        ).fetchone()
        if batch is None:
            return None
        rows = conn.execute(
            """
            SELECT * FROM private_fund_upload_items
            WHERE batch_id = ? ORDER BY created_at, original_filename
            """,
            (batch_id,),
        ).fetchall()
        projects = {
            str(row["dataset_id"]): str(row["name"])
            for row in conn.execute("SELECT dataset_id, name FROM datasets").fetchall()
        }
    items: list[dict[str, Any]] = []
    counts: dict[str, int] = {}
    for row in rows:
        status = str(row["status"])
        counts[status] = counts.get(status, 0) + 1
        try:
            candidates = json.loads(str(row["candidate_projects_json"] or "[]"))
        except (TypeError, ValueError, json.JSONDecodeError):
            candidates = []
        matched_dataset_id = str(row["matched_dataset_id"] or "") or None
        items.append(
            {
                "item_id": row["item_id"],
                "batch_id": row["batch_id"],
                "file_name": row["original_filename"],
                "file_type": row["file_type"],
                "size": int(row["file_size"] or 0),
                "checksum": row["checksum"],
                "status": status,
                "company_name": row["company_name"] or "",
                "company_ticker": row["company_ticker"] or "",
                "company_confidence": float(row["company_confidence"] or 0),
                "company_detection_method": row["company_detection_method"] or "",
                "matched_dataset_id": matched_dataset_id,
                "matched_project_name": projects.get(matched_dataset_id or "", ""),
                "project_match_confidence": float(row["project_match_confidence"] or 0),
                "project_match_method": row["project_match_method"] or "",
                "candidate_projects": candidates if isinstance(candidates, list) else [],
                "pipeline_job_id": row["pipeline_job_id"],
                "error_message": row["error_message"],
                "created_at": row["created_at"],
                "updated_at": row["updated_at"],
            }
        )
    return {
        "batch_id": batch["batch_id"],
        "status": batch["status"],
        "file_count": int(batch["file_count"] or 0),
        "message": batch["message"] or "",
        "counts": counts,
        "items": items,
        "created_at": batch["created_at"],
        "updated_at": batch["updated_at"],
        "finished_at": batch["finished_at"],
    }


def _list_global_upload_items_payload(status: str = "needs_review") -> list[dict[str, Any]]:
    with _connect_global_registry() as conn:
        batch_ids = [
            str(row[0])
            for row in conn.execute(
                """
                SELECT DISTINCT batch_id FROM private_fund_upload_items
                WHERE status = ? ORDER BY updated_at DESC
                """,
                (status,),
            ).fetchall()
        ]
    items: list[dict[str, Any]] = []
    for batch_id in batch_ids:
        payload = _global_upload_batch_payload(batch_id)
        if payload:
            items.extend(item for item in payload["items"] if item["status"] == status)
    return items


def _list_global_upload_batches_payload(limit: int = 20) -> list[dict[str, Any]]:
    with _connect_global_registry() as conn:
        batch_ids = [
            str(row[0])
            for row in conn.execute(
                """
                SELECT batch_id FROM private_fund_upload_batches
                ORDER BY updated_at DESC LIMIT ?
                """,
                (max(1, min(limit, 100)),),
            ).fetchall()
        ]
    return [
        payload
        for batch_id in batch_ids
        if (payload := _global_upload_batch_payload(batch_id)) is not None
    ]


def _create_global_upload_batch(files: list[UploadFile]) -> dict[str, Any]:
    if not files:
        raise HTTPException(status_code=400, detail="At least one file is required.")
    safe_names = [_safe_upload_name(uploaded.filename) for uploaded in files]
    batch_id = f"upload_{secrets.token_hex(10)}"
    batch_dir = _global_uploads_root() / batch_id
    batch_dir.mkdir(parents=True, exist_ok=False)
    now = _now_iso()
    total_size = 0
    try:
        with _connect_global_registry() as conn:
            conn.execute(
                """
                INSERT INTO private_fund_upload_batches (
                    batch_id, status, file_count, message, created_at, updated_at, finished_at
                ) VALUES (?, 'queued', ?, ?, ?, ?, NULL)
                """,
                (
                    batch_id,
                    len(files),
                    "Files uploaded; company identification is queued.",
                    now,
                    now,
                ),
            )
            for uploaded, filename in zip(files, safe_names, strict=True):
                item_id = f"file_{secrets.token_hex(10)}"
                staged_path = batch_dir / f"{item_id}{Path(filename).suffix.lower()}"
                digest = hashlib.sha256()
                size = 0
                with staged_path.open("wb") as destination:
                    while chunk := uploaded.file.read(1024 * 1024):
                        size += len(chunk)
                        total_size += len(chunk)
                        if size > GLOBAL_UPLOAD_FILE_LIMIT_BYTES:
                            raise HTTPException(
                                status_code=413,
                                detail=f"Uploaded file is too large: {filename}",
                            )
                        if total_size > GLOBAL_UPLOAD_BATCH_LIMIT_BYTES:
                            raise HTTPException(
                                status_code=413, detail="Upload batch is too large."
                            )
                        digest.update(chunk)
                        destination.write(chunk)
                if size == 0:
                    raise HTTPException(
                        status_code=400, detail=f"Uploaded file is empty: {filename}"
                    )
                conn.execute(
                    """
                    INSERT INTO private_fund_upload_items (
                        item_id, batch_id, original_filename, staged_path, file_type,
                        file_size, checksum, status, company_name, company_ticker,
                        company_confidence, company_detection_method, matched_dataset_id,
                        project_match_confidence, project_match_method,
                        candidate_projects_json, pipeline_job_id, error_message,
                        created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, 'uploaded', '', '', 0, '', NULL,
                              0, '', '[]', NULL, NULL, ?, ?)
                    """,
                    (
                        item_id,
                        batch_id,
                        filename,
                        str(staged_path),
                        staged_path.suffix.lower().lstrip("."),
                        size,
                        digest.hexdigest(),
                        now,
                        now,
                    ),
                )
            conn.commit()
    except Exception:
        shutil.rmtree(batch_dir, ignore_errors=True)
        raise
    payload = _global_upload_batch_payload(batch_id)
    if payload is None:
        raise RuntimeError("Global upload batch was not persisted.")
    return payload


def _global_upload_item_row(item_id: str) -> sqlite3.Row | None:
    with _connect_global_registry() as conn:
        return conn.execute(
            "SELECT * FROM private_fund_upload_items WHERE item_id = ?", (item_id,)
        ).fetchone()


def _route_global_upload_item(
    item_id: str,
    dataset_id: str,
    *,
    match_confidence: float = 1.0,
    match_method: str = "manual",
) -> bool:
    item = _global_upload_item_row(item_id)
    if item is None:
        raise HTTPException(status_code=404, detail="Global upload item not found.")
    _require_project_row(dataset_id)
    if str(item["status"]) in {"completed", "completed_with_warnings", "duplicate"}:
        raise HTTPException(status_code=409, detail="This upload item is already complete.")
    staged_path = Path(str(item["staged_path"]))
    if not staged_path.is_file():
        raise HTTPException(
            status_code=410, detail="The staged upload file is no longer available."
        )

    previous_dataset_id = str(item["matched_dataset_id"] or "")
    if (
        previous_dataset_id
        and previous_dataset_id != dataset_id
        and str(item["status"]) == "needs_review"
    ):
        previous_target = _project_uploads_dir(previous_dataset_id) / str(
            item["original_filename"]
        )
        if previous_target.is_file():
            previous_digest = hashlib.sha256(previous_target.read_bytes()).hexdigest()
            if previous_digest == str(item["checksum"]):
                previous_target.unlink()
                _mark_project_uploads_changed(
                    previous_dataset_id, _project_uploads_dir(previous_dataset_id)
                )

    uploads_dir = _seed_uploads_from_raw(dataset_id)
    target = uploads_dir / _safe_upload_name(str(item["original_filename"]))
    duplicate = False
    if target.is_file():
        duplicate = hashlib.sha256(target.read_bytes()).hexdigest() == str(item["checksum"])
    retry_existing = bool(
        duplicate and str(item["status"]) == "failed" and item["pipeline_job_id"]
    )
    if not duplicate:
        temporary = target.with_name(f".{target.name}.{item_id}.tmp")
        shutil.copy2(staged_path, temporary)
        os.replace(temporary, target)
        _mark_project_uploads_changed(dataset_id, uploads_dir)
    _update_global_upload_item(
        item_id,
        status="routed" if retry_existing or not duplicate else "duplicate",
        matched_dataset_id=dataset_id,
        project_match_confidence=match_confidence,
        project_match_method=match_method,
        error_message=None,
    )
    return retry_existing or not duplicate


def _finalize_global_upload_batch(batch_id: str) -> None:
    payload = _global_upload_batch_payload(batch_id)
    if payload is None:
        return
    statuses = {str(item["status"]) for item in payload["items"]}
    if statuses & {
        "uploaded",
        "identifying",
        "routing",
        "routed",
        "index_queued",
        "indexing",
        "extracting",
    }:
        status = (
            "extracting"
            if "extracting" in statuses
            else "indexing"
            if statuses & {"routing", "routed", "index_queued", "indexing"}
            else "identifying"
        )
        _set_global_upload_batch_status(batch_id, status)
        return
    if "needs_review" in statuses:
        _set_global_upload_batch_status(
            batch_id,
            "needs_review",
            message="Some files need a project choice before indexing can continue.",
        )
        return
    if "failed" in statuses:
        _set_global_upload_batch_status(
            batch_id,
            "completed_with_errors",
            message="Some files failed to identify or index.",
            finished=True,
        )
        return
    if "completed_with_warnings" in statuses:
        _set_global_upload_batch_status(
            batch_id,
            "completed_with_warnings",
            message="Files finished indexing, but some sources need attention.",
            finished=True,
        )
        return
    _set_global_upload_batch_status(
        batch_id,
        "completed",
        message="All routed files finished indexing.",
        finished=True,
    )


def _run_global_upload_pipeline(batch_id: str, dataset_id: str, item_ids: list[str]) -> None:
    row = _require_project_row(dataset_id)
    uploads_dir = _seed_uploads_from_raw(dataset_id)
    item_rows = [
        item for item_id in item_ids if (item := _global_upload_item_row(item_id)) is not None
    ]
    detected_project_company = next(
        (
            str(item["company_name"])
            for item in item_rows
            if item["company_name"]
            and _identities_match(str(item["company_name"]), str(row["name"] or ""))
        ),
        "",
    )
    detected_project_ticker = next(
        (str(item["company_ticker"]) for item in item_rows if item["company_ticker"]),
        "",
    )
    expected_company = str(row["company_name"] or detected_project_company or row["name"] or "")
    expected_ticker = str(row["company_ticker"] or detected_project_ticker or "")
    job_id = hashlib.sha256(f"global-upload\0{dataset_id}\0{_now_iso()}".encode()).hexdigest()[:16]
    payload = {
        "dataset_id": dataset_id,
        "dataset_name": row["name"],
        "company_name": expected_company,
        "company_ticker": expected_ticker,
        "directory_path": str(uploads_dir),
        "workspace_root": str(_dataset_workspace_root()),
        "recursive": True,
        "reset": False,
        "_global_upload_batch_id": batch_id,
        "_global_upload_item_ids": list(item_ids),
        "_tenant": tenant_job_payload(),
    }
    with _PRIVATE_FUND_PIPELINE_JOBS_LOCK:
        _PRIVATE_FUND_PIPELINE_JOBS[job_id] = {
            "job_id": job_id,
            "dataset_id": dataset_id,
            "status": "queued",
            "created_at": _now_iso(),
            "directory_path": str(uploads_dir),
            "workspace_root": str(_dataset_workspace_root()),
        }
    for item_id in item_ids:
        _update_global_upload_item(
            item_id, status="indexing", pipeline_job_id=job_id, error_message=None
        )
    _set_global_upload_batch_status(batch_id, "indexing", message="Project indexing is running.")
    _project_pipeline_worker(job_id, payload)
    job = _get_project_pipeline_job_payload(job_id) or {}
    job_status = str(job.get("status") or "failed")
    result = job.get("result") if isinstance(job.get("result"), dict) else {}
    documents = result.get("documents") if isinstance(result, dict) else []
    document_by_name = {
        str(document.get("filename") or ""): document
        for document in documents or []
        if isinstance(document, dict)
    }
    for item_id in item_ids:
        item = _global_upload_item_row(item_id)
        if item is None:
            continue
        document = document_by_name.get(str(item["original_filename"])) or {}
        document_status = str(document.get("status") or "")
        if document_status == "classification_review_required":
            _update_global_upload_item(
                item_id,
                status="needs_review",
                error_message=str(
                    document.get("error_message") or "Company conflict requires review."
                ),
            )
        elif document_status in {"needs_ocr", "unsupported"}:
            _update_global_upload_item(
                item_id,
                status="completed_with_warnings",
                error_message=str(
                    document.get("error_message") or "Indexing completed with warnings."
                ),
            )
        elif (
            job_status in {"completed", "completed_with_warnings"} and document_status != "failed"
        ):
            _update_global_upload_item(item_id, status="completed", error_message=None)
        else:
            _update_global_upload_item(
                item_id,
                status="failed",
                error_message=str(
                    document.get("error_message")
                    or job.get("message")
                    or f"Pipeline did not complete: {job_status}"
                ),
            )


def _process_global_upload_batch(
    batch_id: str,
    job_tenant: dict[str, str] | None = None,
) -> None:
    with bind_tenant_job_payload({"_tenant": job_tenant}):
        _process_global_upload_batch_in_scope(batch_id)


def _process_global_upload_batch_in_scope(batch_id: str) -> None:
    _set_global_upload_batch_status(
        batch_id,
        "identifying",
        message="Identifying companies and grouping files in the background.",
    )
    with _connect_global_registry() as conn:
        items = conn.execute(
            """
            SELECT * FROM private_fund_upload_items
            WHERE batch_id = ? AND status = 'uploaded'
            ORDER BY created_at
            """,
            (batch_id,),
        ).fetchall()
    ingest = _private_fund_ingest_module()
    classification_llm = None
    if os.environ.get("PRIVATE_FUND_DOCUMENT_CLASSIFIER_USE_LLM", "1").strip().lower() not in {
        "0",
        "false",
        "no",
        "off",
    }:
        try:
            classification_llm, _ = _load_chat_client()
        except Exception:  # noqa: BLE001 - optional LLM failure must fall back to rules
            _logger.warning(
                "global upload classifier LLM unavailable; using deterministic rules",
                exc_info=True,
            )
    identified: list[tuple[sqlite3.Row, _GlobalUploadIdentity]] = []
    for item in items:
        item_id = str(item["item_id"])
        try:
            _update_global_upload_item(item_id, status="identifying", error_message=None)
            preview = ingest.build_document_preview(Path(str(item["staged_path"])))
            classification = ingest.classify_document(
                preview,
                expected_company="",
                expected_ticker="",
                llm_client=classification_llm,
            )
            identity = _global_upload_identity(classification, str(item["original_filename"]))
            identified.append((item, identity))
            _update_global_upload_item(
                item_id,
                company_name=identity.company_name,
                company_ticker=identity.company_ticker,
                company_confidence=identity.company_confidence,
                company_detection_method=identity.method,
            )
        except Exception as exc:
            _logger.exception("global upload identification failed: item_id=%s", item_id)
            _update_global_upload_item(item_id, status="failed", error_message=str(exc))

    _set_global_upload_batch_status(
        batch_id,
        "routing",
        message="Creating or matching one research project per company.",
    )
    routed: dict[str, list[str]] = {}
    for group in _cluster_global_upload_identities(identified):
        identity = _merge_global_upload_identity(group)
        aliases = list(
            dict.fromkeys(
                entry_identity.company_name
                for _item, entry_identity in group
                if entry_identity.company_name
            )
        )
        try:
            project_match = _ensure_global_upload_project(identity, aliases)
            if project_match is None:
                for item, _item_identity in group:
                    _update_global_upload_item(
                        str(item["item_id"]),
                        status="needs_review",
                        company_name=identity.company_name,
                        company_ticker=identity.company_ticker,
                        company_confidence=identity.company_confidence,
                        company_detection_method=identity.method,
                        matched_dataset_id=None,
                        project_match_confidence=0.0,
                        project_match_method="",
                        candidate_projects_json="[]",
                        error_message=(
                            "The company could not be identified with enough confidence; "
                            "the file remains safely staged for later review."
                        ),
                    )
                continue
            project, match_confidence, match_method = project_match
            candidate = _global_upload_project_candidate(
                project, score=match_confidence, method=match_method
            )
            dataset_id = str(project["dataset_id"])
            for item, _item_identity in group:
                item_id = str(item["item_id"])
                _update_global_upload_item(
                    item_id,
                    status="routing",
                    company_name=identity.company_name,
                    company_ticker=identity.company_ticker,
                    company_confidence=identity.company_confidence,
                    company_detection_method=identity.method,
                    matched_dataset_id=dataset_id,
                    project_match_confidence=match_confidence,
                    project_match_method=match_method,
                    candidate_projects_json=json.dumps([candidate], ensure_ascii=False),
                    error_message=None,
                )
                if _route_global_upload_item(
                    item_id,
                    dataset_id,
                    match_confidence=match_confidence,
                    match_method=match_method,
                ):
                    routed.setdefault(dataset_id, []).append(item_id)
        except Exception as exc:
            item_ids = [str(item["item_id"]) for item, _identity in group]
            _logger.exception(
                "global upload project routing failed: batch_id=%s item_ids=%s",
                batch_id,
                item_ids,
            )
            for item_id in item_ids:
                _update_global_upload_item(item_id, status="failed", error_message=str(exc))
    for dataset_id, item_ids in routed.items():
        try:
            _run_global_upload_pipeline(batch_id, dataset_id, item_ids)
        except Exception as exc:
            _logger.exception(
                "global upload project pipeline failed: batch_id=%s dataset_id=%s",
                batch_id,
                dataset_id,
            )
            for item_id in item_ids:
                _update_global_upload_item(item_id, status="failed", error_message=str(exc))
    _finalize_global_upload_batch(batch_id)


def _process_manually_routed_global_upload(
    item_id: str,
    dataset_id: str,
    job_tenant: dict[str, str] | None = None,
) -> None:
    with bind_tenant_job_payload({"_tenant": job_tenant}):
        _process_manually_routed_global_upload_in_scope(item_id, dataset_id)


def _process_manually_routed_global_upload_in_scope(
    item_id: str,
    dataset_id: str,
) -> None:
    item = _global_upload_item_row(item_id)
    if item is None:
        return
    batch_id = str(item["batch_id"])
    try:
        needs_pipeline = _route_global_upload_item(
            item_id, dataset_id, match_confidence=1.0, match_method="manual"
        )
        if needs_pipeline:
            _run_global_upload_pipeline(batch_id, dataset_id, [item_id])
    except Exception as exc:
        _logger.exception("manual global upload routing failed: item_id=%s", item_id)
        _update_global_upload_item(item_id, status="failed", error_message=str(exc))
    _finalize_global_upload_batch(batch_id)


def _private_fund_ingest_module() -> Any:
    pipeline_dir = _PRIVATE_FUND_ROOT / "FinSagent" / "data_pipeline"
    if str(pipeline_dir) not in sys.path:
        sys.path.insert(0, str(pipeline_dir))
    import private_fund_directory_ingest  # type: ignore[import-not-found]

    return private_fund_directory_ingest


def _project_row(dataset_id: str) -> sqlite3.Row | None:
    registry = _dataset_workspace_root() / "datasets.sqlite3"
    if not registry.exists():
        return None
    with sqlite3.connect(str(registry), timeout=5) as conn:
        conn.row_factory = sqlite3.Row
        return conn.execute(
            "SELECT * FROM datasets WHERE dataset_id = ?", (dataset_id,)
        ).fetchone()


def _require_project_row(dataset_id: str) -> sqlite3.Row:
    row = _project_row(dataset_id)
    if row is None:
        raise HTTPException(
            status_code=404, detail=f"Private-fund project not found: {dataset_id}"
        )
    return row


def _collection_db_path(dataset_id: str) -> Path:
    return _project_dataset_root(dataset_id) / "meta" / "collection.sqlite3"


def _latest_project_job(dataset_id: str) -> dict[str, Any] | None:
    workspace = str(_dataset_workspace_root())
    with _PRIVATE_FUND_PIPELINE_JOBS_LOCK:
        in_memory = [
            dict(job)
            for job in _PRIVATE_FUND_PIPELINE_JOBS.values()
            if job.get("dataset_id") == dataset_id
            and str(job.get("workspace_root") or "") == workspace
        ]
    if in_memory:
        in_memory.sort(
            key=lambda item: item.get("created_at") or item.get("started_at") or "", reverse=True
        )
        return in_memory[0]

    collection_db = _collection_db_path(dataset_id)
    if not collection_db.exists():
        return None
    try:
        with sqlite3.connect(str(collection_db), timeout=5) as conn:
            conn.row_factory = sqlite3.Row
            row = conn.execute(
                """
                SELECT job_id, dataset_id, job_type, status, file_count, message,
                       returncode, created_at, started_at, finished_at, metadata_json
                FROM ingest_jobs
                WHERE dataset_id = ?
                ORDER BY COALESCE(started_at, created_at) DESC
                LIMIT 1
                """,
                (dataset_id,),
            ).fetchone()
    except sqlite3.Error:
        return None
    return dict(row) if row else None


def _persisted_project_pipeline_job(job_id: str) -> dict[str, Any] | None:
    """Find a pipeline job after the server's in-memory job cache is lost."""
    workspace = _dataset_workspace_root()
    for collection_db in sorted(workspace.glob("*/meta/collection.sqlite3")):
        try:
            with sqlite3.connect(str(collection_db), timeout=5) as conn:
                conn.row_factory = sqlite3.Row
                row = conn.execute(
                    """
                    SELECT job_id, dataset_id, job_type, status, file_count, message,
                           returncode, created_at, started_at, finished_at, metadata_json
                    FROM ingest_jobs
                    WHERE job_id = ?
                    LIMIT 1
                    """,
                    (job_id,),
                ).fetchone()
        except sqlite3.Error:
            continue
        if row is not None:
            return dict(row)
    return None


def _get_project_pipeline_job_payload(job_id: str) -> dict[str, Any] | None:
    with _PRIVATE_FUND_PIPELINE_JOBS_LOCK:
        job = _PRIVATE_FUND_PIPELINE_JOBS.get(job_id)
    if job and str(job.get("workspace_root") or "") == str(_dataset_workspace_root()):
        return dict(job)
    return _persisted_project_pipeline_job(job_id)


def _project_index_stats(dataset_id: str) -> dict[str, Any]:
    collection_db = _collection_db_path(dataset_id)
    stats: dict[str, Any] = {
        "document_count": 0,
        "indexed_document_count": 0,
        "failed_document_count": 0,
        "chunk_count": 0,
        "index_count": 0,
    }
    if not collection_db.exists():
        return stats
    try:
        with sqlite3.connect(str(collection_db), timeout=5) as conn:
            conn.row_factory = sqlite3.Row
            stats["document_count"] = int(
                conn.execute("SELECT COUNT(*) FROM documents WHERE deleted_at IS NULL").fetchone()[
                    0
                ]
                or 0
            )
            stats["indexed_document_count"] = int(
                conn.execute(
                    "SELECT COUNT(*) FROM documents WHERE deleted_at IS NULL AND status = 'indexed'"
                ).fetchone()[0]
                or 0
            )
            stats["failed_document_count"] = int(
                conn.execute(
                    "SELECT COUNT(*) FROM documents WHERE deleted_at IS NULL AND status = 'failed'"
                ).fetchone()[0]
                or 0
            )
            stats["chunk_count"] = int(
                conn.execute(
                    """
                    SELECT COUNT(*)
                    FROM chunks c
                    JOIN documents d ON d.doc_id = c.doc_id
                    WHERE c.dataset_id = ?
                      AND d.dataset_id = ?
                      AND d.deleted_at IS NULL
                    """,
                    (dataset_id, dataset_id),
                ).fetchone()[0]
                or 0
            )
            stats["index_count"] = int(
                conn.execute(
                    "SELECT COUNT(*) FROM index_registry WHERE dataset_id = ?", (dataset_id,)
                ).fetchone()[0]
                or 0
            )
    except sqlite3.Error:
        return stats
    return stats


def _project_memo_stats(dataset_id: str) -> dict[str, Any]:
    memos_dir = _project_dataset_root(dataset_id) / "memos"
    private_fund_tracking.backfill_memo_artifacts(
        _collection_db_path(dataset_id), dataset_id, memos_dir
    )
    versions = private_fund_tracking.list_memo_versions(
        _collection_db_path(dataset_id), dataset_id
    )
    latest_path = None
    latest_name = None
    if versions:
        latest_path = (
            versions[0].get("pdf_path")
            or versions[0].get("html_path")
            or versions[0].get("markdown_path")
        )
        latest_name = Path(str(latest_path)).name if latest_path else None
    return {
        "memo_count": len(versions),
        "latest_memo_path": _project_artifact_relative_path(dataset_id, latest_path),
        "latest_memo_name": latest_name,
    }


def _asset_display_fields(asset_type: str, source_kind: str = "") -> dict[str, Any]:
    """User-facing group/label for contextable catalog items."""
    kind = str(source_kind or "")
    atype = str(asset_type or "")
    if atype == "document" or kind == "document":
        return {"display_group": "source", "display_label": "资料"}
    if atype == "information" or kind == "saved_information":
        return {"display_group": "answer_note", "display_label": "回答笔记"}
    if atype == "analysis" or kind == "research_node":
        return {"display_group": "research_note", "display_label": "研究笔记"}
    if kind == "research_node_block":
        return {"display_group": "research_note", "display_label": "研究笔记附件"}
    if atype == "memo" or kind == "memo":
        return {"display_group": "memo", "display_label": "Memo"}
    if atype == "report" or kind == "equity_report":
        return {"display_group": "report", "display_label": "专业研报"}
    if atype in {"metrics", "table", "chart", "infographic"}:
        return {"display_group": "research_note", "display_label": "研究笔记附件"}
    return {"display_group": "other", "display_label": atype or "条目"}


def _normalize_context_asset_ids(asset_ids: list[str]) -> list[str]:
    """Prefer main research notes over projected content-block ids."""
    normalized: list[str] = []
    seen: set[str] = set()
    for raw in asset_ids:
        asset_id = str(raw or "").strip()
        if not asset_id:
            continue
        if asset_id.startswith("block:"):
            node_id, separator, _index = asset_id.removeprefix("block:").rpartition(":")
            if separator and node_id:
                asset_id = f"node:{node_id}"
        if asset_id in seen:
            continue
        seen.add(asset_id)
        normalized.append(asset_id)
    return normalized


def _project_assets_payload(
    dataset_id: str,
    *,
    include_blocks: bool = False,
) -> dict[str, Any]:
    """Project documents, agent outputs and saved excerpts into one asset catalog.

    By default content-block sub-items are omitted from the library list so
    research notes appear once; blocks remain on the workflow node for detail.
    Pass include_blocks=True for admin/delete resolution of legacy block ids.
    """
    collection_db = _collection_db_path(dataset_id)
    workflow = private_fund_workflow.get_or_create_workflow(collection_db, dataset_id)
    saved = private_fund_workflow.list_saved_assets(collection_db, dataset_id)
    assets: list[dict[str, Any]] = []

    for file in _project_files_payload(dataset_id):
        file_key = str(file.get("doc_id") or file.get("name") or "")
        assets.append(
            {
                "asset_id": f"document:{file_key}",
                "asset_type": "document",
                "title": file.get("name") or "未命名资料",
                "summary": (
                    f"{str(file.get('file_type') or '').upper()} · "
                    f"{int(file.get('chunk_count') or 0)} 个可检索片段"
                ),
                "content_markdown": "",
                "format": file.get("file_type") or "file",
                "status": file.get("status") or "pending",
                "source_kind": "document",
                "source_id": file.get("doc_id"),
                "tags": [],
                "created_at": file.get("uploaded_at"),
                "updated_at": file.get("uploaded_at"),
                "version_no": 1,
                "evidence_count": int(file.get("chunk_count") or 0),
                "file_type": file.get("file_type"),
                "stored_path": file.get("stored_path") or file.get("source_path"),
                "metadata": {
                    "size": int(file.get("size") or 0),
                    "doc_type": file.get("doc_type") or "unknown",
                    "doc_subtype": file.get("doc_subtype") or "",
                    "doc_type_confidence": float(file.get("doc_type_confidence") or 0),
                    "classification_status": file.get("classification_status") or "pending",
                },
            }
        )

    for node in workflow.get("nodes", []):
        node_id = str(node["node_id"])
        blocks = node.get("content_blocks") or []
        evidence_count = len(node.get("evidence_sources") or [])
        assets.append(
            {
                "asset_id": f"node:{node_id}",
                "asset_type": "analysis",
                "title": node.get("title") or "研究笔记",
                "summary": node.get("summary") or "",
                "content_markdown": node.get("latest_output") or "",
                "format": "rich" if blocks else "markdown",
                "status": node.get("status") or "completed",
                "source_kind": "research_node",
                "source_id": node_id,
                "tags": [],
                "created_at": node.get("created_at"),
                "updated_at": node.get("updated_at"),
                "version_no": int(node.get("current_version_no") or 0),
                "evidence_count": evidence_count,
                "metadata": {"node_type": node.get("node_type")},
            }
        )
        if include_blocks:
            for index, block in enumerate(blocks):
                block_type = str(block.get("type") or "markdown")
                if block_type == "markdown":
                    continue
                block_title = str(block.get("title") or f"{node.get('title')} · {block_type}")
                assets.append(
                    {
                        "asset_id": f"block:{node_id}:{index}",
                        "asset_type": "infographic" if block_type == "html" else block_type,
                        "title": block_title,
                        "summary": f"来自研究笔记《{node.get('title') or ''}》",
                        "content_markdown": json.dumps(block, ensure_ascii=False),
                        "format": block_type,
                        "status": node.get("status") or "completed",
                        "source_kind": "research_node_block",
                        "source_id": node_id,
                        "tags": [],
                        "created_at": node.get("created_at"),
                        "updated_at": node.get("updated_at"),
                        "version_no": int(node.get("current_version_no") or 0),
                        "evidence_count": len(block.get("evidence_ids") or []),
                        "metadata": {"block_index": index, "block": block},
                    }
                )

    memo_dir = _project_dataset_root(dataset_id) / "memos"
    private_fund_tracking.backfill_memo_artifacts(collection_db, dataset_id, memo_dir)
    for memo in private_fund_tracking.list_memo_versions(collection_db, dataset_id):
        artifacts = [
            _project_artifact_descriptor(dataset_id, path)
            for path in (
                memo.get("markdown_path"),
                memo.get("html_path"),
                memo.get("pdf_path"),
            )
            if path
        ]
        artifacts = [artifact for artifact in artifacts if artifact is not None]
        artifact_paths = [str(artifact["path"]) for artifact in artifacts]
        preferred_path = memo.get("pdf_path") or memo.get("html_path") or memo.get("markdown_path")
        preferred_relative_path = _project_artifact_relative_path(dataset_id, preferred_path)
        content = ""
        markdown_path = memo.get("markdown_path")
        if markdown_path:
            try:
                content = Path(str(markdown_path)).read_text(encoding="utf-8")[:100_000]
            except OSError:
                content = ""
        evidence_ids = {
            evidence_id
            for section in memo.get("sections") or []
            for evidence_id in section.get("evidence_ids") or []
        }
        assets.append(
            {
                "asset_id": f"memo:{memo['memo_version_id']}",
                "asset_type": "memo",
                "title": memo.get("series_title") or memo.get("topic") or "研究 Memo",
                "summary": (
                    f"Memo v{memo['version_no']} · {len(memo.get('sections') or [])} 个章节"
                ),
                "content_markdown": content,
                "format": Path(str(preferred_path)).suffix.lower().lstrip(".")
                if preferred_path
                else "markdown",
                "status": memo.get("status") or "completed",
                "source_kind": "memo",
                "source_id": memo["memo_version_id"],
                "tags": ["版本化 Memo"],
                "created_at": memo.get("created_at"),
                "updated_at": memo.get("created_at"),
                "version_no": int(memo.get("version_no") or 0),
                "evidence_count": len(evidence_ids),
                "file_type": Path(str(preferred_path)).suffix.lower().lstrip(".")
                if preferred_path
                else "markdown",
                "stored_path": preferred_relative_path,
                "metadata": {
                    "series_id": memo.get("series_id"),
                    "memo_version_id": memo.get("memo_version_id"),
                    "revision_of_version_id": memo.get("revision_of_version_id"),
                    "as_of_date": memo.get("as_of_date"),
                    "artifact_paths": artifact_paths,
                    "artifacts": artifacts,
                },
            }
        )

    artifact_dirs = ((_project_dataset_root(dataset_id) / "reports", "report", "equity_report"),)
    for memos_dir, asset_type, source_kind in artifact_dirs:
        if not memos_dir.is_dir():
            continue
        for path in sorted(
            memos_dir.glob("*"), key=lambda item: item.stat().st_mtime, reverse=True
        ):
            if not path.is_file() or path.suffix.lower() not in {".md", ".html", ".pdf"}:
                continue
            stat = path.stat()
            content = ""
            if path.suffix.lower() == ".md":
                try:
                    content = path.read_text(encoding="utf-8")[:100_000]
                except OSError:
                    content = ""
            timestamp = datetime.fromtimestamp(stat.st_mtime, tz=timezone.utc).isoformat()
            key = hashlib.sha256(str(path).encode()).hexdigest()[:16]
            relative_path = _project_artifact_relative_path(dataset_id, path)
            artifact = _project_artifact_descriptor(dataset_id, path)
            assets.append(
                {
                    "asset_id": f"{asset_type}:{key}",
                    "asset_type": asset_type,
                    "title": path.stem,
                    "summary": f"版本化报告产物 · {path.suffix.lower().lstrip('.').upper()}",
                    "content_markdown": content,
                    "format": path.suffix.lower().lstrip("."),
                    "status": "completed",
                    "source_kind": source_kind,
                    "source_id": relative_path,
                    "tags": [],
                    "created_at": timestamp,
                    "updated_at": timestamp,
                    "version_no": 1,
                    "evidence_count": 0,
                    "file_type": path.suffix.lower().lstrip("."),
                    "stored_path": relative_path,
                    "metadata": {
                        "size": stat.st_size,
                        "artifact_paths": [relative_path] if relative_path else [],
                        "artifacts": [artifact] if artifact is not None else [],
                    },
                }
            )

    for item in saved["assets"]:
        assets.append(
            {
                **item,
                "format": "markdown",
                "status": "completed",
                "source_kind": "saved_information",
                "source_id": item.get("source_response_id"),
                "version_no": 1,
                "evidence_count": 0,
            }
        )
    for asset in assets:
        asset.update(
            _asset_display_fields(
                str(asset.get("asset_type") or ""),
                str(asset.get("source_kind") or ""),
            )
        )
    context_ids = _normalize_context_asset_ids(list(saved["context_asset_ids"]))
    if not context_ids:
        context_ids = [f"node:{node_id}" for node_id in workflow.get("context_node_ids", [])]
    return {"assets": assets, "context_asset_ids": context_ids}


def _project_index_ready(status: str, chunk_count: int) -> bool:
    return chunk_count > 0 and status in {"completed", "completed_with_warnings"}


def _project_payload(row: sqlite3.Row) -> dict[str, Any]:
    dataset_id = str(row["dataset_id"])
    uploads_dir = _project_uploads_dir(dataset_id)
    uploads = _supported_files_in(uploads_dir)
    raw = _supported_files_in(_project_dataset_root(dataset_id) / "raw")
    stats = _project_index_stats(dataset_id)
    memo_stats = _project_memo_stats(dataset_id)
    latest_job = _latest_project_job(dataset_id)
    upload_count = len(uploads) if _project_uploads_initialized(uploads_dir) else len(raw)
    return {
        "dataset_id": dataset_id,
        "name": row["name"],
        "status": row["status"],
        "source_dir": row["source_dir"],
        "dataset_root": row["dataset_root"],
        "uploads_dir": str(_project_uploads_dir(dataset_id)),
        "company_name": row["company_name"],
        "company_ticker": row["company_ticker"],
        "file_count": int(row["file_count"] or upload_count),
        "upload_count": upload_count,
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
        "index_ready": _project_index_ready(str(row["status"]), stats["chunk_count"]),
        "latest_job": latest_job,
        **stats,
        **memo_stats,
    }


def _list_projects_payload() -> list[dict[str, Any]]:
    workspace = _dataset_workspace_root()
    registry = workspace / "datasets.sqlite3"
    projects: list[dict[str, Any]] = []
    seen: set[str] = set()
    if registry.exists():
        with sqlite3.connect(str(registry), timeout=5) as conn:
            conn.row_factory = sqlite3.Row
            rows = conn.execute(
                "SELECT * FROM datasets ORDER BY updated_at DESC, name ASC"
            ).fetchall()
        for row in rows:
            seen.add(str(row["dataset_id"]))
            projects.append(_project_payload(row))

    uploads_root = _project_uploads_root(workspace)
    if uploads_root.is_dir():
        for uploads_dir in sorted(uploads_root.iterdir(), key=lambda path: path.name.lower()):
            if not uploads_dir.is_dir() or uploads_dir.name in seen:
                continue
            files = _supported_files_in(uploads_dir)
            if not files:
                continue
            dataset_id = uploads_dir.name
            stat = max(path.stat().st_mtime for path in files)
            updated = datetime.fromtimestamp(stat, tz=timezone.utc).isoformat()
            projects.append(
                {
                    "dataset_id": dataset_id,
                    "name": dataset_id,
                    "status": "draft",
                    "source_dir": str(uploads_dir),
                    "dataset_root": str(_project_dataset_root(dataset_id, workspace)),
                    "uploads_dir": str(uploads_dir),
                    "company_name": "",
                    "company_ticker": "",
                    "file_count": len(files),
                    "upload_count": len(files),
                    "created_at": updated,
                    "updated_at": updated,
                    "index_ready": False,
                    "latest_job": _latest_project_job(dataset_id),
                    "document_count": 0,
                    "indexed_document_count": 0,
                    "failed_document_count": 0,
                    "chunk_count": 0,
                    "index_count": 0,
                    "memo_count": 0,
                    "latest_memo_path": None,
                    "latest_memo_name": None,
                }
            )
    return projects


def _empty_project_token_usage(dataset_id: str) -> dict[str, Any]:
    return {
        "dataset_id": dataset_id,
        "session_count": 0,
        "sessions_with_token_usage": 0,
        "sessions_with_total_tokens": 0,
        "sessions_with_cost": 0,
        "input_tokens": None,
        "output_tokens": None,
        "total_tokens": None,
        "cache_read_input_tokens": None,
        "cache_creation_input_tokens": None,
        "total_cost_usd": None,
    }


def _add_usage_to_project_summary(summary: dict[str, Any], usage: dict[str, Any]) -> None:
    """Merge one top-level session subtree's usage into a project summary."""
    summary["session_count"] += 1
    has_token_usage = any(usage.get(key) is not None for key in _PROJECT_USAGE_TOKEN_KEYS)
    if has_token_usage:
        summary["sessions_with_token_usage"] += 1

    for key in (
        "input_tokens",
        "output_tokens",
        "cache_read_input_tokens",
        "cache_creation_input_tokens",
    ):
        value = usage.get(key)
        if value is None:
            continue
        token_value = max(0, int(value))
        summary[key] = (summary[key] or 0) + token_value

    total_value = usage.get("total_tokens")
    if total_value is not None:
        summary["sessions_with_total_tokens"] += 1
        summary["total_tokens"] = (summary["total_tokens"] or 0) + max(0, int(total_value))

    cost_value = usage.get("total_cost_usd")
    if cost_value is not None:
        summary["sessions_with_cost"] += 1
        summary["total_cost_usd"] = (summary["total_cost_usd"] or 0.0) + max(
            0.0, float(cost_value)
        )


def _project_token_usage_by_dataset(
    conversation_store: ConversationStore,
    *,
    accessible_by: str | None,
    target_dataset_id: str | None = None,
) -> dict[str, dict[str, Any]]:
    """Aggregate real persisted token usage for accessible private-fund sessions."""
    summaries: dict[str, dict[str, Any]] = {}
    after: str | None = None
    seen_cursors: set[str] = set()
    while True:
        page = conversation_store.list_conversations(
            limit=_PROJECT_USAGE_PAGE_SIZE,
            after=after,
            kind="default",
            has_agent_id=True,
            order="desc",
            sort_by="updated_at",
            accessible_by=accessible_by,
            include_archived=True,
        )
        for conversation in page.data:
            dataset_id = conversation.labels.get(PRIVATE_FUND_PROJECT_LABEL_ID)
            if not dataset_id or (
                target_dataset_id is not None and dataset_id != target_dataset_id
            ):
                continue
            summary = summaries.setdefault(dataset_id, _empty_project_token_usage(dataset_id))
            _add_usage_to_project_summary(
                summary,
                load_session_usage(
                    conversation.id,
                    conversation_store,
                    include_archived=True,
                ),
            )
        if not page.has_more or not page.last_id or page.last_id in seen_cursors:
            break
        seen_cursors.add(page.last_id)
        after = page.last_id
    return summaries


def _attach_project_token_usage(
    projects: list[dict[str, Any]],
    usage_by_dataset: dict[str, dict[str, Any]] | None,
) -> list[dict[str, Any]]:
    for project in projects:
        dataset_id = str(project["dataset_id"])
        project["token_usage"] = (
            usage_by_dataset.get(dataset_id, _empty_project_token_usage(dataset_id))
            if usage_by_dataset is not None
            else None
        )
    return projects


def _project_files_payload(dataset_id: str) -> list[dict[str, Any]]:
    uploads_dir = _project_uploads_dir(dataset_id)
    uploads = _supported_files_in(uploads_dir)
    raw = _supported_files_in(_project_dataset_root(dataset_id) / "raw")
    uploads_initialized = _project_uploads_initialized(uploads_dir)
    source_files = uploads if uploads_initialized else raw
    indexed: dict[str, sqlite3.Row] = {}
    collection_db = _collection_db_path(dataset_id)
    if collection_db.exists():
        try:
            with sqlite3.connect(str(collection_db), timeout=5) as conn:
                conn.row_factory = sqlite3.Row
                rows = conn.execute(
                    """
                    SELECT *
                    FROM documents
                    WHERE dataset_id = ? AND deleted_at IS NULL
                    ORDER BY updated_at DESC
                    """,
                    (dataset_id,),
                ).fetchall()
            indexed = {str(row["original_filename"]): row for row in rows}
        except sqlite3.Error:
            indexed = {}

    def indexed_value(row: sqlite3.Row | None, key: str, default: Any = None) -> Any:
        if row is None:
            return default
        try:
            return row[key]
        except IndexError:
            return default

    seen: set[str] = set()
    files: list[dict[str, Any]] = []
    for path in source_files:
        row = indexed.get(path.name)
        seen.add(path.name)
        stat = path.stat()
        files.append(
            {
                "name": path.name,
                "file_type": path.suffix.lower().lstrip("."),
                "size": stat.st_size,
                "uploaded_at": datetime.fromtimestamp(stat.st_mtime, tz=timezone.utc).isoformat(),
                "source_path": _project_relative_storage_path(dataset_id, path),
                "status": row["status"] if row else "pending",
                "doc_id": row["doc_id"] if row else None,
                "chunk_count": int(row["chunk_count"] or 0) if row else 0,
                "error_message": row["error_message"] if row else None,
                "stored_path": _project_relative_storage_path(
                    dataset_id, row["stored_path"] if row else None
                ),
                "doc_type": indexed_value(row, "doc_type", "unknown"),
                "doc_subtype": indexed_value(row, "doc_subtype", ""),
                "doc_type_confidence": float(indexed_value(row, "doc_type_confidence", 0) or 0),
                "classification_status": indexed_value(row, "classification_status", "pending"),
                "classification_method": indexed_value(row, "classification_method", ""),
                "company_name": indexed_value(row, "company_name", ""),
                "company_ticker": indexed_value(row, "company_ticker", ""),
                "company_confidence": float(indexed_value(row, "company_confidence", 0) or 0),
            }
        )
    if not uploads_initialized:
        for name, row in indexed.items():
            if name in seen:
                continue
            files.append(
                {
                    "name": name,
                    "file_type": row["file_type"],
                    "size": int(row["file_size"] or 0),
                    "uploaded_at": row["created_at"],
                    "source_path": None,
                    "status": row["status"],
                    "doc_id": row["doc_id"],
                    "chunk_count": int(row["chunk_count"] or 0),
                    "error_message": row["error_message"],
                    "stored_path": _project_relative_storage_path(dataset_id, row["stored_path"]),
                    "doc_type": indexed_value(row, "doc_type", "unknown"),
                    "doc_subtype": indexed_value(row, "doc_subtype", ""),
                    "doc_type_confidence": float(
                        indexed_value(row, "doc_type_confidence", 0) or 0
                    ),
                    "classification_status": indexed_value(
                        row, "classification_status", "needs_review"
                    ),
                    "classification_method": indexed_value(row, "classification_method", ""),
                    "company_name": indexed_value(row, "company_name", ""),
                    "company_ticker": indexed_value(row, "company_ticker", ""),
                    "company_confidence": float(indexed_value(row, "company_confidence", 0) or 0),
                }
            )
    return files


def _create_project_row(
    request: CreateProjectRequest,
    *,
    metadata_source: str = "omnigent_research_project_ui",
    company_aliases: list[str] | None = None,
) -> dict[str, Any]:
    name = request.name.strip()
    if not name:
        raise HTTPException(status_code=400, detail="Project name is required.")
    workspace = _dataset_workspace_root()
    dataset_id = (
        _safe_dataset_id(request.dataset_id)
        if request.dataset_id
        else f"dataset_{secrets.token_hex(10)}"
    )
    dataset_root = _project_dataset_root(dataset_id, workspace)
    uploads_dir = _project_uploads_dir(dataset_id, workspace)
    now = _now_iso()
    with _connect_global_registry(workspace) as conn:
        existing = conn.execute(
            "SELECT dataset_id FROM datasets WHERE dataset_id = ?", (dataset_id,)
        ).fetchone()
        if existing:
            raise HTTPException(status_code=409, detail=f"Project already exists: {dataset_id}")
        dataset_root.mkdir(parents=True, exist_ok=True)
        uploads_dir.mkdir(parents=True, exist_ok=True)
        (uploads_dir / PROJECT_UPLOADS_MARKER).touch(exist_ok=True)
        conn.execute(
            """
            INSERT INTO datasets (
                dataset_id, name, status, source_dir, dataset_root, company_name,
                company_ticker, file_count, created_at, updated_at, metadata_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                dataset_id,
                name,
                "draft",
                str(uploads_dir),
                str(dataset_root),
                request.company_name or "",
                request.company_ticker or "",
                0,
                now,
                now,
                json.dumps(
                    {
                        "source": metadata_source,
                        **(
                            {
                                "company_aliases": list(
                                    dict.fromkeys(
                                        value.strip()
                                        for value in (company_aliases or [])
                                        if value.strip()
                                    )
                                )
                            }
                            if company_aliases
                            else {}
                        ),
                    },
                    ensure_ascii=False,
                ),
            ),
        )
        collection_db = dataset_root / "meta" / "collection.sqlite3"
        collection_db.parent.mkdir(parents=True, exist_ok=True)
        with sqlite3.connect(str(collection_db), timeout=30) as collection_conn:
            from omnigent.server.private_fund_data_migrations import (
                initialize_current_collection_version,
            )

            initialize_current_collection_version(collection_conn)
        conn.commit()
        row = conn.execute("SELECT * FROM datasets WHERE dataset_id = ?", (dataset_id,)).fetchone()
    return _project_payload(row)


def _update_project(dataset_id: str, request: UpdateProjectRequest) -> dict[str, Any]:
    current = _require_project_row(dataset_id)
    name = request.name.strip()
    if not name:
        raise HTTPException(status_code=400, detail="Project name is required.")
    company_name = str(request.company_name or "").strip()
    company_ticker = (
        unicodedata.normalize("NFKC", str(request.company_ticker or "")).strip().upper()
    )
    now = _now_iso()

    with _connect_global_registry() as conn:
        conn.execute(
            """
            UPDATE datasets
            SET name = ?, company_name = ?, company_ticker = ?, updated_at = ?
            WHERE dataset_id = ?
            """,
            (name, company_name, company_ticker, now, dataset_id),
        )
        conn.commit()

    collection_db = _collection_db_path(dataset_id)
    if collection_db.exists():
        with sqlite3.connect(str(collection_db), timeout=30) as conn:
            tables = {
                str(row[0])
                for row in conn.execute(
                    "SELECT name FROM sqlite_master WHERE type = 'table'"
                ).fetchall()
            }
            if "documents" in tables:
                columns = {str(row[1]) for row in conn.execute("PRAGMA table_info(documents)")}
                if {"company_name", "company_ticker"}.issubset(columns):
                    conn.execute(
                        """
                        UPDATE documents
                        SET company_name = ?, company_ticker = ?
                        WHERE dataset_id = ?
                        """,
                        (company_name, company_ticker, dataset_id),
                    )
            if "valuation_model_series" in tables:
                conn.execute(
                    """
                    UPDATE valuation_model_series
                    SET company_name = ?, company_ticker = ?, updated_at = ?
                    WHERE dataset_id = ?
                    """,
                    (company_name, company_ticker, now, dataset_id),
                )
            conn.commit()

    updated = _require_project_row(dataset_id)
    return {
        "project": _project_payload(updated),
        "previous_company_name": str(current["company_name"] or ""),
        "previous_company_ticker": str(current["company_ticker"] or ""),
    }


def _seed_uploads_from_raw(dataset_id: str) -> Path:
    uploads_dir = _project_uploads_dir(dataset_id)
    uploads_dir.mkdir(parents=True, exist_ok=True)
    marker = uploads_dir / PROJECT_UPLOADS_MARKER
    if marker.is_file():
        return uploads_dir
    if _supported_files_in(uploads_dir):
        marker.touch(exist_ok=True)
        return uploads_dir
    raw_dir = _project_dataset_root(dataset_id) / "raw"
    for raw_file in _supported_files_in(raw_dir):
        target = uploads_dir / raw_file.name
        if not target.exists():
            shutil.copy2(raw_file, target)
    marker.touch(exist_ok=True)
    return uploads_dir


def _save_uploaded_project_files(dataset_id: str, files: list[UploadFile]) -> dict[str, Any]:
    _require_project_row(dataset_id)
    uploads_dir = _seed_uploads_from_raw(dataset_id)
    saved: list[dict[str, Any]] = []
    for uploaded in files:
        filename = _safe_upload_name(uploaded.filename)
        target = uploads_dir / filename
        body = uploaded.file.read()
        if not body:
            raise HTTPException(status_code=400, detail=f"Uploaded file is empty: {filename}")
        replaced = False
        if target.exists():
            digest = hashlib.sha256(body).hexdigest()[:8]
            existing = hashlib.sha256(target.read_bytes()).hexdigest()[:8]
            replaced = digest != existing
        # The upload name is the logical source path. Replacing it lets the
        # ingest pipeline create a new document version; raw history remains
        # immutable in the dataset's versioned storage.
        target.write_bytes(body)
        saved.append(
            {
                "name": target.name,
                "file_type": target.suffix.lower().lstrip("."),
                "size": target.stat().st_size,
                "source_path": str(target),
                "replaced": replaced,
                "status": "pending",
                "doc_id": None,
                "chunk_count": 0,
                "doc_type": "unknown",
                "doc_subtype": "",
                "doc_type_confidence": 0.0,
                "classification_status": "pending",
                "classification_method": "",
                "company_name": "",
                "company_ticker": "",
                "company_confidence": 0.0,
            }
        )
    _mark_project_uploads_changed(dataset_id, uploads_dir)
    return {
        "dataset_id": dataset_id,
        "files": saved,
        "project": _project_payload(_require_project_row(dataset_id)),
    }


def _mark_project_uploads_changed(dataset_id: str, uploads_dir: Path) -> None:
    with _connect_global_registry() as conn:
        conn.execute(
            """
            UPDATE datasets
            SET status = 'draft', source_dir = ?, file_count = ?, updated_at = ?
            WHERE dataset_id = ?
            """,
            (str(uploads_dir), len(_supported_files_in(uploads_dir)), _now_iso(), dataset_id),
        )
        conn.commit()


def _set_active_dataset(dataset_id: str) -> dict[str, Any]:
    _require_project_row(dataset_id)
    with _connect_global_registry() as conn:
        conn.execute(
            "INSERT OR REPLACE INTO dataset_state (id, active_dataset_id, updated_at) VALUES (1, ?, ?)",
            (dataset_id, _now_iso()),
        )
        conn.commit()
    return {"active_dataset_id": dataset_id}


def _delete_project_files(dataset_id: str, file_names: list[str]) -> dict[str, Any]:
    _require_project_row(dataset_id)
    safe_names = [Path(name).name for name in dict.fromkeys(file_names) if Path(name).name.strip()]
    if not safe_names:
        raise HTTPException(status_code=400, detail="Select at least one source file.")
    uploads_dir = _seed_uploads_from_raw(dataset_id)
    project_files = {
        str(file.get("name") or ""): file for file in _project_files_payload(dataset_id)
    }
    missing = [name for name in safe_names if not (uploads_dir / name).is_file()]
    if missing:
        raise HTTPException(status_code=404, detail=f"File not found: {missing[0]}")
    for name in safe_names:
        (uploads_dir / name).unlink()
    collection_db = _collection_db_path(dataset_id)
    if collection_db.exists():
        private_fund_workflow.delete_assets(
            collection_db,
            dataset_id,
            [
                f"document:{project_files[name].get('doc_id') or name}"
                for name in safe_names
                if name in project_files
            ],
        )
        private_fund_source_folders.cleanup_file_assignments(collection_db, dataset_id, safe_names)
    count = len(_supported_files_in(uploads_dir))
    with _connect_global_registry() as conn:
        conn.execute(
            """
            UPDATE datasets
            SET status = 'draft', file_count = ?, updated_at = ?
            WHERE dataset_id = ?
            """,
            (count, _now_iso(), dataset_id),
        )
        conn.commit()
    row = _require_project_row(dataset_id)
    return {
        "project": _project_payload(row),
        "files": _project_files_payload(dataset_id),
        "deleted_file_names": safe_names,
    }


def _delete_project(dataset_id: str) -> dict[str, Any]:
    _require_project_row(dataset_id)
    latest_job = _latest_project_job(dataset_id)
    with _PRIVATE_FUND_PIPELINE_JOBS_LOCK:
        running = any(
            job.get("dataset_id") == dataset_id
            and job.get("status") in {"queued", "running"}
            and str(job.get("workspace_root") or "") == str(_dataset_workspace_root())
            for job in _PRIVATE_FUND_PIPELINE_JOBS.values()
        )
    if running or latest_job and latest_job.get("status") in {"queued", "running"}:
        raise HTTPException(
            status_code=409,
            detail="The project has an indexing job in progress. Try again after it finishes.",
        )

    workspace = _dataset_workspace_root().resolve()
    dataset_root = _project_dataset_root(dataset_id, workspace).resolve()
    uploads_dir = _project_uploads_dir(dataset_id, workspace).resolve()
    for path in (dataset_root, uploads_dir):
        if not path.is_relative_to(workspace):
            raise HTTPException(status_code=400, detail="Unsafe project path.")
        if path.exists():
            shutil.rmtree(path)

    with _connect_global_registry(workspace) as conn:
        conn.execute("DELETE FROM datasets WHERE dataset_id = ?", (dataset_id,))
        conn.execute(
            """
            UPDATE dataset_state
            SET active_dataset_id = NULL, updated_at = ?
            WHERE id = 1 AND active_dataset_id = ?
            """,
            (_now_iso(), dataset_id),
        )
        conn.commit()
    with _PRIVATE_FUND_PIPELINE_JOBS_LOCK:
        stale_job_ids = [
            job_id
            for job_id, job in _PRIVATE_FUND_PIPELINE_JOBS.items()
            if job.get("dataset_id") == dataset_id
            and str(job.get("workspace_root") or "") == str(workspace)
        ]
        for job_id in stale_job_ids:
            _PRIVATE_FUND_PIPELINE_JOBS.pop(job_id, None)
    return {"deleted_dataset_id": dataset_id}


def _project_pipeline_worker(job_id: str, payload: dict[str, Any]) -> None:
    with bind_tenant_job_payload(payload):
        _project_pipeline_worker_in_scope(job_id, payload)


def _pipeline_security_identity(
    collection_db: Path,
    dataset_id: str,
    payload: dict[str, Any],
) -> tuple[str, str]:
    row = _project_row(dataset_id)
    company_name = str((row["company_name"] if row is not None else "") or "").strip()
    company_ticker = str((row["company_ticker"] if row is not None else "") or "").strip()
    company_name = company_name or str(payload.get("company_name") or "").strip()
    company_ticker = company_ticker or str(payload.get("company_ticker") or "").strip()
    if collection_db.is_file() and (not company_name or not company_ticker):
        with sqlite3.connect(str(collection_db), timeout=5) as conn:
            conn.row_factory = sqlite3.Row
            document = conn.execute(
                """
                SELECT company_name, company_ticker
                FROM documents
                WHERE dataset_id=? AND deleted_at IS NULL
                  AND is_current=1 AND lifecycle_state='active'
                ORDER BY CASE WHEN COALESCE(company_ticker, '')<>'' THEN 0 ELSE 1 END,
                         created_at DESC
                LIMIT 1
                """,
                (dataset_id,),
            ).fetchone()
        if document is not None:
            company_name = company_name or str(document["company_name"] or "").strip()
            company_ticker = company_ticker or str(document["company_ticker"] or "").strip()
    return company_name, company_ticker


def _ensure_pipeline_investment_target(
    collection_db: Path,
    dataset_id: str,
    payload: dict[str, Any],
) -> dict[str, Any] | None:
    target = private_fund_investment_tracking.get_target(collection_db, dataset_id)
    if target is not None:
        return target
    company_name, company_ticker = _pipeline_security_identity(
        collection_db,
        dataset_id,
        payload,
    )
    if not company_name or not company_ticker:
        return None
    normalized_ticker = company_ticker.upper()
    if re.fullmatch(r"\d{6}\.SS", normalized_ticker):
        normalized_ticker = f"{normalized_ticker[:6]}.SH"
    numeric_ticker = re.sub(r"\D", "", normalized_ticker)
    canonical_ticker = normalized_ticker
    exchange = ""
    market = ""
    a_share_ticker = re.fullmatch(r"(\d{6})(?:\.(SZ|SH|BJ))?", normalized_ticker)
    if a_share_ticker:
        numeric_ticker, ticker_exchange = a_share_ticker.groups()
        market = "A股"
        canonical_exchange = ticker_exchange or (
            "BJ"
            if numeric_ticker.startswith(("4", "8"))
            else "SH"
            if numeric_ticker.startswith(("5", "6", "9"))
            else "SZ"
        )
        exchange = {"SH": "SSE", "SZ": "SZSE", "BJ": "BSE"}[canonical_exchange]
        canonical_ticker = f"{numeric_ticker}.{canonical_exchange}"
    return private_fund_investment_tracking.put_target(
        collection_db,
        dataset_id,
        {
            "company_name": company_name,
            "company_ticker": canonical_ticker,
            "market": market,
            "exchange": exchange,
            "currency": "CNY",
            "tracking_status": "active",
            "metadata": {
                "identity_auto_created": True,
                "identity_source": "completed_ingest_pipeline",
            },
        },
    )


def _set_pipeline_extraction_progress(job_id: str, payload: dict[str, Any]) -> None:
    message = "Indexing is complete. The pre-investment Agent is extracting fields."
    with _PRIVATE_FUND_PIPELINE_JOBS_LOCK:
        _PRIVATE_FUND_PIPELINE_JOBS[job_id] = {
            **_PRIVATE_FUND_PIPELINE_JOBS.get(job_id, {}),
            "status": "extracting",
            "message": message,
        }
    batch_id = str(payload.get("_global_upload_batch_id") or "")
    item_ids = [str(item) for item in payload.get("_global_upload_item_ids") or [] if str(item)]
    if batch_id:
        _set_global_upload_batch_status(batch_id, "extracting", message=message)
    for item_id in item_ids:
        _update_global_upload_item(item_id, status="extracting", error_message=None)


def _run_pipeline_preinvestment_extraction(
    job_id: str,
    payload: dict[str, Any],
) -> dict[str, Any]:
    dataset_id = str(payload["dataset_id"])
    collection_db = _collection_db_path(dataset_id)
    _set_pipeline_extraction_progress(job_id, payload)
    target = _ensure_pipeline_investment_target(collection_db, dataset_id, payload)
    if target is None:
        return {
            "status": "deferred",
            "message": (
                "Indexing completed, but the security name and ticker are incomplete; "
                "pre-investment extraction was deferred."
            ),
            "required_category_count": 5,
            "recognized_category_count": 0,
            "recognized_categories": [],
            "missing_categories": sorted(
                private_fund_investment_tracking.DECISION_CANDIDATE_CATEGORIES
            ),
            "candidate_count": 0,
            "raw_candidate_count": 0,
        }
    tenant = current_tenant()
    llm_client = private_fund_investment_agent.load_user_scoped_llm_client(
        tenant.user_id if tenant is not None else "",
        dataset_id,
    )
    from omnigent.server.private_fund_investment_extraction import (
        extract_and_persist_investment_candidates,
    )

    extraction = extract_and_persist_investment_candidates(
        collection_db,
        dataset_id,
        llm_client=llm_client,
        actor=tenant.user_id if tenant is not None else "pipeline",
        replace_unreviewed=True,
    )
    summary = extraction.get("summary") or {}
    if not isinstance(summary, dict):
        raise ValueError("pre-investment extraction returned an invalid summary")
    return summary


def _project_pipeline_worker_in_scope(job_id: str, payload: dict[str, Any]) -> None:
    dataset_id = payload["dataset_id"]
    with _PRIVATE_FUND_PIPELINE_JOBS_LOCK:
        _PRIVATE_FUND_PIPELINE_JOBS[job_id] = {
            **_PRIVATE_FUND_PIPELINE_JOBS.get(job_id, {}),
            "job_id": job_id,
            "dataset_id": dataset_id,
            "status": "running",
            "started_at": _now_iso(),
        }
    _sync_derived_resource_import(
        dataset_id,
        job_id,
        "running",
    )
    try:
        ingest = _private_fund_ingest_module()
        classification_llm = None
        classifier_llm_enabled = os.environ.get(
            "PRIVATE_FUND_DOCUMENT_CLASSIFIER_USE_LLM", "1"
        ).strip().lower() not in {"0", "false", "no", "off"}
        if classifier_llm_enabled:
            try:
                classification_llm, _ = _load_chat_client()
            except Exception:  # noqa: BLE001
                _logger.warning(
                    "document classifier LLM is unavailable; continuing with deterministic rules",
                    exc_info=True,
                )
        result = ingest.ingest_directory(
            directory_path=payload["directory_path"],
            workspace_root=payload["workspace_root"],
            dataset_id=dataset_id,
            dataset_name=payload["dataset_name"],
            company_name=payload.get("company_name") or "",
            company_ticker=payload.get("company_ticker") or "",
            recursive=bool(payload.get("recursive", True)),
            reset=bool(payload.get("reset", False)),
            job_id=job_id,
            classification_llm=classification_llm,
        )
        private_fund_workflow.get_or_create_workflow(_collection_db_path(dataset_id), dataset_id)
        tracking_jobs: list[dict[str, Any]] = []
        tracking_enqueue_error = ""
        valuation_tracking_jobs: list[dict[str, Any]] = []
        valuation_tracking_enqueue_error = ""
        preinvestment_extraction: dict[str, Any] = {}
        preinvestment_extraction_error = ""
        if result.status in {"completed", "completed_with_warnings"}:
            try:
                tracking_jobs = private_fund_tracking.enqueue_current_documents(
                    _collection_db_path(dataset_id),
                    dataset_id,
                    parent_ingest_job_id=job_id,
                )
            except Exception as exc:  # noqa: BLE001
                tracking_enqueue_error = str(exc)
                _logger.exception(
                    "private fund tracking enqueue failed after ingest: job_id=%s dataset_id=%s",
                    job_id,
                    dataset_id,
                )
            try:
                valuation_tracking_jobs = private_fund_valuation_tracking.enqueue_model_documents(
                    _collection_db_path(dataset_id),
                    dataset_id,
                    include_history=False,
                )
                # Model-version jobs enqueue their own version-scoped market and
                # context work after the model identity is known.
            except Exception as exc:
                valuation_tracking_enqueue_error = str(exc)
                _logger.exception(
                    "private fund valuation tracking enqueue failed after ingest: "
                    "job_id=%s dataset_id=%s",
                    job_id,
                    dataset_id,
                )
            try:
                preinvestment_extraction = _run_pipeline_preinvestment_extraction(
                    job_id,
                    payload,
                )
            except Exception as exc:  # indexing remains usable for retry
                preinvestment_extraction_error = str(exc)
                preinvestment_extraction = {
                    "status": "failed",
                    "message": (
                        "Indexing completed, but automatic pre-investment extraction failed."
                    ),
                    "required_category_count": 5,
                    "recognized_category_count": 0,
                }
                _logger.exception(
                    "pre-investment extraction failed after ingest: job_id=%s dataset_id=%s",
                    job_id,
                    dataset_id,
                )
        result_payload = ingest.result_to_dict(result)
        result_payload["tracking_jobs"] = tracking_jobs
        result_payload["valuation_tracking_jobs"] = valuation_tracking_jobs
        result_payload["preinvestment_extraction"] = preinvestment_extraction
        if tracking_enqueue_error:
            result_payload["tracking_enqueue_error"] = tracking_enqueue_error
        if valuation_tracking_enqueue_error:
            result_payload["valuation_tracking_enqueue_error"] = valuation_tracking_enqueue_error
        if preinvestment_extraction_error:
            result_payload["preinvestment_extraction_error"] = preinvestment_extraction_error
        _sync_derived_resource_import(dataset_id, job_id, result.status)
        with _PRIVATE_FUND_PIPELINE_JOBS_LOCK:
            _PRIVATE_FUND_PIPELINE_JOBS[job_id] = {
                "job_id": job_id,
                "dataset_id": dataset_id,
                "workspace_root": payload["workspace_root"],
                # Indexing is the upload contract. Automatic pre-investment
                # extraction is follow-up enrichment and must not downgrade a
                # successfully indexed document to a warning or failure.
                "status": result.status,
                "started_at": result.started_at,
                "finished_at": _now_iso(),
                "result": result_payload,
                "message": result.message,
            }
    except Exception as exc:  # noqa: BLE001
        _logger.exception(
            "private fund project pipeline failed: job_id=%s dataset_id=%s", job_id, dataset_id
        )
        _sync_derived_resource_import(dataset_id, job_id, "failed", error=str(exc))
        with _PRIVATE_FUND_PIPELINE_JOBS_LOCK:
            _PRIVATE_FUND_PIPELINE_JOBS[job_id] = {
                **_PRIVATE_FUND_PIPELINE_JOBS.get(job_id, {}),
                "job_id": job_id,
                "dataset_id": dataset_id,
                "status": "failed",
                "finished_at": _now_iso(),
                "message": str(exc),
            }


def _sync_derived_resource_import(
    dataset_id: str,
    pipeline_job_id: str,
    status: str,
    *,
    error: str = "",
) -> None:
    try:
        private_fund_valuation_agent.update_resource_import_for_pipeline(
            _collection_db_path(dataset_id),
            dataset_id,
            pipeline_job_id,
            status,
            error=error,
        )
    except Exception:  # noqa: BLE001
        _logger.exception(
            "failed to update derived-model resource state: dataset_id=%s job_id=%s",
            dataset_id,
            pipeline_job_id,
        )


def _queue_project_pipeline_job(
    dataset_id: str,
    background_tasks: BackgroundTasks,
    request: RunProjectPipelineRequest | None = None,
) -> dict[str, Any]:
    row = _require_project_row(dataset_id)
    uploads_dir = _seed_uploads_from_raw(dataset_id)
    if not _supported_files_in(uploads_dir):
        raise HTTPException(
            status_code=400,
            detail="Upload at least one supported document before running pipeline.",
        )
    job_id = hashlib.sha256(f"{dataset_id}\0{_now_iso()}".encode("utf-8")).hexdigest()[:16]
    payload = {
        "dataset_id": dataset_id,
        "dataset_name": row["name"],
        "company_name": row["company_name"],
        "company_ticker": row["company_ticker"],
        "directory_path": str(uploads_dir),
        "workspace_root": str(_dataset_workspace_root()),
        "recursive": request.recursive if request else True,
        "reset": request.reset if request else False,
        "_tenant": tenant_job_payload(),
    }
    with _PRIVATE_FUND_PIPELINE_JOBS_LOCK:
        _PRIVATE_FUND_PIPELINE_JOBS[job_id] = {
            "job_id": job_id,
            "dataset_id": dataset_id,
            "status": "queued",
            "created_at": _now_iso(),
            "directory_path": str(uploads_dir),
            "workspace_root": str(_dataset_workspace_root()),
        }
    background_tasks.add_task(_project_pipeline_worker, job_id, payload)
    return dict(_PRIVATE_FUND_PIPELINE_JOBS[job_id])


def _trace_payload(demo: PdfResearchDemo, citations: list[Citation]) -> list[dict[str, Any]]:
    return [_jsonable(demo.trace_citation(citation.citation_id)) for citation in citations]


def _load_chat_client() -> tuple[ChatClient | None, dict[str, Any]]:
    if os.environ.get("PRIVATE_FUND_USE_LLM", "1").strip().lower() in {"0", "false", "no"}:
        return None, {"enabled": False, "reason": "PRIVATE_FUND_USE_LLM disabled"}

    tenant = current_tenant()
    if tenant is not None:
        from omnigent.server.user_llm_gateway import issue_user_llm_token

        gateway = os.environ.get(
            "OMNIGENT_INTERNAL_LLM_GATEWAY_URL",
            "http://127.0.0.1:6767/internal/private-fund/llm",
        ).rstrip("/")
        config = LLMConfig(
            model_name="private-fund-default",
            base_url=f"{gateway}/v1",
            api_key=issue_user_llm_token(tenant.user_id, f"pipeline:{tenant.data_namespace}"),
            timeout_seconds=600,
            source="user-scoped local gateway",
        )
        return OpenAICompatibleChatClient(config), config.safe_summary()

    config_path = os.environ.get("PRIVATE_FUND_LLM_CONFIG") or None
    try:
        config = load_llm_config(config_path)
    except Exception as exc:  # noqa: BLE001
        _logger.warning("Could not load private fund LLM config: %s", exc)
        return None, {"enabled": False, "error": str(exc)}
    if config is None:
        return None, {"enabled": False, "reason": "No OpenAI-compatible LLM config found"}
    return OpenAICompatibleChatClient(config), config.safe_summary()


def _safe_float(value: str | None, default: float) -> float:
    try:
        return float(value) if value is not None else default
    except (TypeError, ValueError):
        return default


def _safe_page_no(page_no: int) -> int:
    page = int(page_no)
    if page < 1:
        raise HTTPException(status_code=400, detail="page_no must be >= 1")
    return page


def _require_tool(name: str) -> str:
    tool = shutil.which(name)
    if not tool:
        raise HTTPException(status_code=500, detail=f"Required PDF tool not found: {name}")
    return tool


def _render_cache_key(pdf_path: Path, page_no: int, dpi: int) -> str:
    stat = pdf_path.stat()
    raw = f"{pdf_path}:{stat.st_size}:{stat.st_mtime_ns}:{page_no}:{dpi}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:24]


def _png_size(path: Path) -> tuple[int, int]:
    data = path.read_bytes()[:24]
    if len(data) < 24 or data[:8] != b"\x89PNG\r\n\x1a\n":
        raise HTTPException(status_code=500, detail="Rendered PDF page is not a valid PNG.")
    return int.from_bytes(data[16:20], "big"), int.from_bytes(data[20:24], "big")


def _dataset_workspace_root() -> Path:
    tenant_root = current_dataset_root(DATASET_WORKSPACE_DIR)
    if tenant_root != DATASET_WORKSPACE_DIR:
        return tenant_root
    override = os.environ.get("PRIVATE_FUND_DATASET_WORKSPACE")
    return Path(override).expanduser().resolve() if override else DATASET_WORKSPACE_DIR


def _active_dataset_id(workspace_root: Path, dataset_id: str | None = None) -> str | None:
    if dataset_id:
        return dataset_id
    registry = workspace_root / "datasets.sqlite3"
    if not registry.exists():
        return None
    try:
        with sqlite3.connect(str(registry), timeout=5) as conn:
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA busy_timeout=5000")
            row = conn.execute(
                "SELECT active_dataset_id FROM dataset_state WHERE id = 1"
            ).fetchone()
    except sqlite3.Error:
        return None
    value = row["active_dataset_id"] if row else None
    return str(value) if value else None


def _active_collection_db(dataset_id: str | None = None) -> tuple[Path, str] | None:
    workspace_root = _dataset_workspace_root()
    active_dataset = _active_dataset_id(workspace_root, dataset_id)
    if not active_dataset:
        return None
    collection_db = workspace_root / active_dataset / "meta" / "collection.sqlite3"
    if not collection_db.exists():
        return None
    return collection_db, active_dataset


def _safe_dataset_stored_path(raw_path: Any, dataset_id: str) -> Path | None:
    try:
        candidate = Path(str(raw_path or "")).expanduser().resolve()
    except (OSError, RuntimeError):
        return None
    if current_tenant() is None:
        return candidate
    try:
        allowed_root = _project_dataset_root(dataset_id).resolve()
    except (OSError, RuntimeError):
        return None
    if not candidate.is_relative_to(allowed_root):
        return None
    return candidate


def _dataset_document_by_name(
    file_name: str,
    dataset_id: str | None = None,
    *,
    file_types: set[str] | None = None,
) -> tuple[sqlite3.Row, Path, str] | None:
    clean_name = Path(file_name).name.strip()
    if not clean_name:
        return None
    collection = _active_collection_db(dataset_id)
    if collection is None:
        return None
    collection_db, active_dataset = collection
    type_filter = ""
    params: list[Any] = [clean_name, clean_name, Path(clean_name).stem, f"%/{clean_name}"]
    if file_types:
        placeholders = ",".join("?" for _ in file_types)
        type_filter = f"AND ltrim(lower(file_type), '.') IN ({placeholders})"
        params.extend(sorted(file_types))
    try:
        with sqlite3.connect(str(collection_db), timeout=5) as conn:
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA busy_timeout=5000")
            row = conn.execute(
                f"""
                SELECT *
                FROM documents
                WHERE deleted_at IS NULL
                  AND (
                    original_filename = ? COLLATE NOCASE
                    OR source_name = ? COLLATE NOCASE
                    OR title = ? COLLATE NOCASE
                    OR stored_path LIKE ? COLLATE NOCASE
                    OR ? LIKE '%' || original_filename COLLATE NOCASE
                  )
                  {type_filter}
                ORDER BY original_filename
                LIMIT 1
                """,
                [*params[:4], clean_name, *params[4:]],
            ).fetchone()
    except sqlite3.Error:
        return None
    return (row, collection_db, active_dataset) if row else None


def _dataset_pdf_path_by_name(pdf_name: str, dataset_id: str | None = None) -> Path | None:
    document = _dataset_document_by_name(pdf_name, dataset_id, file_types={"pdf"})
    if document is None:
        return None
    row, _, active_dataset = document
    candidate = _safe_dataset_stored_path(row["stored_path"], active_dataset)
    if candidate is None:
        return None
    if candidate.is_file() and candidate.suffix.lower() == ".pdf":
        return candidate
    return None


def _searchable_text(value: str | None) -> str:
    if not value:
        return ""
    return re.sub(r"[\W_]+", "", value.lower(), flags=re.UNICODE)


def _source_match_score(query: str | None, text: str) -> float:
    query_text = _searchable_text(query)
    page_text = _searchable_text(text)
    if not page_text:
        return 0.0
    if not query_text:
        return 0.0
    if query_text in page_text:
        return float(len(query_text)) + 1000.0

    cjk_chars = re.findall(r"[\u4e00-\u9fff]", query_text)
    grams = {query_text[index : index + 2] for index in range(max(0, len(query_text) - 1))}
    grams = {gram for gram in grams if len(gram) == 2 and re.search(r"[\u4e00-\u9fff]", gram)}
    words = {
        token
        for token in re.findall(r"[a-z0-9]{2,}|[\u4e00-\u9fff]{2,}", query_text)
        if len(token) >= 2
    }
    hits = sum(1 for gram in grams if gram in page_text)
    word_hits = sum(len(word) for word in words if word in page_text)
    cjk_hits = sum(1 for char in cjk_chars if char in page_text)
    return hits * 3.0 + word_hits * 2.0 + cjk_hits * 0.1


def _dataset_pdf_path_by_page_quote(
    page_no: int,
    *,
    quote: str | None = None,
    dataset_id: str | None = None,
) -> Path | None:
    collection = _active_collection_db(dataset_id)
    if collection is None:
        return None
    collection_db, active_dataset = collection
    try:
        with sqlite3.connect(str(collection_db), timeout=5) as conn:
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA busy_timeout=5000")
            rows = conn.execute(
                """
                SELECT d.stored_path, d.original_filename, p.text
                FROM pdf_pages p
                JOIN documents d ON d.doc_id = p.doc_id
                WHERE d.file_type = 'pdf'
                  AND d.deleted_at IS NULL
                  AND p.page_number = ?
                ORDER BY d.original_filename
                """,
                (page_no,),
            ).fetchall()
    except sqlite3.Error:
        return None

    best_path: Path | None = None
    best_score = -1.0
    for row in rows:
        candidate = _safe_dataset_stored_path(row["stored_path"], active_dataset)
        if candidate is None or not candidate.is_file() or candidate.suffix.lower() != ".pdf":
            continue
        score = _source_match_score(quote, row["text"])
        if score > best_score:
            best_score = score
            best_path = candidate
    return best_path


def _decode_json_value(value: str | None, default: Any = None) -> Any:
    if not value:
        return default
    try:
        return json.loads(value)
    except (TypeError, ValueError, json.JSONDecodeError):
        return default


def _dataset_pdf_path_by_evidence_id(
    evidence_id: str | None,
    dataset_id: str | None = None,
) -> Path | None:
    if not evidence_id:
        return None
    kind, _, raw_id = evidence_id.partition(":")
    if kind != "chunk" or not raw_id:
        return None
    collection = _active_collection_db(dataset_id)
    if collection is None:
        return None
    collection_db, active_dataset = collection
    try:
        with sqlite3.connect(str(collection_db), timeout=5) as conn:
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA busy_timeout=5000")
            row = conn.execute(
                """
                SELECT d.stored_path
                FROM chunks c
                JOIN documents d ON d.doc_id = c.doc_id
                WHERE c.chunk_id = ?
                  AND d.file_type = 'pdf'
                LIMIT 1
                """,
                (raw_id,),
            ).fetchone()
    except sqlite3.Error:
        return None
    if row is None:
        return None
    candidate = _safe_dataset_stored_path(row["stored_path"], active_dataset)
    if candidate is None:
        return None
    return candidate if candidate.is_file() and candidate.suffix.lower() == ".pdf" else None


_PREVIEWABLE_ARTIFACT_SUFFIXES = {
    ".csv",
    ".html",
    ".json",
    ".markdown",
    ".md",
    ".pdf",
    ".txt",
}
_ARTIFACT_DIRECTORIES = {"memos", "reports"}


def _project_relative_storage_path(dataset_id: str, raw_path: Any) -> str | None:
    """Return a tenant-validated path relative to the current project root."""
    if not raw_path:
        return None
    project_root = _project_dataset_root(dataset_id).resolve()
    candidate = Path(str(raw_path)).expanduser()
    if not candidate.is_absolute():
        candidate = project_root / candidate
    try:
        relative = candidate.resolve().relative_to(project_root)
    except (OSError, ValueError):
        return None
    return relative.as_posix() if relative.parts else None


def _project_artifact_relative_path(dataset_id: str, raw_path: Any) -> str | None:
    """Return a project-relative artifact path without exposing server directories."""
    relative_path = _project_relative_storage_path(dataset_id, raw_path)
    if relative_path is None:
        return None
    relative = Path(relative_path)
    if not relative.parts or relative.parts[0] not in _ARTIFACT_DIRECTORIES:
        return None
    return relative.as_posix()


def _project_artifact_descriptor(dataset_id: str, raw_path: Any) -> dict[str, Any] | None:
    relative_path = _project_artifact_relative_path(dataset_id, raw_path)
    if relative_path is None:
        return None
    suffix = Path(relative_path).suffix.lower()
    if suffix not in _PREVIEWABLE_ARTIFACT_SUFFIXES:
        return None
    return {
        "format": suffix.lstrip("."),
        "path": relative_path,
        "url": "/v1/private-fund/dataset/memo/file?"
        + urlencode({"dataset_id": dataset_id, "path": relative_path}),
    }


def _normalize_artifact_request_path(raw_path: str, dataset_id: str | None) -> tuple[str, str]:
    """Resolve legacy absolute and new relative artifact references to a project scope."""
    value = str(raw_path or "").strip().replace("\\", "/")
    if not value:
        raise HTTPException(status_code=400, detail="memo artifact path is required")

    workspace_root = _dataset_workspace_root().resolve()
    requested_dataset = str(dataset_id or "").strip()
    raw_candidate = Path(value).expanduser()
    if raw_candidate.is_absolute():
        try:
            workspace_relative = raw_candidate.resolve().relative_to(workspace_root)
        except (OSError, ValueError) as exc:
            # Return 404 instead of revealing whether another tenant owns the path.
            raise HTTPException(status_code=404, detail="Memo artifact not found.") from exc
        if len(workspace_relative.parts) < 3:
            raise HTTPException(status_code=404, detail="Memo artifact not found.")
        inferred_dataset = workspace_relative.parts[0]
        if requested_dataset and requested_dataset != inferred_dataset:
            raise HTTPException(status_code=404, detail="Memo artifact not found.")
        return inferred_dataset, Path(*workspace_relative.parts[1:]).as_posix()

    parts = Path(value).parts
    if len(parts) >= 3 and parts[0] == "private_fund_datasets":
        inferred_dataset = parts[1]
        if requested_dataset and requested_dataset != inferred_dataset:
            raise HTTPException(status_code=404, detail="Memo artifact not found.")
        return inferred_dataset, Path(*parts[2:]).as_posix()
    if not requested_dataset:
        raise HTTPException(
            status_code=400,
            detail="dataset_id is required for a relative memo artifact path",
        )
    return requested_dataset, Path(*parts).as_posix()


def _dataset_memo_artifact_path(raw_path: str, dataset_id: str | None = None) -> Path:
    active_dataset, relative_path = _normalize_artifact_request_path(raw_path, dataset_id)
    _require_project_row(active_dataset)
    project_root = _project_dataset_root(active_dataset).resolve()
    try:
        candidate = (project_root / relative_path).resolve()
        relative = candidate.relative_to(project_root)
    except (OSError, ValueError) as exc:
        raise HTTPException(status_code=404, detail="Memo artifact not found.") from exc
    if not relative.parts or relative.parts[0] not in _ARTIFACT_DIRECTORIES:
        raise HTTPException(status_code=404, detail="Memo artifact not found.")
    if candidate.suffix.lower() not in _PREVIEWABLE_ARTIFACT_SUFFIXES:
        raise HTTPException(status_code=400, detail="This artifact format cannot be previewed.")
    if not candidate.is_file():
        raise HTTPException(status_code=404, detail="Memo artifact not found.")
    return candidate


def _is_precise_pdf_bbox(bbox: Any, page_width: float, page_height: float) -> bool:
    if not isinstance(bbox, (list, tuple)) or len(bbox) != 4:
        return False
    try:
        x_min, y_min, x_max, y_max = (float(value) for value in bbox)
    except (TypeError, ValueError):
        return False
    width = max(0.0, x_max - x_min)
    height = max(0.0, y_max - y_min)
    if width <= 0 or height <= 0:
        return False
    if page_width and width >= page_width * 0.92 and height >= page_height * 0.92:
        return False
    return True


def _dataset_chunk_citation(row: sqlite3.Row) -> str:
    filename = row["original_filename"]
    page_start = row["page_start"]
    page_end = row["page_end"]
    if page_start and page_end and page_end != page_start:
        return f"{filename} p.{page_start}-{page_end}"
    if page_start:
        return f"{filename} p.{page_start}"
    return str(row["display_text"] or row["source_ref"] or filename)


def _dataset_chunk_match_score(row: sqlite3.Row, quote: str | None, tokens: list[str]) -> float:
    if not tokens:
        return 0.0
    text = " ".join(
        str(row[key] or "")
        for key in ("content", "title_path", "summary", "source_ref", "display_text")
    )
    score = _score_text(text, tokens)
    quote_text = _normalize_match_text(quote or "")
    content_text = _normalize_match_text(str(row["content"] or ""))
    if quote_text and quote_text in content_text:
        score += min(80.0, 20.0 + len(quote_text) * 0.5)
    return score


def _best_dataset_pdf_chunk(
    pdf_path: Path,
    page_no: int,
    *,
    quote: str | None = None,
    evidence_id: str | None = None,
    dataset_id: str | None = None,
) -> _DatasetPdfChunk | None:
    collection = _active_collection_db(dataset_id)
    if collection is None:
        return None
    collection_db, _active_dataset = collection
    tokens = _query_tokens(quote)

    raw_evidence_id = ""
    if evidence_id:
        kind, _, raw_id = evidence_id.partition(":")
        raw_evidence_id = raw_id if kind == "chunk" else ""

    sql = """
        SELECT c.chunk_id, c.content, c.content_type, c.title_path, c.summary,
               c.source_ref, c.chunk_index, d.doc_id, d.original_filename, d.stored_path, l.page_start,
               l.page_end, l.bbox_json, l.display_text
        FROM chunks c
        JOIN documents d ON d.doc_id = c.doc_id
        LEFT JOIN chunk_locations l
          ON l.chunk_id = c.chunk_id
         AND l.location_index = (
             SELECT MIN(location_index) FROM chunk_locations WHERE chunk_id = c.chunk_id
         )
        WHERE d.file_type = 'pdf'
          AND c.content_type IN ('pdf_speaker_turn', 'pdf_page')
    """
    params: list[Any] = []
    if raw_evidence_id:
        sql += " AND c.chunk_id = ?"
        params.append(raw_evidence_id)
    else:
        sql += """
          AND d.deleted_at IS NULL
          AND (
            d.stored_path = ?
            OR d.original_filename = ?
          )
          AND l.page_start IS NOT NULL
          AND ? BETWEEN l.page_start AND COALESCE(l.page_end, l.page_start)
        """
        params.extend([str(pdf_path), pdf_path.name, page_no])
    sql += " ORDER BY c.chunk_index"

    try:
        with sqlite3.connect(str(collection_db), timeout=5) as conn:
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA busy_timeout=5000")
            rows = conn.execute(sql, params).fetchall()
    except sqlite3.Error:
        return None

    if raw_evidence_id and rows:
        row = rows[0]
        return _DatasetPdfChunk(
            evidence_id=f"chunk:{row['chunk_id']}",
            doc_id=row["doc_id"],
            chunk_id=row["chunk_id"],
            chunk_index=int(row["chunk_index"]),
            content_type=row["content_type"],
            content=row["content"],
            citation=_dataset_chunk_citation(row),
            bbox=_decode_json_value(row["bbox_json"], None),
            match_score=9999.0,
        )

    if not rows or not tokens:
        return None

    scored: list[tuple[float, float, int, sqlite3.Row]] = []
    for row in rows:
        score = _dataset_chunk_match_score(row, quote, tokens)
        if score < 4.0:
            continue
        normalized_length = max(1.0, len(_normalize_match_text(str(row["content"] or ""))) / 260.0)
        density = score / normalized_length
        specificity = 2 if row["content_type"] == "pdf_speaker_turn" else 1
        scored.append((score, density, specificity, row))
    if not scored:
        return None

    best_score = max(item[0] for item in scored)
    close_matches = [item for item in scored if item[0] >= best_score * 0.55]
    score, density, _specificity, row = max(
        close_matches,
        key=lambda item: (item[2], item[1], item[0]),
    )
    return _DatasetPdfChunk(
        evidence_id=f"chunk:{row['chunk_id']}",
        doc_id=row["doc_id"],
        chunk_id=row["chunk_id"],
        chunk_index=int(row["chunk_index"]),
        content_type=row["content_type"],
        content=row["content"],
        citation=_dataset_chunk_citation(row),
        bbox=_decode_json_value(row["bbox_json"], None),
        match_score=round(score + density * 0.001, 3),
    )


def _following_answer_chunk_bboxes(
    selected: _DatasetPdfChunk,
    page_no: int,
    *,
    page_width: float,
    page_height: float,
    dataset_id: str | None = None,
) -> list[tuple[float, float, float, float]]:
    if not _has_question_cue(selected.content):
        return []
    question_speaker = _speaker_id(selected.content.splitlines()[0] if selected.content else "")
    if not question_speaker:
        return []

    collection = _active_collection_db(dataset_id)
    if collection is None:
        return []
    collection_db, _active_dataset = collection
    try:
        with sqlite3.connect(str(collection_db), timeout=5) as conn:
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA busy_timeout=5000")
            rows = conn.execute(
                """
                SELECT c.content, c.chunk_index, l.bbox_json
                FROM chunks c
                JOIN chunk_locations l ON l.chunk_id = c.chunk_id
                WHERE c.doc_id = ?
                  AND c.content_type = 'pdf_speaker_turn'
                  AND c.chunk_index > ?
                  AND l.page_start = ?
                ORDER BY c.chunk_index
                LIMIT 8
                """,
                (selected.doc_id, selected.chunk_index, page_no),
            ).fetchall()
    except sqlite3.Error:
        return []

    answer_speaker: str | None = None
    bboxes: list[tuple[float, float, float, float]] = []
    for row in rows:
        speaker = _speaker_id(str(row["content"] or "").splitlines()[0])
        if not speaker:
            continue
        if answer_speaker is None:
            if speaker == question_speaker:
                continue
            answer_speaker = speaker
        elif speaker != answer_speaker:
            break
        bbox = _decode_json_value(row["bbox_json"], None)
        if _is_precise_pdf_bbox(bbox, page_width, page_height):
            bboxes.append(tuple(float(value) for value in bbox))
    return bboxes


def _column_index(column: str) -> int:
    value = 0
    for char in column.upper():
        if not ("A" <= char <= "Z"):
            raise ValueError(f"Invalid Excel column: {column}")
        value = value * 26 + (ord(char) - ord("A") + 1)
    return value


def _column_label(index: int) -> str:
    if index < 1:
        raise ValueError(f"Invalid Excel column index: {index}")
    chars: list[str] = []
    value = index
    while value:
        value, remainder = divmod(value - 1, 26)
        chars.append(chr(ord("A") + remainder))
    return "".join(reversed(chars))


def _excel_range_ref(row_min: int, col_min: int, row_max: int, col_max: int) -> str:
    start = f"{_column_label(col_min)}{row_min}"
    end = f"{_column_label(col_max)}{row_max}"
    return start if start == end else f"{start}:{end}"


def _parse_excel_range(range_ref: str) -> tuple[int, int, int, int]:
    clean = range_ref.strip().replace("$", "")
    match = re.fullmatch(
        r"([A-Za-z]{1,3})([1-9]\d{0,6})(?::([A-Za-z]{1,3})([1-9]\d{0,6}))?",
        clean,
    )
    if not match:
        raise HTTPException(status_code=400, detail=f"Invalid Excel range: {range_ref}")
    start_col = _column_index(match.group(1))
    start_row = int(match.group(2))
    end_col = _column_index(match.group(3) or match.group(1))
    end_row = int(match.group(4) or match.group(2))
    row_min, row_max = sorted((start_row, end_row))
    col_min, col_max = sorted((start_col, end_col))
    if row_max > EXCEL_MAX_ROW or col_max > EXCEL_MAX_COLUMN:
        raise HTTPException(
            status_code=400, detail=f"Excel range exceeds worksheet limits: {range_ref}"
        )
    return row_min, row_max, col_min, col_max


def _excel_sheet_key(value: str) -> str:
    normalized = unicodedata.normalize("NFKC", value).replace("\u00a0", " ").strip()
    if len(normalized) >= 2 and normalized[0] == normalized[-1] == "'":
        normalized = normalized[1:-1].replace("''", "'")
    return " ".join(normalized.split()).casefold()


def _excel_range_window(
    bounds: tuple[int, int, int, int],
    *,
    window_row: int | None = None,
    window_col: int | None = None,
) -> dict[str, int | bool | None | str]:
    row_min, row_max, col_min, col_max = bounds
    requested_rows = row_max - row_min + 1
    requested_cols = col_max - col_min + 1
    page_cols = min(requested_cols, EXCEL_SOURCE_MAX_COLUMNS)
    page_rows = min(
        requested_rows,
        EXCEL_SOURCE_MAX_ROWS,
        max(1, EXCEL_SOURCE_MAX_GRID_CELLS // page_cols),
    )
    # Respect an explicit cursor even when the final window is shorter than a
    # full page. Back-shifting to fill the page would make adjacent windows
    # overlap and cause users to review the same evidence twice.
    row_start = min(max(window_row or row_min, row_min), row_max)
    col_start = min(max(window_col or col_min, col_min), col_max)
    row_end = min(row_max, row_start + page_rows - 1)
    col_end = min(col_max, col_start + page_cols - 1)
    return {
        "row_start": row_start,
        "row_end": row_end,
        "col_start": col_start,
        "col_end": col_end,
        "row_count": row_end - row_start + 1,
        "col_count": col_end - col_start + 1,
        "truncated": row_start > row_min
        or row_end < row_max
        or col_start > col_min
        or col_end < col_max,
        "display_range_ref": _excel_range_ref(row_start, col_start, row_end, col_end),
        "previous_row_start": max(row_min, row_start - page_rows) if row_start > row_min else None,
        "next_row_start": row_end + 1 if row_end < row_max else None,
        "previous_col_start": max(col_min, col_start - page_cols) if col_start > col_min else None,
        "next_col_start": col_end + 1 if col_end < col_max else None,
    }


def _excel_document_by_locator(
    workbook_name: str | None,
    *,
    sheet_name: str | None,
    range_ref: str | None,
    dataset_id: str | None,
) -> tuple[sqlite3.Row, Path, str]:
    if workbook_name:
        document = _dataset_document_by_name(
            workbook_name, dataset_id, file_types=EXCEL_FILE_TYPES
        )
        if document is None:
            raise HTTPException(
                status_code=404, detail=f"Excel workbook not found in dataset: {workbook_name}"
            )
        return document

    if not sheet_name:
        raise HTTPException(
            status_code=400,
            detail="workbook_name or sheet_name is required for an Excel source",
        )
    collection = _active_collection_db(dataset_id)
    if collection is None:
        raise HTTPException(status_code=404, detail="Private-fund dataset is not available")
    collection_db, active_dataset = collection
    sheet_key = _excel_sheet_key(sheet_name)
    try:
        with sqlite3.connect(str(collection_db), timeout=5) as conn:
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA busy_timeout=5000")
            rows = conn.execute(
                """
                SELECT d.*, s.sheet_name AS locator_sheet_name
                FROM documents d
                JOIN excel_sheets s ON s.doc_id = d.doc_id
                WHERE d.deleted_at IS NULL
                  AND ltrim(lower(d.file_type), '.') IN ('xlsx', 'xls', 'xlsm', 'csv', 'excel')
                ORDER BY d.original_filename, s.sheet_index
                """
            ).fetchall()
            matches: dict[str, sqlite3.Row] = {}
            matched_sheet_names: dict[str, str] = {}
            for row in rows:
                if _excel_sheet_key(str(row["locator_sheet_name"] or "")) != sheet_key:
                    continue
                doc_id = str(row["doc_id"])
                matches[doc_id] = row
                matched_sheet_names[doc_id] = str(row["locator_sheet_name"])

            if len(matches) > 1 and range_ref:
                row_min, row_max, col_min, col_max = _parse_excel_range(range_ref)
                populated_matches: dict[str, sqlite3.Row] = {}
                for doc_id, row in matches.items():
                    has_cell = conn.execute(
                        """
                        SELECT 1
                        FROM excel_cells
                        WHERE doc_id = ? AND sheet_name = ?
                          AND row_index BETWEEN ? AND ?
                          AND col_index BETWEEN ? AND ?
                        LIMIT 1
                        """,
                        (
                            doc_id,
                            matched_sheet_names[doc_id],
                            row_min,
                            row_max,
                            col_min,
                            col_max,
                        ),
                    ).fetchone()
                    if has_cell is not None:
                        populated_matches[doc_id] = row
                if len(populated_matches) == 1:
                    matches = populated_matches
    except sqlite3.Error as exc:
        raise HTTPException(status_code=500, detail="Unable to resolve Excel source") from exc

    if not matches:
        raise HTTPException(
            status_code=404,
            detail=f"No Excel workbook in this dataset contains sheet: {sheet_name}",
        )
    if len(matches) > 1:
        names = ", ".join(sorted(str(row["original_filename"]) for row in matches.values()))
        raise HTTPException(
            status_code=409,
            detail=f"Excel source is ambiguous; specify workbook_name. Candidates: {names}",
        )
    return next(iter(matches.values())), collection_db, active_dataset


def _excel_workbook_source(
    workbook_name: str | None,
    *,
    sheet_name: str | None = None,
    range_ref: str | None = None,
    dataset_id: str | None = None,
    window_row: int | None = None,
    window_col: int | None = None,
) -> dict[str, Any]:
    doc, collection_db, active_dataset = _excel_document_by_locator(
        workbook_name,
        sheet_name=sheet_name,
        range_ref=range_ref,
        dataset_id=dataset_id,
    )
    doc_id = str(doc["doc_id"])

    try:
        with sqlite3.connect(str(collection_db), timeout=5) as conn:
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA busy_timeout=5000")
            sheets = conn.execute(
                """
                SELECT sheet_name, sheet_role, used_range, row_count, col_count,
                       non_empty_cell_count, formula_count, formula_density, summary
                FROM excel_sheets
                WHERE doc_id = ?
                ORDER BY sheet_index
                """,
                (doc_id,),
            ).fetchall()
            sheet_lookup = {_excel_sheet_key(str(row["sheet_name"])): row for row in sheets}

            if not sheet_name:
                return {
                    "kind": "excel",
                    "mode": "workbook",
                    "dataset_id": active_dataset,
                    "doc_id": doc_id,
                    "file_name": doc["original_filename"],
                    "stored_path": _project_relative_storage_path(
                        active_dataset, doc["stored_path"]
                    ),
                    "sheets": [_excel_sheet_payload(row) for row in sheets],
                }

            sheet = sheet_lookup.get(_excel_sheet_key(sheet_name))
            if sheet is None:
                raise HTTPException(
                    status_code=404,
                    detail=f"Sheet not found in workbook {doc['original_filename']}: {sheet_name}",
                )

            if not range_ref:
                regions = conn.execute(
                    """
                    SELECT region_type, cell_range, row_count, col_count,
                           non_empty_cell_count, formula_count, summary
                    FROM excel_regions
                    WHERE doc_id = ? AND lower(sheet_name) = lower(?)
                    ORDER BY region_index
                    LIMIT 40
                    """,
                    (doc_id, sheet["sheet_name"]),
                ).fetchall()
                return {
                    "kind": "excel",
                    "mode": "sheet",
                    "dataset_id": active_dataset,
                    "doc_id": doc_id,
                    "file_name": doc["original_filename"],
                    "stored_path": _project_relative_storage_path(
                        active_dataset, doc["stored_path"]
                    ),
                    "sheet": _excel_sheet_payload(sheet),
                    "regions": [_excel_region_payload(row) for row in regions],
                }

            requested_bounds = _parse_excel_range(range_ref)
            requested_row_min, requested_row_max, requested_col_min, requested_col_max = (
                requested_bounds
            )
            indexed_stats = conn.execute(
                """
                SELECT COUNT(*) AS cell_count,
                       MIN(row_index) AS first_row,
                       MIN(col_index) AS first_col
                FROM excel_cells
                WHERE doc_id = ?
                  AND lower(sheet_name) = lower(?)
                  AND row_index BETWEEN ? AND ?
                  AND col_index BETWEEN ? AND ?
                """,
                (
                    doc_id,
                    sheet["sheet_name"],
                    requested_row_min,
                    requested_row_max,
                    requested_col_min,
                    requested_col_max,
                ),
            ).fetchone()
            window = _excel_range_window(
                requested_bounds,
                window_row=window_row,
                window_col=window_col,
            )
            # A citation may cover a large, sparse rectangle whose first tile is
            # blank. On the initial request, jump to the first indexed content
            # instead of returning a misleading empty preview.
            if (
                window_row is None
                and window_col is None
                and indexed_stats
                and int(indexed_stats["cell_count"] or 0) > 0
            ):
                first_cell = conn.execute(
                    """
                    SELECT row_index, col_index
                    FROM excel_cells
                    WHERE doc_id = ?
                      AND lower(sheet_name) = lower(?)
                      AND row_index BETWEEN ? AND ?
                      AND col_index BETWEEN ? AND ?
                    ORDER BY row_index, col_index
                    LIMIT 1
                    """,
                    (
                        doc_id,
                        sheet["sheet_name"],
                        requested_row_min,
                        requested_row_max,
                        requested_col_min,
                        requested_col_max,
                    ),
                ).fetchone()
                if first_cell and not (
                    int(window["row_start"])
                    <= int(first_cell["row_index"])
                    <= int(window["row_end"])
                    and int(window["col_start"])
                    <= int(first_cell["col_index"])
                    <= int(window["col_end"])
                ):
                    window = _excel_range_window(
                        requested_bounds,
                        window_row=max(requested_row_min, int(first_cell["row_index"]) - 1),
                        window_col=max(requested_col_min, int(first_cell["col_index"]) - 1),
                    )
            cells = conn.execute(
                """
                SELECT cell_ref, row_index, col_index, display_value, raw_value,
                       numeric_value, formula, cached_value, number_format,
                       row_label, col_label, period, unit, is_formula
                FROM excel_cells
                WHERE doc_id = ?
                  AND lower(sheet_name) = lower(?)
                  AND row_index BETWEEN ? AND ?
                  AND col_index BETWEEN ? AND ?
                ORDER BY row_index, col_index
                """,
                (
                    doc_id,
                    sheet["sheet_name"],
                    int(window["row_start"]),
                    int(window["row_end"]),
                    int(window["col_start"]),
                    int(window["col_end"]),
                ),
            ).fetchall()
            nearby_cells: list[sqlite3.Row] = []
            empty_reason: str | None = None
            if int(indexed_stats["cell_count"] or 0) == 0:
                indexed_sheet_count = conn.execute(
                    """
                    SELECT COUNT(*) FROM excel_cells
                    WHERE doc_id = ? AND lower(sheet_name) = lower(?)
                    """,
                    (doc_id, sheet["sheet_name"]),
                ).fetchone()[0]
                empty_reason = (
                    "requested_range_empty"
                    if int(indexed_sheet_count or 0) > 0
                    else "cell_index_unavailable"
                )
                nearby_cells = conn.execute(
                    """
                    SELECT cell_ref, row_index, col_index, display_value, raw_value,
                           numeric_value, formula, cached_value, number_format,
                           row_label, col_label, period, unit, is_formula
                    FROM excel_cells
                    WHERE doc_id = ?
                      AND lower(sheet_name) = lower(?)
                      AND row_index BETWEEN ? AND ?
                      AND col_index BETWEEN ? AND ?
                    ORDER BY row_index, col_index
                    LIMIT 120
                    """,
                    (
                        doc_id,
                        sheet["sheet_name"],
                        max(1, requested_row_min - EXCEL_SOURCE_NEARBY_RADIUS),
                        min(EXCEL_MAX_ROW, requested_row_max + EXCEL_SOURCE_NEARBY_RADIUS),
                        max(1, requested_col_min - EXCEL_SOURCE_NEARBY_RADIUS),
                        min(EXCEL_MAX_COLUMN, requested_col_max + EXCEL_SOURCE_NEARBY_RADIUS),
                    ),
                ).fetchall()
    except HTTPException:
        raise
    except sqlite3.Error as exc:
        raise HTTPException(status_code=500, detail=f"Could not read Excel source: {exc}") from exc

    return {
        "kind": "excel",
        "mode": "range",
        "dataset_id": active_dataset,
        "doc_id": doc_id,
        "file_name": doc["original_filename"],
        "stored_path": _project_relative_storage_path(active_dataset, doc["stored_path"]),
        "sheet": _excel_sheet_payload(sheet),
        "range_ref": str(window["display_range_ref"]),
        "requested_range_ref": range_ref,
        "row_min": int(window["row_start"]),
        "row_max": int(window["row_end"]),
        "col_min": int(window["col_start"]),
        "col_max": int(window["col_end"]),
        "requested_row_min": requested_row_min,
        "requested_row_max": requested_row_max,
        "requested_col_min": requested_col_min,
        "requested_col_max": requested_col_max,
        "column_labels": [
            _column_label(index)
            for index in range(int(window["col_start"]), int(window["col_end"]) + 1)
        ],
        "cells": [_excel_cell_payload(row) for row in cells],
        "nearby_cells": [_excel_cell_payload(row) for row in nearby_cells],
        "empty_reason": empty_reason,
        "total_non_empty_cell_count": int(indexed_stats["cell_count"] or 0),
        "window": window,
    }


def _document_text_preview(file_name: str, dataset_id: str) -> dict[str, Any]:
    document = _dataset_document_by_name(file_name, dataset_id)
    if document is None:
        raise HTTPException(status_code=404, detail=f"Document not found: {file_name}")
    doc, collection_db, active_dataset = document
    try:
        with sqlite3.connect(str(collection_db), timeout=5) as conn:
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA busy_timeout=5000")
            rows = conn.execute(
                """
                SELECT chunk_index, content, content_type, title_path, summary
                FROM chunks
                WHERE doc_id = ?
                ORDER BY chunk_index
                LIMIT 400
                """,
                (doc["doc_id"],),
            ).fetchall()
    except sqlite3.Error as exc:
        raise HTTPException(
            status_code=500, detail=f"Could not read document preview: {exc}"
        ) from exc

    parts: list[str] = []
    total_chars = 0
    for row in rows:
        content = str(row["content"] or row["summary"] or "").strip()
        if not content:
            continue
        remaining = 200_000 - total_chars
        if remaining <= 0:
            break
        parts.append(content[:remaining])
        total_chars += min(len(content), remaining)
    return {
        "kind": "document_text",
        "dataset_id": active_dataset,
        "doc_id": doc["doc_id"],
        "file_name": doc["original_filename"],
        "file_type": doc["file_type"],
        "stored_path": _project_relative_storage_path(active_dataset, doc["stored_path"]),
        "chunk_count": len(rows),
        "content_markdown": "\n\n".join(parts),
        "truncated": len(rows) >= 400 or total_chars >= 200_000,
    }


def _excel_sheet_payload(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "sheet_name": row["sheet_name"],
        "sheet_role": row["sheet_role"],
        "used_range": row["used_range"],
        "row_count": row["row_count"],
        "col_count": row["col_count"],
        "non_empty_cell_count": row["non_empty_cell_count"],
        "formula_count": row["formula_count"],
        "formula_density": row["formula_density"],
        "summary": row["summary"],
    }


def _excel_region_payload(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "region_type": row["region_type"],
        "cell_range": row["cell_range"],
        "row_count": row["row_count"],
        "col_count": row["col_count"],
        "non_empty_cell_count": row["non_empty_cell_count"],
        "formula_count": row["formula_count"],
        "summary": row["summary"],
    }


def _excel_cell_payload(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "cell_ref": row["cell_ref"],
        "row_index": row["row_index"],
        "col_index": row["col_index"],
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
        "is_formula": bool(row["is_formula"]),
    }


def _render_page_image(
    pdf_path: Path, page_no: int, dpi: int = SOURCE_RENDER_DPI
) -> tuple[Path, int, int]:
    page = _safe_page_no(page_no)
    SOURCE_RENDER_DIR.mkdir(parents=True, exist_ok=True)
    cache_key = _render_cache_key(pdf_path, page, dpi)
    prefix = SOURCE_RENDER_DIR / cache_key
    image_path = prefix.with_suffix(".png")
    if not image_path.is_file():
        pdftoppm = shutil.which("pdftoppm")
        if pdftoppm:
            command = [
                pdftoppm,
                "-f",
                str(page),
                "-l",
                str(page),
                "-singlefile",
                "-png",
                "-r",
                str(dpi),
                str(pdf_path),
                str(prefix),
            ]
            result = subprocess.run(
                command, capture_output=True, text=True, timeout=30, check=False
            )
            if result.returncode != 0 or not image_path.is_file():
                detail = (result.stderr or result.stdout or "Could not render PDF page.").strip()
                raise HTTPException(status_code=400, detail=detail)
        else:
            try:
                import fitz  # type: ignore[import-not-found]

                with fitz.open(str(pdf_path)) as document:
                    if page > document.page_count:
                        raise HTTPException(
                            status_code=400,
                            detail=f"PDF has {document.page_count} pages; page {page} is invalid.",
                        )
                    pdf_page = document.load_page(page - 1)
                    scale = dpi / 72.0
                    pixmap = pdf_page.get_pixmap(matrix=fitz.Matrix(scale, scale), alpha=False)
                    pixmap.save(str(image_path))
            except HTTPException:
                raise
            except Exception as exc:  # noqa: BLE001
                raise HTTPException(
                    status_code=500,
                    detail="Could not render PDF page: install pdftoppm or PyMuPDF.",
                ) from exc
    width, height = _png_size(image_path)
    return image_path, width, height


def _extract_page_words(pdf_path: Path, page_no: int) -> tuple[float, float, list[_BboxWord]]:
    try:
        return _extract_page_words_with_pymupdf(pdf_path, page_no)
    except Exception as exc:  # noqa: BLE001
        _logger.info("PyMuPDF bbox extraction failed for %s page %s: %s", pdf_path, page_no, exc)
    return _extract_page_words_with_pdftotext(pdf_path, page_no)


def _extract_page_words_with_pymupdf(
    pdf_path: Path, page_no: int
) -> tuple[float, float, list[_BboxWord]]:
    page = _safe_page_no(page_no)
    try:
        import fitz  # type: ignore[import-not-found]
    except Exception as exc:  # noqa: BLE001
        raise RuntimeError("PyMuPDF is not installed") from exc

    with fitz.open(str(pdf_path)) as document:
        if page > document.page_count:
            raise HTTPException(status_code=400, detail=f"PDF page out of range: {page}")
        pdf_page = document.load_page(page - 1)
        rect = pdf_page.rect
        words = [
            _BboxWord(
                text=str(item[4]).strip(),
                x_min=float(item[0]),
                y_min=float(item[1]),
                x_max=float(item[2]),
                y_max=float(item[3]),
            )
            for item in pdf_page.get_text("words", sort=True)
            if len(item) >= 5 and str(item[4]).strip()
        ]
    return float(rect.width), float(rect.height), words


def _extract_page_words_with_pdftotext(
    pdf_path: Path, page_no: int
) -> tuple[float, float, list[_BboxWord]]:
    page = _safe_page_no(page_no)
    command = [
        _require_tool("pdftotext"),
        "-f",
        str(page),
        "-l",
        str(page),
        "-bbox",
        str(pdf_path),
        "-",
    ]
    result = subprocess.run(command, capture_output=True, text=True, timeout=30, check=False)
    if result.returncode != 0:
        detail = (result.stderr or result.stdout or "Could not extract PDF page text.").strip()
        raise HTTPException(status_code=400, detail=detail)
    parser = _PdfBboxParser()
    parser.feed(result.stdout)
    return parser.page_width, parser.page_height, parser.words


def _normalize_token(value: str) -> str:
    return re.sub(r"[^a-z0-9\u4e00-\u9fff]+", "", unicodedata.normalize("NFKC", value).lower())


def _normalize_match_text(value: str) -> str:
    normalized = unicodedata.normalize("NFKC", value).lower()
    return re.sub(r"[^a-z0-9\u4e00-\u9fff%]+", "", normalized)


_TOKEN_RE = re.compile(r"[A-Za-z][A-Za-z0-9&./'-]*|\d+(?:\.\d+)?%?")
_CJK_RUN_RE = re.compile(r"[\u4e00-\u9fff]{2,}")
_SPEAKER_HEADER_RE = re.compile(r"^\s*发言人\s*(\d+)\s+\d{1,2}:\d{2}:\d{2}\s*$")
_STOP_TOKENS = {
    "and",
    "the",
    "for",
    "from",
    "with",
    "that",
    "this",
    "into",
    "about",
    "current",
    "core",
    "risk",
    "risks",
    "这个",
    "一个",
    "一些",
    "就是",
    "其实",
    "进行",
    "相关",
    "影响",
    "评估",
}
_QUERY_EXPANSIONS = {
    "汽车": "automotive vehicle vehicles sales revenue",
    "销售": "sales revenue",
    "收入": "revenue revenues sales",
    "能源": "energy generation storage",
    "服务": "services other",
    "多元": "diversify diversified energy services",
    "软件": "software",
    "人工智能": "artificial intelligence AI",
    "自动驾驶": "FSD Robotaxi autonomous driving",
    "关税": "tariff tariffs duties",
    "供应链": "supply chain suppliers",
    "成本": "cost costs structure",
    "贸易": "trade policy tariffs",
    "现金流": "cash flow liquidity",
    "资本开支": "capital expenditures capex",
}


def _query_tokens(quote: str | None) -> list[str]:
    if not quote:
        return []
    expanded = unicodedata.normalize("NFKC", quote)
    expanded = re.sub(r"https?://\S+", " ", expanded)
    expanded = re.sub(r"[`*_#>\[\]()]|（\s*[-–—]?\s*\d{1,4}\s*）", " ", expanded)
    expanded = re.sub(r"\bp\.\s*\d{1,4}\b|\bpara\.?\s*\d+\b", " ", expanded, flags=re.I)
    for needle, addition in _QUERY_EXPANSIONS.items():
        if needle in quote:
            expanded += f" {addition}"

    tokens: list[str] = []
    seen: set[str] = set()
    for run in _CJK_RUN_RE.findall(expanded):
        normalized_run = _normalize_token(run)
        if len(normalized_run) < 2:
            continue
        if 2 <= len(normalized_run) <= 10 and normalized_run not in seen:
            seen.add(normalized_run)
            tokens.append(normalized_run)
        for size in (3, 2):
            if len(normalized_run) < size:
                continue
            for index in range(0, len(normalized_run) - size + 1):
                token = normalized_run[index : index + size]
                if token in _STOP_TOKENS or token in seen:
                    continue
                seen.add(token)
                tokens.append(token)
                if len(tokens) >= 48:
                    break
            if len(tokens) >= 48:
                break
        if len(tokens) >= 48:
            break

    for raw in _TOKEN_RE.findall(expanded):
        token = _normalize_token(raw)
        if token.isdigit():
            continue
        if len(token) < 2 or token in _STOP_TOKENS or token in seen:
            continue
        seen.add(token)
        tokens.append(token)
        if len(tokens) >= 64:
            break
    return tokens


def _group_words_into_lines(words: list[_BboxWord]) -> list[_BboxLine]:
    sorted_words = sorted(words, key=lambda word: ((word.y_min + word.y_max) / 2, word.x_min))
    grouped: list[list[_BboxWord]] = []
    centers: list[float] = []
    for word in sorted_words:
        center = (word.y_min + word.y_max) / 2
        if grouped and abs(center - centers[-1]) <= 3.5:
            grouped[-1].append(word)
            centers[-1] = (centers[-1] * (len(grouped[-1]) - 1) + center) / len(grouped[-1])
        else:
            grouped.append([word])
            centers.append(center)

    lines: list[_BboxLine] = []
    for line_words in grouped:
        words_by_x = sorted(line_words, key=lambda word: word.x_min)
        lines.append(
            _BboxLine(
                text=" ".join(word.text for word in words_by_x),
                x_min=min(word.x_min for word in words_by_x),
                y_min=min(word.y_min for word in words_by_x),
                x_max=max(word.x_max for word in words_by_x),
                y_max=max(word.y_max for word in words_by_x),
            )
        )
    return lines


def _score_text(text: str, tokens: list[str]) -> float:
    normalized = _normalize_match_text(text)
    score = 0.0
    for token in tokens:
        if token and token in normalized:
            if re.search(r"[\u4e00-\u9fff]", token):
                score += max(2.0, len(token) * 1.25)
            elif token.isdigit():
                score += 0.25
            else:
                score += 2.0
    return score


def _is_speaker_header(text: str) -> bool:
    return bool(_SPEAKER_HEADER_RE.match(unicodedata.normalize("NFKC", text)))


def _speaker_id(text: str) -> str | None:
    match = _SPEAKER_HEADER_RE.match(unicodedata.normalize("NFKC", text))
    return match.group(1) if match else None


def _is_footer_line(text: str) -> bool:
    normalized = unicodedata.normalize("NFKC", text)
    return bool(re.search(r"知识星球|前沿信息收录|VX[:：]", normalized, flags=re.I))


def _trim_trailing_footer_lines(lines: list[_BboxLine], start: int, end: int) -> int:
    while end > start and _is_footer_line(lines[end - 1].text):
        end -= 1
    return end


def _speaker_blocks(lines: list[_BboxLine]) -> list[_LineBlock]:
    headers = [(index, _speaker_id(line.text)) for index, line in enumerate(lines)]
    headers = [(index, speaker) for index, speaker in headers if speaker is not None]
    blocks: list[_LineBlock] = []
    for offset, (header_index, speaker) in enumerate(headers):
        next_header = headers[offset + 1][0] if offset + 1 < len(headers) else len(lines)
        block_end = _trim_trailing_footer_lines(lines, header_index, next_header)
        if block_end > header_index + 1:
            blocks.append(_LineBlock(header_index, block_end, speaker))
    return blocks


def _has_question_cue(text: str) -> bool:
    normalized = unicodedata.normalize("NFKC", text)
    return bool(re.search(r"请教|问一下|想请您|能不能|问题", normalized))


def _expand_span_to_semantic_block(
    lines: list[_BboxLine],
    start: int,
    end: int,
) -> tuple[int, int]:
    speaker_headers = [index for index, line in enumerate(lines) if _is_speaker_header(line.text)]
    if not speaker_headers:
        return start, end

    expanded_start = start
    for header_index in reversed(speaker_headers):
        if header_index <= start:
            expanded_start = header_index
            break

    expanded_end = end
    last_line = max(start, end - 1)
    for header_index in speaker_headers:
        if header_index > last_line:
            expanded_end = header_index
            break
    else:
        expanded_end = end

    if expanded_end <= expanded_start:
        return start, end
    expanded_end = _trim_trailing_footer_lines(lines, expanded_start, expanded_end)

    blocks = _speaker_blocks(lines)
    current_block_index = next(
        (index for index, block in enumerate(blocks) if block.start <= expanded_start < block.end),
        None,
    )
    if current_block_index is None:
        return expanded_start, expanded_end

    current_block = blocks[current_block_index]
    current_text = " ".join(line.text for line in lines[current_block.start : current_block.end])
    next_block_index = current_block_index + 1
    if (
        _has_question_cue(current_text)
        and next_block_index < len(blocks)
        and blocks[next_block_index].speaker_id != current_block.speaker_id
    ):
        answer_speaker = blocks[next_block_index].speaker_id
        while (
            next_block_index < len(blocks)
            and blocks[next_block_index].speaker_id == answer_speaker
        ):
            expanded_end = blocks[next_block_index].end
            next_block_index += 1
    return expanded_start, expanded_end


def _best_highlight_rects(
    words: list[_BboxWord], quote: str | None
) -> list[tuple[float, float, float, float]]:
    tokens = _query_tokens(quote)
    if not tokens:
        return []
    lines = _group_words_into_lines(words)
    if not lines:
        return []

    best_score = 0.0
    best_density = 0.0
    best_span: tuple[int, int] | None = None
    max_window = min(8, len(lines))
    for start in range(len(lines)):
        for window_size in range(1, max_window + 1):
            end = start + window_size
            if end > len(lines):
                break
            window_text = " ".join(line.text for line in lines[start:end])
            score = _score_text(window_text, tokens)
            density = score / window_size if window_size else score
            if score > best_score or (score == best_score and density > best_density):
                best_score = score
                best_density = density
                best_span = (start, end)

    if best_span is None or best_score < 4.0:
        return []

    start, end = _expand_span_to_semantic_block(lines, *best_span)
    span_lines = lines[start:end]
    padding_x = 4.0
    padding_y = 2.0
    return [
        (
            max(0.0, min(line.x_min for line in span_lines) - padding_x),
            max(0.0, min(line.y_min for line in span_lines) - padding_y),
            max(line.x_max for line in span_lines) + padding_x,
            max(line.y_max for line in span_lines) + padding_y,
        )
    ]


def _rect_payload(
    rect: tuple[float, float, float, float],
    *,
    page_width: float,
    page_height: float,
    image_width: int,
    image_height: int,
) -> dict[str, float]:
    x_min, y_min, x_max, y_max = rect
    scale_x = image_width / page_width if page_width else SOURCE_RENDER_DPI / 72
    scale_y = image_height / page_height if page_height else SOURCE_RENDER_DPI / 72
    x = max(0.0, x_min * scale_x)
    y = max(0.0, y_min * scale_y)
    width = max(1.0, (x_max - x_min) * scale_x)
    height = max(1.0, (y_max - y_min) * scale_y)
    return {
        "x": x,
        "y": y,
        "width": width,
        "height": height,
        "x_pct": x / image_width * 100 if image_width else 0.0,
        "y_pct": y / image_height * 100 if image_height else 0.0,
        "width_pct": width / image_width * 100 if image_width else 0.0,
        "height_pct": height / image_height * 100 if image_height else 0.0,
    }


class _PrivateFundPdfWorkspace:
    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._llm_client, self._llm_summary = _load_chat_client()
        self.demo = PdfResearchDemo(llm_client=self._llm_client)
        self.document = None
        self.company_name = "阳光电源"
        self.ticker = "300274"
        self.memo_pdfs: dict[str, Path] = {}

    def status(self) -> dict[str, Any]:
        with self._lock:
            return {
                "status": "ready" if self.document else "empty",
                "company_name": self.company_name,
                "ticker": self.ticker,
                "active_document": _jsonable(self.document) if self.document else None,
                "evidence_count": len(self.demo.store.evidence),
                "citation_count": len(self.demo.store.citations),
                "memo_pdf_count": len(self.memo_pdfs),
                "llm": self._llm_summary,
                "default_pdf_path": None
                if current_tenant() is not None
                else str(DEFAULT_PDF_PATH),
            }

    def register_pdf(self, request: RegisterPdfRequest) -> dict[str, Any]:
        pdf_path = Path(request.pdf_path).expanduser().resolve()
        tenant = current_tenant()
        if tenant is not None and not pdf_path.is_relative_to(tenant.dataset_root):
            raise HTTPException(status_code=404, detail="PDF not found.")
        if not pdf_path.is_file():
            raise HTTPException(status_code=404, detail=f"PDF not found: {pdf_path}")
        if pdf_path.suffix.lower() != ".pdf":
            raise HTTPException(status_code=400, detail="The selected file must be a PDF.")

        company_name = (request.company_name or "阳光电源").strip() or "阳光电源"
        ticker = (request.ticker or "300274").strip() or "300274"

        with self._lock:
            self.demo = PdfResearchDemo(llm_client=self._llm_client)
            try:
                self.document = self.demo.ingest_pdf(pdf_path, None)
            except Exception as exc:  # noqa: BLE001
                raise HTTPException(status_code=400, detail=str(exc)) from exc
            self.company_name = company_name
            self.ticker = ticker
            self.memo_pdfs = {}
            return self.status()

    def ask(self, request: AskPdfRequest) -> dict[str, Any]:
        question = request.question.strip()
        if not question:
            raise HTTPException(status_code=400, detail="Question is required.")
        if self.document is None:
            raise HTTPException(status_code=409, detail="Register a PDF before asking questions.")

        top_k = max(1, min(int(request.top_k or 3), 10))
        with self._lock:
            result = self.demo.answer_question(question, top_k=top_k)
            return {
                "question": result.question,
                "answer": result.answer,
                "needs_review": result.needs_review,
                "llm_used": result.llm_used,
                "llm_error": result.llm_error,
                "citation_gate": result.citation_gate,
                "citations": _jsonable(result.citations),
                "traces": _trace_payload(self.demo, result.citations),
            }

    def trace(self, citation_id: str) -> dict[str, Any]:
        with self._lock:
            trace = self.demo.trace_citation(citation_id)
        if not trace:
            raise HTTPException(status_code=404, detail="Citation not found.")
        return _jsonable(trace)

    def generate_memo(self, request: MemoRequest | None = None) -> dict[str, Any]:
        if self.document is None:
            raise HTTPException(status_code=409, detail="Register a PDF before generating a memo.")

        company_name = (
            request.company_name if request and request.company_name else self.company_name
        ).strip()
        ticker = (request.ticker if request and request.ticker else self.ticker).strip()
        if not company_name or not ticker:
            raise HTTPException(status_code=400, detail="Company name and ticker are required.")

        with self._lock:
            memo = self.demo.generate_memo(company_name, ticker)
            pdf_path = render_memo_pdf(memo)
            self.memo_pdfs[memo.memo_id] = pdf_path
            return self._memo_payload(memo, pdf_path)

    def memo_pdf_path(self, memo_id: str) -> Path:
        with self._lock:
            pdf_path = self.memo_pdfs.get(memo_id)
        if pdf_path is None or not pdf_path.is_file():
            raise HTTPException(status_code=404, detail="Memo PDF not found.")
        return pdf_path

    def source_pdf_path(
        self,
        pdf_path: str | None = None,
        *,
        pdf_name: str | None = None,
        evidence_id: str | None = None,
        dataset_id: str | None = None,
        page_no: int | None = None,
        quote: str | None = None,
    ) -> Path:
        if pdf_path:
            resolved = Path(pdf_path).expanduser().resolve()
            tenant = current_tenant()
            if tenant is not None and not resolved.is_relative_to(tenant.dataset_root):
                raise HTTPException(status_code=404, detail="PDF not found.")
        elif evidence_id:
            resolved = _dataset_pdf_path_by_evidence_id(evidence_id, dataset_id=dataset_id)
            if resolved is None:
                raise HTTPException(
                    status_code=404, detail=f"PDF source not found for evidence: {evidence_id}"
                )
        elif pdf_name:
            resolved = _dataset_pdf_path_by_name(pdf_name, dataset_id=dataset_id)
            if resolved is None:
                raise HTTPException(
                    status_code=404, detail=f"PDF not found in dataset: {pdf_name}"
                )
        else:
            with self._lock:
                registered_pdf = (
                    Path(self.document.file_path).expanduser().resolve() if self.document else None
                )
            resolved = None
            if page_no:
                resolved = _dataset_pdf_path_by_page_quote(
                    page_no, quote=quote, dataset_id=dataset_id
                )
            if resolved is None:
                resolved = registered_pdf
            if resolved is None:
                raise HTTPException(
                    status_code=404,
                    detail="PDF source not found. Provide pdf_name or use an active private-fund dataset.",
                )
        if not resolved.is_file():
            raise HTTPException(status_code=404, detail=f"PDF not found: {resolved}")
        if resolved.suffix.lower() != ".pdf":
            raise HTTPException(status_code=400, detail="The selected file must be a PDF.")
        return resolved

    def _memo_payload(self, memo: MemoDraft, pdf_path: Path) -> dict[str, Any]:
        return {
            "memo_id": memo.memo_id,
            "title": memo.title,
            "markdown": memo.to_markdown(),
            "sections": _jsonable(memo.sections),
            "llm_used": memo.llm_used,
            "llm_error": memo.llm_error,
            "citation_gates": [section.citation_gate for section in memo.sections],
            "citations": _jsonable(memo.citations),
            "traces": _trace_payload(self.demo, memo.citations),
            "pdf_path": str(pdf_path),
            "pdf_url": f"/v1/private-fund/memo/{memo.memo_id}/pdf",
        }


def create_private_fund_pdf_router(
    workspace: _PrivateFundPdfWorkspace | None = None,
    *,
    conversation_store: ConversationStore | None = None,
    auth_provider: AuthProvider | None = None,
    account_store: Any | None = None,
) -> APIRouter:
    """Create local private-fund PDF endpoints mounted under ``/v1``."""
    router = APIRouter(
        dependencies=[Depends(tenant_scope_dependency(auth_provider, account_store))]
    )
    workspaces: dict[str, _PrivateFundPdfWorkspace] = {}

    def active_workspace() -> _PrivateFundPdfWorkspace:
        tenant = current_tenant()
        key = tenant.data_namespace if tenant is not None else "__legacy__"
        if workspace is not None:
            return workspace
        if key not in workspaces:
            workspaces[key] = _PrivateFundPdfWorkspace()
        return workspaces[key]

    @router.post("/private-fund/uploads", status_code=202)
    def upload_private_fund_files_globally(
        background_tasks: BackgroundTasks,
        files: Annotated[list[UploadFile], FastApiFile(...)],
    ) -> dict[str, Any]:
        batch = _create_global_upload_batch(files)
        job_tenant = tenant_job_payload()
        if job_tenant is None:
            background_tasks.add_task(
                _process_global_upload_batch,
                str(batch["batch_id"]),
            )
        else:
            background_tasks.add_task(
                _process_global_upload_batch,
                str(batch["batch_id"]),
                job_tenant,
            )
        return {"batch": batch}

    @router.get("/private-fund/upload-batches/{batch_id}")
    def get_private_fund_upload_batch(batch_id: str) -> dict[str, Any]:
        batch = _global_upload_batch_payload(batch_id)
        if batch is None:
            raise HTTPException(status_code=404, detail="Global upload batch not found.")
        return {"batch": batch}

    @router.get("/private-fund/upload-batches")
    def list_private_fund_upload_batches(
        limit: int = Query(default=20, ge=1, le=100),
    ) -> dict[str, Any]:
        return {"batches": _list_global_upload_batches_payload(limit)}

    @router.get("/private-fund/upload-items")
    def list_private_fund_upload_items(
        status: str = Query(default="needs_review", min_length=1, max_length=40),
    ) -> dict[str, Any]:
        return {"items": _list_global_upload_items_payload(status)}

    @router.post("/private-fund/upload-items/{item_id}/route", status_code=202)
    def route_private_fund_upload_item(
        item_id: str,
        request: RouteGlobalUploadRequest,
        background_tasks: BackgroundTasks,
    ) -> dict[str, Any]:
        item = _global_upload_item_row(item_id)
        if item is None:
            raise HTTPException(status_code=404, detail="Global upload item not found.")
        _require_project_row(request.dataset_id)
        if str(item["status"]) not in {"needs_review", "failed"}:
            raise HTTPException(
                status_code=409,
                detail="Only uploads that need review or failed may be routed manually.",
            )
        _update_global_upload_item(item_id, status="routing", error_message=None)
        _set_global_upload_batch_status(
            str(item["batch_id"]), "indexing", message="Manual project routing is queued."
        )
        job_tenant = tenant_job_payload()
        if job_tenant is None:
            background_tasks.add_task(
                _process_manually_routed_global_upload,
                item_id,
                request.dataset_id,
            )
        else:
            background_tasks.add_task(
                _process_manually_routed_global_upload,
                item_id,
                request.dataset_id,
                job_tenant,
            )
        batch = _global_upload_batch_payload(str(item["batch_id"]))
        return {"batch": batch}

    @router.get("/private-fund/projects")
    def list_projects(request: Request) -> dict[str, Any]:
        usage_by_dataset = (
            _project_token_usage_by_dataset(
                conversation_store,
                accessible_by=require_user(request, auth_provider),
            )
            if conversation_store is not None
            else None
        )
        return {
            "projects": _attach_project_token_usage(
                _list_projects_payload(),
                usage_by_dataset,
            ),
            "labels": {
                "dataset_id": PRIVATE_FUND_PROJECT_LABEL_ID,
                "dataset_name": PRIVATE_FUND_PROJECT_LABEL_NAME,
            },
        }

    @router.post("/private-fund/projects")
    def create_project(request: CreateProjectRequest) -> dict[str, Any]:
        project = _create_project_row(request)
        return {"project": project}

    @router.get("/private-fund/projects/{dataset_id}")
    def get_project(dataset_id: str, request: Request) -> dict[str, Any]:
        row = _require_project_row(dataset_id)
        usage_by_dataset = (
            _project_token_usage_by_dataset(
                conversation_store,
                accessible_by=require_user(request, auth_provider),
                target_dataset_id=dataset_id,
            )
            if conversation_store is not None
            else None
        )
        project = _attach_project_token_usage([_project_payload(row)], usage_by_dataset)[0]
        return {"project": project, "files": _project_files_payload(dataset_id)}

    @router.patch("/private-fund/projects/{dataset_id}")
    def update_project(dataset_id: str, request: UpdateProjectRequest) -> dict[str, Any]:
        payload = _update_project(dataset_id, request)
        project = payload["project"]
        ticker_changed = str(payload.get("previous_company_ticker") or "") != str(
            project.get("company_ticker") or ""
        )
        if ticker_changed and project.get("company_ticker"):
            payload["valuation_refresh_job"] = (
                private_fund_valuation_tracking.enqueue_context_refresh(
                    _collection_db_path(dataset_id),
                    dataset_id,
                    source_id=f"project-identity-{_now_iso()}",
                    requeue_failed=True,
                )
            )
        return payload

    @router.delete("/private-fund/projects/{dataset_id}")
    def delete_project(dataset_id: str) -> dict[str, Any]:
        return _delete_project(dataset_id)

    @router.post("/private-fund/projects/{dataset_id}/activate")
    def activate_project(dataset_id: str) -> dict[str, Any]:
        return _set_active_dataset(dataset_id)

    @router.post("/private-fund/projects/{dataset_id}/files")
    def upload_project_files(
        dataset_id: str,
        background_tasks: BackgroundTasks,
        files: Annotated[list[UploadFile], FastApiFile(...)],
    ) -> dict[str, Any]:
        if not files:
            raise HTTPException(status_code=400, detail="At least one file is required.")
        payload = _save_uploaded_project_files(dataset_id, files)
        # Upload is the durable user event: indexing and valuation analysis are
        # queued here so callers cannot accidentally save a file without
        # starting the pipeline.
        payload["job"] = _queue_project_pipeline_job(dataset_id, background_tasks)
        return payload

    @router.delete("/private-fund/projects/{dataset_id}/files/{file_name}")
    def delete_project_file(dataset_id: str, file_name: str) -> dict[str, Any]:
        # Raw files are immutable version evidence. Deleting a project source
        # only removes the current authoritative upload copy.
        return _delete_project_files(dataset_id, [file_name])

    @router.post("/private-fund/projects/{dataset_id}/files/delete")
    def delete_project_files(
        dataset_id: str, request: DeleteProjectFilesRequest
    ) -> dict[str, Any]:
        return _delete_project_files(dataset_id, request.file_names)

    def source_folder_files(dataset_id: str) -> list[dict[str, Any]]:
        _require_project_row(dataset_id)
        return _project_files_payload(dataset_id)

    def source_folder_error(exc: ValueError) -> HTTPException:
        status_code = (
            409
            if isinstance(
                exc,
                (
                    private_fund_source_folders.SourceFolderConflictError,
                    private_fund_source_folders.SourceFolderNotEmptyError,
                ),
            )
            else 400
        )
        return HTTPException(status_code=status_code, detail=str(exc))

    @router.get("/private-fund/projects/{dataset_id}/source-folders")
    def get_project_source_folders(dataset_id: str) -> dict[str, Any]:
        files = source_folder_files(dataset_id)
        return private_fund_source_folders.get_folder_tree(
            _collection_db_path(dataset_id), dataset_id, files
        )

    @router.post("/private-fund/projects/{dataset_id}/source-folders")
    def create_project_source_folder(
        dataset_id: str, request: CreateSourceFolderRequest
    ) -> dict[str, Any]:
        files = source_folder_files(dataset_id)
        try:
            return private_fund_source_folders.create_folder(
                _collection_db_path(dataset_id), dataset_id, request.name, files
            )
        except ValueError as exc:
            raise source_folder_error(exc) from exc

    @router.patch("/private-fund/projects/{dataset_id}/source-folders/{folder_id}")
    def rename_project_source_folder(
        dataset_id: str, folder_id: str, request: RenameSourceFolderRequest
    ) -> dict[str, Any]:
        files = source_folder_files(dataset_id)
        try:
            return private_fund_source_folders.rename_folder(
                _collection_db_path(dataset_id), dataset_id, folder_id, request.name, files
            )
        except KeyError as exc:
            raise HTTPException(status_code=404, detail="Source folder not found.") from exc
        except ValueError as exc:
            raise source_folder_error(exc) from exc

    @router.delete("/private-fund/projects/{dataset_id}/source-folders/{folder_id}")
    def delete_project_source_folder(dataset_id: str, folder_id: str) -> dict[str, Any]:
        files = source_folder_files(dataset_id)
        try:
            tree = private_fund_source_folders.get_folder_tree(
                _collection_db_path(dataset_id), dataset_id, files
            )
            folder = next(
                (item for item in tree["folders"] if str(item.get("folder_id")) == folder_id),
                None,
            )
            if folder is None:
                raise KeyError(folder_id)
            file_names = [
                str(item.get("file_name") or "")
                for item in folder.get("files", [])
                if str(item.get("file_name") or "")
            ]
            if file_names:
                _delete_project_files(dataset_id, file_names)
                files = source_folder_files(dataset_id)
            return private_fund_source_folders.delete_folder(
                _collection_db_path(dataset_id), dataset_id, folder_id, files
            )
        except KeyError as exc:
            raise HTTPException(status_code=404, detail="Source folder not found.") from exc
        except ValueError as exc:
            raise source_folder_error(exc) from exc

    @router.post("/private-fund/projects/{dataset_id}/source-folders/move-file")
    def move_project_source_file(
        dataset_id: str, request: MoveSourceFolderFileRequest
    ) -> dict[str, Any]:
        files = source_folder_files(dataset_id)
        try:
            return private_fund_source_folders.move_file(
                _collection_db_path(dataset_id),
                dataset_id,
                request.file_name,
                request.folder_id,
                files,
            )
        except KeyError as exc:
            raise HTTPException(
                status_code=404, detail="Source file or folder not found."
            ) from exc

    @router.post("/private-fund/projects/{dataset_id}/pipeline")
    def run_project_pipeline(
        dataset_id: str,
        background_tasks: BackgroundTasks,
        request: RunProjectPipelineRequest | None = None,
    ) -> dict[str, Any]:
        return {"job": _queue_project_pipeline_job(dataset_id, background_tasks, request)}

    @router.get("/private-fund/pipeline-jobs/{job_id}")
    def get_project_pipeline_job(job_id: str) -> dict[str, Any]:
        job = _get_project_pipeline_job_payload(job_id)
        if not job:
            raise HTTPException(status_code=404, detail="Unknown private-fund pipeline job.")
        return {"job": dict(job)}

    @router.get("/private-fund/projects/{dataset_id}/workflow")
    def get_project_workflow(dataset_id: str) -> dict[str, Any]:
        _require_project_row(dataset_id)
        return private_fund_workflow.get_or_create_workflow(
            _collection_db_path(dataset_id), dataset_id
        )

    @router.get("/private-fund/projects/{dataset_id}/assets")
    def get_project_assets(dataset_id: str) -> dict[str, Any]:
        _require_project_row(dataset_id)
        return _project_assets_payload(dataset_id)

    @router.post("/private-fund/projects/{dataset_id}/assets")
    def save_project_asset(dataset_id: str, request: SaveResearchAssetRequest) -> dict[str, Any]:
        _require_project_row(dataset_id)
        try:
            private_fund_workflow.save_asset(
                _collection_db_path(dataset_id),
                dataset_id,
                asset_type=request.asset_type,
                title=request.title,
                summary=request.summary,
                content_markdown=request.content_markdown,
                source_response_id=request.source_response_id,
                metadata=request.metadata,
                tags=request.tags,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return _project_assets_payload(dataset_id)

    @router.post("/private-fund/projects/{dataset_id}/assets/context")
    def set_project_asset_context(
        dataset_id: str, request: SetResearchAssetContextRequest
    ) -> dict[str, Any]:
        _require_project_row(dataset_id)
        private_fund_workflow.set_asset_context(
            _collection_db_path(dataset_id),
            dataset_id,
            _normalize_context_asset_ids(list(request.asset_ids or [])),
        )
        return _project_assets_payload(dataset_id)

    @router.post("/private-fund/projects/{dataset_id}/assets/delete")
    def delete_project_assets(
        dataset_id: str, request: DeleteResearchAssetsRequest
    ) -> dict[str, Any]:
        _require_project_row(dataset_id)
        requested = [
            str(asset_id).strip()
            for asset_id in dict.fromkeys(request.asset_ids)
            if str(asset_id).strip()
        ]
        if not requested:
            raise HTTPException(status_code=400, detail="Select at least one asset.")
        catalog = _project_assets_payload(dataset_id, include_blocks=True)
        by_id = {str(asset["asset_id"]): asset for asset in catalog["assets"]}
        unknown = [asset_id for asset_id in requested if asset_id not in by_id]
        if unknown:
            raise HTTPException(status_code=404, detail=f"Asset not found: {unknown[0]}")

        document_names = [
            str(by_id[asset_id]["title"])
            for asset_id in requested
            if by_id[asset_id].get("source_kind") == "document"
        ]
        if document_names:
            _delete_project_files(dataset_id, document_names)

        private_fund_workflow.delete_assets(_collection_db_path(dataset_id), dataset_id, requested)

        for asset_id in requested:
            asset = by_id[asset_id]
            if asset.get("source_kind") not in {"memo", "equity_report"}:
                continue
            metadata = asset.get("metadata") if isinstance(asset.get("metadata"), dict) else {}
            artifact_paths = metadata.get("artifact_paths") if isinstance(metadata, dict) else None
            raw_paths = (
                artifact_paths if isinstance(artifact_paths, list) else [asset.get("stored_path")]
            )
            for raw_path in raw_paths:
                if not raw_path:
                    continue
                try:
                    path = _dataset_memo_artifact_path(str(raw_path), dataset_id)
                except HTTPException as exc:
                    if exc.status_code == 404:
                        continue
                    raise
                if path.is_file():
                    path.unlink()
            if asset.get("source_kind") == "memo" and asset.get("source_id"):
                private_fund_tracking.delete_memo_version(
                    _collection_db_path(dataset_id),
                    dataset_id,
                    str(asset["source_id"]),
                )

        return {
            **_project_assets_payload(dataset_id),
            "deleted_asset_ids": requested,
        }

    @router.get("/private-fund/projects/{dataset_id}/tracking")
    def get_project_tracking_overview(dataset_id: str) -> dict[str, Any]:
        _require_project_row(dataset_id)
        private_fund_tracking.backfill_memo_artifacts(
            _collection_db_path(dataset_id),
            dataset_id,
            _project_dataset_root(dataset_id) / "memos",
        )
        return private_fund_tracking.tracking_overview(_collection_db_path(dataset_id), dataset_id)

    @router.get("/private-fund/projects/{dataset_id}/valuation-tracking")
    def get_project_valuation_tracking_overview(dataset_id: str) -> dict[str, Any]:
        _require_project_row(dataset_id)
        return private_fund_valuation_tracking.tracking_overview(
            _collection_db_path(dataset_id), dataset_id
        )

    @router.post(
        "/private-fund/projects/{dataset_id}/valuation-tracking/run",
        status_code=202,
    )
    def run_project_valuation_tracking(
        dataset_id: str,
        series_id: str = Query("", max_length=128),
        model_version_id: str = Query("", max_length=128),
        document_ids: list[str] = Query(default_factory=list),
    ) -> dict[str, Any]:
        _require_project_row(dataset_id)
        collection_db = _collection_db_path(dataset_id)
        manual_source_id = f"manual-{_now_iso()}"
        jobs: list[dict[str, Any]] = []
        if series_id and model_version_id:
            version = private_fund_valuation_tracking.get_model_version(
                collection_db, dataset_id, model_version_id
            )
            if str(version.get("series_id") or "") != series_id:
                raise HTTPException(
                    status_code=400, detail="model version does not belong to series"
                )
            jobs.append(
                private_fund_valuation_tracking.enqueue_model_metric_refresh(
                    collection_db,
                    dataset_id,
                    refresh_bucket=manual_source_id,
                    trigger="manual_refresh",
                    series_id=series_id,
                    model_version_id=model_version_id,
                    requeue_failed=True,
                    replace_pending=True,
                )
            )
            jobs.append(
                private_fund_valuation_tracking.enqueue_market_data_refresh(
                    collection_db,
                    dataset_id,
                    refresh_bucket=manual_source_id,
                    trigger="manual_refresh",
                    series_id=series_id,
                    model_version_id=model_version_id,
                    requeue_failed=True,
                    replace_pending=True,
                )
            )
            jobs.append(
                private_fund_valuation_tracking.enqueue_context_refresh(
                    collection_db,
                    dataset_id,
                    source_id=manual_source_id,
                    series_id=series_id,
                    model_version_id=model_version_id,
                    requeue_failed=True,
                    replace_pending=True,
                    document_ids=document_ids or None,
                )
            )
        else:
            jobs = private_fund_valuation_tracking.enqueue_model_documents(
                collection_db,
                dataset_id,
                include_history=True,
                requeue_failed=True,
            )
        return {"jobs": jobs}

    @router.get("/private-fund/projects/{dataset_id}/valuation-securities")
    def search_project_valuation_securities(
        dataset_id: str,
        query: str = Query(..., min_length=1, max_length=120),
        limit: int = Query(default=10, ge=1, le=20),
    ) -> dict[str, Any]:
        _require_project_row(dataset_id)
        return {
            "candidates": private_fund_valuation_tracking.search_security_directory(
                _collection_db_path(dataset_id),
                dataset_id,
                query=query,
                limit=limit,
            )
        }

    @router.patch("/private-fund/projects/{dataset_id}/valuation-models/{series_id}/identity")
    def update_project_valuation_model_identity(
        dataset_id: str,
        series_id: str,
        request: UpdateValuationModelIdentityRequest,
    ) -> dict[str, Any]:
        _require_project_row(dataset_id)
        try:
            return private_fund_valuation_tracking.update_model_series_identity(
                _collection_db_path(dataset_id),
                dataset_id,
                series_id,
                company_name=request.company_name,
                company_ticker=request.company_ticker,
                actor="user",
                change_source=request.change_source or "manual_entry",
            )
        except KeyError as exc:
            raise HTTPException(
                status_code=404, detail="Valuation model series was not found."
            ) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @router.get("/private-fund/projects/{dataset_id}/valuation-models/{series_id}/compare")
    def compare_project_valuation_model_versions(
        dataset_id: str,
        series_id: str,
        from_version: str = Query(..., min_length=1),
        to_version: str = Query(..., min_length=1),
    ) -> dict[str, Any]:
        _require_project_row(dataset_id)
        try:
            return private_fund_valuation_tracking.compare_versions(
                _collection_db_path(dataset_id),
                dataset_id,
                series_id,
                from_version,
                to_version,
            )
        except KeyError as exc:
            raise HTTPException(
                status_code=404, detail="Valuation model series or version not found."
            ) from exc

    @router.get(
        "/private-fund/projects/{dataset_id}/valuation-models/{series_id}/"
        "versions/{model_version_id}/overview"
    )
    def get_project_valuation_model_overview(
        dataset_id: str,
        series_id: str,
        model_version_id: str,
    ) -> dict[str, Any]:
        _require_project_row(dataset_id)
        try:
            return private_fund_valuation_tracking.get_model_overview(
                _collection_db_path(dataset_id),
                dataset_id,
                series_id,
                model_version_id,
            )
        except KeyError as exc:
            raise HTTPException(
                status_code=404, detail="Valuation model overview was not found."
            ) from exc

    @router.post(
        "/private-fund/projects/{dataset_id}/valuation-models/{series_id}/agent-analysis",
        status_code=202,
    )
    def run_project_valuation_agent_analysis(
        dataset_id: str,
        series_id: str,
        request: RunValuationAgentAnalysisRequest,
    ) -> dict[str, Any]:
        _require_project_row(dataset_id)
        try:
            return private_fund_valuation_agent.enqueue_analysis(
                _collection_db_path(dataset_id),
                dataset_id,
                series_id,
                base_model_version_id=request.base_model_version_id,
                comparison_model_version_id=request.comparison_model_version_id,
                focus=request.focus,
            )
        except KeyError as exc:
            raise HTTPException(
                status_code=404, detail="Valuation model series or version not found."
            ) from exc

    @router.get("/private-fund/projects/{dataset_id}/valuation-agent-analyses/{analysis_id}")
    def get_project_valuation_agent_analysis(dataset_id: str, analysis_id: str) -> dict[str, Any]:
        _require_project_row(dataset_id)
        try:
            return {
                "analysis": private_fund_valuation_agent.get_analysis(
                    _collection_db_path(dataset_id), dataset_id, analysis_id
                )
            }
        except KeyError as exc:
            raise HTTPException(
                status_code=404, detail="Valuation Agent analysis not found."
            ) from exc

    @router.post(
        "/private-fund/projects/{dataset_id}/valuation-agent-analyses/{analysis_id}/derive-model",
        status_code=201,
    )
    def derive_project_valuation_model(dataset_id: str, analysis_id: str) -> dict[str, Any]:
        _require_project_row(dataset_id)
        try:
            return {
                "derived_model": private_fund_valuation_agent.derive_model_version(
                    _collection_db_path(dataset_id),
                    dataset_id,
                    analysis_id,
                    _project_dataset_root(dataset_id),
                )
            }
        except KeyError as exc:
            raise HTTPException(
                status_code=404, detail="Valuation Agent analysis not found."
            ) from exc
        except (FileNotFoundError, ValueError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @router.get(
        "/private-fund/projects/{dataset_id}/valuation-derived-models/{derived_model_id}/file"
    )
    def get_project_valuation_derived_model_file(
        dataset_id: str, derived_model_id: str
    ) -> FileResponse:
        _require_project_row(dataset_id)
        try:
            derived = private_fund_valuation_agent.get_derived_model(
                _collection_db_path(dataset_id), dataset_id, derived_model_id
            )
        except KeyError as exc:
            raise HTTPException(
                status_code=404, detail="Derived valuation model not found."
            ) from exc
        path = Path(str(derived["output_path"] or "")).expanduser().resolve()
        allowed_root = (_project_dataset_root(dataset_id) / "derived_models").resolve()
        if not path.is_relative_to(allowed_root) or not path.is_file():
            raise HTTPException(status_code=404, detail="Derived valuation model file is missing.")
        return FileResponse(
            path,
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            filename=str(derived["output_filename"]),
        )

    @router.post(
        "/private-fund/projects/{dataset_id}/valuation-derived-models/"
        "{derived_model_id}/add-to-resources",
        status_code=202,
    )
    def add_project_valuation_derived_model_to_resources(
        dataset_id: str,
        derived_model_id: str,
        background_tasks: BackgroundTasks,
    ) -> dict[str, Any]:
        _require_project_row(dataset_id)
        collection_db = _collection_db_path(dataset_id)
        try:
            derived = private_fund_valuation_agent.get_derived_model(
                collection_db, dataset_id, derived_model_id
            )
            base_version = private_fund_valuation_tracking.get_model_version(
                collection_db,
                dataset_id,
                str(derived["base_model_version_id"]),
            )
        except KeyError as exc:
            raise HTTPException(
                status_code=404,
                detail="Derived valuation model or its base version was not found.",
            ) from exc

        output_path = Path(str(derived["output_path"] or "")).expanduser().resolve()
        allowed_root = (_project_dataset_root(dataset_id) / "derived_models").resolve()
        if not output_path.is_relative_to(allowed_root) or not output_path.is_file():
            raise HTTPException(status_code=404, detail="Derived valuation model file is missing.")
        actual_checksum = hashlib.sha256(output_path.read_bytes()).hexdigest()
        if actual_checksum != str(derived["checksum"]):
            raise HTTPException(
                status_code=409,
                detail="Derived valuation model checksum no longer matches its audit record.",
            )

        resource_file_name = _safe_upload_name(str(base_version["original_filename"] or ""))
        uploads_dir = _seed_uploads_from_raw(dataset_id)
        target = uploads_dir / resource_file_name
        existing_checksum = (
            hashlib.sha256(target.read_bytes()).hexdigest() if target.is_file() else ""
        )
        copied = existing_checksum != actual_checksum
        if copied:
            shutil.copy2(output_path, target)
        _mark_project_uploads_changed(dataset_id, uploads_dir)

        document = private_fund_valuation_agent.find_imported_document(
            collection_db,
            dataset_id,
            resource_file_name,
            actual_checksum,
        )
        if document is not None:
            completed = private_fund_valuation_agent.mark_resource_import_completed(
                collection_db,
                dataset_id,
                derived_model_id,
                file_name=resource_file_name,
                doc_id=str(document["doc_id"]),
            )
            return {
                "derived_model": completed,
                "job": None,
                "resource_import": {
                    "status": "completed",
                    "file_name": resource_file_name,
                    "already_added": True,
                    "copied": copied,
                },
            }

        existing_job_id = str(derived.get("resource_pipeline_job_id") or "")
        if existing_job_id and str(derived.get("resource_status") or "") in {
            "queued",
            "running",
        }:
            existing_job = _get_project_pipeline_job_payload(existing_job_id)
            if existing_job and str(existing_job.get("status") or "") in {
                "queued",
                "running",
            }:
                return {
                    "derived_model": derived,
                    "job": existing_job,
                    "resource_import": {
                        "status": str(existing_job["status"]),
                        "file_name": resource_file_name,
                        "already_added": False,
                        "copied": copied,
                    },
                }

        job = _queue_project_pipeline_job(
            dataset_id,
            background_tasks,
            RunProjectPipelineRequest(reset=False, recursive=True),
        )
        queued = private_fund_valuation_agent.mark_resource_import_requested(
            collection_db,
            dataset_id,
            derived_model_id,
            file_name=resource_file_name,
            pipeline_job_id=str(job["job_id"]),
        )
        return {
            "derived_model": queued,
            "job": job,
            "resource_import": {
                "status": "queued",
                "file_name": resource_file_name,
                "already_added": False,
                "copied": copied,
            },
        }

    @router.patch("/private-fund/projects/{dataset_id}/valuation-watch-rules/{rule_id}")
    def update_project_valuation_watch_rule(
        dataset_id: str,
        rule_id: str,
        request: UpdateValuationWatchRuleRequest,
    ) -> dict[str, Any]:
        _require_project_row(dataset_id)
        try:
            return {
                "watch_rule": private_fund_valuation_tracking.update_rule(
                    _collection_db_path(dataset_id),
                    dataset_id,
                    rule_id,
                    active=request.active,
                    min_materiality=request.min_materiality,
                )
            }
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except KeyError as exc:
            raise HTTPException(status_code=404, detail="Valuation watch rule not found.") from exc

    @router.patch("/private-fund/projects/{dataset_id}/valuation-alerts/{alert_id}")
    def update_project_valuation_alert(
        dataset_id: str,
        alert_id: str,
        request: UpdateValuationAlertRequest,
    ) -> dict[str, Any]:
        _require_project_row(dataset_id)
        try:
            return {
                "alert": private_fund_valuation_tracking.update_alert_status(
                    _collection_db_path(dataset_id),
                    dataset_id,
                    alert_id,
                    status=request.status,
                    snoozed_until=request.snoozed_until,
                )
            }
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except KeyError as exc:
            raise HTTPException(status_code=404, detail="Valuation alert not found.") from exc

    @router.post("/private-fund/projects/{dataset_id}/tracking/run", status_code=202)
    def run_project_tracking(dataset_id: str) -> dict[str, Any]:
        _require_project_row(dataset_id)
        return {
            "job": private_fund_tracking.enqueue_manual_scan(
                _collection_db_path(dataset_id), dataset_id
            )
        }

    @router.post("/private-fund/projects/{dataset_id}/tracking/rebuild", status_code=202)
    def rebuild_project_tracking(dataset_id: str) -> dict[str, Any]:
        _require_project_row(dataset_id)
        overview = private_fund_tracking.tracking_overview(
            _collection_db_path(dataset_id), dataset_id
        )
        if not overview.get("rebuild_required"):
            raise HTTPException(
                status_code=409, detail="No legacy tracking data requires rebuild."
            )
        return {
            "job": private_fund_tracking.enqueue_legacy_rebuild(
                _collection_db_path(dataset_id), dataset_id
            )
        }

    @router.get("/private-fund/projects/{dataset_id}/tracking/jobs/{job_id}")
    def get_project_tracking_job(dataset_id: str, job_id: str) -> dict[str, Any]:
        _require_project_row(dataset_id)
        try:
            return {
                "job": private_fund_tracking.get_job(
                    _collection_db_path(dataset_id), dataset_id, job_id
                )
            }
        except KeyError as exc:
            raise HTTPException(status_code=404, detail="Tracking job not found.") from exc

    @router.get("/private-fund/projects/{dataset_id}/research-items")
    def list_project_research_items(
        dataset_id: str,
        item_type: str | None = Query(default=None),
        status: str | None = Query(default=None),
    ) -> dict[str, Any]:
        _require_project_row(dataset_id)
        return {
            "items": private_fund_tracking.list_items(
                _collection_db_path(dataset_id),
                dataset_id,
                item_type=item_type,
                status=status,
            )
        }

    @router.get("/private-fund/projects/{dataset_id}/research-items-governance")
    def list_project_research_item_governance(
        dataset_id: str,
        archive_status: str = Query(default="active", pattern="^(active|archived)$"),
    ) -> dict[str, Any]:
        _require_project_row(dataset_id)
        return {
            "items": private_fund_tracking.list_low_quality_items(
                _collection_db_path(dataset_id),
                dataset_id,
                archive_status=archive_status,
            )
        }

    @router.post("/private-fund/projects/{dataset_id}/research-items-governance/archive")
    def archive_project_research_items(
        dataset_id: str, request: ResearchItemGovernanceRequest
    ) -> dict[str, Any]:
        _require_project_row(dataset_id)
        try:
            return private_fund_tracking.archive_low_quality_items(
                _collection_db_path(dataset_id), dataset_id, request.item_ids
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @router.post("/private-fund/projects/{dataset_id}/research-items-governance/restore")
    def restore_project_research_items(
        dataset_id: str, request: ResearchItemGovernanceRequest
    ) -> dict[str, Any]:
        _require_project_row(dataset_id)
        try:
            return private_fund_tracking.restore_archived_items(
                _collection_db_path(dataset_id), dataset_id, request.item_ids
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @router.post("/private-fund/projects/{dataset_id}/research-items-governance/purge")
    def purge_project_research_items(
        dataset_id: str, request: ResearchItemGovernanceRequest
    ) -> dict[str, Any]:
        _require_project_row(dataset_id)
        try:
            return private_fund_tracking.purge_archived_items(
                _collection_db_path(dataset_id), dataset_id, request.item_ids
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @router.get("/private-fund/projects/{dataset_id}/research-items/{item_id}/timeline")
    def get_project_research_item_timeline(dataset_id: str, item_id: str) -> dict[str, Any]:
        _require_project_row(dataset_id)
        try:
            return private_fund_tracking.get_item_timeline(
                _collection_db_path(dataset_id), dataset_id, item_id
            )
        except KeyError as exc:
            raise HTTPException(status_code=404, detail="Research item not found.") from exc

    @router.get("/private-fund/projects/{dataset_id}/memo-series")
    def list_project_memo_series(dataset_id: str) -> dict[str, Any]:
        _require_project_row(dataset_id)
        private_fund_tracking.backfill_memo_artifacts(
            _collection_db_path(dataset_id),
            dataset_id,
            _project_dataset_root(dataset_id) / "memos",
        )
        return {
            "series": private_fund_tracking.list_memo_series(
                _collection_db_path(dataset_id), dataset_id
            ),
            "versions": private_fund_tracking.list_memo_versions(
                _collection_db_path(dataset_id), dataset_id
            ),
        }

    @router.get("/private-fund/projects/{dataset_id}/memo-comparisons")
    def compare_project_memo_versions(
        dataset_id: str,
        from_version: str = Query(..., min_length=1),
        to_version: str = Query(..., min_length=1),
    ) -> dict[str, Any]:
        _require_project_row(dataset_id)
        try:
            return private_fund_tracking.compare_memo_versions(
                _collection_db_path(dataset_id),
                dataset_id,
                from_version,
                to_version,
            )
        except KeyError as exc:
            raise HTTPException(status_code=404, detail="Memo version not found.") from exc

    @router.get("/private-fund/projects/{dataset_id}/watch-rules")
    def list_project_watch_rules(dataset_id: str) -> dict[str, Any]:
        _require_project_row(dataset_id)
        return {
            "watch_rules": private_fund_tracking.list_watch_rules(
                _collection_db_path(dataset_id), dataset_id
            )
        }

    @router.post("/private-fund/projects/{dataset_id}/watch-rules")
    def create_project_watch_rule(
        dataset_id: str, request: CreateResearchWatchRuleRequest
    ) -> dict[str, Any]:
        _require_project_row(dataset_id)
        try:
            return {
                "watch_rule": private_fund_tracking.upsert_watch_rule(
                    _collection_db_path(dataset_id),
                    dataset_id,
                    name=request.name,
                    target_type=request.target_type,
                    target_item_id=request.target_item_id,
                    query=request.query,
                    min_priority=request.min_priority,
                    frequency=request.frequency,
                    active=request.active,
                )
            }
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @router.patch("/private-fund/projects/{dataset_id}/watch-rules/{rule_id}")
    def update_project_watch_rule(
        dataset_id: str,
        rule_id: str,
        request: UpdateResearchWatchRuleRequest,
    ) -> dict[str, Any]:
        _require_project_row(dataset_id)
        current = next(
            (
                rule
                for rule in private_fund_tracking.list_watch_rules(
                    _collection_db_path(dataset_id), dataset_id
                )
                if rule["rule_id"] == rule_id
            ),
            None,
        )
        if current is None:
            raise HTTPException(status_code=404, detail="Watch rule not found.")
        try:
            return {
                "watch_rule": private_fund_tracking.upsert_watch_rule(
                    _collection_db_path(dataset_id),
                    dataset_id,
                    rule_id=rule_id,
                    name=request.name if request.name is not None else current["name"],
                    target_type=(
                        request.target_type
                        if request.target_type is not None
                        else current["target_type"]
                    ),
                    target_item_id=(
                        request.target_item_id
                        if request.target_item_id is not None
                        else current.get("target_item_id") or ""
                    ),
                    query=request.query if request.query is not None else current["query"],
                    min_priority=(
                        request.min_priority
                        if request.min_priority is not None
                        else current["min_priority"]
                    ),
                    frequency=(
                        request.frequency
                        if request.frequency is not None
                        else current["frequency"]
                    ),
                    active=request.active
                    if request.active is not None
                    else bool(current["active"]),
                )
            }
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @router.get("/private-fund/projects/{dataset_id}/alerts")
    def list_project_alerts(
        dataset_id: str, status: str | None = Query(default=None)
    ) -> dict[str, Any]:
        _require_project_row(dataset_id)
        return {
            "alerts": private_fund_tracking.list_alerts(
                _collection_db_path(dataset_id), dataset_id, status=status
            )
        }

    @router.patch("/private-fund/projects/{dataset_id}/alerts/{alert_id}")
    def update_project_alert(
        dataset_id: str, alert_id: str, request: UpdateResearchAlertRequest
    ) -> dict[str, Any]:
        _require_project_row(dataset_id)
        try:
            return {
                "alert": private_fund_tracking.update_alert_status(
                    _collection_db_path(dataset_id),
                    dataset_id,
                    alert_id,
                    status=request.status,
                    snoozed_until=request.snoozed_until,
                )
            }
        except KeyError as exc:
            raise HTTPException(status_code=404, detail="Alert not found.") from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @router.post("/private-fund/projects/{dataset_id}/workflow/initialize")
    def initialize_project_workflow(dataset_id: str) -> dict[str, Any]:
        _require_project_row(dataset_id)
        return private_fund_workflow.get_or_create_workflow(
            _collection_db_path(dataset_id), dataset_id
        )

    @router.post("/private-fund/projects/{dataset_id}/workflow/current-node")
    def select_project_workflow_node(
        dataset_id: str, request: SelectResearchNodeRequest
    ) -> dict[str, Any]:
        _require_project_row(dataset_id)
        try:
            return private_fund_workflow.select_current_node(
                _collection_db_path(dataset_id), dataset_id, request.node_id
            )
        except KeyError as exc:
            raise HTTPException(
                status_code=404, detail=f"Unknown research node: {exc.args[0]}"
            ) from exc

    @router.post("/private-fund/projects/{dataset_id}/workflow/context")
    def set_project_workflow_context(
        dataset_id: str, request: SetResearchContextRequest
    ) -> dict[str, Any]:
        _require_project_row(dataset_id)
        try:
            return private_fund_workflow.set_context_nodes(
                _collection_db_path(dataset_id), dataset_id, request.node_ids
            )
        except KeyError as exc:
            raise HTTPException(
                status_code=404, detail=f"Unknown research node: {exc.args[0]}"
            ) from exc

    @router.post("/private-fund/projects/{dataset_id}/workflow/nodes/{node_id}/start")
    def start_project_workflow_node(
        dataset_id: str,
        node_id: str,
        request: StartResearchNodeRequest | None = None,
    ) -> dict[str, Any]:
        _require_project_row(dataset_id)
        payload = request or StartResearchNodeRequest()
        try:
            return private_fund_workflow.start_node(
                _collection_db_path(dataset_id),
                dataset_id,
                node_id,
                prompt_snapshot=payload.prompt_snapshot,
                model_name=payload.model_name,
            )
        except KeyError as exc:
            raise HTTPException(
                status_code=404, detail=f"Unknown research node: {exc.args[0]}"
            ) from exc
        except ValueError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc

    @router.post("/private-fund/projects/{dataset_id}/workflow/nodes/{node_id}/complete")
    def complete_project_workflow_node(
        dataset_id: str,
        node_id: str,
        request: CompleteResearchNodeRequest,
    ) -> dict[str, Any]:
        _require_project_row(dataset_id)
        try:
            return private_fund_workflow.complete_node(
                _collection_db_path(dataset_id),
                dataset_id,
                node_id,
                output_markdown=request.output_markdown,
                structured_output=request.structured_output,
                evidence_ids=request.evidence_ids,
                source_response_id=request.source_response_id,
                model_name=request.model_name,
            )
        except KeyError as exc:
            raise HTTPException(
                status_code=404, detail=f"Unknown research node: {exc.args[0]}"
            ) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @router.post("/private-fund/projects/{dataset_id}/workflow/nodes/{node_id}/assumptions")
    def add_project_workflow_assumption(
        dataset_id: str,
        node_id: str,
        request: AddResearchAssumptionRequest,
    ) -> dict[str, Any]:
        _require_project_row(dataset_id)
        try:
            return private_fund_workflow.add_assumption(
                _collection_db_path(dataset_id),
                dataset_id,
                node_id,
                content=request.content,
                source_response_id=request.source_response_id,
            )
        except KeyError as exc:
            raise HTTPException(
                status_code=404, detail=f"Unknown research node: {exc.args[0]}"
            ) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @router.get("/private-fund/projects/{dataset_id}/workflow/nodes/{node_id}/versions")
    def list_project_workflow_node_versions(dataset_id: str, node_id: str) -> dict[str, Any]:
        _require_project_row(dataset_id)
        return {
            "versions": private_fund_workflow.list_node_versions(
                _collection_db_path(dataset_id), dataset_id, node_id
            )
        }

    @router.get("/private-fund/projects/{dataset_id}/workflow/reports")
    def list_project_workflow_reports(dataset_id: str) -> dict[str, Any]:
        _require_project_row(dataset_id)
        return {
            "reports": private_fund_workflow.list_reports(
                _collection_db_path(dataset_id), dataset_id
            )
        }

    @router.post("/private-fund/projects/{dataset_id}/workflow/reports")
    def create_project_workflow_report(
        dataset_id: str,
        request: CreateResearchReportRequest | None = None,
    ) -> dict[str, Any]:
        row = _require_project_row(dataset_id)
        payload = request or CreateResearchReportRequest()
        return {
            "report": private_fund_workflow.create_report_version(
                _collection_db_path(dataset_id),
                dataset_id,
                title=payload.title or f"{row['name']}投资研究报告",
                report_type=payload.report_type,
            )
        }

    @router.get("/private-fund/pdf/status")
    def status() -> dict[str, Any]:
        return active_workspace().status()

    @router.post("/private-fund/pdf/register")
    def register_pdf(request: RegisterPdfRequest) -> dict[str, Any]:
        return active_workspace().register_pdf(request)

    @router.post("/private-fund/pdf/ask")
    def ask_pdf(request: AskPdfRequest) -> dict[str, Any]:
        return active_workspace().ask(request)

    @router.get("/private-fund/citations/{citation_id}")
    def trace_citation(citation_id: str) -> dict[str, Any]:
        return active_workspace().trace(citation_id)

    @router.post("/private-fund/memo/generate")
    def generate_memo(request: MemoRequest | None = None) -> dict[str, Any]:
        return active_workspace().generate_memo(request)

    @router.get("/private-fund/memo/{memo_id}/pdf")
    def memo_pdf(memo_id: str) -> FileResponse:
        pdf_path = active_workspace().memo_pdf_path(memo_id)
        return FileResponse(pdf_path, media_type="application/pdf", filename=pdf_path.name)

    @router.get("/private-fund/dataset/memo/file")
    def dataset_memo_file(
        path: str = Query(..., max_length=4096),
        dataset_id: str | None = Query(default=None, min_length=1, max_length=240),
    ) -> FileResponse:
        artifact_path = _dataset_memo_artifact_path(path, dataset_id)
        media_types = {
            ".pdf": "application/pdf",
            ".html": "text/html; charset=utf-8",
            ".md": "text/markdown; charset=utf-8",
            ".markdown": "text/markdown; charset=utf-8",
            ".txt": "text/plain; charset=utf-8",
            ".csv": "text/csv; charset=utf-8",
            ".json": "application/json; charset=utf-8",
        }
        return FileResponse(
            artifact_path,
            media_type=media_types[artifact_path.suffix.lower()],
            filename=artifact_path.name,
            content_disposition_type="inline",
        )

    @router.get("/private-fund/dataset/document/file")
    def dataset_document_file(
        dataset_id: str = Query(..., min_length=1, max_length=240),
        file_name: str = Query(..., min_length=1, max_length=240),
    ) -> FileResponse:
        _require_project_row(dataset_id)
        document = _dataset_document_by_name(file_name, dataset_id)
        if document is None:
            raise HTTPException(status_code=404, detail=f"Document not found: {file_name}")
        row, _collection_db, active_dataset = document
        stored_path = _safe_dataset_stored_path(row["stored_path"], active_dataset)
        if stored_path is None:
            raise HTTPException(status_code=404, detail=f"Document not found: {file_name}")
        if not stored_path.is_file():
            raise HTTPException(status_code=404, detail=f"Document file is missing: {file_name}")
        media_types = {
            ".pdf": "application/pdf",
            ".md": "text/markdown; charset=utf-8",
            ".markdown": "text/markdown; charset=utf-8",
            ".txt": "text/plain; charset=utf-8",
            ".csv": "text/csv; charset=utf-8",
        }
        media_type = media_types.get(stored_path.suffix.lower())
        if media_type is None:
            raise HTTPException(
                status_code=400,
                detail=f"Browser-native preview is unavailable for {stored_path.suffix}",
            )
        return FileResponse(
            stored_path,
            media_type=media_type,
            filename=stored_path.name,
            content_disposition_type="inline",
        )

    @router.get("/private-fund/dataset/document/preview")
    def dataset_document_preview(
        dataset_id: str = Query(..., min_length=1, max_length=240),
        file_name: str = Query(..., min_length=1, max_length=240),
    ) -> dict[str, Any]:
        _require_project_row(dataset_id)
        return _document_text_preview(file_name, dataset_id)

    @router.get("/private-fund/pdf/source/page")
    def source_page(
        page_no: int = Query(..., ge=1),
        quote: str | None = Query(default=None, max_length=1200),
        pdf_path: str | None = Query(default=None),
        pdf_name: str | None = Query(default=None),
        evidence_id: str | None = Query(default=None),
        dataset_id: str | None = Query(default=None),
    ) -> dict[str, Any]:
        resolved_pdf_path = active_workspace().source_pdf_path(
            pdf_path,
            pdf_name=pdf_name,
            evidence_id=evidence_id,
            dataset_id=dataset_id,
            page_no=page_no,
            quote=quote,
        )
        image_path, image_width, image_height = _render_page_image(resolved_pdf_path, page_no)
        highlight_error = None
        try:
            page_width, page_height, words = _extract_page_words(resolved_pdf_path, page_no)
        except HTTPException as exc:
            page_width, page_height, words = 0.0, 0.0, []
            highlight_error = str(exc.detail)
        dataset_chunk = _best_dataset_pdf_chunk(
            resolved_pdf_path,
            page_no,
            quote=quote,
            evidence_id=evidence_id,
            dataset_id=dataset_id,
        )
        highlight_query = quote
        highlight_mode = "quote"
        if dataset_chunk and dataset_chunk.content_type == "pdf_speaker_turn":
            highlight_query = dataset_chunk.content
            highlight_mode = "dataset_chunk"
        rects = []
        if dataset_chunk and _is_precise_pdf_bbox(dataset_chunk.bbox, page_width, page_height):
            rects = [tuple(float(value) for value in dataset_chunk.bbox)]
            if not evidence_id:
                rects.extend(
                    _following_answer_chunk_bboxes(
                        dataset_chunk,
                        page_no,
                        page_width=page_width,
                        page_height=page_height,
                        dataset_id=dataset_id,
                    )
                )
            highlight_mode = "dataset_bbox"
        if not rects:
            rects = _best_highlight_rects(words, highlight_query)
        highlights = [
            _rect_payload(
                rect,
                page_width=page_width,
                page_height=page_height,
                image_width=image_width,
                image_height=image_height,
            )
            for rect in rects
        ]
        image_url = "/v1/private-fund/pdf/source/page-image?" + urlencode(
            {"page_no": page_no, "pdf_path": str(resolved_pdf_path)}
        )
        return {
            "page_no": page_no,
            "pdf_path": str(resolved_pdf_path),
            "file_name": resolved_pdf_path.name,
            "image_url": image_url,
            "image_width": image_width,
            "image_height": image_height,
            "page_width": page_width,
            "page_height": page_height,
            "highlights": highlights,
            "matched": bool(highlights),
            "highlight_error": highlight_error,
            "highlight_source": {
                "mode": highlight_mode,
                "evidence_id": dataset_chunk.evidence_id if dataset_chunk else None,
                "content_type": dataset_chunk.content_type if dataset_chunk else None,
                "citation": dataset_chunk.citation if dataset_chunk else None,
                "match_score": dataset_chunk.match_score if dataset_chunk else None,
            },
        }

    @router.get("/private-fund/pdf/source/page-image")
    def source_page_image(
        page_no: int = Query(..., ge=1),
        pdf_path: str | None = Query(default=None),
        pdf_name: str | None = Query(default=None),
        evidence_id: str | None = Query(default=None),
        dataset_id: str | None = Query(default=None),
    ) -> FileResponse:
        resolved_pdf_path = active_workspace().source_pdf_path(
            pdf_path,
            pdf_name=pdf_name,
            evidence_id=evidence_id,
            dataset_id=dataset_id,
            page_no=page_no,
        )
        image_path, _, _ = _render_page_image(resolved_pdf_path, page_no)
        return FileResponse(
            image_path,
            media_type="image/png",
            filename=f"{resolved_pdf_path.stem}-p{page_no}.png",
        )

    @router.get("/private-fund/excel/source/range")
    def excel_source_range(
        workbook_name: str | None = Query(default=None, min_length=1, max_length=240),
        sheet_name: str | None = Query(default=None, max_length=120),
        range_ref: str | None = Query(default=None, max_length=80),
        dataset_id: str | None = Query(default=None),
        window_row: int | None = Query(default=None, ge=1, le=EXCEL_MAX_ROW),
        window_col: int | None = Query(default=None, ge=1, le=EXCEL_MAX_COLUMN),
    ) -> dict[str, Any]:
        return _excel_workbook_source(
            workbook_name,
            sheet_name=sheet_name,
            range_ref=range_ref,
            dataset_id=dataset_id,
            window_row=window_row,
            window_col=window_col,
        )

    return router
