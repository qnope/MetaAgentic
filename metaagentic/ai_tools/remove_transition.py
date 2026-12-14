#!/usr/bin/env python3
"""Remove a transition LABEL of a step."""
from _common import run_tool, tool_parser

parser = tool_parser(__doc__)
parser.add_argument("step_id")
parser.add_argument("label")


def edit(wf, args):
    wf.remove_transition(args.step_id, args.label)
    return f"removed transition {args.label!r} of {args.step_id!r}"


run_tool(parser, edit)
