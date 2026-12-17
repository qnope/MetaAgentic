"""Runs in progress, followed live by the designer (`execute_workflow.py` -> `ui/server.py`).

A run logged to files (`run_log.py`) also writes, in its log folder:
- `run.json`: what the run is (`id`, `workflow` file, `name`, `definition`: the workflow as it
  was when the run started, its sub-workflow files put inline (`expand`), `directory`, `input`, `pid`, `started`) and its `status`: `running`,
  then `done` (with `result`) or `failed` (with `error`), and `ended`;
- `events.jsonl`: one JSON object per run event (`Workflow.run`'s `on_event`), in order:
  `{"t", "event", "step", "label", "target"}`; `step` is prefixed for sub-workflows
  (`box/step`, `each[2]/step`, see `events.py`); for an `output` event, `target` is the data
  the step returned.

So that the designer finds runs launched from any directory, each run also gets an entry in a
registry: `<home>/runs/<id>.json` pointing to its log folder, where `<home>` is
`$METAAGENTIC_HOME`, default `~/.metaagentic`. A run whose process is gone while its status
says `running` (killed) is reported `interrupted`. Entries of runs ended more than
`KEEP_DAYS` days ago are dropped from the registry (their log folders stay)."""
from __future__ import annotations

import datetime
import json
import os
import sys
import threading
import time
import uuid

RUN_FILE = "run.json"
EVENTS_FILE = "events.jsonl"
KEEP_DAYS = 7
RUNNING, DONE, FAILED, INTERRUPTED = "running", "done", "failed", "interrupted"


def home() -> str:
    return os.environ.get("METAAGENTIC_HOME") or os.path.join(os.path.expanduser("~"), ".metaagentic")


def registry() -> str:
    """Folder of the registry of runs."""
    return os.path.join(home(), "runs")


def _now() -> str:
    return datetime.datetime.now().astimezone().isoformat(timespec="seconds")


def _to_json(value) -> str:
    return json.dumps(value, ensure_ascii=False, default=str)


def _write_json(path: str, data: dict) -> None:
    """Writes `path` atomically (a reader never sees half a file)."""
    tmp = f"{path}.{os.getpid()}.{threading.get_ident()}.tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(_to_json(data))
    for attempt in range(20):  # Windows: replacing fails while a reader has the file open
        try:
            os.replace(tmp, path)
            return
        except PermissionError:
            if attempt == 19:
                raise
            time.sleep(0.05)


def _read_json(path: str) -> dict | None:
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else None
    except (OSError, ValueError):
        return None


def expand(definition: dict, source: str | os.PathLike | None, _stack: tuple = ()) -> dict:
    """A copy of a workflow definition where the sub-workflows loaded from files (`path` of
    a workflow step or of a parallel_for_each) are put inline, under `workflow`, with the
    resolved `file`, so that the live view draws their steps like a box's. Relative paths are
    relative to the directory of `source`, the file holding the definition (as at run time).
    A file that cannot be loaded, or a reference cycle, is left as is with `file_error`."""
    from .workflow import Workflow  # circular import
    out = dict(definition)
    steps = []
    for step in definition.get("steps", []):
        step = dict(step)
        inner = step.get("workflow")
        if isinstance(inner, dict):
            step["workflow"] = expand(inner, source, _stack)
        elif step.get("path") and step.get("kind") in ("workflow", "parallel_for_each"):
            path = os.path.expanduser(step["path"])
            if not os.path.isabs(path):
                path = os.path.join(os.path.dirname(os.path.abspath(source)) if source
                                    else os.getcwd(), path)
            path = os.path.normpath(path)
            step["file"] = path
            if path in _stack:
                step["file_error"] = "reference cycle"
            else:
                try:
                    step["workflow"] = expand(Workflow.load(path).to_dict(), path, _stack + (path,))
                except Exception as e:  # shown in the live view; the run reports it too
                    step["file_error"] = str(e)
        steps.append(step)
    out["steps"] = steps
    return out


def pid_alive(pid) -> bool:
    """Whether process `pid` still runs."""
    if not isinstance(pid, int) or pid <= 0:
        return False
    if sys.platform == "win32":  # os.kill would end the process there
        import ctypes
        kernel = ctypes.windll.kernel32
        handle = kernel.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
        if not handle:
            return False
        try:
            code = ctypes.c_ulong()
            return bool(kernel.GetExitCodeProcess(handle, ctypes.byref(code))) and code.value == 259
        finally:
            kernel.CloseHandle(handle)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False
    return True


class LiveRun:
    """The live state of one run, written to its log folder `path` and registered. Thread safe.
    `on_event` is a `Workflow.run` event sink; call `finish` at the end."""

    def __init__(self, path: str, workflow_file: str, definition: dict, input=None,
                 directory: str | None = None):
        self.path = path
        self.id = f"{os.path.basename(path)}-{uuid.uuid4().hex[:6]}"
        self._lock = threading.Lock()
        self.info = {
            "id": self.id, "workflow": os.path.abspath(workflow_file),
            "name": definition.get("name") or os.path.splitext(os.path.basename(workflow_file))[0],
            "definition": definition, "directory": os.path.abspath(directory or "."),
            "input": input, "log": os.path.abspath(path), "pid": os.getpid(),
            "started": _now(), "status": RUNNING}
        self._events = open(os.path.join(path, EVENTS_FILE), "a", encoding="utf-8")
        _write_json(os.path.join(path, RUN_FILE), self.info)
        try:
            os.makedirs(registry(), exist_ok=True)
            _write_json(os.path.join(registry(), self.id + ".json"), {"log": self.info["log"]})
        except OSError:  # the run goes on, the designer just won't list it
            pass

    def on_event(self, event, step_id, label, target) -> None:
        line = _to_json({"t": time.time(), "event": event, "step": step_id,
                         "label": label, "target": target})
        with self._lock:
            if not self._events.closed:
                self._events.write(line + "\n")
                self._events.flush()

    def finish(self, status: str, result=None, error: str | None = None) -> None:
        with self._lock:
            self._events.close()
            self.info.update(status=status, ended=_now())
            if status == DONE:
                self.info["result"] = result
            if error is not None:
                self.info["error"] = error
            _write_json(os.path.join(self.path, RUN_FILE), self.info)


def summary(info: dict) -> dict:
    """A run as listed (without its definition, input or result)."""
    return {k: v for k, v in info.items() if k not in ("definition", "input", "result")}


def load(run_id: str) -> dict | None:
    """The `run.json` of a registered run (status `interrupted` if its process is gone)."""
    if not run_id or os.sep in run_id or "/" in run_id or run_id.startswith("."):
        return None
    entry = _read_json(os.path.join(registry(), run_id + ".json"))
    if not entry or not isinstance(entry.get("log"), str):
        return None
    info = _read_json(os.path.join(entry["log"], RUN_FILE))
    if info is None:
        return None
    if info.get("status") == RUNNING and not pid_alive(info.get("pid")):
        info["status"] = INTERRUPTED
    return info


def list_runs() -> list[dict]:
    """Registered runs, newest first, as `summary`. Drops the entries of runs whose folder is
    gone and of runs ended more than `KEEP_DAYS` days ago."""
    runs, folder = [], registry()
    try:
        names = os.listdir(folder)
    except OSError:
        return []
    limit = datetime.datetime.now().astimezone() - datetime.timedelta(days=KEEP_DAYS)
    for name in names:
        if not name.endswith(".json"):
            continue
        info = load(name[:-len(".json")])
        try:
            ended = info and info.get("ended") and datetime.datetime.fromisoformat(info["ended"])
        except (TypeError, ValueError):
            ended = None
        if info is None or (ended and ended < limit):
            try:
                os.remove(os.path.join(folder, name))
            except OSError:
                pass
            continue
        runs.append(summary(info))
    return sorted(runs, key=lambda r: r.get("started", ""), reverse=True)


def forget(run_id: str) -> bool:
    """Removes a run from the registry (not its log folder)."""
    if load(run_id) is None:
        return False
    os.remove(os.path.join(registry(), run_id + ".json"))
    return True


def read_events(info: dict, since: int = 0) -> tuple[list[dict], int]:
    """The events of a run written after byte offset `since`, and the offset to read from
    next. Only whole lines are read (a line being written is left for the next call)."""
    try:
        with open(os.path.join(info["log"], EVENTS_FILE), "rb") as f:
            f.seek(max(0, int(since)))
            chunk = f.read()
    except OSError:
        return [], since
    end = chunk.rfind(b"\n") + 1
    events = []
    for line in chunk[:end].splitlines():
        try:
            events.append(json.loads(line.decode("utf-8")))
        except ValueError:
            pass
    return events, since + end
