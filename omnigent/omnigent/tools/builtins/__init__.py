"""Built-in tools for omnigent.

Public API:
- ``LoadSkillTool``: Loads a skill's instructions by name.
- ``ReadSkillFileTool``: Reads files from a skill's directory.
- ``any_skill_has_resources``: Checks if any skill has bundled
  resource files (used by ToolManager to decide whether to
  register ReadSkillFileTool).
- ``list_skill_resources``: Lists resource files in a skill's
  directory (used by LoadSkillTool to append file listings).
- ``format_skill_content``: Formats a skill's content for the LLM,
  appending a resource file listing if present.
- ``find_skill_by_name``: Looks up a skill by exact name in a
  merged (bundled + host) skill list.
- ``format_skill_meta_text``: Builds the hidden ``<skill>`` wrapper
  text injected when a slash command invokes a skill (resolved on
  the runner, where ``skill_dir`` paths are valid).
- ``get_builtin_tool``: Instantiate a built-in tool by name.
"""

from __future__ import annotations

from collections.abc import Callable

from omnigent.spec.types import SkillSpec
from omnigent.tools.base import Tool
from omnigent.tools.builtins.agents import (
    SysAgentDownloadTool,
    SysAgentGetTool,
    SysAgentListTool,
)
from omnigent.tools.builtins.async_inbox import (
    SysCallAsyncTool,
    SysCancelAsyncTool,
    SysReadInboxTool,
)
from omnigent.tools.builtins.list_comments import ListCommentsTool
from omnigent.tools.builtins.list_models import SysListModelsTool
from omnigent.tools.builtins.load_skill import (
    LoadSkillTool,
    find_skill_by_name,
    format_skill_content,
    format_skill_meta_text,
    list_skill_resources,
)
from omnigent.tools.builtins.read_skill_file import (
    ReadSkillFileTool,
)
from omnigent.tools.builtins.spawn import (
    SysSessionCloseTool,
    SysSessionCreateTool,
    SysSessionGetHistoryTool,
    SysSessionGetInfoTool,
    SysSessionListTool,
    SysSessionSendTool,
    SysSessionShareTool,
)
from omnigent.tools.builtins.timer import (
    SysTimerCancelTool,
    SysTimerSetTool,
)
from omnigent.tools.builtins.update_comment import UpdateCommentTool
from omnigent.tools.builtins.web_search import WebSearchTool

__all__ = [
    "BUILTIN_NAMES",
    "INSTANTIABLE_BUILTINS",
    "ListCommentsTool",
    "LoadSkillTool",
    "ReadSkillFileTool",
    "SysAgentDownloadTool",
    "SysAgentGetTool",
    "SysAgentListTool",
    "SysCallAsyncTool",
    "SysCancelAsyncTool",
    "SysListModelsTool",
    "SysReadInboxTool",
    "SysSessionCloseTool",
    "SysSessionCreateTool",
    "SysSessionGetHistoryTool",
    "SysSessionGetInfoTool",
    "SysSessionListTool",
    "SysSessionSendTool",
    "SysSessionShareTool",
    "SysTimerCancelTool",
    "SysTimerSetTool",
    "UpdateCommentTool",
    "WebSearchTool",
    "any_skill_has_resources",
    "find_skill_by_name",
    "format_skill_content",
    "format_skill_meta_text",
    "get_builtin_tool",
    "list_skill_resources",
]

# Lazy imports avoid circular import cycles — each tool's actual
# class is imported only when the factory fires.

# Factory type: each constructor accepts a config dict and returns
# a Tool. Callable is used instead of type[Tool] because the base
# Tool.__init__ does not declare a config parameter — only the
# web search subclasses do.
_BuiltinFactory = Callable[[dict[str, str]], Tool]


def _create_upload_file(config: dict[str, str]) -> Tool:
    """
    Lazy factory for UploadFileTool.

    :param config: Tool config (unused).
    :returns: An UploadFileTool instance.
    """
    from omnigent.tools.builtins.upload_file import UploadFileTool

    return UploadFileTool()


def _create_search_conversations(config: dict[str, str]) -> Tool:
    """
    Lazy factory for SearchConversationsTool.

    :param config: Tool config (unused).
    :returns: A SearchConversationsTool instance.
    """
    from omnigent.tools.builtins.search_conversations import (
        SearchConversationsTool,
    )

    return SearchConversationsTool()


def _create_list_files(config: dict[str, str]) -> Tool:
    """
    Lazy factory for ListFilesTool.

    :param config: Tool config (unused).
    :returns: A ListFilesTool instance.
    """
    from omnigent.tools.builtins.list_files import ListFilesTool

    return ListFilesTool()


def _create_download_file(config: dict[str, str]) -> Tool:
    """
    Lazy factory for DownloadFileTool.

    :param config: Tool config (unused).
    :returns: A DownloadFileTool instance.
    """
    from omnigent.tools.builtins.download_file import DownloadFileTool

    return DownloadFileTool()


def _create_export_agent(config: dict[str, str]) -> Tool:
    """
    Lazy factory for ExportAgentTool.

    :param config: Tool config (unused).
    :returns: An ExportAgentTool instance.
    """
    from omnigent.tools.builtins.export_agent import ExportAgentTool

    return ExportAgentTool()


def _create_private_fund_tool(name: str) -> Tool:
    """Select one structured project tool from the shared builder."""
    from omnigent.tools.builtins.private_fund_dataset import (
        build_private_fund_dataset_tools,
    )

    for tool in build_private_fund_dataset_tools(None):
        if tool.name() == name:
            return tool
    raise KeyError(f"private-fund builtin {name!r} is missing from the shared builder")


def _create_private_fund_dataset_status(config: dict[str, str]) -> Tool:
    """Build the private-fund dataset status tool for runner-local dispatch."""
    return _create_private_fund_tool("private_fund_dataset_status")


def _create_private_fund_knowledge_status(config: dict[str, str]) -> Tool:
    """Build the private-fund Obsidian projection status tool."""
    return _create_private_fund_tool("private_fund_knowledge_status")


def _create_private_fund_valuation_workbook_list(config: dict[str, str]) -> Tool:
    return _create_private_fund_tool("private_fund_valuation_workbook_list")


def _create_private_fund_valuation_workbook_search(config: dict[str, str]) -> Tool:
    return _create_private_fund_tool("private_fund_valuation_workbook_search")


def _create_private_fund_valuation_read_range(config: dict[str, str]) -> Tool:
    return _create_private_fund_tool("private_fund_valuation_read_range")


def _create_private_fund_valuation_formula_trace(config: dict[str, str]) -> Tool:
    return _create_private_fund_tool("private_fund_valuation_formula_trace")


def _create_private_fund_valuation_eps_sensitivity(config: dict[str, str]) -> Tool:
    return _create_private_fund_tool("private_fund_valuation_eps_sensitivity")


def _create_private_fund_dataset_search(config: dict[str, str]) -> Tool:
    """Build the private-fund evidence search tool for runner-local dispatch."""
    return _create_private_fund_tool("private_fund_dataset_search")


def _create_private_fund_source_detail(config: dict[str, str]) -> Tool:
    """Build the private-fund source detail tool for runner-local dispatch."""
    return _create_private_fund_tool("private_fund_source_detail")


def _create_private_fund_dataset_memo(config: dict[str, str]) -> Tool:
    """Build the private-fund memo tool for runner-local dispatch."""
    return _create_private_fund_tool("private_fund_dataset_memo")


def _create_private_fund_equity_report_generate(config: dict[str, str]) -> Tool:
    return _create_private_fund_tool("private_fund_equity_report_generate")


def _create_private_fund_equity_report_status(config: dict[str, str]) -> Tool:
    return _create_private_fund_tool("private_fund_equity_report_status")


def _create_private_fund_equity_report_get(config: dict[str, str]) -> Tool:
    return _create_private_fund_tool("private_fund_equity_report_get")


def _create_private_fund_research_context(config: dict[str, str]) -> Tool:
    return _create_private_fund_tool("private_fund_research_context")


def _create_private_fund_research_node_save(config: dict[str, str]) -> Tool:
    return _create_private_fund_tool("private_fund_research_node_save")


def _create_private_fund_history_compare(config: dict[str, str]) -> Tool:
    return _create_private_fund_tool("private_fund_history_compare")


def _create_private_fund_tracking_list(config: dict[str, str]) -> Tool:
    return _create_private_fund_tool("private_fund_tracking_list")


def _create_private_fund_watch_upsert(config: dict[str, str]) -> Tool:
    return _create_private_fund_tool("private_fund_watch_upsert")


def _create_private_fund_alert_acknowledge(config: dict[str, str]) -> Tool:
    return _create_private_fund_tool("private_fund_alert_acknowledge")


# Unified registry for every reserved builtin name. The value
# is either a factory callable (for user-enablable tools) or
# ``None`` for framework-owned names that occupy the name-space
# but are never instantiated by user spec directives.
# See POLICIES.md §15.8 for the unification rationale.
#
# Note: the legacy ``terminal_run`` / ``terminal_list`` /
# ``terminal_close`` / ``terminal_send_input`` family was deleted
# per ``designs/OMNIGENT_TERMINAL_BRIDGE.md`` §3a + §6.2. Their
# replacement is the ``sys_terminal_*`` family registered
# automatically by ``ToolManager._register_terminal_tools`` when
# the spec declares a ``terminals:`` block — not via this
# registry. One-shot shell commands now use ``sys_os_shell``
# instead.
_BUILTIN_REGISTRY: dict[str, _BuiltinFactory | None] = {
    # User-enablable tools (factory present).
    "web_search": lambda config: WebSearchTool(config=config),
    "upload_file": _create_upload_file,
    "list_files": _create_list_files,
    "download_file": _create_download_file,
    "search_conversations": _create_search_conversations,
    "export_agent": _create_export_agent,
    "private_fund_dataset_status": _create_private_fund_dataset_status,
    "private_fund_knowledge_status": _create_private_fund_knowledge_status,
    "private_fund_valuation_workbook_list": _create_private_fund_valuation_workbook_list,
    "private_fund_valuation_workbook_search": _create_private_fund_valuation_workbook_search,
    "private_fund_valuation_read_range": _create_private_fund_valuation_read_range,
    "private_fund_valuation_formula_trace": _create_private_fund_valuation_formula_trace,
    "private_fund_valuation_eps_sensitivity": _create_private_fund_valuation_eps_sensitivity,
    "private_fund_dataset_search": _create_private_fund_dataset_search,
    "private_fund_source_detail": _create_private_fund_source_detail,
    "private_fund_dataset_memo": _create_private_fund_dataset_memo,
    "private_fund_equity_report_generate": _create_private_fund_equity_report_generate,
    "private_fund_equity_report_status": _create_private_fund_equity_report_status,
    "private_fund_equity_report_get": _create_private_fund_equity_report_get,
    "private_fund_research_context": _create_private_fund_research_context,
    "private_fund_research_node_save": _create_private_fund_research_node_save,
    "private_fund_history_compare": _create_private_fund_history_compare,
    "private_fund_tracking_list": _create_private_fund_tracking_list,
    "private_fund_watch_upsert": _create_private_fund_watch_upsert,
    "private_fund_alert_acknowledge": _create_private_fund_alert_acknowledge,
    # Framework-owned: need runtime context. ``web_fetch`` is
    # constructed by ToolManager before reaching this registry.
    # ``list_comments`` and ``update_comment`` are auto-registered by
    # ``ToolManager._register_comment_tools`` — they are reserved
    # here so user specs cannot shadow them. (Policy ASKs are
    # surfaced as MCP-shape elicitations on the SSE stream — not
    # via the tool registry — see omnigent/runtime/policies/approval.py.)
    "web_fetch": None,
    "list_comments": None,
    "update_comment": None,
    # ``sys_list_models`` is auto-registered by
    # ``ToolManager._register_sub_agent_tools`` with the dispatch grant
    # and intercepted by name in the runner's tool dispatch — reserved
    # here so user specs cannot shadow it.
    "sys_list_models": None,
}

# Canonical set of every reserved builtin name. Derived from
# the registry so there is a single source of truth — no drift
# between the reserved-name check and the factory dispatch.
BUILTIN_NAMES: frozenset[str] = frozenset(_BUILTIN_REGISTRY.keys())

# Subset of names that have a user-facing factory. Used by the
# onboarding ``list_builtin_tools`` helper, which only lists
# tools an agent spec can actually enable via
# ``tools.builtins`` — framework-owned names would just confuse
# the agent author.
INSTANTIABLE_BUILTINS: frozenset[str] = frozenset(
    name for name, factory in _BUILTIN_REGISTRY.items() if factory is not None
)


def get_builtin_tool(
    name: str,
    config: dict[str, str] | None = None,
) -> Tool | None:
    """
    Instantiate a built-in tool by name with optional config.

    :param name: The tool name from ``tools.builtins`` in
        config.yaml, e.g. ``"web_search"``.
    :param config: Tool-specific key-value pairs from the spec,
        e.g. ``{"api_key": "sk-...", "engine_id": "abc"}``.
        ``None`` or empty dict means no spec-level config was
        provided.
    :returns: A :class:`Tool` instance, or ``None`` if the
        name is not recognized.
    """
    # Returns None for both "not in registry" AND
    # "framework-owned without factory" — callers treat both
    # as "not instantiable via this entry point". Check against
    # BUILTIN_NAMES first if you need to distinguish.
    factory = _BUILTIN_REGISTRY.get(name)
    if factory is None:
        return None
    return factory(config or {})


def any_skill_has_resources(
    skills: list[SkillSpec],
) -> bool:
    """
    Check whether any skill has bundled resource files.

    :param skills: The agent's skill list, e.g.
        ``[SkillSpec(name="code-review", ...)]``.
    :returns: ``True`` if at least one skill has a
        ``skill_dir`` with files in references/, scripts/,
        or assets/.
    """
    return any(list_skill_resources(s) for s in skills)
