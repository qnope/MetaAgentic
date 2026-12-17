"""Log files of a run.

Each run has its own folder, `<directory>/<workflow>-<YYYYmmdd-HHMMSS>` (followed by `-2`,
`-3`... when the folder exists). It holds `run.log`, with every line of the run, and one
file per parallel_for_each element, with the lines of that element only.

Run number `i` of a for-each step `each` logs its steps as `each[i]/step` (see
`events.py`): its lines also go to `each[i].log`. The elements of a nested for-each go to
subfolders: `review/each[0].log`, `each[1]/inner[2].log` (whose lines are also in
`each[1].log`).

Each line starts with the time it was written. A line holding indented JSON spans several
lines of text: the next ones start with spaces instead of the time, so that the JSON stays
aligned under the first one.
"""
from __future__ import annotations

import datetime
import os
import re
import threading

from .events import SEPARATOR

RUN_FILE = "run.log"
TIME_FORMAT = "%H:%M:%S"
LOG_EXTENSION = ".log"
# The name of a for-each element ends with its number between brackets: `each[2]`.
_ELEMENT_NAME = re.compile(r".*\[\d+\]$")
_CHARACTER_UNSAFE_IN_FILE_NAME = re.compile(r"[^\w.\[\]-]")


def safe_file_name(name: str) -> str:
    """`name` made usable as a file name on every system."""
    safe_name = _CHARACTER_UNSAFE_IN_FILE_NAME.sub("_", name) or "_"
    is_only_dots = safe_name.strip(".") == ""
    return "_" + safe_name if is_only_dots else safe_name


def element_scopes(step_id: str) -> list[str]:
    """The for-each elements a prefixed step id runs in, outermost first:
    `each[1]/inner[2]/a` -> [`each[1]`, `each[1]/inner[2]`]."""
    names_before_the_step = step_id.split(SEPARATOR)[:-1]
    scopes = []
    for position, name in enumerate(names_before_the_step):
        if _ELEMENT_NAME.match(name):
            scopes.append(SEPARATOR.join(names_before_the_step[:position + 1]))
    return scopes


def with_time(line: str, time_text: str) -> str:
    """`line` preceded by the time, ending with a newline. When `line` spans several lines
    of text, the next ones are indented as much as the time instead."""
    first_line, *next_lines = line.split("\n")
    indentation = " " * (len(time_text) + 1)
    text = f"{time_text} {first_line}\n"
    for next_line in next_lines:
        text += f"{indentation}{next_line}\n"
    return text


def new_run_directory(directory: str, workflow_name: str, now=None) -> str:
    """Creates the folder of a new run in `directory` and returns its path."""
    start_time = now or datetime.datetime.now()
    time_text = start_time.strftime("%Y%m%d-%H%M%S")
    first_choice = os.path.join(directory, f"{safe_file_name(workflow_name)}-{time_text}")
    path = first_choice
    number = 1
    while True:
        try:
            os.makedirs(path)
            return path
        except FileExistsError:
            number += 1
            path = f"{first_choice}-{number}"


class RunLog:
    """Writes the log lines of one run to its files. It can be used from several threads:
    the lines of parallel runs are never mixed. Use it with `with`, or call `close`."""

    def __init__(self, path: str, clock=None):
        self.path = path
        self._current_time = clock or datetime.datetime.now
        self._lock = threading.Lock()
        # The open files, by element scope (None: `run.log`).
        self._open_files: dict[str | None, object] = {}

    def file_for(self, scope: str | None) -> str:
        """The path of the file of a for-each element (`each[1]/inner[2]`), or of
        `run.log` (None)."""
        if scope is None:
            return os.path.join(self.path, RUN_FILE)
        safe_names = [safe_file_name(name) for name in scope.split(SEPARATOR)]
        folders = safe_names[:-1]
        file_name = safe_names[-1] + LOG_EXTENSION
        return os.path.join(self.path, *folders, file_name)

    def write(self, line: str, step_id: str | None = None) -> None:
        """Writes `line` to `run.log` and, when `step_id` runs in for-each elements, to the
        file of each of those elements."""
        time_text = self._current_time().strftime(TIME_FORMAT)
        line_with_time = with_time(line, time_text)
        scopes: list[str | None] = [None]
        if step_id:
            scopes.extend(element_scopes(step_id))
        with self._lock:
            for scope in scopes:
                log_file = self._open_file(scope)
                log_file.write(line_with_time)
                log_file.flush()

    def _open_file(self, scope: str | None):
        """The file of `scope`, opened the first time it is needed."""
        if scope not in self._open_files:
            path = self.file_for(scope)
            os.makedirs(os.path.dirname(path), exist_ok=True)
            self._open_files[scope] = open(path, "a", encoding="utf-8")
        return self._open_files[scope]

    def close(self) -> None:
        with self._lock:
            for log_file in self._open_files.values():
                log_file.close()
            self._open_files.clear()

    def __enter__(self):
        return self

    def __exit__(self, *exception_details):
        self.close()
