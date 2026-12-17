#!/usr/bin/env python3
"""Change the name and/or max_steps of a workflow (or of the box selected with --path)."""
from _common import run_tool, tool_parser

parser = tool_parser(__doc__)
parser.add_argument("--name")
parser.add_argument("--max-steps", type=int)


def edit(workflow, arguments):
    if arguments.name is None and arguments.max_steps is None:
        parser.error("give --name and/or --max-steps")
    if arguments.name is not None:
        workflow.name = arguments.name
    if arguments.max_steps is not None:
        workflow.max_steps = arguments.max_steps
    return f"properties: name={workflow.name!r} max_steps={workflow.max_steps}"


run_tool(parser, edit)
