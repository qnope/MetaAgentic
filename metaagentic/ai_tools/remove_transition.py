#!/usr/bin/env python3
"""Remove a transition LABEL of a step."""
from _common import run_tool, tool_parser

parser = tool_parser(__doc__)
parser.add_argument("step_id")
parser.add_argument("label")


def edit(workflow, arguments):
    workflow.remove_transition(arguments.step_id, arguments.label)
    return f"removed transition {arguments.label!r} of {arguments.step_id!r}"


run_tool(parser, edit)
