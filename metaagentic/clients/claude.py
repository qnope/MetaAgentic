from __future__ import annotations

import json

from .cli import CliClient


EFFORT_LEVELS = ("low", "medium", "high", "xhigh", "max")


class ClaudeClient(CliClient):
    """Harness: `claude -p` (Claude Code), prompt given on stdin."""

    name = "claude"
    default_executable = "claude"
    native_json_schema = True  # --json-schema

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
        return argv + self.extra_args
