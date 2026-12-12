"""The driver of a workflow: walks the graph of a workflow file with `runs.py`, running each step.

`Driver(workflow_file, client_name, project_root, input_fn, output_fn, client_factory).run()` returns the result
(`done` or `failed`) of the Final step of the top level, or raises `RunError`, `ScriptError` or `AgentStepError`.
The run files live in a temporary folder deleted at the end. A step with a "for each" runs its items in a pool of
threads, at most `max_parallel` at a time (1 in the mode `sequential`).
"""
import os
import sys
import tempfile
import threading
import uuid
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from pathlib import Path

_SERVER = Path(__file__).resolve().parent.parent / "mcp-servers" / "workflow"
if _SERVER.is_dir() and str(_SERVER) not in sys.path:
    sys.path.append(str(_SERVER))

import project_functions  # noqa: E402
import schedule  # noqa: E402
import worktrees  # noqa: E402
from agent_step import run_agent_step  # noqa: E402
from clients import create_client  # noqa: E402
from human_step import ask_event  # noqa: E402
from pytools import load_tools, state_file  # noqa: E402
from runs import RunError, Runs, _path_to, _read  # noqa: E402
from script_step import run_script  # noqa: E402


class DriverRuns(Runs):
    """The runs, whose child runs get a git worktree when their "for each" state asks for one; the worktree is
    removed when the child run ends `done`, else kept."""

    def __init__(self, workflow_file, project_root, home, output_fn):
        super().__init__(workflow_file, project_root=project_root, home=home, on_child_open=self._add_worktree,
                         on_child_end=self._end_worktree)
        self.output_fn = output_fn
        self._opening = None

    def _open_new_children(self, workflow, data, state):
        outer, self._opening = self._opening, state
        try:
            super()._open_new_children(workflow, data, state)
        finally:
            self._opening = outer

    def _add_worktree(self, child):
        if not (self._opening or {}).get("worktree"):
            return None
        try:
            return worktrees.add(self.project_root, child["run"])
        except worktrees.WorktreeError as error:
            raise RunError(str(error)) from error

    def _end_worktree(self, child):
        if child.get("worktree"):
            workflow, _ = self._load(child["run"])
            final = _path_to(workflow["states"], child["current"])[-1]
            if (final.get("result") or "done") == "done":
                remove_worktree(self.project_root, child["worktree"], self.output_fn)


def remove_worktree(root, path, output_fn):
    try:
        worktrees.remove(root, path)
    except worktrees.WorktreeError as error:
        output_fn(f"Warning: {error}; the worktree is kept")


class Driver:
    def __init__(self, workflow_file, client_name="claude", project_root=None, input_fn=input, output_fn=print,
                 client_factory=create_client):
        self.file = Path(workflow_file).resolve()
        self.root = Path(project_root if project_root is not None else os.getcwd()).resolve()
        self.client_name, self.input_fn, self.output_fn, self.client_factory = (
            client_name, input_fn, output_fn, client_factory)
        self.lock = threading.RLock()
        self.local = threading.local()

    def run(self):
        with tempfile.TemporaryDirectory() as home:
            self.home = home
            self.runs = DriverRuns(self.file, self.root, home, self.output_fn)
            self.tools = {}
            for file in self._workflow_files(self.file, set()):
                for tool in load_tools(file.with_suffix(".py")):
                    self.tools.setdefault(tool.name, tool)
            self.runs.call = self._call
            self.runs.functions = [*self.tools, *project_functions.NAMES]
            self.name = f'{self.runs._workflow()["id"]}-{uuid.uuid4().hex[:6]}'
            self.local.run = self.name
            self.runs.start(self.name)
            return self._drive(self.name)

    def _workflow_files(self, file, seen):
        """The workflow file and the files of its sub-workflows, at any depth."""
        seen.add(file)
        files = [file]
        for state in _walk(_read(file)["states"]):
            if state.get("kind") == "subworkflow" and state.get("subworkflow"):
                sub, _ = self.runs._subworkflow(state)
                if sub not in seen:
                    files += self._workflow_files(sub, seen)
        return files

    def _call(self, function, args):
        if function in project_functions.NAMES:
            return project_functions.call(function, args)
        tool = self.tools[function]
        if tool.per_run:
            return tool.fn(*args, state_file=state_file(self.home, self.local.run))
        return tool.fn(*args)

    # Walking

    def _r(self, method, *args):
        with self.lock:
            return getattr(self.runs, method)(*args)

    def _drive(self, run):
        """Drives `run` to its Final step: its result."""
        self.local.run = run
        while True:
            workflow, data = self._r("_open", run)
            state = _path_to(workflow["states"], data["current"])[-1]
            if data["finished"]:
                return state.get("result") or "done"
            if data.get("waiting"):
                raise RunError(f'the step "{state["id"]}" waits for its inputs {", ".join(data["waiting_for"])}')
            if data.get("children") is not None:
                self._pool(self._mode_limit(workflow, state), lambda: self._pending_children(run),
                           lambda child: self._drive(child))
                self._leave(run)
            elif data.get("branches") is not None:
                self._leave(run, self._drive_branches(run, workflow, state))
            elif state["kind"] in ("agent", "script", "human"):
                event, outputs = self._body(run, workflow, state, self._folder(data), data.get("item"))
                self._write(run, outputs)
                self._leave(run, event)
            else:
                self._leave(run)

    def _leave(self, run, event=None):
        """Follows `event`, else the first transition, or `next` when a transition has a condition."""
        with self.lock:
            workflow, data = self.runs._open(run)
            transitions = [transition for transition, _ in self.runs._outward_transitions(workflow, data["current"])]
            if event is None and any(transition.get("cond") for transition in transitions):
                return self.runs.next(run)
            if event is None and not transitions:
                raise RunError(f'the step "{data["current"]}" has no transition')
            return self.runs.event(run, transitions[0]["event"] if event is None else event)

    def _drive_branches(self, run, workflow, state):
        events = []

        def work(branch):
            self.local.run = run
            path = worktrees.add(self.root, f'{run}/{branch["id"]}') if state.get("worktree") else None
            event, outputs = self._body(run, workflow, state, path or str(self.root), branch["item"])
            self._write(run, outputs)
            events.append(event)
            if path:
                remove_worktree(self.root, path, self.output_fn)
            self._r("branch_done", run, branch["id"])

        self._pool(self._mode_limit(workflow, state), lambda: self._pending_branches(run), work)
        return events[-1] if events else None

    def _pending_branches(self, run):
        branches = self._r("_open", run)[1]["branches"]
        return [(branch["id"], branch) for branch in branches["open"]]

    def _pending_children(self, run):
        children = self._r("_open", run)[1]["children"] or []
        return [(child["run"], child["run"]) for child in children
                if not self._r("_load", child["run"])[1]["finished"]]

    @staticmethod
    def _mode_limit(workflow, state):
        return schedule.limit((workflow.get("settings") or {}).get("mode"), state.get("max_parallel"))

    @staticmethod
    def _pool(limit, pending, work):
        """Runs `work(item)` for each pending `(key, item)` once, at most `limit` at a time, until none is left."""
        submitted, futures = set(), set()
        with ThreadPoolExecutor(max_workers=limit or 32) as pool:
            while True:
                for key, item in pending():
                    if key not in submitted:
                        submitted.add(key)
                        futures.add(pool.submit(work, item))
                if not futures:
                    return
                done, futures = wait(futures, return_when=FIRST_COMPLETED)
                for future in done:
                    future.result()

    # Steps

    def _body(self, run, workflow, state, folder, item):
        """Runs an agent, script or human step: `(event, outputs)`."""
        root_run = run.split("/")[0]
        if state["kind"] == "human":
            events = [t["event"] for t in state.get("transitions", []) if t["event"]]
            return ask_event(state["name"], state.get("prompt", ""), events, self.input_fn, self.output_fn), {}
        inputs = self._inputs(run, state)
        if state["kind"] == "script":
            result = run_script(state, inputs, root_run, folder, item, self.output_fn)
            return result.event, result.outputs
        settings = workflow.get("settings") or {}
        client = self.client_factory(self.client_name, state.get("model"), state.get("effort"),
                                     settings.get("default_model") or "", settings.get("default_effort") or "")
        return run_agent_step(state, client, inputs, item, folder, root_run)

    def _inputs(self, run, state):
        values = {}
        for declared in state.get("inputs") or []:
            value = self._r("run_input", run, declared["name"])
            values[declared["name"]] = value["path"] if isinstance(value, dict) and set(value) == {"path", "exists"} \
                else value
        return values

    def _write(self, run, outputs):
        for name, value in outputs.items():
            self._r("run_output", run, name, value)

    def _folder(self, data):
        return data.get("worktree") or str(self.root)


def _walk(states):
    for state in states:
        yield state
        yield from _walk(state.get("children") or [])
