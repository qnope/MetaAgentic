#!/usr/bin/env python3
"""Point an existing transition of a step to another target step."""
from _common import run_tool, tool_parser

parser = tool_parser(__doc__)
parser.add_argument("step_id")
parser.add_argument("label")
parser.add_argument("target", help="new target step id")


def edit(workflow, arguments):
    workflow.retarget_transition(arguments.step_id, arguments.label, arguments.target)
    return f"transition {arguments.step_id!r} --{arguments.label}--> {arguments.target!r}"


run_tool(parser, edit)
