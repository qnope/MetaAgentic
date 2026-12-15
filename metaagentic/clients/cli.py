"""Shared base for harnesses driven through a command-line executable."""
from __future__ import annotations

import json
import re
import shutil
import subprocess
from abc import abstractmethod
from typing import Callable, Sequence

from .base import Client, ClientError

# (argv, stdin_text, timeout) -> CompletedProcess
Runner = Callable[..., "subprocess.CompletedProcess[str]"]


_ANSI = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")
_MODEL_ID = re.compile(r"^[a-z0-9][\w.:/\[\]-]*$")


def parse_model_list(text: str) -> list[str]:
    """Model ids of a CLI's model listing: the first word of each line that looks like one."""
    models = []
    for line in _ANSI.sub("", text).splitlines():
        token = line.strip().lstrip("-*• ").split(" ", 1)[0].rstrip(":,")
        if _MODEL_ID.match(token) and token not in models:
            models.append(token)
    return models


# Characters cmd.exe interprets in the arguments of a batch file (.cmd/.bat) it runs.
_BATCH_UNSAFE = re.compile(r'[\r\n"%!&|<>^]')


def resolve_command(argv: Sequence[str], which: Callable[[str], str | None] = shutil.which
                    ) -> list[str]:
    """`argv` with its executable looked up on PATH, so that a wrapper such as
    `cursor-agent.cmd` is found on Windows (PATHEXT), not only an `.exe`.

    A batch file runs through cmd.exe, which would rewrite or cut some arguments
    (newlines, quotes, `%`, `&`...): those are refused with a clear error.
    """
    path = which(argv[0])
    if path is None:
        return list(argv)  # left to subprocess: FileNotFoundError
    if path.lower().endswith((".cmd", ".bat")):
        unsafe = [a for a in argv[1:] if _BATCH_UNSAFE.search(a)]
        if unsafe:
            raise ClientError(
                f"{path} is a batch file: cmd.exe cannot pass arguments holding newlines, "
                f"quotes or {'%!&|<>^'} unchanged ({unsafe[0][:60]!r}); install the "
                f"harness as an executable or pass `executable` pointing to one")
    return [path, *argv[1:]]


def _default_runner(argv, input=None, timeout=None):
    # Harnesses speak UTF-8 on every OS: without an explicit encoding Python would use
    # the locale's (cp1252 on Windows), garbling accents both ways ("Ã©" for "é").
    return subprocess.run(
        resolve_command(argv), input=input, capture_output=True, text=True,
        encoding="utf-8", errors="replace", timeout=timeout
    )


class CliClient(Client):
    """Runs an external CLI. Subclasses only build the command line.

    Harnesses with native structured output set `native_json_schema = True` and
    receive the schema through their own option (see `build_command`). Others get
    it appended to the prompt. Validation and retries live in `Client.run`.
    """

    #: Executable run when none is given.
    default_executable: str = ""
    native_json_schema = False
    #: Whether `mcp_servers` can be passed to this harness (see `mcp_args`).
    supports_mcp = False
    #: Harness-independent flags (e.g. "auto-edit") -> this harness's command-line args.
    FLAGS: dict[str, list[str]] = {}

    def __init__(self, executable: str | None = None, model: str | None = None,
                 effort: str | None = None, timeout: float | None = None,
                 runner: Runner | None = None, extra_args: Sequence[str] = (),
                 max_attempts: int = 3, flags: Sequence[str] = (),
                 mcp_servers: dict[str, dict] | None = None):
        self.executable = executable or self.default_executable
        self.model = model
        self.effort = effort
        self.validate_effort(effort)
        unknown = [f for f in flags if f not in self.FLAGS]
        if unknown:
            raise ValueError(f"{self.name}: unknown flags {unknown} "
                             f"(supported: {', '.join(self.FLAGS) or 'none'})")
        self.flags = list(flags)
        #: MCP servers the harness may use: {name: {"command", "args", "env"}}.
        self.mcp_servers = dict(mcp_servers or {})
        if self.mcp_servers and not self.supports_mcp:
            raise ValueError(f"{self.name}: `mcp_servers` is not supported")
        self.timeout = timeout
        self.max_attempts = max_attempts
        self.extra_args = list(extra_args)
        self._runner = runner or _default_runner

    def validate_effort(self, effort: str | None) -> None:
        """Hook: raise ValueError if this harness cannot honour `effort`."""

    @abstractmethod
    def build_command(self, system_prompt: str | None, model: str | None,
                      effort: str | None,
                      json_schema: dict | None = None) -> list[str]:
        """Return argv; the prompt is sent on stdin."""

    def mcp_args(self) -> list[str]:
        """Args giving `mcp_servers` to the harness (and allowing their tools)."""
        return []

    def run_list_models(self, *args: str) -> list[str]:
        """Models printed by `<executable> *args` (empty if the CLI is missing or fails)."""
        try:
            proc = self._runner([self.executable, *args], input=None, timeout=30)
        except (OSError, subprocess.TimeoutExpired):
            return []
        return parse_model_list(proc.stdout) if proc.returncode == 0 else []

    def flag_args(self) -> list[str]:
        return [a for f in self.flags for a in self.FLAGS[f]]

    def build_input(self, prompt: str, system_prompt: str | None) -> str:
        return prompt

    def complete(self, prompt: str, system_prompt: str | None = None,
                 model: str | None = None, effort: str | None = None,
                 json_schema: dict | None = None) -> str:
        model = model or self.model
        effort = effort or self.effort
        self.validate_effort(effort)
        if json_schema and not self.native_json_schema:
            # No native option: the harness can only learn the schema from the prompt.
            prompt = (f"{prompt}\n\nAnswer with JSON only (no prose, no code fence) "
                      f"matching this JSON Schema:\n{json.dumps(json_schema)}")
        argv = self.build_command(system_prompt, model, effort, json_schema)
        try:
            proc = self._runner(argv, input=self.build_input(prompt, system_prompt),
                                timeout=self.timeout)
        except FileNotFoundError as e:
            raise ClientError(f"{self.name}: executable not found: {argv[0]}") from e
        except subprocess.TimeoutExpired as e:
            raise ClientError(f"{self.name}: timed out after {self.timeout}s") from e
        if proc.returncode != 0:
            raise ClientError(
                f"{self.name}: exit code {proc.returncode}: {proc.stderr.strip()}")
        return proc.stdout.strip()
