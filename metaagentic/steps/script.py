"""Step running a script."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
from typing import Callable

from ..ask_user import AskServer, Asker
from ..working_directory import current_working_directory
from .base import OUTPUT_KEY, Data, Step, StepError
from .python_prelude import CONTEXT_ENV, PYTHON_PRELUDE
from .registry import register_step
from .script_help import SCRIPT_HELP

__all__ = ["CONTEXT_ENV", "SCRIPT_HELP", "ScriptStep"]

# For each language, the command that runs a script given as its last argument.
INTERPRETER_COMMANDS = {
    "python": [sys.executable, "-c", PYTHON_PRELUDE],
    "bash": ["bash", "-c"],
    "sh": ["sh", "-c"],
    "powershell": ["powershell", "-NoProfile", "-Command"],
    "pwsh": ["pwsh", "-NoProfile", "-Command"],
}


@register_step
class ScriptStep(Step):
    """Runs the code of `script` with the interpreter of `language`.

    The script receives the step's input as JSON on its standard input. What it prints is
    the output: a JSON object is used as it is, anything else becomes `{"output": <text>}`.

    The step's context (what references read: `input`, `previous`, step outputs, `history`)
    is written to a JSON file named by the `METAAGENTIC_CONTEXT` environment variable. A
    Python script gets it as `context`, with some modules already imported (`SCRIPT_HELP`).

    While it runs, the script can ask the user questions with `ask_user`. `ask` replaces
    `input` to read the answers (for tests)."""
    kind = "script"

    def __init__(self, id: str, script: str, language: str = "python",
                 timeout: float | None = None, runner: Callable | None = None,
                 ask: Callable[[str], str] | None = None):
        super().__init__(id)
        if language not in INTERPRETER_COMMANDS:
            known_languages = ", ".join(sorted(INTERPRETER_COMMANDS))
            raise StepError(f"script step {id!r}: unknown language {language!r} "
                            f"(known: {known_languages})")
        self.script = script
        self.language = language
        self.timeout = timeout
        self._run_command = runner or subprocess.run
        self.asker = Asker(ask or input)

    def options(self) -> dict:
        fields = {"script": self.script, "language": self.language}
        if self.timeout is not None:
            fields["timeout"] = self.timeout
        return fields

    def run(self, input: Data, context: dict | None = None) -> Data:
        if context is None:
            context = {"input": input, "previous": input}
        command = INTERPRETER_COMMANDS[self.language] + [self.script]
        context_file_path = _write_context_file(context)
        try:
            with AskServer(self.asker) as ask_server:
                environment = dict(os.environ)
                environment[CONTEXT_ENV] = context_file_path
                environment.update(ask_server.env)
                process = self._run_command(
                    command, input=json.dumps(input), capture_output=True, text=True,
                    timeout=self.timeout, env=environment,
                    cwd=current_working_directory())
        except FileNotFoundError as error:
            raise StepError(
                f"script step {self.id!r}: interpreter not found: {command[0]}") from error
        except subprocess.TimeoutExpired as error:
            raise StepError(
                f"script step {self.id!r}: timed out after {self.timeout}s") from error
        finally:
            os.unlink(context_file_path)
        if process.returncode != 0:
            raise StepError(f"script step {self.id!r}: exit code {process.returncode}: "
                            f"{process.stderr.strip()}")
        return _output_of(process.stdout)


def _write_context_file(context: dict) -> str:
    """Writes `context` as JSON in a new temporary file and returns its path."""
    file_descriptor, path = tempfile.mkstemp(prefix="metaagentic-context-", suffix=".json")
    try:
        with os.fdopen(file_descriptor, "w", encoding="utf-8") as context_file:
            json.dump(context, context_file, ensure_ascii=False, default=str)
    except BaseException:
        os.unlink(path)
        raise
    return path


def _output_of(printed_text: str) -> Data:
    """The step output for what the script printed: its JSON object, else
    `{"output": <text>}`."""
    text = printed_text.strip()
    try:
        parsed_text = json.loads(text)
    except json.JSONDecodeError:
        parsed_text = None
    if isinstance(parsed_text, dict):
        return parsed_text
    return {OUTPUT_KEY: text}
