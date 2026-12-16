"""Log files of a run (`execute_workflow.py`): one folder per run holding `run.log`, every line
of the run, and one file per parallel_for_each element holding the lines of that element.

A run's folder is `<directory>/<workflow>-<YYYYmmdd-HHMMSS>` (`-2`, `-3`... when it exists).
Run `i` of a for-each step `each` logs its steps as `each[i]/step` (see `events.py`): its lines
also go to `each[i].log`; elements of a nested for-each go to subfolders following the scope,
`review/each[0].log`, `each[1]/inner[2].log` (whose lines are also in `each[1].log`).
Each line is prefixed with the time it was written."""
from __future__ import annotations

import datetime
import os
import re
import threading

from .events import SEPARATOR

RUN_FILE = "run.log"
_ELEMENT = re.compile(r".*\[\d+\]$")
_UNSAFE = re.compile(r"[^\w.\[\]-]")


def _safe(part: str) -> str:
    """A scope component usable as a file name on every OS."""
    part = _UNSAFE.sub("_", part) or "_"
    return "_" + part if part.strip(".") == "" else part


def element_scopes(step_id: str) -> list[str]:
    """The for-each elements a (prefixed) step id belongs to, outermost first:
    `each[1]/inner[2]/a` -> [`each[1]`, `each[1]/inner[2]`]."""
    parts = step_id.split(SEPARATOR)[:-1]
    return [SEPARATOR.join(parts[:i + 1]) for i, part in enumerate(parts)
            if _ELEMENT.match(part)]


def new_run_directory(directory: str, workflow_name: str, now=None) -> str:
    """Creates and returns the folder of a new run in `directory`."""
    stamp = (now or datetime.datetime.now()).strftime("%Y%m%d-%H%M%S")
    base = os.path.join(directory, f"{_safe(workflow_name)}-{stamp}")
    path, n = base, 1
    while True:
        try:
            os.makedirs(path)
            return path
        except FileExistsError:
            n += 1
            path = f"{base}-{n}"


class RunLog:
    """Writes the log lines of one run to its files. Thread safe: parallel runs never mix
    lines. Use as a context manager (or call `close`)."""

    def __init__(self, path: str, clock=None):
        self.path = path
        self._clock = clock or datetime.datetime.now
        self._lock = threading.Lock()
        self._files: dict[str, object] = {}

    def file_for(self, scope: str | None) -> str:
        """Path of the file of an element scope (`each[1]/inner[2]`), or of the run (None)."""
        if scope is None:
            return os.path.join(self.path, RUN_FILE)
        parts = [_safe(p) for p in scope.split(SEPARATOR)]
        return os.path.join(self.path, *parts[:-1], parts[-1] + ".log")

    def write(self, line: str, step_id: str | None = None) -> None:
        """Writes `line` to `run.log` and, when `step_id` runs in for-each elements, to the
        file of each of them."""
        stamped = f"{self._clock().strftime('%H:%M:%S')} {line}\n"
        scopes = [None] + (element_scopes(step_id) if step_id else [])
        with self._lock:
            for scope in scopes:
                f = self._open(scope)
                f.write(stamped)
                f.flush()

    def _open(self, scope):
        f = self._files.get(scope)
        if f is None:
            path = self.file_for(scope)
            os.makedirs(os.path.dirname(path), exist_ok=True)
            f = self._files[scope] = open(path, "a", encoding="utf-8")
        return f

    def close(self) -> None:
        with self._lock:
            for f in self._files.values():
                f.close()
            self._files.clear()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()
