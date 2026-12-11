"""The runs of a MetaAgentic workflow. Standard library only.

A run is one walk through the graph of a workflow. It is kept in
`<home>/workflow-runs/<project>/<workflow id>/<run>.json`, where `<project>` is the name of the folder of the
project root (the folder the server runs in).

The workflow file is the JSON file written by MetaAgentic: its `states` are the top level; a state with `children`
is a box that holds a level of its own, which starts with an Initial step. Entering a level follows the transition of
its Initial step, down to the first step of each box. An event follows the innermost transition with this event, from
the current state or from a box that holds it. Reaching a Final step of the top level finishes the run.

A transition may have a condition `function(arguments) op value` (see conditions.py), proved by calling the Python
tool `function` through `call(function, args)`: an event follows it only when it holds, and `next` follows the first
transition, innermost first, whose condition holds. A state whose `foreach` is a call `function(arguments)` is a
"for each" state: entering it opens one branch per item that the call returns, its id being the `id` field of the
item, or the item itself when it is text. No event and no `next` leaves it while a branch is open.

The `settings` of the workflow file rule the runs: a move into a step that the run has already entered
`max_iterations` times is refused, and in the `mode` "sequential" a "for each" state opens one branch at a time, the
next one when the open one is done. A workflow file with no settings has no limit and opens every branch at once.

A sub-workflow state with a `foreach` opens a child run of its sub-workflow per item instead of a branch: the child
run `<run>/<item id>` starts at the first step of the sub-workflow and is driven like a top-level run, with the
transitions of the sub-workflow; it is kept in `<run>/<item id>.json` next to the file of its parent. When a child
run reaches a Final step of the sub-workflow it is finished, and the parent makes its "for each" call again to open
one child run per new item. No event and no `next` leaves the parent while a child run is unfinished. A
sub-workflow state with no `foreach` whose sub-workflow declares workflow outputs opens its one child run
`<run>/<state id>`, with no item, driven and ended the same way; with no workflow outputs, the client drives it. The
sub-workflow `{workspace, workflow}` is `<workflow>.json` next to the workflow file, else
`<folder of the workflow file>/../<workspace>/<workflow>.json`.

A box with a `foreach` is a step of its own: entering it stays on the box and opens one child run per item, like a
"for each" sub-workflow state, whose workflow is the level inside the box (the child data holds the `box`). A child
run of a box follows only the transitions inside the box: the events of the box itself are not possible from it.

A state declares `outputs` (`{name, kind: "value"|"file", type?, path?}`, see outputs.py) and `inputs`
(`{name, from: "<state>.<output>", cond}`). The run file keeps `outputs`, `{"<state>.<name>": last value written}`;
`run_output` writes a value output of the current state, `run_input` reads an input (for a file output
`{"path", "exists"}`; a child run also has the input `item`, its item). No event and no `next` leaves a state while
one of its outputs is missing. A state entered while an input with a condition has its output not produced, or its
condition false, is `waiting` (the run file and the status hold `waiting` and `waiting_for`, the names of these
inputs): it does not start, and `run_input`, `run_output`, `run_event` and `run_next` are refused. Each request
checks the conditions again: once they hold, the state starts. The conditions get the built-ins of builtins.py.

A sub-workflow state or a box whose `foreach` is `input("name")` loops over the list that its input `name` reads:
the run file holds the `schedule` (see schedule.py, with the items themselves in `values`); entering the state
opens the child runs of the ready items in list order, at most `max_parallel` of the state at a time (1 in the mode
"sequential"). A child run reaching a Final step ends its item `done`, or `failed` when the `result` of the Final
step is `failed`; a cancelled child run ends it `failed`; then the ready items open. The status holds `items`
(`{id, status, depends, run}` in list order, None otherwise) and `max_parallel`. When a child run of a sub-workflow
state reaches a Final step, each workflow output `{name, from}` of its sub-workflow is kept in the parent as the
output `<state>.<name>`: `{item id: value}` for a "for each", else the value.

API:
- `Runs(workflow_file, project_root=None, home=None, call=None, functions=None, on_child_open=None,
  on_child_end=None)`: `start(run)`, `event(run, event)`, `next(run)`,
  `branch_done(run, branch)`, `cancel(run)`, `status(run)`, `run_output(run, name, value)`, and `run_input(run,
  name)` that returns the input. The others return the status of the run (see `Runs.status`). Each raises
  `RunError` on a wrong request, leaving the run file unchanged. `functions`, when given, are the names of the
  Python tools: a condition or a "for each" call of another function is an error that shows the allowed form.
  `on_child_open(child)`, when given, is called with the data of each new child run before it is saved and returns
  the path of its worktree or None; `on_child_end(child)` is called when a child run reaches its Final step.
- `runs_folder(home=None)`: the folder that holds the runs of every project.
"""
import json
import os
from datetime import datetime, timezone
from pathlib import Path

import schedule
from conditions import ConditionError, RunData, evaluate, parse_call
from file_series import read_series
from outputs import OutputError, expand_path, missing, record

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

    def __init__(self, workflow_file, project_root=None, home=None, call=None, functions=None,
                 on_child_open=None, on_child_end=None):
        self.workflow_file = Path(workflow_file).resolve()
        self.project_root = Path(project_root if project_root is not None else os.getcwd()).resolve()
        self.project = self.project_root.name
        self.home = home
        self.call = call
        self.functions = functions
        self.on_child_open = on_child_open
        self.on_child_end = on_child_end

    # Requests

    def start(self, run):
        """Starts a new run named `run` at the first step of the top level."""
        if "/" in run:
            raise RunError(f'the run name "{run}" is not a file name')
        workflow = self._workflow()
        self._check_subworkflows(workflow["states"])
        path = self._path(run)
        if path.exists():
            raise RunError(f'the run "{run}" exists already')
        data = {
            "run": run,
            "project": self.project,
            "workflow": workflow["id"],
            "workflow_file": str(self.workflow_file),
            "current": None,
            "finished": False,
            "cancelled": False,
            "branches": None,
            "children": None,
            "schedule": None,
            "outputs": {},
            "waiting": False,
            "waiting_for": [],
            "history": [],
        }
        self._move(workflow, data, self._enter(workflow["states"]), None)
        self._save(path, data)
        return self._status(workflow, data)

    def event(self, run, event):
        """Follows `event` from the current state of `run`: the innermost transition with this event wins."""
        workflow, data = self._load_leavable(run)
        transition, level = self._find_transition(workflow, data["current"], event)
        if transition is None:
            possible = ", ".join(self._events(workflow, data["current"])) or "none"
            raise RunError(f'no transition "{event}" from the state "{data["current"]}" of the run "{run}": '
                           f"possible events are {possible}")
        conditions = []
        if transition.get("cond"):
            conditions.append(self._evaluate(transition["cond"], self._run_data(workflow, data)))
            if not conditions[0]["holds"]:
                raise RunError(f'the condition of the transition "{event}" from the state "{data["current"]}" '
                               f"is false: {_describe(conditions[0])}")
        self._follow(workflow, data, transition, level, conditions)
        return self._status(workflow, data)

    def next(self, run):
        """Follows the first transition, innermost first, whose condition holds; the conditions evaluated up to it
        are in the status and in the history."""
        workflow, data = self._load_leavable(run)
        conditions = []
        for transition, level in self._outward_transitions(workflow, data["current"]):
            if not transition.get("cond"):
                continue
            conditions.append(self._evaluate(transition["cond"], self._run_data(workflow, data)))
            if conditions[-1]["holds"]:
                self._follow(workflow, data, transition, level, conditions)
                return self._status(workflow, data)
        if not conditions:
            raise RunError(f'no transition with a condition from the state "{data["current"]}" of the run "{run}": '
                           f"use run_event")
        raise RunError(f'no condition holds from the state "{data["current"]}" of the run "{run}": '
                       + "; ".join(_describe(condition) for condition in conditions))

    def branch_done(self, run, branch):
        """Marks the open branch `branch` done, then makes the `foreach` call again and opens one branch per item
        whose id has no branch yet."""
        workflow, data = self._open(run)
        branches = data.get("branches")
        if data["finished"] or branches is None:
            raise RunError(f'the state "{data["current"]}" of the run "{run}" is not a "for each" state')
        done = next((each for each in branches["open"] if each["id"] == branch), None)
        if done is None:
            raise RunError(f'no open branch "{branch}" in the run "{run}": open branches are '
                           f'{_ids(branches["open"]) or "none"}')
        branches["open"].remove(done)
        branches["done"].append(done)
        self._open_new_branches(workflow, branches, _path_to(workflow["states"], data["current"])[-1])
        self._save(self._path(run), data)
        return self._status(workflow, data)

    def cancel(self, run):
        """Abandons `run`: marks it finished and cancelled, with a last history entry whose event is `cancelled`,
        and abandons each of its unfinished child runs."""
        workflow, data = self._load(run)
        if data["finished"]:
            raise RunError(f'the run "{run}" is finished')
        self._mark_cancelled(data)
        for child in data.get("children") or []:
            _, child_data = self._load(child["run"])
            if not child_data["finished"]:
                self._mark_cancelled(child_data)
        if data.get("parent"):
            self._child_ended(data, workflow, "cancelled")
        return self._status(workflow, data)

    def _mark_cancelled(self, data):
        data["finished"] = True
        data["cancelled"] = True
        data["history"].append({"state": data["current"], "event": "cancelled", "time": _now()})
        self._save(self._path(data["run"]), data)

    def status(self, run):
        """The current state, the boxes that hold it from the outside in, the possible events, `finished`,
        `cancelled`, the conditions evaluated by the last move, the branches (`{"open": [...], "done": [...]}`, each `{"id", "item"}`,
        or None outside a "for each" state), the child runs (each `{"run", "item", "current", "finished",
        "cancelled", "worktree"}`, the unfinished ones first, or None outside a "for each" sub-workflow state),
        `parallel` (false in the mode "sequential"), the `parent`, `item` and `worktree` of a child run (None for a
        top-level run) and the history oldest first."""
        return self._status(*self._open(run))

    def run_output(self, run, name, value):
        """Writes `value` for the value output `name` of the current state of `run`, once checked against its
        declaration; the run keeps the last value written, as `outputs["<state>.<name>"]`."""
        workflow, data = self._open_started(run)
        current = data["current"]
        state = _path_to(workflow["states"], current)[-1]
        try:
            record(self._values_of(data, current), state.get("outputs") or [], name, value)
        except OutputError as error:
            raise RunError(f'the state "{current}" of the run "{run}": {error}') from error
        data["outputs"][f"{current}.{name}"] = value
        self._save(self._path(run), data)
        return self._status(workflow, data)

    def run_input(self, run, name):
        """The input `name` of the current state of `run`: the last value written for its output, None when never
        written, or `{"path", "exists"}` for a file output. A child run has the input `item`, its item."""
        workflow, data = self._open_started(run)
        state = _path_to(workflow["states"], data["current"])[-1]
        declared = next((each for each in state.get("inputs") or [] if each["name"] == name), None)
        if declared is None:
            if name == "item" and data.get("parent"):
                return data.get("item")
            names = ", ".join(each["name"] for each in state.get("inputs") or []) or "none"
            raise RunError(f'the state "{data["current"]}" of the run "{run}" has no input "{name}": its inputs '
                           f"are {names}")
        output = self._output_declaration(workflow, declared["from"])
        if output and output.get("kind") == "file":
            path = self._file_path(data, output)
            return {"path": path, "exists": Path(path).exists()}
        return data.get("outputs", {}).get(declared["from"])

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
            "cancelled": data.get("cancelled", False),
            "conditions": data["history"][-1].get("conditions", []),
            "branches": data.get("branches"),
            "children": self._children_status(data),
            "parallel": not _sequential(workflow),
            "parent": data.get("parent"),
            "item": data.get("item"),
            "worktree": data.get("worktree"),
            "outputs": data.get("outputs", {}),
            "waiting": data.get("waiting", False),
            "waiting_for": data.get("waiting_for", []),
            "items": _items_status(data),
            "max_parallel": (data.get("schedule") or {}).get("max_parallel"),
            "history": data["history"],
        }

    def _children_status(self, data):
        if data.get("children") is None:
            return None
        children = []
        for child in data["children"]:
            _, child_data = self._load(child["run"])
            children.append({key: child_data.get(key) for key in
                             ("run", "item", "current", "finished", "cancelled", "worktree")})
        return sorted(children, key=lambda child: child["finished"])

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
        return next(((transition, level) for transition, level in self._outward_transitions(workflow, current)
                     if transition["event"] == event), (None, None))

    def _outward_transitions(self, workflow, current):
        """The transitions of `current`, then of its boxes from the inside out, each with the level of its source."""
        path = _path_to(workflow["states"], current)
        levels = [workflow["states"]] + [box.get("children", []) for box in path[:-1]]
        for node, level in zip(reversed(path), reversed(levels)):
            for transition in node.get("transitions", []):
                yield transition, level

    def _follow(self, workflow, data, transition, level, conditions):
        target = self._enter_state(self._state_in(level, transition["target"]))
        self._check_iterations(workflow, data, target)
        self._move(workflow, data, target, transition["event"] or None, conditions)
        self._save(self._path(data["run"]), data)
        if data["finished"] and data.get("parent"):
            if self.on_child_end:
                self.on_child_end(data)
            final = _path_to(workflow["states"], data["current"])[-1]
            self._child_ended(data, workflow, final.get("result") or "done")

    def _move(self, workflow, data, current, event, conditions=()):
        """Moves `data` to the step `current`: opens its branches and adds the move to the history."""
        data["current"] = current
        data["branches"] = None
        data["children"] = None
        data["schedule"] = None
        state = _path_to(workflow["states"], current)[-1]
        data["waiting_for"] = self._waiting_for(workflow, data, state)
        data["waiting"] = bool(data["waiting_for"])
        if not data["waiting"]:
            self._start_state(workflow, data, state)
        move = {"state": current, "event": event, "time": _now()}
        if conditions:
            move["conditions"] = list(conditions)
        data["history"].append(move)
        self._finish_if_final(workflow, data)

    def _start_state(self, workflow, data, state):
        """Opens the branches or the child runs of `state`, the current state of `data`, once it waits for nothing."""
        if _runs_children(state):
            data["children"] = []
            source = self._foreach_source(state)
            if source is not None:
                items = self._source_items(workflow, data, source)
                limit = schedule.limit(_settings(workflow).get("mode"), state.get("max_parallel"))
                data["schedule"], _ = schedule.open_ready(schedule.new_schedule(items, limit))
                data["schedule"]["values"] = [item["value"] for item in items] if self._is_series(workflow, source) \
                    else items
            self._open_new_children(workflow, data, state)
        elif state.get("foreach"):
            data["branches"] = {"open": [], "done": []}
            self._open_new_branches(workflow, data["branches"], state)
        else:
            single = self._single_child_workflow(state)
            if single is not None:
                data["children"] = []
                self._open_single_child(data, state, *single)

    def _open_single_child(self, data, state, file, subworkflow):
        """Opens the one child run `<run>/<state id>` of the sub-workflow state `state` with no `foreach`."""
        self._open_child(data, state, file, subworkflow, state["id"], None)

    def _single_child_workflow(self, state):
        """The file and the sub-workflow of `state` when entering it opens its one child run: a sub-workflow state
        with no `foreach` whose sub-workflow declares workflow outputs; None otherwise (the client drives it)."""
        if not (state.get("kind") == "subworkflow" and state.get("subworkflow") and not state.get("foreach")
                and not state.get("children")):
            return None
        try:
            file, subworkflow = self._subworkflow(state)
        except RunError:
            return None
        return (file, subworkflow) if subworkflow.get("outputs") else None

    # Inputs, outputs and waiting

    def _open(self, run):
        """The workflow and the data of `run`, its waiting state checked again: a run whose input conditions now
        hold stops waiting and its state starts."""
        workflow, data = self._load(run)
        if data.get("waiting") and not data["finished"]:
            state = _path_to(workflow["states"], data["current"])[-1]
            data["waiting_for"] = self._waiting_for(workflow, data, state)
            data["waiting"] = bool(data["waiting_for"])
            if not data["waiting"]:
                self._start_state(workflow, data, state)
            self._save(self._path(run), data)
        return workflow, data

    def _open_started(self, run):
        """`_open` of a run that is not finished and does not wait."""
        workflow, data = self._open(run)
        if data["finished"]:
            raise RunError(f'the run "{run}" is finished')
        if data.get("waiting"):
            raise RunError(f'the state "{data["current"]}" of the run "{run}" waits for its inputs '
                           f'{", ".join(data["waiting_for"])}: it has not started')
        return workflow, data

    def _waiting_for(self, workflow, data, state):
        """The names of the inputs of `state` that it waits for: an input with a condition whose output is not
        produced or whose condition is false, and the input of a "for each" that is not produced."""
        foreach_input = _foreach_input(state)
        waiting = []
        for declared in state.get("inputs") or []:
            is_foreach = declared["name"] == foreach_input
            if not declared.get("cond") and not is_foreach:
                continue
            if not self._produced(workflow, data, declared["from"]):
                waiting.append(declared["name"])
            elif not is_foreach and not self._holds(declared["cond"], workflow, data):
                waiting.append(declared["name"])
        if foreach_input is not None and _runs_children(state):
            self._foreach_source(state)  # Refuses a "for each" over an input that the state does not declare.
        return waiting

    def _holds(self, condition, workflow, data):
        """Whether `condition` holds on the data of the run: a condition that cannot be evaluated does not."""
        try:
            return self._evaluate(condition, self._run_data(workflow, data))["holds"]
        except RunError:
            return False

    def _run_data(self, workflow, data):
        """The data the built-in conditions read: the outputs, the statuses of the items and the current item."""
        statuses = {}
        if data.get("schedule"):
            state = _path_to(workflow["states"], data["current"])[-1]
            statuses[_foreach_input(state)] = {item["id"]: item["status"] for item in data["schedule"]["items"]}
        return RunData(outputs=data.get("outputs", {}), statuses=statuses, item=data.get("item"))

    def _is_series(self, workflow, source):
        output = self._output_declaration(workflow, source)
        return bool(output and output.get("kind") == "files")

    def _source_items(self, workflow, data, source):
        """The items of the output `source` that a "for each" loops on: its list, or the files of its series
        (`{id: N, value: path}`)."""
        output = self._output_declaration(workflow, source)
        if output and output.get("kind") == "files":
            return read_series(output["path"], data["run"], self._folder(data), self.home)
        return data["outputs"][source]

    def _produced(self, workflow, data, source):
        """Whether the output `source` (`<state>.<name>`) is produced: written, or for a file output existing."""
        output = self._output_declaration(workflow, source)
        if output and output.get("kind") == "file":
            return Path(self._file_path(data, output)).exists()
        if output and output.get("kind") == "files":
            return bool(read_series(output["path"], data["run"], self._folder(data), self.home))
        return source in data.get("outputs", {})

    def _output_declaration(self, workflow, source):
        """The declaration of the output `source` (`<state>.<name>`) in `workflow`, or None."""
        state_id, _, name = source.partition(".")
        state = _path_to(workflow["states"], state_id)
        outputs = state[-1].get("outputs") or [] if state else []
        return next((output for output in outputs if output.get("name") == name), None)

    def _file_path(self, data, output):
        return expand_path(output["path"], data["run"], self._folder(data), _id_of(data.get("item")), self.home)

    def _folder(self, data):
        """The working folder of the run: its worktree, else the project root."""
        return data.get("worktree") or str(self.project_root)

    def _values_of(self, data, state_id):
        """The values written for the outputs of the state `state_id`, by output name."""
        prefix = f"{state_id}."
        return {key[len(prefix):]: value for key, value in data.get("outputs", {}).items() if key.startswith(prefix)}

    def _check_outputs(self, workflow, data):
        """Refuses to leave the current state while one of its declared outputs is missing."""
        current = data["current"]
        declared = _path_to(workflow["states"], current)[-1].get("outputs") or []
        names = missing(declared, self._values_of(data, current), data["run"], self._folder(data),
                        _id_of(data.get("item")), self.home)
        if names:
            raise RunError(f'the state "{current}" of the run "{data["run"]}" cannot be left: its outputs '
                           f'{", ".join(names)} are missing; write each value with run_output and each file at '
                           f"its path")

    def _foreach_source(self, state):
        """The output that the "for each" over an input of `state` loops on, or None for a "for each" call."""
        name = _foreach_input(state)
        if name is None:
            return None
        declared = next((each for each in state.get("inputs") or [] if each["name"] == name), None)
        if declared is None:
            raise RunError(f'the "for each" of the state "{state["id"]}" loops on the input "{name}", which the '
                           f"state does not declare")
        return declared["from"]

    def _child_ended(self, child, child_workflow, result):
        """Marks the end of the child run `child` (result `done`, `failed` or `cancelled`) in its parent: keeps
        the outputs of its sub-workflow, ends its item, then opens the child runs that can open."""
        workflow, data = self._load(child["parent"])
        if data["finished"] or data.get("children") is None:
            return
        state = _path_to(workflow["states"], data["current"])[-1]
        if result != "cancelled" and not child.get("box"):
            for output in child_workflow.get("outputs") or []:
                value = child.get("outputs", {}).get(output["from"])
                key = f'{state["id"]}.{output["name"]}'
                if state.get("foreach"):
                    data["outputs"].setdefault(key, {})[str(self._child_item_id(data, child, state))] = value
                else:
                    data["outputs"][key] = value
        if data.get("schedule"):
            data["schedule"], _ = schedule.end_item(data["schedule"], self._child_item_id(data, child, state), result)
        if state.get("foreach"):
            self._open_new_children(workflow, data, state)
        self._save(self._path(data["run"]), data)

    def _child_item_id(self, data, child, state):
        """The id of the item of the child run `child`: the id of its scheduled item (the name of the run ends
        with it), else the id of its item."""
        suffix = child["run"].rsplit("/", 1)[-1]
        for item in (data.get("schedule") or {}).get("items", []):
            if str(item["id"]) == suffix:
                return item["id"]
        return _item_id(child["item"], state)

    def _check_iterations(self, workflow, data, target):
        """Refuses a move into `target` when the run has already entered it `max_iterations` times."""
        limit = _settings(workflow).get("max_iterations")
        if not limit:
            return
        entries = sum(1 for move in data["history"] if move["state"] == target)
        if entries >= limit:
            raise RunError(f'the run "{data["run"]}" has already entered the state "{target}" {entries} times: '
                           f"the limit max_iterations is {limit}")

    # Python tools

    def _open_new_branches(self, workflow, branches, state):
        """Makes the `foreach` call of `state` and opens one branch per item whose id has no branch yet; in the mode
        "sequential", only while no branch is open."""
        sequential = _sequential(workflow)
        known = {branch["id"] for branch in branches["open"] + branches["done"]}
        for branch in self._branches_of(state):
            if sequential and branches["open"]:
                break
            if branch["id"] not in known:
                branches["open"].append(branch)
                known.add(branch["id"])

    def _open_new_children(self, workflow, data, state):
        """Makes the `foreach` call of `state` (a sub-workflow state or a box) and opens one child run of its
        sub-workflow, or of the level inside the box, per item that has none yet; in the mode "sequential", only
        while no child run is unfinished."""
        file, subworkflow = self._child_workflow(workflow, data, state)
        known = {child["run"] for child in data["children"]}
        if data.get("schedule"):
            values = data["schedule"]["values"]
            for index, item in enumerate(data["schedule"]["items"]):
                if item["status"] == schedule.RUNNING and f'{data["run"]}/{item["id"]}' not in known:
                    self._open_child(data, state, file, subworkflow, item["id"], values[index])
            return
        busy = any(not self._load(child["run"])[1]["finished"] for child in data["children"])
        for branch in self._branches_of(state):
            if busy and _sequential(workflow):
                break
            if f'{data["run"]}/{branch["id"]}' in known:
                continue
            known.add(self._open_child(data, state, file, subworkflow, branch["id"], branch["item"]))
            busy = True

    def _open_child(self, data, state, file, subworkflow, item_id, item):
        """Opens the child run `<run>/<item id>` of `data` at the first step of `subworkflow`; returns its name."""
        run = f'{data["run"]}/{item_id}'
        self._path(run)  # Refuses an item id that is not a file name.
        child = {
            "run": run, "parent": data["run"], "item": item, "project": self.project,
            "workflow": subworkflow["id"], "workflow_file": str(file), "current": None, "finished": False,
            "cancelled": False, "branches": None, "children": None, "schedule": None, "outputs": {},
            "waiting": False, "waiting_for": [], "worktree": None, "history": [],
        }
        if state.get("children"):
            child["box"] = state["id"]
        self._move(subworkflow, child, self._enter(subworkflow["states"]), None)
        if self.on_child_open:
            child["worktree"] = self.on_child_open(child)
        self._save(self._path(run), child)
        data["children"].append({"run": run, "item": item})
        return run

    def _child_workflow(self, workflow, data, state):
        """The file and the workflow that the child runs of `state` follow: the sub-workflow of a sub-workflow
        state, or the level inside a box."""
        if state.get("children"):
            return Path(data["workflow_file"]), _box_workflow(workflow, state)
        return self._subworkflow(state)

    def _subworkflow(self, state):
        """The file and the data of the sub-workflow of `state`: next to the workflow file, else in the folder of
        its workspace."""
        ref = state["subworkflow"]
        folder = self.workflow_file.parent
        candidates = [folder / f'{ref["workflow"]}.json', folder.parent / ref["workspace"] / f'{ref["workflow"]}.json']
        for file in candidates:
            if file.is_file():
                return file, _read(file)
        raise RunError(f'the sub-workflow "{ref["workspace"]}/{ref["workflow"]}" of the state "{state["id"]}" is '
                       f"missing: no file {' or '.join(str(file) for file in candidates)}")

    def _check_subworkflows(self, states):
        """Refuses a workflow whose "for each" sub-workflow states, at any depth, run a missing sub-workflow."""
        for state in states:
            if _runs_subworkflow(state):
                self._subworkflow(state)
            self._check_subworkflows(state.get("children") or [])

    def _branches_of(self, state):
        """One branch `{"id", "item"}` per item that the `foreach` call of `state` returns."""
        try:
            function, args = parse_call(state["foreach"], self.functions)
        except ConditionError as error:
            raise RunError(f'the "for each" of the state "{state["id"]}": {error}') from error
        items = self._call(function, args)
        if not isinstance(items, list):
            raise RunError(f'the "for each" call {state["foreach"]} of the state "{state["id"]}" returned '
                           f"{items!r}, not a list")
        return [{"id": _item_id(item, state), "item": item} for item in items]

    def _evaluate(self, condition, run=None):
        """`{"condition", "value", "holds"}` of `condition`, proved by calling its tool or a built-in on `run`, the
        `RunData` of the run."""
        try:
            holds, value = evaluate(condition, self._call, self.functions, run)
        except ConditionError as error:
            raise RunError(str(error)) from error
        return {"condition": condition, "value": value, "holds": holds}

    def _call(self, function, args):
        if self.call is None:
            raise RunError(f'cannot call the tool "{function}": the workflow has no Python tools')
        try:
            return self.call(function, args)
        except RunError:
            raise
        except Exception as error:  # A tool may raise anything: its message is the answer.
            raise RunError(f'the tool "{function}" failed: {error}') from error

    def _enter(self, level, box=None):
        """The step reached by entering `level` (inside `box`): the target of its Initial step, entered down to
        each box."""
        initial = next((state for state in level if state["kind"] == "initial"), None)
        if initial is None or not initial.get("transitions"):
            where = f'the box "{box}"' if box else "the top level"
            raise RunError(f"{where} has no Initial step with a transition")
        return self._enter_state(self._state_in(level, initial["transitions"][0]["target"]))

    def _enter_state(self, state):
        if state.get("children") and not state.get("foreach"):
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
        return _read(self.workflow_file)

    def _path(self, run):
        """The file of `run`, in the runs folder of the workflow; a child run `<run>/<item id>` in a folder `<run>`."""
        parts = (run or "").split("/")
        if len(parts) > 2 or any(not part or "\\" in part or part in (".", "..") for part in parts):
            raise RunError(f'the run name "{run}" is not a file name')
        return runs_folder(self.home) / self.project / self._workflow()["id"] / f"{run}.json"

    def _load_leavable(self, run):
        """The workflow and the data of `run`, whose current state can be left: the run is not finished and has no
        open branch and no unfinished child run."""
        workflow, data = self._open_started(run)
        branches = data.get("branches")
        if branches and branches["open"]:
            raise RunError(f'the state "{data["current"]}" of the run "{run}" has open branches: '
                           f'{_ids(branches["open"])}; call run_branch_done when each ends')
        unfinished = [child["run"] for child in self._children_status(data) or [] if not child["finished"]]
        if unfinished:
            raise RunError(f'the state "{data["current"]}" of the run "{run}" has unfinished child runs: '
                           f'{", ".join(unfinished)}; each ends at a Final step of its sub-workflow')
        self._check_outputs(workflow, data)
        return workflow, data

    def _load(self, run):
        """The workflow of `run` (the sub-workflow of a child run) and its data."""
        path = self._path(run)
        if not path.is_file():
            raise RunError(f'no run named "{run}"')
        data = json.loads(path.read_text(encoding="utf-8"))
        if not data.get("parent"):
            return self._workflow(), data
        workflow = _read(Path(data["workflow_file"]))
        if data.get("box"):
            workflow = _box_workflow(workflow, _path_to(workflow["states"], data["box"])[-1])
        return workflow, data

    def _save(self, path, data):
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_suffix(".json.tmp")
        temporary.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
        temporary.replace(path)  # Atomic: a reader never sees a half-written run.


def _read(file):
    try:
        return json.loads(Path(file).read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise RunError(f"cannot read the workflow {file}: {error}") from error


def _runs_children(state):
    """Whether entering `state` opens child runs: a sub-workflow state or a box with a `foreach`."""
    return bool(state.get("foreach") and state.get("children")) or _runs_subworkflow(state)


def _runs_subworkflow(state):
    """Whether entering `state` opens child runs of a sub-workflow: a sub-workflow state with a `foreach`."""
    return bool(state.get("foreach") and state.get("kind") == "subworkflow" and state.get("subworkflow")
                and not state.get("children"))


def _box_workflow(workflow, box):
    """The workflow that the child runs of `box` follow: the level inside the box, with the settings of `workflow`;
    the transitions of the box itself are not part of it."""
    return {**workflow, "states": box["children"]}


def _sequential(workflow):
    return _settings(workflow).get("mode") == "sequential"


def _settings(workflow):
    """The settings of the workflow file: empty when it has none."""
    return workflow.get("settings") or {}


def _path_to(states, state_id):
    """The states from the top level down to `state_id`: its boxes, then the state itself. Empty when unknown."""
    for state in states:
        if state["id"] == state_id:
            return [state]
        inner = _path_to(state.get("children", []), state_id)
        if inner:
            return [state] + inner
    return []


def _foreach_input(state):
    """The name of the input that the "for each" of `state` loops on, `input("name")`, or None."""
    try:
        function, args = parse_call(state.get("foreach") or "")
    except ConditionError:
        return None
    if function == "input" and len(args) == 1 and isinstance(args[0], str):
        return args[0]
    return None


def _items_status(data):
    """The items of a "for each" over an input, `{id, status, depends, run}` in list order, or None."""
    if not data.get("schedule"):
        return None
    known = {child["run"] for child in data.get("children") or []}
    items = []
    for item in data["schedule"]["items"]:
        run = f'{data["run"]}/{item["id"]}'
        items.append({"id": item["id"], "status": item["status"], "depends": item["depends"],
                      "run": run if run in known else None})
    return items


def _id_of(item):
    """The id of the item of a child run, for the paths of its file outputs; None for a top-level run."""
    if isinstance(item, dict):
        return item.get("id")
    return item


def _ids(branches):
    return ", ".join(str(branch["id"]) for branch in branches)


def _item_id(item, state):
    """The id of an item of a "for each" call: its `id` field, or the item itself when it is text."""
    if isinstance(item, str):
        return item
    if isinstance(item, dict) and "id" in item:
        return item["id"]
    raise RunError(f'an item of the "for each" call of the state "{state["id"]}" has no id: {item!r}')


def _describe(condition):
    return f'{condition["condition"]} is {condition["holds"]} with the value {condition["value"]!r}'
