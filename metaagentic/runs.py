"""Runs in progress, followed live by the designer.

A run logged to files (`run_log.py`) also writes, in its log folder:
- `run.json`: what the run is (`id`, `workflow` file, `name`, `definition`: the workflow as
  it was when the run started, `directory`, `input`, `pid`, `started`) and its `status`:
  `running`, then `done` (with `result`) or `failed` (with `error`), and `ended`;
- `events.jsonl`: one JSON object per run event, in order:
  `{"t", "event", "step", "label", "target"}`. `step` is prefixed for sub-workflows
  (`box/step`, `each[2]/step`, see `events.py`). For an `output` event, `target` is the
  data the step returned.

So that the designer finds the runs launched from any directory, each run also has an entry
in a registry: the file `<home>/runs/<id>.json`, which names its log folder. `<home>` is
`$METAAGENTIC_HOME`, by default `~/.metaagentic`.

A run whose status says `running` while its process is gone (it was killed) is reported as
`interrupted`. The entries of runs ended more than `KEEP_DAYS` days ago are removed from the
registry (their log folders stay).
"""
from __future__ import annotations

import datetime
import json
import os
import threading
import time
import uuid

from .json_files import read_json_file, to_json, write_json_file
from .processes import pid_alive
from .run_definition import expand

__all__ = ["DONE", "EVENTS_FILE", "FAILED", "INTERRUPTED", "KEEP_DAYS", "LiveRun",
           "RUNNING", "RUN_FILE", "expand", "forget", "home", "is_valid_run_id", "list_runs",
           "load", "load_folder", "pid_alive", "read_events", "registry", "summary", "write_json_file"]

RUN_FILE = "run.json"
EVENTS_FILE = "events.jsonl"
KEEP_DAYS = 7

RUNNING = "running"
DONE = "done"
FAILED = "failed"
INTERRUPTED = "interrupted"

REGISTRY_ENTRY_EXTENSION = ".json"
FIELDS_LEFT_OUT_OF_SUMMARY = ("definition", "input", "result")


def home() -> str:
    """The folder MetaAgentic keeps its own files in."""
    default_home = os.path.join(os.path.expanduser("~"), ".metaagentic")
    return os.environ.get("METAAGENTIC_HOME") or default_home


def registry() -> str:
    """The folder of the registry of runs."""
    return os.path.join(home(), "runs")


def _registry_entry_path(run_id: str) -> str:
    return os.path.join(registry(), run_id + REGISTRY_ENTRY_EXTENSION)


def _current_time_text() -> str:
    """Now, with the time zone, e.g. `2026-01-31T14:05:09+01:00`."""
    return datetime.datetime.now().astimezone().isoformat(timespec="seconds")


class LiveRun:
    """The live state of one run, written to its log folder `path` and added to the
    registry. Give `on_event` to `Workflow.run`, and call `finish` at the end. It can be
    used from several threads."""

    def __init__(self, path: str, workflow_file: str, definition: dict, input=None,
                 directory: str | None = None, run_id: str | None = None,
                 client: str | None = None, resumed_from: str | None = None):
        """`run_id`: the id of the run (chosen by the designer that launches it), else a
        new one. `client`: the client forced on every agentic step, if any.
        `resumed_from`: the id of the run this one resumes (`replay.py`), if any."""
        self.path = path
        folder_name = os.path.basename(path)
        self.id = run_id or f"{folder_name}-{uuid.uuid4().hex[:6]}"
        self._lock = threading.Lock()
        workflow_file_name = os.path.splitext(os.path.basename(workflow_file))[0]
        self.info = {
            "id": self.id,
            "workflow": os.path.abspath(workflow_file),
            "name": definition.get("name") or workflow_file_name,
            "definition": definition,
            "directory": os.path.abspath(directory or "."),
            "input": input,
            "log": os.path.abspath(path),
            "pid": os.getpid(),
            "started": _current_time_text(),
            "status": RUNNING,
        }
        if client:
            self.info["client"] = client
        if resumed_from:
            self.info["resumed_from"] = resumed_from
        self._events_file = open(os.path.join(path, EVENTS_FILE), "a", encoding="utf-8")
        self._write_run_file()
        try:
            os.makedirs(registry(), exist_ok=True)
            write_json_file(_registry_entry_path(self.id), {"log": self.info["log"]})
        except OSError:
            # The run goes on: the designer just will not list it.
            pass

    def _write_run_file(self) -> None:
        write_json_file(os.path.join(self.path, RUN_FILE), self.info)

    def on_event(self, event, step_id, label, target) -> None:
        """Adds one event of the run to `events.jsonl`."""
        line = to_json({"t": time.time(), "event": event, "step": step_id,
                        "label": label, "target": target})
        with self._lock:
            if not self._events_file.closed:
                self._events_file.write(line + "\n")
                self._events_file.flush()

    def finish(self, status: str, result=None, error: str | None = None,
               metrics: dict | None = None) -> None:
        """Writes how the run ended: its `status`, its `result` when it is done, its
        `error` if any, and what the whole run cost (`metrics`: `{"seconds", "usage"}`)."""
        with self._lock:
            self._events_file.close()
            self.info["status"] = status
            self.info["ended"] = _current_time_text()
            if metrics is not None:
                self.info["metrics"] = metrics
            if status == DONE:
                self.info["result"] = result
            if error is not None:
                self.info["error"] = error
            self._write_run_file()


def summary(info: dict) -> dict:
    """A run as it is listed: without its definition, its input and its result."""
    return {key: value for key, value in info.items()
            if key not in FIELDS_LEFT_OUT_OF_SUMMARY}


def is_valid_run_id(run_id: str) -> bool:
    """Whether `run_id` can be a run id: it must not be able to name a file outside the
    registry."""
    if not run_id:
        return False
    return os.sep not in run_id and "/" not in run_id and not run_id.startswith(".")


def load(run_id: str) -> dict | None:
    """The content of the `run.json` of a registered run, None if there is no such run.
    Its status is `interrupted` when it says `running` while its process is gone."""
    if not is_valid_run_id(run_id):
        return None
    registry_entry = read_json_file(_registry_entry_path(run_id))
    if not registry_entry or not isinstance(registry_entry.get("log"), str):
        return None
    return load_folder(registry_entry["log"])


def load_folder(log_folder: str) -> dict | None:
    """Like `load`, for the run whose log folder is `log_folder` (registered or not)."""
    info = read_json_file(os.path.join(log_folder, RUN_FILE))
    if not isinstance(info, dict):
        return None
    if info.get("status") == RUNNING and not pid_alive(info.get("pid")):
        info["status"] = INTERRUPTED
    return info


def _end_time(info: dict) -> datetime.datetime | None:
    """When a run ended, None if it has not ended (or the time cannot be read)."""
    if not info.get("ended"):
        return None
    try:
        return datetime.datetime.fromisoformat(info["ended"])
    except (TypeError, ValueError):
        return None


def list_runs() -> list[dict]:
    """The registered runs, newest first, each as its `summary`. Removes from the registry
    the runs whose log folder is gone and those ended more than `KEEP_DAYS` days ago."""
    try:
        entry_names = os.listdir(registry())
    except OSError:
        return []
    oldest_end_time_kept = (datetime.datetime.now().astimezone()
                            - datetime.timedelta(days=KEEP_DAYS))
    run_summaries = []
    for entry_name in entry_names:
        if not entry_name.endswith(REGISTRY_ENTRY_EXTENSION):
            continue
        run_id = entry_name[:-len(REGISTRY_ENTRY_EXTENSION)]
        info = load(run_id)
        end_time = _end_time(info) if info else None
        ended_too_long_ago = end_time is not None and end_time < oldest_end_time_kept
        if info is None or ended_too_long_ago:
            try:
                os.remove(os.path.join(registry(), entry_name))
            except OSError:
                pass
            continue
        run_summaries.append(summary(info))
    run_summaries.sort(key=_start_time_text, reverse=True)
    return run_summaries


def _start_time_text(run_summary: dict) -> str:
    return run_summary.get("started", "")


def forget(run_id: str) -> bool:
    """Removes a run from the registry (not its log folder). Returns whether there was
    such a run."""
    if load(run_id) is None:
        return False
    os.remove(_registry_entry_path(run_id))
    return True


def read_events(info: dict, since: int = 0) -> tuple[list[dict], int]:
    """Returns (the events of a run written after the first `since` bytes of its events
    file, the position to read from next time).

    Only whole lines are read: a line being written is left for the next call."""
    try:
        with open(os.path.join(info["log"], EVENTS_FILE), "rb") as events_file:
            events_file.seek(max(0, int(since)))
            new_bytes = events_file.read()
    except OSError:
        return [], since
    length_of_whole_lines = new_bytes.rfind(b"\n") + 1
    events = []
    for line in new_bytes[:length_of_whole_lines].splitlines():
        try:
            events.append(json.loads(line.decode("utf-8")))
        except ValueError:
            pass
    return events, since + length_of_whole_lines
