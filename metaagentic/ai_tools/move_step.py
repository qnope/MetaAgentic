#!/usr/bin/env python3
"""Move a step to another level (re-parenting): into a box, out of a box, or between boxes.
--path is the box chain the step is in now, --dest the box chain to move it to (empty: top level).
Its transitions are dropped; in the new level it is wired to the final step. Initial and final
steps cannot be moved."""
import argparse

from _common import run_tool

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("workflow", help="path of the workflow JSON file (edited in place)")
parser.add_argument("step_id")
parser.add_argument("--dest", default="", metavar="BOX/BOX", help="destination box chain (default: top level)")
parser.add_argument("--new-id", help="id in the destination (default: unchanged)")
parser.no_path = True
parser.add_argument("--path", "-p", default="", metavar="BOX/BOX", help="box chain the step is in (default: top level)")


def edit(wf, args):
    from metaagentic.workflow import move_step
    split = lambda p: [x for x in p.split("/") if x]
    move_step(wf, split(args.path), split(args.dest), args.step_id, args.new_id)
    return f"moved step {args.step_id!r} to {args.dest or 'top level'!r}"
run_tool(parser, edit)
