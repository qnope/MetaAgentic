#!/usr/bin/env python3
"""Add a transition LABEL from a step to a target step."""
from _common import run_tool, tool_parser

parser = tool_parser(__doc__)
parser.add_argument("step_id")
parser.add_argument("label")
parser.add_argument("target")


def edit(wf, args):
    wf.add_transition(args.step_id, args.label, args.target)
    return f"added transition {args.step_id!r} --{args.label}--> {args.target!r}"


run_tool(parser, edit)
