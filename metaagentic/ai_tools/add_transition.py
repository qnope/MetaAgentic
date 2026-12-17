#!/usr/bin/env python3
"""Add a transition LABEL from a step to a target step."""
from _common import run_tool, tool_parser

parser = tool_parser(__doc__)
parser.add_argument("step_id")
parser.add_argument("label")
parser.add_argument("target")


def edit(workflow, arguments):
    workflow.add_transition(arguments.step_id, arguments.label, arguments.target)
    return (f"added transition {arguments.step_id!r} --{arguments.label}--> "
            f"{arguments.target!r}")


run_tool(parser, edit)
