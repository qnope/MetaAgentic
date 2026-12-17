"""Client of the Cursor CLI: `cursor-agent -p`."""
from __future__ import annotations

import json
import tempfile
from pathlib import Path

from .cli import CliClient, PerThread
from .tool_calls import parse_cursor_stream

AUTO_EDIT = "auto-edit"


class CursorClient(CliClient):
    """Harness: `cursor-agent -p` (Cursor CLI).

    System prompt: there is no option for it, so it is put before the prompt.

    Trust: every call gets `--trust`. Print mode cannot show the "Workspace Trust Required"
    question and exits on an untrusted folder (e.g. a workflow run with `--directory`).

    Effort: it is part of the model name. Cursor lists one model per effort
    (`claude-opus-5-5-high`, `gpt-5.5-extra-high`...), so `model` + `effort` are sent as
    the listed name `--model <model>-<effort>` (`xhigh` is also found as `extra-high`). A
    model without such a name in the list is refused, with the efforts it has.

    MCP: the CLI has no option taking an MCP config, it reads `.cursor/mcp.json` from its
    workspace. With `mcp_servers`, each call therefore runs in a temporary workspace
    holding only that file (`--workspace <tmp> --approve-mcps`): the agent then works on
    that empty folder, not on the current directory.

    MCP permissions: `--approve-mcps` only allows loading the servers, and print mode
    rejects every tool call that needs an approval. The workspace's `.cursor/cli.json`
    allows `Mcp(<server>:*)`, but Cursor ignores that file on accounts whose team manages
    MCP (Enterprise). So the call also gets `--force`, and `cli.json` denies the shell and
    file writes (`Shell(*)`, `Write(**)`), which `--force` keeps refusing. With the
    `auto-edit` flag they are not denied.
    """

    name = "cursor"
    # Cursor has no "edits only" level: `--force` also lets the agent run shell commands.
    FLAGS = {AUTO_EDIT: ["--force"]}
    default_executable = "cursor-agent"
    supports_mcp = True
    effort_levels = ("none", "low", "medium", "high", "xhigh", "max")
    # End of a model name -> its effort. `extra-high` is before `high`, so that a name
    # ending with `-extra-high` is not read as `-high`.
    EFFORT_SUFFIXES = {"extra-high": "xhigh", "xhigh": "xhigh", "medium": "medium",
                       "none": "none", "high": "high", "low": "low", "max": "max"}
    effort_requires_model = True
    trace_args = ["--output-format", "stream-json"]
    # Temporary workspace of the call in progress (None outside a call with MCP servers).
    _workspace = PerThread()
    # The models `cursor-agent` lists, read the first time they are needed.
    _listed_models: list[str] | None = None

    def build_command(self, system_prompt, model, effort, json_schema=None):
        command = [self.executable, "-p", "--trust"]
        if effort:
            model = self.effort_model(model, effort)
        if model:
            command += ["--model", model]
        return command + self.mcp_args() + self.flag_args() + self.extra_args

    @classmethod
    def effort_variants(cls, models: list[str]) -> dict[str, dict[str, str]]:
        """`{model: {effort: name in the list}}`, from the names of the list written
        `<model>-<effort suffix>`."""
        names_by_model_and_effort: dict[str, dict[str, str]] = {}
        for listed_name in models:
            for suffix, effort in cls.EFFORT_SUFFIXES.items():
                ending = f"-{suffix}"
                if listed_name.endswith(ending) and len(listed_name) > len(ending):
                    model = listed_name[:-len(ending)]
                    names_by_effort = names_by_model_and_effort.setdefault(model, {})
                    names_by_effort.setdefault(effort, listed_name)
                    break
        return names_by_model_and_effort

    def effort_model(self, model: str | None, effort: str) -> str:
        """The name in Cursor's list that runs `model` at `effort`."""
        if not model:
            raise ValueError("cursor: `effort` requires a `model` (sent as <model>-<effort>)")
        if self._listed_models is None:
            self._listed_models = self.list_models()
        if not self._listed_models:
            # The list could not be read: Cursor's usual naming is used.
            return f"{model}-{effort}"
        names_by_effort = self.effort_variants(self._listed_models).get(model, {})
        if effort in names_by_effort:
            return names_by_effort[effort]
        available_efforts = [level for level in self.effort_levels if level in names_by_effort]
        if available_efforts:
            hint = f"(available: {', '.join(available_efforts)})"
        else:
            hint = ("(it has no effort variants: give a full model name of "
                    "`cursor-agent --list-models` without effort)")
        raise ValueError(f"cursor: model {model!r} has no {effort!r} effort {hint}")

    def parse_trace(self, stdout):
        return parse_cursor_stream(stdout, self.mcp_servers)

    def build_input(self, prompt, system_prompt):
        if system_prompt:
            return f"{system_prompt}\n\n{prompt}"
        return prompt

    def mcp_config(self) -> dict:
        """Content of `.cursor/mcp.json`. Cursor knows a remote server by its `url` alone,
        so the `type` of those is left out."""
        servers = {}
        for server_name, server in self.mcp_servers.items():
            if "url" in server:
                server = {key: value for key, value in server.items() if key != "type"}
            servers[server_name] = server
        return {"mcpServers": servers}

    def cli_config(self) -> dict:
        """Content of `.cursor/cli.json`: allows the tools of the MCP servers and, without
        the `auto-edit` flag, denies the shell and file writes (the call runs with
        `--force`)."""
        allowed = [f"Mcp({server_name}:*)" for server_name in self.mcp_servers]
        denied = [] if AUTO_EDIT in self.flags else ["Shell(*)", "Write(**)"]
        return {"permissions": {"allow": allowed, "deny": denied}}

    def mcp_args(self):
        if not self._workspace:
            return []
        arguments = ["--workspace", self._workspace, "--approve-mcps"]
        if AUTO_EDIT not in self.flags:
            # With `auto-edit`, `flag_args` already adds `--force`.
            arguments.append("--force")
        return arguments

    def complete(self, prompt, system_prompt=None, model=None, effort=None, json_schema=None,
                 files=()):
        if not self.mcp_servers:
            return super().complete(prompt, system_prompt, model, effort, json_schema, files)
        with tempfile.TemporaryDirectory(prefix="metaagentic-cursor-") as workspace:
            config_folder = Path(workspace) / ".cursor"
            config_folder.mkdir()
            _write_json(config_folder / "mcp.json", self.mcp_config())
            _write_json(config_folder / "cli.json", self.cli_config())
            self._workspace = workspace
            try:
                return super().complete(prompt, system_prompt, model, effort, json_schema, files)
            finally:
                self._workspace = None

    def list_models(self):
        """The models of `cursor-agent --list-models` (empty if the CLI is missing or
        fails)."""
        return self.run_list_models("--list-models")


def _write_json(path: Path, content: dict) -> None:
    path.write_text(json.dumps(content, indent=2), encoding="utf-8")
