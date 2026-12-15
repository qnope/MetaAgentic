from __future__ import annotations

import json
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

from .cli import CliClient

_ANSI = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")
_MODEL_ID = re.compile(r"^[a-z0-9][\w.:/\[\]-]*$")


class CursorClient(CliClient):
    """Harness: `agent -p` (Cursor CLI).

    The CLI's command is `agent`; its installer also adds the older name `cursor-agent`,
    used when `agent` is not on PATH.

    No system-prompt flag: it is prepended to the prompt.
    Flags: `auto-edit` -> `--force`.
    Effort is part of the model name: `--model model[effort]`.
    MCP: the CLI has no option taking an MCP config, it reads `.cursor/mcp.json` from its
    workspace. With `mcp_servers`, each call therefore runs in a temporary workspace holding
    only that file (`--workspace <tmp> --trust --approve-mcps`): the agent then works on that
    empty folder, not on the current directory.
    """

    name = "cursor"
    # Cursor has no "edits only" level: `--force` also lets the agent run shell commands.
    FLAGS = {"auto-edit": ["--force"]}
    default_executable = "agent"
    #: Former name of the CLI, used when `agent` is not on PATH.
    legacy_executable = "cursor-agent"
    supports_mcp = True
    effort_levels = ("low", "medium", "high")
    effort_requires_model = True
    _workspace: str | None = None

    def __init__(self, executable: str | None = None, **kwargs):
        if (executable is None and not shutil.which(self.default_executable)
                and shutil.which(self.legacy_executable)):
            executable = self.legacy_executable
        super().__init__(executable, **kwargs)

    def build_command(self, system_prompt, model, effort, json_schema=None):
        argv = [self.executable, "-p"]
        if effort:
            if not model:
                raise ValueError("cursor: `effort` requires a `model` (sent as model[effort])")
            model = f"{model}[{effort}]"
        if model:
            argv += ["--model", model]
        return argv + self.mcp_args() + self.flag_args() + self.extra_args

    def build_input(self, prompt, system_prompt):
        return f"{system_prompt}\n\n{prompt}" if system_prompt else prompt

    def mcp_config(self) -> dict:
        """`.cursor/mcp.json` content: Cursor knows remote servers by their `url` alone."""
        servers = {name: {k: v for k, v in s.items() if k != "type"} if "url" in s else s
                   for name, s in self.mcp_servers.items()}
        return {"mcpServers": servers}

    def mcp_args(self):
        if not self._workspace:
            return []
        return ["--workspace", self._workspace, "--trust", "--approve-mcps"]

    def complete(self, prompt, system_prompt=None, model=None, effort=None, json_schema=None):
        if not self.mcp_servers:
            return super().complete(prompt, system_prompt, model, effort, json_schema)
        with tempfile.TemporaryDirectory(prefix="metaagentic-cursor-") as tmp:
            config = Path(tmp) / ".cursor" / "mcp.json"
            config.parent.mkdir()
            config.write_text(json.dumps(self.mcp_config(), indent=2), encoding="utf-8")
            self._workspace = tmp
            try:
                return super().complete(prompt, system_prompt, model, effort, json_schema)
            finally:
                self._workspace = None

    def list_models(self):
        """Models of `agent --list-models` (empty if the CLI is missing or fails)."""
        try:
            proc = self._runner([self.executable, "--list-models"], input=None, timeout=30)
        except (OSError, subprocess.TimeoutExpired):
            return []
        if proc.returncode != 0:
            return []
        models = []
        for line in _ANSI.sub("", proc.stdout).splitlines():
            token = line.strip().lstrip("-*• ").split(" ", 1)[0].rstrip(":,")
            if _MODEL_ID.match(token) and token not in models:
                models.append(token)
        return models
