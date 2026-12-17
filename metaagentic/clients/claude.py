from __future__ import annotations

import json
import os

from .cli import CliClient


EFFORT_LEVELS = ("low", "medium", "high", "xhigh", "max")


class ClaudeClient(CliClient):
    """Harness: `claude -p` (Claude Code), prompt given on stdin."""

    name = "claude"
    default_executable = "claude"
    native_json_schema = True  # --json-schema
    supports_mcp = True
    models = ("fable", "opus", "sonnet", "haiku")  # aliases of the latest models
    effort_levels = EFFORT_LEVELS
    FLAGS = {"auto-edit": ["--permission-mode", "acceptEdits"]}
    # Tool calls are `tool_use` blocks (MCP ones named `mcp__<server>__<tool>`).
    trace_args = ["--output-format", "stream-json", "--verbose"]

    def validate_effort(self, effort):
        if effort is not None and effort not in EFFORT_LEVELS:
            raise ValueError(
                f"invalid effort {effort!r} (expected one of {', '.join(EFFORT_LEVELS)})")

    def build_command(self, system_prompt, model, effort, json_schema=None):
        argv = [self.executable, "-p"]
        if model:
            argv += ["--model", model]
        if effort:
            argv += ["--effort", effort]
        if json_schema:
            argv += ["--json-schema", json.dumps(json_schema)]
        if system_prompt:
            argv += ["--append-system-prompt", system_prompt]
        return argv + self.mcp_args() + self.flag_args() + self.extra_args

    def file_args(self, files):
        # Claude Code reads only under its working directory and the `--add-dir` ones.
        dirs = dict.fromkeys(os.path.dirname(os.path.abspath(f)) for f in files)
        return [a for d in dirs for a in ("--add-dir", d)]

    def mcp_args(self):
        if not self.mcp_servers:
            return []
        # Tools of these servers are pre-approved: `-p` cannot ask for permission.
        return ["--mcp-config", json.dumps({"mcpServers": self.mcp_servers}),
                "--allowedTools", *(f"mcp__{name}" for name in self.mcp_servers)]
