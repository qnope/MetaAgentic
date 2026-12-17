from __future__ import annotations

import json
import tempfile
from pathlib import Path

from .cli import CliClient, PerThread
from .tool_calls import parse_cursor_stream


class CursorClient(CliClient):
    """Harness: `cursor-agent -p` (Cursor CLI).

    No system-prompt flag: it is prepended to the prompt.
    Flags: `auto-edit` -> `--force`.
    Every call gets `--trust`: print mode cannot show the "Workspace Trust Required" prompt
    and exits on an untrusted folder (e.g. a workflow run with `--directory`).
    Effort is part of the model name: Cursor lists one model per effort
    (`claude-opus-5-5-high`, `gpt-5.5-extra-high`...), so `model` + `effort` are sent as the
    listed variant `--model <model>-<effort>` (`xhigh` is also found as `extra-high`). A model
    the listing has no such variant for is refused with the efforts it has.
    MCP: the CLI has no option taking an MCP config, it reads `.cursor/mcp.json` from its
    workspace. With `mcp_servers`, each call therefore runs in a temporary workspace holding
    only that file (`--workspace <tmp> --approve-mcps`): the agent then works on that
    empty folder, not on the current directory.
    `--approve-mcps` only approves loading the servers: in print mode every tool call that
    needs approval is rejected. The workspace's `.cursor/cli.json` allows `Mcp(<server>:*)`,
    but Cursor ignores that local allowlist on accounts whose team manages MCP (Enterprise).
    So the call also gets `--force`, and `cli.json` denies the shell and file writes
    (`Shell(*)`, `Write(**)`), which `--force` keeps refusing; with the `auto-edit` flag
    they are not denied.
    """

    name = "cursor"
    # Cursor has no "edits only" level: `--force` also lets the agent run shell commands.
    FLAGS = {"auto-edit": ["--force"]}
    default_executable = "cursor-agent"
    supports_mcp = True
    effort_levels = ("none", "low", "medium", "high", "xhigh", "max")
    # Model-name suffix -> effort; longest first, so `-extra-high` is not read as `-high`.
    EFFORT_SUFFIXES = {"extra-high": "xhigh", "xhigh": "xhigh", "medium": "medium",
                       "none": "none", "high": "high", "low": "low", "max": "max"}
    effort_requires_model = True
    # Tool calls are `tool_call` events (MCP ones `mcpToolCall`).
    trace_args = ["--output-format", "stream-json"]
    _workspace = PerThread()  # temporary workspace of the call in progress
    _listing: list[str] | None = None

    def build_command(self, system_prompt, model, effort, json_schema=None):
        argv = [self.executable, "-p", "--trust"]
        if effort:
            model = self.effort_model(model, effort)
        if model:
            argv += ["--model", model]
        return argv + self.mcp_args() + self.flag_args() + self.extra_args

    @classmethod
    def effort_variants(cls, models: list[str]) -> dict[str, dict[str, str]]:
        """`{model: {effort: listed name}}`: `<model>-<effort suffix>` names of the listing."""
        variants: dict[str, dict[str, str]] = {}
        for name in models:
            for suffix, effort in cls.EFFORT_SUFFIXES.items():
                if name.endswith(f"-{suffix}") and len(name) > len(suffix) + 1:
                    variants.setdefault(name[:-len(suffix) - 1], {}).setdefault(effort, name)
                    break
        return variants

    def effort_model(self, model: str | None, effort: str) -> str:
        """The listed model name running `model` at `effort`."""
        if not model:
            raise ValueError("cursor: `effort` requires a `model` (sent as <model>-<effort>)")
        if self._listing is None:
            self._listing = self.list_models()
        if not self._listing:  # listing unavailable: Cursor's usual naming
            return f"{model}-{effort}"
        variants = self.effort_variants(self._listing).get(model, {})
        if effort in variants:
            return variants[effort]
        available = [e for e in self.effort_levels if e in variants]
        raise ValueError(
            f"cursor: model {model!r} has no {effort!r} effort " + (
                f"(available: {', '.join(available)})" if available else
                "(it has no effort variants: give a full model name of "
                "`cursor-agent --list-models` without effort)"))

    def parse_trace(self, stdout):
        return parse_cursor_stream(stdout, self.mcp_servers)

    def build_input(self, prompt, system_prompt):
        return f"{system_prompt}\n\n{prompt}" if system_prompt else prompt

    def mcp_config(self) -> dict:
        """`.cursor/mcp.json` content: Cursor knows remote servers by their `url` alone."""
        servers = {name: {k: v for k, v in s.items() if k != "type"} if "url" in s else s
                   for name, s in self.mcp_servers.items()}
        return {"mcpServers": servers}

    def cli_config(self) -> dict:
        """`.cursor/cli.json` content: allows the MCP servers' tools and, unless `auto-edit`,
        denies the shell and writes (the call runs with `--force`)."""
        deny = [] if "auto-edit" in self.flags else ["Shell(*)", "Write(**)"]
        return {"permissions": {"allow": [f"Mcp({name}:*)" for name in self.mcp_servers],
                                "deny": deny}}

    def mcp_args(self):
        if not self._workspace:
            return []
        force = [] if "auto-edit" in self.flags else ["--force"]  # auto-edit adds it
        return ["--workspace", self._workspace, "--approve-mcps", *force]

    def complete(self, prompt, system_prompt=None, model=None, effort=None, json_schema=None,
                 files=()):
        if not self.mcp_servers:
            return super().complete(prompt, system_prompt, model, effort, json_schema, files)
        with tempfile.TemporaryDirectory(prefix="metaagentic-cursor-") as tmp:
            folder = Path(tmp) / ".cursor"
            folder.mkdir()
            for file, content in (("mcp.json", self.mcp_config()), ("cli.json", self.cli_config())):
                (folder / file).write_text(json.dumps(content, indent=2), encoding="utf-8")
            self._workspace = tmp
            try:
                return super().complete(prompt, system_prompt, model, effort, json_schema, files)
            finally:
                self._workspace = None

    def list_models(self):
        """Models of `cursor-agent --list-models` (empty if the CLI is missing or fails)."""
        return self.run_list_models("--list-models")
