#!/usr/bin/env python3
"""The MCP server of one MetaAgentic workflow, over stdio.

Start it from the project root: `python3 mcp-servers/workflow/server.py <path of the workflow JSON file>`.
Tools: `run_start`, `run_event`, `run_status`, `run_next`, `run_branch_done`, `run_cancel`, `run_output` and
`run_input` (the runs of the workflow, see runs.py), then one tool per public function of the tools file of the workflow,
`<workflow file minus .json>.py`, and of the tools file of each sub-workflow it runs (see pytools.py). The
conditions and the "for each" calls of the runs, child runs included, call these Python tools.

A Python tool with a parameter `state_file` keeps one state per run: the client passes `run`, and the function gets
`state_file` = `<runs folder>/<project>/<workflow id>/<run>.tools.json`; the conditions and the "for each" calls made
while moving a run get the state file of that run. A child run `<run>/<item>` shares the state file of its root
run `<run>`. Such a tool is refused while the current state of the run does not declare it in its `tools` and another
state of the workflow of the run (the sub-workflow of a child run) does.

The child runs of a "for each" state with `worktree: true` each get a git worktree of the project (see
worktrees.py), opened with the child run and removed at its Final step (see WorktreeRuns).
Needs the official SDK: `pip install "mcp>=2"`.
"""
import json
import os
import sys
from contextvars import ContextVar

sys.dont_write_bytecode = True  # No __pycache__ in the project.

from pathlib import Path  # noqa: E402

import anyio  # noqa: E402
import mcp_types as types  # noqa: E402
from mcp.server.lowlevel import Server  # noqa: E402
from mcp.server.stdio import stdio_server  # noqa: E402

import worktrees  # noqa: E402
from pytools import PyTool, ToolCallError, call_tool, load_tools, state_file  # noqa: E402
from runs import RunError, Runs, runs_folder  # noqa: E402

RUN = {"type": "string", "description": "The name of the run."}


def progress_tools(runs):
    """The tools of the runs of the workflow, as `PyTool`s."""

    def run_start(run):
        return runs.start(run)

    def run_event(run, event):
        return runs.event(run, event)

    def run_status(run):
        return runs.status(run)

    def run_next(run):
        return runs.next(run)

    def run_branch_done(run, branch):
        return runs.branch_done(run, branch)

    def run_cancel(run):
        return runs.cancel(run)

    def run_output(run, name, value):
        return runs.run_output(run, name, value)

    def run_input(run, name):
        return runs.run_input(run, name)

    def schema(**properties):
        return {"type": "object", "properties": {"run": RUN, **properties},
                "required": ["run", *properties]}

    return [
        PyTool("run_start", "Starts a new run of the workflow at its first step. Returns the status of the run.",
               schema(), run_start),
        PyTool("run_event", "Follows an event from the current state of the run. Returns the status of the run.",
               schema(event={"type": "string", "description": "The event to follow."}), run_event),
        PyTool("run_status", "The status of the run: current state, boxes, possible events, finished, history.",
               schema(), run_status),
        PyTool("run_next", "Follows the first transition, innermost first, whose condition holds, from the current "
               "state of the run. Returns the status of the run with each condition evaluated and its tool value.",
               schema(), run_next),
        PyTool("run_branch_done", "Marks an open branch of the \"for each\" state of the run done, then opens one "
               "branch per new item of its call. Returns the status of the run.",
               schema(branch={"type": "string", "description": "The id of the open branch that ended."}),
               run_branch_done),
        PyTool("run_cancel", "Abandons the run: marks it finished and cancelled. Returns the status of the run.",
               schema(), run_cancel),
        PyTool("run_output", "Writes the value of a value output of the current state of the run, checked against "
               "its type; the run keeps the last value written. Returns the status of the run.",
               schema(name={"type": "string", "description": "The name of the output."},
                      value={"description": "The value: a text, a JSON value, or a list of items "
                                            "{id, depends, ...} for an output of type list."}), run_output),
        PyTool("run_input", "The value of an input of the current state of the run: the last value written for "
               "its output (null when never written), or {path, exists} for a file output. A child run has the "
               "input \"item\", its item.",
               schema(name={"type": "string", "description": "The name of the input."}), run_input),
    ]


def walk(states):
    """The states, boxes and their children included."""
    for state in states:
        yield state
        yield from walk(state.get("children") or [])


def declaring_states(states, tool):
    """The ids of the states, boxes and their children included, whose `tools` declare `tool`."""
    return [state["id"] for state in walk(states) if tool in (state.get("tools") or [])]


def foreach_states(states):
    """The states with a `foreach`, boxes and their children included."""
    return [state for state in walk(states) if state.get("foreach")]


def subworkflow_file(runs, state):
    """The resolved file of the sub-workflow run by the "for each" state `state`; None for a box or a missing file
    (run_start names it)."""
    if state.get("kind") != "subworkflow" or not state.get("subworkflow"):
        return None
    try:
        return runs._subworkflow(state)[0].resolve()
    except RunError:
        return None


def subworkflow_files(runs, states):
    """The files of the sub-workflows run by the "for each" sub-workflow states `states`."""
    return [file for file in (subworkflow_file(runs, state) for state in foreach_states(states)) if file]


class WorktreeRuns(Runs):
    """The runs of the workflow, whose child runs get a git worktree of the project at `project_root` when their
    "for each" state has `worktree: true`.

    Opening the child runs of a state is all or nothing: when a worktree cannot be added, the child runs and the
    worktrees already opened by the same opening are removed, and the parent is not saved. A worktree that cannot be
    removed at the Final step of its child run is kept, with a `warning` in the status of the child run.
    """

    def __init__(self, workflow_file, project_root):
        super().__init__(workflow_file, project_root=project_root, on_child_open=self._add_worktree,
                         on_child_end=self._remove_worktree)
        self.project_root = project_root
        self._opening = None  # The "for each" state whose child runs are being opened, and their worktrees.

    def _open_new_children(self, workflow, data, state):
        self._open_all_or_nothing(data, state, super()._open_new_children, workflow, data, state)

    def _open_single_child(self, data, state, file, subworkflow):
        self._open_all_or_nothing(data, state, super()._open_single_child, data, state, file, subworkflow)

    def _open_all_or_nothing(self, data, state, open_children, *arguments):
        """Calls `open_children(*arguments)`, which opens child runs of `state` in `data`; on an error, removes the
        child runs and the worktrees it opened."""
        outer = self._opening
        self._opening = {"state": state, "worktrees": []}
        known = len(data["children"])
        try:
            open_children(*arguments)
        except Exception:
            self._undo_opening(data["children"][known:], self._opening["worktrees"])
            raise
        finally:
            self._opening = outer

    def _add_worktree(self, child):
        """The worktree of a new child run, when the "for each" state being opened asks for one."""
        if not self._opening["state"].get("worktree"):
            return None
        try:
            path = worktrees.add(self.project_root, child["run"])
        except worktrees.WorktreeError as error:
            raise RunError(str(error)) from error
        self._opening["worktrees"].append((child["run"], path))
        return path

    def _undo_opening(self, children, added):
        """Removes the files of the child runs `children` and the worktrees and branches `added`."""
        for run, path in added:
            try:
                worktrees.discard(self.project_root, run, path)
            except worktrees.WorktreeError:
                pass  # The error that undoes the opening is the one to report.
        for child in children:
            file = self._path(child["run"])
            file.unlink(missing_ok=True)
            if not any(file.parent.iterdir()):
                file.parent.rmdir()

    def _remove_worktree(self, child):
        """Removes the worktree of a child run at its Final step, its branch kept; else keeps it with a warning."""
        if not child.get("worktree"):
            return
        try:
            worktrees.remove(self.project_root, child["worktree"])
        except worktrees.WorktreeError as error:
            child["warning"] = f"{error}; the worktree is kept"
            self._save(self._path(child["run"]), child)

    def _status(self, workflow, data):
        status = super()._status(workflow, data)
        if data.get("warning"):
            status["warning"] = data["warning"]
        return status


def build_server(workflow_file):
    workflow_file = Path(workflow_file)
    project_root = os.getcwd()
    moving_run = ContextVar("moving_run", default=None)  # The run of the client call: its conditions use its state.

    def workflow():
        return json.loads(workflow_file.read_text(encoding="utf-8"))

    def run_state_file(run):
        """The state file of the Python tools in the run `run`: that of its root run."""
        return state_file(runs_folder(runs.home) / runs.project / workflow()["id"], run)

    def call_python_tool(function, args):
        """The value of the Python tool `function` called with `args`: the conditions and "for each" calls."""
        if function not in python_tools:
            raise ToolCallError(f'unknown Python tool "{function}"')
        tool = python_tools[function]
        if tool.per_run:
            return tool.fn(*args, state_file=run_state_file(moving_run.get()))
        return tool.fn(*args)

    def per_run_arguments(tool, arguments):
        """The arguments of a client call of a per-run tool: `run` replaced by the state file of the run, once the
        current state of the run may call the tool."""
        arguments = dict(arguments or {})
        run = arguments.pop("run", None)
        if not run:
            raise ToolCallError(f'the tool "{tool.name}" needs the name of the run in "run"')
        try:
            run_workflow, data = runs._load(run)
        except RunError as error:
            raise ToolCallError(str(error)) from error
        current = data["current"]
        declaring = declaring_states(run_workflow["states"], tool.name)
        if declaring and current not in declaring:
            raise ToolCallError(f'the tool "{tool.name}" is not declared by the current state "{current}" of the run '
                                f'"{run}": it is declared by ' + ", ".join(f'"{id}"' for id in declaring))
        return {**arguments, "state_file": run_state_file(run)}

    runs = WorktreeRuns(workflow_file, project_root)
    python_tools = {}
    for file in [workflow_file] + subworkflow_files(runs, workflow()["states"]):
        for tool in load_tools(file.with_suffix(".py")):
            python_tools.setdefault(tool.name, tool)
    runs.call = call_python_tool if python_tools else None
    runs.functions = list(python_tools)
    tools = progress_tools(runs) + list(python_tools.values())
    by_name = {tool.name: tool for tool in tools}

    async def list_tools(ctx, params):
        return types.ListToolsResult(tools=[
            types.Tool(name=tool.name, description=tool.description, input_schema=tool.input_schema)
            for tool in tools])

    async def call(ctx, params):
        tool = by_name.get(params.name)
        try:
            if tool is None:
                raise ToolCallError(f'unknown tool "{params.name}"')
            arguments = per_run_arguments(tool, params.arguments) if tool.per_run else params.arguments
            token = moving_run.set((params.arguments or {}).get("run"))
            try:
                text = call_tool(tool, arguments)
            finally:
                moving_run.reset(token)
        except ToolCallError as error:
            return types.CallToolResult(content=[types.TextContent(type="text", text=str(error))], is_error=True)
        return types.CallToolResult(content=[types.TextContent(type="text", text=text)])

    return Server(f"workflow-{workflow_file.stem}", on_list_tools=list_tools, on_call_tool=call)


async def main(workflow_file):
    server = build_server(workflow_file)
    async with stdio_server() as (read, write):
        await server.run(read, write, server.create_initialization_options())


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("usage: server.py <path of a workflow JSON file>")
    anyio.run(main, sys.argv[1])
