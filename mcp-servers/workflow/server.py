#!/usr/bin/env python3
"""The MCP server of one MetaAgentic workflow, over stdio.

Start it from the project root: `python3 mcp-servers/workflow/server.py <path of the workflow JSON file>`.
Tools: `run_start`, `run_event`, `run_status`, `run_next` and `run_branch_done` (the runs of the workflow, see
runs.py), then one tool per public function of the tools file of the workflow, `<workflow file minus .json>.py` (see
pytools.py). The conditions and the "for each" calls of the runs call these Python tools.
Needs the official SDK: `pip install "mcp>=2"`.
"""
import sys

sys.dont_write_bytecode = True  # No __pycache__ in the project.

from pathlib import Path  # noqa: E402

import anyio  # noqa: E402
import mcp_types as types  # noqa: E402
from mcp.server.lowlevel import Server  # noqa: E402
from mcp.server.stdio import stdio_server  # noqa: E402

from pytools import PyTool, ToolCallError, call_tool, load_tools  # noqa: E402
from runs import Runs  # noqa: E402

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
    ]


def build_server(workflow_file):
    workflow_file = Path(workflow_file)
    python_tools = {tool.name: tool for tool in load_tools(workflow_file.with_suffix(".py"))}

    def call_python_tool(function, args):
        """The value of the Python tool `function` called with `args`: the conditions and "for each" calls."""
        if function not in python_tools:
            raise ToolCallError(f'unknown Python tool "{function}"')
        return python_tools[function].fn(*args)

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
            text = call_tool(tool, params.arguments)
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
