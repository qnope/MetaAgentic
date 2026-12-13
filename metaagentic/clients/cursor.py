from __future__ import annotations

from .cli import CliClient


class CursorClient(CliClient):
    """Harness: `cursor-agent -p`.

    No system-prompt flag: it is prepended to the prompt.
    Flags: `auto-edit` -> `--force`.
    Effort is part of the model name: `--model model[effort]`.
    """

    name = "cursor"
    # Cursor has no "edits only" level: `--force` also lets the agent run shell commands.
    FLAGS = {"auto-edit": ["--force"]}
    default_executable = "cursor-agent"

    def build_command(self, system_prompt, model, effort, json_schema=None):
        argv = [self.executable, "-p"]
        if effort:
            if not model:
                raise ValueError("cursor: `effort` requires a `model` (sent as model[effort])")
            model = f"{model}[{effort}]"
        if model:
            argv += ["--model", model]
        return argv + self.flag_args() + self.extra_args

    def build_input(self, prompt, system_prompt):
        return f"{system_prompt}\n\n{prompt}" if system_prompt else prompt
