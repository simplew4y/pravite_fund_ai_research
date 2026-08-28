"""Harbor agent that drives cc-haha instead of upstream Claude Code.

Harbor's built-in ``ClaudeCode`` agent shells out to a ``claude`` binary on
``$HOME/.local/bin``. cc-haha ships an equivalent CLI (``bin/claude-haha``) with
the same headless surface -- ``--print``, ``--output-format=stream-json``,
``--mcp-config``, ``--append-system-prompt``, ``--model``, ``--effort`` -- so this
subclass only has to do two things:

1. Install cc-haha (bun + deps) instead of upstream Claude Code.
2. Drop a ``claude`` shim on PATH that execs ``claude-haha``.

Everything else is inherited unchanged: MCP server registration into
``$CLAUDE_CONFIG_DIR/.claude.json``, stream-json parsing, native-session ->  ATIF
trajectory conversion, ``@with_prompt_template`` rendering of BTB's
``prompts/system_prompt.j2``, and cost accounting.

The shim is what makes this cheap. ``ClaudeCode.run()`` builds its command inline
with a hardcoded ``claude`` and exposes no executable hook, so overriding ``run()``
would mean copy-pasting ~100 lines that then rot against upstream. A shim keeps the
inherited ``run()`` intact.

Usage -- from the BTB repo, with this file's *parent* directory on PYTHONPATH::

    PYTHONPATH=/path/to/pravite_fund_ai_research/scripts/btb \
        uv run harbor run -c job-a1.yaml --job-name "btb-a1-$(date +%s)"

job yaml::

    agents:
      - name: btb_agents.cc_haha:CcHaha
        model_name: "anthropic/claude-opus-4-6"
        kwargs:
          prompt_template_path: prompts/system_prompt.j2
          # only needed when the image does NOT already ship cc-haha:
          # cc_haha_repo: "https://github.com/NanmiCoder/cc-haha.git"
          # cc_haha_ref: "<pinned-sha>"

STATUS: UNTESTED. Written from reading harbor 0.3.x and cc-haha sources; never
executed against a live Harbor run. Expect to debug `install()` on first use --
see docs/bankertoolbench_handoff_20260828.md section "已知风险点".
"""

from __future__ import annotations

import shlex
from pathlib import Path
from typing import override

from harbor.agents.installed.claude_code import ClaudeCode
from harbor.environments.base import BaseEnvironment

#: Where cc-haha is expected to live inside the task container. Baking it into the
#: image at this path (see the handoff's base-image recipe) avoids re-installing
#: ~600 npm packages once per task, which matters at 100 tasks.
DEFAULT_CC_HAHA_DIR = "/opt/cc-haha"


class CcHaha(ClaudeCode):
    """Runs cc-haha through Harbor's Claude Code integration."""

    # Resolves our shim, not upstream Claude Code.
    _INSTALL_CHECK_COMMAND = (
        'export PATH="$HOME/.local/bin:$PATH"; command -v claude >/dev/null 2>&1'
    )

    @staticmethod
    @override
    def name() -> str:
        return "cc-haha"

    def __init__(
        self,
        logs_dir: Path,
        cc_haha_dir: str = DEFAULT_CC_HAHA_DIR,
        cc_haha_repo: str | None = None,
        cc_haha_ref: str | None = None,
        *args,
        **kwargs,
    ) -> None:
        """
        :param cc_haha_dir: cc-haha checkout inside the container.
        :param cc_haha_repo: Clone from here when *cc_haha_dir* is missing. Leave
            ``None`` when the image already ships cc-haha -- a missing checkout is
            then a hard error rather than a silent slow path.
        :param cc_haha_ref: Commit/tag to check out. Always pin this for a run whose
            number you intend to quote; ``None`` takes the clone's default branch and
            makes the run unreproducible.
        """
        self.cc_haha_dir = cc_haha_dir
        self.cc_haha_repo = cc_haha_repo
        self.cc_haha_ref = cc_haha_ref
        super().__init__(logs_dir, *args, **kwargs)

    # -- install ----------------------------------------------------------

    @override
    async def install(self, environment: BaseEnvironment) -> None:
        if await self._installed_claude_satisfies_version(environment):
            self.logger.debug("cc-haha shim already present")
            return

        await self.ensure_system_dependencies(
            environment, ("curl", "bash", "git", "unzip", "procps")
        )
        await self.exec_as_agent(environment, command=self._install_script())

    def _install_script(self) -> str:
        """Shell that ensures bun + cc-haha + the ``claude`` shim, then self-checks."""
        cc_dir = shlex.quote(self.cc_haha_dir)
        parts = [
            "set -euo pipefail",
            'export PATH="$HOME/.bun/bin:$HOME/.local/bin:$PATH"',
            # bun: cc-haha runs on bun, not node.
            'if ! command -v bun >/dev/null 2>&1; then'
            '  curl -fsSL https://bun.sh/install | bash;'
            '  export PATH="$HOME/.bun/bin:$PATH";'
            'fi',
        ]

        if self.cc_haha_repo:
            ref = self.cc_haha_ref
            parts.append(
                f"if [ ! -d {cc_dir}/.git ]; then"
                f"  git clone {shlex.quote(self.cc_haha_repo)} {cc_dir};"
                + (f"  git -C {cc_dir} checkout {shlex.quote(ref)};" if ref else "")
                + "fi"
            )
        else:
            parts.append(
                f'if [ ! -d {cc_dir} ]; then'
                f'  echo "cc-haha not found at {self.cc_haha_dir};'
                f' bake it into the image or pass cc_haha_repo" >&2;'
                f'  exit 1;'
                f'fi'
            )

        parts += [
            # Dependencies. Skipped when the image already installed them.
            f"if [ ! -d {cc_dir}/node_modules ]; then"
            f"  (cd {cc_dir} && bun install --frozen-lockfile);"
            f"fi",
            # The shim. CC_HAHA_SKIP_DOTENV keeps bin/claude-haha from loading a
            # stale .env that would clobber the provider env Harbor injects.
            'mkdir -p "$HOME/.local/bin"',
            f'printf "%s\\n" '
            f'"#!/usr/bin/env bash" '
            f'"export PATH=\\"\\$HOME/.bun/bin:\\$PATH\\"" '
            f'"export CC_HAHA_SKIP_DOTENV=1" '
            f'"exec {self.cc_haha_dir}/bin/claude-haha \\"\\$@\\"" '
            f'> "$HOME/.local/bin/claude"',
            'chmod +x "$HOME/.local/bin/claude"',
            "echo 'export PATH=\"$HOME/.bun/bin:$HOME/.local/bin:$PATH\"' >> ~/.bashrc",
            # Fail the install here rather than mid-run if the shim is broken.
            "claude --version",
        ]
        return "; ".join(parts)

    # -- version ----------------------------------------------------------

    @override
    def get_version_command(self) -> str | None:
        return 'export PATH="$HOME/.bun/bin:$HOME/.local/bin:$PATH"; claude --version'

    @override
    def parse_version(self, stdout: str) -> str:
        """cc-haha prints ``999.0.0-local (Claude Code)``.

        The inherited regex would report ``999.0.0`` for every build, which is
        useless for telling runs apart. Prefer the pinned ref when we have one so
        the trial record says which cc-haha actually ran.
        """
        if self.cc_haha_ref:
            return f"cc-haha@{self.cc_haha_ref}"
        return f"cc-haha@{super().parse_version(stdout)}"
