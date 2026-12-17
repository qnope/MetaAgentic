from __future__ import annotations

import json
import tempfile
from pathlib import Path

from .cli import CliClient, PerThread


EFFORT_LEVELS = ("none", "minimal", "low", "medium", "high", "xhigh", "max")


def _toml_value(value) -> str:
    """A TOML value for the strings, string lists and string tables of an MCP config."""
    if isinstance(value, dict):
        return "{ " + ", ".join(f"{json.dumps(k)} = {_toml_value(v)}"
                                for k, v in value.items()) + " }"
    if isinstance(value, (list, tuple)):
        return "[" + ", ".join(_toml_value(v) for v in value) + "]"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return str(value)
    # JSON string escapes are valid TOML basic-string escapes.
    return json.dumps(str(value))


class GrokClient(CliClient):
    """Harness: `grok` (Grok Build CLI), headless.

    Each call writes the prompt to a temporary file read with `--prompt-file`: headless
    mode does not read the prompt from stdin, and a prompt on the command line would hit
    Windows' length limit. The system prompt goes to `--rules` (added to Grok's own).
    Flags: `auto-edit` -> `--allow Edit --allow Write`.
    MCP: the CLI has no option taking an MCP config, it reads `.grok/config.toml` from its
    working directory. With `mcp_servers`, each call therefore runs in a temporary
    workspace holding only that file (`--cwd <tmp>`, their tools allowed by
    `--allow MCPTool`): the agent then works on that empty folder, not on the current
    directory.
    """

    name = "grok"
    default_executable = "grok"
    supports_mcp = True
    effort_levels = EFFORT_LEVELS
    FLAGS = {"auto-edit": ["--allow", "Edit", "--allow", "Write"]}
    # Messages `stream-json` wire format: tool calls are `tool_use` blocks.
    trace_args = ["--output-format", "streaming-messages-json"]
    _tmp = PerThread()  # temporary folder of the call in progress

    def validate_effort(self, effort):
        if effort is not None and effort not in EFFORT_LEVELS:
            raise ValueError(
                f"invalid effort {effort!r} (expected one of {', '.join(EFFORT_LEVELS)})")

    @property
    def _prompt_file(self) -> Path:
        return Path(self._tmp) / "prompt.md"

    @property
    def _workspace(self) -> Path:
        return Path(self._tmp) / "workspace"

    def build_command(self, system_prompt, model, effort, json_schema=None):
        argv = [self.executable, "--prompt-file", str(self._prompt_file), "--no-auto-update"]
        if not self.tracing:
            argv += ["--output-format", "plain"]
        if model:
            argv += ["--model", model]
        if effort:
            argv += ["--effort", effort]
        if system_prompt:
            argv += ["--rules", system_prompt]
        return argv + self.mcp_args() + self.flag_args() + self.extra_args

    def build_input(self, prompt, system_prompt):
        self._prompt_file.write_text(prompt, encoding="utf-8")
        return None

    def mcp_config(self) -> str:
        """`.grok/config.toml` content: one `[mcp_servers.<name>]` table per server."""
        lines = []
        for name, server in self.mcp_servers.items():
            lines.append(f"[mcp_servers.{json.dumps(name)}]")
            lines += [f"{key} = {_toml_value(value)}" for key, value in server.items()
                      if key != "type"]
            lines.append("")
        return "\n".join(lines)

    def mcp_args(self):
        if not self.mcp_servers:
            return []
        return ["--cwd", str(self._workspace), "--allow", "MCPTool"]

    def complete(self, prompt, system_prompt=None, model=None, effort=None, json_schema=None,
                 files=()):
        with tempfile.TemporaryDirectory(prefix="metaagentic-grok-") as tmp:
            self._tmp = tmp
            if self.mcp_servers:
                config = self._workspace / ".grok" / "config.toml"
                config.parent.mkdir(parents=True)
                config.write_text(self.mcp_config(), encoding="utf-8")
            try:
                return super().complete(prompt, system_prompt, model, effort, json_schema, files)
            finally:
                self._tmp = None

    def list_models(self):
        """Models of `grok models` (empty if the CLI is missing or fails)."""
        return self.run_list_models("models")
