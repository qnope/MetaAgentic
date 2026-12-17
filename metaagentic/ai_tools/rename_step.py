#!/usr/bin/env python3
"""Rename a step, updating the transitions leaving it and those targeting it."""
from _common import run_tool, tool_parser

parser = tool_parser(__doc__)
parser.add_argument("step_id")
parser.add_argument("new_id")


def edit(workflow, arguments):
    workflow.rename_step(arguments.step_id, arguments.new_id)
    return f"renamed step {arguments.step_id!r} to {arguments.new_id!r}"


run_tool(parser, edit)
