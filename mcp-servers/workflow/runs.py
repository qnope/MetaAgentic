"""The runs of a MetaAgentic workflow. Standard library only.

A run is one walk through the graph of a workflow. It is kept in
`<home>/workflow-runs/<project>/<workflow id>/<run>.json`, where `<project>` is the name of the folder of the
project root (the folder the server runs in).

The workflow file is the JSON file written by MetaAgentic: its `states` are the top level; a state with `children`
is a box that holds a level of its own, which starts with an Initial step. Entering a level follows the transition of
its Initial step, down to the first step of each box. An event follows the innermost transition with this event, from
the current state or from a box that holds it. Reaching a Final step of the top level finishes the run.

API:
- `Runs(workflow_file, project_root=None, home=None)`: `start(run)`, `event(run, event)`, `status(run)`.
  Each returns the status of the run (see `Runs.status`) and raises `RunError` on a wrong request.
- `runs_folder(home=None)`: the folder that holds the runs of every project.
"""
import json
import os
from datetime import datetime, timezone
from pathlib import Path

RUNS_FOLDER = "workflow-runs"


class RunError(Exception):
    """A request that the run cannot follow: its message says why."""


def runs_folder(home=None):
    """The folder that holds the runs of every project."""
    return Path(home if home is not None else Path.home()) / RUNS_FOLDER


def _now():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class Runs:
    """The runs of one workflow in one project."""

    def __init__(self, workflow_file, project_root=None, home=None):
        self.workflow_file = Path(workflow_file).resolve()
        self.project = Path(project_root if project_root is not None else os.getcwd()).resolve().name
        self.home = home

    # Requests

    def start(self, run):
        """Starts a new run named `run` at the first step of the top level."""
        workflow = self._workflow()
        path = self._path(workflow, run)
        if path.exists():
            raise RunError(f'the run "{run}" exists already')
        current = self._enter(workflow["states"])
        data = {
            "run": run,
            "project": self.project,
            "workflow": workflow["id"],
            "workflow_file": str(self.workflow_file),
            "current": current,
            "finished": False,
            "history": [{"state": current, "event": None, "time": _now()}],
        }
        self._finish_if_final(workflow, data)
        self._save(path, data)
        return self._status(workflow, data)

    def event(self, run, event):
        """Follows `event` from the current state of `run`: the innermost transition with this event wins."""
        workflow = self._workflow()
        data = self._load(workflow, run)
        if data["finished"]:
            raise RunError(f'the run "{run}" is finished')
        transition, level = self._find_transition(workflow, data["current"], event)
        if transition is None:
            possible = ", ".join(self._events(workflow, data["current"])) or "none"
            raise RunError(f'no transition "{event}" from the state "{data["current"]}" of the run "{run}": '
                           f"possible events are {possible}")
        target = self._state_in(level, transition["target"])
        data["current"] = self._enter_state(target)
        data["history"].append({"state": data["current"], "event": event, "time": _now()})
        self._finish_if_final(workflow, data)
        self._save(self._path(workflow, run), data)
        return self._status(workflow, data)

    def status(self, run):
        """The current state, the boxes that hold it from the outside in, the possible events, `finished` and the
        history oldest first."""
        workflow = self._workflow()
        return self._status(workflow, self._load(workflow, run))

    # Graph

    def _status(self, workflow, data):
        current = data["current"]
        return {
            "run": data["run"],
            "workflow": data["workflow"],
            "current": current,
            "boxes": [box["id"] for box in _path_to(workflow["states"], current)[:-1]],
            "events": [] if data["finished"] else self._events(workflow, current),
            "finished": data["finished"],
            "history": data["history"],
        }

    def _events(self, workflow, current):
        """The events possible from `current`: its own, then those of its boxes from the inside out."""
        events = []
        for node in reversed(_path_to(workflow["states"], current)):
            for transition in node.get("transitions", []):
                if transition["event"] and transition["event"] not in events:
                    events.append(transition["event"])
        return events

    def _find_transition(self, workflow, current, event):
        """The innermost transition with `event` and the level of its source, or (None, None)."""
        path = _path_to(workflow["states"], current)
        levels = [workflow["states"]] + [box.get("children", []) for box in path[:-1]]
        for node, level in zip(reversed(path), reversed(levels)):
            for transition in node.get("transitions", []):
                if transition["event"] == event:
                    return transition, level
        return None, None

    def _enter(self, level, box=None):
        """The step reached by entering `level` (inside `box`): the target of its Initial step, entered down to
        each box."""
        initial = next((state for state in level if state["kind"] == "initial"), None)
        if initial is None or not initial.get("transitions"):
            where = f'the box "{box}"' if box else "the top level"
            raise RunError(f"{where} has no Initial step with a transition")
        return self._enter_state(self._state_in(level, initial["transitions"][0]["target"]))

    def _enter_state(self, state):
        if state.get("children"):
            return self._enter(state["children"], state["id"])
        return state["id"]

    def _state_in(self, level, state_id):
        state = next((state for state in level if state["id"] == state_id), None)
        if state is None:
            raise RunError(f'the target "{state_id}" is not a state of its level')
        return state

    def _finish_if_final(self, workflow, data):
        top = next((state for state in workflow["states"] if state["id"] == data["current"]), None)
        data["finished"] = top is not None and top["kind"] == "final"

    # Files

    def _workflow(self):
        try:
            return json.loads(self.workflow_file.read_text(encoding="utf-8"))
        except (OSError, ValueError) as error:
            raise RunError(f"cannot read the workflow {self.workflow_file}: {error}") from error

    def _path(self, workflow, run):
        if not run or "/" in run or "\\" in run or run in (".", ".."):
            raise RunError(f'the run name "{run}" is not a file name')
        return runs_folder(self.home) / self.project / workflow["id"] / f"{run}.json"

    def _load(self, workflow, run):
        path = self._path(workflow, run)
        if not path.is_file():
            raise RunError(f'no run named "{run}"')
        return json.loads(path.read_text(encoding="utf-8"))

    def _save(self, path, data):
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_suffix(".json.tmp")
        temporary.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
        temporary.replace(path)  # Atomic: a reader never sees a half-written run.


def _path_to(states, state_id):
    """The states from the top level down to `state_id`: its boxes, then the state itself. Empty when unknown."""
    for state in states:
        if state["id"] == state_id:
            return [state]
        inner = _path_to(state.get("children", []), state_id)
        if inner:
            return [state] + inner
    return []
