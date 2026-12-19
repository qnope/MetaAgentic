"""Resuming a run: the steps that already ran give back the output they recorded.

A run logged to files records every step it runs in `events.jsonl` (`runs.py`): an `enter`
event when the step starts, an `output` event with the data it returned. When a run fails,
`execute_workflow.py --resume` runs the workflow again with that recording: each step that
gave an output in the failed run gives back that output instead of running, and the run
goes on for real from the step that failed. Agents are not called again, scripts do not ask
the user again.

Steps are found by their id in the events (`review/check`, `each[2]/agent`, see
`events.py`) and by their visit: the 3rd time a step runs in a loop it gives back the 3rd
output it recorded. A step that ran a sub-workflow (box, workflow step, for-each) and gave
an output gives it back as a whole; one that failed runs again, and inside it the steps
that had given an output give it back, so a for-each only runs again its elements that had
not ended.

Replaying assumes the steps give the same outputs as before, so the same transitions are
taken: the outputs are taken as they were recorded, even if the workflow was edited since.
To run a step again (and every step that comes after it), resume from it (`--from`).
"""
from __future__ import annotations

import contextlib
import contextvars
import os
import threading
from dataclasses import dataclass

from . import events, runs

ENTER_EVENT = "enter"
OUTPUT_EVENT = "output"
# Event reported instead of running a step, before its recorded `output`.
REUSED_EVENT = "reused"


@dataclass
class Visit:
    """One time a step ran in the recorded run: where its `enter` event is in the list of
    events, and where its `output` event is (None if it did not give one: it failed or the
    run stopped while it ran)."""
    enter_position: int
    output_position: int | None = None
    output: object = None


class Recording:
    """The visits of each step of a recorded run, by step id as in the events. Used by
    several threads (for-each elements) at the same time."""

    def __init__(self, recorded_events: list[dict], start_step_id: str | None = None):
        """`recorded_events`: the events of `events.jsonl`, in order. With
        `start_step_id`, the events from the first time that step started are left out:
        that step and the steps after it run again."""
        self.visits_by_step_id: dict[str, list[Visit]] = {}
        self.start_step_found = start_step_id is None
        for position, event in enumerate(recorded_events):
            step_id = event.get("step")
            if not isinstance(step_id, str):
                continue
            if event.get("event") == ENTER_EVENT and step_id == start_step_id:
                self.start_step_found = True
                break
            self._add_event(position, event, step_id)
        # How many visits of each step were already replayed (or skipped).
        self._visits_done: dict[str, int] = {}
        self._lock = threading.Lock()

    def _add_event(self, position: int, event: dict, step_id: str) -> None:
        visits = self.visits_by_step_id.setdefault(step_id, [])
        if event.get("event") == ENTER_EVENT:
            visits.append(Visit(position))
        elif event.get("event") == OUTPUT_EVENT and visits:
            last_visit = visits[-1]
            last_visit.output_position = position
            last_visit.output = event.get("target")

    def take_output(self, step_id: str) -> tuple[bool, object]:
        """For the next visit of the step `step_id` (id as in the events): returns
        (True, the output it recorded), or (False, None) when that visit gave no output
        and the step must run."""
        with self._lock:
            visit_number = self._visits_done.get(step_id, 0)
            visits = self.visits_by_step_id.get(step_id, [])
            if visit_number >= len(visits) or visits[visit_number].output_position is None:
                return False, None
            visit = visits[visit_number]
            self._visits_done[step_id] = visit_number + 1
            self._skip_inner_visits(step_id, visit)
            return True, visit.output

    def _skip_inner_visits(self, step_id: str, visit: Visit) -> None:
        """The steps of the sub-workflow a replayed step ran (box...) are not visited: the
        visits they made inside it count as done, so a later run of that sub-workflow
        replays the visits made after."""
        inner_prefix = step_id + events.SEPARATOR
        for inner_step_id, inner_visits in self.visits_by_step_id.items():
            if not inner_step_id.startswith(inner_prefix):
                continue
            visits_made_before_the_output = sum(
                1 for inner_visit in inner_visits
                if inner_visit.enter_position < visit.output_position)
            already_done = self._visits_done.get(inner_step_id, 0)
            self._visits_done[inner_step_id] = max(already_done,
                                                   visits_made_before_the_output)


_current_recording: contextvars.ContextVar[Recording | None] = contextvars.ContextVar(
    "recording", default=None)


@contextlib.contextmanager
def replaying(recording: Recording | None):
    """Inside the block, the steps that gave an output in `recording` give it back
    instead of running (no recording: every step runs)."""
    token = _current_recording.set(recording)
    try:
        yield recording
    finally:
        _current_recording.reset(token)


def recorded_output(step_id: str) -> tuple[bool, object]:
    """(True, output) when the step `step_id` of the workflow running now (an id of its
    own level) gave `output` at this visit in the run being resumed, else (False, None)."""
    recording = _current_recording.get()
    if recording is None:
        return False, None
    return recording.take_output(events.full_step_id(step_id))


def find_run(run_reference: str, log_directory: str | None = None) -> dict:
    """The `run.json` of the run to resume. `run_reference` is its id, its log folder, or
    the name alone of its log folder (the end of the `[log]` line the run printed), which
    is looked for in `log_directory` then among the registered runs.
    Raises ValueError when there is no such run or when it is still running."""
    info = _load_run(run_reference, log_directory)
    if info is None:
        raise ValueError(f"no run {run_reference!r} (give its id or its log folder)")
    if info.get("status") == runs.RUNNING:
        raise ValueError(f"run {info.get('id')!r} is still running")
    return info


def _load_run(run_reference: str, log_directory: str | None) -> dict | None:
    if os.path.isdir(run_reference):
        return runs.load_folder(run_reference)
    info = runs.load(run_reference)
    if info is None and log_directory:
        info = runs.load_folder(os.path.join(log_directory, run_reference))
    if info is None:
        info = _registered_run_logged_in(run_reference)
    return info


def _registered_run_logged_in(folder_name: str) -> dict | None:
    """The registered run whose log folder is named `folder_name`, None if there is none.
    Raises ValueError when several runs (launched from different directories) have a log
    folder of that name."""
    run_ids = [run_summary["id"] for run_summary in runs.list_runs()
               if os.path.basename(run_summary.get("log", "")) == folder_name]
    if len(run_ids) > 1:
        raise ValueError(f"several runs have a log folder named {folder_name!r}: give "
                         f"the id of one of them ({', '.join(sorted(run_ids))})")
    if not run_ids:
        return None
    return runs.load(run_ids[0])


def recording_of(info: dict, start_step_id: str | None = None) -> Recording:
    """The recording of the run `info` (its `run.json`), from its `events.jsonl`. With
    `start_step_id`, that step and the steps after it run again (see `Recording`)."""
    recorded_events, _ = runs.read_events(info)
    recording = Recording(recorded_events, start_step_id)
    if not recording.start_step_found:
        raise ValueError(f"step {start_step_id!r} did not run in run {info.get('id')!r} "
                         f"(give its id as in the log, e.g. box/step)")
    return recording
