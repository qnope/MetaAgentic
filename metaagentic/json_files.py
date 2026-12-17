"""Reads and writes small JSON files that another process may read at the same time."""
from __future__ import annotations

import json
import os
import threading
import time

# Indentation of the JSON written for people to read (log lines), rather than for programs.
READABLE_JSON_INDENT = 2
REPLACE_ATTEMPTS = 20
SECONDS_BETWEEN_REPLACE_ATTEMPTS = 0.05


def to_json(value) -> str:
    """`value` as JSON text. Values JSON does not know are written as their `str`."""
    return json.dumps(value, ensure_ascii=False, default=str)


def to_readable_json(value) -> str:
    """`value` as indented JSON text, over several lines, for people to read."""
    return json.dumps(value, ensure_ascii=False, default=str, indent=READABLE_JSON_INDENT)


def write_json_file(path: str, data: dict) -> None:
    """Writes `data` to `path` so that a reader never sees half a file: the JSON is written
    to a temporary file, which then replaces `path` in one operation."""
    temporary_path = f"{path}.{os.getpid()}.{threading.get_ident()}.tmp"
    with open(temporary_path, "w", encoding="utf-8") as temporary_file:
        temporary_file.write(to_json(data))
    # On Windows, replacing a file fails while a reader has it open: try again a few times.
    for attempt_number in range(1, REPLACE_ATTEMPTS + 1):
        try:
            os.replace(temporary_path, path)
            return
        except PermissionError:
            if attempt_number == REPLACE_ATTEMPTS:
                raise
            time.sleep(SECONDS_BETWEEN_REPLACE_ATTEMPTS)


def read_json_file(path: str) -> dict | None:
    """The JSON object written in `path`; None if the file cannot be read or holds
    something else."""
    try:
        with open(path, encoding="utf-8") as json_file:
            data = json.load(json_file)
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None
