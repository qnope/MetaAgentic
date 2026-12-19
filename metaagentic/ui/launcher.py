"""Launches runs from the designer ("Exécuter") and stops them.

A run is `execute_workflow.py` in its own process, as from a terminal: the designer stays
responsive, each run has its own current directory, and a run goes on when the designer is
closed. The designer chooses the id of the run (`--run-id`), so it can open the window
following it at once, and asks with `--ask designer`, so that the questions of scripts
(`ask_user`, `ask_user_terminal` too) are answered in that window (`ask_designer.py`).

The run writes its log folder in `.metaagentic/logs` of the directory the designer was
launched from, like `execute_workflow.py` launched from there.
"""
from __future__ import annotations

import os
import signal
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from pathlib import Path
from typing import Callable

from .. import runs
from ..ask_user import DESIGNER_MODE
from .store import ApiError

EXECUTE_SCRIPT = Path(__file__).resolve().parents[2] / "execute_workflow.py"
# Folder of the error output of the runs launched by the designer: it tells why a run that
# could not start failed (an invalid workflow...).
OUTPUT_FOLDER_NAME = "metaagentic-designer-runs"
# How long `start` waits for the run to register itself before answering anyway.
SECONDS_TO_START = 15
SECONDS_BETWEEN_CHECKS = 0.1
# After asking a run to stop, how long it has to write how it ended before it is killed.
SECONDS_TO_STOP = 5
LAST_ERROR_CHARACTERS = 2000
IS_WINDOWS = sys.platform == "win32"


class RunLauncher:
    """Starts runs of `execute_workflow.py` and keeps their processes, to stop them.

    `popen` starts a process (`subprocess.Popen`; replaced in tests). `log_directory`:
    the folder receiving the log folders of the runs (`--log-dir`), default
    `.metaagentic/logs` of the directory of the designer."""

    def __init__(self, popen: Callable = subprocess.Popen,
                 seconds_to_start: float = SECONDS_TO_START,
                 log_directory: str | None = None):
        self._popen = popen
        self._seconds_to_start = seconds_to_start
        self._log_directory = log_directory
        self._processes_by_run_id: dict[str, subprocess.Popen] = {}
        self._lock = threading.Lock()

    def start(self, workflow_file: str, input_text: str = "", client: str | None = None,
              directory: str | None = None, worktree: str | None = None) -> str:
        """Starts a run of `workflow_file` and returns its id once it is registered (so
        that its window can follow it at once).

        `input_text`: the input, as on the command line (a JSON object, or text).
        `client`: forces the client of every agentic step. `directory`: the directory the
        run works in (default: the directory of the designer). `worktree`: a git worktree
        of the repository of that directory to work in instead (`--worktree`: path, folder
        name or branch of an existing one, else the branch of a new one)."""
        if directory:
            directory = os.path.abspath(os.path.expanduser(directory))
            if not os.path.isdir(directory):
                raise ApiError(f"directory {directory!r} does not exist")
        run_id = _new_run_id(workflow_file)
        arguments = [os.path.abspath(workflow_file), "--input", input_text.strip() or "{}"]
        if client:
            arguments += ["--client", client]
        if directory:
            arguments += ["--directory", directory]
        if worktree and worktree.strip():
            arguments += ["--worktree", worktree.strip()]
        self._launch(run_id, arguments)
        return run_id

    def resume(self, run_id: str) -> str:
        """Starts a run resuming the run `run_id`, which failed or was stopped: the steps
        that gave an output in it give it back instead of running (`replay.py`). It runs
        the same workflow file, with the same input, directory and forced client. Returns
        the id of the new run once it is registered."""
        info = runs.load(run_id)
        if info is None:
            raise ApiError(f"unknown run {run_id!r}", 404)
        if info.get("status") == runs.RUNNING:
            raise ApiError(f"run {run_id!r} is still running")
        new_run_id = _new_run_id(info.get("workflow") or run_id)
        self._launch(new_run_id, ["--resume", run_id])
        return new_run_id

    def _launch(self, run_id: str, arguments: list[str]) -> None:
        """Starts `execute_workflow.py` with `arguments`, registered as `run_id`, asking
        its questions in the designer; returns once the run is registered."""
        command = [sys.executable, str(EXECUTE_SCRIPT), *arguments,
                   "--ask", DESIGNER_MODE, "--run-id", run_id]
        if self._log_directory:
            command += ["--log-dir", self._log_directory]
        output_path = _output_path(run_id)
        with open(output_path, "wb") as output_file:
            process = self._popen(command, stdin=subprocess.DEVNULL,
                                  stdout=subprocess.DEVNULL, stderr=output_file,
                                  **_own_process_group())
        with self._lock:
            self._processes_by_run_id[run_id] = process
        # Collects the exit status as soon as the run ends: a finished process left
        # uncollected would still look alive (`runs.pid_alive`).
        threading.Thread(target=process.wait, daemon=True).start()
        self._wait_until_registered(run_id, process, output_path)

    def _wait_until_registered(self, run_id: str, process, output_path: str) -> None:
        """Waits until the run is registered; raises its error if it ended before."""
        deadline = time.monotonic() + self._seconds_to_start
        while time.monotonic() < deadline:
            if runs.load(run_id) is not None:
                return
            if process.poll() is not None:
                raise ApiError(f"the run could not start:\n{_last_error(output_path)}")
            time.sleep(SECONDS_BETWEEN_CHECKS)

    def can_stop(self, run_id: str) -> bool:
        """Whether the run was launched by this designer and still runs."""
        with self._lock:
            process = self._processes_by_run_id.get(run_id)
        return process is not None and process.poll() is None

    def stop(self, run_id: str) -> None:
        """Stops a run launched by this designer, with the scripts and harnesses it runs.
        On Linux and macOS the run is first interrupted as by Ctrl+C, so it writes how it
        ended; it is killed if it is still running `SECONDS_TO_STOP` seconds later."""
        if not self.can_stop(run_id):
            raise ApiError(f"run {run_id!r} is not running from this designer", 404)
        with self._lock:
            process = self._processes_by_run_id[run_id]
        if IS_WINDOWS:
            # Ends the run and every process it started (/T), at once (/F).
            subprocess.run(["taskkill", "/T", "/F", "/PID", str(process.pid)],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return
        _signal_process_group(process.pid, signal.SIGINT)
        threading.Thread(target=_kill_if_still_running, args=(process,), daemon=True).start()


def _new_run_id(workflow_file: str) -> str:
    workflow_file_name = os.path.splitext(os.path.basename(workflow_file))[0]
    safe_name = "".join(character if character.isalnum() or character in "-_" else "_"
                        for character in workflow_file_name)
    return f"{safe_name}-{time.strftime('%Y%m%d-%H%M%S')}-{uuid.uuid4().hex[:6]}"


def _output_path(run_id: str) -> str:
    output_folder = os.path.join(tempfile.gettempdir(), OUTPUT_FOLDER_NAME)
    os.makedirs(output_folder, exist_ok=True)
    return os.path.join(output_folder, run_id + ".log")


def _last_error(output_path: str) -> str:
    try:
        with open(output_path, encoding="utf-8", errors="replace") as output_file:
            output = output_file.read()
    except OSError:
        return ""
    return output.strip()[-LAST_ERROR_CHARACTERS:]


def _own_process_group() -> dict:
    """Options of `Popen` putting the run in a group of its own, so that it can be stopped
    with the processes it starts, and so that Ctrl+C in the designer's terminal does not
    stop it."""
    if IS_WINDOWS:
        return {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP}
    return {"start_new_session": True}


def _signal_process_group(process_id: int, signal_number: int) -> None:
    try:
        os.killpg(process_id, signal_number)
    except OSError:
        # The run has just ended.
        pass


def _kill_if_still_running(process) -> None:
    try:
        process.wait(SECONDS_TO_STOP)
    except subprocess.TimeoutExpired:
        _signal_process_group(process.pid, signal.SIGKILL)
