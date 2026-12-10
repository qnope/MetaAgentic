#!/usr/bin/env python3
"""The MCP server of one MetaAgentic workflow, over stdio.

Start it from the project root: `python3 mcp-servers/workflow/server.py <path of the workflow JSON file>`.
Tools: `run_start`, `run_event`, `run_status`, `run_next`, `run_branch_done` and `run_cancel` (the runs of the
workflow, see runs.py), then one tool per public function of the tools file of the workflow,
`<workflow file minus .json>.py` (see pytools.py). The conditions and the "for each" calls of the runs call these
Python tools.

A Python tool with a parameter `state_file` keeps one state per run: the client passes `run`, and the function gets
`state_file` = `<runs folder>/<project>/<workflow id>/<run>.tools.json`; the conditions and the "for each" calls made
while moving a run get the state file of that run. Such a tool is refused while the current state of the run does
not declare it in its `tools` and another state does.
Needs the official SDK: `pip install "mcp>=2"`.
"""
import json
import sys
from contextvars import ContextVar

sys.dont_write_bytecode = True  # No __pycache__ in the project.

from pathlib import Path  # noqa: E402

import anyio  # noqa: E402
import mcp_types as types  # noqa: E402
from mcp.server.lowlevel import Server  # noqa: E402
from mcp.server.stdio import stdio_server  # noqa: E402

from pytools import PyTool, ToolCallError, call_tool, load_tools  # noqa: E402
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
    ]


def declaring_states(states, tool):
    """The ids of the states, boxes and their children included, whose `tools` declare `tool`."""
    ids = []
    for state in states:
        if tool in (state.get("tools") or []):
            ids.append(state["id"])
        ids += declaring_states(state.get("children") or [], tool)
    return ids


def build_server(workflow_file):
    workflow_file = Path(workflow_file)
    python_tools = {tool.name: tool for tool in load_tools(workflow_file.with_suffix(".py"))}
    moving_run = ContextVar("moving_run", default=None)  # The run of the client call: its conditions use its state.

    def workflow():
        return json.loads(workflow_file.read_text(encoding="utf-8"))

    def state_file(run):
        """The state file of the Python tools in the run `run`."""
        return str(runs_folder(runs.home) / runs.project / workflow()["id"] / f"{run}.tools.json")

    def call_python_tool(function, args):
        """The value of the Python tool `function` called with `args`: the conditions and "for each" calls."""
        if function not in python_tools:
            raise ToolCallError(f'unknown Python tool "{function}"')
        tool = python_tools[function]
        if tool.per_run:
            return tool.fn(*args, state_file=state_file(moving_run.get()))
        return tool.fn(*args)

    def per_run_arguments(tool, arguments):
        """The arguments of a client call of a per-run tool: `run` replaced by the state file of the run, once the
        current state of the run may call the tool."""
        arguments = dict(arguments or {})
        run = arguments.pop("run", None)
        if not run:
            raise ToolCallError(f'the tool "{tool.name}" needs the name of the run in "run"')
        try:
            current = runs.status(run)["current"]
        except RunError as error:
            raise ToolCallError(str(error)) from error
        declaring = declaring_states(workflow()["states"], tool.name)
        if declaring and current not in declaring:
            raise ToolCallError(f'the tool "{tool.name}" is not declared by the current state "{current}" of the run '
                                f'"{run}": it is declared by ' + ", ".join(f'"{id}"' for id in declaring))
        return {**arguments, "state_file": state_file(run)}

    runs = Runs(workflow_file, call=call_python_tool if python_tools else None, functions=list(python_tools))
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
