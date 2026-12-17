"""Client of the Grok Build CLI: `grok`."""
from __future__ import annotations

import json
import tempfile
from pathlib import Path

from .cli import CliClient, PerThread


EFFORT_LEVELS = ("none", "minimal", "low", "medium", "high", "xhigh", "max")


def to_toml_value(value) -> str:
    """`value` written in TOML, for what an MCP config holds: strings, numbers, booleans,
    lists and tables of those."""
    if isinstance(value, dict):
        entries = [f"{json.dumps(key)} = {to_toml_value(entry_value)}"
                   for key, entry_value in value.items()]
        return "{ " + ", ".join(entries) + " }"
    if isinstance(value, (list, tuple)):
        return "[" + ", ".join(to_toml_value(item) for item in value) + "]"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return str(value)
    # A string is written the same way in JSON and in TOML.
    return json.dumps(str(value))


class GrokClient(CliClient):
    """Harness: `grok` (Grok Build CLI), without its interactive screen.

    Prompt: each call writes it to a temporary file read with `--prompt-file`. Grok does
    not read the prompt from its standard input, and a prompt on the command line would be
    too long for Windows. The system prompt goes to `--rules` (added to Grok's own rules).

    MCP: the CLI has no option taking an MCP config, it reads `.grok/config.toml` from its
    working directory. With `mcp_servers`, each call therefore runs in a temporary
    workspace holding only that file (`--cwd <tmp>`, the tools allowed by
    `--allow MCPTool`): the agent then works on that empty folder, not on the current
    directory.
    """

    name = "grok"
    default_executable = "grok"
    supports_mcp = True
    effort_levels = EFFORT_LEVELS
    FLAGS = {"auto-edit": ["--allow", "Edit", "--allow", "Write"]}
    trace_args = ["--output-format", "streaming-messages-json"]
    # Temporary folder of the call in progress (None outside a call).
    _temporary_folder = PerThread()

    def validate_effort(self, effort):
        if effort is not None and effort not in EFFORT_LEVELS:
            raise ValueError(
                f"invalid effort {effort!r} (expected one of {', '.join(EFFORT_LEVELS)})")

    @property
    def _prompt_file(self) -> Path:
        return Path(self._temporary_folder) / "prompt.md"

    @property
    def _workspace(self) -> Path:
        return Path(self._temporary_folder) / "workspace"

    def build_command(self, system_prompt, model, effort, json_schema=None):
        command = [self.executable, "--prompt-file", str(self._prompt_file),
                   "--no-auto-update"]
        if not self.tracing:
            command += ["--output-format", "plain"]
        if model:
            command += ["--model", model]
        if effort:
            command += ["--effort", effort]
        if system_prompt:
            command += ["--rules", system_prompt]
        return command + self.mcp_args() + self.flag_args() + self.extra_args

    def build_input(self, prompt, system_prompt):
        """Writes the prompt to the prompt file: nothing is sent on the standard input."""
        self._prompt_file.write_text(prompt, encoding="utf-8")
        return None

    def mcp_config(self) -> str:
        """Content of `.grok/config.toml`: one `[mcp_servers.<name>]` table per server."""
        lines = []
        for server_name, server in self.mcp_servers.items():
            lines.append(f"[mcp_servers.{json.dumps(server_name)}]")
            for key, value in server.items():
                if key != "type":
                    lines.append(f"{key} = {to_toml_value(value)}")
            lines.append("")
        return "\n".join(lines)

    def mcp_args(self):
        if not self.mcp_servers:
            return []
        return ["--cwd", str(self._workspace), "--allow", "MCPTool"]

    def complete(self, prompt, system_prompt=None, model=None, effort=None, json_schema=None,
                 files=()):
        with tempfile.TemporaryDirectory(prefix="metaagentic-grok-") as temporary_folder:
            self._temporary_folder = temporary_folder
            if self.mcp_servers:
                config_file = self._workspace / ".grok" / "config.toml"
                config_file.parent.mkdir(parents=True)
                config_file.write_text(self.mcp_config(), encoding="utf-8")
            try:
                return super().complete(prompt, system_prompt, model, effort, json_schema, files)
            finally:
                self._temporary_folder = None

    def list_models(self):
        """The models of `grok models` (empty if the CLI is missing or fails)."""
        return self.run_list_models("models")
