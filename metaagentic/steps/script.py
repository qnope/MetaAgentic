"""Step running a script."""
from __future__ import annotations

import subprocess
import sys
from typing import Callable

from .base import Step, StepError
from .registry import register_step


def _interpreters() -> dict[str, list[str]]:
    return {
        "python": [sys.executable, "-c"],
        "bash": ["bash", "-c"],
        "sh": ["sh", "-c"],
        "powershell": ["powershell", "-NoProfile", "-Command"],
        "pwsh": ["pwsh", "-NoProfile", "-Command"],
    }


@register_step
class ScriptStep(Step):
    """Runs inline script code; the input goes to stdin, stdout is the output."""
    kind = "script"

    def __init__(self, id: str, script: str, language: str = "python",
                 timeout: float | None = None, runner: Callable | None = None):
        super().__init__(id)
        if language not in _interpreters():
            raise StepError(f"script step {id!r}: unknown language {language!r} "
                            f"(known: {', '.join(sorted(_interpreters()))})")
        self.script, self.language, self.timeout = script, language, timeout
        self._runner = runner or subprocess.run

    def run(self, input: str) -> str:
        argv = _interpreters()[self.language] + [self.script]
        try:
            proc = self._runner(argv, input=input, capture_output=True, text=True,
                                timeout=self.timeout)
        except FileNotFoundError as e:
            raise StepError(f"script step {self.id!r}: interpreter not found: {argv[0]}") from e
        except subprocess.TimeoutExpired as e:
            raise StepError(f"script step {self.id!r}: timed out after {self.timeout}s") from e
        if proc.returncode != 0:
            raise StepError(f"script step {self.id!r}: exit code {proc.returncode}: "
                            f"{proc.stderr.strip()}")
        return proc.stdout.strip()
