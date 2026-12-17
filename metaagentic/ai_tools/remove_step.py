#!/usr/bin/env python3
"""Remove a step with the transitions leaving it and those targeting it."""
from _common import run_tool, tool_parser

parser = tool_parser(__doc__)
parser.add_argument("step_id")


def edit(workflow, arguments):
    workflow.remove_step(arguments.step_id)
    return f"removed step {arguments.step_id!r}"


run_tool(parser, edit)
