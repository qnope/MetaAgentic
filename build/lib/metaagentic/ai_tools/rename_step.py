#!/usr/bin/env python3
"""Rename a step, updating the transitions leaving it and those targeting it."""
from _common import run_tool, tool_parser

parser = tool_parser(__doc__)
parser.add_argument("step_id")
parser.add_argument("new_id")


def edit(wf, args):
    wf.rename_step(args.step_id, args.new_id)
    return f"renamed step {args.step_id!r} to {args.new_id!r}"


run_tool(parser, edit)
