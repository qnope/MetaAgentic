"""Shared base of the clients whose harness is a command-line program."""
from __future__ import annotations

import json
import subprocess
from abc import abstractmethod
from typing import Sequence

from .base import Client, ClientError
from .command_runner import Runner, resolve_command, run_command
from .model_listing import parse_model_list
from .per_thread import PerThread
from .tool_calls import ToolCall, ToolCallback, parse_messages_stream
from .usage import read_usage, report_usage

__all__ = ["CliClient", "PerThread", "Runner", "parse_model_list", "resolve_command",
           "run_command"]

SECONDS_TO_LIST_MODELS = 30
LENGTH_OF_ERROR_SHOWN = 1000


class CliClient(Client):
    """Runs an external command-line program. Subclasses only build the command line.

    The prompt is sent on the standard input of the program. Checking the answer and
    trying again live in `Client.run`."""

    # Program run when no `executable` is given.
    default_executable: str = ""
    # Whether the harness has its own option taking a JSON schema (see `build_command`).
    # When it has none, the schema is added to the prompt.
    native_json_schema = False
    # Whether `mcp_servers` can be given to this harness (see `mcp_args`).
    supports_mcp = False
    # Flag names shared by all harnesses (e.g. "auto-edit") -> the arguments of this one.
    FLAGS: dict[str, list[str]] = {}
    # Arguments making the harness print JSON events (read by `parse_trace`): they tell its
    # answer, its tool calls and its usage (tokens, cost). Empty: the harness prints only
    # its answer.
    trace_args: list[str] = []

    def __init__(self, executable: str | None = None, model: str | None = None,
                 effort: str | None = None, timeout: float | None = None,
                 runner: Runner | None = None, extra_args: Sequence[str] = (),
                 max_attempts: int = 3, flags: Sequence[str] = (),
                 mcp_servers: dict[str, dict] | None = None,
                 on_tool_call: ToolCallback | None = None):
        self.executable = executable or self.default_executable
        self.model = model
        self.effort = effort
        self.validate_effort(effort)
        unknown_flags = [flag for flag in flags if flag not in self.FLAGS]
        if unknown_flags:
            supported_flags = ", ".join(self.FLAGS) or "none"
            raise ValueError(f"{self.name}: unknown flags {unknown_flags} "
                             f"(supported: {supported_flags})")
        self.flags = list(flags)
        # MCP servers the harness may use: {name: {"command", "args", "env"}} or
        # {name: {"type": "http", "url"}}.
        self.mcp_servers = dict(mcp_servers or {})
        if self.mcp_servers and not self.supports_mcp:
            raise ValueError(f"{self.name}: `mcp_servers` is not supported")
        self.timeout = timeout
        self.max_attempts = max_attempts
        self.extra_args = list(extra_args)
        self._run_command = runner or run_command
        self.on_tool_call = on_tool_call

    # ---- What subclasses define or replace

    def validate_effort(self, effort: str | None) -> None:
        """Raises ValueError if this harness does not know the effort level `effort`."""

    @abstractmethod
    def build_command(self, system_prompt: str | None, model: str | None,
                      effort: str | None,
                      json_schema: dict | None = None) -> list[str]:
        """Returns the command line: the program followed by its arguments."""

    def mcp_args(self) -> list[str]:
        """Arguments giving `mcp_servers` to the harness and allowing their tools."""
        return []

    def parse_trace(self, stdout: str) -> tuple[str, list[ToolCall]] | None:
        """(answer, tool calls) read from the JSON events the harness printed; None when
        `stdout` is not in that format."""
        return parse_messages_stream(stdout, self.mcp_servers)

    def file_args(self, files: Sequence[str]) -> list[str]:
        """Arguments letting the harness read `files`, which may be outside its working
        directory. By default none: the paths are in the prompt."""
        return []

    def build_input(self, prompt: str, system_prompt: str | None) -> str:
        """The text sent on the standard input of the harness."""
        return prompt

    # ---- What subclasses use

    def run_list_models(self, *arguments: str) -> list[str]:
        """The models printed by `<executable> <arguments>` (an empty list if the program
        is missing or fails)."""
        try:
            process = self._run_command([self.executable, *arguments], input=None,
                                        timeout=SECONDS_TO_LIST_MODELS)
        except (OSError, subprocess.TimeoutExpired):
            return []
        if process.returncode != 0:
            return []
        return parse_model_list(process.stdout)

    @property
    def tracing(self) -> bool:
        """Whether the harness prints JSON events (`trace_args`), telling its tool calls
        and its usage."""
        return bool(self.trace_args)

    def output_args(self) -> list[str]:
        """Arguments choosing the output format: `trace_args` when tracing."""
        return list(self.trace_args) if self.tracing else []

    def flag_args(self) -> list[str]:
        """The arguments of this harness for the `flags` given to the client."""
        arguments = []
        for flag in self.flags:
            arguments.extend(self.FLAGS[flag])
        return arguments

    # ---- Calling the harness

    def complete(self, prompt: str, system_prompt: str | None = None,
                 model: str | None = None, effort: str | None = None,
                 json_schema: dict | None = None, files: Sequence[str] = ()) -> str:
        model = model or self.model
        effort = effort or self.effort
        self.validate_effort(effort)
        if json_schema and not self.native_json_schema:
            prompt = (f"{prompt}\n\nAnswer with JSON only (no prose, no code fence) "
                      f"matching this JSON Schema:\n{json.dumps(json_schema)}")
        command = (self.build_command(system_prompt, model, effort, json_schema)
                   + self.file_args(files) + self.output_args())
        try:
            process = self._run_command(
                command, input=self.build_input(prompt, system_prompt), timeout=self.timeout)
        except FileNotFoundError as error:
            raise ClientError(f"{self.name}: executable not found: {command[0]}") from error
        except subprocess.TimeoutExpired as error:
            raise ClientError(f"{self.name}: timed out after {self.timeout}s") from error

        answer_and_tool_calls = self.parse_trace(process.stdout) if self.tracing else None
        self._report_usage_of(process.stdout)
        if process.returncode != 0:
            error_text = _error_text(process, answer_and_tool_calls)
            raise ClientError(f"{self.name}: exit code {process.returncode}: {error_text}")
        if answer_and_tool_calls is None:
            return process.stdout.strip()
        answer, tool_calls = answer_and_tool_calls
        if self.on_tool_call:
            for tool_call in tool_calls:
                self.on_tool_call(tool_call)
        return answer.strip()

    def _report_usage_of(self, stdout: str) -> None:
        """Tells the current meter (`usage.measure`) what the call cost, when the harness
        printed it. A failed call is counted too: its tokens were spent."""
        if not self.tracing:
            return
        usage = read_usage(stdout)
        if usage is not None:
            report_usage(usage)


def _error_text(process, answer_and_tool_calls) -> str:
    """What to show for a failed call: what the harness wrote on its error output, else
    the answer read from its JSON events, else the end of what it printed (some harnesses
    report their errors there)."""
    error_output = process.stderr.strip()
    if error_output:
        return error_output
    if answer_and_tool_calls:
        answer = answer_and_tool_calls[0].strip()
        if answer:
            return answer
    return process.stdout.strip()[-LENGTH_OF_ERROR_SHOWN:]
