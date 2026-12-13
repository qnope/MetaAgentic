#!/usr/bin/env python3
"""Point an existing transition of a step to another target step."""
from _common import run_tool, tool_parser

parser = tool_parser(__doc__)
parser.add_argument("step_id")
parser.add_argument("label")
parser.add_argument("target", help="new target step id")


def edit(wf, args):
    wf.retarget_transition(args.step_id, args.label, args.target)
    return f"transition {args.step_id!r} --{args.label}--> {args.target!r}"


run_tool(parser, edit)
