"""Client of Claude Code: `claude -p`."""
from __future__ import annotations

import json
import os

from .cli import CliClient


EFFORT_LEVELS = ("low", "medium", "high", "xhigh", "max")


class ClaudeClient(CliClient):
    """Harness: `claude -p` (Claude Code). The prompt is given on its standard input."""

    name = "claude"
    default_executable = "claude"
    native_json_schema = True
    supports_mcp = True
    # Aliases of the latest models.
    models = ("fable", "opus", "sonnet", "haiku")
    effort_levels = EFFORT_LEVELS
    FLAGS = {"auto-edit": ["--permission-mode", "acceptEdits"]}
    trace_args = ["--output-format", "stream-json", "--verbose"]

    def validate_effort(self, effort):
        if effort is not None and effort not in EFFORT_LEVELS:
            raise ValueError(
                f"invalid effort {effort!r} (expected one of {', '.join(EFFORT_LEVELS)})")

    def build_command(self, system_prompt, model, effort, json_schema=None):
        command = [self.executable, "-p"]
        if model:
            command += ["--model", model]
        if effort:
            command += ["--effort", effort]
        if json_schema:
            command += ["--json-schema", json.dumps(json_schema)]
        if system_prompt:
            command += ["--append-system-prompt", system_prompt]
        return command + self.mcp_args() + self.flag_args() + self.extra_args

    def file_args(self, files):
        """Claude Code only reads files under its working directory and under the folders
        given with `--add-dir`: one `--add-dir` per folder holding an attached file."""
        folders = []
        for file in files:
            folder = os.path.dirname(os.path.abspath(file))
            if folder not in folders:
                folders.append(folder)
        arguments = []
        for folder in folders:
            arguments += ["--add-dir", folder]
        return arguments

    def mcp_args(self):
        """The tools of the servers are allowed in advance: `-p` cannot ask the user."""
        if not self.mcp_servers:
            return []
        mcp_config = json.dumps({"mcpServers": self.mcp_servers})
        allowed_tools = [f"mcp__{server_name}" for server_name in self.mcp_servers]
        return ["--mcp-config", mcp_config, "--allowedTools", *allowed_tools]
